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


class BillingApiTests(unittest.TestCase):
    def setUp(self):
        handle, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(handle)
        self.old_db_path = clinic_app.DB_PATH
        self.old_public_key = os.environ.get("CLINIC_LICENSE_PUBLIC_KEY")
        self.license_private = Ed25519PrivateKey.generate()
        public = self.license_private.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw
        )
        os.environ["CLINIC_LICENSE_PUBLIC_KEY"] = base64.urlsafe_b64encode(public).decode("ascii").rstrip("=")
        clinic_app.DB_PATH = self.db_path
        clinic_app.init_db()
        db = clinic_app.connect_db()
        cur = db.execute("INSERT INTO clinics(name, created_at) VALUES(?, ?)",
                         ("عيادة الاختبار", clinic_app.now_utc()))
        self.clinic_id = cur.lastrowid
        cur = db.execute("""
            INSERT INTO users(clinic_id, username, password_hash, role, display_name, created_at)
            VALUES(?,?,?,?,?,?)
        """, (self.clinic_id, "admin-test", generate_password_hash("Strong-Test-Password-123"),
              "clinic_admin", "مدير الاختبار", clinic_app.now_utc()))
        self.user_id = cur.lastrowid
        cur = db.execute("""
            INSERT INTO patients(clinic_id, full_name, phone, created_at, updated_at)
            VALUES(?,?,?,?,?)
        """, (self.clinic_id, "مريض الاختبار", "", clinic_app.now_utc(), clinic_app.now_utc()))
        self.patient_id = cur.lastrowid
        db.commit()
        db.close()
        self.client = clinic_app.app.test_client()
        response = self.client.post("/api/auth/login", json={
            "username": "admin-test", "password": "Strong-Test-Password-123"
        })
        self.assertEqual(response.status_code, 200)
        self.headers = {"Authorization": "Bearer " + response.get_json()["token"]}
        now = datetime.now(timezone.utc).replace(microsecond=0)
        payload = {
            "clinic_id": self.clinic_id, "license_id": "BILLING-TEST",
            "issued_at": now.isoformat(),
            "expires_at": (now + timedelta(days=30)).isoformat(),
            "features": ["patients", "appointments", "visits", "invoices",
                         "reports", "backup", "staff"]
        }
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        code = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=") + "." + base64.urlsafe_b64encode(self.license_private.sign(raw)).decode("ascii").rstrip("=")
        activated = self.client.post("/api/license/activate", headers=self.headers, json={"code": code})
        self.assertEqual(activated.status_code, 200, activated.get_json())

    def tearDown(self):
        clinic_app.DB_PATH = self.old_db_path
        if self.old_public_key is None:
            os.environ.pop("CLINIC_LICENSE_PUBLIC_KEY", None)
        else:
            os.environ["CLINIC_LICENSE_PUBLIC_KEY"] = self.old_public_key
        if os.path.exists(self.db_path):
            os.remove(self.db_path)
        for suffix in ("-wal", "-shm"):
            path = self.db_path + suffix
            if os.path.exists(path):
                os.remove(path)

    def create_invoice(self):
        return self.client.post("/api/invoices", headers=self.headers, json={
            "patient_id": self.patient_id,
            "items": [
                {"description": "كشف", "quantity_milli": 1000, "unit_price_minor": 25000},
                {"description": "خدمة", "quantity_milli": 1500, "unit_price_minor": 10000}
            ],
            "discount_minor": 500
        })

    def test_dashboard_is_served_by_flask(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Clinic Pro", response.data)
        response.close()

    def test_admin_can_list_only_safe_user_fields(self):
        response = self.client.get("/api/users", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["items"][0]["username"], "admin-test")
        self.assertNotIn("password_hash", response.get_json()["items"][0])

    def test_invoice_calculates_minor_units_and_items(self):
        response = self.create_invoice()
        self.assertEqual(response.status_code, 201, response.get_json())
        invoice = response.get_json()
        self.assertEqual(invoice["subtotal_minor"], 40000)
        self.assertEqual(invoice["discount_minor"], 500)
        self.assertEqual(invoice["total_minor"], 39500)
        self.assertEqual(invoice["remaining_minor"], 39500)
        self.assertEqual(len(invoice["items"]), 2)

    def test_partial_then_full_payment(self):
        invoice = self.create_invoice().get_json()
        first = self.client.post(
            f"/api/invoices/{invoice['id']}/payments", headers=self.headers,
            json={"amount_minor": 15000, "method": "cash"}
        )
        self.assertEqual(first.status_code, 201, first.get_json())
        self.assertEqual(first.get_json()["status"], "partially_paid")
        self.assertEqual(first.get_json()["remaining_minor"], 24500)

        second = self.client.post(
            f"/api/invoices/{invoice['id']}/payments", headers=self.headers,
            json={"amount_minor": 24500, "method": "wallet"}
        )
        self.assertEqual(second.status_code, 201, second.get_json())
        self.assertEqual(second.get_json()["status"], "paid")
        self.assertEqual(second.get_json()["remaining_minor"], 0)

    def test_rejects_overpayment_and_invalid_amount(self):
        invoice = self.create_invoice().get_json()
        over = self.client.post(
            f"/api/invoices/{invoice['id']}/payments", headers=self.headers,
            json={"amount_minor": 39501}
        )
        self.assertEqual(over.status_code, 400)
        invalid = self.client.post(
            f"/api/invoices/{invoice['id']}/payments", headers=self.headers,
            json={"amount_minor": True}
        )
        self.assertEqual(invalid.status_code, 400)

    def test_invoice_is_scoped_to_authenticated_clinic(self):
        invoice = self.create_invoice().get_json()
        db = clinic_app.connect_db()
        cur = db.execute("INSERT INTO clinics(name, created_at) VALUES(?, ?)",
                         ("عيادة أخرى", clinic_app.now_utc()))
        other_clinic = cur.lastrowid
        cur = db.execute("""
            INSERT INTO users(clinic_id, username, password_hash, role, display_name, created_at)
            VALUES(?,?,?,?,?,?)
        """, (other_clinic, "other-admin", generate_password_hash("Other-Password-12345"),
              "clinic_admin", "مدير آخر", clinic_app.now_utc()))
        db.execute("""
            INSERT INTO patients(clinic_id, full_name, created_at, updated_at)
            VALUES(?,?,?,?)
        """, (other_clinic, "مريض آخر", clinic_app.now_utc(), clinic_app.now_utc()))
        db.commit()
        db.close()
        other_login = self.client.post("/api/auth/login", json={
            "username": "other-admin", "password": "Other-Password-12345"
        })
        self.assertEqual(other_login.status_code, 200)
        other_headers = {"Authorization": "Bearer " + other_login.get_json()["token"]}
        now = datetime.now(timezone.utc).replace(microsecond=0)
        other_payload = {
            "clinic_id": other_clinic, "license_id": "OTHER-CLINIC-TEST",
            "issued_at": now.isoformat(),
            "expires_at": (now + timedelta(days=30)).isoformat(),
            "features": ["invoices"]
        }
        other_raw = json.dumps(other_payload, sort_keys=True, separators=(",", ":")).encode()
        other_code = base64.urlsafe_b64encode(other_raw).decode("ascii").rstrip("=") + "." + base64.urlsafe_b64encode(self.license_private.sign(other_raw)).decode("ascii").rstrip("=")
        activation = self.client.post("/api/license/activate", headers=other_headers,
                                      json={"code": other_code})
        self.assertEqual(activation.status_code, 200, activation.get_json())
        response = self.client.get(f"/api/invoices/{invoice['id']}", headers=other_headers)
        self.assertEqual(response.status_code, 404)

    def test_financial_report_and_role_protection(self):
        invoice = self.create_invoice().get_json()
        payment = self.client.post(
            f"/api/invoices/{invoice['id']}/payments", headers=self.headers,
            json={"amount_minor": 10000}
        )
        self.assertEqual(payment.status_code, 201)
        report = self.client.get("/api/reports/financial", headers=self.headers)
        self.assertEqual(report.status_code, 200)
        self.assertEqual(report.get_json()["payments"]["total_minor"], 10000)
        bad_date = self.client.get("/api/reports/financial?date=tomorrow", headers=self.headers)
        self.assertEqual(bad_date.status_code, 400)


if __name__ == "__main__":
    unittest.main()
