# Android Offline SQLite Implementation Plan

## Verified current state

- The Android Capacitor platform folder does not exist yet.
- The dashboard in `web/index.html` is currently API-driven and sends requests to `/api`.
- `package.json` contains Capacitor packages only; there is no SQLite plugin or frontend bundler configured.
- A webview APK that keeps calling Flask is not an independent offline Android app.
- The Windows launcher uses `CLINIC_DB_PATH` for its own SQLite database. Its `CLINIC_BACKUP_KEY` and optional `CLINIC_LICENSE_PUBLIC_KEY` environment variables match the names read by `server/app.py`.

## Existing operations that must move behind a local repository

| Feature | Current API operation |
|---|---|
| Sign in / current user / sign out | `/auth/login`, `/auth/me`, `/auth/logout` |
| Patients | `/patients` |
| Doctors and appointments | `/doctors`, `/appointments` |
| Medical visits | `/visits` |
| Invoices and collections | `/invoices`, `/invoices/{id}`, `/invoices/{id}/payments` |
| Financial reports | `/reports/financial` |
| Team accounts | `/users` |
| License | `/license/status`, `/license/activate` |
| Backup and restore | `/admin/backup`, `/admin/restore` |

## Implementation sequence

1. Add a supported Capacitor SQLite plugin and a frontend bundler; the current static HTML page cannot safely import a native plugin directly.
2. Introduce a repository interface for authentication, patients, appointments, visits, invoices, payments, users, reports, licenses, and backups.
3. Implement SQLite schema migrations with clinic-scoped foreign keys and indexes. Keep the Android database in app-private storage.
4. Replace API calls in the Android build with local repository operations while preserving the existing Windows Flask adapter.
5. Verify Ed25519 activation locally using only the public key. Never ship the private signing key in either client.
6. Implement encrypted export/import with a recoverable per-clinic backup key and test restore on a clean installation.
7. Add Android build automation and test the APK on a real device in airplane mode.

## Data separation

Windows and Android remain separate local installations in the first release. There is no cloud dependency and no automatic device-to-device sync. Any future LAN transfer must be designed as a separate, explicit feature with conflict handling and encrypted transport.

Do not mark Android standalone complete until all listed operations work with the device offline and the APK has passed a real-device test.
