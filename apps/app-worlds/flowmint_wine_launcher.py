#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""FlowMint F9 Windows Launcher: runs .exe/.msi via Wine with isolated per-app prefixes (WineD3D default)."""

import argparse
import os
import pathlib
import re
import shutil
import subprocess
import sys


def get_wine_root() -> pathlib.Path:
    env = os.environ.get("FLOWMINT_WINE_ROOT", "").strip()
    if env:
        return pathlib.Path(env).expanduser()
    return pathlib.Path.home() / ".local/share/flowmint/wine-prefixes"


def slugify_app_name(file_path: pathlib.Path) -> str:
    stem = file_path.stem.lower()
    slug = re.sub(r"[^a-z0-9]+", "-", stem).strip("-")
    return slug or "windows-app"


OFFICE_KEYWORDS = ("office", "winword", "excel", "powerpnt", "onenote", "outlook", "o365", "officedeployment")


def is_office_binary(file_path: pathlib.Path) -> bool:
    name = file_path.name.lower()
    return any(k in name for k in OFFICE_KEYWORDS)


def build_wine_env(prefix_dir: pathlib.Path, office_mode: bool = False) -> dict[str, str]:
    env = os.environ.copy()
    env["WINEPREFIX"] = str(prefix_dir)
    env.setdefault("WINEARCH", "win64")
    # Default WineD3D for Intel HD 4600 stability (avoid forcing DXVK on Haswell)
    if office_mode:
        env["WINEDLLOVERRIDES"] = "msxml6=b;riched20,gdiplus,usp10=n,b"
    else:
        env.setdefault("WINEDLLOVERRIDES", "mscoree,mshtml=")
    return env


def build_wine_command(target: pathlib.Path) -> list[str]:
    if target.suffix.lower() == ".msi":
        return ["wine", "msiexec", "/i", str(target)]
    return ["wine", str(target)]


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="FlowMint Windows App Launcher (Wine per-app prefix)")
    parser.add_argument("file", nargs="?", help="Path ke file .exe atau .msi")
    parser.add_argument("--prefix", help="Nama prefix kustom (opsional)")
    parser.add_argument("--office", action="store_true", help="Gunakan prefix & profil kompatibilitas Microsoft Office")
    parser.add_argument("--list-prefixes", action="store_true", help="Tampilkan daftar prefix Wine FlowMint")
    parser.add_argument("--dry-run", action="store_true", help="Tampilkan perintah tanpa menjalankan Wine")
    args = parser.parse_args(argv)

    wine_root = get_wine_root()
    if args.list_prefixes:
        if wine_root.is_dir():
            for p in sorted(wine_root.iterdir()):
                if p.is_dir():
                    print(p.name)
        return 0

    if not args.file:
        show_notice(
            "ThinkFlow Windows (Wine)",
            "Klik dua kali file .exe atau .msi untuk menjalankannya dalam prefix Wine terpisah.\n"
            f"Lokasi prefix: {wine_root}",
        )
        return 0

    target = pathlib.Path(args.file).expanduser().resolve()
    office_mode = args.office or is_office_binary(target)
    prefix_name = args.prefix or ("ms-office" if office_mode else slugify_app_name(target))
    prefix_dir = wine_root / prefix_name
    cmd = build_wine_command(target)

    if args.dry_run:
        mode_tag = " [office-compat]" if office_mode else ""
        print(f"[dry-run]{mode_tag} WINEPREFIX={prefix_dir} {' '.join(cmd)}")
        return 0

    if not target.is_file():
        show_notice("File Tidak Ditemukan", f"File tidak ditemukan:\n{target}", is_error=True)
        return 1

    if not shutil.which("wine"):
        show_notice(
            "Wine Belum Terpasang",
            "Aplikasi Windows (.exe/.msi) membutuhkan Wine.\n\n"
            "Untuk memasang di Linux Mint 22.1, jalankan di terminal:\n"
            "  sudo apt update && sudo apt install wine\n\n"
            f"Target: {target.name}\nPrefix siap pakai: {prefix_dir}",
            is_error=False,
        )
        return 2

    prefix_dir.mkdir(parents=True, exist_ok=True)
    env = build_wine_env(prefix_dir, office_mode=office_mode)
    subprocess.Popen(cmd, env=env, cwd=str(target.parent))
    return 0


if __name__ == "__main__":
    sys.exit(main())
