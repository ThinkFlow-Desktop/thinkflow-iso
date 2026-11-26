#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Pakai: bash set-wallpaper.sh [default|minimal|flow|horizon|dots|eclipse|monogram] [1366x768|1920x1080|2560x1440|3840x2160]
set -euo pipefail
SRC="$(cd "$(dirname "$0")" && pwd)"
DST="$HOME/.local/share/backgrounds/FlowMint"
VAR="${1:-default}"; SIZE="${2:-1366x768}"
mkdir -p "$DST" && cp -f "$SRC"/flowmint-*.jpg "$DST"/
F="$DST/flowmint-$VAR-$SIZE.jpg"
[ -f "$F" ] || { echo "Tidak ditemukan: $F"; exit 1; }
gsettings set org.cinnamon.desktop.background picture-uri "file://$F"
gsettings set org.cinnamon.desktop.background picture-options zoom
echo "Wallpaper diatur: $F"
