# Clinic Pro — Technical Audit & Delivery Plan

## Audit date
2026-12-08

## Repository baseline
- Repository: `bestdelar4-netizen/clinic-system-`
- Default branch: `main`
- Work branch: `feature/clinic-pro` (created to keep the existing main branch untouched)
- Current app entry points inspected: `clinic.html` and `www/index.html`
- Both entry points currently resolve to the same Git blob (SHA: `f6142bbe44c21b34de8d12cf8d499cfa261b7417`).
- `package.json` currently contains only the Capacitor 6 dependencies.
- The README describes `server/`, `google-sheet/`, and a GitHub Actions APK workflow, but the referenced files could not be fetched at the documented paths. These instructions must be reconciled with the actual repository before release.

## What exists today
- Arabic RTL, responsive, light/dark interface.
- Patient records with phone numbers.
- Appointment scheduling and attendance status.
- Per-patient complaint / prescription notes and visit dates.
- Browser `localStorage` persistence.
- Capacitor Android wrapper dependencies.

## Critical gaps before commercial use
1. **No authentication or authorization:** anyone opening the current app on a shared device can access the locally stored records.
2. **No clinic tenancy boundary:** there is no server-side clinic identifier or access policy to prevent one clinic from seeing another clinic's data.
3. **Local-only storage:** browser storage is not a secure, multi-device database and may be cleared with browser/app data.
4. **No invoices or payment ledger.**
5. **No operational or financial reports.**
6. **No verified backup / restore workflow.**
7. **No license activation or clinic subscription/entitlement enforcement.**
8. **Documentation/build mismatch:** README references server, Google Sheets and CI files that were not found at the documented paths during this audit.
9. **Branding mismatch:** current visible footer still says `Eng-Mahmoud Alaa`; commercial branding must be confirmed and updated consistently to `Eng-Seif Mohamed`.

## Required target architecture
- A single-tenant-per-clinic data model enforced on the server (every business record carries a `clinic_id`; clinic scope is derived from the authenticated session, never trusted from client input).
- Roles: `clinic_admin`, `doctor`, and `receptionist`, with server-side permission checks on every protected operation.
- Relational database with migrations, foreign keys, unique constraints, and transactional invoice/payment operations.
- Password hashing using a modern password-hashing implementation; secure session/token handling; rate limiting and audit logging.
- License activation bound to a clinic installation, verified cryptographically. Private signing material must never be shipped inside the APK or repository.
- Encrypted, authenticated backups with restore validation and clear retention policy.
- No real patient data in development fixtures, screenshots, logs, or test output.

## Delivery phases
### Phase 0 — Audit and safety
- Keep work on `feature/clinic-pro`.
- Reconcile repository contents and README claims.
- Preserve the current UI as a legacy reference until migration is tested.

### Phase 1 — Secure backend foundation
- Define clinic, user, role, patient, appointment, visit, invoice, payment, license, and audit-log schemas.
- Add authentication, clinic scoping, role enforcement, validation, and automated tests.
- Add migrations and safe configuration via environment variables.

### Phase 2 — Product workflows
- Connect the Arabic RTL interface to authenticated APIs.
- Add doctor/receptionist accounts and permission-aware screens.
- Add invoices, receipts, payments, and financial reports.

### Phase 3 — Operations and licensing
- Add encrypted backup/restore and tested recovery procedures.
- Add offline-verifiable signed clinic activation codes, expiry/feature policy, and a private license-generation utility.
- Add build/release workflow and deployment instructions.

### Phase 4 — Release readiness
- Test isolation between two clinics, role boundaries, backup restoration, license tampering, and mobile/desktop flows.
- Add privacy notice, terms, data retention guidance, and deployment hardening checklist.

## Release blockers
The current localStorage-only app is a prototype, not safe for real patient records or multi-user commercial deployment. Do not import real patient data until authentication, clinic isolation, server-side storage, backups, and security tests are complete.
