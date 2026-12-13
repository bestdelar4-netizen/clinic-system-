import base64
import hashlib
import json
import os
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from functools import wraps

from flask import Flask, g, jsonify, request, send_file, send_from_directory
from werkzeug.security import check_password_hash, generate_password_hash
from cryptography.fernet import Fernet, InvalidToken
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.environ.get("CLINIC_WEB_DIR", os.path.abspath(os.path.join(BASE_DIR, "..", "web")))
DB_PATH = os.environ.get("CLINIC_DB_PATH", os.path.join(BASE_DIR, "clinic.db"))
TOKEN_DAYS = int(os.environ.get("CLINIC_TOKEN_DAYS", "7"))
ROLES = {"clinic_admin", "doctor", "receptionist"}
LICENSE_FEATURES = {"patients", "appointments", "visits", "invoices", "reports", "backup", "staff"}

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
        CREATE TABLE IF NOT EXISTS login_attempts (
            username TEXT NOT NULL,
            remote_addr TEXT NOT NULL,
            failures INTEGER NOT NULL DEFAULT 0,
            window_started_at TEXT NOT NULL,
            blocked_until TEXT,
            PRIMARY KEY(username, remote_addr)
        );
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
        CREATE TABLE IF NOT EXISTS invoice_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            clinic_id INTEGER NOT NULL REFERENCES clinics(id),
            invoice_id INTEGER NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
            description TEXT NOT NULL,
            quantity_milli INTEGER NOT NULL CHECK(quantity_milli > 0),
            unit_price_minor INTEGER NOT NULL CHECK(unit_price_minor >= 0),
            line_total_minor INTEGER NOT NULL CHECK(line_total_minor >= 0)
        );
        CREATE INDEX IF NOT EXISTS idx_invoice_items_invoice
            ON invoice_items(clinic_id, invoice_id);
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

        # Additive migration for signed offline license payloads.
        license_columns = {row["name"] for row in db.execute("PRAGMA table_info(licenses)")}
        if "license_payload" not in license_columns:
            db.execute("ALTER TABLE licenses ADD COLUMN license_payload TEXT NOT NULL DEFAULT '{}'")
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



