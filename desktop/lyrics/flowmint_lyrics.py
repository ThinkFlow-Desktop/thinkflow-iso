#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""FlowMint synchronized lyrics daemon and CLI (LRCLIB + MPRIS)."""

import array
import json
import math
import os
import pathlib
import shutil
import signal
import subprocess
import sys
import threading
import time

HERE = pathlib.Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from lrc import active_line, parse_lrc  # noqa: E402
from lrclib import fetch_lyrics  # noqa: E402
from title_rules import clean_metadata  # noqa: E402

CONFIG_DIR = pathlib.Path(os.environ.get("XDG_CONFIG_HOME", pathlib.Path.home() / ".config")) / "flowmint"
CACHE_DIR = pathlib.Path(os.environ.get("XDG_CACHE_HOME", pathlib.Path.home() / ".cache")) / "flowmint"
CONFIG_FILE = CONFIG_DIR / "lyrics.json"
OFFSETS_FILE = CONFIG_DIR / "lyrics-offsets.json"
LYRICS_CACHE_DIR = CACHE_DIR / "lyrics"
NOW_FILE = CACHE_DIR / "now.json"
PID_FILE = CACHE_DIR / "lyrics.pid"

DEFAULT_CONFIG = {
    "enabled": False,
    "side": "right",
    "duration_tolerance_s": 2.0,
    "latency_comp_s": 0.0,
    "privacy_acknowledged": False,
}


def load_config(path: pathlib.Path = CONFIG_FILE) -> dict:
    cfg = dict(DEFAULT_CONFIG)
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                cfg.update(data)
        except (OSError, json.JSONDecodeError):
            pass
    return cfg


