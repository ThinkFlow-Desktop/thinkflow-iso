#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Idempotent installer for FlowMint Phase 1 (F1 Desktop Liquid Glass + F5 Lock screen + F2 Start Menu).

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
BACKUP_FILE="${HOME}/cinnamon-backup.dconf"
APPLY_WALLPAPER=0

for arg in "$@"; do
    case "$arg" in
        --apply-wallpaper) APPLY_WALLPAPER=1 ;;
        *) echo "Opsi tidak dikenal: $arg" >&2; exit 1 ;;
    esac
done

# 1. Preserve original Cinnamon backup if not already created
if [[ ! -f "$BACKUP_FILE" ]]; then
    dconf dump /org/cinnamon/ > "$BACKUP_FILE"
    echo "Backup Cinnamon disimpan di $BACKUP_FILE"
fi

# 2. Install Cinnamon glass themes (idempotent overwrite)
mkdir -p "${HOME}/.themes"
rm -rf "${HOME}/.themes/FlowMint-Dark" "${HOME}/.themes/FlowMint-Light"
cp -r "${REPO_ROOT}/shell/theme-glass/FlowMint-Dark" "${HOME}/.themes/FlowMint-Dark"
cp -r "${REPO_ROOT}/shell/theme-glass/FlowMint-Light" "${HOME}/.themes/FlowMint-Light"

# 3. Install FlowMint 3-column Start Menu applet & swap menu@cinnamon.org in-place
APPLET_DIR="${HOME}/.local/share/cinnamon/applets/flowmint-menu@flowmint"
mkdir -p "${HOME}/.local/share/cinnamon/applets"
rm -rf "$APPLET_DIR"
cp -r "${REPO_ROOT}/shell/start-menu/flowmint-menu@flowmint" "$APPLET_DIR"

python3 - <<'PY'
import ast, subprocess
raw = subprocess.run(
    ["gsettings", "get", "org.cinnamon", "enabled-applets"],
    capture_output=True, text=True, check=False
).stdout.strip().removeprefix("@as ").strip()
applets = ast.literal_eval(raw) if raw else []
if not any("flowmint-menu@flowmint" in a for a in applets):
    replaced = False
    new_applets = []
    for a in applets:
        if "menu@cinnamon.org" in a and not replaced:
            new_applets.append(a.replace("menu@cinnamon.org", "flowmint-menu@flowmint"))
            replaced = True
        else:
            new_applets.append(a)
    if not replaced:
        new_applets.insert(0, "panel2:left:0:flowmint-menu@flowmint:0")
    formatted = "[" + ", ".join(f"'{a}'" for a in new_applets) + "]"
    subprocess.run(["gsettings", "set", "org.cinnamon", "enabled-applets", formatted], check=False)
PY

# 4. Install flowmint-mode CLI & one-click desktop launchers
mkdir -p "${HOME}/.local/bin" "${HOME}/.local/share/applications"
cp "${REPO_ROOT}/scripts/flowmint-mode" "${HOME}/.local/bin/flowmint-mode"
chmod +x "${HOME}/.local/bin/flowmint-mode"

for desktop in flowmint-toggle-theme.desktop flowmint-toggle-saver.desktop; do
    sed "s|Exec=flowmint-mode|Exec=${HOME}/.local/bin/flowmint-mode|g" \
        "${REPO_ROOT}/assets/desktop/${desktop}" > "${HOME}/.local/share/applications/${desktop}"
done

# 5. Apply panel layout, dark glass theme, and clean lock screen
bash "${REPO_ROOT}/shell/layout/apply-layout.sh"
"${HOME}/.local/bin/flowmint-mode" dark
bash "${REPO_ROOT}/shell/lockscreen/apply-lockscreen.sh"

# 6. Optional: apply original FlowMint wallpaper (keeps user's personal wallpaper by default)
if [[ "$APPLY_WALLPAPER" -eq 1 ]]; then
    WALLPAPER_URI="file://${REPO_ROOT}/assets/wallpapers/flowmint-carbon-red.svg"
    gsettings set org.cinnamon.desktop.background picture-uri "$WALLPAPER_URI"
fi

echo "FlowMint Fase 1 (+ Start Menu 3-kolom) berhasil dipasang."
