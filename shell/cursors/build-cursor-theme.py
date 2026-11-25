#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Generate the FlowMint X11 cursor theme (carbon-black, crisp white outline, FlowMint red accent & 16-frame loading spinners)."""

import math
import pathlib
import subprocess
import sys
import tempfile

import cairo

INDEX_THEME = """[Icon Theme]
Name=FlowMint-Cursors
Comment=Modern carbon-red FlowMint cursor theme with animated loading spinners
Inherits=DMZ-White,Adwaita
"""

SIZES = (24, 32, 48)
DARK = (0.078, 0.078, 0.102, 1.0)     # #14141A
WHITE = (0.985, 0.985, 0.995, 1.0)    # crisp white outline
RED = (0.886, 0.137, 0.102, 1.0)      # #E2231A FlowMint red


def _new_surface(sz: int):
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, sz, sz)
    cr = cairo.Context(surf)
    cr.scale(sz / 32.0, sz / 32.0)
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    return surf, cr


def draw_arrow(cr: cairo.Context, with_red_dot: bool = True) -> None:
    cr.move_to(5.0, 3.5)
    cr.line_to(5.0, 24.5)
    cr.line_to(10.6, 19.6)
    cr.line_to(14.6, 27.6)
    cr.line_to(18.0, 26.0)
    cr.line_to(14.1, 18.0)
    cr.line_to(21.4, 17.5)
    cr.close_path()

    cr.set_source_rgba(*WHITE)
    cr.set_line_width(3.0)
    cr.stroke_preserve()
    cr.set_source_rgba(*DARK)
    cr.fill()

    if with_red_dot:
        cr.arc(10.6, 14.8, 1.9, 0, 2.0 * math.pi)
        cr.set_source_rgba(*RED)
        cr.fill()


def draw_spinner(cr: cairo.Context, cx: float, cy: float, r: float, frame: int, total: int, lw: float) -> None:
    # Dark backing disc with crisp white rim
    cr.arc(cx, cy, r + lw * 0.72, 0, 2.0 * math.pi)
    cr.set_source_rgba(0.08, 0.08, 0.11, 0.90)
    cr.fill_preserve()
    cr.set_source_rgba(*WHITE)
    cr.set_line_width(1.2)
    cr.stroke()

    # Track ring
    cr.set_line_width(lw)
    cr.set_source_rgba(1.0, 1.0, 1.0, 0.22)
    cr.arc(cx, cy, r, 0, 2.0 * math.pi)
    cr.stroke()

    # Rotating FlowMint red arc
    start = (frame / total) * 2.0 * math.pi - math.pi / 2.0
    cr.set_source_rgba(*RED)
    cr.arc(cx, cy, r, start, start + math.pi * 0.78)
    cr.stroke()


def draw_pointer(cr: cairo.Context) -> None:
    # Clean modern pointing hand
    cr.move_to(11.5, 4.0)
    cr.line_to(11.5, 16.0)
    cr.line_to(8.8, 13.5)
    cr.line_to(6.2, 15.6)
    cr.line_to(12.2, 24.8)
    cr.line_to(22.2, 24.8)
    cr.line_to(24.0, 16.5)
    cr.line_to(21.4, 15.2)
    cr.line_to(21.4, 13.0)
    cr.line_to(18.6, 12.2)
    cr.line_to(18.6, 11.4)
    cr.line_to(15.5, 11.2)
    cr.line_to(15.5, 4.0)
    cr.close_path()

    cr.set_source_rgba(*WHITE)
    cr.set_line_width(2.8)
    cr.stroke_preserve()
    cr.set_source_rgba(*DARK)
    cr.fill()

    cr.arc(17.2, 21.5, 1.8, 0, 2.0 * math.pi)
    cr.set_source_rgba(*RED)
    cr.fill()


