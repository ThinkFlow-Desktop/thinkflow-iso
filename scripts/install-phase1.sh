#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Idempotent installer for FlowMint Phase 1 (F1 Desktop Liquid Glass + F5 Lock screen + F2 Start Menu + Extensions + Sound/Cursor/Icon themes).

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

# 3. Install FlowMint Cinnamon extensions (GPU 4-corner rounding, 5s notification bar, lyrics capsule)
EXT_BASE="${HOME}/.local/share/cinnamon/extensions"
mkdir -p "$EXT_BASE"

rm -rf "${EXT_BASE}/flowmint-corners@flowmint" "${EXT_BASE}/flowmint-notif@flowmint" "${EXT_BASE}/flowmint-lyrics@flowmint"
cp -r "${REPO_ROOT}/shell/rounded-corners/flowmint-corners@flowmint" "${EXT_BASE}/flowmint-corners@flowmint"
cp -r "${REPO_ROOT}/shell/notifications/flowmint-notif@flowmint" "${EXT_BASE}/flowmint-notif@flowmint"
mkdir -p "${EXT_BASE}/flowmint-lyrics@flowmint"
cp -r "${REPO_ROOT}/desktop/lyrics/extension/"* "${EXT_BASE}/flowmint-lyrics@flowmint/"

# 4. Build & install FlowMint sound theme, cursor theme, and dark/light icon themes
python3 "${REPO_ROOT}/shell/sounds/build-sound-theme.py" "${HOME}/.local/share/sounds/FlowMint"
python3 "${REPO_ROOT}/shell/icons/build_icons.py" "${HOME}/.local/share/icons/FlowMint"
python3 "${REPO_ROOT}/shell/icons/build-light-icons.py" "${HOME}/.local/share/icons/FlowMint-Light"
if command -v xcursorgen >/dev/null 2>&1; then
    python3 "${REPO_ROOT}/shell/cursors/build-cursor-theme.py" "${HOME}/.local/share/icons/FlowMint-Cursors"
    gsettings set org.cinnamon.desktop.interface cursor-theme "'FlowMint-Cursors'"
fi
gsettings set org.cinnamon.desktop.sound theme-name "'FlowMint'"
gsettings set org.cinnamon.desktop.sound event-sounds true

# 5. Install FlowMint 3-column Start Menu applet & FlowSuite category definition
APPLET_DIR="${HOME}/.local/share/cinnamon/applets/flowmint-menu@flowmint"
mkdir -p "${HOME}/.local/share/cinnamon/applets" \
         "${HOME}/.config/menus/applications-merged" \
         "${HOME}/.local/share/desktop-directories"
rm -rf "$APPLET_DIR"
cp -r "${REPO_ROOT}/shell/start-menu/flowmint-menu@flowmint" "$APPLET_DIR"
cp "${REPO_ROOT}/assets/menus/flowsuite.menu" "${HOME}/.config/menus/applications-merged/flowsuite.menu"
cp "${REPO_ROOT}/assets/menus/flowsuite.directory" "${HOME}/.local/share/desktop-directories/flowsuite.directory"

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

# 6. Install flowmint-mode, flowmint-eco, flowmint-desktop, flowmint-viz & one-click desktop launchers
mkdir -p "${HOME}/.local/bin" "${HOME}/.local/share/applications" "${HOME}/.config/autostart"
cp -f "${REPO_ROOT}/scripts/flowmint-mode" "${HOME}/.local/bin/flowmint-mode"
cp -f "${REPO_ROOT}/desktop/flowmint-eco" "${HOME}/.local/bin/flowmint-eco"
cp -f "${REPO_ROOT}/desktop/flowmint-desktop" "${HOME}/.local/bin/flowmint-desktop"
cp -f "${REPO_ROOT}/desktop/flowmint-viz" "${HOME}/.local/bin/flowmint-viz"
ln -sfn "${REPO_ROOT}/desktop/lyrics/flowmint_lyrics.py" "${HOME}/.local/bin/flowmint-lyrics"
chmod +x "${HOME}/.local/bin/flowmint-mode" \
         "${HOME}/.local/bin/flowmint-eco" \
         "${HOME}/.local/bin/flowmint-desktop" \
         "${HOME}/.local/bin/flowmint-viz" \
         "${REPO_ROOT}/desktop/lyrics/flowmint_lyrics.py"

cat > "${HOME}/.config/autostart/flowmint-viz.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=FlowMint Audio Visualizer
Exec=${HOME}/.local/bin/flowmint-viz
X-GNOME-Autostart-enabled=true
NoDisplay=true
EOF

cat > "${HOME}/.config/autostart/flowmint-eco-default.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=FlowMint Eco Default
Exec=${HOME}/.local/bin/flowmint-mode saver-on
X-GNOME-Autostart-Delay=2
X-GNOME-Autostart-enabled=true
NoDisplay=true
EOF

for desktop in flowmint-toggle-theme.desktop flowmint-toggle-saver.desktop; do
    sed "s|Exec=flowmint-mode|Exec=${HOME}/.local/bin/flowmint-mode|g" \
        "${REPO_ROOT}/assets/desktop/${desktop}" > "${HOME}/.local/share/applications/${desktop}"
    if ! grep -q "^NoDisplay=" "${HOME}/.local/share/applications/${desktop}"; then
        echo "NoDisplay=true" >> "${HOME}/.local/share/applications/${desktop}"
    fi
done

# 7. Apply panel layout, dark glass theme, and clean lock screen
bash "${REPO_ROOT}/shell/layout/apply-layout.sh"
"${HOME}/.local/bin/flowmint-mode" dark
bash "${REPO_ROOT}/shell/lockscreen/apply-lockscreen.sh"

# 8. Install FlowMint wallpapers (3840x2160 only, clean names) & register in Cinnamon Backgrounds chooser
mkdir -p "${HOME}/.local/share/backgrounds/FlowMint" "${HOME}/.config/cinnamon/backgrounds"
for pair in \
    "default:Original" \
    "minimal:Minimal" \
    "flow:Flow" \
    "horizon:Horizon" \
    "dots:Dots" \
    "eclipse:Eclipse" \
    "monogram:Monogram"; do
    var="${pair%%:*}"
    label="${pair##*:}"
    src="${REPO_ROOT}/assets/wallpapers/flowmint-${var}-3840x2160.jpg"
    if [[ -f "$src" ]]; then
        cp -f "$src" "${HOME}/.local/share/backgrounds/FlowMint/FlowMint Default ${label}.jpg"
    fi
done
USER_BG_LIST="${HOME}/.config/cinnamon/backgrounds/user-folders.lst"
if [[ ! -f "$USER_BG_LIST" ]] || ! grep -qxF "${HOME}/.local/share/backgrounds/FlowMint" "$USER_BG_LIST"; then
    echo "${HOME}/.local/share/backgrounds/FlowMint" >> "$USER_BG_LIST"
fi
if [[ "$APPLY_WALLPAPER" -eq 1 ]]; then
    WALLPAPER_URI="file://${HOME}/.local/share/backgrounds/FlowMint/FlowMint Default Original.jpg"
    gsettings set org.cinnamon.desktop.background picture-uri "$WALLPAPER_URI"
    gsettings set org.cinnamon.desktop.background picture-options zoom
    if gsettings list-keys org.cinnamon.desktop.background | grep -qx "picture-uri-dark"; then
        gsettings set org.cinnamon.desktop.background picture-uri-dark "$WALLPAPER_URI"
    fi
fi

echo "FlowMint Fase 1 (+ Start Menu 3-kolom, Sudut Membulat GPU, Suara, Kursor & Ikon) berhasil dipasang."
