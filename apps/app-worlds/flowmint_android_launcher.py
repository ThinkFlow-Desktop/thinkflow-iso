#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""FlowMint F9 Android Launcher: Waydroid inside nested Weston window (X11) + .apk installer."""

import argparse
import os
import pathlib
import re
import shutil
import subprocess
import sys
import time
import zipfile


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


def slugify_apk_name(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug or "android-app"


def inspect_apk(apk_path: pathlib.Path, icon_out_dir: pathlib.Path | None = None) -> dict[str, str | None]:
    """Extract app label, package name (via aapt/aapt2 if present), and largest PNG launcher icon."""
    label = re.sub(r"[-_]+", " ", apk_path.stem).strip() or "Android App"
    package_name: str | None = None

    for tool, args in (("aapt2", ["dump", "badging"]), ("aapt", ["dump", "badging"])):
        if shutil.which(tool):
            res = subprocess.run([tool, *args, str(apk_path)], capture_output=True, text=True, check=False)
            if res.returncode == 0:
                m_pkg = re.search(r"package:\s+name='([^']+)'", res.stdout)
                m_lbl = re.search(r"application-label(?:-[a-zA-Z0-9_-]+)?:'([^']+)'", res.stdout)
                if m_pkg:
                    package_name = m_pkg.group(1)
                if m_lbl:
                    label = m_lbl.group(1)
                break

    icon_path: str | None = None
    try:
        with zipfile.ZipFile(apk_path, "r") as zf:
            pngs = [
                zi for zi in zf.infolist()
                if zi.filename.lower().endswith(".png") and not zi.is_dir()
            ]
            # Prefer launcher icons in mipmap/drawable, largest file size wins
            preferred = [
                zi for zi in pngs
                if "ic_launcher" in zi.filename.lower() and ("mipmap" in zi.filename.lower() or "drawable" in zi.filename.lower())
            ]
            pool = preferred or [zi for zi in pngs if "icon" in zi.filename.lower()] or pngs
            if pool:
                best = max(pool, key=lambda zi: zi.file_size)
                out_dir = icon_out_dir or (pathlib.Path.home() / ".local/share/icons/hicolor/128x128/apps")
                out_dir.mkdir(parents=True, exist_ok=True)
                slug = slugify_apk_name(package_name or apk_path.stem)
                dest = out_dir / f"flowmint-apk-{slug}.png"
                dest.write_bytes(zf.read(best.filename))
                icon_path = str(dest)
    except (OSError, zipfile.BadZipFile):
        pass

    return {"label": label, "package": package_name, "icon": icon_path}


def create_apk_desktop_shortcut(
    label: str,
    package_name: str | None,
    icon_path: str | None,
    apps_dir: pathlib.Path | None = None,
    launcher_bin: str | None = None,
) -> pathlib.Path:
    """Create a .desktop shortcut in ~/.local/share/applications for Start Menu & Launchpad."""
    target_dir = apps_dir or (pathlib.Path.home() / ".local/share/applications")
    target_dir.mkdir(parents=True, exist_ok=True)
    bin_cmd = launcher_bin or str(pathlib.Path.home() / ".local/bin/flowmint-android")
    slug = slugify_apk_name(package_name or label)
    desktop_file = target_dir / f"flowmint-apk-{slug}.desktop"
    exec_line = f"{bin_cmd} launch {package_name}" if package_name else f"{bin_cmd} open"
    icon_val = icon_path or "android"
    content = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name={label}\n"
        "Comment=Aplikasi Android (Waydroid)\n"
        f"Exec={exec_line}\n"
        f"Icon={icon_val}\n"
        "Terminal=false\n"
        "Categories=Utility;Android;\n"
    )
    desktop_file.write_text(content, encoding="utf-8")
    return desktop_file


DEFAULT_COMPAT_PROPS: dict[str, str] = {
    "persist.waydroid.multi_windows": "true",
    "persist.waydroid.uevent": "true",
    "ro.product.brand": "google",
    "ro.product.manufacturer": "Google",
    "ro.product.model": "Pixel 7",
    "ro.product.device": "panther",
}


