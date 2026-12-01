#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Basic verification tests for FlowMint Phase 4 (F9 Linux, Windows/Wine, Android/Waydroid)."""

import importlib.util
import pathlib
import subprocess
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def load_module(name: str, path: pathlib.Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


class TestPhase4(unittest.TestCase):
    def test_wine_launcher_prefix_and_commands(self):
        wl = load_module("flowmint_wine", REPO_ROOT / "apps/app-worlds/flowmint_wine_launcher.py")
        self.assertEqual(wl.slugify_app_name(pathlib.Path("Notepad++ Setup 8.6.exe")), "notepad-setup-8-6")
        self.assertEqual(wl.build_wine_command(pathlib.Path("/tmp/app.exe")), ["wine", "/tmp/app.exe"])
        self.assertEqual(wl.build_wine_command(pathlib.Path("/tmp/app.msi")), ["wine", "msiexec", "/i", "/tmp/app.msi"])

        res = subprocess.run(
            ["python3", str(REPO_ROOT / "apps/app-worlds/flowmint_wine_launcher.py"), "/tmp/MyApp.exe", "--dry-run"],
            capture_output=True, text=True, check=True,
        )
        self.assertIn("WINEPREFIX=", res.stdout)
        self.assertIn("wine-prefixes/myapp", res.stdout)

        res_off = subprocess.run(
            ["python3", str(REPO_ROOT / "apps/app-worlds/flowmint_wine_launcher.py"), "/tmp/OfficeSetup.exe", "--dry-run"],
            capture_output=True, text=True, check=True,
        )
        self.assertIn("wine-prefixes/ms-office", res_off.stdout)
        self.assertIn("[office-compat]", res_off.stdout)

    def test_office_setup_dry_run_and_registry(self):
        off = load_module("flowmint_office", REPO_ROOT / "apps/app-worlds/flowmint_office_setup.py")
        self.assertIn("DisableHardwareAcceleration", off.OFFICE_COMPAT_REG)
        self.assertIn("msxml6", off.OFFICE_WINETRICKS_VERBS)
        res = subprocess.run(
            ["python3", str(REPO_ROOT / "apps/app-worlds/flowmint_office_setup.py"), "--dry-run"],
            capture_output=True, text=True, check=True,
        )
        self.assertIn("winetricks -q win10", res.stdout)
        self.assertIn("flowmint-office-compat.reg", res.stdout)

    def test_android_launcher_status_and_dry_run(self):
        al = load_module("flowmint_android", REPO_ROOT / "apps/app-worlds/flowmint_android_launcher.py")
        env = al.check_android_environment()
        for key in ("waydroid", "weston", "binder_loaded", "binder_module_available", "session"):
            self.assertIn(key, env)

        res_open = subprocess.run(
            ["python3", str(REPO_ROOT / "apps/app-worlds/flowmint_android_launcher.py"), "open", "--dry-run"],
            capture_output=True, text=True, check=True,
        )
        self.assertIn("weston", res_open.stdout)
        self.assertIn("waydroid show-full-ui", res_open.stdout)

        res_apk = subprocess.run(
            ["python3", str(REPO_ROOT / "apps/app-worlds/flowmint_android_launcher.py"), "install", "/tmp/demo.apk", "--dry-run"],
            capture_output=True, text=True, check=True,
        )
        self.assertIn("waydroid app install /tmp/demo.apk", res_apk.stdout)

        res_direct = subprocess.run(
            ["python3", str(REPO_ROOT / "apps/app-worlds/flowmint_android_launcher.py"), "/tmp/demo.apk", "--dry-run"],
            capture_output=True, text=True, check=True,
        )
        self.assertIn("waydroid app install /tmp/demo.apk", res_direct.stdout)

        res_launch = subprocess.run(
            ["python3", str(REPO_ROOT / "apps/app-worlds/flowmint_android_launcher.py"), "launch", "com.example.demo", "--dry-run"],
            capture_output=True, text=True, check=True,
        )
        self.assertIn("waydroid app launch com.example.demo", res_launch.stdout)

        res_compat = subprocess.run(
            ["python3", str(REPO_ROOT / "apps/app-worlds/flowmint_android_launcher.py"), "compat", "--dry-run"],
            capture_output=True, text=True, check=True,
        )
        self.assertIn("waydroid prop set ro.product.model Pixel 7", res_compat.stdout)

    def test_android_apk_inspect_and_shortcut(self):
        import tempfile
        import zipfile

        al = load_module("flowmint_android", REPO_ROOT / "apps/app-worlds/flowmint_android_launcher.py")
        with tempfile.TemporaryDirectory() as tmp:
            tdir = pathlib.Path(tmp)
            apk = tdir / "My_Sample_App.apk"
            with zipfile.ZipFile(apk, "w") as zf:
                zf.writestr("res/mipmap-xxhdpi/ic_launcher.png", b"\x89PNG\r\n\x1a\nfakeicon")
            meta = al.inspect_apk(apk, icon_out_dir=tdir / "icons")
            self.assertEqual(meta["label"], "My Sample App")
            self.assertIsNotNone(meta["icon"])
            self.assertTrue(pathlib.Path(meta["icon"]).is_file())

            desktop = al.create_apk_desktop_shortcut(
                str(meta["label"]),
                "com.example.mysample",
                meta["icon"],
                apps_dir=tdir / "apps",
                launcher_bin="/usr/bin/flowmint-android",
            )
            txt = desktop.read_text(encoding="utf-8")
            self.assertIn("Name=My Sample App", txt)
            self.assertIn("Exec=/usr/bin/flowmint-android launch com.example.mysample", txt)
            self.assertIn("Categories=Utility;Android;", txt)

    def test_linux_pkg_launcher_dry_run(self):
        res = subprocess.run(
            ["python3", str(REPO_ROOT / "apps/app-worlds/flowmint_linux_launcher.py"), "/tmp/sample.deb", "--dry-run"],
            capture_output=True, text=True, check=True,
        )
        self.assertIn("sample.deb", res.stdout)

    def test_phase4_scripts_syntax(self):
        for name in ("install-phase4.sh", "rollback-phase4.sh"):
            sh = REPO_ROOT / "scripts" / name
            res = subprocess.run(["bash", "-n", str(sh)], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, f"Syntax error in {sh}: {res.stderr}")


if __name__ == "__main__":
    unittest.main()
