#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""LRC timestamp parser and duration validator."""

from bisect import bisect_right
import re

LRC_TAG_RE = re.compile(r"\[(\d{1,3}):(\d{2})(?:[.:](\d{1,3}))?\]")


def parse_lrc(lrc_text: str) -> list[tuple[float, str]]:
    """Parse synced LRC text into sorted (timestamp_seconds, line) pairs."""
    if not lrc_text:
        return []
    entries: list[tuple[float, str]] = []
    for raw_line in lrc_text.splitlines():
        tags = list(LRC_TAG_RE.finditer(raw_line))
        if not tags:
            continue
        lyric = LRC_TAG_RE.sub("", raw_line).strip()
        for match in tags:
            minutes = int(match.group(1))
            seconds = int(match.group(2))
            frac = match.group(3) or "0"
            ms = int(frac.ljust(3, "0")[:3])
            ts = minutes * 60.0 + seconds + ms / 1000.0
            entries.append((ts, lyric))
    entries.sort(key=lambda item: item[0])
    return entries


def active_line(
    entries: list[tuple[float, str]],
    position_s: float,
    offset_s: float = 0.0,
    latency_s: float = 0.0,
) -> tuple[str, str]:
    """Return (kind, line) for effective time; empty LRC line falls back to note."""
    if not entries:
        return "note", "♪"
    effective = position_s + offset_s + latency_s
    timestamps = [item[0] for item in entries]
    idx = bisect_right(timestamps, effective) - 1
    if idx < 0:
        return "note", "♪"
    text = entries[idx][1].strip()
    if not text:
        return "note", "♪"
    return "lyric", text


def is_duration_match(
    player_duration_s: float | None,
    lrc_duration_s: float | None,
    tolerance_s: float = 2.0,
) -> bool:
    """Validate that player and LRCLIB durations match within tolerance_s."""
    if player_duration_s is None or lrc_duration_s is None:
        return False
    if player_duration_s <= 0 or lrc_duration_s <= 0:
        return False
    return abs(player_duration_s - lrc_duration_s) <= tolerance_s