def build_compat_prop_commands(props: dict[str, str] | None = None) -> list[list[str]]:
    """Return `waydroid prop set` commands for better APK & ARM/Play compatibility."""
    target = props or DEFAULT_COMPAT_PROPS
    return [["waydroid", "prop", "set", k, v] for k, v in target.items()]


def check_waydroid_extras() -> dict[str, bool]:
    """Check if GAPPS image and ARM translation (libhoudini/libndk) exist on host."""
    img_dir = pathlib.Path("/var/lib/waydroid/images")
    overlay = pathlib.Path("/var/lib/waydroid/overlay")
    has_arm = any(
        (overlay / p).exists()
        for p in (
            "system/lib/libhoudini.so",
            "system/lib64/libhoudini.so",
            "system/lib/libndk_translation.so",
            "system/lib64/libndk_translation.so",
        )
    )
    cfg = pathlib.Path("/var/lib/waydroid/waydroid.cfg")
    has_gapps = False
    if cfg.is_file():
        has_gapps = "GAPPS" in cfg.read_text(encoding="utf-8", errors="ignore").upper()
    return {
        "images_ready": (img_dir / "system.img").is_file(),
        "gapps": has_gapps,
        "arm_translation": has_arm,
    }


def sync_waydroid_desktop_entries(
    apps_dir: pathlib.Path | None = None,
    launcher_bin: str | None = None,
) -> int:
    """Wrap Waydroid-generated .desktop files (`waydroid.*.desktop`) so they launch via Weston on X11."""
    target_dir = apps_dir or (pathlib.Path.home() / ".local/share/applications")
    if not target_dir.is_dir():
        return 0
    bin_cmd = launcher_bin or str(pathlib.Path.home() / ".local/bin/flowmint-android")
    updated = 0
    for df in target_dir.glob("waydroid.*.desktop"):
        try:
            txt = df.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        new_txt, count = re.subn(
            r"^Exec=waydroid\s+app\s+launch\s+(\S+)\s*$",
            rf"Exec={bin_cmd} launch \1",
            txt,
            flags=re.MULTILINE,
        )
        if count > 0 and new_txt != txt:
            df.write_text(new_txt, encoding="utf-8")
            updated += 1
    return updated


def _find_app_meta_from_desktop(package_name: str) -> tuple[str, str | None]:
    """Return (app_title, icon_path) from matching .desktop file or Waydroid icons dir."""
    apps_dir = pathlib.Path.home() / ".local/share/applications"
    for name in (f"waydroid.{package_name}.desktop", f"flowmint-apk-{slugify_apk_name(package_name)}.desktop"):
        df = apps_dir / name
        if df.is_file():
            txt = df.read_text(encoding="utf-8", errors="ignore")
            m_name = re.search(r"^Name=(.+)$", txt, re.MULTILINE)
            m_icon = re.search(r"^Icon=(.+)$", txt, re.MULTILINE)
            title = m_name.group(1).strip() if m_name else package_name
            icon = m_icon.group(1).strip() if m_icon else None
            return title, icon
    wd_icon = pathlib.Path.home() / f".local/share/waydroid/data/icons/{package_name}.png"
    return package_name, (str(wd_icon) if wd_icon.is_file() else None)


