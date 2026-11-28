#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Rollback script for FlowMint Phase 3.

set -euo pipefail

rm -f "${HOME}/.local/bin/flowmint-taskmanager" \
      "${HOME}/.local/bin/flowmint-settings" \
      "${HOME}/.local/bin/flowmint-files" \
      "${HOME}/.local/bin/flowmint-power" \
      "${HOME}/.local/share/applications/flowmint-taskmanager.desktop" \
      "${HOME}/.local/share/applications/flowmint-settings.desktop" \
      "${HOME}/.local/share/applications/flowmint-files.desktop" \
      "${HOME}/.local/share/applications/flowmint-power.desktop" \
      "${HOME}/.local/share/dbus-1/services/org.freedesktop.FileManager1.service"

if command -v xdg-mime >/dev/null 2>&1; then
    for fm_desktop in nemo.desktop org.gnome.Nautilus.desktop thunar.desktop org.kde.dolphin.desktop pcmanfm.desktop; do
        if [ -f "/usr/share/applications/${fm_desktop}" ]; then
            xdg-mime default "${fm_desktop}" inode/directory || true
            break
        fi
    done
fi

python3 - <<'PY'
import ast, subprocess

slot = "flowmint-taskmanager"
raw = subprocess.run(
    ["gsettings", "get", "org.cinnamon.desktop.keybindings", "custom-list"],
    capture_output=True, text=True, check=False
).stdout.strip().removeprefix("@as ").strip()
items = ast.literal_eval(raw) if raw else []
filtered = [i for i in items if i != slot]
formatted = "[" + ", ".join(f"'{i}'" for i in filtered) + "]"
subprocess.run(["gsettings", "set", "org.cinnamon.desktop.keybindings", "custom-list", formatted], check=False)
subprocess.run(["dconf", "reset", "-f", f"/org/cinnamon/desktop/keybindings/custom-keybindings/{slot}/"], check=False)
PY

echo "Rollback FlowMint Fase 3 selesai."
