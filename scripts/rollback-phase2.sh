#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Rollback script for FlowMint Phase 2 (removes Control Center & Launchpad applets).

set -euo pipefail

python3 - <<'PY'
import ast, subprocess

raw = subprocess.run(
    ["gsettings", "get", "org.cinnamon", "enabled-applets"],
    capture_output=True, text=True, check=False
).stdout.strip().removeprefix("@as ").strip()
applets = ast.literal_eval(raw) if raw else []
filtered = [
    a for a in applets
    if "flowmint-cc@flowmint" not in a and "flowmint-launchpad@flowmint" not in a
]
formatted = "[" + ", ".join(f"'{a}'" for a in filtered) + "]"
subprocess.run(["gsettings", "set", "org.cinnamon", "enabled-applets", formatted], check=False)
PY

rm -rf "${HOME}/.local/share/cinnamon/applets/flowmint-cc@flowmint"
rm -rf "${HOME}/.local/share/cinnamon/applets/flowmint-launchpad@flowmint"

echo "Rollback FlowMint Fase 2 selesai."
