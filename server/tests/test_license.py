import base64
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from werkzeug.security import generate_password_hash

import app as clinic_app


def b64(data):
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


class LicenseActivationTests(unittest.TestCase):
    def setUp(self):
        handle, self.path = tempfile.mkstemp(suffix=".db")
        os.close(handle)
        self.old_path = clinic_app.DB_PATH
        self.old_public = os.environ.get("CLINIC_LICENSE_PUBLIC_KEY")
        clinic_app.DB_PATH = self.path
        self.private = Ed25519PrivateKey.generate()
        public = self.private.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw
        )
        os.environ["CLINIC_LICENSE_PUBLIC_KEY"] = b64(public)
        clinic_app.init_db()
        db = clinic_app.connect_db()
        self.clinic_id = db.execute(
            "INSERT INTO clinics(name,created_at) VALUES(?,?)",
            ("عيادة الترخيص", clinic_app.now_utc())
        ).lastrowid
        db.execute("""
            INSERT INTO users(clinic_id,username,password_hash,role,display_name,created_at)
            VALUES(?,?,?,?,?,?)
        """, (self.clinic_id, "license-admin",
              generate_password_hash("License-Password-12345"),
              "clinic_admin", "مدير الترخيص", clinic_app.now_utc()))
        db.commit()
        db.close()
        self.client = clinic_app.app.test_client()
        login = self.client.post("/api/auth/login", json={
            "username": "license-admin", "password": "License-Password-12345"
        })
        self.assertEqual(login.status_code, 200)
        self.headers = {"Authorization": "Bearer " + login.get_json()["token"]}

    def tearDown(self):
        clinic_app.DB_PATH = self.old_path
        if self.old_public is None:
            os.environ.pop("CLINIC_LICENSE_PUBLIC_KEY", None)
        else:
            os.environ["CLINIC_LICENSE_PUBLIC_KEY"] = self.old_public
        for suffix in ("", "-wal", "-shm"):
            target = self.path + suffix
            if os.path.exists(target):
                os.remove(target)

    def make_code(self, clinic_id=None, sign=True):
        now = datetime.now(timezone.utc).replace(microsecond=0)
        payload = {
            "clinic_id": self.clinic_id if clinic_id is None else clinic_id,
            "license_id": "TEST-LICENSE-001",
            "issued_at": now.isoformat(),
            "expires_at": (now + timedelta(days=365)).isoformat(),
            "features": ["patients", "appointments", "visits", "invoices",
                         "reports", "backup", "staff"]
        }
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        signature = self.private.sign(raw)
        if not sign:
            signature = b"wrong-signature"
        return b64(raw) + "." + b64(signature)

    def test_signed_license_activates_and_status_is_active(self):
        response = self.client.post("/api/license/activate", headers=self.headers,
                                    json={"code": self.make_code()})
        self.assertEqual(response.status_code, 200, response.get_json())
        status = self.client.get("/api/license/status", headers=self.headers)
        self.assertEqual(status.get_json()["status"], "active")
        self.assertIn("backup", status.get_json()["features"])

    def test_wrong_clinic_license_is_rejected(self):
        response = self.client.post("/api/license/activate", headers=self.headers,
                                    json={"code": self.make_code(clinic_id=999)})
        self.assertEqual(response.status_code, 400)

    def test_invalid_signature_is_rejected(self):
        response = self.client.post("/api/license/activate", headers=self.headers,
                                    json={"code": self.make_code(sign=False)})
        self.assertEqual(response.status_code, 400)


    def test_business_api_requires_active_license(self):
        response = self.client.get("/api/patients", headers=self.headers)
        self.assertEqual(response.status_code, 402)

    def test_business_api_checks_feature_entitlement(self):
        now = datetime.now(timezone.utc).replace(microsecond=0)
        payload = {
            "clinic_id": self.clinic_id,
            "license_id": "PATIENTS-ONLY",
            "issued_at": now.isoformat(),
            "expires_at": (now + timedelta(days=30)).isoformat(),
            "features": ["patients"]
        }
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        code = b64(raw) + "." + b64(self.private.sign(raw))
        activated = self.client.post("/api/license/activate", headers=self.headers,
                                     json={"code": code})
        self.assertEqual(activated.status_code, 200)
        self.assertEqual(self.client.get("/api/patients", headers=self.headers).status_code, 200)
        self.assertEqual(self.client.get("/api/invoices", headers=self.headers).status_code, 403)

    def test_expired_license_blocks_business_api(self):
        db = clinic_app.connect_db()
        expired = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
        db.execute("""
            INSERT INTO licenses(clinic_id,license_code_hash,status,expires_at,activated_at,license_payload)
            VALUES(?,?,'active',?,?,?)
        """, (self.clinic_id, "expired-hash", expired, clinic_app.now_utc(),
              json.dumps({"features": ["patients"]})))
        db.commit()
        db.close()
        response = self.client.get("/api/patients", headers=self.headers)
        self.assertEqual(response.status_code, 402)


if __name__ == "__main__":
    unittest.main()
