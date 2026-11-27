#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Rollback idempotent FlowMint Clock Hub -> mengembalikan applet kalender & notifikasi bawaan

set -euo pipefail

APPLET_UUID="flowmint-clock@flowmint"
APPLET_DEST="${HOME}/.local/share/cinnamon/applets/${APPLET_UUID}"
BACKUP_JSON="${HOME}/.local/state/flowmint/panel-clock-hub-backup.json"

if [[ -f "${BACKUP_JSON}" ]]; then
    python3 - <<'PY'
import json, pathlib, subprocess

backup_path = pathlib.Path.home() / ".local/state/flowmint/panel-clock-hub-backup.json"
data = json.loads(backup_path.read_text(encoding="utf-8"))
if data.get("enabled_applets"):
    subprocess.run(["gsettings", "set", "org.cinnamon", "enabled-applets", data["enabled_applets"]], check=True)
if data.get("panels_height"):
    subprocess.run(["gsettings", "set", "org.cinnamon", "panels-height", data["panels_height"]], check=True)
PY
else
    python3 - <<'PY'
import ast, subprocess

raw = subprocess.run(["gsettings", "get", "org.cinnamon", "enabled-applets"], capture_output=True, text=True, check=True).stdout.strip()
items = [str(x) for x in ast.literal_eval(raw.removeprefix("@as ")) if ":flowmint-clock@flowmint:" not in str(x)]
items.extend([
    "panel2:center:0:calendar@cinnamon.org:13",
    "panel2:center:1:notifications@cinnamon.org:5",
])
fmt = "[" + ", ".join("'" + s.replace("\\", "\\\\").replace("'", "\\'") + "'" for s in items) + "]"
subprocess.run(["gsettings", "set", "org.cinnamon", "enabled-applets", fmt], check=True)
PY
fi

rm -rf "${APPLET_DEST}"
echo "FlowMint Clock Hub dihapus dan panel atas dipulihkan ke applet bawaan."