def _apply_x11_window_branding(weston_pid: int, title: str, icon_path: str | None, wm_class: str) -> None:
    """Set _NET_WM_ICON, _NET_WM_NAME, and WM_CLASS on Weston's X11 window so dock shows the app icon."""
    try:
        from Xlib import X, Xatom, display as xdisplay
        import struct
        import gi
        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf
    except Exception:
        return

    icon_data: list[int] | None = None
    if icon_path and pathlib.Path(icon_path).is_file():
        try:
            pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(icon_path, 48, 48, True)
            if not pb.get_has_alpha():
                pb = pb.add_alpha(False, 0, 0, 0)
            w, h = pb.get_width(), pb.get_height()
            stride = pb.get_rowstride()
            pixels = pb.get_pixels()
            arr = [w, h]
            for y in range(h):
                row = pixels[y * stride : y * stride + w * 4]
                for x in range(w):
                    r, g, b, a = row[x * 4 : x * 4 + 4]
                    arr.append((a << 24) | (r << 16) | (g << 8) | b)
            icon_data = arr
        except Exception:
            icon_data = None

    try:
        dpy = xdisplay.Display()
        root = dpy.screen().root
        atom_pid = dpy.intern_atom("_NET_WM_PID")
        atom_icon = dpy.intern_atom("_NET_WM_ICON")
        atom_name = dpy.intern_atom("_NET_WM_NAME")
        atom_utf8 = dpy.intern_atom("UTF8_STRING")
        atom_clients = dpy.intern_atom("_NET_CLIENT_LIST")

        for _ in range(40):
            prop = root.get_full_property(atom_clients, Xatom.WINDOW)
            if prop:
                for wid in prop.value:
                    win = dpy.create_resource_object("window", wid)
                    pid_prop = win.get_full_property(atom_pid, Xatom.CARDINAL)
                    wm_name = win.get_wm_name() or ""
                    wm_cls = win.get_wm_class() or ()
                    is_weston = (
                        (pid_prop and pid_prop.value and pid_prop.value[0] == weston_pid)
                        or wm_name.startswith("Weston Compositor")
                        or any("weston" in c.lower() for c in wm_cls)
                    )
                    if is_weston:
                        win.set_wm_name(title)
                        win.change_property(atom_name, atom_utf8, 8, title.encode("utf-8"))
                        win.set_wm_class(wm_class, wm_class)
                        if icon_data:
                            win.change_property(atom_icon, Xatom.CARDINAL, 32, icon_data)
                        dpy.sync()
                        return
            time.sleep(0.15)
    except Exception:
        return


