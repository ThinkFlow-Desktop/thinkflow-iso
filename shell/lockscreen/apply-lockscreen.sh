#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# FlowMint F5 Lock screen: clean clock & date over wallpaper, minimal styling (1366x768).

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DRY_RUN=0
if [[ "${1:-}" == "--dry-run" ]]; then
    DRY_RUN=1
fi

run_gs() {
    if [[ "$DRY_RUN" -eq 1 ]]; then
        echo "[dry-run] gsettings $*"
    else
        gsettings "$@"
    fi
}

run_gs set org.cinnamon.desktop.screensaver show-clock true
run_gs set org.cinnamon.desktop.screensaver use-custom-format true
run_gs set org.cinnamon.desktop.screensaver time-format "'%H:%M'"
run_gs set org.cinnamon.desktop.screensaver date-format "'%A, %d %B %Y'"
run_gs set org.cinnamon.desktop.screensaver font-time "'Ubuntu Light 58'"
run_gs set org.cinnamon.desktop.screensaver font-date "'Ubuntu Medium 14'"
run_gs set org.cinnamon.desktop.screensaver floating-widgets false
run_gs set org.cinnamon.desktop.screensaver show-album-art false
run_gs set org.cinnamon.desktop.screensaver show-info-panel true

if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "[dry-run] install ${SCRIPT_DIR}/lockscreen.css -> ${HOME}/.config/gtk-3.0/flowmint-lockscreen.css"
    echo "[dry-run] python3 ${SCRIPT_DIR}/round-avatar.py"
    exit 0
fi

GTK3_DIR="${HOME}/.config/gtk-3.0"
GTK3_CSS="${GTK3_DIR}/gtk.css"
IMPORT_LINE='@import url("flowmint-lockscreen.css");'

mkdir -p "$GTK3_DIR"
cp "${SCRIPT_DIR}/lockscreen.css" "${GTK3_DIR}/flowmint-lockscreen.css"
touch "$GTK3_CSS"
if ! grep -Fq "$IMPORT_LINE" "$GTK3_CSS"; then
    printf '\n%s\n' "$IMPORT_LINE" >> "$GTK3_CSS"
fi

python3 "${SCRIPT_DIR}/round-avatar.py"
