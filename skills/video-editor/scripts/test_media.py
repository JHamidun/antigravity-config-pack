import importlib.util
from pathlib import Path
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("media", HERE / "media.py")
assert spec is not None and spec.loader is not None
media = importlib.util.module_from_spec(spec)
spec.loader.exec_module(media)


class SafetyTests(unittest.TestCase):
    def test_requires_absolute_output_root(self):
        with self.assertRaises(ValueError):
            media.safe_root("relative")

    def test_protected_roots_rejected(self):
        for folder in (".claude", ".agents", ".brain", ".agent-memory/", ".codex/skills", ".codex/plugins"):
            with self.subTest(folder=folder), self.assertRaises(ValueError):
                media.safe_root(Path.home() / folder / "generated")

    def test_source_adjacent_and_descendant_rejected(self):
        # System temp, not CWD: when the skill lives under ~/.claude a CWD-based root is "protected".
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "media" / "source.mp4"
            for root in (source.parent, source.parent / "renders"):
                with self.assertRaises(ValueError):
                    media.safe_root(root, [source])
            self.assertEqual(media.safe_root(Path(temp) / "outputs", [source]), Path(temp) / "outputs")

    def test_no_clobber_and_no_escape(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "exists.json").write_text("original")
            with self.assertRaises(FileExistsError):
                media.destination(root, "exists.json")
            for name in ("..", "../escape", "sub/file", "C:alternate", ""):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    media.destination(root, name)
            self.assertEqual((root / "exists.json").read_text(), "original")

    def test_full_duration_sampling(self):
        # Current media API uses decoded frame timestamps, not guessed duration.
        frame_times = [i / 24 for i in range(2834)]
        times = media.sample_times(frame_times, 24)
        self.assertEqual(len(times), 24)
        self.assertEqual(times[0], 0)
        self.assertAlmostEqual(times[-1], frame_times[-1])
        self.assertEqual(times, sorted(set(times)))
        with self.assertRaises(ValueError):
            media.sample_times(frame_times, 1)

    def test_finite_positive_duration(self):
        for value in (0, -1, "nan", "inf"):
            with self.assertRaises(ValueError):
                media.duration({"format": {"duration": value}})


if __name__ == "__main__":
    unittest.main()
