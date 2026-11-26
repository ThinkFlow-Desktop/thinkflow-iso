#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Focused tests for the local-only desktop widgets."""

import importlib.util
import pathlib
import tempfile
import unittest
from datetime import date
from importlib.machinery import SourceFileLoader
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]


def load_module(name: str, relative_path: str):
    loader = SourceFileLoader(name, str(ROOT / relative_path))
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


stats = load_module("flowmint_desktop_stats", "desktop/conky/stats.py")
agenda = load_module("flowmint_desktop_agenda", "desktop/conky/agenda.py")
media = load_module("flowmint_desktop_media", "desktop/conky/media.py")
installer = load_module("flowmint_desktop_install", "desktop/flowmint-install")
eco = load_module("flowmint_desktop_eco", "desktop/flowmint-eco")


class TestDesktopLook(unittest.TestCase):
    def test_cpu_and_disk_deltas(self):
        self.assertEqual(stats.cpu_percent((80, 100), (130, 200)), 50.0)
        self.assertEqual(
            stats.disk_kib_per_second((100, 200, 10.0), (140, 260), 12.0),
            (10.0, 15.0),
        )

    def test_invalid_cached_state_is_ignored(self):
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "state.json"
            path.write_text("[]", encoding="utf-8")
            self.assertEqual(stats._read_state(path), {})

    def test_agenda_highlights_today_and_dims_weekend(self):
        rows = agenda.agenda_lines(date(2026, 1, 2))
        self.assertEqual(len(rows), 14)
        self.assertEqual(rows[0], ("▸ JUM 02 JAN", "#E2231A"))
        self.assertEqual(rows[1], ("  SAB 03 JAN", "#8A8A8E"))

    def test_media_deduplicates_artist_and_truncates(self):
        self.assertEqual(media.format_track("Lagu A - Artis B", "Artis B"), "Lagu A - Artis B")
        self.assertEqual(media.format_track("Lagu A", "Artis B"), "Lagu A — Artis B")
        label = media.spaced_label(" A\n B   C D ", 5)
        self.assertEqual(label, "A B…")
        self.assertLessEqual(len(label), 5)
        self.assertNotIn("$", media.spaced_label("${exec echo unsafe}"))
        with self.assertRaises(ValueError):
            media.spaced_label("track", 0)

    def test_autostart_disable_preserves_entry_and_gvariant_list(self):
        source = b"[Desktop Entry]\nName=Old Conky\nExec=conky\n"
        self.assertIn(b"Hidden=true", installer._hidden_desktop_entry(source))
        self.assertEqual(eco._format_extensions(["one", "two"]), "['one', 'two']")
        self.assertIn("BlurCinnamon@klangman", eco.GPU_EXTENSION_UUIDS)
        self.assertIn("flowmint-corners@flowmint", eco.GPU_EXTENSION_UUIDS)

    def test_uninstaller_does_not_run_untrusted_saved_process_arguments(self):
        with mock.patch.object(installer.shutil, "which", return_value="/usr/bin/conky"):
            with mock.patch.object(installer, "_run") as run:
                installer._restore_legacy_conky(
                    {"legacy_processes": [{"argv": ["/bin/sh", "-c", "unsafe"]}]}
                )
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
