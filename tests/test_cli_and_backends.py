from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from ace_music_sandbox.cli import main
from ace_music_sandbox.stems import audit_wav_file


class CliAndMockBackendTest(unittest.TestCase):
    def test_cli_generate_mock_produces_valid_48k_audio_stems_abc_and_lyric_sem(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ace_music_test_") as tmp:
            out_dir = Path(tmp)
            lyrics_file = out_dir / "input_lyrics.txt"
            lyrics_file.write_text(
                "[Intro]\n(Flute solo)\n[Verse]\n明月照寒夜 风吹落花\n[Chorus]\n星火燃烧在苍穹之上\n",
                encoding="utf-8",
            )

            import io
            from contextlib import redirect_stdout

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = main(
                    [
                        "generate",
                        "--genre",
                        "guofeng",
                        "--lyrics-file",
                        str(lyrics_file),
                        "--duration",
                        "16",
                        "--out-dir",
                        str(out_dir),
                        "--slug",
                        "moon_song",
                        "--mock",
                        "--json",
                    ]
                )
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue().strip())
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["backend_used"], "mock")
            self.assertTrue(payload["requires_cadence_cut_lock"])
            self.assertTrue(payload["duration_is_advisory"])

            mix_stats = audit_wav_file(Path(payload["audio_path"]))
            self.assertEqual(mix_stats.sample_rate_hz, 48000)
            self.assertEqual(mix_stats.channels, 2)
            self.assertTrue(mix_stats.is_valid_non_silent)

            voc_stats = audit_wav_file(Path(payload["dry_vocal_path"]))
            self.assertEqual(voc_stats.sample_rate_hz, 48000)
            self.assertTrue(voc_stats.is_valid_non_silent)

            sem_doc = json.loads(Path(payload["lyric_sem_path"]).read_text(encoding="utf-8"))
            self.assertEqual(sem_doc["schema_version"], "vmd_lyric_sem.v1")
            self.assertEqual(len(sem_doc["lines"]), 2)
            self.assertEqual(len(payload["subtitles"]), 2)

    def test_cli_rejects_vmd_file_with_standard_protocol(self) -> None:
        import io
        from contextlib import redirect_stdout

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = main(
                [
                    "cover",
                    "--cover-audio",
                    "bad_motion.vmd",
                    "--mock",
                    "--json",
                ]
            )
        self.assertEqual(rc, 2)
        payload = json.loads(buf.getvalue().strip())
        self.assertFalse(payload["ok"])
        self.assertIn("RESPONSIBILITY_REJECTED [ace-music -> vmd_studio_repo]", payload["error_code"])


if __name__ == "__main__":
    unittest.main()
