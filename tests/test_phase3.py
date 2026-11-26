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
        self.assertEqual(fm.human_size(1024), "1.0 KB")
        self.assertEqual(fm.human_size(512), "512 B")
        with tempfile.TemporaryDirectory() as tmp:
            p = pathlib.Path(tmp)
            (p / "alpha.txt").write_text("hello", encoding="utf-8")
            (p / ".secret").write_text("hidden", encoding="utf-8")
            (p / "sub").mkdir()
            visible = fm.list_directory_entries(p.as_uri(), show_hidden=False, tags_map={})
            self.assertEqual([e["name"] for e in visible], ["sub", "alpha.txt"])
            all_items = fm.list_directory_entries(p.as_uri(), show_hidden=True, tags_map={})
            self.assertEqual([e["name"] for e in all_items], ["sub", ".secret", "alpha.txt"])
            filtered = fm.list_directory_entries(p.as_uri(), show_hidden=False, query="alp", tags_map={})
            self.assertEqual([e["name"] for e in filtered], ["alpha.txt"])
            self.assertTrue(any(d["path"] == "/" for d in fm.list_drives()))
            self.assertIsNotNone(fm.get_git_summary(str(REPO_ROOT)))

    def test_phase3_scripts_syntax(self):
        for name in ("install-phase3.sh", "rollback-phase3.sh"):
            sh = REPO_ROOT / "scripts" / name
            res = subprocess.run(["bash", "-n", str(sh)], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, f"Syntax error in {sh}: {res.stderr}")


if __name__ == "__main__":
    unittest.main()
