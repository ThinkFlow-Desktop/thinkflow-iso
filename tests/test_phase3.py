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

        tree_rows = tm.build_process_tree_rows([
            {"pid": 10, "ppid": 1, "name": "parent", "cpu": 1.0, "rss_mib": 10.0, "stat": "S", "nice": 0, "user": "u", "args": "parent"},
            {"pid": 20, "ppid": 10, "name": "child", "cpu": 0.5, "rss_mib": 5.0, "stat": "S", "nice": 0, "user": "u", "args": "child"},
        ])
        self.assertEqual([r[1] for r in tree_rows], ["parent", "├─ child"])

        ports = tm.parse_ss_ports('Netid State Recv-Q Send-Q Local Address:Port Peer Address:Port Process\ntcp LISTEN 0 128 127.0.0.1:8080 0.0.0.0:* users:(("python3",pid=1234,fd=3))')
        self.assertEqual(ports, [("tcp", "127.0.0.1:8080", 1234, "python3")])

        decs = tm.evaluate_policies(
            [{"pid": 99, "name": "chrome", "args": "chrome", "nice": 0}],
            [{"enabled": True, "pattern": "chrome", "nice": 10, "affinity": "0,1"}],
            dry_run=True,
        )
        self.assertEqual(decs, [{"pid": 99, "name": "chrome", "mode": "dry-run", "action": "nice=10, cores=0,1"}])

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
        self.assertEqual(fm.compute_grid_target_index(4, 10, 5, "Right"), 5)
        self.assertEqual(fm.compute_grid_target_index(5, 10, 5, "Left"), 4)
        self.assertEqual(fm.compute_grid_target_index(2, 10, 5, "Down"), 7)
        self.assertEqual(fm.compute_grid_target_index(7, 10, 5, "Up"), 2)
        self.assertEqual(fm.compute_grid_target_index(4, 7, 5, "Down"), 6)
        self.assertEqual(fm.compute_grid_target_index(3, 10, 5, "Home"), 0)
        self.assertEqual(fm.compute_grid_target_index(3, 10, 5, "End"), 9)
        self.assertEqual(fm.compute_linear_range(2, 7, 10), (2, 7))
        self.assertEqual(fm.compute_linear_range(7, 2, 10), (2, 7))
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

            # 1. Recursive folder copy/move + conflict policies + delete_recursive
            from gi.repository import Gio
            import zipfile

            src_dir = p / "sub"
            (src_dir / "nested").mkdir()
            (src_dir / "nested" / "data.txt").write_text("v1", encoding="utf-8")

            dst_copy = p / "sub_copy"
            fm.copy_or_move_recursive(Gio.File.new_for_path(str(src_dir)), Gio.File.new_for_path(str(dst_copy)), move=False)
            self.assertEqual((dst_copy / "nested" / "data.txt").read_text(encoding="utf-8"), "v1")
            self.assertTrue((src_dir / "nested" / "data.txt").exists())

            # Conflict: rename
            (p / "alpha_dst.txt").write_text("old", encoding="utf-8")
            fm.copy_or_move_recursive(
                Gio.File.new_for_path(str(p / "alpha.txt")),
                Gio.File.new_for_path(str(p / "alpha_dst.txt")),
                conflict_resolver=lambda _s, _d: "rename",
            )
            self.assertEqual((p / "alpha_dst.txt").read_text(encoding="utf-8"), "old")
            self.assertTrue(any(x.name.startswith("alpha_dst (salinan") for x in p.iterdir()))

            # Conflict: skip
            (p / "alpha_skip.txt").write_text("keep", encoding="utf-8")
            fm.copy_or_move_recursive(
                Gio.File.new_for_path(str(p / "alpha.txt")),
                Gio.File.new_for_path(str(p / "alpha_skip.txt")),
                conflict_resolver=lambda _s, _d: "skip",
            )
            self.assertEqual((p / "alpha_skip.txt").read_text(encoding="utf-8"), "keep")

            # Conflict: overwrite
            fm.copy_or_move_recursive(
                Gio.File.new_for_path(str(p / "alpha.txt")),
                Gio.File.new_for_path(str(p / "alpha_skip.txt")),
                conflict_resolver=lambda _s, _d: "overwrite",
            )
            self.assertEqual((p / "alpha_skip.txt").read_text(encoding="utf-8"), "hello")

            # Recursive move + delete_recursive
            dst_move = p / "sub_moved"
            fm.copy_or_move_recursive(Gio.File.new_for_path(str(dst_copy)), Gio.File.new_for_path(str(dst_move)), move=True)
            self.assertFalse(dst_copy.exists())
            self.assertTrue((dst_move / "nested" / "data.txt").exists())
            fm.delete_recursive(Gio.File.new_for_path(str(dst_move)))
            self.assertFalse(dst_move.exists())

            # 2. Compress to ZIP + Extract + Path Traversal Guard
            zip_out = p / "bundle.zip"
            fm.compress_to_zip([str(src_dir), str(p / "alpha.txt")], str(zip_out))
            self.assertTrue(zip_out.exists())
            ext_dir = p / "extracted"
            fm.extract_archive(str(zip_out), str(ext_dir))
            self.assertEqual((ext_dir / "alpha.txt").read_text(encoding="utf-8"), "hello")
            self.assertEqual((ext_dir / "sub" / "nested" / "data.txt").read_text(encoding="utf-8"), "v1")

            bad_zip = p / "evil.zip"
            with zipfile.ZipFile(bad_zip, "w") as zf:
                zf.writestr("../escape.txt", "nope")
            with self.assertRaises(ValueError):
                fm.extract_archive(str(bad_zip), str(ext_dir))

            # 3. Thumbnail generator safety on non-media
            self.assertIsNone(fm.generate_xdg_thumbnail({"path": str(p / "alpha.txt"), "mime": "text/plain", "uri": (p / "alpha.txt").as_uri()}))

            # 4. Sort, recursive search, folder stats, prefs
            (p / "sub" / "deep_match.txt").write_text("deep", encoding="utf-8")
            rec_hits = fm.list_directory_entries(p.as_uri(), query="deep_match", recursive=True, tags_map={})
            self.assertEqual([e["name"] for e in rec_hits], ["deep_match.txt"])
            non_rec_hits = fm.list_directory_entries(p.as_uri(), query="deep_match", recursive=False, tags_map={})
            self.assertEqual(non_rec_hits, [])

            total_b, item_cnt = fm.compute_folder_stats(str(p / "sub"))
            self.assertGreaterEqual(total_b, 6)
            self.assertGreaterEqual(item_cnt, 3)

            pref_file = p / "prefs.json"
            prefs = fm.load_prefs(pref_file)
            prefs["zoom_idx"] = 4
            prefs["sort_by"] = "size"
            fm.save_prefs(prefs, pref_file)
            self.assertEqual(fm.load_prefs(pref_file)["zoom_idx"], 4)
            self.assertEqual(fm.load_prefs(pref_file)["sort_by"], "size")

            # 5. Bulk rename helper
            renamed = fm.compute_bulk_rename_names(
                ["foto a.jpg", "foto b.jpg"],
                find_txt="foto ",
                replace_txt="liburan_",
                prefix="2026_",
                suffix="_hd",
                numbering=True,
            )
            self.assertEqual(renamed, ["2026_liburan_a_hd_01.jpg", "2026_liburan_b_hd_02.jpg"])

    def test_power_management_backend(self):
        pm = load_module("flowmint_power", REPO_ROOT / "apps/power/flowmint_power.py")
        self.assertEqual(pm.allowed_profiles_for_power_source(True), ("full", "balance", "super_eco"))
        self.assertEqual(pm.allowed_profiles_for_power_source(False), ("balance", "super_eco"))
        self.assertEqual(pm.auto_profile_for_power_source(True), "full")
        self.assertEqual(pm.auto_profile_for_power_source(False), "super_eco")

        with self.assertRaises(ValueError):
            pm.build_power_profile_commands("full", on_ac=False)
        full_cmds = pm.build_power_profile_commands("full", on_ac=True)
        self.assertEqual(full_cmds["tlp_cmd"], ["pkexec", "tlp", "ac"])
        self.assertEqual(full_cmds["eco_cmd"], ["flowmint-eco", "off"])
        eco_cmds = pm.build_power_profile_commands("super_eco", on_ac=False)
        self.assertEqual(eco_cmds["tlp_cmd"], ["pkexec", "tlp", "bat"])
        self.assertEqual(eco_cmds["eco_cmd"], ["flowmint-eco", "on"])

        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            ac_dir = root / "AC"
            bat_dir = root / "BAT0"
            ac_dir.mkdir()
            bat_dir.mkdir()

            (ac_dir / "uevent").write_text("POWER_SUPPLY_NAME=AC\nPOWER_SUPPLY_TYPE=Mains\nPOWER_SUPPLY_ONLINE=0\n", encoding="utf-8")
            (bat_dir / "uevent").write_text(
                "POWER_SUPPLY_NAME=BAT0\n"
                "POWER_SUPPLY_TYPE=Battery\n"
                "POWER_SUPPLY_STATUS=Discharging\n"
                "POWER_SUPPLY_VOLTAGE_NOW=11404000\n"
                "POWER_SUPPLY_VOLTAGE_MIN_DESIGN=10800000\n"
                "POWER_SUPPLY_POWER_NOW=15000000\n"
                "POWER_SUPPLY_ENERGY_FULL_DESIGN=47520000\n"
                "POWER_SUPPLY_ENERGY_FULL=38000000\n"
                "POWER_SUPPLY_ENERGY_NOW=19000000\n"
                "POWER_SUPPLY_CAPACITY=50\n"
                "POWER_SUPPLY_CYCLE_COUNT=0\n"
                "POWER_SUPPLY_MANUFACTURER=SANYO\n"
                "POWER_SUPPLY_MODEL_NAME=45N1159\n",
                encoding="utf-8",
            )
            tel_bat = pm.read_power_telemetry(root)
            self.assertFalse(tel_bat["on_ac"])
            self.assertEqual(tel_bat["capacity_pct"], 50)
            self.assertEqual(tel_bat["power_out_w"], 15.0)
            self.assertEqual(tel_bat["power_in_w"], 0.0)
            self.assertEqual(tel_bat["cycle_text"], "Tidak tersedia")
            self.assertFalse(tel_bat["charge_thresholds"]["supported"])
            eta_txt, _ = pm.format_eta_text(tel_bat["eta_hours"], tel_bat["status"], on_ac=False, capacity_pct=50)
            self.assertIn("sisa", eta_txt)

            # Charge-only fallback must multiply by voltage_min_design (NOT voltage_now)
            (bat_dir / "uevent").write_text(
                "POWER_SUPPLY_NAME=BAT0\n"
                "POWER_SUPPLY_TYPE=Battery\n"
                "POWER_SUPPLY_STATUS=Charging\n"
                "POWER_SUPPLY_VOLTAGE_NOW=12600000\n"
                "POWER_SUPPLY_VOLTAGE_MIN_DESIGN=10800000\n"
                "POWER_SUPPLY_CHARGE_FULL_DESIGN=4400000\n"
                "POWER_SUPPLY_CHARGE_FULL=2200000\n"
                "POWER_SUPPLY_CHARGE_NOW=2200000\n"
                "POWER_SUPPLY_CAPACITY=100\n",
                encoding="utf-8",
            )
            (ac_dir / "uevent").write_text("POWER_SUPPLY_NAME=AC\nPOWER_SUPPLY_TYPE=Mains\nPOWER_SUPPLY_ONLINE=1\n", encoding="utf-8")
            (bat_dir / "charge_control_start_threshold").write_text("40\n", encoding="utf-8")
            (bat_dir / "charge_control_end_threshold").write_text("80\n", encoding="utf-8")
            tel_chg = pm.read_power_telemetry(root)
            self.assertEqual(tel_chg["health_pct"], 50.0)
            self.assertAlmostEqual(tel_chg["energy_full_wh"], 2.2 * 10.8, places=2)
            self.assertTrue(tel_chg["is_full"])
            self.assertEqual(tel_chg["status_label"], "Penuh · tersambung AC")
            self.assertEqual(tel_chg["charge_thresholds"], {"supported": True, "start": 40, "stop": 80})
            self.assertEqual(pm.format_eta_text(None, "Charging", on_ac=True, capacity_pct=100)[0], "Penuh")

            agg = pm.aggregate_power_processes(
                20.0,
                raw_rows=[(1, "brave", 30.0, 200.0), (2, "brave", 10.0, 100.0), (3, "python3", 10.0, 50.0)],
            )
            self.assertEqual(agg[0]["label"], "Brave (2)")
            self.assertEqual(agg[0]["cpu"], 40.0)
            self.assertEqual(agg[0]["est_w"], 16.0)

            desc = pm.describe_profile_effects("super_eco", False, {"gov_bat": "powersave", "boost_bat": "0", "max_perf_bat": "55", "gov_ac": "powersave", "boost_ac": "0", "max_perf_ac": "75", "lyrics_enabled": True, "viz_installed": True})
            self.assertIn("Visualizer", desc)
            self.assertNotIn("Viz", desc)

    def test_phase3_scripts_syntax(self):
        for name in ("install-phase3.sh", "rollback-phase3.sh"):
            sh = REPO_ROOT / "scripts" / name
            res = subprocess.run(["bash", "-n", str(sh)], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, f"Syntax error in {sh}: {res.stderr}")

    def test_settings_portability_fallbacks(self):
        st = load_module("flowmint_settings", REPO_ROOT / "apps/settings/flowmint_settings.py")
        cmd = st.resolve_first_command([["definitely-missing-bin-xyz"], ["python3", "-V"]])
        self.assertEqual(cmd, ["python3", "-V"])
        self.assertIsNone(st.resolve_first_command([["definitely-missing-bin-xyz"]]))

        class _FakeSchema:
            def has_key(self, key):
                return key == "enable-animations"

        class _FakeSource:
            def lookup(self, name, _recursive):
                return _FakeSchema() if name == "org.gnome.desktop.interface" else None

        self.assertEqual(
            st.resolve_gsettings_schema("org.cinnamon.desktop.interface", "enable-animations", _FakeSource()),
            ("org.gnome.desktop.interface", "enable-animations"),
        )


if __name__ == "__main__":
    unittest.main()
