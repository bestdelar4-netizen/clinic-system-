# Android Offline SQLite Implementation

## Verified current state

- `@capacitor-community/sqlite` is now declared as an Android dependency.
- `src/android/local-database.js` provides a native-only SQLite connection and schema migration version 1.
- `src/android/clinic-repository.js` provides the first role-scoped local operations for patients, doctors, appointments, and medical visits.
- The initial local schema covers clinics, users, patients, appointments, visits, invoices, invoice items, payments, licenses, audit logs, and app settings.
- The Android Capacitor platform folder has not yet been generated.
- The dashboard in `web/index.html` is still API-driven and calls `/api`; it does not use the new database module yet.
- No Android APK is ready. A WebView build that still calls Flask would not be a standalone offline app.

## Work completed in this phase

1. Added the Capacitor SQLite plugin compatible with the project's Capacitor 6 dependencies.
2. Added a versioned local database module. It refuses to run in a browser, opens an app-private SQLite database on native Android, enables foreign keys, and applies schema migrations through `PRAGMA user_version`.
3. Added local repository operations for patient search/creation, active doctor lookup, appointment listing/creation/status changes, and medical visit listing/creation. Repository methods enforce role checks and clinic scoping.
4. Kept Windows' Flask/SQLite implementation unchanged.

## Remaining work before an offline APK is valid

1. Generate the Android platform and install/sync the native SQLite plugin.
2. Add a frontend bundler and an Android-specific entry point that imports the native database module.
3. Connect the Android UI to the repository instead of the current `/api` fetch adapter.
4. Implement local authentication/session handling and enforce the same role permissions as the Windows backend. The receptionist must never read medical visit records.
5. Implement invoices, payments, financial reports, team management, license activation/status, and backup/restore in the local repository.
6. Verify Ed25519 activation locally using only the public key. Never ship the private signing key in either client.
7. Implement encrypted export/import with a recoverable per-clinic backup key and validate restore on a clean installation.
8. Add automated tests for repository operations, schema migrations, permissions, and financial calculations.
9. Build the APK and test login, CRUD, reports, licensing, backup, and restore on a real Android device in airplane mode.
4. Implement local password hashing/session handling and enforce the same role permissions as the Windows backend. The receptionist must never read medical visit records.
5. Verify Ed25519 activation locally using only the public key. Never ship the private signing key in either client.
6. Implement encrypted export/import with a recoverable per-clinic backup key and validate restore on a clean installation.
7. Add automated tests for repository operations, schema migrations, permissions, and financial calculations.
8. Build the APK and test login, CRUD, reports, licensing, backup, and restore on a real Android device in airplane mode.

## Data separation

Windows and Android remain separate local installations in the first release. There is no cloud dependency and no automatic device-to-device sync. Any future LAN transfer must be designed as a separate, explicit feature with conflict handling and encrypted transport.

Do not mark Android standalone complete until every listed operation works with the device offline and the APK has passed a real-device test.
