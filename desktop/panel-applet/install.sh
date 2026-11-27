#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Installer idempotent untuk FlowMint Clock Hub (panel atas Cinnamon)

set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
APPLET_UUID="flowmint-clock@flowmint"
APPLET_SRC="${SCRIPT_DIR}/${APPLET_UUID}"
APPLET_DEST="${HOME}/.local/share/cinnamon/applets/${APPLET_UUID}"
STATE_DIR="${HOME}/.local/state/flowmint"
BACKUP_JSON="${STATE_DIR}/panel-clock-hub-backup.json"
CONKY_DIR="${HOME}/.config/flowmint/desktop"

mkdir -p "${HOME}/.local/share/cinnamon/applets" "${HOME}/.local/bin" "${STATE_DIR}"

# 1. Cadangan dconf & state panel sebelum modifikasi (hanya sekali saat belum ada)
if [[ ! -f "${HOME}/cinnamon-backup.dconf" ]]; then
    dconf dump /org/cinnamon/ > "${HOME}/cinnamon-backup.dconf"
fi

if [[ ! -f "${BACKUP_JSON}" ]]; then
    python3 - <<'PY'
import json, pathlib, subprocess

backup_path = pathlib.Path.home() / ".local/state/flowmint/panel-clock-hub-backup.json"
enabled = subprocess.run(["gsettings", "get", "org.cinnamon", "enabled-applets"], capture_output=True, text=True, check=True).stdout.strip()
heights = subprocess.run(["gsettings", "get", "org.cinnamon", "panels-height"], capture_output=True, text=True, check=True).stdout.strip()
backup_path.write_text(json.dumps({"enabled_applets": enabled, "panels_height": heights}, indent=2), encoding="utf-8")
PY
fi

# 2. Pasang applet & flowmint-desktop terbaru (tanpa agenda.conf & media.conf)
rm -rf "${APPLET_DEST}"
cp -a "${APPLET_SRC}" "${APPLET_DEST}"

# Sesuaikan nilai default ukuran font jam/tanggal bila masih memakai nilai lama (10 / 7)
SPICE_CFG="${HOME}/.config/cinnamon/spices/${APPLET_UUID}/99.json"
if [[ -f "${SPICE_CFG}" ]]; then
    python3 - "${SPICE_CFG}" <<'PY'
import json, pathlib, sys
p = pathlib.Path(sys.argv[1])
try:
    data = json.loads(p.read_text(encoding="utf-8"))
    changed = False
    if isinstance(data.get("clock-font-size"), dict) and data["clock-font-size"].get("value") == 10:
        data["clock-font-size"]["value"] = 8.5
        changed = True
    if isinstance(data.get("date-font-size"), dict) and data["date-font-size"].get("value") == 7:
        data["date-font-size"]["value"] = 6.5
        changed = True
    if changed:
        p.write_text(json.dumps(data, indent=2), encoding="utf-8")
except Exception:
    pass
PY
fi

if [[ -f "${SCRIPT_DIR}/../flowmint-desktop" ]]; then
    cp "${SCRIPT_DIR}/../flowmint-desktop" "${HOME}/.local/bin/flowmint-desktop"
    chmod +x "${HOME}/.local/bin/flowmint-desktop"
fi

# 3. Bersihkan elemen desktop Conky yang tumpang tindih (agenda & sedang diputar)
for dead_file in "agenda.conf" "media.conf" "agenda.py" "media.py"; do
    rm -f "${CONKY_DIR}/${dead_file}"
done
pkill -f "conky -c .*agenda\.conf" 2>/dev/null || true
pkill -f "conky -c .*media\.conf" 2>/dev/null || true

# 4. Atur tinggi panel atas maksimal 30 px & ganti calendar/notifications bawaan di panel2:center
python3 - <<'PY'
import ast, subprocess

def get_list(key: str) -> list[str]:
    raw = subprocess.run(["gsettings", "get", "org.cinnamon", key], capture_output=True, text=True, check=True).stdout.strip()
    val = ast.literal_eval(raw.removeprefix("@as "))
    return [str(x) for x in val]

def set_list(key: str, items: list[str]) -> None:
    fmt = "[" + ", ".join("'" + s.replace("\\", "\\\\").replace("'", "\\'") + "'" for s in items) + "]"
    subprocess.run(["gsettings", "set", "org.cinnamon", key, fmt], check=True)

heights = get_list("panels-height")
new_heights = []
seen_p2 = False
for h in heights:
    pid, _, px = h.partition(":")
    val = int(px) if px.isdigit() else 30
    if pid == "2":
        seen_p2 = True
        new_heights.append("2:30")
    else:
        new_heights.append(f"{pid}:{min(val, 30)}")
if not seen_p2:
    new_heights.append("2:30")
set_list("panels-height", new_heights)

applets = get_list("enabled-applets")
filtered = []
for a in applets:
    if a.startswith("panel2:center:") and (":calendar@cinnamon.org:" in a or ":notifications@cinnamon.org:" in a or ":flowmint-clock@flowmint:" in a):
        continue
    filtered.append(a)
filtered.append("panel2:center:0:flowmint-clock@flowmint:99")
set_list("enabled-applets", filtered)
PY

echo "FlowMint Clock Hub berhasil dipasang (panel2 <= 30 px, applet bawaan diganti, Conky agenda/media dibersihkan)."
