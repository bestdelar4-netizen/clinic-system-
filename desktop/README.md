# Windows standalone build

## Build

On Windows 10/11 with Python 3.10+ installed:

1. Clone the repository and switch to `feature/clinic-pro`.
2. Open Command Prompt in the repository folder.
3. Run `desktop\\build_windows.bat`.
4. The distributable folder is `dist\\ClinicPro\\`. Keep the entire folder together; launch `ClinicPro.exe`.

The launcher starts Waitress bound to `127.0.0.1` only and opens the dashboard in the default browser. It does not expose the service to the local network or internet. The PyInstaller build explicitly bundles `server.app` and its package modules; the CI build inspects the executable archive to catch the missing-server packaging regression.

## First launch

The first launch asks for clinic name, administrator username, display name and a password of at least 12 characters. Subsequent launches use the saved database and do not ask again.

## Data location

The database and local settings are stored under:

`%LOCALAPPDATA%\\ClinicPro\\`

- `clinic.db`: clinic records and user accounts.
- `settings.json`: local backup encryption key and optional license verification public key.

This data folder is intentionally separate from the program folder. Back it up before replacing or uninstalling the application. Never share `settings.json`; it contains the key required to decrypt backups created by this installation.

## License key setup

The seller's Ed25519 private signing key must remain offline and must never be packaged. The public verification key can be placed in `settings.json` as `license_public_key` before first launch, or provided through the `CLINIC_LICENSE_PUBLIC_KEY` environment variable. The private key is never needed by the clinic application.

## Current limitations

This creates a Windows desktop packaging foundation for the existing Flask + SQLite backend. It does not yet produce a signed installer, automatic updates, or an Android offline database. The Android dashboard currently calls the Flask `/api` endpoints; copying it into Capacitor alone does not make it standalone. Do not distribute as a finished commercial release until Windows builds are run on a clean Windows machine and the Android local SQLite data layer, license provisioning, backup/restore and security checks are completed.
