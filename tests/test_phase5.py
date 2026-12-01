#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Basic verification tests for FlowMint Phase 5 (F10 Store, F11 Drivers, F12 Update)."""

import importlib.util
import pathlib
import subprocess
import tempfile
import unittest
from unittest.mock import patch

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
        self.assertEqual(sources, {"apt", "flatpak", "wine", "apk", "portable"})
        self.assertIn("apt-get", st.build_install_command({"source": "apt", "package": "vlc"}))
        self.assertEqual(
            st.build_local_deb_install_command("/tmp/sample package.deb"),
            ["pkexec", "apt", "install", "-y", "/tmp/sample package.deb"],
        )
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
        self.assertIsNone(st.pick_github_linux_asset({
            "tag_name": "v1.2.0",
            "assets": [{"name": "app-amd64.deb", "browser_download_url": "http://example.com/app.deb"}],
        }))

        with tempfile.TemporaryDirectory() as tmp, patch.object(st.urllib.request, "urlopen") as urlopen:
            self.assertIsNone(st.download_cached_asset("http://example.com/icon.png", pathlib.Path(tmp) / "icon.png"))
            urlopen.assert_not_called()

        # Official badge, user count, AppStream parser, progress parser, update cmd, & local icon
        self.assertEqual(st.is_item_official({"source": "flatpak", "package": "com.obsproject.Studio"}, {"verified": True, "verified_label": "Terverifikasi resmi (obsproject.com)"})[0], True)
        self.assertEqual(st.is_item_official({"source": "apt", "official": True, "developer": "Mozilla"}), (True, "Resmi dari Mozilla"))
        self.assertEqual(st.is_item_official({"source": "github", "package": "obsproject/obs-studio", "owner_type": "Organization"})[0], True)
        self.assertEqual(st.is_item_official({"source": "wine", "official": False}), (False, ""))

        self.assertEqual(st.format_user_count(14_200_000), "14,2 jt")
        self.assertEqual(st.format_user_count(14_000_000), "14 jt")
        self.assertEqual(st.format_user_count(12_500), "12,5 rb")
        self.assertEqual(st.format_user_count(420), "420")
        self.assertEqual(st.format_user_count(None), "—")

        parsed_as = st.parse_flathub_appstream_json({
            "summary": "Live stream",
            "description": "<p>Halo <b>OBS</b></p><ul><li>Fitur 1</li></ul>",
            "developer_name": "OBS Project",
            "project_license": "GPL-2.0-or-later",
            "urls": {"homepage": "https://obsproject.com"},
            "releases": [{"version": "33.0.3"}],
            "metadata": {"flathub::verification::verified": "true", "flathub::verification::website": "obsproject.com"},
            "screenshots": [{"caption": "Utama", "sizes": [{"width": "624", "src": "https://ex/t.png"}, {"width": "1000", "src": "https://ex/f.png"}]}],
        })
        self.assertTrue(parsed_as["verified"])
        self.assertEqual(parsed_as["version"], "33.0.3")
        self.assertIn("• Fitur 1", parsed_as["about"])
        self.assertEqual(parsed_as["screenshots"][0]["thumb"], "https://ex/t.png")

        stats = st.parse_flathub_stats_json({"installs_total": 1234567, "installs_last_month": 50000})
        self.assertEqual(stats["installs_total"], 1234567)

        self.assertEqual(st.parse_progress_percent("Downloading 42%", "flatpak", 10), (42, "Mengunduh paket..."))
        self.assertEqual(st.parse_progress_percent("Unpacking obs (1.0) ...", "apt", 20), (65, "Mengekstrak paket..."))
        self.assertEqual(st.parse_progress_percent("Setting up obs ...", "apt", 65), (85, "Mengonfigurasi paket..."))
        self.assertEqual(st.parse_progress_percent("12%", "flatpak", 50)[0], 50)

        self.assertEqual(st.build_update_command({"source": "apt", "package": "firefox"}), ["pkexec", "apt-get", "install", "--only-upgrade", "-y", "firefox"])
        self.assertEqual(st.build_update_command({"source": "flatpak", "package": "com.obsproject.Studio"}), ["flatpak", "update", "-y", "com.obsproject.Studio"])

        with tempfile.TemporaryDirectory() as tmp:
            troot = pathlib.Path(tmp)
            ico_file = troot / "com.obsproject.Studio.png"
            ico_file.write_bytes(b"PNG")
            found = st.resolve_local_official_icon({"source": "apt", "flathub_id": "com.obsproject.Studio"}, icon_dirs=(troot,), cache_dir=troot)
            self.assertEqual(found, ico_file)

    def test_local_linux_app_import_and_archive_safety(self):
        import io
        import stat
        import tarfile
        import zipfile

        st = load_module("flowmint_store_local", REPO_ROOT / "apps/store/flowmint_store.py")
        self.assertEqual(
            st.local_file_path_from_uri("file:///tmp/Demo%20App.AppImage"),
            pathlib.Path("/tmp/Demo App.AppImage"),
        )
        with self.assertRaises(ValueError):
            st.local_file_path_from_uri("file://remote-host/tmp/app.AppImage")
        with self.assertRaises(ValueError):
            st.local_file_path_from_uri("https://example.com/app.AppImage")

        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            app_root = root / "apps"
            desktop_dir = root / "desktop"
            registry_path = root / "registry.json"

            appimage = root / "Demo.AppImage"
            appimage.write_bytes(b"\x7fELF" + b"\0" * 32)
            entry = st.install_local_linux_app(
                appimage, app_root=app_root, desktop_dir=desktop_dir, registry_path=registry_path,
            )
            self.assertTrue(pathlib.Path(entry["exec"]).is_file())
            self.assertTrue(pathlib.Path(entry["exec"]).stat().st_mode & 0o111)
            self.assertIn('Name=Demo', pathlib.Path(entry["desktop"]).read_text(encoding="utf-8"))
            self.assertEqual(st.load_local_registry(registry_path)["demo"]["source_file"], "Demo.AppImage")

            archive = root / "archive.tar.gz"
            with tarfile.open(archive, "w:gz") as tar:
                data = b"\x7fELF" + b"\0" * 32
                member = tarfile.TarInfo("bin/archive")
                member.mode = 0o755
                member.size = len(data)
                tar.addfile(member, io.BytesIO(data))
            extracted = st.extract_portable_archive(archive, root / "extracted")
            self.assertEqual(st._elf_executables(extracted), [extracted / "bin/archive"])
            archived_app = st.install_local_linux_app(
                archive, app_root=app_root, desktop_dir=desktop_dir, registry_path=registry_path,
            )
            self.assertTrue(pathlib.Path(archived_app["exec"]).is_file())

            malicious = root / "malicious.tar.gz"
            with tarfile.open(malicious, "w:gz") as tar:
                data = b"outside"
                member = tarfile.TarInfo("../outside")
                member.size = len(data)
                tar.addfile(member, io.BytesIO(data))
            with self.assertRaises(ValueError):
                st.extract_portable_archive(malicious, root / "rejected")
            self.assertFalse((root / "outside").exists())
            self.assertFalse((root / "rejected").exists())

            linked = root / "linked.zip"
            link = zipfile.ZipInfo("link")
            link.create_system = 3
            link.external_attr = (stat.S_IFLNK | 0o777) << 16
            with zipfile.ZipFile(linked, "w") as archive_file:
                archive_file.writestr(link, "../../outside")
            with self.assertRaises(ValueError):
                st.extract_portable_archive(linked, root / "rejected-link")
            self.assertFalse((root / "rejected-link").exists())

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

    def test_deb_packaging_and_sync_scripts(self):
        import tempfile

        for rel in ("packaging/build-debs.sh", "sync-repos.sh"):
            sh = REPO_ROOT / rel
            self.assertTrue(sh.is_file(), f"Missing {rel}")
            res = subprocess.run(["bash", "-n", str(sh)], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, f"Syntax error in {sh}: {res.stderr}")

        with tempfile.TemporaryDirectory() as tmp:
            res = subprocess.run(
                ["bash", str(REPO_ROOT / "packaging/build-debs.sh"), "thinkflow-suite-only", "1.0.0", tmp],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            deb = pathlib.Path(tmp) / "thinkflow-suite-only_1.0.0_all.deb"
            self.assertTrue(deb.is_file())
            info = subprocess.run(["dpkg-deb", "--info", str(deb)], capture_output=True, text=True, check=True).stdout
            self.assertIn("thinkflow-hud", info)
            self.assertNotIn("thinkflow-shell", info)

    def test_cross_distro_portability_fallbacks(self):
        import importlib.machinery
        import importlib.util
        import os
        from unittest.mock import patch

        loader = importlib.machinery.SourceFileLoader("flowmint_mode_port", str(REPO_ROOT / "scripts/flowmint-mode"))
        spec = importlib.util.spec_from_loader("flowmint_mode_port", loader)
        mode = importlib.util.module_from_spec(spec)
        loader.exec_module(mode)
        self.assertIn(mode.pick_gtk_theme(("__nonexistent_theme__",), "Adwaita-dark"), ("Adwaita-dark",))

        ll = load_module("flowmint_linux_port", REPO_ROOT / "apps/app-worlds/flowmint_linux_launcher.py")
        with patch.object(ll.shutil, "which", side_effect=lambda name: "/usr/bin/gnome-software" if name == "gnome-software" else None):
            self.assertEqual(ll.choose_deb_installer(pathlib.Path("/tmp/a.deb")), ["gnome-software", "/tmp/a.deb"])
            self.assertEqual(ll.choose_flatpak_installer(pathlib.Path("/tmp/a.flatpakref")), ["gnome-software", "/tmp/a.flatpakref"])

        stats = load_module("flowmint_stats_port", REPO_ROOT / "desktop/conky/stats.py")
        stats._DESKTOP_CACHE = None
        with patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "GNOME"}, clear=False):
            self.assertEqual(stats.read_desktop(), "GNOME")
        stats._DESKTOP_CACHE = None

    def test_hud_shell_separation_and_runtime_symlinks(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            for pkg in ("thinkflow-hud", "thinkflow-shell", "thinkflow-store", "thinkflow-runtime"):
                res = subprocess.run(
                    ["bash", str(REPO_ROOT / "packaging/build-debs.sh"), pkg, "1.0.0", tmp],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(res.returncode, 0, res.stderr)

            hud_contents = subprocess.run(["dpkg-deb", "-c", str(pathlib.Path(tmp) / "thinkflow-hud_1.0.0_all.deb")], capture_output=True, text=True, check=True).stdout
            self.assertNotIn("panel-applet", hud_contents)
            self.assertNotIn("lyrics/extension", hud_contents)

            shell_contents = subprocess.run(["dpkg-deb", "-c", str(pathlib.Path(tmp) / "thinkflow-shell_1.0.0_all.deb")], capture_output=True, text=True, check=True).stdout
            self.assertIn("cinnamon-applets", shell_contents)
            self.assertIn("cinnamon-extensions", shell_contents)

            store_info = subprocess.run(["dpkg-deb", "--info", str(pathlib.Path(tmp) / "thinkflow-store_1.0.0_all.deb")], capture_output=True, text=True, check=True).stdout
            self.assertIn("pkexec | policykit-1", store_info)

            rt_contents = subprocess.run(["dpkg-deb", "-c", str(pathlib.Path(tmp) / "thinkflow-runtime_1.0.0_all.deb")], capture_output=True, text=True, check=True).stdout
            self.assertIn("./usr/bin/thinkflow-wine", rt_contents)
            self.assertIn("./usr/bin/thinkflow-android", rt_contents)


if __name__ == "__main__":
    unittest.main()
