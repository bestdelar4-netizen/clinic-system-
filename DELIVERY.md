# Clinic Pro — Delivery record

Date: 2026-12-09
Product: Clinic Pro
Publisher: Eng-Seif Mohamed
Repository: https://github.com/bestdelar4-netizen/clinic-system-
Development branch: feature/clinic-pro

## Windows package

- Artifact: ClinicPro-Windows.zip
- GitHub Actions run: https://github.com/bestdelar4-netizen/clinic-system-/actions/runs/48275411138
- Artifact ID: 16267999398
- Build commit: c2c9d5d1c16436cc19867bac468686390b34e928
- Result: successful Windows CI build, including Python compile, PyInstaller build, executable/web asset verification, and artifact upload.
- SHA-256: 7b47af7574155bf9c98f9cf6a81c01d678a9779cff28ae9728f4fb44eb2de91a
- Package contents include ClinicPro.exe and its _internal dependencies and web interface. Distribute/extract the complete ZIP; do not copy the EXE alone.

The Windows application code under server/, web/, and desktop/ is unchanged between the build commit and the current delivery branch head; later commits changed documentation and Android-only local authentication. The Windows artifact is therefore the same Windows application source as the current branch, although it was not rebuilt from the latest documentation-only commit.

## Android package

No APK is being declared or delivered as a final product. The repository has no generated android/ platform project. The current dashboard still calls Flask /api, while the Android local SQLite and authentication modules are partial and are not connected to all screens. Billing, payments, reports, staff, local license verification, encrypted backup/restore, and real-device airplane-mode tests are not complete.

## Validation

- Latest API workflow run on documentation/audit commit f71dc7a3a0be8124c18be80f017379d0525f271a: successful.
- Windows package verification run 48275411138: successful.
- The Windows artifact has not been installed and exercised on a clean Windows device in this session.
- The PR #1 remains open and unmerged.

## Release decision

Status: Windows evaluation build available; full commercial release NOT approved. Android standalone APK NOT ready. Do not use real patient data until security review, backup recovery testing, and clean-device verification are complete.

## First-run and data handling

On Windows, launch ClinicPro.exe from the extracted ClinicPro folder. First launch asks for clinic name, admin username, display name, and a password of at least 12 characters. Database and settings are stored under %LOCALAPPDATA%\\ClinicPro\\. Protect settings.json because it contains the local backup encryption key. Keep a protected recovery copy before reinstalling or moving the application.

Do not publish private signing keys or backup keys. The license signing private key must remain offline and must never be included in a client package.