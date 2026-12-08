from __future__ import annotations

import getpass
import json
import os
import secrets
import sys
import threading
import time
import webbrowser
from pathlib import Path

from cryptography.fernet import Fernet
from waitress import serve

if getattr(sys, "frozen", False):
    BUNDLE_DIR = Path(sys._MEIPASS)
else:
    BUNDLE_DIR = Path(__file__).resolve().parents[1]

# Make the project package importable when running the launcher from source.
sys.path.insert(0, str(BUNDLE_DIR))

# Keep mutable clinic data outside the installation directory so upgrades
# cannot overwrite the database.
APP_DATA = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "ClinicPro"
APP_DATA.mkdir(parents=True, exist_ok=True)
DB_PATH = APP_DATA / "clinic.db"
CONFIG_PATH = APP_DATA / "settings.json"
os.environ["CLINIC_DB_PATH"] = str(DB_PATH)
os.environ["CLINIC_WEB_DIR"] = str(BUNDLE_DIR / "web")

if CONFIG_PATH.exists():
    try:
        settings = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        if not isinstance(settings, dict):
            settings = {}
    except (OSError, json.JSONDecodeError):
        settings = {}
else:
    settings = {}

# Generate a persistent per-installation backup key when one is not configured.
if not settings.get("backup_key"):
    settings["backup_key"] = Fernet.generate_key().decode("ascii")
    CONFIG_PATH.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")
os.environ.setdefault("CLINIC_BACKUP_KEY", settings["backup_key"])
if settings.get("license_public_key"):
    os.environ.setdefault("CLINIC_LICENSE_PUBLIC_KEY", settings["license_public_key"])

# Import only after selecting the writable database location.
import app as server_module  # noqa: E402

app = server_module.app
init_db = server_module.init_db
connect_db = server_module.connect_db
generate_password_hash = server_module.generate_password_hash
now_utc = server_module.now_utc

HOST = "127.0.0.1"
PORT = 8765
URL = f"http://{HOST}:{PORT}/"


def create_first_admin() -> None:
    db = connect_db()
    try:
        count = db.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]
    finally:
        db.close()
    if count:
        return

    print("\nClinic Pro - first-time setup")
    print("Create the first clinic administrator. Password must be at least 12 characters.")
    clinic_name = input("Clinic name: ").strip()
    username = input("Admin username: ").strip()
    display_name = input("Admin display name: ").strip() or username
    password = getpass.getpass("Admin password: ")
    if not clinic_name or not username or len(password) < 12:
        raise SystemExit("Setup cancelled: clinic, username and a 12+ character password are required.")

    db = connect_db()
    try:
        cursor = db.execute(
            "INSERT INTO clinics(name, created_at) VALUES(?, ?)",
            (clinic_name, now_utc()),
        )
        db.execute(
            """INSERT INTO users(clinic_id, username, password_hash, role, display_name, created_at)
               VALUES(?, ?, ?, 'clinic_admin', ?, ?)""",
            (cursor.lastrowid, username, generate_password_hash(password), display_name, now_utc()),
        )
        db.commit()
        print("Administrator account created.")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def open_browser() -> None:
    time.sleep(1.2)
    webbrowser.open(URL)


def main() -> None:
    init_db()
    create_first_admin()
    print("\nClinic Pro is running locally.")
    print(f"Open: {URL}")
    print(f"Clinic data: {APP_DATA}")
    print("Keep this window open while using the application. Press Ctrl+C to stop.")
    threading.Thread(target=open_browser, daemon=True).start()
    try:
        serve(app, host=HOST, port=PORT, threads=8, channel_timeout=30)
    except KeyboardInterrupt:
        print("\nClinic Pro stopped.")


if __name__ == "__main__":
    main()
