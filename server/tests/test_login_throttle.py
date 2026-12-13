import os
import tempfile
import unittest

from werkzeug.security import generate_password_hash

import app as clinic_app


class LoginThrottleTests(unittest.TestCase):
    def setUp(self):
        handle, self.path = tempfile.mkstemp(suffix=".db")
        os.close(handle)
        self.old_path = clinic_app.DB_PATH
        clinic_app.DB_PATH = self.path
        clinic_app.init_db()
        db = clinic_app.connect_db()
        clinic_id = db.execute(
            "INSERT INTO clinics(name,created_at) VALUES(?,?)",
            ("عيادة اختبار الدخول", clinic_app.now_utc())
        ).lastrowid
        db.execute("""
            INSERT INTO users(clinic_id,username,password_hash,role,display_name,created_at)
            VALUES(?,?,?,?,?,?)
        """, (clinic_id, "throttle-user", generate_password_hash("Correct-Password-12345"),
              "clinic_admin", "مدير الدخول", clinic_app.now_utc()))
        db.commit()
        db.close()
        self.client = clinic_app.app.test_client()

    def tearDown(self):
        clinic_app.DB_PATH = self.old_path
        for suffix in ("", "-wal", "-shm"):
            target = self.path + suffix
            if os.path.exists(target):
                os.remove(target)

    def test_five_failed_attempts_trigger_temporary_lockout(self):
        for _ in range(4):
            response = self.client.post("/api/auth/login", json={
                "username": "throttle-user", "password": "wrong-password"
            })
            self.assertEqual(response.status_code, 401)
        blocked = self.client.post("/api/auth/login", json={
            "username": "throttle-user", "password": "wrong-password"
        })
        self.assertEqual(blocked.status_code, 429)
        correct = self.client.post("/api/auth/login", json={
            "username": "throttle-user", "password": "Correct-Password-12345"
        })
        self.assertEqual(correct.status_code, 429)

    def test_successful_login_clears_prior_failed_attempts(self):
        for _ in range(3):
            self.client.post("/api/auth/login", json={
                "username": "throttle-user", "password": "wrong-password"
            })
        success = self.client.post("/api/auth/login", json={
            "username": "throttle-user", "password": "Correct-Password-12345"
        })
        self.assertEqual(success.status_code, 200)
        db = clinic_app.connect_db()
        row = db.execute(
            "SELECT 1 FROM login_attempts WHERE username=?",
            ("throttle-user",)
        ).fetchone()
        db.close()
        self.assertIsNone(row)


if __name__ == "__main__":
    unittest.main()