def save_config(cfg: dict, path: pathlib.Path = CONFIG_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def song_offset_key(artist: str, title: str) -> str:
    return f"{artist.strip().casefold()}|{title.strip().casefold()}"


def load_offsets(path: pathlib.Path = OFFSETS_FILE) -> dict[str, float]:
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return {str(k): float(v) for k, v in data.items()}
        except (OSError, json.JSONDecodeError, ValueError):
            pass
    return {}


def adjust_offset(artist: str, title: str, delta: float, path: pathlib.Path = OFFSETS_FILE) -> float:
    offsets = load_offsets(path)
    key = song_offset_key(artist, title)
    new_val = round(offsets.get(key, 0.0) + delta, 2)
    offsets[key] = new_val
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(offsets, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)
    return new_val


def write_now(payload: dict, path: pathlib.Path = NOW_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def clear_now(side: str = "right", path: pathlib.Path = NOW_FILE) -> None:
    write_now(
        {"status": "none", "title": "", "artist": "", "line": "", "kind": "none", "side": side, "beat": False},
        path=path,
    )


class _BeatDetector:
    """BPM-locked metronome beat detector using stdlib + parec bass onset tracking."""

    def __init__(self, on_beat_change) -> None:
        self._on_beat_change = on_beat_change
        self._running = False
        self._beat = False
        self._proc: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._beat_period = 0.5  # default 120 BPM until locked
        self._onsets: list[float] = []

    @property
    def beat_ms(self) -> int:
        return max(333, min(1000, int(round(self._beat_period * 1000))))

    def reset_tempo(self) -> None:
        with self._lock:
            self._beat_period = 0.5
            self._onsets.clear()

    def start(self) -> None:
        with self._lock:
            if self._running or not shutil.which("parec"):
                return
            self._running = True
            self._thread = threading.Thread(target=self._loop, daemon=True)
            self._thread.start()

    def stop(self) -> None:
        with self._lock:
            self._running = False
            proc = self._proc
            self._proc = None
        if proc is not None:
            try:
                proc.terminate()
            except OSError:
                pass
        self._beat = False

    def _default_monitor(self) -> str:
        try:
            sink = subprocess.run(
                ["pactl", "get-default-sink"], capture_output=True, text=True, timeout=1, check=False
            ).stdout.strip()
            if sink:
                return f"{sink}.monitor"
        except (OSError, subprocess.TimeoutExpired):
            pass
        return "@DEFAULT_MONITOR@"

    @staticmethod
    def estimate_period(onsets: list[float], fallback: float = 0.5) -> float:
        if len(onsets) < 3:
            return fallback
        intervals = []
        for a, b in zip(onsets, onsets[1:]):
            dt = b - a
            if dt <= 0.15 or dt > 2.0:
                continue
            while dt < 0.35:
                dt *= 2.0
            while dt > 0.95:
                dt *= 0.5
            intervals.append(dt)
        if not intervals:
            return fallback
        intervals.sort()
        return intervals[len(intervals) // 2]

    def _loop(self) -> None:
        dev = self._default_monitor()
        rate = 8000
        n_samples = 240  # 30ms @ 8kHz
        chunk_bytes = n_samples * 2
        w1 = 2.0 * math.pi * 80.0 / rate
        w2 = 2.0 * math.pi * 145.0 / rate
        c1 = 2.0 * math.cos(w1)
        c2 = 2.0 * math.cos(w2)
        try:
            proc = subprocess.Popen(
                ["parec", f"--device={dev}", f"--rate={rate}", "--channels=1", "--format=s16le", "--latency-msec=30"],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
            with self._lock:
                if not self._running:
                    proc.terminate()
                    return
                self._proc = proc
            avg_bass = 1.5
            last_onset_ts = 0.0
            last_emitted_ms = self.beat_ms
            while self._running and proc.stdout:
                buf = proc.stdout.read(chunk_bytes)
                if not buf:
                    break
                samples = array.array("h")
                samples.frombytes(buf[: len(buf) - (len(buf) % 2)])
                if not samples:
                    continue
                q1_a = q2_a = q1_b = q2_b = 0.0
                for s in samples:
                    v = s / 32768.0
                    q0_a = c1 * q1_a - q2_a + v
                    q2_a, q1_a = q1_a, q0_a
                    q0_b = c2 * q1_b - q2_b + v
                    q2_b, q1_b = q1_b, q0_b
                bass = math.sqrt(max(0.0, q1_a * q1_a + q2_a * q2_a - c1 * q1_a * q2_a)) + math.sqrt(
                    max(0.0, q1_b * q1_b + q2_b * q2_b - c2 * q1_b * q2_b)
                )
                avg_bass = avg_bass * 0.88 + bass * 0.12
                now = time.monotonic()

                # Estimate steady BPM from bass onsets without resetting phase wildly
                if bass > max(1.2, avg_bass * 1.20) and (now - last_onset_ts) >= 0.30:
                    last_onset_ts = now
                    with self._lock:
                        self._onsets.append(now)
                        if len(self._onsets) > 12:
                            self._onsets = self._onsets[-12:]
                        if len(self._onsets) >= 4:
                            est = self.estimate_period(self._onsets, self._beat_period)
                            self._beat_period = self._beat_period * 0.75 + est * 0.25
                    cur_ms = self.beat_ms
                    if abs(cur_ms - last_emitted_ms) >= 25:
                        last_emitted_ms = cur_ms
                        self._on_beat_change()
        except OSError:
            pass
        finally:
            self.stop()


def _select_player(last_player: str | None) -> tuple[str | None, str]:
    try:
        res = subprocess.run(["playerctl", "-l"], capture_output=True, text=True, timeout=1, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None, "none"
    players = [p.strip() for p in res.stdout.splitlines() if p.strip()]
    if not players:
        return None, "none"
    statuses: dict[str, str] = {}
    for p in players:
        try:
            st = subprocess.run(["playerctl", "-p", p, "status"], capture_output=True, text=True, timeout=1, check=False)
            statuses[p] = st.stdout.strip().lower() if st.returncode == 0 else "stopped"
        except (OSError, subprocess.TimeoutExpired):
            statuses[p] = "stopped"
    for p, st in statuses.items():
        if st == "playing":
            return p, "playing"
    if last_player and statuses.get(last_player) == "paused":
        return last_player, "paused"
    for p, st in statuses.items():
        if st == "paused":
            return p, "paused"
    return None, "none"


def _read_player_state(player: str) -> tuple[str, str, str, float, float]:
    fmt = "{{title}}\t{{artist}}\t{{album}}\t{{mpris:length}}"
    meta = subprocess.run(
        ["playerctl", "-p", player, "metadata", "--format", fmt],
        capture_output=True,
        text=True,
        timeout=1,
        check=False,
    )
    parts = meta.stdout.rstrip("\n").split("\t") if meta.returncode == 0 else []
    raw_title = parts[0] if len(parts) > 0 else ""
    raw_artist = parts[1] if len(parts) > 1 else ""
    album = parts[2] if len(parts) > 2 else ""
    try:
        length_us = float(parts[3]) if len(parts) > 3 and parts[3].strip() else 0.0
    except ValueError:
        length_us = 0.0
    duration_s = length_us / 1_000_000.0 if length_us > 0 else 0.0

    pos_res = subprocess.run(
        ["playerctl", "-p", player, "position"],
        capture_output=True,
        text=True,
        timeout=1,
        check=False,
    )
    try:
        position_s = float(pos_res.stdout.strip()) if pos_res.returncode == 0 else 0.0
    except ValueError:
        position_s = 0.0
    return raw_title, raw_artist, album, duration_s, position_s


def run_daemon() -> int:
    cfg = load_config()
    if not cfg.get("enabled"):
        clear_now(side=str(cfg.get("side", "right")))
        return 0

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    PID_FILE.write_text(str(os.getpid()), encoding="utf-8")

    stop_event = threading.Event()
    reload_event = threading.Event()

    def _on_stop(_sig, _frame):
        stop_event.set()

    def _on_reload(_sig, _frame):
        reload_event.set()

    signal.signal(signal.SIGTERM, _on_stop)
    signal.signal(signal.SIGINT, _on_stop)
    signal.signal(signal.SIGUSR1, _on_reload)

    last_player: str | None = None
    last_track_key: tuple[str, str, int] | None = None
    track_lock = threading.Lock()
    track_data: dict[tuple[str, str, int], tuple[str, list[tuple[float, str]], str, str]] = {}
    fetching_keys: set[tuple[str, str, int]] = set()
    last_payload: dict | None = None
    beat_detector = _BeatDetector(lambda: reload_event.set())

    def _fetch_worker(tkey: tuple[str, str, int], artist: str, title: str, album: str, dur_s: float, tol: float):
        try:
            res = fetch_lyrics(artist, title, album, dur_s, LYRICS_CACHE_DIR, tolerance_s=tol)
            kind = res.get("kind", "not_found")
            entries = parse_lrc(res.get("synced_lyrics", "")) if kind == "lyric" else []
            resolved_artist = res.get("artist") or artist
            resolved_title = res.get("title") or title
            with track_lock:
                track_data[tkey] = (kind, entries, resolved_artist, resolved_title)
            reload_event.set()
        finally:
            with track_lock:
                fetching_keys.discard(tkey)

    try:
        while not stop_event.is_set():
            cfg = load_config()
            if not cfg.get("enabled"):
                break
            side = "left" if cfg.get("side") == "left" else "right"
            tol = float(cfg.get("duration_tolerance_s", 2.0))
            latency = float(cfg.get("latency_comp_s", 0.0))

            player, status = _select_player(last_player)
            if player:
                last_player = player

            if status == "none" or not player:
                beat_detector.stop()
                payload = {"status": "none", "title": "", "artist": "", "line": "♪", "kind": "note", "side": side, "beat": False}
                if payload != last_payload:
                    write_now(payload)
                    last_payload = payload
                reload_event.wait(2.0)
                reload_event.clear()
                continue

            raw_title, raw_artist, album, dur_s, pos_s = _read_player_state(player)
            artist, title = clean_metadata(raw_title, raw_artist)
            tkey = (artist, title, int(round(dur_s)))

            if tkey != last_track_key:
                last_track_key = tkey
                beat_detector.reset_tempo()

            with track_lock:
                cached = track_data.get(tkey)
                if cached is None and tkey not in fetching_keys and title:
                    fetching_keys.add(tkey)
                    threading.Thread(
                        target=_fetch_worker,
                        args=(tkey, artist, title, album, dur_s, tol),
                        daemon=True,
                    ).start()

            if cached is None:
                kind, line = "note", "♪"
                disp_artist, disp_title = artist, title
            else:
                ckind, entries, disp_artist, disp_title = cached
                if ckind == "instrumental":
                    kind, line = "instrumental", "♪ instrumental"
                elif ckind == "lyric" and entries:
                    offsets = load_offsets()
                    song_off = offsets.get(song_offset_key(artist, title), 0.0)
                    kind, line = active_line(entries, pos_s, offset_s=song_off, latency_s=latency)
                else:
                    kind, line = "note", "♪"

            if status == "playing" and kind == "lyric":
                beat_detector.start()
            else:
                beat_detector.stop()

            payload = {
                "status": status,
                "title": disp_title,
                "artist": disp_artist,
                "line": line,
                "kind": kind,
                "side": side,
                "beat_ms": beat_detector.beat_ms if (status == "playing" and kind == "lyric") else 0,
            }
            if payload != last_payload:
                write_now(payload)
                last_payload = payload

            wait_s = 0.15 if status == "playing" else 2.0
            reload_event.wait(wait_s)
            reload_event.clear()
    finally:
        beat_detector.stop()
        clear_now(side=str(load_config().get("side", "right")))
        try:
            PID_FILE.unlink(missing_ok=True)
        except OSError:
            pass
    return 0


def _read_pid() -> int | None:
    if not PID_FILE.exists():
        return None
    try:
        pid = int(PID_FILE.read_text(encoding="utf-8").strip())
        os.kill(pid, 0)
        return pid
    except (OSError, ValueError):
        return None


def _start_daemon() -> None:
    if _read_pid() is not None:
        return
    subprocess.Popen(
        [sys.executable, str(pathlib.Path(__file__).resolve()), "daemon"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def _stop_daemon() -> None:
    pid = _read_pid()
    if pid is not None:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    cmd = args[0] if args else "status"

    if cmd == "daemon":
        return run_daemon()

    cfg = load_config()

    if cmd == "on":
        if not cfg.get("privacy_acknowledged") and "--yes" not in args:
            print("ThinkFlow Lirik mengirim judul, artis, album, dan durasi lagu ke lrclib.net.")
            print("Tidak ada data lain yang dikirim dan tidak ada telemetry.")
            ans = input("Aktifkan fitur lirik? [y/N]: ").strip().lower()
            if ans not in ("y", "ya", "yes"):
                print("Dibatalkan.")
                return 1
        cfg["enabled"] = True
        cfg["privacy_acknowledged"] = True
        save_config(cfg)
        _start_daemon()
        print("ThinkFlow Lirik diaktifkan.")
        return 0

    if cmd == "off":
        cfg["enabled"] = False
        save_config(cfg)
        _stop_daemon()
        clear_now(side=str(cfg.get("side", "right")))
        print("ThinkFlow Lirik dimatikan.")
        return 0

    if cmd == "offset":
        if len(args) < 2 or args[1] not in ("+", "-"):
            print("Gunakan: flowmint-lyrics offset +|-")
            return 1
        delta = 0.5 if args[1] == "+" else -0.5
        player, _ = _select_player(None)
        if not player:
            print("Tidak ada pemutar media aktif.")
            return 1
        raw_title, raw_artist, *_ = _read_player_state(player)
        artist, title = clean_metadata(raw_title, raw_artist)
        if not title:
            print("Judul lagu tidak terbaca.")
            return 1
        new_off = adjust_offset(artist, title, delta)
        pid = _read_pid()
        if pid is not None:
            try:
                os.kill(pid, signal.SIGUSR1)
            except OSError:
                pass
        print(f"Offset {title}: {new_off:+.1f} dtk")
        return 0

    if cmd == "side":
        if len(args) < 2 or args[1] not in ("left", "right"):
            print("Gunakan: flowmint-lyrics side left|right")
            return 1
        cfg["side"] = args[1]
        save_config(cfg)
        pid = _read_pid()
        if pid is not None:
            try:
                os.kill(pid, signal.SIGUSR1)
            except OSError:
                pass
        print(f"Sisi kapsul lirik diatur ke: {args[1]}")
        return 0

    if cmd == "status":
        pid = _read_pid()
        state = "aktif" if cfg.get("enabled") else "mati"
        print(f"Lirik: {state} | sisi: {cfg.get('side', 'right')} | daemon: {pid or 'berhenti'}")
        if NOW_FILE.exists():
            print(NOW_FILE.read_text(encoding="utf-8"))
        return 0

    print("Gunakan: flowmint-lyrics {on|off|status|offset +|-|side left|right}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
