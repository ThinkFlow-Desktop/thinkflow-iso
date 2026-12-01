#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""FlowMint F9 Linux Package Launcher: handles .deb and .flatpakref natively."""

import argparse
import pathlib
import shutil
import subprocess
import sys


def choose_deb_installer(pkg: pathlib.Path) -> list[str]:
    for tool in ("gdebi-gtk", "mintinstall", "gnome-software", "plasma-discover"):
        if shutil.which(tool):
            return [tool, str(pkg)]
    return ["xdg-open", str(pkg)]


def choose_flatpak_installer(pkg: pathlib.Path) -> list[str]:
    for tool in ("mintinstall", "gnome-software", "plasma-discover"):
        if shutil.which(tool):
            return [tool, str(pkg)]
    if shutil.which("flatpak"):
        return ["flatpak", "install", "--user", str(pkg)]
    return ["xdg-open", str(pkg)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="FlowMint Linux Package Handler (.deb / .flatpakref)")
    parser.add_argument("file", help="Path ke file .deb atau .flatpakref")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    target = pathlib.Path(args.file).expanduser().resolve()
    if target.suffix.lower() == ".flatpakref":
        cmd = choose_flatpak_installer(target)
    else:
        cmd = choose_deb_installer(target)

    if args.dry_run:
        print(f"[dry-run] {' '.join(cmd)}")
        return 0

    if not shutil.which(cmd[0]):
        print(f"ThinkFlow Linux: pembuka paket tidak ditemukan ({cmd[0]}).", file=sys.stderr)
        return 1

    subprocess.Popen(cmd)
    return 0


if __name__ == "__main__":
    sys.exit(main())
