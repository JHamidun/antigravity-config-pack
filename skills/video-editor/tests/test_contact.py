"""Offline FFmpeg regressions for contact sheet frame selection."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "media.py"
SPEC = importlib.util.spec_from_file_location("local_media", SCRIPT)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError("Cannot load local media module")
media = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(media)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class ContactTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)

    def clip(self, name, rate=10, seconds=1, audio_seconds=None):
        source = self.root / name
        cmd = ["ffmpeg", "-v", "error", "-n", "-f", "lavfi", "-i",
               f"testsrc2=size=160x90:rate={rate}:duration={seconds}"]
        if audio_seconds:
            cmd += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={audio_seconds}"]
        cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p"]
        if audio_seconds:
            cmd += ["-c:a", "aac"]
        media.run([*cmd, str(source)])
        return source

    def assert_sheet(self, source, last_time):
        from PIL import Image
        before = media.sha256(source)
        result = media.contact(source, self.root / "output", samples=4, cols=2, width=160)
        self.assertAlmostEqual(result["samples_seconds"][-1], last_time, places=5)
        self.assertEqual(len(result["samples_seconds"]), 4)
        self.assertEqual(result["audio_review"], "NOT_PERFORMED")
        self.assertEqual(before, media.sha256(source))
        with Image.open(result["sheet"]) as image:
            self.assertEqual(image.size, (320, 236))
        with self.assertRaises(FileExistsError):
            media.contact(source, self.root / "output", samples=4)
        return result

    def test_audio_tail_does_not_select_after_last_video_frame(self):
        source = self.clip("audio-tail.mp4", audio_seconds=2)
        self.assert_sheet(source, 0.9)
        result = media.qa(source, self.root / "qa", expected_duration=1)
        self.assertEqual(result["technical_status"], "FAIL")
        self.assertFalse(result["checks"]["expected_duration"])

    def test_low_frame_rate_terminal_frame_is_included(self):
        self.assert_sheet(self.clip("low-rate.mp4", rate=2), 0.5)

    def test_single_video_frame_with_long_audio_is_valid(self):
        result = self.assert_sheet(self.clip("one-frame.mp4", rate=1, audio_seconds=2), 0)
        self.assertEqual(result["samples_seconds"], [0.0] * 4)

    def test_empty_decoder_output_is_explicit_error_without_sheet(self):
        source = self.clip("decode-empty.mp4")
        real_run = subprocess.run

        def empty_image(args, *a, **kw):
            if "image2pipe" in args:
                return subprocess.CompletedProcess(args, 0, stdout=b"", stderr=b"")
            return real_run(args, *a, **kw)

        with patch.object(media.subprocess, "run", side_effect=empty_image):
            with self.assertRaisesRegex(RuntimeError, "No video frame decoded"):
                media.contact(source, self.root / "empty", samples=2)
        self.assertFalse((self.root / "empty" / "contact.jpg").exists())

    def test_frame_timestamps_are_required(self):
        source = self.clip("missing-timestamps.mp4")
        real_run = media.run

        def no_frames(args, *a, **kw):
            if "-show_frames" in args:
                return subprocess.CompletedProcess(args, 0, stdout=json.dumps({"frames": []}))
            return real_run(args, *a, **kw)

        with patch.object(media, "run", side_effect=no_frames):
            with self.assertRaisesRegex(ValueError, "video frame timestamps"):
                media.contact(source, self.root / "missing", samples=2)


if __name__ == "__main__":
    unittest.main()
