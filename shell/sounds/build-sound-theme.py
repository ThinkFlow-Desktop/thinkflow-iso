#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Generate the FlowMint Freedesktop sound theme (warm glass chimes, pure stdlib)."""

import math
import pathlib
import struct
import sys
import wave

SR = 44100

INDEX_THEME = """[Sound Theme]
Name=FlowMint
Comment=Warm modern glass sound theme for FlowMint
Inherits=freedesktop
Directories=stereo

[stereo]
OutputProfile=stereo
"""


def render_notes(notes: list[tuple[float, float, float, float, float]], total_dur: float) -> bytes:
    """Synthesize warm glass tones: each tuple is (start_s, dur_s, freq_hz, amp, decay)."""
    n = int(SR * total_dur)
    buf = [0.0] * n
    for start_s, dur_s, freq, amp, decay in notes:
        i0 = int(start_s * SR)
        i1 = min(n, int((start_s + dur_s) * SR))
        for i in range(i0, i1):
            t = (i - i0) / SR
            attack = min(1.0, t / 0.008)
            env = attack * math.exp(-t * decay)
            # Fundamental + soft 2nd & 3rd harmonic for crystalline glass timbre
            val = (
                0.70 * math.sin(2.0 * math.pi * freq * t)
                + 0.22 * math.sin(2.0 * math.pi * freq * 2.0 * t)
                + 0.08 * math.sin(2.0 * math.pi * freq * 3.0 * t)
            )
            buf[i] += amp * env * val

    frames = bytearray()
    for sample in buf:
        clamped = max(-0.95, min(0.95, sample))
        val16 = int(clamped * 30000)
        frames.extend(struct.pack("<hh", val16, val16))
    return bytes(frames)


def write_wav(path: pathlib.Path, pcm_bytes: bytes) -> None:
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm_bytes)


def build_sound_theme(out_dir: pathlib.Path) -> pathlib.Path:
    stereo = out_dir / "stereo"
    stereo.mkdir(parents=True, exist_ok=True)
    (out_dir / "index.theme").write_text(INDEX_THEME, encoding="utf-8")

    sounds = {
        # Warm ascending glass chord (C5 -> E5 -> G5 -> B5)
        "desktop-login.wav": render_notes([
            (0.00, 0.55, 523.25, 0.28, 4.5),
            (0.09, 0.55, 659.25, 0.26, 4.5),
            (0.18, 0.65, 783.99, 0.28, 4.0),
            (0.27, 0.75, 987.77, 0.22, 3.8),
        ], 1.05),
        # Soft descending chord (G5 -> E5 -> C5)
        "desktop-logout.wav": render_notes([
            (0.00, 0.40, 783.99, 0.25, 5.5),
            (0.10, 0.45, 659.25, 0.25, 5.0),
            (0.20, 0.55, 523.25, 0.28, 4.2),
        ], 0.80),
        # Crisp notification chime (E5 -> A5)
        "message-new-instant.wav": render_notes([
            (0.00, 0.26, 659.25, 0.30, 9.0),
            (0.09, 0.36, 880.00, 0.32, 7.5),
        ], 0.48),
        # Subtle system bell / dialog info
        "bell.wav": render_notes([
            (0.00, 0.24, 783.99, 0.28, 10.0),
        ], 0.28),
        "dialog-information.wav": render_notes([
            (0.00, 0.20, 587.33, 0.26, 10.0),
            (0.08, 0.28, 880.00, 0.28, 8.5),
        ], 0.38),
        # Gentle low warning / error
        "dialog-warning.wav": render_notes([
            (0.00, 0.18, 440.00, 0.28, 10.0),
            (0.11, 0.26, 392.00, 0.28, 8.0),
        ], 0.40),
        "dialog-error.wav": render_notes([
            (0.00, 0.18, 392.00, 0.30, 10.0),
            (0.11, 0.28, 311.13, 0.30, 8.0),
        ], 0.42),
        # Soft volume pop
        "audio-volume-change.wav": render_notes([
            (0.00, 0.08, 520.00, 0.26, 32.0),
            (0.01, 0.07, 780.00, 0.16, 36.0),
        ], 0.10),
        # USB plug / unplug
        "device-added.wav": render_notes([
            (0.00, 0.16, 587.33, 0.26, 12.0),
            (0.08, 0.24, 880.00, 0.28, 9.0),
        ], 0.34),
        "device-removed.wav": render_notes([
            (0.00, 0.16, 880.00, 0.26, 12.0),
            (0.08, 0.24, 587.33, 0.28, 9.0),
        ], 0.34),
        # Ultra-light glass click for workspace switch / tile
        "window-slide.wav": render_notes([
            (0.00, 0.07, 660.00, 0.16, 36.0),
        ], 0.09),
        # Screenshot camera click
        "screen-capture.wav": render_notes([
            (0.00, 0.05, 1100.0, 0.22, 48.0),
            (0.04, 0.08, 820.0, 0.18, 32.0),
        ], 0.14),
        # Trash empty whoosh-chime
        "trash-empty.wav": render_notes([
            (0.00, 0.12, 620.0, 0.20, 16.0),
            (0.06, 0.14, 480.0, 0.18, 15.0),
            (0.12, 0.18, 360.0, 0.16, 12.0),
        ], 0.32),
    }

    for filename, pcm in sounds.items():
        write_wav(stereo / filename, pcm)
    return out_dir


if __name__ == "__main__":
    target = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else (pathlib.Path.home() / ".local/share/sounds/FlowMint")
    build_sound_theme(target)
    print(f"Generated FlowMint sound theme in {target}")
