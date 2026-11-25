#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Idempotent installer for FlowMint Phase 5 (F10 Flow Store, F11 Drivers, F12 Update + daily timer).

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

mkdir -p "${HOME}/.local/bin" \
         "${HOME}/.local/share/applications" \
         "${HOME}/.local/share/flowmint/store" \
         "${HOME}/.config/systemd/user"

# 1. Install binaries & store catalog
cp "${REPO_ROOT}/apps/store/flowmint_store.py" "${HOME}/.local/bin/flowmint-store"
cp "${REPO_ROOT}/apps/store/catalog.json" "${HOME}/.local/share/flowmint/store/catalog.json"
cp "${REPO_ROOT}/apps/drivers/flowmint_drivers.py" "${HOME}/.local/bin/flowmint-drivers"
cp "${REPO_ROOT}/apps/update/flowmint_update.py" "${HOME}/.local/bin/flowmint-update"
chmod +x "${HOME}/.local/bin/flowmint-store" "${HOME}/.local/bin/flowmint-drivers" "${HOME}/.local/bin/flowmint-update"

# 2. Install .desktop launchers
for pair in \
    "flowmint-store.desktop:flowmint-store" \
    "flowmint-drivers.desktop:flowmint-drivers" \
    "flowmint-update.desktop:flowmint-update"; do
    file="${pair%%:*}"
    bin="${pair##*:}"
    sed "s|Exec=${bin}|Exec=${HOME}/.local/bin/${bin}|g" \
        "${REPO_ROOT}/assets/desktop/${file}" > "${HOME}/.local/share/applications/${file}"
done

# 3. Install & enable daily read-only update check timer (no forced installs, no telemetry)
cp "${REPO_ROOT}/apps/update/flowmint-update-check.service" "${HOME}/.config/systemd/user/"
cp "${REPO_ROOT}/apps/update/flowmint-update-check.timer" "${HOME}/.config/systemd/user/"
if command -v systemctl >/dev/null 2>&1; then
    systemctl --user daemon-reload || true
    systemctl --user enable --now flowmint-update-check.timer || true
fi

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "${HOME}/.local/share/applications" || true
fi

echo "FlowMint Fase 5 (Flow Store, Drivers, Update + timer harian) berhasil dipasang."
