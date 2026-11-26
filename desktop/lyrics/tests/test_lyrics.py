#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline unit tests for FlowMint lyrics (synthetic data only, no network)."""

import json
import pathlib
import sys
import tempfile
import unittest

LYRICS_DIR = pathlib.Path(__file__).resolve().parents[1]
if str(LYRICS_DIR) not in sys.path:
    sys.path.insert(0, str(LYRICS_DIR))

import lrc  # noqa: E402
import lrclib  # noqa: E402
import title_rules  # noqa: E402
import flowmint_lyrics  # noqa: E402


class TestTitleRules(unittest.TestCase):
    def test_mv_channel_suffix(self):
        self.assertEqual(
            title_rules.clean_metadata("[MV] AYO SENYUMLAH - JKT48 — JKT48"),
            ("JKT48", "AYO SENYUMLAH"),
        )

    def test_pipe_color_coded_lyrics(self):
        self.assertEqual(
            title_rules.clean_metadata("JKT48 - GREEN FLASH | COLOR CODED LYRICS — HINAHINUNU"),
            ("JKT48", "GREEN FLASH"),
        )

    def test_official_video(self):
        self.assertEqual(
            title_rules.clean_metadata("Artis - Judul (Official Video)"),
            ("Artis", "Judul"),
        )

    def test_topic_channel_and_feat(self):
        self.assertEqual(
            title_rules.clean_metadata("Judul Lagu", "Artis feat. Tamu - Topic"),
            ("Artis feat. Tamu", "Judul Lagu"),
        )

    def test_title_without_artist(self):
        self.assertEqual(
            title_rules.clean_metadata("Judul Tanpa Artis"),
            ("", "Judul Tanpa Artis"),
        )


class TestLrcParserAndDuration(unittest.TestCase):
    def test_parse_and_seek(self):
        sample = "[00:05.00]Baris satu\n[00:10.50]\n[00:15.00]Baris dua\n"
        entries = lrc.parse_lrc(sample)
        self.assertEqual(lrc.active_line(entries, 2.0), ("note", "♪"))
        self.assertEqual(lrc.active_line(entries, 5.0), ("lyric", "Baris satu"))
        self.assertEqual(lrc.active_line(entries, 11.0), ("note", "♪"))
        self.assertEqual(lrc.active_line(entries, 16.0), ("lyric", "Baris dua"))
        # Seek backward
        self.assertEqual(lrc.active_line(entries, 6.0), ("lyric", "Baris satu"))
        # Offset +5s
        self.assertEqual(lrc.active_line(entries, 10.5, offset_s=5.0), ("lyric", "Baris dua"))

    def test_duration_tolerance(self):
        self.assertTrue(lrc.is_duration_match(200.0, 201.9, 2.0))
        self.assertFalse(lrc.is_duration_match(200.0, 202.1, 2.0))
        self.assertFalse(lrc.is_duration_match(None, 200.0, 2.0))


class TestLrclibAndCache(unittest.TestCase):
    def test_cache_prevents_repeat_network_and_rejects_plain_only(self):
        calls = []

        def fake_fetcher(url: str):
            calls.append(url)
            if "/api/get?" in url:
                return 200, {
                    "trackName": "Contoh",
                    "artistName": "Artis",
                    "duration": 180.5,
                    "syncedLyrics": "[00:01.00]Baris sintetis",
                    "instrumental": False,
                }
            return 404, None

        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = pathlib.Path(tmp)
            res1 = lrclib.fetch_lyrics("Artis", "Contoh", "", 180.0, cache_dir, fetcher=fake_fetcher)
            res2 = lrclib.fetch_lyrics("Artis", "Contoh", "", 180.0, cache_dir, fetcher=fake_fetcher)
            self.assertEqual(res1["kind"], "lyric")
            self.assertEqual(res2["synced_lyrics"], "[00:01.00]Baris sintetis")
            self.assertEqual(len(calls), 1)

            # Plain lyrics only must return not_found
            def plain_fetcher(_url: str):
                return 200, {"duration": 180, "plainLyrics": "tanpa timestamp", "syncedLyrics": ""}

            res_plain = lrclib.fetch_lyrics("Artis", "Polos", "", 180.0, cache_dir, fetcher=plain_fetcher)
            self.assertEqual(res_plain["kind"], "not_found")


class TestOffsetsAndConfig(unittest.TestCase):
    def test_offset_persistence_and_default_disabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            cfg = flowmint_lyrics.load_config(root / "missing.json")
            self.assertFalse(cfg["enabled"])
            self.assertEqual(cfg["side"], "right")

            off_file = root / "offsets.json"
            self.assertEqual(flowmint_lyrics.adjust_offset("Artis", "Lagu", 0.5, off_file), 0.5)
            self.assertEqual(flowmint_lyrics.adjust_offset("Artis", "Lagu", 0.5, off_file), 1.0)
            self.assertEqual(flowmint_lyrics.adjust_offset("Artis", "Lagu", -0.5, off_file), 0.5)
            loaded = flowmint_lyrics.load_offsets(off_file)
            self.assertEqual(loaded["artis|lagu"], 0.5)

    def test_metronome_period_estimation(self):
        # 120 BPM => 0.5s period
        onsets = [1.0, 1.5, 2.0, 2.5, 3.0]
        self.assertAlmostEqual(flowmint_lyrics._BeatDetector.estimate_period(onsets), 0.5, places=2)


if __name__ == "__main__":
    unittest.main()
