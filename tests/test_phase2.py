#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Basic verification tests for FlowMint Phase 2 (F3 Control Center + F4 Launchpad)."""

import json
import pathlib
import shutil
import subprocess
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


class TestPhase2(unittest.TestCase):
    def test_control_center_bundle(self):
        cc_dir = REPO_ROOT / "shell" / "control-center" / "flowmint-cc@flowmint"
        meta = json.loads((cc_dir / "metadata.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["uuid"], "flowmint-cc@flowmint")
        js = (cc_dir / "applet.js").read_text(encoding="utf-8")
        for token in ("FlowMintControlCenter", "/usr/bin/nmcli", "/usr/sbin/rfkill", "/usr/bin/pactl", "n_workspaces"):
            self.assertIn(token, js)
        css = (cc_dir / "stylesheet.css").read_text(encoding="utf-8")
        self.assertIn(".menu.fm-cc-shell", css)

    def test_launchpad_bundle(self):
        lp_dir = REPO_ROOT / "shell" / "launchpad" / "flowmint-launchpad@flowmint"
        meta = json.loads((lp_dir / "metadata.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["uuid"], "flowmint-launchpad@flowmint")
        schema = json.loads((lp_dir / "settings-schema.json").read_text(encoding="utf-8"))
        self.assertIn("launch-key", schema)
        js = (lp_dir / "applet.js").read_text(encoding="utf-8")
        for token in ("FlowMintLaunchpad", "fm-lp-backdrop", "Main.pushModal", "Main.popModal"):
            self.assertIn(token, js)

    def test_js_syntax(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        for js in (
            REPO_ROOT / "shell" / "control-center" / "flowmint-cc@flowmint" / "applet.js",
            REPO_ROOT / "shell" / "launchpad" / "flowmint-launchpad@flowmint" / "applet.js",
        ):
            res = subprocess.run(["node", "--check", str(js)], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, f"JS syntax error in {js}: {res.stderr}")

    def test_phase2_scripts_syntax(self):
        for name in ("install-phase2.sh", "rollback-phase2.sh"):
            sh = REPO_ROOT / "scripts" / name
            res = subprocess.run(["bash", "-n", str(sh)], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, f"Syntax error in {sh}: {res.stderr}")


if __name__ == "__main__":
    unittest.main()
