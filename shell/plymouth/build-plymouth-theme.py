#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Generate the FlowMint Plymouth boot theme (logo + watermark + 36-frame red spinner)."""

import math
import pathlib
import sys

import cairo
import gi

gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf

PLYMOUTH_CONF = """[Plymouth Theme]
Name=FlowMint Logo
Description=FlowMint boot splash with F + Red Dot logo and red spinner.
ModuleName=two-step

[two-step]
Font=Cantarell 12
TitleFont=Cantarell Light 30
ImageDir=/usr/share/plymouth/themes/flowmint-logo
DialogHorizontalAlignment=.5
DialogVerticalAlignment=.382
TitleHorizontalAlignment=.5
TitleVerticalAlignment=.382
HorizontalAlignment=.5
VerticalAlignment=.5
WatermarkHorizontalAlignment=.5
WatermarkVerticalAlignment=.94
Transition=none
TransitionDuration=0.0
BackgroundStartColor=0x000000
BackgroundEndColor=0x000000
ProgressBarBackgroundColor=0x3a3a42
ProgressBarForegroundColor=0xe2231a
MessageBelowAnimation=true

[boot-up]
UseEndAnimation=false

[shutdown]
UseEndAnimation=false

[reboot]
UseEndAnimation=false

[updates]
SuppressMessages=true
ProgressBarShowPercentComplete=true
UseProgressBar=true
Title=Installing Updates...
SubTitle=Do not turn off your computer

[system-upgrade]
SuppressMessages=true
ProgressBarShowPercentComplete=true
UseProgressBar=true
Title=Upgrading System...
SubTitle=Do not turn off your computer

[firmware-upgrade]
SuppressMessages=true
ProgressBarShowPercentComplete=true
UseProgressBar=true
Title=Upgrading Firmware...
SubTitle=Do not turn off your computer
"""


def render_logo(svg_path: pathlib.Path, out_path: pathlib.Path, size: int = 128) -> None:
    pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(svg_path), size, size, True)
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    cr = cairo.Context(surf)
    x = (size - pb.get_width()) / 2.0
    y = (size - pb.get_height()) / 2.0
    Gdk.cairo_set_source_pixbuf(cr, pb, x, y)
    cr.paint()
    surf.write_to_png(str(out_path))


def render_watermark(svg_path: pathlib.Path, out_path: pathlib.Path) -> None:
    w, h = 248, 87
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    cr = cairo.Context(surf)

    pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(svg_path), 40, 40, True)
    Gdk.cairo_set_source_pixbuf(cr, pb, 28, (h - pb.get_height()) / 2.0)
    cr.paint()

    cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    cr.set_font_size(26)
    cr.set_source_rgba(0.957, 0.957, 0.969, 0.94)
    ext = cr.text_extents("FlowMint")
    cr.move_to(78, (h + ext.height) / 2.0 - 2)
    cr.show_text("FlowMint")
    surf.write_to_png(str(out_path))


def render_spinner_frames(out_dir: pathlib.Path, count: int = 36, size: int = 100) -> None:
    cx, cy, r = size / 2.0, size / 2.0, 22.0
    for i in range(count):
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
        cr = cairo.Context(surf)
        cr.set_line_width(4.2)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)

        # Subtle dark-glass track ring
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.14)
        cr.arc(cx, cy, r, 0, 2.0 * math.pi)
        cr.stroke()

        # Rotating FlowMint red arc
        start = (i / count) * 2.0 * math.pi - math.pi / 2.0
        arc_len = math.pi * 0.72
        cr.set_source_rgba(0.886, 0.137, 0.102, 0.96)  # #E2231A
        cr.arc(cx, cy, r, start, start + arc_len)
        cr.stroke()

        idx = f"{i + 1:04d}"
        surf.write_to_png(str(out_dir / f"throbber-{idx}.png"))
        surf.write_to_png(str(out_dir / f"animation-{idx}.png"))


def build_theme(logo_svg: pathlib.Path, out_dir: pathlib.Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "flowmint-logo.plymouth").write_text(PLYMOUTH_CONF, encoding="utf-8")
    render_logo(logo_svg, out_dir / "bgrt-fallback.png", size=128)
    render_watermark(logo_svg, out_dir / "watermark.png")
    render_spinner_frames(out_dir, count=36, size=100)


if __name__ == "__main__":
    repo = pathlib.Path(__file__).resolve().parents[2]
    svg = repo / "assets/logo/flowmint-logo.svg"
    target = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else pathlib.Path("/tmp/flowmint-logo")
    build_theme(svg, target)
    print(f"Generated FlowMint Plymouth theme in {target}")
