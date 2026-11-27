#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Generate and convert FlowMint icons to frameless Monochrome Line style (#F2F2F2 + #E2231A)."""

import pathlib
import re
import sys
import xml.etree.ElementTree as ET

LINE_TEMPLATE = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="128" height="128" viewBox="0 0 96 96">'
    '<g transform="translate(8 8) scale(1.6667)" fill="none" stroke="#F2F2F2" color="#F2F2F2" '
    'stroke-width="2.9" stroke-linecap="round" stroke-linejoin="round">{glyph}</g></svg>'
)

ICONS: dict[str, str] = {
    "noutube": (
        '<path d="M6 16a6 6 0 0 1 6-6h24a6 6 0 0 1 6 6v16a6 6 0 0 1-6 6H12a6 6 0 0 1-6-6v-9"/>'
        '<polygon points="20,18 31,24 20,30" fill="#E2231A" stroke="none"/>'
    ),
    "mediapod": (
        '<path d="M10 26v-4a14 14 0 0 1 28 0v4"/>'
        '<rect x="8" y="25" width="7" height="12" rx="3"/>'
        '<rect x="33" y="25" width="7" height="12" rx="3"/>'
        '<circle cx="24" cy="24" r="2.2" fill="#E2231A" stroke="none"/>'
    ),
    "eshare": (
        '<path d="M6 14a4 4 0 0 1 4-4h28a4 4 0 0 1 4 4v16a4 4 0 0 1-4 4H10a4 4 0 0 1-4-4v-8"/>'
        '<path d="M16 40h16M24 34v6M18 22l6-6 6 6M24 16v12"/>'
        '<circle cx="36" cy="15" r="2" fill="#E2231A" stroke="none"/>'
    ),
    "phone": (
        '<path d="M13 9a4 4 0 0 1 4-4h14a4 4 0 0 1 4 4v30a4 4 0 0 1-4 4H17a4 4 0 0 1-4-4V17"/>'
        '<line x1="21" y1="37" x2="27" y2="37" stroke="#E2231A"/>'
    ),
    "claude": (
        '<circle cx="24" cy="24" r="2.8" fill="#E2231A" stroke="none"/>'
        '<path d="M24 7v9M24 32v9M7 24h9M32 24h9M12 12l6.4 6.4M29.6 29.6L36 36M36 12l-6.4 6.4M18.4 29.6L12 36"/>'
    ),
    "flowmint-power": (
        '<path d="M10 13h24a4 4 0 0 1 4 4v14a4 4 0 0 1-4 4H10a4 4 0 0 1-4-4V17"/>'
        '<line x1="42" y1="20" x2="42" y2="28"/>'
        '<polygon points="24,16 17,25 23,25 21,32 29,23 23,23" fill="#E2231A" stroke="none"/>'
    ),
    "instagram": (
        '<path d="M7 16a9 9 0 0 1 9-9h16a9 9 0 0 1 9 9v16a9 9 0 0 1-9 9H16a9 9 0 0 1-9-9v-8"/>'
        '<circle cx="24" cy="24" r="7.5"/>'
        '<circle cx="33.5" cy="14.5" r="2.1" fill="#E2231A" stroke="none"/>'
    ),
    "youtube-music": (
        '<path d="M24 6a18 18 0 1 1-14.5 7.4"/>'
        '<circle cx="24" cy="24" r="10.5" stroke-width="2.1"/>'
        '<polygon points="21,18 31,24 21,30" fill="#E2231A" stroke="none"/>'
    ),
    "whatsapp": (
        '<path d="M24 7.5a16.5 16.5 0 0 0-14.3 24.7L7 40l8.6-2.5A16.5 16.5 0 0 0 40.3 21"/>'
        '<path d="M18.5 17.5c.6-1.2 1.6-1.2 2.2-.3l1.3 2.2c.4.7.2 1.5-.3 2l-.9.8a9 9 0 0 0 4.5 4.5l.8-.9c.5-.5 1.3-.7 2-.3l2.2 1.3c.9.6.9 1.6-.3 2.2-1.8 1-4.8.4-8.4-3.2-3.6-3.6-4.2-6.6-3.1-8.3z" stroke-width="2.2"/>'
        '<circle cx="37" cy="13" r="2.3" fill="#E2231A" stroke="none"/>'
    ),
    "nectarlink": (
        '<circle cx="17" cy="24" r="7.5"/>'
        '<circle cx="31" cy="24" r="7.5"/>'
        '<circle cx="24" cy="24" r="2.3" fill="#E2231A" stroke="none"/>'
    ),
    "epson-printer-utility": (
        '<path d="M14 15V8h20v7"/>'
        '<path d="M7 19a4 4 0 0 1 4-4h26a4 4 0 0 1 4 4v9a4 4 0 0 1-4 4H11a4 4 0 0 1-4-4v-3"/>'
        '<rect x="14" y="27" width="20" height="13" rx="2"/>'
        '<circle cx="35" cy="20" r="2" fill="#E2231A" stroke="none"/>'
    ),
    "org.blender.Blender": (
        '<circle cx="26" cy="26" r="10"/>'
        '<circle cx="26" cy="26" r="3.6" fill="#E2231A" stroke="none"/>'
        '<path d="M19 19l-8-5M26 16V8M17 30l-7 5"/>'
    ),
    "blender": (
        '<circle cx="26" cy="26" r="10"/>'
        '<circle cx="26" cy="26" r="3.6" fill="#E2231A" stroke="none"/>'
        '<path d="M19 19l-8-5M26 16V8M17 30l-7 5"/>'
    ),
    "system-file-manager": (
        '<path d="M6 14a4 4 0 0 1 4-4h9l4 4h15a4 4 0 0 1 4 4v18a4 4 0 0 1-4 4H10a4 4 0 0 1-4-4V21"/>'
        '<line x1="16" y1="26" x2="32" y2="26"/>'
        '<circle cx="36" cy="20" r="2.2" fill="#E2231A" stroke="none"/>'
    ),
    "preferences-system": (
        '<circle cx="24" cy="24" r="6"/>'
        '<path d="M24 6v5M24 37v5M6 24h5M37 24h5M11.3 11.3l3.5 3.5M33.2 33.2l3.5 3.5M36.7 11.3l-3.5 3.5M14.8 33.2l-3.5 3.5"/>'
        '<circle cx="24" cy="24" r="2.2" fill="#E2231A" stroke="none"/>'
    ),
    "utilities-system-monitor": (
        '<path d="M6 26h7l4-11 6 20 5-14 3 5h8"/>'
        '<circle cx="41" cy="26" r="2.3" fill="#E2231A" stroke="none"/>'
    ),
    "system-software-install": (
        '<path d="M11 16h26l-2 22a3 3 0 0 1-3 3H16a3 3 0 0 1-3-3l-2-15"/>'
        '<path d="M18 16v-3a6 6 0 0 1 12 0v3"/>'
        '<circle cx="31" cy="21" r="2.2" fill="#E2231A" stroke="none"/>'
    ),
    "system-software-update": (
        '<path d="M39 17a16 16 0 0 0-28-4M9 31a16 16 0 0 0 28 4"/>'
        '<polyline points="32,17 39,17 39,10"/>'
        '<polyline points="16,31 9,31 9,38"/>'
        '<circle cx="24" cy="24" r="2.4" fill="#E2231A" stroke="none"/>'
    ),
    "preferences-desktop-display": (
        '<path d="M6 12a3 3 0 0 1 3-3h30a3 3 0 0 1 3 3v18a3 3 0 0 1-3 3H9a3 3 0 0 1-3-3v-9"/>'
        '<path d="M17 39h14M24 33v6"/>'
        '<circle cx="35" cy="16" r="2.1" fill="#E2231A" stroke="none"/>'
    ),
    "preferences-desktop-theme": (
        '<circle cx="24" cy="24" r="16"/>'
        '<path d="M24 8v32"/>'
        '<circle cx="31" cy="18" r="2.3" fill="#E2231A" stroke="none"/>'
    ),
    "utilities-terminal": (
        '<polyline points="10,16 20,24 10,32"/>'
        '<line x1="24" y1="32" x2="38" y2="32" stroke="#E2231A"/>'
    ),
    "brave-browser": (
        '<circle cx="24" cy="24" r="16"/>'
        '<ellipse cx="24" cy="24" rx="7" ry="16"/>'
        '<line x1="8" y1="24" x2="40" y2="24"/>'
        '<circle cx="24" cy="24" r="2.3" fill="#E2231A" stroke="none"/>'
    ),
    "code": (
        '<polyline points="16,15 7,24 16,33"/>'
        '<polyline points="32,15 41,24 32,33"/>'
        '<line x1="27" y1="12" x2="21" y2="36"/>'
        '<circle cx="29" cy="24" r="2.2" fill="#E2231A" stroke="none"/>'
    ),
    "vscode": (
        '<polyline points="16,15 7,24 16,33"/>'
        '<polyline points="32,15 41,24 32,33"/>'
        '<line x1="27" y1="12" x2="21" y2="36"/>'
        '<circle cx="29" cy="24" r="2.2" fill="#E2231A" stroke="none"/>'
    ),
    "com.visualstudio.code": (
        '<polyline points="16,15 7,24 16,33"/>'
        '<polyline points="32,15 41,24 32,33"/>'
        '<line x1="27" y1="12" x2="21" y2="36"/>'
        '<circle cx="29" cy="24" r="2.2" fill="#E2231A" stroke="none"/>'
    ),
    "antigravity": (
        '<path d="M24 8L10 38M24 8l14 30"/>'
        '<path d="M15 29c5-3 13-3 18 0"/>'
        '<circle cx="24" cy="20" r="2.4" fill="#E2231A" stroke="none"/>'
    ),
}

