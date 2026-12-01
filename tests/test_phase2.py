#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Basic verification tests for FlowMint Phase 2 (F3 Control Center)."""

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

    def test_js_syntax(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        js = REPO_ROOT / "shell" / "control-center" / "flowmint-cc@flowmint" / "applet.js"
        res = subprocess.run(["node", "--check", str(js)], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, f"JS syntax error in {js}: {res.stderr}")

    def test_phase2_scripts_syntax(self):
        for name in ("install-phase2.sh", "rollback-phase2.sh"):
            sh = REPO_ROOT / "scripts" / name
            res = subprocess.run(["bash", "-n", str(sh)], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, f"Syntax error in {sh}: {res.stderr}")

    def test_menu_transition_state_machine(self):
        cjs = shutil.which("cjs")
        if not cjs:
            self.skipTest("cjs not installed")
        menu_dir = REPO_ROOT / "shell" / "start-menu" / "flowmint-menu@flowmint"
        script = f"""
        imports.searchPath.unshift({json.dumps(str(menu_dir))});
        const MT = imports.menuTransition;
        const m = new MT.MenuTransitionMachine();
        const s1 = m.requestOpen(true);
        const s2 = m.requestClose(true);
        if (m.finishOpen(s1) !== false) throw new Error("stale open should be ignored");
        if (m.finishClose(s2) !== true || m.state !== "closed") throw new Error("latest close failed");

        let callbacks = [];
        let anim = true;
        const actor = {{
            opacity: 255,
            translation_y: 0,
            set_size() {{}},
            remove_all_transitions() {{ callbacks = []; }},
            ease(opts) {{
                this._last = opts;
                callbacks.push(opts.onStopped);
            }}
        }};
        const menu = {{
            isOpen: false,
            animating: false,
            actor: actor,
            box: actor,
            open() {{ this.isOpen = true; }},
            close() {{ this.isOpen = false; }}
        }};
        const machine = MT.attachPopupTransition(menu, {{ shouldAnimate: () => anim }});
        menu.open();
        menu.close();
        menu.open();
        menu.close();
        menu.open();
        if (!menu.isOpen || machine.state !== "opening") throw new Error("spam open state wrong");
        for (const cb of callbacks.slice()) cb();
        if (machine.state !== "open" || actor.opacity !== 255 || actor.translation_y !== 0) {{
            throw new Error("final open callback state wrong");
        }}
        menu.toggle();
        if (machine.state !== "closing" || !menu.isOpen) {{
            throw new Error("toggle from open should enter closing state");
        }}
        actor.opacity = 128;
        menu.toggle();
        if (machine.state !== "opening" || actor.opacity !== 128) {{
            throw new Error("mid-close toggle should re-open without snapping opacity to 0");
        }}
        for (const cb of callbacks.slice()) cb();
        if (machine.state !== "open" || actor.opacity !== 255 || actor.translation_y !== 0) {{
            throw new Error("re-open after mid-close failed");
        }}
        anim = false;
        menu.close();
        if (menu.isOpen || machine.state !== "closed" || actor.opacity !== 255) {{
            throw new Error("reduced-motion instant close failed");
        }}

        let staleOpenCalls = 0;
        let currentOpenCalls = 0;
        const popupPrototype = {{
            open() {{ staleOpenCalls++; this.isOpen = true; }},
            close() {{ this.isOpen = false; }}
        }};
        const reloadedMenu = Object.create(popupPrototype);
        Object.assign(reloadedMenu, {{ isOpen: false, animating: false, actor, box: actor }});
        MT.attachPopupTransition(reloadedMenu, {{ shouldAnimate: () => false }});
        popupPrototype.open = function () {{ currentOpenCalls++; this.isOpen = true; }};
        reloadedMenu.open();
        if (staleOpenCalls !== 0 || currentOpenCalls !== 1 || !reloadedMenu.isOpen) {{
            throw new Error("popup must use the current prototype method after extension reload");
        }}
        print("OK");
        """
        res = subprocess.run([cjs, "-c", script], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, f"cjs test failed: {res.stderr}\n{res.stdout}")
        self.assertIn("OK", res.stdout)


if __name__ == "__main__":
    unittest.main()
