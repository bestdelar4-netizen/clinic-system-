import base64
import io
import json
import os
import tempfile
import unittest

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from datetime import datetime, timedelta, timezone
from werkzeug.security import generate_password_hash

import app as clinic_app


class EncryptedBackupTests(unittest.TestCase):
    def setUp(self):
        handle, self.path = tempfile.mkstemp(suffix=".db")
        os.close(handle)
        self.old_path = clinic_app.DB_PATH
        self.old_key = os.environ.get("CLINIC_BACKUP_KEY")
        self.old_public = os.environ.get("CLINIC_LICENSE_PUBLIC_KEY")
        os.environ["CLINIC_BACKUP_KEY"] = Fernet.generate_key().decode("ascii")
        self.license_private = Ed25519PrivateKey.generate()
        public = self.license_private.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw
        )
        os.environ["CLINIC_LICENSE_PUBLIC_KEY"] = base64.urlsafe_b64encode(public).decode("ascii").rstrip("=")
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
        now = datetime.now(timezone.utc).replace(microsecond=0)
        payload = {
            "clinic_id": self.clinic_id, "license_id": "BACKUP-TEST",
            "issued_at": now.isoformat(),
            "expires_at": (now + timedelta(days=30)).isoformat(),
            "features": ["backup"]
        }
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        code = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=") + "." + base64.urlsafe_b64encode(self.license_private.sign(raw)).decode("ascii").rstrip("=")
        activated = self.client.post("/api/license/activate", headers=self.headers, json={"code": code})
        self.assertEqual(activated.status_code, 200, activated.get_json())

    def tearDown(self):
        clinic_app.DB_PATH = self.old_path
        if self.old_key is None:
            os.environ.pop("CLINIC_BACKUP_KEY", None)
        else:
            os.environ["CLINIC_BACKUP_KEY"] = self.old_key
        if self.old_public is None:
            os.environ.pop("CLINIC_LICENSE_PUBLIC_KEY", None)
        else:
            os.environ["CLINIC_LICENSE_PUBLIC_KEY"] = self.old_public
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
        self.assertEqual(self.client.get("/api/auth/me", headers=self.headers).status_code, 401)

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


    def test_restore_rejects_backup_without_active_clinic_admin(self):
        response = self.client.get("/api/admin/backup", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        cipher = Fernet(os.environ["CLINIC_BACKUP_KEY"].encode("ascii"))
        payload = json.loads(cipher.decrypt(response.data).decode("utf-8"))
        payload["tables"]["users"] = []
        invalid_backup = cipher.encrypt(json.dumps(payload).encode("utf-8"))
        restored = self.client.post(
            "/api/admin/restore", headers=self.headers,
            data={"backup": (io.BytesIO(invalid_backup), "no-admin.enc")},
            content_type="multipart/form-data"
        )
        self.assertEqual(restored.status_code, 400)
        db = clinic_app.connect_db()
        count = db.execute("SELECT COUNT(*) AS n FROM users WHERE clinic_id=?",
                           (self.clinic_id,)).fetchone()["n"]
        db.close()
        self.assertEqual(count, 1)


if __name__ == "__main__":
    unittest.main()
