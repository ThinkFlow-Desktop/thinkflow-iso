#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""FlowMint Microsoft Office Wine compatibility prefix setup & launcher."""

import argparse
import os
import pathlib
import shutil
import subprocess
import sys

OFFICE_WINETRICKS_VERBS = [
    "win10",
    "corefonts",
    "msxml6",
    "riched20",
    "gdiplus",
    "vcrun2022",
    "winhttp",
    "wininet",
    "msls31",
    "d3dcompiler_47",
]

OFFICE_COMPAT_REG = """Windows Registry Editor Version 5.00

[HKEY_CURRENT_USER\\Software\\Microsoft\\Office\\15.0\\Common\\Graphics]
"DisableHardwareAcceleration"=dword:00000001
"DisableAnimations"=dword:00000001

[HKEY_CURRENT_USER\\Software\\Microsoft\\Office\\16.0\\Common\\Graphics]
"DisableHardwareAcceleration"=dword:00000001
"DisableAnimations"=dword:00000001

[HKEY_CURRENT_USER\\Software\\Microsoft\\Office\\16.0\\Common\\Identity]
"DisableADALatopWAMOverride"=dword:00000001
"EnableADAL"=dword:00000000
"DisableAADWAM"=dword:00000001

[HKEY_CURRENT_USER\\Software\\Wine\\DllOverrides]
"riched20"="native,builtin"
"msxml6"="builtin"
"gdiplus"="native,builtin"
"usp10"="native,builtin"
"ucrtbase"="native,builtin"

[HKEY_CURRENT_USER\\Software\\Wine\\Direct3D]
"renderer"="gl"
"csmt"=dword:00000001
"UseGLSL"="enabled"
"""


def get_office_prefix() -> pathlib.Path:
    root = os.environ.get("FLOWMINT_WINE_ROOT", "").strip()
    base = pathlib.Path(root).expanduser() if root else (pathlib.Path.home() / ".local/share/flowmint/wine-prefixes")
    return base / "ms-office"


def check_office_deps() -> dict[str, bool]:
    return {
        "wine": bool(shutil.which("wine")),
        "winetricks": bool(shutil.which("winetricks")),
        "cabextract": bool(shutil.which("cabextract")),
        "winbind": bool(shutil.which("winbindd") or shutil.which("ntlm_auth")),
    }


def write_compat_reg(prefix_dir: pathlib.Path) -> pathlib.Path:
    prefix_dir.mkdir(parents=True, exist_ok=True)
    reg_file = prefix_dir / "flowmint-office-compat.reg"
    reg_file.write_text(OFFICE_COMPAT_REG, encoding="utf-8")
    return reg_file


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Siapkan prefix Wine kompatibel Microsoft Office")
    parser.add_argument("--arch", choices=["win64", "win32"], default="win64", help="Arsitektur prefix Wine")
    parser.add_argument("--installer", help="Path opsional installer Office (.exe/.msi) untuk langsung dijalankan")
    parser.add_argument("--dry-run", action="store_true", help="Tampilkan langkah tanpa mengeksekusi Wine")
    args = parser.parse_args(argv)

    prefix_dir = get_office_prefix()
    deps = check_office_deps()

    if args.dry_run:
        print(f"[dry-run] WINEPREFIX={prefix_dir} WINEARCH={args.arch} wineboot --init")
        print(f"[dry-run] winetricks -q {' '.join(OFFICE_WINETRICKS_VERBS)}")
        print(f"[dry-run] wine regedit {prefix_dir / 'flowmint-office-compat.reg'}")
        if args.installer:
            print(f"[dry-run] wine {args.installer}")
        return 0

    missing = [k for k, ok in deps.items() if not ok]
    if missing:
        print(f"Dependensi belum lengkap: {', '.join(missing)}", file=sys.stderr)
        print("Pasang dengan: sudo apt update && sudo apt install -y wine winetricks cabextract winbind", file=sys.stderr)
        return 2

    env = os.environ.copy()
    env["WINEPREFIX"] = str(prefix_dir)
    env["WINEARCH"] = args.arch
    env["WINEDLLOVERRIDES"] = "msxml6=b;riched20,gdiplus,usp10=n,b"

    prefix_dir.mkdir(parents=True, exist_ok=True)
    print(f"[1/4] Inisialisasi prefix {prefix_dir} ({args.arch})...")
    subprocess.run(["wineboot", "--init"], env=env, check=False)

    print("[2/4] Memasang runtime Microsoft Office via winetricks (butuh koneksi internet)...")
    subprocess.run(["winetricks", "-q", *OFFICE_WINETRICKS_VERBS], env=env, check=False)

    print("[3/4] Menerapkan tweak registry grafis Office (anti layar hitam di Intel HD 4600)...")
    reg_file = write_compat_reg(prefix_dir)
    subprocess.run(["wine", "regedit", str(reg_file)], env=env, check=False)

    print("[4/4] Prefix Microsoft Office siap digunakan!")
    if args.installer:
        target = pathlib.Path(args.installer).expanduser().resolve()
        if not target.is_file():
            print(f"Installer tidak ditemukan: {target}", file=sys.stderr)
            return 1
        cmd = ["wine", "msiexec", "/i", str(target)] if target.suffix.lower() == ".msi" else ["wine", str(target)]
        subprocess.Popen(cmd, env=env, cwd=str(target.parent))
    return 0


if __name__ == "__main__":
    sys.exit(main())
