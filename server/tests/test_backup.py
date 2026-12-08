import io
import os
import tempfile
import unittest

from cryptography.fernet import Fernet
from werkzeug.security import generate_password_hash

import app as clinic_app


class EncryptedBackupTests(unittest.TestCase):
    def setUp(self):
        handle, self.path = tempfile.mkstemp(suffix=".db")
        os.close(handle)
        self.old_path = clinic_app.DB_PATH
        self.old_key = os.environ.get("CLINIC_BACKUP_KEY")
        os.environ["CLINIC_BACKUP_KEY"] = Fernet.generate_key().decode("ascii")
        clinic_app.DB_PATH = self.path
        clinic_app.init_db()
        db = clinic_app.connect_db()
        self.clinic_id = db.execute(
            "INSERT INTO clinics(name,created_at) VALUES(?,?)",
            ("عيادة النسخ", clinic_app.now_utc())
        ).lastrowid
        db.execute("""
            INSERT INTO users(clinic_id,username,password_hash,role,display_name,created_at)
            VALUES(?,?,?,?,?,?)
        """, (self.clinic_id, "backup-admin",
              generate_password_hash("Backup-Password-12345"),
              "clinic_admin", "مدير النسخ", clinic_app.now_utc()))
        self.patient_id = db.execute("""
            INSERT INTO patients(clinic_id,full_name,created_at,updated_at)
            VALUES(?,?,?,?)
        """, (self.clinic_id, "مريض اختبار", clinic_app.now_utc(),
              clinic_app.now_utc())).lastrowid
        db.commit()
        db.close()
        self.client = clinic_app.app.test_client()
        login = self.client.post("/api/auth/login", json={
            "username": "backup-admin", "password": "Backup-Password-12345"
        })
        self.assertEqual(login.status_code, 200)
        self.headers = {"Authorization": "Bearer " + login.get_json()["token"]}

    def tearDown(self):
        clinic_app.DB_PATH = self.old_path
        if self.old_key is None:
            os.environ.pop("CLINIC_BACKUP_KEY", None)
        else:
            os.environ["CLINIC_BACKUP_KEY"] = self.old_key
        for suffix in ("", "-wal", "-shm"):
            target = self.path + suffix
            if os.path.exists(target):
                os.remove(target)

    def test_backup_is_encrypted_and_can_be_restored(self):
        response = self.client.get("/api/admin/backup", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("مريض اختبار".encode("utf-8"), response.data)
        db = clinic_app.connect_db()
        db.execute("DELETE FROM patients WHERE clinic_id = ?", (self.clinic_id,))
        db.commit()
        db.close()
        restored = self.client.post(
            "/api/admin/restore", headers=self.headers,
            data={"backup": (io.BytesIO(response.data), "clinic-backup.enc")},
            content_type="multipart/form-data"
        )
        self.assertEqual(restored.status_code, 200, restored.get_json())
        db = clinic_app.connect_db()
        row = db.execute("SELECT full_name FROM patients WHERE clinic_id = ?",
                         (self.clinic_id,)).fetchone()
        self.assertEqual(row["full_name"], "مريض اختبار")
        db.close()

    def test_restore_rejects_tampered_backup(self):
        response = self.client.post(
            "/api/admin/restore", headers=self.headers,
            data={"backup": (io.BytesIO(b"not-an-encrypted-backup"), "bad.enc")},
            content_type="multipart/form-data"
        )
        self.assertEqual(response.status_code, 400)

    def test_backup_requires_server_encryption_key(self):
        os.environ.pop("CLINIC_BACKUP_KEY", None)
        response = self.client.get("/api/admin/backup", headers=self.headers)
        self.assertEqual(response.status_code, 503)


if __name__ == "__main__":
    unittest.main()
