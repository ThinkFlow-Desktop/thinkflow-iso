#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""FlowMint F9 Android Launcher: Waydroid inside nested Weston window (X11) + .apk installer."""

import argparse
import os
import pathlib
import shutil
import subprocess
import sys


def check_android_environment() -> dict[str, object]:
    binder_loaded = False
    fs = pathlib.Path("/proc/filesystems")
    if fs.is_file():
        binder_loaded = "binder" in fs.read_text(encoding="utf-8", errors="ignore")

    kernel = os.uname().release
    binder_mod = pathlib.Path(f"/lib/modules/{kernel}/kernel/drivers/android/binder_linux.ko.zst").exists() or (
        pathlib.Path(f"/lib/modules/{kernel}/kernel/drivers/android/binder_linux.ko").exists()
    )
    return {
        "waydroid": bool(shutil.which("waydroid")),
        "weston": bool(shutil.which("weston")),
        "binder_loaded": binder_loaded,
        "binder_module_available": binder_mod,
        "session": os.environ.get("XDG_SESSION_TYPE", "x11"),
    }


def show_notice(title: str, message: str, is_error: bool = False) -> None:
    if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        try:
            import gi

            gi.require_version("Gtk", "3.0")
            from gi.repository import Gtk

            mtype = Gtk.MessageType.ERROR if is_error else Gtk.MessageType.INFO
            dlg = Gtk.MessageDialog(
                flags=0, message_type=mtype, buttons=Gtk.ButtonsType.OK, text=title
            )
            dlg.format_secondary_text(message)
            dlg.run()
            dlg.destroy()
            return
        except Exception:
            pass
    stream = sys.stderr if is_error else sys.stdout
    print(f"{title}\n{message}", file=stream)


def format_missing_message(env: dict[str, object]) -> str:
    missing = []
    if not env["waydroid"]:
        missing.append("waydroid")
    if not env["weston"]:
        missing.append("weston")
    binder_txt = "aktif" if env["binder_loaded"] else (
        "modul tersedia (perlu modprobe binder_linux)" if env["binder_module_available"] else "tidak tersedia"
    )
    return (
        f"Komponen belum terpasang: {', '.join(missing) if missing else '-'}\n"
        f"Status binder kernel: {binder_txt}\n\n"
        "Langkah pemasangan (memerlukan konfirmasi sudo):\n"
        "  1. sudo modprobe binder_linux devices=\"binder,hwbinder,vndbinder\"\n"
        "  2. sudo apt update && sudo apt install weston\n"
        "  3. Pasang Waydroid dari repositori resmi https://repo.waydro.id\n"
        "     lalu jalankan: sudo waydroid init"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="FlowMint Android (Waydroid + Weston) Launcher")
    parser.add_argument("action", nargs="?", default="open", choices=["open", "install", "status"])
    parser.add_argument("apk", nargs="?", help="Path file .apk saat action=install")
    parser.add_argument("--dry-run", action="store_true", help="Tampilkan perintah tanpa menjalankan")
    args = parser.parse_args(argv)

    # Allow passing .apk directly as first positional argument (from MIME double-click)
    if args.action == "install" and not args.apk:
        show_notice("FlowMint Android", "Pilih file .apk untuk dipasang lewat Waydroid.", is_error=True)
        return 1

    env = check_android_environment()
    if args.action == "status":
        for k, v in env.items():
            print(f"{k}={v}")
        return 0

    if args.dry_run:
        if args.action == "install":
            print(f"[dry-run] waydroid app install {args.apk}")
        else:
            print("[dry-run] weston --width=1024 --height=640 --shell=kiosk-shell.so -- waydroid show-full-ui")
        return 0

    if not env["waydroid"] or not env["weston"]:
        show_notice("Waydroid / Weston Belum Terpasang", format_missing_message(env))
        return 2

    if args.action == "install":
        apk_path = pathlib.Path(args.apk).expanduser().resolve()
        if not apk_path.is_file():
            show_notice("APK Tidak Ditemukan", f"File tidak ditemukan:\n{apk_path}", is_error=True)
            return 1
        res = subprocess.run(["waydroid", "app", "install", str(apk_path)], capture_output=True, text=True, check=False)
        if res.returncode == 0:
            show_notice("APK Terpasang", f"{apk_path.name} berhasil dipasang di Waydroid.")
        else:
            show_notice("Gagal Memasang APK", res.stderr.strip() or res.stdout.strip(), is_error=True)
        return res.returncode

    # Open Waydroid full UI inside a nested Weston window (1024x640 fits 1366x768 X11 cleanly)
    subprocess.Popen([
        "weston", "--width=1024", "--height=640", "--", "waydroid", "show-full-ui"
    ])
    return 0


if __name__ == "__main__":
    sys.exit(main())
