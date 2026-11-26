#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Rollback script for FlowMint Phase 1 (+ Start Menu applet, extensions, sound/cursor/light-icon themes).

set -euo pipefail

BACKUP_FILE="${HOME}/cinnamon-backup.dconf"
GTK3_CSS="${HOME}/.config/gtk-3.0/gtk.css"
IMPORT_LINE='@import url("flowmint-lockscreen.css");'

rm -rf "${HOME}/.themes/FlowMint-Dark" "${HOME}/.themes/FlowMint-Light"
rm -rf "${HOME}/.local/share/cinnamon/applets/flowmint-menu@flowmint"
rm -rf "${HOME}/.local/share/cinnamon/extensions/flowmint-corners@flowmint" \
       "${HOME}/.local/share/cinnamon/extensions/flowmint-notif@flowmint" \
       "${HOME}/.local/share/cinnamon/extensions/flowmint-lyrics@flowmint"
rm -rf "${HOME}/.local/share/sounds/FlowMint" \
       "${HOME}/.local/share/icons/FlowMint-Light" \
       "${HOME}/.local/share/icons/FlowMint-Cursors"
rm -f "${HOME}/.local/bin/flowmint-mode" \
      "${HOME}/.local/bin/flowmint-eco" \
      "${HOME}/.local/bin/flowmint-desktop" \
      "${HOME}/.local/bin/flowmint-viz" \
      "${HOME}/.local/bin/flowmint-lyrics" \
      "${HOME}/.config/autostart/flowmint-viz.desktop" \
      "${HOME}/.config/autostart/flowmint-eco-default.desktop"
rm -f "${HOME}/.local/share/applications/flowmint-toggle-theme.desktop" \
      "${HOME}/.local/share/applications/flowmint-toggle-saver.desktop" \
      "${HOME}/.config/menus/applications-merged/flowsuite.menu" \
      "${HOME}/.local/share/desktop-directories/flowsuite.directory" \
      "${HOME}/.config/gtk-3.0/flowmint-lockscreen.css"

if [[ -f "$GTK3_CSS" ]]; then
    grep -Fv "$IMPORT_LINE" "$GTK3_CSS" > "${GTK3_CSS}.tmp" || true
    mv "${GTK3_CSS}.tmp" "$GTK3_CSS"
fi

if [[ -f "${HOME}/.face.flowmint-orig" ]]; then
    mv "${HOME}/.face.flowmint-orig" "${HOME}/.face"
fi

if [[ -f "$BACKUP_FILE" ]]; then
    dconf load /org/cinnamon/ < "$BACKUP_FILE"
    echo "Pengaturan Cinnamon dikembalikan dari $BACKUP_FILE"
else
    echo "Peringatan: $BACKUP_FILE tidak ditemukan; file FlowMint tetap dihapus."
fi

echo "Rollback FlowMint Fase 1 selesai."
