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

This is a migration foundation, not a production release. The new `web/index.html` dashboard is served by Flask and connects to login, patient, staff, invoice, payment, and financial-report APIs. The legacy `clinic.html` remains a localStorage prototype. Cryptographic clinic activation, backup/restore, CSRF/CORS policy, login throttling, password reset, database migrations, broader automated security tests, and production deployment hardening are still required.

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

