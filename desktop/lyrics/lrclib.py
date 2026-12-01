#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""LRCLIB API client with rate limiting, backoff, duration check, and local cache."""

import hashlib
import json
import pathlib
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from lrc import is_duration_match

USER_AGENT = "ThinkFlow/1.0 (https://github.com/ThinkFlow-Desktop/thinkflow-hud)"
API_BASE = "https://lrclib.net/api"
MIN_INTERVAL_S = 0.35
REQUEST_TIMEOUT_S = 5.0
NOT_FOUND_TTL_S = 7 * 24 * 3600

_COVER_LIVE_RE = re.compile(r"\b(cover|live|acoustic|remix|karaoke|tribute)\b", re.IGNORECASE)
_last_request_ts = 0.0


def cache_key(artist: str, title: str, duration_s: float) -> str:
    raw = f"{artist.strip().casefold()}|{title.strip().casefold()}|{int(round(duration_s))}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _http_get_json(url: str) -> tuple[int, object | None]:
    global _last_request_ts
    for attempt in range(3):
        elapsed = time.monotonic() - _last_request_ts
        if elapsed < MIN_INTERVAL_S:
            time.sleep(MIN_INTERVAL_S - elapsed)
        _last_request_ts = time.monotonic()
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_S) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return 404, None
            if exc.code < 500 or attempt == 2:
                return exc.code, None
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
            if attempt == 2:
                return 0, None
        time.sleep(0.4 * (2 ** attempt))
    return 0, None


def _is_cover_or_live_mismatch(query_text: str, candidate_text: str) -> bool:
    if _COVER_LIVE_RE.search(query_text):
        return False
    return bool(_COVER_LIVE_RE.search(candidate_text))


def _pick_best_candidate(
    candidates: list[dict],
    artist: str,
    title: str,
    duration_s: float,
    tolerance_s: float,
) -> dict | None:
    query_combined = f"{artist} {title}"
    best: tuple[float, dict] | None = None
    for item in candidates:
        if not isinstance(item, dict):
            continue
        cand_dur = item.get("duration")
        if not is_duration_match(duration_s, float(cand_dur) if cand_dur is not None else None, tolerance_s):
            continue
        if not item.get("instrumental") and not (item.get("syncedLyrics") or "").strip():
            continue
        cand_artist = str(item.get("artistName") or "")
        cand_title = str(item.get("trackName") or "")
        if _is_cover_or_live_mismatch(query_combined, f"{cand_artist} {cand_title}"):
            continue
        score = abs(duration_s - float(cand_dur))
        if artist and artist.casefold() in cand_artist.casefold():
            score -= 1.0
        if title and title.casefold() == cand_title.casefold():
            score -= 1.0
        if best is None or score < best[0]:
            best = (score, item)
    return best[1] if best else None


def fetch_lyrics(
    artist: str,
    title: str,
    album: str,
    duration_s: float,
    cache_dir: pathlib.Path,
    tolerance_s: float = 2.0,
    fetcher=_http_get_json,
) -> dict:
    """Return cached or LRCLIB-verified result: {kind, synced_lyrics, artist, title}."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    key = cache_key(artist, title, duration_s)
    cache_file = cache_dir / f"{key}.json"

    if cache_file.exists():
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            if cached.get("kind") != "not_found":
                return cached
            if time.time() - float(cached.get("cached_at", 0)) < NOT_FOUND_TTL_S:
                return cached
        except (OSError, json.JSONDecodeError, ValueError):
            pass

    if not title or duration_s <= 0:
        return {"kind": "not_found", "synced_lyrics": "", "artist": artist, "title": title}

    params: dict[str, str] = {"track_name": title, "duration": str(int(round(duration_s)))}
    if artist:
        params["artist_name"] = artist
    if album:
        params["album_name"] = album

    matched: dict | None = None
    status, data = fetcher(f"{API_BASE}/get?{urllib.parse.urlencode(params)}")
    if status == 200 and isinstance(data, dict):
        cand_dur = data.get("duration")
        if is_duration_match(duration_s, float(cand_dur) if cand_dur is not None else None, tolerance_s):
            if data.get("instrumental") or (data.get("syncedLyrics") or "").strip():
                matched = data

    if matched is None:
        search_params = {"track_name": title}
        if artist:
            search_params["artist_name"] = artist
        s_status, s_data = fetcher(f"{API_BASE}/search?{urllib.parse.urlencode(search_params)}")
        if s_status == 200 and isinstance(s_data, list):
            matched = _pick_best_candidate(s_data, artist, title, duration_s, tolerance_s)

    if matched is None:
        result = {
            "kind": "not_found",
            "synced_lyrics": "",
            "artist": artist,
            "title": title,
            "cached_at": time.time(),
        }
    elif matched.get("instrumental"):
        result = {
            "kind": "instrumental",
            "synced_lyrics": "",
            "artist": str(matched.get("artistName") or artist),
            "title": str(matched.get("trackName") or title),
            "cached_at": time.time(),
        }
    else:
        result = {
            "kind": "lyric",
            "synced_lyrics": str(matched.get("syncedLyrics") or ""),
            "artist": str(matched.get("artistName") or artist),
            "title": str(matched.get("trackName") or title),
            "cached_at": time.time(),
        }

    tmp = cache_file.with_suffix(".tmp")
    tmp.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    tmp.replace(cache_file)
    return result
