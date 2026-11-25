#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Basic verification tests for FlowMint Phase 3 (F6 Task Manager, F7 Settings, F8 Files)."""

import importlib.util
import os
import pathlib
import subprocess
import tempfile
import unittest
from unittest import mock

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def load_module(name: str, path: pathlib.Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


class TestPhase3(unittest.TestCase):
    def test_task_manager_backend(self):
        tm = load_module("flowmint_taskmanager", REPO_ROOT / "apps/task-manager/flowmint_taskmanager.py")
        idle, total = tm.read_cpu_times()
        self.assertGreater(total, 0)
        self.assertGreaterEqual(idle, 0)

        mem = tm.read_memory_info()
        self.assertGreater(mem["mem_total_mib"], 0)
        self.assertTrue(0.0 <= mem["mem_pct"] <= 100.0)

        procs = tm.list_processes()
        self.assertGreater(len(procs), 0)
        self.assertIn(":", tm.read_uptime_text())
        self.assertIsInstance(tm.read_disk_sectors(), tuple)
        self.assertIsInstance(tm.read_net_bytes(), tuple)
        self.assertIsNotNone(tm.read_process_cpu_seconds(os.getpid()))

        history = {}
        self.assertEqual(tm.track_cpu_usage(history, 41, "demo", 2.0), 0.0)
        self.assertEqual(tm.track_cpu_usage(history, 41, "demo", 3.5), 1.5)
        self.assertEqual(tm.track_cpu_usage(history, 41, "demo", 1.0), 1.5)

        users = tm.aggregate_user_processes([
            (41, "demo", 2.0, 10.0, "S", "alice", "demo"),
            (42, "worker", 1.0, 20.0, "R", "alice", "worker"),
            (43, "other", 0.5, 5.0, "S", "bob", "other"),
        ])
        self.assertEqual(users[0], {"user": "alice", "processes": 2, "cpu": 3.0, "memory": 30.0})

        services = tm.parse_user_services(
            "demo.service loaded active running Demo background service\n"
            "idle.service loaded inactive dead Idle helper\n"
        )
        self.assertEqual(services[0], ("demo.service", "active", "running", "Demo background service"))
        completed = subprocess.CompletedProcess([], 0, stdout="", stderr="")
        with mock.patch.object(tm.subprocess, "run", return_value=completed) as run:
            tm.control_user_service("demo.service", "restart")
            self.assertEqual(run.call_args.args[0], ["systemctl", "--user", "restart", "demo.service"])
            with self.assertRaises(ValueError):
                tm.control_user_service("-bad.service", "start")
            run.assert_called_once()

    def test_settings_backend(self):
        st = load_module("flowmint_settings", REPO_ROOT / "apps/settings/flowmint_settings.py")
        info = st.collect_system_info()
        for key in ("os", "kernel", "cpu", "ram", "gpu", "session"):
            self.assertIn(key, info)
            self.assertTrue(info[key])

        # Pure parsers
        wifi = st.parse_wifi_list("*:Rumah:80:WPA2\n:Rumah:90:WPA2\n:Kafe\\:Lt2:55:--\n::10:WPA2")
        self.assertEqual([n["ssid"] for n in wifi], ["Rumah", "Kafe:Lt2"])
        self.assertTrue(wifi[0]["in_use"] and wifi[0]["secure"])
        self.assertFalse(wifi[1]["secure"])
        self.assertEqual(st.parse_pactl_volume("Volume: front-left: 42000 /  64% / -11.0 dB"), 64)

        # Autostart toggle writes a user override and never touches the system file
        with tempfile.TemporaryDirectory() as tmp:
            sysd, usrd = pathlib.Path(tmp) / "sys", pathlib.Path(tmp) / "usr"
            sysd.mkdir()
            (sysd / "demo.desktop").write_text("[Desktop Entry]\nName=Demo\nExec=demo\n", encoding="utf-8")
            items = st.list_autostart(usrd, sysd)
            self.assertEqual(items[0]["name"], "Demo")
            self.assertTrue(items[0]["enabled"])
            st.set_autostart_enabled(items[0], False, usrd)
            self.assertFalse(st.list_autostart(usrd, sysd)[0]["enabled"])
            self.assertNotIn("Hidden", (sysd / "demo.desktop").read_text(encoding="utf-8"))
            st.set_autostart_enabled(st.list_autostart(usrd, sysd)[0], True, usrd)
            self.assertTrue(st.list_autostart(usrd, sysd)[0]["enabled"])

    def test_settings_spec_matches_gsettings_schemas(self):
        """Every declarative row must point at a real key, and combo values must fit the key type."""
        gi = __import__("gi")
        from gi.repository import Gio

        st = load_module("flowmint_settings_spec", REPO_ROOT / "apps/settings/flowmint_settings.py")
        src = Gio.SettingsSchemaSource.get_default()
        checked = 0
        for _pid, (kind, _lbl, _desc, schema, key, extra) in st.spec_rows():
            sc = src.lookup(schema, True)
            if sc is None:
                continue  # schema not installed on this machine (e.g. CI without Cinnamon)
            self.assertTrue(sc.has_key(key), f"{schema}:{key} tidak ada")
            tstr = sc.get_key(key).get_value_type().dup_string()
            if kind == "switch":
                self.assertEqual(tstr, "b", f"{schema}:{key}")
            elif kind == "combo":
                rng = sc.get_key(key).get_range().unpack()
                for _l, v in extra:
                    self.assertEqual(tstr == "s", isinstance(v, str), f"{schema}:{key}={v}")
                    if rng[0] == "enum":
                        self.assertIn(v, rng[1], f"{schema}:{key}={v}")
            else:
                self.assertIn(tstr, ("d", "i", "u"), f"{schema}:{key}")
            checked += 1
        self.assertGreater(checked, 0) if src.lookup("org.cinnamon.desktop.interface", True) else None
        del gi

    def test_files_backend(self):
        fm = load_module("flowmint_files", REPO_ROOT / "apps/files/flowmint_files.py")
        import gi

        gi.require_version("Gio", "2.0")
        from gi.repository import Gio

        shortcuts = [name for name, _, _ in fm.get_shortcuts()]
        for required in ("Home", "Documents", "Downloads", "Pictures"):
            self.assertIn(required, shortcuts)

        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "dir_a").mkdir()
            (root / "file_b.txt").write_text("hello", encoding="utf-8")
            (root / ".hidden").write_text("secret", encoding="utf-8")

            visible = fm.list_directory(root, show_hidden=False)
            self.assertEqual([x["name"] for x in visible], ["dir_a", "file_b.txt"])

            all_items = fm.list_directory(root, show_hidden=True)
            self.assertEqual(len(all_items), 3)

            gio_items = fm.list_directory(Gio.File.new_for_path(str(root)), show_hidden=False)
            self.assertEqual([x["name"] for x in gio_items], ["dir_a", "file_b.txt"])
            remote = fm._location_from_input("smb://example.invalid/share")
            self.assertEqual(remote.get_uri().rstrip("/"), "smb://example.invalid/share")

            # Full Windows 11 Explorer file operations
            sub = fm.create_folder(root, "Sub")
            doc = fm.create_text_file(root, "note.txt")
            self.assertTrue(sub.is_dir() and doc.is_file())

            renamed = fm.rename_item(doc, "renamed.txt")
            self.assertTrue(renamed.is_file())

            copied = fm.copy_items([renamed], sub)
            self.assertTrue((sub / "renamed.txt").is_file())
            self.assertEqual(len(copied), 1)

            zfile = fm.compress_to_zip([renamed], root, "pack.zip")
            self.assertTrue(zfile.is_file())
            extracted = fm.extract_archive(zfile, sub)
            self.assertTrue((extracted / "renamed.txt").is_file())

            moved = fm.move_items([zfile], sub)
            self.assertEqual(len(moved), 1)
            self.assertFalse(zfile.exists())

            # Config persistence & colored SVG generators
            cfg_file = root / "files.json"
            cfg = fm.load_config(cfg_file)
            self.assertTrue(cfg["show_thumbnails"])
            cfg["folder_color"] = "Merah FlowMint"
            fm.save_config(cfg, cfg_file)
            self.assertEqual(fm.load_config(cfg_file)["folder_color"], "Merah FlowMint")
            self.assertIn(b"<svg", fm.render_folder_svg("#F5B731", "#D99416"))
            self.assertIn(b"<svg", fm.render_sidebar_icon_svg("Downloads", "#34D399"))
            self.assertIn("hello", fm.read_document_preview(root / "file_b.txt"))
            self.assertIn(b"<svg", fm.render_document_thumb_svg(root / "file_b.txt", "hello world"))
            wav = fm.ensure_modal_sound_wav(cache_dir=root)
            self.assertTrue(wav.is_file() and wav.stat().st_size > 100)

            # Cross-app clipboard URI parsing, recursive tree stats, and Trash restore/empty
            encoded = fm.encode_gnome_clipboard("copy", [root / "file_b.txt"])
            parsed_uris = fm.parse_uri_list(encoded)
            self.assertEqual(len(parsed_uris), 1)
            self.assertEqual(parsed_uris[0].name, "file_b.txt")

            tb, fc, dc = fm.calculate_tree_stats(root)
            self.assertGreater(tb, 0)
            self.assertGreaterEqual(fc, 1)

            fake_trash = root / "Trash"
            (fake_trash / "files").mkdir(parents=True)
            (fake_trash / "info").mkdir(parents=True)
            tr_file = fake_trash / "files" / "lost.txt"
            tr_file.write_text("recover me", encoding="utf-8")
            (fake_trash / "info" / "lost.txt.trashinfo").write_text(
                f"[Trash Info]\nPath={root / 'restored_dir' / 'lost.txt'}\n", encoding="utf-8"
            )
            restored = fm.restore_from_trash(tr_file, trash_root=fake_trash)
            self.assertTrue(restored.is_file())
            self.assertEqual(restored.read_text(encoding="utf-8"), "recover me")

            protected = root / "keep.txt"
            protected.write_text("keep me", encoding="utf-8")
            with mock.patch.object(fm, "trash_item", return_value=False):
                moved, failed = fm.move_to_trash([protected])
            self.assertEqual(moved, [])
            self.assertEqual(failed, [protected])
            self.assertEqual(protected.read_text(encoding="utf-8"), "keep me")

            # Bookmarks, Open as Root command, and Recursive Search
            bm_file = root / "bookmarks"
            self.assertTrue(fm.add_bookmark(sub, label="Folder Uji", path=bm_file))
            self.assertFalse(fm.add_bookmark(sub, path=bm_file))
            bms = fm.load_bookmarks(bm_file)
            self.assertEqual(len(bms), 1)
            self.assertEqual(bms[0][0], "Folder Uji")
            self.assertTrue(fm.remove_bookmark(sub, path=bm_file))
            self.assertEqual(fm.load_bookmarks(bm_file), [])

            root_cmd = fm.build_open_as_root_cmd(sub)
            self.assertEqual(root_cmd[0], "pkexec")
            self.assertEqual(root_cmd[-1], str(sub.resolve()))

            nested_dir = sub / "deep"
            nested_dir.mkdir()
            (nested_dir / "target_rahasia.txt").write_text("ok", encoding="utf-8")
            rec = fm.search_recursive(root, "target_rahasia")
            self.assertEqual(len(rec), 1)
            self.assertIn("target_rahasia.txt", str(rec[0]["name"]))

            # Remaining Nemo parity helpers: duplicate, symlink, patterns, batch rename, archives, templates, undo
            dup = fm.duplicate_item(root / "file_b.txt")
            self.assertEqual(dup.name, "file_b (salinan).txt")
            self.assertEqual(dup.read_text(encoding="utf-8"), "hello")
            link = fm.make_symlink(root / "file_b.txt", root)
            self.assertTrue(link.is_symlink() and link.resolve() == (root / "file_b.txt").resolve())

            self.assertEqual(fm.select_by_pattern(["a.JPG", "b.png", "c.jpg"], "*.jpg"), [0, 2])
            self.assertEqual(fm.select_by_pattern(["alpha", "beta"], "bet"), [1])

            self.assertEqual(fm.batch_rename_plan(["a.txt", "b.txt"], "number", "Foto {n:03d}"), ["Foto 001.txt", "Foto 002.txt"])
            self.assertEqual(fm.batch_rename_plan(["x_old.md"], "replace", "old", "new"), ["x_new.md"])
            self.assertEqual(fm.batch_rename_plan(["x.md"], "suffix", "_v2"), ["x_v2.md"])
            bdir = root / "batch"
            bdir.mkdir()
            for n in ("1.txt", "2.txt"):
                (bdir / n).write_text(n, encoding="utf-8")
            pairs = fm.apply_batch_rename([bdir / "1.txt", bdir / "2.txt"], ["2.txt", "1.txt"])  # swap must work
            self.assertEqual(len(pairs), 2)
            self.assertEqual((bdir / "2.txt").read_text(encoding="utf-8"), "1.txt")
            with self.assertRaises(ValueError):
                fm.apply_batch_rename([bdir / "1.txt", bdir / "2.txt"], ["same.txt", "same.txt"])
            with self.assertRaises(FileExistsError):
                fm.apply_batch_rename([bdir / "1.txt"], ["file_b.txt".replace("file_b", "2")])

            tgz = fm.compress_archive([root / "file_b.txt"], root, "paket.tar.gz")
            self.assertEqual(tgz.name, "paket.tar.gz")
            self.assertEqual((fm.extract_archive(tgz, root) / "file_b.txt").read_text(encoding="utf-8"), "hello")
            self.assertTrue(fm.compress_archive([root / "file_b.txt"], root, "paket.zip").name.endswith(".zip"))

            tpl_dir = root / "Templates"
            tpl_dir.mkdir()
            (tpl_dir / "Surat.odt").write_text("tpl", encoding="utf-8")
            tpls = fm.list_templates(tpl_dir)
            self.assertEqual([t.name for t in tpls], ["Surat.odt"])
            self.assertEqual(fm.create_from_template(tpls[0], root).read_text(encoding="utf-8"), "tpl")

            fake_trash2 = root / "Trash2"
            (fake_trash2 / "files").mkdir(parents=True)
            (fake_trash2 / "info").mkdir()
            orig = root / "gone dir" / "doc.txt"
            (fake_trash2 / "files" / "doc.txt").write_text("x", encoding="utf-8")
            (fake_trash2 / "info" / "doc.txt.trashinfo").write_text(
                f"[Trash Info]\nPath={str(orig).replace(' ', '%20')}\n", encoding="utf-8"
            )
            self.assertEqual(fm.find_trash_entry(orig, trash_root=fake_trash2), fake_trash2 / "files" / "doc.txt")
            self.assertIsNone(fm.find_trash_entry(root / "nope.txt", trash_root=fake_trash2))

            log: list[str] = []
            st = fm.UndoStack()
            st.push("a", lambda: log.append("undo-a"), lambda: log.append("redo-a"))
            st.push("b", lambda: log.append("undo-b"))  # not redoable
            self.assertEqual(st.undo(), "b")
            self.assertIsNone(st.redo())
            self.assertEqual(st.undo(), "a")
            self.assertEqual(st.redo(), "a")
            self.assertEqual(log, ["undo-b", "undo-a", "redo-a"])

            # Pinned folders & drive usage helper
            pinned = fm.get_pinned_folders({"pinned_folders": [str(sub)]})
            self.assertEqual(len(pinned), 1)
            self.assertEqual(pinned[0][2], sub)
            tot, used, free, frac = fm.get_drive_usage(root)
            self.assertGreater(tot, 0)
            self.assertTrue(0.0 <= frac <= 1.0)

            retry = fm.UndoStack()
            fail = {"undo": True, "redo": True}

            def flaky_undo():
                if fail["undo"]:
                    raise OSError("trash failed")

            def flaky_redo():
                if fail["redo"]:
                    raise OSError("trash failed")

            retry.push("retry", flaky_undo, flaky_redo)
            with self.assertRaises(OSError):
                retry.undo()
            fail["undo"] = False
            self.assertEqual(retry.undo(), "retry")
            with self.assertRaises(OSError):
                retry.redo()
            fail["redo"] = False
            self.assertEqual(retry.redo(), "retry")

    def test_phase3_scripts_syntax(self):
        for name in ("install-phase3.sh", "rollback-phase3.sh"):
            sh = REPO_ROOT / "scripts" / name
            res = subprocess.run(["bash", "-n", str(sh)], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, f"Syntax error in {sh}: {res.stderr}")


if __name__ == "__main__":
    unittest.main()
