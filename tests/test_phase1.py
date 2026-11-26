#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Basic verification tests for FlowMint Phase 1 (F1, F5) + F2 Start Menu."""

import json
import importlib.util
import pathlib
import subprocess
import unittest
from importlib.machinery import SourceFileLoader
from unittest import mock

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


class TestPhase1(unittest.TestCase):
    def test_spdx_headers_present(self):
        exts = {".py", ".sh", ".css", ".js", ".desktop", ".svg"}
        checked = 0
        for path in REPO_ROOT.rglob("*"):
            if ".git" in path.parts or not path.is_file():
                continue
            if path.suffix in exts or path.name == "flowmint-mode":
                head = path.read_text(encoding="utf-8")[:200]
                self.assertIn(
                    "SPDX-License-Identifier: GPL-3.0-or-later",
                    head,
                    f"Missing SPDX header in {path}",
                )
                checked += 1
        self.assertGreaterEqual(checked, 13)

    def test_theme_css_selectors(self):
        for variant in ("FlowMint-Dark", "FlowMint-Light"):
            css = (
                REPO_ROOT / "shell" / "theme-glass" / variant / "cinnamon" / "cinnamon.css"
            ).read_text(encoding="utf-8")
            self.assertNotIn(
                "%",
                css,
                f"{variant} cinnamon.css must not use '%' lengths (unsupported by Cinnamon St)",
            )
            self.assertNotIn(
                "background-position: center",
                css,
                f"{variant} cinnamon.css must use numeric '0px 0px' instead of 'center' for St",
            )
            for token in (".panel-top", ".panel-bottom", ".popup-menu-boxpointer", "#notification"):
                self.assertIn(token, css, f"{token} missing in {variant}")

    def test_lockscreen_css_is_clean_without_heavy_borders(self):
        css = (REPO_ROOT / "shell" / "lockscreen" / "lockscreen.css").read_text(encoding="utf-8")
        for token in (".csstage .clock", ".csstage .unlockbox", ".csstage .framedimage", ".csstage .passwordentry"):
            self.assertIn(token, css)
        self.assertIn("border: none;", css)
        self.assertNotIn("border-top: 3px solid", css)

    def test_start_menu_applet_bundle(self):
        applet_dir = REPO_ROOT / "shell" / "start-menu" / "flowmint-menu@flowmint"
        meta = json.loads((applet_dir / "metadata.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["uuid"], "flowmint-menu@flowmint")
        schema = json.loads((applet_dir / "settings-schema.json").read_text(encoding="utf-8"))
        self.assertIn("overlay-key", schema)
        js = (applet_dir / "applet.js").read_text(encoding="utf-8")
        for token in ("FlowMintMenuApplet", "fm-sidebar", "fm-power-shutdown", "fm-search-entry"):
            self.assertIn(token, js)

    def test_shell_scripts_syntax(self):
        for sh in REPO_ROOT.rglob("*.sh"):
            res = subprocess.run(["bash", "-n", str(sh)], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, f"Syntax error in {sh}: {res.stderr}")

    def test_flowmint_mode_dry_run(self):
        cli = REPO_ROOT / "scripts" / "flowmint-mode"
        for action, expected in [
            ("dark", "FlowMint-Dark"),
            ("light", "FlowMint-Light"),
            ("saver-on", "desktop-effects false"),
            ("saver-off", "desktop-effects true"),
        ]:
            res = subprocess.run(
                ["python3", str(cli), action, "--dry-run"],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn(expected, res.stdout)

    def test_saver_mode_delegates_to_flowmint_eco_when_installed(self):
        source = REPO_ROOT / "scripts" / "flowmint-mode"
        loader = SourceFileLoader("flowmint_mode_test", str(source))
        spec = importlib.util.spec_from_loader("flowmint_mode_test", loader)
        self.assertIsNotNone(spec)
        module = importlib.util.module_from_spec(spec)
        self.assertIsNotNone(spec.loader)
        spec.loader.exec_module(module)
        with mock.patch.object(module, "ECO_BIN", source), mock.patch.object(
            module.subprocess, "run"
        ) as run:
            module.set_saver_mode(True)
        run.assert_called_once_with([str(source), "on"], check=True)

    def test_layout_and_lockscreen_dry_run(self):
        layout = subprocess.run(
            ["bash", str(REPO_ROOT / "shell" / "layout" / "apply-layout.sh"), "--dry-run"],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("1:30", layout.stdout)
        self.assertIn("2:26", layout.stdout)

        lock = subprocess.run(
            ["bash", str(REPO_ROOT / "shell" / "lockscreen" / "apply-lockscreen.sh"), "--dry-run"],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("show-clock true", lock.stdout)
        self.assertIn("flowmint-lockscreen.css", lock.stdout)

    def test_extensions_and_phase1_installer_integration(self):
        for ext_rel in (
            "shell/rounded-corners/flowmint-corners@flowmint",
            "shell/notifications/flowmint-notif@flowmint",
            "desktop/lyrics/extension",
        ):
            ext_dir = REPO_ROOT / ext_rel
            meta = json.loads((ext_dir / "metadata.json").read_text(encoding="utf-8"))
            self.assertIn("uuid", meta)
            self.assertTrue(meta.get("url"), f"Missing non-empty url in {ext_rel}/metadata.json")
            self.assertTrue((ext_dir / "extension.js").is_file())

        notif_js = (
            REPO_ROOT / "shell/notifications/flowmint-notif@flowmint/extension.js"
        ).read_text(encoding="utf-8")
        self.assertIn("_bannerBox.add_actor", notif_js)
        self.assertIn("_forceDismissCurrent", notif_js)
        self.assertIn("_scheduleHardDismiss", notif_js)
        self.assertNotIn("actor.add_child", notif_js)

        corners_js = (
            REPO_ROOT / "shell/rounded-corners/flowmint-corners@flowmint/extension.js"
        ).read_text(encoding="utf-8")
        self.assertIn("_untrackActor(actor, true)", corners_js)
        self.assertNotIn("remove_effect_by_name", corners_js)

        install_sh = (REPO_ROOT / "scripts/install-phase1.sh").read_text(encoding="utf-8")
        rollback_sh = (REPO_ROOT / "scripts/rollback-phase1.sh").read_text(encoding="utf-8")
        for item in (
            "flowmint-corners@flowmint",
            "flowmint-notif@flowmint",
            "flowmint-lyrics@flowmint",
            "flowmint-viz",
            "build-sound-theme.py",
            "build-cursor-theme.py",
            "build-light-icons.py",
            "build_icons.py",
            "flowsuite.menu",
            "flowsuite.directory",
        ):
            self.assertIn(item, install_sh, f"{item} missing from install-phase1.sh")
        for item in (
            "flowmint-corners@flowmint",
            "flowmint-notif@flowmint",
            "flowmint-lyrics@flowmint",
            "flowmint-viz",
            "sounds/FlowMint",
            "icons/FlowMint-Light",
            "icons/FlowMint-Cursors",
            "flowsuite.menu",
        ):
            self.assertIn(item, rollback_sh, f"{item} missing from rollback-phase1.sh")


if __name__ == "__main__":
    unittest.main()
