# Clinic Pro API foundation

This folder contains the first secure-backend foundation for the Clinic Pro migration.

## Requirements

- Python 3.10+
- Install dependencies: `python -m pip install -r requirements.txt`

## First-time setup

Run from this folder:

```bash
python -m flask --app app init-db
python -m flask --app app create-admin
python -m flask --app app run --host 127.0.0.1 --port 5000

Then open `http://127.0.0.1:5000/` to use the Arabic Clinic Pro dashboard.
```

The administrator setup prompts for a clinic name, username, display name, and password. Use a unique username for each clinic until the login screen gains an explicit clinic selector/code.

## API

- `GET /api/health`
- `POST /api/auth/login` with JSON `{"username":"...","password":"..."}`
- `GET /api/auth/me` with `Authorization: Bearer <token>`
- `POST /api/auth/logout`
- `GET /api/patients?q=...`
- `POST /api/patients` with `full_name` and optional `phone`, `birth_date`, `sex`
- `GET /api/appointments`
- `POST /api/appointments` with `patient_id`, `starts_at`, and optional `doctor_id`, `reason`
- `GET /api/users` (clinic admin only)
- `POST /api/users` (clinic admin only)
- `GET /api/invoices`, `GET /api/invoices/<id>`, `POST /api/invoices`
- `POST /api/invoices/<id>/payments` (clinic admin and receptionist)
- `GET /api/reports/financial?date=YYYY-MM-DD` (clinic admin only)

## Important limitations

This is a migration foundation, not a production release. The new `web/index.html` dashboard is served by Flask and connects to login, patient, staff, invoice, payment, and financial-report APIs. The legacy `clinic.html` remains a localStorage prototype. Signed clinic activation and feature-level license enforcement, plus encrypted clinic-scoped backup/restore, are implemented as development foundations. CSRF/CORS policy, login throttling, password reset, formal database migrations, broader automated security tests, and production deployment hardening are still required.

Do not expose the development server to the public internet or store real patient records until the remaining security and deployment work is complete. Configure HTTPS, secrets, firewall rules, backups, retention, and access controls before deployment.

The database file is created at `clinic.db` by default. Set `CLINIC_DB_PATH` to move it outside the source tree. Never commit the database or real patient information.


## الفواتير والتحصيل والتقرير المالي

تمت إضافة واجهات API التالية (كل المبالغ تُرسل وتُعاد كأعداد صحيحة بوحدة القرش لتجنب أخطاء الكسور العشرية):

- `GET /api/invoices` — قائمة فواتير العيادة الحالية.
- `POST /api/invoices` — إنشاء فاتورة ببنودها. مثال:
  ```json
  {
    "patient_id": 1,
    "discount_minor": 500,
    "items": [
      {"description": "كشف", "quantity_milli": 1000, "unit_price_minor": 25000},
      {"description": "خدمة", "quantity_milli": 1500, "unit_price_minor": 10000}
    ]
  }
  ```
  الكمية بوحدة الألف (1000 = وحدة واحدة)، وسعر الوحدة بالقرش. مثال السعر 250 جنيه = 25000 قرش.
- `GET /api/invoices/<id>` — تفاصيل الفاتورة والبنود والمدفوعات والمتبقي.
- `POST /api/invoices/<id>/payments` — تسجيل دفعة؛ متاح للمدير والاستقبال فقط. طرق الدفع: `cash`, `card`, `bank_transfer`, `wallet`. لا يسمح النظام بتجاوز المتبقي أو التحصيل على فاتورة ملغاة.
- `GET /api/reports/financial?date=YYYY-MM-DD` — ملخص يومي للفواتير والتحصيل وإجمالي المبالغ المستحقة؛ متاح لمدير العيادة فقط.

تشمل اختبارات الخدمة: حساب إجمالي البنود والخصم، الدفعات الجزئية والكاملة، منع المبالغة في التحصيل، وعزل بيانات الفواتير بين العيادات. شغّلها من مجلد `server` باستخدام:

```bash
python -m unittest discover -s tests -v
```

**تنبيه:** هذه مرحلة تطوير وليست اعتماداً إنتاجياً. يجب تشغيل الاختبارات ومراجعة الصلاحيات والنسخ الاحتياطي والتشفير والإعدادات الأمنية قبل إدخال بيانات مرضى حقيقية.


## Automated tests

Run from this folder:

```bash
python -m unittest discover -s tests -v
```

A GitHub Actions workflow is configured at `.github/workflows/clinic-api-tests.yml`. Confirm a completed run in the repository Actions tab before treating the checks as passed.

## Appointment and visit workflow

- `PATCH /api/appointments/<id>` — update a booking status. Allowed values: `scheduled`, `checked_in`, `completed`, `cancelled`, `no_show`.
- `GET /api/visits?patient_id=<id>` — list visit records for the current clinic, optionally filtered to one patient.
- `POST /api/visits` — create a visit with `patient_id` and optional `appointment_id`, `complaint`, `diagnosis`, and `prescription`. Only clinic administrators and doctors can create clinical visit records. If a visit is linked to an appointment, the appointment is marked completed.
- The API checks that the patient and any linked appointment belong to the authenticated clinic, and that the appointment belongs to the same patient.

The current dashboard still needs its appointments and visit screens connected to these endpoints. These endpoints are a backend milestone, not a production-readiness claim.

## Encrypted clinic backup and restore

The administrator-only endpoints are:

- `GET /api/admin/backup` — downloads an encrypted backup containing records for the authenticated clinic only.
- `POST /api/admin/restore` — accepts multipart form data with a file field named `backup`; validates the encrypted file and clinic ID, then restores the clinic's records in one database transaction.

Install dependencies:

```bash
python -m pip install -r requirements.txt
```

Generate a Fernet key once on the trusted server:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Set the resulting key as the server environment variable `CLINIC_BACKUP_KEY` before starting Flask. On Windows Command Prompt, for the current terminal session:

```cmd
set CLINIC_BACKUP_KEY=PASTE_THE_GENERATED_KEY_HERE
```

Keep this key outside the repository, source code, APK, and backups. Store it securely and keep a protected recovery copy: losing it makes encrypted backups unrecoverable. Use a different key per deployment and rotate only with a planned backup migration. The API returns HTTP 503 when no valid key is configured.

Restore replaces the selected clinic's current users and business records with the backup contents, rejects snapshots without an active clinic administrator, invalidates existing login sessions, and requires users to sign in again. Always test restoration on a separate test database before relying on backups in production. These endpoints are a development milestone; production deployment still needs operational access controls, secure HTTPS, key management, backup retention, and recovery drills.

## Offline clinic license activation

The server verifies activation codes using Ed25519. The private signing key must remain on the seller's trusted offline machine; only the public verification key is configured on the clinic server.

Generate a keypair once on the seller's private computer:

```bash
python tools/generate_license_keys.py
```

This creates `clinic-license-private.pem` and `clinic-license-public.txt`. Keep the private PEM offline and never commit it, upload it to the clinic server, or include it in an APK. Configure the public key text as the server environment variable `CLINIC_LICENSE_PUBLIC_KEY`.

Generate a clinic-specific code (replace the clinic ID with the ID printed by the `create-admin` command):

```bash
python tools/generate_license.py --private-key clinic-license-private.pem --clinic-id 1 --days 365
```

The command prints a signed code. Give that code only to the matching clinic administrator. Supported feature names are `patients`, `appointments`, `visits`, `invoices`, `reports`, `backup`, and `staff`.

The administrator enters the code in the dashboard's **تفعيل العيادة** screen. API endpoints are `POST /api/license/activate` and `GET /api/license/status`. Activation checks the signature, clinic ID, dates, and supported features.

Business API routes now enforce an active license and the required feature entitlement. An expired or missing license returns HTTP 402; a license without the requested feature returns HTTP 403. Activation and status endpoints remain accessible to authenticated clinic administrators so a clinic can renew its license. This is a development implementation and still needs security review and commercial release testing.

## Login throttling

The API tracks failed login attempts by username and remote IP address. Five failed attempts within a 15-minute window trigger a temporary 15-minute lockout (HTTP 429). A successful login clears the corresponding failed-attempt record. This is a basic application-level control; production deployments should also add edge-level rate limiting, monitoring, and alerting.

