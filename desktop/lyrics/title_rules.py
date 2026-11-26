#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Clean browser/YouTube/MPRIS track titles and extract (artist, title)."""

import re

# Editable cleaning rules for browser/YouTube/MPRIS metadata
BRACKET_NOISE_PATTERNS = (
    r"\[(?:mv|official\s*(?:music\s*)?video|official\s*audio|lyric\s*video|lyrics?|color\s*coded(?:\s*lyrics)?|hd|4k|8k|sub\s*indo|eng\s*sub)\]",
    r"\((?:official\s*(?:music\s*)?video|official\s*audio|lyric\s*video|lyrics?|mv|hd|4k|audio|video)\)",
)

PIPE_NOISE_PATTERN = r"\s*\|\s*(?:color\s*coded(?:\s*lyrics)?|lyrics?|lyric\s*video|official\s*(?:video|audio)|mv|hd|4k).*$"
TRAILING_NOISE_PATTERN = r"\s+(?:official\s+(?:music\s+)?video|official\s+audio|lyric\s+video|color\s+coded(?:\s+lyrics)?|mv|4k|hd)$"
TOPIC_SUFFIX_PATTERN = r"\s+-\s+topic$"


def _clean_segment(text: str) -> str:
    s = " ".join(text.split()).strip()
    for pat in BRACKET_NOISE_PATTERNS:
        s = re.sub(pat, "", s, flags=re.IGNORECASE)
    s = re.sub(PIPE_NOISE_PATTERN, "", s, flags=re.IGNORECASE)
    s = re.sub(TRAILING_NOISE_PATTERN, "", s, flags=re.IGNORECASE)
    s = re.sub(TOPIC_SUFFIX_PATTERN, "", s, flags=re.IGNORECASE)
    return " ".join(s.split()).strip(" -|—")


def clean_metadata(raw_title: str, raw_artist: str = "") -> tuple[str, str]:
    """Return normalized (artist, title) from MPRIS title and artist/channel."""
    channel = _clean_segment(raw_artist)
    title_part = raw_title.strip()

    # Strip trailing em-dash channel suffix e.g. " — JKT48" or " — HINAHINUNU"
    if " — " in title_part:
        left, right = title_part.rsplit(" — ", 1)
        if not channel:
            channel = _clean_segment(right)
        title_part = left

    cleaned = _clean_segment(title_part)

    # Handle "Artist - Title" or "Title - Artist" when artist is missing or matches channel
    if " - " in cleaned:
        left, right = [p.strip() for p in cleaned.split(" - ", 1)]
        if channel and right.casefold() == channel.casefold():
            return channel, _clean_segment(left)
        if channel and left.casefold() == channel.casefold():
            return channel, _clean_segment(right)
        if not channel:
            return _clean_segment(left), _clean_segment(right)
        return _clean_segment(left), _clean_segment(right)

    return channel, cleaned
