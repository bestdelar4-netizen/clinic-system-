import base64
import json
import os
import tempfile
from datetime import datetime, timedelta, timezone
import unittest

import app as clinic_app
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from werkzeug.security import generate_password_hash


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        handle, self.path = tempfile.mkstemp(suffix=".db")
        os.close(handle)
        self.old_path = clinic_app.DB_PATH
        self.old_public_key = os.environ.get("CLINIC_LICENSE_PUBLIC_KEY")
        self.license_private = Ed25519PrivateKey.generate()
        public = self.license_private.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw
        )
        os.environ["CLINIC_LICENSE_PUBLIC_KEY"] = base64.urlsafe_b64encode(public).decode("ascii").rstrip("=")
        clinic_app.DB_PATH = self.path
        clinic_app.init_db()
        db = clinic_app.connect_db()
        clinic_id = db.execute(
            "INSERT INTO clinics(name, created_at) VALUES(?, ?)",
            ("Test Clinic", clinic_app.now_utc())
        ).lastrowid
        db.execute(
            """INSERT INTO users(clinic_id, username, password_hash, role, display_name, created_at)
               VALUES(?,?,?,?,?,?)""",
            (clinic_id, "admin-flow", generate_password_hash("Strong-Password-12345"),
             "clinic_admin", "Admin", clinic_app.now_utc())
        )
        self.patient_id = db.execute(
            """INSERT INTO patients(clinic_id, full_name, created_at, updated_at)
               VALUES(?,?,?,?)""",
            (clinic_id, "Test Patient", clinic_app.now_utc(), clinic_app.now_utc())
        ).lastrowid
        db.commit()
        db.close()
        self.client = clinic_app.app.test_client()
        login = self.client.post("/api/auth/login", json={
            "username": "admin-flow", "password": "Strong-Password-12345"
        })
        self.assertEqual(login.status_code, 200)
        self.headers = {"Authorization": "Bearer " + login.get_json()["token"]}
        now = datetime.now(timezone.utc).replace(microsecond=0)
        payload = {
            "clinic_id": clinic_id, "license_id": "WORKFLOW-TEST",
            "issued_at": now.isoformat(),
            "expires_at": (now + timedelta(days=30)).isoformat(),
            "features": ["appointments", "visits"]
        }
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        code = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=") + "." + base64.urlsafe_b64encode(self.license_private.sign(raw)).decode("ascii").rstrip("=")
        activated = self.client.post("/api/license/activate", headers=self.headers, json={"code": code})
        self.assertEqual(activated.status_code, 200, activated.get_json())

    def tearDown(self):
        clinic_app.DB_PATH = self.old_path
        if self.old_public_key is None:
            os.environ.pop("CLINIC_LICENSE_PUBLIC_KEY", None)
        else:
            os.environ["CLINIC_LICENSE_PUBLIC_KEY"] = self.old_public_key
        for suffix in ("", "-wal", "-shm"):
            target = self.path + suffix
            if os.path.exists(target):
                os.remove(target)

    def test_appointment_status_flow(self):
        result = self.client.post("/api/appointments", headers=self.headers, json={
            "patient_id": self.patient_id, "starts_at": "2026-12-10T10:00"
        })
        self.assertEqual(result.status_code, 201)
        appointment_id = result.get_json()["id"]
        changed = self.client.patch(
            f"/api/appointments/{appointment_id}", headers=self.headers,
            json={"status": "checked_in"}
        )
        self.assertEqual(changed.status_code, 200)
        self.assertEqual(changed.get_json()["status"], "checked_in")

    def test_visit_completes_linked_appointment(self):
        appointment = self.client.post("/api/appointments", headers=self.headers, json={
            "patient_id": self.patient_id, "starts_at": "2026-12-10T10:00"
        }).get_json()
        visit = self.client.post("/api/visits", headers=self.headers, json={
            "patient_id": self.patient_id, "appointment_id": appointment["id"],
            "complaint": "Test complaint", "diagnosis": "Test diagnosis",
            "prescription": "Test plan"
        })
        self.assertEqual(visit.status_code, 201, visit.get_json())
        records = self.client.get(
            f"/api/visits?patient_id={self.patient_id}", headers=self.headers
        )
        self.assertEqual(records.status_code, 200)
        self.assertEqual(records.get_json()["items"][0]["diagnosis"], "Test diagnosis")
        bookings = self.client.get("/api/appointments", headers=self.headers)
        self.assertEqual(bookings.get_json()["items"][0]["status"], "completed")

    def test_receptionist_cannot_read_medical_visit_records(self):
        db = clinic_app.connect_db()
        try:
            clinic_id = db.execute("SELECT id FROM clinics WHERE name = ?", ("Test Clinic",)).fetchone()["id"]
            db.execute(
                """INSERT INTO users(clinic_id, username, password_hash, role, display_name, created_at)
                   VALUES(?,?,?,?,?,?)""",
                (clinic_id, "reception-flow", generate_password_hash("Reception-Password-123"),
                 "receptionist", "Reception", clinic_app.now_utc())
            )
            db.commit()
        finally:
            db.close()
        login = self.client.post("/api/auth/login", json={
            "username": "reception-flow", "password": "Reception-Password-123"
        })
        self.assertEqual(login.status_code, 200)
        headers = {"Authorization": "Bearer " + login.get_json()["token"]}
        response = self.client.get("/api/visits", headers=headers)
        self.assertEqual(response.status_code, 403)

    def test_invalid_status_is_rejected(self):
        response = self.client.patch("/api/appointments/1", headers=self.headers,
                                     json={"status": "invalid"})
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
