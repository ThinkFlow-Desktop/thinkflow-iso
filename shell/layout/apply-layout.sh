#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# FlowMint F1 layout: compact bottom dock (30px floating capsule) + top bar (26px) for 1366x768.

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

# Panel 1 = bottom dock (30px floating capsule), Panel 2 = top bar (26px), no autohide
run_gs set org.cinnamon panels-enabled "['1:0:bottom', '2:0:top']"
run_gs set org.cinnamon panels-height "['1:30', '2:26']"
run_gs set org.cinnamon panels-autohide "['1:false', '2:false']"
run_gs set org.cinnamon panel-zone-icon-sizes '[{"panelId": 1, "left": 0, "center": -1, "right": 0}, {"panelId": 2, "left": 16, "center": 16, "right": 16}]'
run_gs set org.cinnamon panel-zone-symbolic-icon-sizes '[{"panelId": 1, "left": 20, "center": 12, "right": 16}, {"panelId": 2, "left": 15, "center": 15, "right": 15}]'
run_gs set org.cinnamon desktop-effects true
run_gs set org.cinnamon desktop-effects-map true
run_gs set org.cinnamon desktop-effects-close true
run_gs set org.cinnamon desktop-effects-minimize true
run_gs set org.cinnamon desktop-effects-change-size true
run_gs set org.cinnamon desktop-effects-sizechange-effect "scale"
run_gs set org.cinnamon desktop-effects-sizechange-transition "easeOutQuad"
run_gs set org.cinnamon desktop-effects-sizechange-time 120
run_gs set org.cinnamon window-effect-speed 1
run_gs set org.cinnamon.muffin unredirect-fullscreen-windows true

# Enable installed FlowMint Cinnamon extensions (rounded corners, 5s notification, lyrics; BlurCinnamon optional)
EXT_BASE="${HOME}/.local/share/cinnamon/extensions"
EXT_LIST=()
for uuid in "flowmint-corners@flowmint" "flowmint-notif@flowmint" "flowmint-lyrics@flowmint"; do
    if [[ -d "${EXT_BASE}/${uuid}" ]]; then
        EXT_LIST+=("'${uuid}'")
    fi
done

if [[ "${#EXT_LIST[@]}" -gt 0 ]]; then
    IFS=", "
    FORMATTED="[${EXT_LIST[*]}]"
    unset IFS
    run_gs set org.cinnamon enabled-extensions "$FORMATTED"
else
    echo "Info: Ekstensi FlowMint belum terpasang di ${EXT_BASE}; tata letak tetap diterapkan."
fi
