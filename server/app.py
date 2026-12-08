import hashlib
import os
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from functools import wraps

from flask import Flask, g, jsonify, request
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("CLINIC_DB_PATH", os.path.join(BASE_DIR, "clinic.db"))
TOKEN_DAYS = int(os.environ.get("CLINIC_TOKEN_DAYS", "7"))
ROLES = {"clinic_admin", "doctor", "receptionist"}

app = Flask(__name__)
app.config["JSON_AS_ASCII"] = False


def now_utc():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def connect_db():
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def init_db():
    db = connect_db()
    try:
        db.executescript("""
        PRAGMA journal_mode = WAL;
        CREATE TABLE IF NOT EXISTS clinics (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            clinic_id INTEGER NOT NULL REFERENCES clinics(id),
            username TEXT NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('clinic_admin','doctor','receptionist')),
            display_name TEXT NOT NULL,
            active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            UNIQUE(clinic_id, username)
        );
        CREATE UNIQUE INDEX IF NOT EXISTS idx_users_username_global ON users(username);
        CREATE TABLE IF NOT EXISTS auth_tokens (
            token_hash TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            expires_at TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS patients (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            clinic_id INTEGER NOT NULL REFERENCES clinics(id),
            full_name TEXT NOT NULL,
            phone TEXT NOT NULL DEFAULT '',
            birth_date TEXT,
            sex TEXT,
            notes TEXT NOT NULL DEFAULT '',
            created_by INTEGER REFERENCES users(id),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_patients_clinic_name
            ON patients(clinic_id, full_name);
        CREATE TABLE IF NOT EXISTS appointments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            clinic_id INTEGER NOT NULL REFERENCES clinics(id),
            patient_id INTEGER NOT NULL REFERENCES patients(id),
            doctor_id INTEGER REFERENCES users(id),
            starts_at TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'scheduled'
                CHECK(status IN ('scheduled','checked_in','completed','cancelled','no_show')),
            reason TEXT NOT NULL DEFAULT '',
            created_by INTEGER REFERENCES users(id),
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_appointments_clinic_date
            ON appointments(clinic_id, starts_at);
        CREATE TABLE IF NOT EXISTS visits (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            clinic_id INTEGER NOT NULL REFERENCES clinics(id),
            patient_id INTEGER NOT NULL REFERENCES patients(id),
            doctor_id INTEGER REFERENCES users(id),
            appointment_id INTEGER REFERENCES appointments(id),
            complaint TEXT NOT NULL DEFAULT '',
            diagnosis TEXT NOT NULL DEFAULT '',
            prescription TEXT NOT NULL DEFAULT '',
            visit_at TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS invoices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            clinic_id INTEGER NOT NULL REFERENCES clinics(id),
            patient_id INTEGER NOT NULL REFERENCES patients(id),
            invoice_number TEXT NOT NULL,
            subtotal_minor INTEGER NOT NULL DEFAULT 0,
            discount_minor INTEGER NOT NULL DEFAULT 0,
            total_minor INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'unpaid'
                CHECK(status IN ('unpaid','partially_paid','paid','void')),
            created_by INTEGER REFERENCES users(id),
            created_at TEXT NOT NULL,
            UNIQUE(clinic_id, invoice_number)
        );
        CREATE TABLE IF NOT EXISTS payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            clinic_id INTEGER NOT NULL REFERENCES clinics(id),
            invoice_id INTEGER NOT NULL REFERENCES invoices(id),
            amount_minor INTEGER NOT NULL CHECK(amount_minor > 0),
            method TEXT NOT NULL DEFAULT 'cash',
            reference TEXT NOT NULL DEFAULT '',
            received_by INTEGER REFERENCES users(id),
            paid_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS licenses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            clinic_id INTEGER NOT NULL UNIQUE REFERENCES clinics(id),
            license_code_hash TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            expires_at TEXT,
            activated_at TEXT
        );
        CREATE TABLE IF NOT EXISTS audit_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            clinic_id INTEGER NOT NULL REFERENCES clinics(id),
            user_id INTEGER REFERENCES users(id),
            action TEXT NOT NULL,
            entity_type TEXT NOT NULL,
            entity_id TEXT,
            created_at TEXT NOT NULL
        );
        """)
        db.commit()
    finally:
        db.close()


def json_error(message, status):
    return jsonify({"error": message}), status


def current_user():
    if hasattr(g, "user"):
        return g.user
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        g.user = None
        return None
    raw_token = header[7:].strip()
    if not raw_token:
        g.user = None
        return None
    digest = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    db = connect_db()
    try:
        row = db.execute("""
            SELECT u.id, u.clinic_id, u.username, u.role, u.display_name,
                   c.name AS clinic_name, c.active AS clinic_active,
                   u.active AS user_active, t.expires_at
            FROM auth_tokens t
            JOIN users u ON u.id = t.user_id
            JOIN clinics c ON c.id = u.clinic_id
            WHERE t.token_hash = ?
        """, (digest,)).fetchone()
    finally:
        db.close()
    if not row or not row["user_active"] or not row["clinic_active"]:
        g.user = None
        return None
    if row["expires_at"] <= now_utc():
        g.user = None
        return None
    g.user = row
    return row