_CARD_RECT_RE = re.compile(r'<rect[^>]*fill="#161618"[^>]*/>\s*')
_G_TRANS_RE = re.compile(r'<g transform="translate\(24 24\)"([^>]*)stroke-width="3"([^>]*)>')
_CORNER_DOT_RE = re.compile(r'<circle cx="76" cy="20" r="5" fill="#E2231A"/>')


def _convert_svg_text(text: str, category: str) -> str:
    if category in ("apps", "categories", "devices"):
        out = _CARD_RECT_RE.sub("", text)
        out = _G_TRANS_RE.sub(
            r'<g transform="translate(8 8) scale(1.6667)"\1stroke-width="2.9"\2>',
            out,
        )
        out = _CORNER_DOT_RE.sub('<circle cx="80" cy="16" r="4.5" fill="#E2231A"/>', out)
        return out
    if category == "mimetypes":
        out = text.replace(
            'fill="#161618" stroke="#2A2A2D" stroke-width="2"',
            'fill="none" stroke="#F2F2F2" stroke-width="4.2" stroke-linecap="round" stroke-linejoin="round"',
        )
        out = out.replace(
            'fill="none" stroke="#2A2A2D" stroke-width="2"',
            'fill="none" stroke="#F2F2F2" stroke-width="4.2" stroke-linecap="round" stroke-linejoin="round"',
        )
        return out
    if category == "places":
        out = _CARD_RECT_RE.sub("", text)
        out = out.replace(
            'fill="#161618" stroke="#2A2A2D" stroke-width="2"',
            'fill="none" stroke="#F2F2F2" stroke-width="4.5" stroke-linecap="round" stroke-linejoin="round"',
        )
        return out
    return text