def draw_text(cr: cairo.Context) -> None:
    for color, lw in ((WHITE, 4.4), (DARK, 2.0)):
        cr.set_source_rgba(*color)
        cr.set_line_width(lw)
        cr.move_to(16, 6); cr.line_to(16, 26); cr.stroke()
        cr.move_to(12, 6); cr.line_to(20, 6); cr.stroke()
        cr.move_to(12, 26); cr.line_to(20, 26); cr.stroke()


def draw_crosshair(cr: cairo.Context) -> None:
    for color, lw in ((WHITE, 4.2), (DARK, 1.8)):
        cr.set_source_rgba(*color)
        cr.set_line_width(lw)
        cr.move_to(16, 4); cr.line_to(16, 28); cr.stroke()
        cr.move_to(4, 16); cr.line_to(28, 16); cr.stroke()
    cr.arc(16, 16, 2.1, 0, 2.0 * math.pi)
    cr.set_source_rgba(*RED)
    cr.fill()


def draw_not_allowed(cr: cairo.Context) -> None:
    cr.arc(16, 16, 9.5, 0, 2.0 * math.pi)
    cr.set_source_rgba(*WHITE)
    cr.set_line_width(4.8)
    cr.stroke_preserve()
    cr.set_source_rgba(*RED)
    cr.set_line_width(2.6)
    cr.stroke()
    cr.move_to(9.5, 9.5); cr.line_to(22.5, 22.5)
    cr.set_source_rgba(*WHITE)
    cr.set_line_width(4.4)
    cr.stroke_preserve()
    cr.set_source_rgba(*RED)
    cr.set_line_width(2.4)
    cr.stroke()


def draw_resize(cr: cairo.Context, angle_deg: float) -> None:
    cr.save()
    cr.translate(16, 16)
    cr.rotate(math.radians(angle_deg))
    # Double-headed arrow along X axis
    cr.move_to(-11, 0); cr.line_to(-5.5, -5.0); cr.line_to(-5.5, -2.0)
    cr.line_to(5.5, -2.0); cr.line_to(5.5, -5.0); cr.line_to(11, 0)
    cr.line_to(5.5, 5.0); cr.line_to(5.5, 2.0); cr.line_to(-5.5, 2.0); cr.line_to(-5.5, 5.0)
    cr.close_path()
    cr.set_source_rgba(*WHITE)
    cr.set_line_width(2.8)
    cr.stroke_preserve()
    cr.set_source_rgba(*DARK)
    cr.fill()
    cr.restore()


def draw_move(cr: cairo.Context) -> None:
    draw_resize(cr, 0)
    draw_resize(cr, 90)
    cr.arc(16, 16, 2.2, 0, 2.0 * math.pi)
    cr.set_source_rgba(*RED)
    cr.fill()


def build_xcursor(tmp: pathlib.Path, out_file: pathlib.Path, frames_spec: list[tuple[int, int, int, int, pathlib.Path]]) -> None:
    cfg = tmp / f"{out_file.name}.cfg"
    lines = [f"{sz} {hx} {hy} {png} {delay}" for sz, hx, hy, delay, png in frames_spec]
    cfg.write_text("\n".join(lines) + "\n", encoding="utf-8")
    subprocess.run(["xcursorgen", str(cfg), str(out_file)], check=True)


