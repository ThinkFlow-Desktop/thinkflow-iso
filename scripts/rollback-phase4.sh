#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Rollback script for FlowMint Phase 4.

set -euo pipefail

rm -f "${HOME}/.local/bin/flowmint-wine" \
      "${HOME}/.local/bin/flowmint-office-setup" \
      "${HOME}/.local/bin/flowmint-android" \
      "${HOME}/.local/bin/flowmint-linux-pkg" \
      "${HOME}/.local/share/applications/flowmint-wine-handler.desktop" \
      "${HOME}/.local/share/applications/flowmint-android-handler.desktop" \
      "${HOME}/.local/share/applications/flowmint-android-window.desktop"

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "${HOME}/.local/share/applications" || true
fi

echo "Rollback FlowMint Fase 4 selesai."
