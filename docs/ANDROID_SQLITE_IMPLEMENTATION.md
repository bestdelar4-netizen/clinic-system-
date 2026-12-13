# Android Offline SQLite Implementation

## Verified current state

- `@capacitor-community/sqlite` is now declared as an Android dependency.
- `src/android/local-database.js` provides a native-only SQLite connection and schema migration version 1.
- `src/android/clinic-repository.js` provides the first role-scoped local operations for patients, doctors, appointments, and medical visits.
- `src/android/local-auth.js` now provides first-run clinic/admin creation, local login, in-memory session handling, and PBKDF2-SHA-256 password hashing with a per-user random salt.
- The initial local schema covers clinics, users, patients, appointments, visits, invoices, invoice items, payments, licenses, audit logs, and app settings.
- The Android Capacitor platform folder has not yet been generated.
- The dashboard in `web/index.html` is still API-driven and calls `/api`; it does not use the new database module yet.
- No Android APK is ready. A WebView build that still calls Flask would not be a standalone offline app.

## Work completed in this phase

1. Added the Capacitor SQLite plugin compatible with the project's Capacitor 6 dependencies.
2. Added a versioned local database module. It refuses to run in a browser, opens an app-private SQLite database on native Android, enables foreign keys, and applies schema migrations through `PRAGMA user_version`.
3. Added local repository operations for patient search/creation, active doctor lookup, appointment listing/creation/status changes, and medical visit listing/creation. Repository methods enforce role checks and clinic scoping.
4. Added local first-run clinic and administrator creation plus PBKDF2-SHA-256 password hashing and local login primitives. The UI is not wired to these primitives yet.
5. Kept Windows' Flask/SQLite implementation unchanged.

## Remaining work before an offline APK is valid

1. Generate the Android platform and install/sync the native SQLite plugin.
2. Add a frontend bundler and an Android-specific entry point that imports the native database module.
3. Connect the Android UI to the repository instead of the current `/api` fetch adapter.
4. Wire `src/android/local-auth.js` into the Android UI, add login throttling and account-management flows, and enforce the same role permissions as the Windows backend. The receptionist must never read medical visit records.
5. Implement invoices, payments, financial reports, team management, license activation/status, and backup/restore in the local repository.
6. Verify Ed25519 activation locally using only the public key. Never ship the private signing key in either client.
7. Implement encrypted export/import with a recoverable per-clinic backup key and validate restore on a clean installation.
8. Add automated tests for repository operations, schema migrations, permissions, and financial calculations.
9. Build the APK and test login, CRUD, reports, licensing, backup, and restore on a real Android device in airplane mode.

## Data separation

Windows and Android remain separate local installations in the first release. There is no cloud dependency and no automatic device-to-device sync. Any future LAN transfer must be designed as a separate, explicit feature with conflict handling and encrypted transport.

Do not mark Android standalone complete until every listed operation works with the device offline and the APK has passed a real-device test.
## Billing repository progress

- Added `src/android/local-billing.js` with clinic-scoped offline invoice listing/details, invoice creation with line items, and payment recording.
- Monetary values are represented as integer minor units (for EGP, piastres); quantities use thousandths to avoid floating-point currency storage.
- Invoice creation and payment recording use database transactions. Payment amounts cannot exceed the outstanding balance, and invoice status is updated to unpaid/partially_paid/paid.
- Access is role checked: clinic admin, doctor, and receptionist can view/create invoices; only clinic admin and receptionist can record payments.
- This module is not yet connected to the visible Android UI and has not yet been exercised on an Android device. It is an implementation step, not evidence of a finished APK.

## Android dashboard integration progress (2026-12-09)

- Added `src/android/local-api.js` as a local API adapter for the existing dashboard routes. It routes native Android requests to the local auth, patient/appointment/visit repository, billing repository, financial summary queries, and local staff management.
- The Android login screen now exposes a first-run clinic/admin setup form. Android requests under `/api` are intercepted and routed to the local adapter; desktop/browser requests continue to use the Flask API.
- Added local staff list/create operations using the same PBKDF2 password hashing helper as the initial administrator.
- Added Vite bundling and changed Capacitor's web directory to `dist`, so native plugin imports are bundled instead of being loaded as unresolved browser bare imports.
- Added a GitHub Actions workflow to generate the Capacitor Android platform when absent, sync native plugins, build a debug APK, and upload it as an artifact.

## Explicit blockers — do not use with real patient data yet

- The Android SQLite connection still uses `no-encryption`. Password hashing does not encrypt patient records at rest. SQLCipher plus protected key storage must be implemented and verified before production use.
- Offline Ed25519 license verification is not yet wired. The Android adapter deliberately refuses activation rather than accepting an unverified code. A trusted public verification key must be embedded; the private signing key must remain outside the repository.
- Encrypted local backup and restore are not implemented. The Android adapter refuses these operations instead of creating a misleading plaintext backup.
- The dashboard's Android local route adapter and UI have not yet passed native runtime tests. The GitHub Android build workflow must complete, then the generated APK must be installed and exercised on a physical device in airplane mode.
- The current Android setup is an integration-in-progress, not a release candidate. Do not distribute it to clinics or store patient information until encryption, licensing, backup/restore, and device testing are complete.