def build_cursor_theme(out_dir: pathlib.Path) -> pathlib.Path:
    cursors_dir = out_dir / "cursors"
    cursors_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "index.theme").write_text(INDEX_THEME, encoding="utf-8")

    with tempfile.TemporaryDirectory() as td:
        tmp = pathlib.Path(td)

        # Static cursors: name -> (draw_fn, hot_x_32, hot_y_32)
        static_specs = {
            "default": (lambda cr: draw_arrow(cr, True), 5, 4),
            "pointer": (draw_pointer, 13, 4),
            "text": (draw_text, 16, 16),
            "crosshair": (draw_crosshair, 16, 16),
            "not-allowed": (draw_not_allowed, 16, 16),
            "move": (draw_move, 16, 16),
            "ew-resize": (lambda cr: draw_resize(cr, 0), 16, 16),
            "ns-resize": (lambda cr: draw_resize(cr, 90), 16, 16),
            "nwse-resize": (lambda cr: draw_resize(cr, 45), 16, 16),
            "nesw-resize": (lambda cr: draw_resize(cr, -45), 16, 16),
        }

        for name, (fn, hx32, hy32) in static_specs.items():
            entries = []
            for sz in SIZES:
                surf, cr = _new_surface(sz)
                fn(cr)
                png = tmp / f"{name}_{sz}.png"
                surf.write_to_png(str(png))
                hx = int(round(hx32 * sz / 32.0))
                hy = int(round(hy32 * sz / 32.0))
                entries.append((sz, hx, hy, 0, png))
            build_xcursor(tmp, cursors_dir / name, entries)

        # Animated loading cursors (16 frames, 55 ms each = smooth 18 fps)
        n_frames = 16
        delay_ms = 55

        prog_entries = []
        wait_entries = []
        for sz in SIZES:
            hx_p = int(round(5 * sz / 32.0))
            hy_p = int(round(4 * sz / 32.0))
            hc = sz // 2
            for f in range(n_frames):
                # progress (arrow + FlowMint red spinner at bottom-right)
                sp, crp = _new_surface(sz)
                draw_arrow(crp, with_red_dot=False)
                draw_spinner(crp, 22.8, 22.8, 5.2, f, n_frames, 2.1)
                png_p = tmp / f"progress_{sz}_{f:02d}.png"
                sp.write_to_png(str(png_p))
                prog_entries.append((sz, hx_p, hy_p, delay_ms, png_p))

                # wait (full centered FlowMint red spinner)
                sw, crw = _new_surface(sz)
                draw_spinner(crw, 16.0, 16.0, 8.6, f, n_frames, 3.0)
                png_w = tmp / f"wait_{sz}_{f:02d}.png"
                sw.write_to_png(str(png_w))
                wait_entries.append((sz, hc, hc, delay_ms, png_w))

        build_xcursor(tmp, cursors_dir / "progress", prog_entries)
        build_xcursor(tmp, cursors_dir / "wait", wait_entries)

    # Standard X11 / GTK / Qt cursor aliases
    aliases = {
        "default": ["left_ptr", "arrow", "top_left_arrow", "right_ptr"],
        "pointer": ["hand2", "hand1", "grab", "grabbing", "openhand", "closedhand", "pointing_hand"],
        "text": ["xterm", "ibeam", "vertical-text"],
        "progress": ["left_ptr_watch", "half-busy"],
        "wait": ["watch"],
        "move": ["fleur", "all-scroll", "size_all"],
        "crosshair": ["cross", "tcross", "plus", "cell"],
        "not-allowed": ["crossed_circle", "no-drop", "forbidden", "circle"],
        "ew-resize": ["sb_h_double_arrow", "col-resize", "h_double_arrow", "size_hor", "w-resize", "e-resize", "left_side", "right_side"],
        "ns-resize": ["sb_v_double_arrow", "row-resize", "v_double_arrow", "size_ver", "n-resize", "s-resize", "top_side", "bottom_side"],
        "nwse-resize": ["bd_double_arrow", "size_fdiag", "nw-resize", "se-resize", "top_left_corner", "bottom_right_corner"],
        "nesw-resize": ["fd_double_arrow", "size_bdiag", "ne-resize", "sw-resize", "top_right_corner", "bottom_left_corner"],
    }
    for target, names in aliases.items():
        for alias in names:
            link = cursors_dir / alias
            if link.exists() or link.is_symlink():
                link.unlink()
            link.symlink_to(target)

    return out_dir


if __name__ == "__main__":
    target = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else (pathlib.Path.home() / ".local/share/icons/FlowMint-Cursors")
    build_cursor_theme(target)
    print(f"Generated FlowMint cursor theme in {target}")