def auth_required(roles=None):
    allowed = set(roles or ROLES)
    def decorator(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            user = current_user()
            if not user:
                return json_error("يلزم تسجيل الدخول", 401)
            if user["role"] not in allowed:
                return json_error("ليس لديك صلاحية لتنفيذ هذا الإجراء", 403)
            return fn(*args, **kwargs)
        return wrapped
    return decorator


def audit(db, user, action, entity_type, entity_id=None):
    db.execute("""
        INSERT INTO audit_logs (clinic_id, user_id, action, entity_type, entity_id, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (user["clinic_id"], user["id"], action, entity_type,
          str(entity_id) if entity_id is not None else None, now_utc()))


@app.get("/api/health")
def health():
    return jsonify({"status": "ok", "service": "clinic-api"})


@app.post("/api/auth/login")
def login():
    data = request.get_json(silent=True) or {}
    username = str(data.get("username", "")).strip()
    password = str(data.get("password", ""))
    if not username or not password:
        return json_error("اسم المستخدم وكلمة المرور مطلوبان", 400)
    db = connect_db()
    try:
        row = db.execute("""
            SELECT u.*, c.active AS clinic_active, c.name AS clinic_name
            FROM users u JOIN clinics c ON c.id = u.clinic_id
            WHERE u.username = ? AND u.active = 1 AND c.active = 1
        """, (username,)).fetchall()
        # Usernames are unique inside a clinic. Require an unambiguous match
        # until the login screen supports a clinic code/slug.
        matches = [r for r in row if check_password_hash(r["password_hash"], password)]
        if len(matches) != 1:
            return json_error("بيانات الدخول غير صحيحة", 401)
        user = matches[0]
        token = secrets.token_urlsafe(36)
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        expires = (datetime.now(timezone.utc) + timedelta(days=TOKEN_DAYS)).replace(microsecond=0).isoformat()
        db.execute("INSERT INTO auth_tokens(token_hash,user_id,expires_at,created_at) VALUES(?,?,?,?)",
                   (digest, user["id"], expires, now_utc()))
        audit(db, user, "login", "user", user["id"])
        db.commit()
        return jsonify({
            "token": token,
            "expires_at": expires,
            "user": {"id": user["id"], "username": user["username"],
                     "display_name": user["display_name"], "role": user["role"]},
            "clinic": {"id": user["clinic_id"], "name": user["clinic_name"]}
        })
    finally:
        db.close()


@app.post("/api/auth/logout")
@auth_required()
def logout():
    header = request.headers.get("Authorization", "")
    raw_token = header[7:].strip()
    digest = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    db = connect_db()
    try:
        db.execute("DELETE FROM auth_tokens WHERE token_hash = ?", (digest,))
        audit(db, g.user, "logout", "user", g.user["id"])
        db.commit()
    finally:
        db.close()
    return jsonify({"ok": True})


@app.get("/api/auth/me")
@auth_required()
def me():
    return jsonify({
        "user": {"id": g.user["id"], "username": g.user["username"],
                 "display_name": g.user["display_name"], "role": g.user["role"]},
        "clinic": {"id": g.user["clinic_id"], "name": g.user["clinic_name"]}
    })


@app.post("/api/users")
@auth_required({"clinic_admin"})
def create_user():
    data = request.get_json(silent=True) or {}
    username = str(data.get("username", "")).strip()
    display_name = str(data.get("display_name", "")).strip()
    password = str(data.get("password", ""))
    role = str(data.get("role", ""))
    if not username or len(username) > 80 or not display_name or len(display_name) > 160:
        return json_error("اسم المستخدم والاسم الظاهر مطلوبان", 400)
    if role not in {"doctor", "receptionist"}:
        return json_error("الدور يجب أن يكون طبيباً أو استقبالاً", 400)
    if len(password) < 12:
        return json_error("كلمة المرور يجب ألا تقل عن 12 حرفاً", 400)
    db = connect_db()
    try:
        cur = db.execute("""
            INSERT INTO users(clinic_id,username,password_hash,role,display_name,created_at)
            VALUES(?,?,?,?,?,?)
        """, (g.user["clinic_id"], username, generate_password_hash(password),
              role, display_name, now_utc()))
        audit(db, g.user, "create", "user", cur.lastrowid)
        db.commit()
        return jsonify({"id": cur.lastrowid, "username": username,
                        "display_name": display_name, "role": role}), 201
    except sqlite3.IntegrityError:
        db.rollback()
        return json_error("اسم المستخدم مستخدم بالفعل", 409)
    finally:
        db.close()


@app.get("/api/patients")
@auth_required()
def list_patients():
    term = request.args.get("q", "").strip()
    db = connect_db()
    try:
        rows = db.execute("""
            SELECT id, full_name, phone, birth_date, sex, created_at, updated_at
            FROM patients
            WHERE clinic_id = ? AND (? = '' OR full_name LIKE ? OR phone LIKE ?)
            ORDER BY full_name LIMIT 200
        """, (g.user["clinic_id"], term, f"%{term}%", f"%{term}%")).fetchall()
        return jsonify({"items": [dict(r) for r in rows]})
    finally:
        db.close()


@app.post("/api/patients")
@auth_required({"clinic_admin", "doctor", "receptionist"})
def create_patient():
    data = request.get_json(silent=True) or {}
    name = str(data.get("full_name", "")).strip()
    phone = str(data.get("phone", "")).strip()
    if not name or len(name) > 160 or len(phone) > 40:
        return json_error("اسم المريض مطلوب، وتأكد من طول البيانات", 400)
    db = connect_db()
    try:
        cur = db.execute("""
            INSERT INTO patients(clinic_id,full_name,phone,birth_date,sex,notes,created_by,created_at,updated_at)
            VALUES(?,?,?,?,?,?,?,?,?)
        """, (g.user["clinic_id"], name, phone, data.get("birth_date"),
              data.get("sex"), "", g.user["id"], now_utc(), now_utc()))
        audit(db, g.user, "create", "patient", cur.lastrowid)
        db.commit()
        return jsonify({"id": cur.lastrowid, "full_name": name, "phone": phone}), 201
    finally:
        db.close()


@app.get("/api/appointments")
@auth_required()
def list_appointments():
    db = connect_db()
    try:
        rows = db.execute("""
            SELECT a.id, a.patient_id, p.full_name AS patient_name, a.doctor_id,
                   a.starts_at, a.status, a.reason
            FROM appointments a
            JOIN patients p ON p.id = a.patient_id AND p.clinic_id = a.clinic_id
            WHERE a.clinic_id = ?
            ORDER BY a.starts_at LIMIT 500
        """, (g.user["clinic_id"],)).fetchall()
        return jsonify({"items": [dict(r) for r in rows]})
    finally:
        db.close()


@app.post("/api/appointments")
@auth_required({"clinic_admin", "doctor", "receptionist"})
def create_appointment():
    data = request.get_json(silent=True) or {}
    patient_id = data.get("patient_id")
    starts_at = str(data.get("starts_at", "")).strip()
    if not isinstance(patient_id, int) or not starts_at:
        return json_error("المريض وموعد الحجز مطلوبان", 400)
    db = connect_db()
    try:
        patient = db.execute(
            "SELECT id FROM patients WHERE id = ? AND clinic_id = ?",
            (patient_id, g.user["clinic_id"])
        ).fetchone()
        if not patient:
            return json_error("المريض غير موجود في هذه العيادة", 404)
        doctor_id = data.get("doctor_id")
        if doctor_id is not None:
            doctor = db.execute("""
                SELECT id FROM users WHERE id = ? AND clinic_id = ?
                AND role IN ('clinic_admin','doctor') AND active = 1
            """, (doctor_id, g.user["clinic_id"])).fetchone()
            if not doctor:
                return json_error("الطبيب المحدد غير صالح لهذه العيادة", 400)
        cur = db.execute("""
            INSERT INTO appointments(clinic_id,patient_id,doctor_id,starts_at,reason,created_by,created_at)
            VALUES(?,?,?,?,?,?,?)
        """, (g.user["clinic_id"], patient_id, doctor_id, starts_at,
              str(data.get("reason", ""))[:500], g.user["id"], now_utc()))
        audit(db, g.user, "create", "appointment", cur.lastrowid)
        db.commit()
        return jsonify({"id": cur.lastrowid, "status": "scheduled"}), 201
    finally:
        db.close()


@app.cli.command("init-db")
def init_db_command():
    init_db()
    print("Database initialized.")


@app.cli.command("create-admin")
def create_admin_command():
    import getpass
    clinic_name = input("Clinic name: ").strip()
    username = input("Admin username: ").strip()
    display_name = input("Admin display name: ").strip() or username
    password = getpass.getpass("Admin password (12+ characters): ")
    if not clinic_name or not username or len(password) < 12:
        raise SystemExit("Clinic name, username, and a 12+ character password are required.")
    init_db()
    db = connect_db()
    try:
        cur = db.execute("INSERT INTO clinics(name,created_at) VALUES(?,?)",
                         (clinic_name, now_utc()))
        clinic_id = cur.lastrowid
        db.execute("""
            INSERT INTO users(clinic_id,username,password_hash,role,display_name,created_at)
            VALUES(?,?,?,?,?,?)
        """, (clinic_id, username, generate_password_hash(password), "clinic_admin",
              display_name, now_utc()))
        db.commit()
        print(f"Created clinic {clinic_id} and its administrator.")
    except sqlite3.IntegrityError as exc:
        db.rollback()
        raise SystemExit(f"Could not create administrator: {exc}")
    finally:
        db.close()


if __name__ == "__main__":
    init_db()
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "5000")), debug=False)
