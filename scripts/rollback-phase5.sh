#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Rollback script for FlowMint Phase 5.

set -euo pipefail

if command -v systemctl >/dev/null 2>&1; then
    systemctl --user disable --now flowmint-update-check.timer 2>/dev/null || true
fi

rm -f "${HOME}/.local/bin/flowmint-store" \
      "${HOME}/.local/bin/flowmint-drivers" \
      "${HOME}/.local/bin/flowmint-update" \
      "${HOME}/.local/share/applications/flowmint-store.desktop" \
      "${HOME}/.local/share/applications/flowmint-drivers.desktop" \
      "${HOME}/.local/share/applications/flowmint-update.desktop" \
      "${HOME}/.config/systemd/user/flowmint-update-check.service" \
      "${HOME}/.config/systemd/user/flowmint-update-check.timer"
rm -rf "${HOME}/.local/share/flowmint/store"

if command -v systemctl >/dev/null 2>&1; then
    systemctl --user daemon-reload || true
fi

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "${HOME}/.local/share/applications" || true
fi

echo "Rollback FlowMint Fase 5 selesai."
