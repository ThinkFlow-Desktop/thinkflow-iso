#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Idempotent installer for FlowMint Phase 3 (F6 Task Manager, F7 Settings; F8 Files uses Nemo as default).

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

mkdir -p "${HOME}/.local/bin" "${HOME}/.local/share/applications"

# 1. Install executable Python GTK3 apps
cp "${REPO_ROOT}/apps/task-manager/flowmint_taskmanager.py" "${HOME}/.local/bin/flowmint-taskmanager"
cp "${REPO_ROOT}/apps/settings/flowmint_settings.py" "${HOME}/.local/bin/flowmint-settings"
cp "${REPO_ROOT}/apps/files/flowmint_files.py" "${HOME}/.local/bin/flowmint-files"
cp "${REPO_ROOT}/apps/power/flowmint_power.py" "${HOME}/.local/bin/flowmint-power"
chmod +x "${HOME}/.local/bin/flowmint-taskmanager" "${HOME}/.local/bin/flowmint-settings" "${HOME}/.local/bin/flowmint-files" "${HOME}/.local/bin/flowmint-power"

# 2. Install FlowMint Power icon + .desktop launchers with absolute Exec path
if [[ -f "${REPO_ROOT}/shell/icons/build_icons.py" ]]; then
    python3 "${REPO_ROOT}/shell/icons/build_icons.py" "${HOME}/.local/share/icons/FlowMint" >/dev/null 2>&1 || true
    python3 "${REPO_ROOT}/shell/icons/build_icons.py" "${HOME}/.local/share/icons/hicolor" >/dev/null 2>&1 || true
    command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -f -t "${HOME}/.local/share/icons/hicolor" >/dev/null 2>&1 || true
fi
for pair in \
    "flowmint-taskmanager.desktop:flowmint-taskmanager" \
    "flowmint-settings.desktop:flowmint-settings" \
    "flowmint-files.desktop:flowmint-files" \
    "flowmint-power.desktop:flowmint-power"; do
    file="${pair%%:*}"
    bin="${pair##*:}"
    sed "s|Exec=${bin}|Exec=${HOME}/.local/bin/${bin}|g" \
        "${REPO_ROOT}/assets/desktop/${file}" > "${HOME}/.local/share/applications/${file}"
done

# 3. Register Ctrl+Shift+Esc shortcut for FlowMint Task Manager in Cinnamon (write values BEFORE custom-list)
python3 - <<'PY'
import ast, pathlib, subprocess

slot = "flowmint-taskmanager"
base = f"/org/cinnamon/desktop/keybindings/custom-keybindings/{slot}/"
cmd_path = str(pathlib.Path.home() / ".local/bin/flowmint-taskmanager")

# Write entry properties FIRST so Cinnamon sees complete values when custom-list changes
subprocess.run(["dconf", "write", f"{base}name", "'ThinkFlow Task Manager'"], check=False)
subprocess.run(["dconf", "write", f"{base}command", f"'{cmd_path}'"], check=False)
subprocess.run(["dconf", "write", f"{base}binding", "['<Primary><Shift>Escape']"], check=False)

raw = subprocess.run(
    ["gsettings", "get", "org.cinnamon.desktop.keybindings", "custom-list"],
    capture_output=True, text=True, check=False
).stdout.strip().removeprefix("@as ").strip()
items = [i for i in (ast.literal_eval(raw) if raw else []) if i != slot]
# Remove then re-add so Cinnamon keybinding listener always refreshes live
without = "[" + ", ".join(f"'{i}'" for i in items) + "]"
subprocess.run(["gsettings", "set", "org.cinnamon.desktop.keybindings", "custom-list", without], check=False)
items.append(slot)
with_slot = "[" + ", ".join(f"'{i}'" for i in items) + "]"
subprocess.run(["gsettings", "set", "org.cinnamon.desktop.keybindings", "custom-list", with_slot], check=False)
PY

mkdir -p "${HOME}/.local/share/dbus-1/services"
cat > "${HOME}/.local/share/dbus-1/services/org.freedesktop.FileManager1.service" <<EOF
[D-BUS Service]
Name=org.freedesktop.FileManager1
Exec=${HOME}/.local/bin/flowmint-files
EOF

if command -v xdg-mime >/dev/null 2>&1; then
    xdg-mime default flowmint-files.desktop inode/directory
fi

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "${HOME}/.local/share/applications" || true
fi

echo "FlowMint Fase 3 (Task Manager + Ctrl+Shift+Esc, Settings, FlowMint Files default) berhasil dipasang."
