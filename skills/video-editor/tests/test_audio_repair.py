"""Synthetic speech-free DSP and real FFmpeg integration regressions."""
from __future__ import annotations
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import numpy as np

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/audio_repair.py"
spec = importlib.util.spec_from_file_location("repair", SCRIPT)
tool = importlib.util.module_from_spec(spec)
assert spec and spec.loader
spec.loader.exec_module(tool)


def tone(frames, hz=220, level=.1):
    v = np.sin(np.arange(frames) * 2 * np.pi * hz / tool.RATE).astype(np.float32) * level
    return np.column_stack([v, v])


class DspTests(unittest.TestCase):
    def test_patch_preserves_every_unapproved_sample_and_boundary(self):
        old = tone(1000)
        new = tool.blend_window(old, tone(400, 440), 200, 600, 30)
        receipt = tool.verify_scope(old, new, [(200, 600)])
        self.assertTrue(receipt["outside_windows_exact_before_encoding"])
        np.testing.assert_array_equal(old[:201], new[:201])
        np.testing.assert_array_equal(old[599:], new[599:])

    def test_short_replacement_cannot_be_stretched_or_padded(self):
        with self.assertRaisesRegex(ValueError, "EXACT_REPLACEMENT_LENGTH"):
            tool.blend_window(tone(1000), tone(399), 200, 600, 30)

    def test_out_of_range_window_rejected(self):
        for a, b in [(-1, 2), (1, 1), (1, 1200)]:
            with self.assertRaises(ValueError): tool.blend_window(tone(1000), tone(10), a, b, 2)

    def test_overlapping_repair_windows_rejected(self):
        with self.assertRaisesRegex(ValueError, "OVERLAPPING"):
            tool.verify_scope(tone(1000), tone(1000, 440), [(0, 600), (400, 800)])

    def test_unapproved_one_sample_change_rejected(self):
        before = tone(1000); after = tool.blend_window(before, tone(400, 440), 200, 600, 20)
        after[999, 0] += .01
        with self.assertRaisesRegex(ValueError, "OUTSIDE"):
            tool.verify_scope(before, after, [(200, 600)])

    def test_noop_not_a_repair(self):
        with self.assertRaisesRegex(ValueError, "DID_NOT_CHANGE"):
            tool.verify_scope(tone(1000), tone(1000), [(200, 600)])

    def test_envelope_is_music_only_and_starts_cleanly_at_zero(self):
        env = tool.duck_envelope(1000, [(0, 200), (500, 600)], -15, 50, 100)
        self.assertAlmostEqual(float(env[0]), 10 ** (-15 / 20), places=6)
        self.assertEqual(float(env[400]), 1)
        self.assertEqual(float(env[900]), 1)
        self.assertTrue(np.all(env > 0))

    def test_duck_overlaps_use_minimum_not_gain_multiplication(self):
        env = tool.duck_envelope(1000, [(200, 500), (400, 600)], -15, 50, 100)
        self.assertAlmostEqual(float(env[450]), 10 ** (-15 / 20), places=6)

    def test_booleans_nonfinite_and_positive_gain_rejected(self):
        for v in [True, float("nan"), float("inf"), -1]:
            with self.assertRaises(ValueError): tool.finite(v)
        for v in [True, 1, float("nan")]:
            with self.assertRaises(ValueError): tool.duck_envelope(100, [(1, 50)], v, 5, 5)

    def test_crossfade_loop_has_exact_length(self):
        donor = tone(500); out = tool.crossfade_tile(donor, 2500, 100)
        self.assertEqual(out.shape, (2500, 2))
        np.testing.assert_array_equal(out[:400], donor[:400])

    def test_short_loop_donor_rejected(self):
        with self.assertRaises(ValueError): tool.crossfade_tile(tone(100), 300, 50)

    def test_duplicate_residual_identified(self):
        self.assertAlmostEqual(tool.correlation(tone(1000), tone(1000) * .4), 1, places=6)
        self.assertLess(abs(tool.correlation(tone(1000), tone(1000, 477))), .2)

    def test_silence_is_unknown_not_identity(self):
        with self.assertRaisesRegex(ValueError, "UNMEASURABLE"):
            tool.correlation(np.zeros((100, 2)), np.zeros((100, 2)))

    def test_duplicate_keys_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "spec.json"; p.write_text('{"source":1,"source":2}')
            with self.assertRaisesRegex(ValueError, "DUPLICATE"):
                tool.strict_json(p)


class FfmpegTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="codex-audio-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.media = self.root / "media"; self.media.mkdir()
        self.source = self.media / "source.wav"
        self.replacement = self.media / "whole-window.wav"
        tool.write_wav(self.source, tone(96000))
        tool.write_wav(self.replacement, tone(24000, 440))

    def request(self):
        return {"source": str(self.source), "source_sha256": tool.sha(self.source),
                "windows": [{"start": .5, "end": 1, "replacement": str(self.replacement),
                             "replacement_sha256": tool.sha(self.replacement), "fade_seconds": .04}]}

    def test_patch_float_wav_roundtrip_and_no_overwrite(self):
        receipt = tool.execute("patch", self.request(), str(self.root / "result"))
        self.assertTrue(receipt["scope"]["outside_windows_exact_before_encoding"])
        self.assertEqual(receipt["full_AV_review"], "PENDING_NEW_FINAL_SHA")
        self.assertFalse(receipt["published"])
        with self.assertRaisesRegex(ValueError, "ALREADY_EXISTS"):
            tool.execute("patch", self.request(), str(self.root / "result"))

    def test_source_hash_drift_rejected_before_output(self):
        request = self.request(); request["source_sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "SHA_MISMATCH"):
            tool.execute("patch", request, str(self.root / "result"))
        self.assertFalse((self.root / "result").exists())

    def test_mp4_patch_copies_actual_video_packets_and_timing(self):
        movie = self.media / "original.mp4"
        tool.run(["ffmpeg", "-nostdin", "-n", "-v", "error", "-f", "lavfi", "-i",
                  "color=c=black:s=160x90:r=24:d=2", "-i", str(self.source), "-map", "0:v:0", "-map", "1:a:0",
                  "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(movie)])
        request = self.request(); request.update(source=str(movie), source_sha256=tool.sha(movie))
        receipt = tool.execute("patch", request, str(self.root / "movie-patch"))
        self.assertTrue(receipt["scope"]["video_packets_identical"])
        self.assertEqual(receipt["scope"]["video_packets"], 48)

    def test_duck_score_does_not_alter_dry_stem(self):
        score = self.media / "score.wav"; tool.write_wav(score, tone(96000, 880, .02))
        original = tool.sha(self.source)
        receipt = tool.execute("duck-score", {"source": str(self.source), "source_sha256": original,
            "score": str(score), "score_sha256": tool.sha(score), "windows": [{"start": .5, "end": 1}]}, str(self.root / "duck"))
        self.assertEqual(tool.sha(self.source), original)
        self.assertEqual(receipt["scope"]["dry_dialogue_gain_db"], 0)
        dry = tool.pcm(self.source); score_out = tool.pcm(self.root / "duck/ducked-score.wav")
        np.testing.assert_array_equal(tool.pcm(self.root / "duck/audio.wav"), dry + score_out)

    def test_cli_runs_with_user_paths_and_no_voice_defaults(self):
        request_path = self.root / "request.json"; request_path.write_text(json.dumps(self.request()), encoding="utf-8")
        result = subprocess.run([sys.executable, "-B", str(SCRIPT), "patch", "--spec", str(request_path),
                                 "--output-root", str(self.root / "cli")], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("voice_id", result.stdout)

    def test_source_adjacent_output_rejected(self):
        with self.assertRaisesRegex(ValueError, "OVERLAPS"):
            tool.output_root(str(self.media / "result"), [self.source])

    def test_protected_configuration_output_rejected(self):
        with self.assertRaisesRegex(ValueError, "PROTECTED"):
            tool.output_root(str(Path.home() / ".claude" / "new-audio-repair-output"), [self.source])


if __name__ == "__main__":
    unittest.main()
