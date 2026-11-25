#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Generate a clean anti-aliased circular PNG avatar at ~/.face (with backup for rollback)."""

import math
import os
import pathlib
import shutil
import sys

import cairo
import gi

gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf


def find_source_avatar(home: pathlib.Path, user: str) -> pathlib.Path | None:
    backup = home / ".face.flowmint-orig"
    if backup.is_file():
        return backup
    face = home / ".face"
    if face.is_file():
        return face
    acct = pathlib.Path(f"/var/lib/AccountsService/icons/{user}")
    if acct.is_file():
        return acct
    return None


def make_round_png(src: pathlib.Path, dst: pathlib.Path, max_size: int = 512) -> None:
    pixbuf = GdkPixbuf.Pixbuf.new_from_file(str(src))
    w, h = pixbuf.get_width(), pixbuf.get_height()
    side = min(w, h)
    crop_x = (w - side) // 2
    crop_y = (h - side) // 2
    square = pixbuf.new_subpixbuf(crop_x, crop_y, side, side)

    if side > max_size:
        target = square.scale_simple(max_size, max_size, GdkPixbuf.InterpType.HYPER)
        out_size = max_size
    else:
        target = square
        out_size = side

    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, out_size, out_size)
    cr = cairo.Context(surface)
    cr.arc(out_size / 2.0, out_size / 2.0, out_size / 2.0, 0, 2.0 * math.pi)
    cr.clip()
    Gdk.cairo_set_source_pixbuf(cr, target, 0, 0)
    cr.paint()
    surface.write_to_png(str(dst))


def main() -> int:
    home = pathlib.Path.home()
    user = os.environ.get("USER", home.name)
    src = find_source_avatar(home, user)
    if src is None:
        print("Info: Foto profil (~/.face / AccountsService) tidak ditemukan; dilewati.")
        return 0

    face = home / ".face"
    backup = home / ".face.flowmint-orig"
    if not backup.exists() and face.is_file():
        shutil.copy2(face, backup)
    elif not backup.exists():
        shutil.copy2(src, backup)

    make_round_png(backup, face, max_size=512)
    print(f"Avatar bulat (resolusi penuh) dibuat di {face} (cadangan asli: {backup})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
