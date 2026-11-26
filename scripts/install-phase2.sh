#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Idempotent installer for FlowMint Phase 2 (F3 Control Center).

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
APPLET_BASE="${HOME}/.local/share/cinnamon/applets"

mkdir -p "$APPLET_BASE"

# 1. Install F3 Control Center
rm -rf "${APPLET_BASE}/flowmint-cc@flowmint" "${APPLET_BASE}/flowmint-launchpad@flowmint"
cp -r "${REPO_ROOT}/shell/control-center/flowmint-cc@flowmint" "${APPLET_BASE}/flowmint-cc@flowmint"

# 2. Register Control Center applet in panel2 cleanly (idempotent)
python3 - <<'PY'
import ast, subprocess

raw = subprocess.run(
    ["gsettings", "get", "org.cinnamon", "enabled-applets"],
    capture_output=True, text=True, check=False
).stdout.strip().removeprefix("@as ").strip()
applets = [a for a in (ast.literal_eval(raw) if raw else []) if "flowmint-launchpad@flowmint" not in a]

if not any("flowmint-cc@flowmint" in a for a in applets):
    applets.append("panel2:right:8:flowmint-cc@flowmint:21")

formatted = "[" + ", ".join(f"'{a}'" for a in applets) + "]"
subprocess.run(["gsettings", "set", "org.cinnamon", "enabled-applets", formatted], check=False)
PY

echo "FlowMint Fase 2 (Control Center) berhasil dipasang."