def license_required(feature):
    """Require a currently valid clinic license containing one feature."""
    if feature not in LICENSE_FEATURES:
        raise ValueError("Unknown license feature")

    def decorator(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            db = connect_db()
            try:
                row = db.execute(
                    "SELECT status, expires_at, license_payload FROM licenses WHERE clinic_id=?",
                    (g.user["clinic_id"],)
                ).fetchone()
            finally:
                db.close()
            if not row or row["status"] != "active" or not row["expires_at"] or row["expires_at"] <= now_utc():
                return json_error("العيادة غير مفعلة أو انتهت صلاحية الترخيص. أدخل كود تفعيل صالحاً للمتابعة.", 402)
            try:
                payload = json.loads(row["license_payload"] or "{}")
                features = payload.get("features", [])
            except (json.JSONDecodeError, AttributeError):
                features = []
            if feature not in features:
                return json_error("هذه الميزة غير متاحة في ترخيص العيادة الحالي", 403)
            return fn(*args, **kwargs)
        return wrapped
    return decorator


def audit(db, user, action, entity_type, entity_id=None):
    db.execute("""
        INSERT INTO audit_logs (clinic_id, user_id, action, entity_type, entity_id, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (user["clinic_id"], user["id"], action, entity_type,
          str(entity_id) if entity_id is not None else None, now_utc()))


@app.get("/clinic-pro-icon.svg")
def clinic_pro_icon():
    return send_from_directory(WEB_DIR, "clinic-pro-icon.svg", mimetype="image/svg+xml")


@app.get("/manifest.webmanifest")
def web_manifest():
    return send_from_directory(WEB_DIR, "manifest.webmanifest", mimetype="application/manifest+json")


@app.get("/")
def web_app():
    return send_from_directory(WEB_DIR, "index.html")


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
    remote_addr = request.remote_addr or "unknown"
    db = connect_db()
    try:
        attempt = db.execute("""
            SELECT failures, window_started_at, blocked_until
            FROM login_attempts WHERE username=? AND remote_addr=?
        """, (username, remote_addr)).fetchone()
        now_dt = datetime.now(timezone.utc).replace(microsecond=0)
        if attempt and attempt["blocked_until"] and attempt["blocked_until"] > now_dt.isoformat():
            return json_error("تم إيقاف محاولات الدخول مؤقتاً بسبب تكرار كلمة المرور الخاطئة. حاول بعد 15 دقيقة.", 429)
        row = db.execute("""
            SELECT u.*, c.active AS clinic_active, c.name AS clinic_name
            FROM users u JOIN clinics c ON c.id = u.clinic_id
            WHERE u.username = ? AND u.active = 1 AND c.active = 1
        """, (username,)).fetchall()
        # Usernames are unique inside a clinic. Require an unambiguous match
        # until the login screen supports a clinic code/slug.
        matches = [r for r in row if check_password_hash(r["password_hash"], password)]
        if len(matches) != 1:
            window_start = now_dt
            failures = 1
            if attempt:
                previous_start = datetime.fromisoformat(attempt["window_started_at"])
                if now_dt - previous_start < timedelta(minutes=15):
                    window_start = previous_start
                    failures = int(attempt["failures"]) + 1
            blocked_until = (now_dt + timedelta(minutes=15)).isoformat() if failures >= 5 else None
            db.execute("""
                INSERT INTO login_attempts(username,remote_addr,failures,window_started_at,blocked_until)
                VALUES(?,?,?,?,?)
                ON CONFLICT(username,remote_addr) DO UPDATE SET
                    failures=excluded.failures,
                    window_started_at=excluded.window_started_at,
                    blocked_until=excluded.blocked_until
            """, (username, remote_addr, failures, window_start.isoformat(), blocked_until))
            db.commit()
            if blocked_until:
                return json_error("تم إيقاف محاولات الدخول مؤقتاً بسبب تكرار كلمة المرور الخاطئة. حاول بعد 15 دقيقة.", 429)
            return json_error("بيانات الدخول غير صحيحة", 401)
        user = matches[0]
        db.execute("DELETE FROM login_attempts WHERE username=? AND remote_addr=?",
                   (username, remote_addr))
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


@app.get("/api/users")
@auth_required({"clinic_admin"})
@license_required("staff")
def list_users():
    db = connect_db()
    try:
        rows = db.execute("""
            SELECT id, username, display_name, role, active, created_at
            FROM users WHERE clinic_id = ? ORDER BY role, display_name
        """, (g.user["clinic_id"],)).fetchall()
        return jsonify({"items": [dict(row) for row in rows]})
    finally:
        db.close()


@app.post("/api/users")
@auth_required({"clinic_admin"})
@license_required("staff")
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


@app.get("/api/doctors")
@auth_required()
@license_required("appointments")
def list_doctors():
    db = connect_db()
    try:
        rows = db.execute("""
            SELECT id, display_name
            FROM users
            WHERE clinic_id = ? AND role = 'doctor' AND active = 1
            ORDER BY display_name
        """, (g.user["clinic_id"],)).fetchall()
        return jsonify({"items": [dict(row) for row in rows]})
    finally:
        db.close()


@app.get("/api/patients")
@auth_required()
@license_required("patients")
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
@license_required("patients")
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
@license_required("appointments")
def list_appointments():
    db = connect_db()
    try:
        rows = db.execute("""
            SELECT a.id, a.patient_id, p.full_name AS patient_name, a.doctor_id,
                   d.display_name AS doctor_name, a.starts_at, a.status, a.reason
            FROM appointments a
            JOIN patients p ON p.id = a.patient_id AND p.clinic_id = a.clinic_id
            LEFT JOIN users d ON d.id = a.doctor_id AND d.clinic_id = a.clinic_id
            WHERE a.clinic_id = ?
              AND (? != 'doctor' OR a.doctor_id = ?)
            ORDER BY a.starts_at LIMIT 500
        """, (g.user["clinic_id"], g.user["role"], g.user["id"])).fetchall()
        return jsonify({"items": [dict(r) for r in rows]})
    finally:
        db.close()


@app.post("/api/appointments")
@auth_required({"clinic_admin", "doctor", "receptionist"})
@license_required("appointments")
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
        if g.user["role"] == "doctor":
            if doctor_id is not None and doctor_id != g.user["id"]:
                return json_error("لا يمكن للطبيب حجز موعد لطبيب آخر", 403)
            doctor_id = g.user["id"]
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


# Billing uses integer minor currency units (for EGP: piastres) to avoid
# floating-point rounding errors. Quantity is stored in thousandths.
def _valid_positive_int(value):
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _invoice_payload(db, invoice_id, clinic_id):
    invoice = db.execute("""
        SELECT i.id, i.invoice_number, i.patient_id, p.full_name AS patient_name,
               i.subtotal_minor, i.discount_minor, i.total_minor, i.status,
               i.created_at,
               COALESCE(SUM(pay.amount_minor), 0) AS paid_minor
        FROM invoices i
        JOIN patients p ON p.id = i.patient_id AND p.clinic_id = i.clinic_id
        LEFT JOIN payments pay ON pay.invoice_id = i.id AND pay.clinic_id = i.clinic_id
        WHERE i.id = ? AND i.clinic_id = ?
        GROUP BY i.id
    """, (invoice_id, clinic_id)).fetchone()
    if not invoice:
        return None
    result = dict(invoice)
    result["remaining_minor"] = result["total_minor"] - result["paid_minor"]
    result["items"] = [dict(row) for row in db.execute("""
        SELECT id, description, quantity_milli, unit_price_minor, line_total_minor
        FROM invoice_items WHERE invoice_id = ? AND clinic_id = ? ORDER BY id
    """, (invoice_id, clinic_id)).fetchall()]
    result["payments"] = [dict(row) for row in db.execute("""
        SELECT id, amount_minor, method, reference, paid_at
        FROM payments WHERE invoice_id = ? AND clinic_id = ? ORDER BY paid_at, id
    """, (invoice_id, clinic_id)).fetchall()]
    return result


@app.get("/api/invoices")
@auth_required()
@license_required("invoices")
def list_invoices():
    db = connect_db()
    try:
        rows = db.execute("""
            SELECT i.id, i.invoice_number, i.patient_id, p.full_name AS patient_name,
                   i.subtotal_minor, i.discount_minor, i.total_minor, i.status,
                   i.created_at, COALESCE(SUM(pay.amount_minor), 0) AS paid_minor
            FROM invoices i
            JOIN patients p ON p.id = i.patient_id AND p.clinic_id = i.clinic_id
            LEFT JOIN payments pay ON pay.invoice_id = i.id AND pay.clinic_id = i.clinic_id
            WHERE i.clinic_id = ?
            GROUP BY i.id ORDER BY i.id DESC LIMIT 300
        """, (g.user["clinic_id"],)).fetchall()
        items = []
        for row in rows:
            item = dict(row)
            item["remaining_minor"] = item["total_minor"] - item["paid_minor"]
            items.append(item)
        return jsonify({"items": items})
    finally:
        db.close()


@app.get("/api/invoices/<int:invoice_id>")
@auth_required()
@license_required("invoices")
def get_invoice(invoice_id):
    db = connect_db()
    try:
        invoice = _invoice_payload(db, invoice_id, g.user["clinic_id"])
        if not invoice:
            return json_error("الفاتورة غير موجودة", 404)
        return jsonify(invoice)
    finally:
        db.close()


@app.post("/api/invoices")
@auth_required({"clinic_admin", "doctor", "receptionist"})
@license_required("invoices")
def create_invoice():
    data = request.get_json(silent=True) or {}
    patient_id = data.get("patient_id")
    raw_items = data.get("items")
    discount = data.get("discount_minor", 0)
    if not _valid_positive_int(patient_id):
        return json_error("رقم المريض غير صالح", 400)
    if not isinstance(raw_items, list) or not raw_items or len(raw_items) > 50:
        return json_error("الفاتورة يجب أن تحتوي من بند واحد إلى 50 بنداً", 400)
    if not isinstance(discount, int) or isinstance(discount, bool) or discount < 0:
        return json_error("قيمة الخصم غير صالحة", 400)

    normalized = []
    subtotal = 0
    for item in raw_items:
        if not isinstance(item, dict):
            return json_error("بيانات أحد البنود غير صالحة", 400)
        description = str(item.get("description", "")).strip()
        quantity = item.get("quantity_milli", 1000)
        unit_price = item.get("unit_price_minor")
        if (not description or len(description) > 200
                or not _valid_positive_int(quantity)
                or not isinstance(unit_price, int) or isinstance(unit_price, bool)
                or unit_price < 0):
            return json_error("راجع اسم البند والكمية والسعر", 400)
        line_total = (quantity * unit_price + 500) // 1000
        subtotal += line_total
        normalized.append((description, quantity, unit_price, line_total))
    if discount > subtotal:
        return json_error("الخصم لا يمكن أن يتجاوز إجمالي الفاتورة", 400)

    total = subtotal - discount
    db = connect_db()
    try:
        patient = db.execute(
            "SELECT id FROM patients WHERE id = ? AND clinic_id = ?",
            (patient_id, g.user["clinic_id"])
        ).fetchone()
        if not patient:
            return json_error("المريض غير موجود في هذه العيادة", 404)
        invoice_number = "INV-" + datetime.now(timezone.utc).strftime("%Y%m%d") + "-" + secrets.token_hex(4).upper()
        status = "paid" if total == 0 else "unpaid"
        cur = db.execute("""
            INSERT INTO invoices(clinic_id,patient_id,invoice_number,subtotal_minor,
                                 discount_minor,total_minor,status,created_by,created_at)
            VALUES(?,?,?,?,?,?,?,?,?)
        """, (g.user["clinic_id"], patient_id, invoice_number, subtotal,
              discount, total, status, g.user["id"], now_utc()))
        invoice_id = cur.lastrowid
        db.executemany("""
            INSERT INTO invoice_items(clinic_id,invoice_id,description,quantity_milli,
                                      unit_price_minor,line_total_minor)
            VALUES(?,?,?,?,?,?)
        """, [(g.user["clinic_id"], invoice_id, *item) for item in normalized])
        audit(db, g.user, "create", "invoice", invoice_id)
        db.commit()
        return jsonify(_invoice_payload(db, invoice_id, g.user["clinic_id"])), 201
    except sqlite3.IntegrityError:
        db.rollback()
        return json_error("تعذر إنشاء الفاتورة بسبب تعارض في البيانات", 409)
    finally:
        db.close()


@app.post("/api/invoices/<int:invoice_id>/payments")
@auth_required({"clinic_admin", "receptionist"})
@license_required("invoices")
def add_invoice_payment(invoice_id):
    data = request.get_json(silent=True) or {}
    amount = data.get("amount_minor")
    method = str(data.get("method", "cash")).strip()
    reference = str(data.get("reference", "")).strip()
    methods = {"cash", "card", "bank_transfer", "wallet"}
    if not _valid_positive_int(amount):
        return json_error("قيمة الدفعة يجب أن تكون رقماً صحيحاً أكبر من صفر", 400)
    if method not in methods or len(reference) > 120:
        return json_error("طريقة الدفع أو الرقم المرجعي غير صالح", 400)

    db = connect_db()
    try:
        db.execute("BEGIN IMMEDIATE")
        invoice = db.execute("""
            SELECT id, total_minor, status FROM invoices
            WHERE id = ? AND clinic_id = ?
        """, (invoice_id, g.user["clinic_id"])).fetchone()
        if not invoice:
            db.rollback()
            return json_error("الفاتورة غير موجودة", 404)
        if invoice["status"] == "void":
            db.rollback()
            return json_error("لا يمكن تحصيل دفعة لفاتورة ملغاة", 409)
        paid = db.execute("""
            SELECT COALESCE(SUM(amount_minor), 0) AS amount
            FROM payments WHERE invoice_id = ? AND clinic_id = ?
        """, (invoice_id, g.user["clinic_id"])).fetchone()["amount"]
        remaining = invoice["total_minor"] - paid
        if amount > remaining:
            db.rollback()
            return json_error("قيمة الدفعة أكبر من المبلغ المتبقي", 400)
        cur = db.execute("""
            INSERT INTO payments(clinic_id,invoice_id,amount_minor,method,reference,
                                 received_by,paid_at)
            VALUES(?,?,?,?,?,?,?)
        """, (g.user["clinic_id"], invoice_id, amount, method, reference,
              g.user["id"], now_utc()))
        new_paid = paid + amount
        new_status = "paid" if new_paid == invoice["total_minor"] else "partially_paid"
        db.execute("UPDATE invoices SET status = ? WHERE id = ? AND clinic_id = ?",
                   (new_status, invoice_id, g.user["clinic_id"]))
        audit(db, g.user, "payment", "invoice", invoice_id)
        db.commit()
        return jsonify({
            "payment_id": cur.lastrowid,
            "invoice_id": invoice_id,
            "paid_minor": new_paid,
            "remaining_minor": invoice["total_minor"] - new_paid,
            "status": new_status
        }), 201
    except sqlite3.IntegrityError:
        db.rollback()
        return json_error("تعذر تسجيل الدفعة", 409)
    finally:
        db.close()


@app.get("/api/reports/financial")
@auth_required({"clinic_admin"})
@license_required("reports")
def financial_report():
    day = request.args.get("date", datetime.now(timezone.utc).date().isoformat())
    try:
        datetime.strptime(day, "%Y-%m-%d")
    except ValueError:
        return json_error("صيغة التاريخ يجب أن تكون YYYY-MM-DD", 400)
    db = connect_db()
    try:
        invoices = db.execute("""
            SELECT COUNT(*) AS count, COALESCE(SUM(total_minor), 0) AS total_minor
            FROM invoices WHERE clinic_id = ? AND substr(created_at, 1, 10) = ?
              AND status != 'void'
        """, (g.user["clinic_id"], day)).fetchone()
        payments = db.execute("""
            SELECT COUNT(*) AS count, COALESCE(SUM(amount_minor), 0) AS total_minor
            FROM payments WHERE clinic_id = ? AND substr(paid_at, 1, 10) = ?
        """, (g.user["clinic_id"], day)).fetchone()
        outstanding = db.execute("""
            SELECT COALESCE(SUM(i.total_minor - COALESCE(p.paid_minor, 0)), 0) AS total_minor
            FROM invoices i
            LEFT JOIN (
                SELECT clinic_id, invoice_id, SUM(amount_minor) AS paid_minor
                FROM payments GROUP BY clinic_id, invoice_id
            ) p ON p.invoice_id = i.id AND p.clinic_id = i.clinic_id
            WHERE i.clinic_id = ? AND i.status != 'void'
        """, (g.user["clinic_id"],)).fetchone()
        return jsonify({
            "date": day,
            "invoices": {"count": invoices["count"], "total_minor": invoices["total_minor"]},
            "payments": {"count": payments["count"], "total_minor": payments["total_minor"]},
            "outstanding_minor": outstanding["total_minor"],
            "currency": "EGP",
            "amount_unit": "piastre"
        })
    finally:
        db.close()

# Appointment workflow and clinical visit records.
APPOINTMENT_STATUSES = {"scheduled", "checked_in", "completed", "cancelled", "no_show"}


@app.patch("/api/appointments/<int:appointment_id>")
@auth_required({"clinic_admin", "doctor", "receptionist"})
@license_required("appointments")
def update_appointment(appointment_id):
    data = request.get_json(silent=True) or {}
    status = str(data.get("status", "")).strip()
    if status not in APPOINTMENT_STATUSES:
        return json_error("حالة الحجز غير صالحة", 400)
    db = connect_db()
    try:
        row = db.execute(
            """SELECT id FROM appointments
               WHERE id = ? AND clinic_id = ?
                 AND (? != 'doctor' OR doctor_id = ?)""",
            (appointment_id, g.user["clinic_id"], g.user["role"], g.user["id"])
        ).fetchone()
        if not row:
            return json_error("الحجز غير موجود في هذه العيادة", 404)
        db.execute(
            "UPDATE appointments SET status = ? WHERE id = ? AND clinic_id = ?",
            (status, appointment_id, g.user["clinic_id"])
        )
        audit(db, g.user, "update_status", "appointment", appointment_id)
        db.commit()
        return jsonify({"id": appointment_id, "status": status})
    finally:
        db.close()


@app.get("/api/visits")
@auth_required({"clinic_admin", "doctor"})
@license_required("visits")
def list_visits():
    patient_id = request.args.get("patient_id", type=int)
    db = connect_db()
    try:
        rows = db.execute("""
            SELECT v.id, v.patient_id, p.full_name AS patient_name,
                   v.doctor_id, u.display_name AS doctor_name, v.appointment_id,
                   v.complaint, v.diagnosis, v.prescription, v.visit_at
            FROM visits v
            JOIN patients p ON p.id = v.patient_id AND p.clinic_id = v.clinic_id
            LEFT JOIN users u ON u.id = v.doctor_id AND u.clinic_id = v.clinic_id
            WHERE v.clinic_id = ? AND (? IS NULL OR v.patient_id = ?)
              AND (? != 'doctor' OR v.doctor_id = ?)
            ORDER BY v.visit_at DESC, v.id DESC LIMIT 500
        """, (g.user["clinic_id"], patient_id, patient_id,
              g.user["role"], g.user["id"])).fetchall()
        return jsonify({"items": [dict(row) for row in rows]})
    finally:
        db.close()


@app.post("/api/visits")
@auth_required({"clinic_admin", "doctor"})
@license_required("visits")
def create_visit():
    data = request.get_json(silent=True) or {}
    patient_id = data.get("patient_id")
    appointment_id = data.get("appointment_id")
    complaint = str(data.get("complaint", "")).strip()
    diagnosis = str(data.get("diagnosis", "")).strip()
    prescription = str(data.get("prescription", "")).strip()
    if not _valid_positive_int(patient_id):
        return json_error("رقم المريض غير صالح", 400)
    if any(len(value) > 5000 for value in (complaint, diagnosis, prescription)):
        return json_error("بيانات الزيارة أطول من الحد المسموح", 400)
    db = connect_db()
    try:
        patient = db.execute(
            "SELECT id FROM patients WHERE id = ? AND clinic_id = ?",
            (patient_id, g.user["clinic_id"])
        ).fetchone()
        if not patient:
            return json_error("المريض غير موجود في هذه العيادة", 404)
        if appointment_id is not None:
            if not _valid_positive_int(appointment_id):
                return json_error("رقم الحجز غير صالح", 400)
            appointment = db.execute("""
                SELECT id FROM appointments
                WHERE id = ? AND patient_id = ? AND clinic_id = ?
            """, (appointment_id, patient_id, g.user["clinic_id"])).fetchone()
            if not appointment:
                return json_error("الحجز لا يخص هذا المريض أو غير موجود", 404)
        doctor_id = g.user["id"]
        cur = db.execute("""
            INSERT INTO visits(clinic_id, patient_id, doctor_id, appointment_id,
                               complaint, diagnosis, prescription, visit_at, created_at)
            VALUES(?,?,?,?,?,?,?,?,?)
        """, (g.user["clinic_id"], patient_id, doctor_id, appointment_id,
              complaint, diagnosis, prescription, now_utc(), now_utc()))
        if appointment_id is not None:
            db.execute("""
                UPDATE appointments SET status = 'completed'
                WHERE id = ? AND clinic_id = ?
            """, (appointment_id, g.user["clinic_id"]))
        audit(db, g.user, "create", "visit", cur.lastrowid)
        db.commit()
        return jsonify({"id": cur.lastrowid, "patient_id": patient_id,
                        "doctor_id": doctor_id}), 201
    finally:
        db.close()

# Clinic-scoped encrypted backup/restore. The encryption key is server-only.
BACKUP_TABLES = (
    "users", "patients", "appointments", "visits", "invoices",
    "invoice_items", "payments", "licenses", "audit_logs"
)
RESTORE_DELETE_ORDER = (
    "audit_logs", "licenses", "payments", "invoice_items", "visits",
    "appointments", "invoices", "patients", "users"
)
MAX_BACKUP_BYTES = 20 * 1024 * 1024


def backup_cipher():
    key = os.environ.get("CLINIC_BACKUP_KEY", "").strip()
    if not key:
        return None
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, UnicodeEncodeError):
        return None


@app.get("/api/admin/backup")
@auth_required({"clinic_admin"})
@license_required("backup")
def download_clinic_backup():
    cipher = backup_cipher()
    if cipher is None:
        return json_error("خدمة النسخ الاحتياطي غير مهيأة بمفتاح تشفير صالح", 503)
    db = connect_db()
    try:
        payload = {
            "format": "clinic-pro-backup",
            "version": 1,
            "clinic_id": g.user["clinic_id"],
            "clinic_name": g.user["clinic_name"],
            "created_at": now_utc(),
            "tables": {}
        }
        for table in BACKUP_TABLES:
            rows = db.execute(
                f"SELECT * FROM {table} WHERE clinic_id = ? ORDER BY id",
                (g.user["clinic_id"],)
            ).fetchall()
            payload["tables"][table] = [dict(row) for row in rows]
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        encrypted = cipher.encrypt(raw)
        from io import BytesIO
        return send_file(
            BytesIO(encrypted), mimetype="application/octet-stream",
            as_attachment=True,
            download_name=f"clinic-{g.user['clinic_id']}-backup.enc"
        )
    finally:
        db.close()


@app.post("/api/admin/restore")
@auth_required({"clinic_admin"})
@license_required("backup")
def restore_clinic_backup():
    cipher = backup_cipher()
    if cipher is None:
        return json_error("خدمة النسخ الاحتياطي غير مهيأة بمفتاح تشفير صالح", 503)
    uploaded = request.files.get("backup")
    if uploaded is None:
        return json_error("اختر ملف النسخة الاحتياطية أولاً", 400)
    encrypted = uploaded.read(MAX_BACKUP_BYTES + 1)
    if not encrypted or len(encrypted) > MAX_BACKUP_BYTES:
        return json_error("حجم ملف النسخة غير صالح أو أكبر من الحد المسموح", 400)
    try:
        decoded = cipher.decrypt(encrypted)
        payload = json.loads(decoded.decode("utf-8"))
    except (InvalidToken, UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return json_error("تعذر فك تشفير النسخة؛ تأكد من الملف ومفتاح التشفير", 400)

    if (not isinstance(payload, dict)
            or payload.get("format") != "clinic-pro-backup"
            or payload.get("version") != 1
            or payload.get("clinic_id") != g.user["clinic_id"]
            or not isinstance(payload.get("tables"), dict)):
        return json_error("النسخة لا تخص هذه العيادة أو إصدارها غير مدعوم", 400)

    tables = payload["tables"]
    if set(tables) != set(BACKUP_TABLES) or any(
        not isinstance(tables[name], list) for name in BACKUP_TABLES
    ):
        return json_error("محتويات النسخة غير مكتملة أو غير صالحة", 400)
    for table in BACKUP_TABLES:
        for row in tables[table]:
            if not isinstance(row, dict) or row.get("clinic_id") != g.user["clinic_id"]:
                return json_error("تحتوي النسخة على سجل غير تابع لهذه العيادة", 400)
    if not any(user.get("role") == "clinic_admin" and user.get("active") == 1
               for user in tables["users"]):
        return json_error("النسخة لا تحتوي على حساب مدير عيادة نشط؛ تم رفض الاستعادة لحماية إمكانية الإدارة", 400)

    db = connect_db()
    try:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""
            DELETE FROM auth_tokens WHERE user_id IN
            (SELECT id FROM users WHERE clinic_id = ?)
        """, (g.user["clinic_id"],))
        for table in RESTORE_DELETE_ORDER:
            db.execute(f"DELETE FROM {table} WHERE clinic_id = ?", (g.user["clinic_id"],))
        for table in BACKUP_TABLES:
            columns = [row["name"] for row in db.execute(f"PRAGMA table_info({table})")]
            for row in tables[table]:
                if set(row) != set(columns):
                    raise ValueError(f"Invalid columns in {table}")
                names = ", ".join(columns)
                placeholders = ", ".join("?" for _ in columns)
                db.execute(
                    f"INSERT INTO {table} ({names}) VALUES ({placeholders})",
                    [row[column] for column in columns]
                )
        integrity = db.execute("PRAGMA foreign_key_check").fetchone()
        if integrity:
            raise ValueError("Foreign key validation failed")
        db.execute("""
            INSERT INTO audit_logs(clinic_id,user_id,action,entity_type,entity_id,created_at)
            VALUES(?,NULL,'restore','clinic_backup',?,?)
        """, (g.user["clinic_id"], str(payload.get("created_at") or ""), now_utc()))
        db.commit()
        return jsonify({
            "ok": True,
            "message": "تمت استعادة النسخة. يلزم تسجيل الدخول مرة أخرى.",
            "records": {name: len(tables[name]) for name in BACKUP_TABLES}
        })
    except (sqlite3.IntegrityError, ValueError) as exc:
        db.rollback()
        return json_error("فشلت الاستعادة وتم التراجع عن التغييرات: " + str(exc), 400)
    finally:
        db.close()

# Signed offline clinic licenses use a server-side public verification key.

def _b64url_decode(value):
    if not isinstance(value, str) or len(value) > 12000:
        raise ValueError("invalid base64 value")
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


@app.post("/api/license/activate")
@auth_required({"clinic_admin"})
def activate_license():
    code = str((request.get_json(silent=True) or {}).get("code", "")).strip()
    parts = code.split(".")
    if len(parts) != 2:
        return json_error("كود التفعيل غير صالح", 400)
    public_key_text = os.environ.get("CLINIC_LICENSE_PUBLIC_KEY", "").strip()
    if not public_key_text:
        return json_error("مفتاح التحقق من التراخيص غير مهيأ على الخادم", 503)
    try:
        public_key = Ed25519PublicKey.from_public_bytes(_b64url_decode(public_key_text))
        payload_bytes = _b64url_decode(parts[0])
        signature = _b64url_decode(parts[1])
        public_key.verify(signature, payload_bytes)
        payload = json.loads(payload_bytes.decode("utf-8"))
    except (ValueError, InvalidSignature, UnicodeDecodeError, json.JSONDecodeError):
        return json_error("فشل التحقق من توقيع كود التفعيل", 400)

    if not isinstance(payload, dict):
        return json_error("بيانات الترخيص غير صالحة", 400)
    clinic_id = payload.get("clinic_id")
    license_id = payload.get("license_id")
    issued_at = payload.get("issued_at")
    expires_at = payload.get("expires_at")
    features = payload.get("features")
    if (clinic_id != g.user["clinic_id"] or not isinstance(license_id, str)
            or not license_id or len(license_id) > 100
            or not isinstance(features, list)
            or any(not isinstance(item, str) or item not in LICENSE_FEATURES for item in features)
            or len(set(features)) != len(features)):
        return json_error("هذا الترخيص لا يخص هذه العيادة أو يحتوي بيانات غير مدعومة", 400)
    try:
        issued = datetime.fromisoformat(issued_at)
        expiry = datetime.fromisoformat(expires_at)
        now = datetime.now(timezone.utc)
        if issued.tzinfo is None or expiry.tzinfo is None or issued > now + timedelta(hours=24) or expiry <= now:
            raise ValueError("invalid license dates")
    except (TypeError, ValueError):
        return json_error("تواريخ الترخيص غير صالحة أو انتهت صلاحيته", 400)

    db = connect_db()
    try:
        existing = db.execute(
            "SELECT id FROM licenses WHERE clinic_id = ?", (g.user["clinic_id"],)
        ).fetchone()
        digest = hashlib.sha256(code.encode("utf-8")).hexdigest()
        canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        if existing:
            db.execute("""
                UPDATE licenses SET license_code_hash=?, status='active',
                    expires_at=?, activated_at=?, license_payload=? WHERE clinic_id=?
            """, (digest, expiry.isoformat(), now_utc(), canonical, g.user["clinic_id"]))
        else:
            db.execute("""
                INSERT INTO licenses(clinic_id,license_code_hash,status,expires_at,activated_at,license_payload)
                VALUES(?,?,'active',?,?,?)
            """, (g.user["clinic_id"], digest, expiry.isoformat(), now_utc(), canonical))
        audit(db, g.user, "activate", "license", license_id)
        db.commit()
        return jsonify({"ok": True, "status": "active", "expires_at": expiry.isoformat(),
                        "features": features})
    finally:
        db.close()


@app.get("/api/license/status")
@auth_required()
def license_status():
    db = connect_db()
    try:
        row = db.execute(
            "SELECT status, expires_at, license_payload FROM licenses WHERE clinic_id=?",
            (g.user["clinic_id"],)
        ).fetchone()
        if not row:
            return jsonify({"status": "not_activated", "expires_at": None, "features": []})
        try:
            payload = json.loads(row["license_payload"] or "{}")
        except json.JSONDecodeError:
            payload = {}
        active = row["status"] == "active" and bool(row["expires_at"]) and row["expires_at"] > now_utc()
        return jsonify({"status": "active" if active else "expired",
                        "expires_at": row["expires_at"],
                        "features": payload.get("features", []) if active else []})
    finally:
        db.close()

