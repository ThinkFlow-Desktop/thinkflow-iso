#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Idempotent installer for FlowMint Phase 4 (F9 Three App Worlds: Linux, Windows/Wine, Android/Waydroid).

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

mkdir -p "${HOME}/.local/bin" "${HOME}/.local/share/applications"

# 1. Install launchers
cp "${REPO_ROOT}/apps/app-worlds/flowmint_wine_launcher.py" "${HOME}/.local/bin/flowmint-wine"
cp "${REPO_ROOT}/apps/app-worlds/flowmint_office_setup.py" "${HOME}/.local/bin/flowmint-office-setup"
cp "${REPO_ROOT}/apps/app-worlds/flowmint_android_launcher.py" "${HOME}/.local/bin/flowmint-android"
cp "${REPO_ROOT}/apps/app-worlds/flowmint_linux_launcher.py" "${HOME}/.local/bin/flowmint-linux-pkg"
chmod +x "${HOME}/.local/bin/flowmint-wine" "${HOME}/.local/bin/flowmint-office-setup" "${HOME}/.local/bin/flowmint-android" "${HOME}/.local/bin/flowmint-linux-pkg"

# 2. Install desktop handlers with absolute paths
sed "s|Exec=flowmint-wine|Exec=${HOME}/.local/bin/flowmint-wine|g" \
    "${REPO_ROOT}/assets/desktop/flowmint-wine-handler.desktop" > "${HOME}/.local/share/applications/flowmint-wine-handler.desktop"
sed "s|Exec=flowmint-android|Exec=${HOME}/.local/bin/flowmint-android|g" \
    "${REPO_ROOT}/assets/desktop/flowmint-android-handler.desktop" > "${HOME}/.local/share/applications/flowmint-android-handler.desktop"
sed "s|Exec=flowmint-android|Exec=${HOME}/.local/bin/flowmint-android|g" \
    "${REPO_ROOT}/assets/desktop/flowmint-android-window.desktop" > "${HOME}/.local/share/applications/flowmint-android-window.desktop"

# 3. Register clean MIME associations for .exe, .msi, and .apk
if command -v xdg-mime >/dev/null 2>&1; then
    xdg-mime default flowmint-wine-handler.desktop application/x-ms-dos-executable
    xdg-mime default flowmint-wine-handler.desktop application/x-msi
    xdg-mime default flowmint-wine-handler.desktop application/x-msdownload
    xdg-mime default flowmint-wine-handler.desktop application/vnd.microsoft.portable-executable
    xdg-mime default flowmint-android-handler.desktop application/vnd.android.package-archive
fi

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "${HOME}/.local/share/applications" || true
fi

echo "FlowMint Fase 4 (Tiga Dunia Aplikasi: Linux, Wine, Waydroid + MIME) berhasil dipasang."
