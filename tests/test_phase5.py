#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Basic verification tests for FlowMint Phase 5 (F10 Store, F11 Drivers, F12 Update)."""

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


class TestPhase5(unittest.TestCase):
    def test_store_catalog_and_commands(self):
        st = load_module("flowmint_store", REPO_ROOT / "apps/store/flowmint_store.py")
        catalog = st.load_catalog(REPO_ROOT / "apps/store/catalog.json")
        sources = {item["source"] for item in catalog}
        self.assertEqual(sources, {"apt", "flatpak", "wine", "apk"})
        self.assertIn("apt-get", st.build_install_command({"source": "apt", "package": "vlc"}))
        self.assertIn("flathub", st.build_install_command({"source": "flatpak", "package": "com.obsproject.Studio"}))
        self.assertIn("demo.exe", " ".join(st.build_install_command({"source": "wine", "package": ""}, "demo.exe")))
        self.assertIn("demo.apk", " ".join(st.build_install_command({"source": "apk", "package": ""}, "demo.apk")))
        self.assertIn("remove", st.build_uninstall_command({"source": "apt", "package": "vlc"}))
        self.assertIn("uninstall", st.build_uninstall_command({"source": "flatpak", "package": "com.obsproject.Studio"}))

        apt_hits = st.parse_apt_search("vlc - multimedia player and streamer\nlibvlc5 - library\n")
        self.assertEqual([x["package"] for x in apt_hits], ["vlc"])

        fp_hits = st.parse_flatpak_search("OBS Studio\tcom.obsproject.Studio\tLive streaming and recording\n")
        self.assertEqual(fp_hits[0]["package"], "com.obsproject.Studio")

        self.assertEqual(st.build_launch_command({"source": "flatpak", "package": "com.obsproject.Studio"}), ["flatpak", "run", "com.obsproject.Studio"])
        upds = st.parse_flatpak_updates("OBS Studio\tcom.obsproject.Studio\t31.0.0\n")
        self.assertEqual(upds[0]["version"], "31.0.0")

        gh_hits = st.parse_github_search({"items": [{"full_name": "owner/app", "name": "app", "stargazers_count": 42, "description": "demo"}]})
        self.assertEqual(gh_hits[0]["source"], "github")
        self.assertEqual(gh_hits[0]["package"], "owner/app")

        asset = st.pick_github_linux_asset({
            "tag_name": "v1.2.0",
            "assets": [
                {"name": "app-win64.exe", "browser_download_url": "https://example.com/app.exe"},
                {"name": "app-1.2.0-amd64.deb", "browser_download_url": "https://example.com/app.deb"},
                {"name": "app-1.2.0-x86_64.AppImage", "browser_download_url": "https://example.com/app.AppImage"},
            ],
        })
        self.assertEqual(asset["kind"], "deb")
        self.assertEqual(asset["tag"], "v1.2.0")

    def test_drivers_lspci_parser(self):
        dr = load_module("flowmint_drivers", REPO_ROOT / "apps/drivers/flowmint_drivers.py")
        sample = (
            "00:02.0 VGA compatible controller: Intel Corporation 4th Gen Core\n"
            "\tSubsystem: Lenovo ThinkPad T440p\n"
            "\tKernel driver in use: i915\n"
        )
        parsed = dr.parse_lspci_k(sample)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["driver"], "i915")
        self.assertIn("Intel", parsed[0]["name"])

    def test_update_parser(self):
        up = load_module("flowmint_update", REPO_ROOT / "apps/update/flowmint_update.py")
        sample = (
            "Listing... Done\n"
            "curl/noble-security 8.5.0-2ubuntu10.17 amd64 [upgradable from: 8.5.0-2ubuntu10.16]\n"
            "linux-image-6.8.0-152-generic/noble-updates 6.8.0-152 amd64 [upgradable from: 6.8.0-151]\n"
            "vlc/noble-updates 3.0.21 amd64 [upgradable from: 3.0.20]\n"
        )
        parsed = up.parse_apt_upgradable(sample)
        self.assertEqual(len(parsed), 3)
        self.assertEqual(parsed[0]["category"], "Keamanan")
        self.assertEqual(parsed[0]["old_version"], "8.5.0-2ubuntu10.16")
        self.assertEqual(parsed[1]["category"], "Kernel")
        self.assertEqual(parsed[2]["category"], "Aplikasi")
        self.assertGreater(len(up.list_installed_kernels()), 0)

    def test_update_history_and_cleanup_scanner(self):
        import datetime, tempfile

        up = load_module("flowmint_update", REPO_ROOT / "apps/update/flowmint_update.py")
        now = datetime.datetime(2026, 11, 25, 14, 0, 0)
        log = (
            "2026-11-25 10:00:00 upgrade curl:amd64 8.5.0-1 8.5.0-2\n"
            "2026-11-15 09:00:00 install wine:amd64 <none> 9.0\n"
            "2026-09-01 08:00:00 upgrade oldpkg:amd64 1.0 1.1\n"
        )
        # Clamped to max 30 days even if caller asks for 90
        h30 = up.parse_dpkg_history(log, days=90, now=now)
        self.assertEqual(len(h30), 2)
        self.assertEqual(h30[0]["package"], "curl")
        self.assertEqual(h30[0]["action"], "Diperbarui")

        h7 = up.parse_dpkg_history(log, days=7, now=now)
        self.assertEqual(len(h7), 1)

        with tempfile.TemporaryDirectory() as tmp:
            fake_home = pathlib.Path(tmp)
            tdir = fake_home / ".cache/thumbnails"
            tdir.mkdir(parents=True)
            (tdir / "a.png").write_bytes(b"x" * 2048)
            items = up.scan_cleanable_items(home=fake_home)
            ids = {i["id"] for i in items}
            self.assertTrue({"apt-cache", "thumbnails", "winetricks", "journal", "autoremove"}.issubset(ids))
            self.assertEqual(up.clean_user_cache_dir(tdir), 1)
            self.assertEqual(list(tdir.iterdir()), [])

    def test_phase5_scripts_syntax(self):
        for name in ("install-phase5.sh", "rollback-phase5.sh"):
            sh = REPO_ROOT / "scripts" / name
            res = subprocess.run(["bash", "-n", str(sh)], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, f"Syntax error in {sh}: {res.stderr}")


if __name__ == "__main__":
    unittest.main()