def _run_weston_with_auto_idle(
    waydroid_args: list[str],
    width: int = 960,
    height: int = 640,
    title: str | None = None,
    icon_path: str | None = None,
    wm_class: str = "flowmint-android",
) -> int:
    """Run Waydroid inside a dedicated nested Weston socket and stop session when window closes."""
    socket_name = "flowmint-waydroid"
    runtime_dir = pathlib.Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
    sock_path = runtime_dir / socket_name
    if sock_path.exists():
        sock_path.unlink(missing_ok=True)

    weston_cmd = [
        "weston",
        f"--width={width}",
        f"--height={height}",
        "--shell=kiosk-shell.so",
        f"--socket={socket_name}",
    ]
    weston_proc = subprocess.Popen(weston_cmd)

    # Wait up to 5s for Weston's Wayland socket to become ready
    for _ in range(50):
        if weston_proc.poll() is not None:
            return weston_proc.returncode or 1
        if sock_path.exists():
            break
        time.sleep(0.1)

    child_env = os.environ.copy()
    child_env["WAYLAND_DISPLAY"] = socket_name
    child_env.pop("DISPLAY", None)
    wd_proc = subprocess.Popen(waydroid_args, env=child_env)

    if title or icon_path:
        import threading
        threading.Thread(
            target=_apply_x11_window_branding,
            args=(weston_proc.pid, title or "ThinkFlow Android", icon_path, wm_class),
            daemon=True,
        ).start()

    rc = weston_proc.wait()
    if wd_proc.poll() is None:
        wd_proc.terminate()
    subprocess.run(["waydroid", "session", "stop"], capture_output=True, check=False)
    sync_waydroid_desktop_entries()
    return rc


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    # Allow passing .apk path directly as first positional arg (MIME double-click)
    if raw_argv and not raw_argv[0].startswith("-") and raw_argv[0] not in {"open", "install", "launch", "compat", "sync-desktop", "status"}:
        if raw_argv[0].lower().endswith(".apk"):
            raw_argv = ["install", *raw_argv]

    parser = argparse.ArgumentParser(description="ThinkFlow Android (Waydroid + Weston) Launcher")
    parser.add_argument("action", nargs="?", default="open", choices=["open", "install", "launch", "compat", "sync-desktop", "status"])
    parser.add_argument("target", nargs="?", help="Path .apk (install) atau package name (launch)")
    parser.add_argument("--dry-run", action="store_true", help="Tampilkan perintah tanpa menjalankan")
    args = parser.parse_args(raw_argv)

    if args.action == "install" and not args.target:
        show_notice("ThinkFlow Android", "Pilih file .apk untuk dipasang lewat Waydroid.", is_error=True)
        return 1
    if args.action == "launch" and not args.target:
        show_notice("ThinkFlow Android", "Tentukan nama paket Android untuk dijalankan.", is_error=True)
        return 1

    env = check_android_environment()
    if args.action == "status":
        for k, v in env.items():
            print(f"{k}={v}")
        return 0

    if args.action == "sync-desktop":
        cnt = sync_waydroid_desktop_entries()
        print(f"Disinkronkan: {cnt} pintasan Waydroid.")
        return 0

    if args.dry_run:
        if args.action == "install":
            print(f"[dry-run] waydroid app install {args.target}")
        elif args.action == "launch":
            print(f"[dry-run] weston --width=1024 --height=640 --socket=flowmint-waydroid && WAYLAND_DISPLAY=flowmint-waydroid waydroid app launch {args.target}")
        elif args.action == "compat":
            for cmd in build_compat_prop_commands():
                print("[dry-run]", " ".join(cmd))
        else:
            print("[dry-run] weston --width=1024 --height=640 --socket=flowmint-waydroid && WAYLAND_DISPLAY=flowmint-waydroid waydroid show-full-ui")
        return 0

    if not env["waydroid"] or not env["weston"]:
        show_notice("Waydroid / Weston Belum Terpasang", format_missing_message(env))
        return 2

    if args.action == "compat":
        for cmd in build_compat_prop_commands():
            subprocess.run(cmd, capture_output=True, check=False)
        extras = check_waydroid_extras()
        msg = (
            "Profil perangkat Waydroid (Pixel 7 + multi-window) telah diterapkan.\n"
            f"• Image GAPPS: {'Aktif' if extras['gapps'] else 'Belum (gunakan: sudo waydroid init -s GAPPS)'}\n"
            f"• Translasi ARM (libhoudini/libndk): {'Terpasang' if extras['arm_translation'] else 'Belum terpasang (perlu libhoudini/libndk untuk APK ARM)'}"
        )
        show_notice("Kompatibilitas Waydroid", msg)
        return 0

    if args.action == "install":
        apk_path = pathlib.Path(args.target).expanduser().resolve()
        if not apk_path.is_file():
            show_notice("APK Tidak Ditemukan", f"File tidak ditemukan:\n{apk_path}", is_error=True)
            return 1
        meta = inspect_apk(apk_path)
        res = subprocess.run(["waydroid", "app", "install", str(apk_path)], capture_output=True, text=True, check=False)
        if res.returncode == 0:
            shortcut = create_apk_desktop_shortcut(
                str(meta["label"] or apk_path.stem),
                meta["package"],
                meta["icon"],
            )
            show_notice(
                "APK Terpasang",
                f"{meta['label']} berhasil dipasang di Waydroid.\nPintasan dibuat: {shortcut.name}",
            )
        else:
            show_notice("Gagal Memasang APK", res.stderr.strip() or res.stdout.strip(), is_error=True)
        return res.returncode

    if args.action == "launch":
        app_title, app_icon = _find_app_meta_from_desktop(args.target)
        return _run_weston_with_auto_idle(
            ["waydroid", "app", "launch", args.target],
            width=430,
            height=700,
            title=app_title,
            icon_path=app_icon,
            wm_class=f"waydroid.{args.target}",
        )

    # Open Waydroid full UI inside a nested Weston window (960x640 fits 1366x768 X11 cleanly)
    return _run_weston_with_auto_idle(["waydroid", "show-full-ui"], width=960, height=640)


if __name__ == "__main__":
    sys.exit(main())
