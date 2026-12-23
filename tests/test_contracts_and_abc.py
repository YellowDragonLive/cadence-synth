from __future__ import annotations

import unittest
from pathlib import Path

from ace_music_sandbox.abc_score import (
    generate_reference_abc,
    parse_abc_metadata,
    shift_abc_octave,
    transpose_abc,
)
from ace_music_sandbox.contracts import (
    REPO_ROOT,
    ResponsibilityRejectedError,
    SongGenRequest,
    enforce_responsibility_boundaries,
)
from ace_music_sandbox.prompt_craft import build_song_plan


class ContractsAndAbcTest(unittest.TestCase):
    def test_responsibility_rejects_3d_and_video_and_window_lock(self) -> None:
        with self.assertRaises(ResponsibilityRejectedError) as ctx1:
            enforce_responsibility_boundaries(input_paths=["Miyabi.pmx"])
        self.assertIn("RESPONSIBILITY_REJECTED [ace-music -> vmd_studio_repo]", str(ctx1.exception))

        with self.assertRaises(ResponsibilityRejectedError) as ctx2:
            enforce_responsibility_boundaries(input_paths=["dance.mp4"])
        self.assertIn("gvhmr-vmd", str(ctx2.exception))

        with self.assertRaises(ResponsibilityRejectedError) as ctx3:
            enforce_responsibility_boundaries(lock_audio_window=True)
        self.assertIn("cadence-cut", str(ctx3.exception))

    def test_unsupported_language_and_char_limit_rejected(self) -> None:
        bad_lang = SongGenRequest(genre="lyrical", language="ur", lyrics="test")
        with self.assertRaises(ValueError):
            bad_lang.validate()

        too_long = SongGenRequest(genre="kpop", description="a" * 2100, lyrics="b" * 2100)
        with self.assertRaises(ValueError):
            too_long.validate()

    def test_8gb_safe_selects_q8_for_vocals_and_q4_for_instrumental(self) -> None:
        vocal_plan = build_song_plan(
            SongGenRequest(genre="kpop", lyrics="[Chorus]\nLet us dance", vram_profile="8gb_safe")
        )
        self.assertEqual(vocal_plan.gguf_quant, "Q8_0")
        self.assertTrue(vocal_plan.mem_saver)

        bgm_plan = build_song_plan(
            SongGenRequest(genre="stage_talk_bgm", instrumental=True, vram_profile="8gb_safe")
        )
        self.assertEqual(bgm_plan.gguf_quant, "Q4_0")
        self.assertTrue(bgm_plan.instrumental)

    def test_guofeng_opera_keyword_emits_advisory_warning(self) -> None:
        plan = build_song_plan(
            SongGenRequest(genre="guofeng", description="悲壮京剧戏腔独唱", lyrics="[Chorus]\n梨园叹断肠")
        )
        self.assertTrue(any("GENRE_ADVISORY" in w for w in plan.warnings))

    def test_duration_auto_expands_for_dense_lyrics(self) -> None:
        dense_lyrics = "\n".join(
            ["[Verse 1]", "(前奏竹笛)"] + [f"策马踏破第{i}秋霜" for i in range(1, 35)]
        )
        plan_short = build_song_plan(
            SongGenRequest(genre="guofeng", lyrics=dense_lyrics, language="zh", bpm=112, duration_sec=90.0)
        )
        self.assertGreaterEqual(plan_short.target_duration_sec, 110.0)
        self.assertTrue(any("DURATION_AUTO_EXPANDED" in w for w in plan_short.warnings))

        plan_safe = build_song_plan(
            SongGenRequest(genre="guofeng", lyrics=dense_lyrics, language="zh", bpm=112, duration_sec=120.0)
        )
        self.assertEqual(plan_safe.target_duration_sec, 120.0)
        self.assertFalse(any("DURATION_AUTO_EXPANDED" in w for w in plan_safe.warnings))

    def test_abc_transpose_and_octave_shift(self) -> None:
        abc = generate_reference_abc(title="test_tune", bpm=100, musical_key="C", duration_sec=20.0)
        meta0 = parse_abc_metadata(abc)
        self.assertEqual(meta0["key"], "C")
        self.assertEqual(meta0["tempo_bpm"], 100)
        self.assertGreaterEqual(meta0["bars"], 4)

        up2 = transpose_abc(abc, 2)
        meta2 = parse_abc_metadata(up2)
        self.assertEqual(meta2["key"], "D")
        self.assertIn('"D"', up2)
        self.assertIn('"A"', up2)

        oct_up = shift_abc_octave(abc, 1)
        self.assertEqual(parse_abc_metadata(oct_up)["key"], "C")
        self.assertIn('"C"', oct_up)

    def test_launcher_and_line_ending_hygiene(self) -> None:
        cmd_bytes = (REPO_ROOT / "bin" / "ace-music.cmd").read_bytes()
        self.assertFalse(cmd_bytes.startswith(b"\xef\xbb\xbf"), ".cmd must not have UTF-8 BOM")
        self.assertTrue(all(b < 128 for b in cmd_bytes), ".cmd must be pure ASCII")
        self.assertIn(b"\r\n", cmd_bytes, ".cmd must use Windows CRLF")

        for py_file in REPO_ROOT.rglob("*.py"):
            raw = py_file.read_bytes()
            self.assertNotIn(b"\r\n", raw, f"{py_file} must use pure LF")
            line_count = len(raw.splitlines())
            self.assertLess(line_count, 1000, f"{py_file} exceeded 1000-line budget ({line_count})")


if __name__ == "__main__":
    unittest.main()
