#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Read the current MPRIS player locally and format a compact Conky label."""

import json
import os
import pathlib
import subprocess
import time


def _max_chars() -> int:
    cfg = pathlib.Path(__file__).resolve().parent / "theme_vars.json"
    try:
        return int(json.loads(cfg.read_text(encoding="utf-8")).get("media_max_chars", 60))
    except (OSError, json.JSONDecodeError, ValueError):
        return 60


def spaced_label(text: str, limit: int = 60) -> str:
    if limit < 1:
        raise ValueError("limit must be positive")
    clean = " ".join(
        "".join(ch for ch in text if ch.isprintable() and ch != "$").split()
    ).upper()
    if len(clean) > limit:
        return clean[: limit - 1].rstrip(" .") + "…"
    return clean


def format_track(title: str, artist: str) -> str:
    t = " ".join(title.split())
    a = " ".join(artist.split())
    if not t:
        return "UNKNOWN TRACK"
    if a and a.casefold() in t.casefold():
        return t
    if a:
        return f"{t} — {a}"
    return t


def current_media(playerctl: str = "playerctl") -> tuple[bool, str]:
    is_id = (os.environ.get("LANGUAGE") or os.environ.get("LANG", "id")).lower().startswith("id")
    idle_text = "TIDAK ADA MEDIA" if is_id else "NO SONG PLAYING"
    limit = _max_chars()
    try:
        players_res = subprocess.run(
            [playerctl, "-l"], capture_output=True, text=True, timeout=1, check=False
        )
        players = [p.strip() for p in players_res.stdout.splitlines() if p.strip()]
        active_player = None
        for p in players:
            st = subprocess.run(
                [playerctl, "-p", p, "status"], capture_output=True, text=True, timeout=1, check=False
            )
            if st.returncode == 0 and st.stdout.strip() == "Playing":
                active_player = p
                break
        if not active_player:
            return False, idle_text
        meta = subprocess.run(
            [playerctl, "-p", active_player, "metadata", "--format", "{{title}}\t{{artist}}"],
            capture_output=True,
            text=True,
            timeout=1,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False, idle_text

    if meta.returncode != 0:
        return True, spaced_label("UNKNOWN TRACK", limit)
    parts = meta.stdout.rstrip("\n").split("\t", 1)
    title = parts[0] if parts else ""
    artist = parts[1] if len(parts) > 1 else ""
    return True, spaced_label(format_track(title, artist), limit)


def conky_label(playing: bool, label: str, now: float | None = None) -> str:
    limit = _max_chars()
    if not playing:
        return f"${{color #9A9A9E}}{spaced_label(label, limit)}${{color}}"
    phase = int((time.time() if now is None else now) / 1.5) % 2
    dot_color = "#E2231A" if phase == 0 else "#64110D"
    return f"${{color {dot_color}}}●${{color}}  ${{color #F2F2F2}}{label}${{color}}"


if __name__ == "__main__":
    is_playing, text = current_media()
    print(conky_label(is_playing, text))
