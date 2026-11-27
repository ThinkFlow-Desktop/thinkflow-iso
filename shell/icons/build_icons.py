#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Generate missing FlowMint app icons matching the FlowMint dark-red card style."""

import pathlib
import sys

CARD_TEMPLATE = """<svg xmlns="http://www.w3.org/2000/svg" width="128" height="128" viewBox="0 0 96 96"><rect x="2" y="2" width="92" height="92" rx="24" fill="#161618" stroke="#2A2A2D" stroke-width="2"/><g transform="translate(24 24)" fill="none" stroke="#F2F2F2" color="#F2F2F2" stroke-width="3" stroke-linecap="round" stroke-linejoin="round">{glyph}</g><circle cx="76" cy="20" r="5" fill="#E2231A"/></svg>"""

ICONS: dict[str, str] = {
    "noutube": '<rect x="6" y="10" width="36" height="28" rx="6"/><polygon points="20,18 32,24 20,30" fill="#F2F2F2" stroke="none"/>',
    "mediapod": '<path d="M10 26v-4a14 14 0 0 1 28 0v4"/><rect x="8" y="25" width="7" height="12" rx="3"/><rect x="33" y="25" width="7" height="12" rx="3"/>',
    "eshare": '<rect x="6" y="10" width="36" height="24" rx="4"/><path d="M16 40h16M24 34v6M18 22l6-6 6 6M24 16v12"/>',
    "phone": '<rect x="13" y="5" width="22" height="38" rx="4"/><line x1="21" y1="37" x2="27" y2="37"/>',
    "claude": '<circle cx="24" cy="24" r="3" fill="#F2F2F2"/><path d="M24 7v9M24 32v9M7 24h9M32 24h9M12 12l6.4 6.4M29.6 29.6L36 36M36 12l-6.4 6.4M18.4 29.6L12 36"/>',
    "flowmint-power": '<rect x="6" y="13" width="32" height="22" rx="4"/><line x1="42" y1="20" x2="42" y2="28"/><polygon points="24,16 17,25 23,25 21,32 29,23 23,23" fill="#F2F2F2" stroke="none"/>',
    "instagram": '<rect x="7" y="7" width="34" height="34" rx="9"/><circle cx="24" cy="24" r="7.5"/><circle cx="33.5" cy="14.5" r="1.8" fill="#F2F2F2" stroke="none"/>',
    "youtube-music": '<circle cx="24" cy="24" r="18"/><circle cx="24" cy="24" r="11" stroke-width="2"/><polygon points="21,18 31,24 21,30" fill="#F2F2F2" stroke="none"/>',
    "whatsapp": '<path d="M24 7a16.5 16.5 0 0 0-14.3 24.7L7 40l8.6-2.5A16.5 16.5 0 1 0 24 7z"/><path d="M18.5 17.5c.6-1.2 1.6-1.2 2.2-.3l1.3 2.2c.4.7.2 1.5-.3 2l-.9.8a9 9 0 0 0 4.5 4.5l.8-.9c.5-.5 1.3-.7 2-.3l2.2 1.3c.9.6.9 1.6-.3 2.2-1.8 1-4.8.4-8.4-3.2-3.6-3.6-4.2-6.6-3.1-8.3z" stroke-width="2.2"/>',
    "nectarlink": '<circle cx="17" cy="24" r="7.5"/><circle cx="31" cy="24" r="7.5"/><path d="M22.5 21.5a4 4 0 0 1 3 0M22.5 26.5a4 4 0 0 0 3 0" stroke-width="2.5"/>',
    "epson-printer-utility": '<path d="M14 15V8h20v7"/><rect x="7" y="15" width="34" height="17" rx="4"/><rect x="14" y="27" width="20" height="13" rx="2"/><circle cx="35" cy="20" r="1.5" fill="#F2F2F2" stroke="none"/>',
    "org.blender.Blender": '<circle cx="26" cy="26" r="10"/><circle cx="26" cy="26" r="4" fill="#F2F2F2" stroke="none"/><path d="M19 19l-8-5M26 16V8M17 30l-7 5"/>',
    "blender": '<circle cx="26" cy="26" r="10"/><circle cx="26" cy="26" r="4" fill="#F2F2F2" stroke="none"/><path d="M19 19l-8-5M26 16V8M17 30l-7 5"/>',
}


def build_icons(out_dir: pathlib.Path) -> list[pathlib.Path]:
    apps_dir = out_dir / "scalable/apps"
    apps_dir.mkdir(parents=True, exist_ok=True)
    written: list[pathlib.Path] = []
    for name, glyph in ICONS.items():
        target = apps_dir / f"{name}.svg"
        target.write_text(CARD_TEMPLATE.format(glyph=glyph), encoding="utf-8")
        written.append(target)
    return written


if __name__ == "__main__":
    dest = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else pathlib.Path.home() / ".local/share/icons/FlowMint"
    for p in build_icons(dest):
        print(f"Generated {p}")