def build_icons(out_dir: pathlib.Path) -> list[pathlib.Path]:
    apps_dir = out_dir / "scalable/apps"
    apps_dir.mkdir(parents=True, exist_ok=True)
    written: list[pathlib.Path] = []
    for name, glyph in ICONS.items():
        target = apps_dir / f"{name}.svg"
        svg = LINE_TEMPLATE.format(glyph=glyph)
        ET.fromstring(svg)
        target.write_text(svg, encoding="utf-8")
        written.append(target)
    return written


def convert_theme_to_monochrome_line(out_dir: pathlib.Path) -> tuple[int, int]:
    """Convert all FlowMint scalable icons (excluding status) to frameless Monochrome Line."""
    scalable = out_dir / "scalable"
    converted = 0
    for cat in ("apps", "categories", "devices", "mimetypes", "places"):
        cdir = scalable / cat
        if not cdir.is_dir():
            continue
        for svg_path in sorted(cdir.glob("*.svg")):
            if svg_path.is_symlink():
                continue
            orig = svg_path.read_text(encoding="utf-8", errors="ignore")
            new_txt = _convert_svg_text(orig, cat)
            if new_txt != orig:
                ET.fromstring(new_txt)
                svg_path.write_text(new_txt, encoding="utf-8")
                converted += 1
    written = build_icons(out_dir)
    return converted, len(written)


if __name__ == "__main__":
    args = sys.argv[1:]
    convert_all = "--convert-all" in args
    pos_args = [a for a in args if not a.startswith("-")]
    dest = pathlib.Path(pos_args[0]) if pos_args else pathlib.Path.home() / ".local/share/icons/FlowMint"
    if convert_all:
        conv, custom = convert_theme_to_monochrome_line(dest)
        print(f"Converted {conv} theme SVGs + wrote {custom} Monochrome Line icons in {dest}")
    else:
        for p in build_icons(dest):
            print(f"Generated {p}")
