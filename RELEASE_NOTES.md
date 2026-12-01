# ThinkFlow v1.0.1

ThinkFlow is a Linux desktop layer and GTK3 application suite for Debian/Ubuntu-based distributions. This release focuses on making the existing suite more reliable, portable, and easier to install.

## What's new

- Fixed Start Menu, Control Center, and Clock Hub popup transitions after Cinnamon/Blur extension reloads; rapid toggles now use the active popup methods.
- Added local Linux app import in ThinkFlow Store for `.deb`, AppImage, and supported tar/zip archives, including single-file drag-and-drop.
- Improved launcher handling for Linux, Wine, and Waydroid/APK applications.
- Split Cinnamon shell components from the cross-desktop GTK suite and added fallbacks for non-Mint Debian/Ubuntu desktops.
- Added lightweight window and GTK transitions that cooperate with Eco Mode.
- Added a ThinkFlow About dialog in Settings with installed package version, project link, and license.
- Added SHA-256 checksums to the release workflow and verifies them before upload.

## Verification

- 41/41 automated tests passed.
- All 11 Debian packages built locally as v1.0.1; the package containing the popup fix matched the tested source.
- Disposable package/upgrade/removal and rollback checks are recorded in the project readiness report.

## Known limitations

- Direct live testing was on Linux Mint 22.1, Cinnamon 6.4, X11, and ThinkPad T440p. Clean Debian/Ubuntu installations and Wayland have not been tested; Wayland is not fully supported.
- The F1–F12 manual UI/UX acceptance checklist remains incomplete.
- A known power-profile auto-switch failure may not be clearly reported by the UI.
- Release packages are not cryptographically signed.

Source is licensed under GPL-3.0-or-later. See [LICENSE](LICENSE).
