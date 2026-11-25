#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# FlowMint F1 layout: compact bottom dock (22px, original size) + top bar (26px) for 1366x768.

set -euo pipefail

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

# Panel 1 = bottom dock (22px, compact aesthetic), Panel 2 = top bar (26px), no autohide
run_gs set org.cinnamon panels-enabled "['1:0:bottom', '2:0:top']"
run_gs set org.cinnamon panels-height "['1:22', '2:26']"
run_gs set org.cinnamon panels-autohide "['1:false', '2:false']"

# Enable Blur Cinnamon if installed
if [[ -d "${HOME}/.local/share/cinnamon/extensions/BlurCinnamon@klangman" ]]; then
    run_gs set org.cinnamon enabled-extensions "['BlurCinnamon@klangman']"
else
    echo "Info: BlurCinnamon@klangman belum terpasang; tata letak tetap diterapkan tanpa blur."
fi
