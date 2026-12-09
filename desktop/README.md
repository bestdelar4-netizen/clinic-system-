# Windows standalone build

## Build locally

On Windows 10/11 with Python 3.10+ installed:

1. Clone the repository and switch to `feature/clinic-pro`.
2. Open Command Prompt in the repository folder.
3. Run `desktop\build_windows.bat`.
4. The distributable folder is `dist\ClinicPro\`. Keep the entire folder together; launch `ClinicPro.exe`.

The GitHub Actions workflow `.github/workflows/clinic-windows-build.yml` also builds the Windows folder on changes to `server/**`, `web/**`, or `desktop/**`. The workflow checks that `ClinicPro.exe` and the bundled web interface exist and inspects the PyInstaller archive for the server module.

## First launch

The first launch asks for clinic name, administrator username, display name and a password of at least 12 characters. Subsequent launches use the saved database and do not ask again.

## Data location

The database and local settings are stored under:

`%LOCALAPPDATA%\ClinicPro\`

- `clinic.db`: clinic records and user accounts.
- `settings.json`: local backup encryption key and optional license verification public key.

This data folder is intentionally separate from the program folder. Back it up before replacing or uninstalling the application. Never share `settings.json`; it contains the key required to decrypt backups created by this installation.

## License key setup

The seller's Ed25519 private signing key must remain offline and must never be packaged. The public verification key can be placed in `settings.json` as `license_public_key` before first launch, or provided through the `CLINIC_LICENSE_PUBLIC_KEY` environment variable. The private key is never needed by the clinic application.

## Important release limitations

- The Windows build is a local desktop package, not a signed installer. Distribute the **entire** `dist\ClinicPro\` folder, not only the EXE.
- The first successful CI package is not a substitute for testing on a clean Windows computer. Confirm first-run setup, restart persistence, backup/restore, licensing, and uninstall/upgrade behavior.
- The Windows launcher creates a local backup encryption key in `settings.json`. Protect that file; losing it can make locally encrypted backups unrecoverable.
- Android is not yet a standalone offline release. The Android SQLite modules are partial and the dashboard still calls Flask `/api`; a Capacitor WebView APK would not provide the complete offline clinic workflow.

**Release status:** Windows packaging can be built by CI; final commercial release remains blocked on clean-machine verification and security review. Android APK release remains blocked on completing the native UI/repository integration, the missing local billing/report/license/backup workflows, and real-device offline tests.