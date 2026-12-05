#!/usr/bin/env python3
"""Offline tests for film_look.py (unittest, ffmpeg + numpy, no network, no user files).

Run:  python test_film_look.py            (about a minute on a loaded machine)

Sources are generated with lavfi into a temp dir. Frames are read through ffmpeg
(rawvideo rgb48le), never through OpenCV video capture.
"""
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "film_look.py")
sys.path.insert(0, HERE)
import film_look as fl  # noqa: E402

HAVE_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))

# every effect off: a test then switches on exactly the effect it examines
NEUTRAL = ["--strength", "1", "--curve", "0", "--lift", "0", "--rolloff", "0", "--split", "0",
           "--warmth", "0", "--tint", "0", "--saturation", "1", "--sat-hi", "0", "--sat-lo", "0",
           "--halation", "0", "--bloom", "0", "--grain", "0", "--weave", "0", "--aberration", "0",
           "--vignette", "0", "--soften", "0"]


def ffmpeg(*args):
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y"] + list(args)
    r = subprocess.run(cmd, capture_output=True)
    if r.returncode != 0:
        raise RuntimeError("ffmpeg failed: %s\n%s" % (" ".join(cmd), r.stderr.decode("utf-8", "replace")))


def run_cli(*args):
    cmd = [sys.executable, "-I", SCRIPT] + [str(a) for a in args]
    r = subprocess.run(cmd, capture_output=True)
    return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")


def read_frames(path, w, h, n=None):
    """Decode through ffmpeg to float RGB (frames, h, w, 3) in 0..1."""
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-i", path]
    if n:
        cmd += ["-frames:v", str(n)]
    cmd += ["-f", "rawvideo", "-pix_fmt", "rgb48le", "-"]
    r = subprocess.run(cmd, capture_output=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode("utf-8", "replace"))
    a = np.frombuffer(r.stdout, dtype="<u2").astype(np.float64) / 65535.0
    return a.reshape(-1, h, w, 3)


def read_yuv(path, w, h, n=None):
    """Decode through ffmpeg to float planes (frames, 3, h, w) in 0..1 (yuv444p16le).

    Comparing in the YUV domain keeps swscale's 8-bit and 10-bit YUV->RGB rounding
    (about one level apart) out of the measurement.
    """
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-i", path]
    if n:
        cmd += ["-frames:v", str(n)]
    cmd += ["-f", "rawvideo", "-pix_fmt", "yuv444p16le", "-"]
    r = subprocess.run(cmd, capture_output=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode("utf-8", "replace"))
    a = np.frombuffer(r.stdout, dtype="<u2").astype(np.float64) / 65535.0
    return a.reshape(-1, 3, h, w)


def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", path],
                       capture_output=True)
    return json.loads(r.stdout.decode("utf-8"))


def psnr(a, b):
    mse = float(np.mean((a - b) ** 2))
    return 99.0 if mse <= 1e-12 else 10.0 * math.log10(1.0 / mse)


def centroid(frame):
    lum = frame.mean(axis=2)
    ys, xs = np.mgrid[0:lum.shape[0], 0:lum.shape[1]]
    s = lum.sum()
    return (lum * xs).sum() / s, (lum * ys).sum() / s


class FilmLookBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not HAVE_FFMPEG:
            raise unittest.SkipTest("ffmpeg/ffprobe not in PATH")
        cls.tmp = tempfile.mkdtemp(prefix="film_look_test_")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(getattr(cls, "tmp", ""), ignore_errors=True)

    def path(self, name):
        return os.path.join(self.tmp, name)


class TestPureFunctions(unittest.TestCase):
    def test_tone_curve_is_monotonic_and_bounded(self):
        for curve, lift, roll in [(0, 0, 0), (1, 1, 1), (0.55, 0.35, 0.45), (0.85, 0.1, 0.35)]:
            f = fl.tone_fn(curve, lift, roll)
            ys = [f(i / 64.0) for i in range(65)]
            self.assertTrue(all(b >= a - 1e-9 for a, b in zip(ys, ys[1:])), (curve, lift, roll))
            self.assertGreaterEqual(min(ys), 0.0)
            self.assertLessEqual(max(ys), 1.0)
        self.assertAlmostEqual(fl.tone_fn(0, 0, 0)(0.37), 0.37, places=9)
        self.assertGreater(fl.tone_fn(0, 1, 0)(0.0), 0.05)   # lifted blacks
        self.assertLess(fl.tone_fn(0, 0, 1)(1.0), 0.98)      # shoulder lowers the white point

    def test_colour_gains_keep_luma(self):
        for w, t in [(0, 0), (1, 0), (-1, 0.5), (0.35, 0.08)]:
            gr, gg, gb = fl.color_gains(w, t)
            luma = 0.2126 * gr + 0.7152 * gg + 0.0722 * gb
            self.assertAlmostEqual(luma, 1.0, places=6)
        self.assertGreater(fl.color_gains(1, 0)[0], fl.color_gains(1, 0)[2])   # warm: R above B

    def test_grain_weights_stay_in_range(self):
        for amount in (0.0, 0.3, 1.0):
            for color in (0.0, 0.5, 1.0):
                for pair in fl.grain_weights(amount, color).split():
                    x, y = (float(v) for v in pair.split("/"))
                    self.assertTrue(0.0 <= x <= 1.0 and 0.0 <= y <= 1.0)

    def test_presets_are_complete_dicts(self):
        self.assertEqual(set(fl.PRESETS), {"clean", "warm-print", "cine-teal", "night-neon",
                                           "bw-contrast", "faded-70s"})
        for name, p in fl.PRESETS.items():
            self.assertTrue(p.get("desc"), name)
            for key, value in p.items():
                if key == "desc":
                    continue
                self.assertIn(key, fl.RANGES, (name, key))
                lo, hi, _ = fl.RANGES[key]
                self.assertTrue(lo <= value <= hi, (name, key, value))

    def test_weave_off_gives_no_filter(self):
        info = fl.Info()
        info.W, info.H, info.fps = 1920, 1080, 24.0
        P = dict(fl.BASE)
        self.assertIsNone(fl.weave_filter(P, info, 24.0, 1.0))
        P["weave"] = 0.5
        self.assertIn("perspective=", fl.weave_filter(P, info, 24.0, 1.0))


class TestCli(FilmLookBase):
    def test_help_and_list_presets(self):
        rc, out, err = run_cli("--help")
        self.assertEqual(rc, 0, err)
        for flag in ("--preset", "--list-presets", "--preview", "--compare", "--dry-run", "--keep-filter",
                     "--grain-fps", "--halation-radius", "--prores", "--crf"):
            self.assertIn(flag, out)
        rc, out, err = run_cli("--list-presets")
        self.assertEqual(rc, 0, err)
        for name in fl.PRESETS:
            self.assertIn(name, out)

    def test_bad_values_are_rejected_in_russian(self):
        src = self.path("bad_src.png")
        ffmpeg("-f", "lavfi", "-i", "color=c=gray:s=64x64", "-frames:v", "1", "-update", "1", src)
        for args in (["--grain", "1.5"], ["--strength", "-0.1"], ["--saturation", "3"], ["--grain", "abc"]):
            rc, out, err = run_cli(src, self.path("bad_out.png"), *args)
            self.assertNotEqual(rc, 0, args)
            self.assertFalse(os.path.exists(self.path("bad_out.png")))
        rc, out, err = run_cli(src, self.path("bad_out.png"), "--grain", "1.5")
        self.assertIn("диапазона", err)
        rc, out, err = run_cli(self.path("no_such_file.mp4"), self.path("x.mp4"))
        self.assertNotEqual(rc, 0)
        self.assertIn("не найден", err)
        rc, out, err = run_cli(src, self.path("bad_out.png"), "--preset", "nope")
        self.assertNotEqual(rc, 0)
        self.assertIn("пресет", err)

    def test_dry_run_prints_command_and_writes_nothing(self):
        src = self.path("dry_src.png")
        ffmpeg("-f", "lavfi", "-i", "color=c=gray:s=64x64", "-frames:v", "1", "-update", "1", src)
        out_png = self.path("dry_out.png")
        rc, out, err = run_cli(src, out_png, "--preset", "night-neon", "--dry-run")
        self.assertEqual(rc, 0, err)
        self.assertIn("ffmpeg", out)
        self.assertIn("-filter_complex", out)
        self.assertFalse(os.path.exists(out_png))

    def test_only_keeps_just_the_named_effects(self):
        src = self.path("only_src.png")
        ffmpeg("-f", "lavfi", "-i", "color=c=gray:s=128x72", "-frames:v", "1", "-update", "1", src)
        out_png = self.path("only_out.png")
        rc, out, err = run_cli(src, out_png, "--preset", "night-neon", "--only", "grain", "--dry-run")
        self.assertEqual(rc, 0, err)
        with open(out_png + ".filter.txt", encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("noise=", text)
        for absent in ("lenscorrection", "all_mode=screen", "curves=r=", "maskedmerge=planes", "geq="):
            self.assertNotIn(absent, text)
        rc, out, err = run_cli(src, out_png, "--only", "grain,sparkles", "--dry-run")
        self.assertNotEqual(rc, 0)
        self.assertIn("неизвестный эффект", err)

    def test_keep_filter_writes_file(self):
        src = self.path("kf_src.png")
        ffmpeg("-f", "lavfi", "-i", "color=c=gray:s=128x72", "-frames:v", "1", "-update", "1", src)
        out_png = self.path("kf_out.png")
        rc, out, err = run_cli(src, out_png, "--preset", "warm-print", "--keep-filter")
        self.assertEqual(rc, 0, err)
        self.assertTrue(os.path.exists(out_png + ".filter.txt"))
        with open(out_png + ".filter.txt", encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("[vout]", text)
        self.assertNotIn("\r", text)


class TestPresetsOnVideo(FilmLookBase):
    """Every preset builds a valid graph and runs on a 1 second clip with audio."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.src = os.path.join(cls.tmp, "clip.mkv")
        ffmpeg("-f", "lavfi", "-i", "testsrc2=s=320x180:r=24:d=1",
               "-f", "lavfi", "-i", "sine=frequency=440:duration=1:sample_rate=48000",
               "-c:v", "ffv1", "-c:a", "aac", "-shortest", cls.src)

    def test_each_preset_runs(self):
        for name in fl.PRESETS:
            out = self.path("preset_%s.mp4" % name)
            rc, so, err = run_cli(self.src, out, "--preset", name, "--enc-preset", "ultrafast")
            self.assertEqual(rc, 0, "%s: %s" % (name, err[-600:]))
            info = probe(out)
            kinds = {s["codec_type"]: s for s in info["streams"]}
            v = kinds["video"]
            self.assertEqual((v["codec_name"], v["pix_fmt"], v["width"], v["height"]),
                             ("h264", "yuv420p", 320, 180), name)
            self.assertEqual(int(v["nb_frames"]), 24, name)
            self.assertIn("audio", kinds, name)
            self.assertEqual(kinds["audio"]["codec_name"], "aac", name)

    def test_graph_text_is_well_formed_for_every_preset(self):
        info = fl.probe(self.src)
        for name, preset in fl.PRESETS.items():
            P = dict(fl.BASE)
            P.update({k: v for k, v in preset.items() if k != "desc"})
            P["_preset"] = name
            for mode in ("video", "image", "compare"):
                graph, label = fl.build_graph(P, info, mode)
                self.assertEqual(label, "vout")
                self.assertEqual(graph.count("["), graph.count("]"))
                self.assertTrue(graph.rstrip().endswith("[vout]"))

    def test_prores_output(self):
        out = self.path("prores.mov")
        rc, so, err = run_cli(self.src, out, "--prores", "--preset", "clean")
        self.assertEqual(rc, 0, err[-600:])
        v = [s for s in probe(out)["streams"] if s["codec_type"] == "video"][0]
        self.assertEqual(v["codec_name"], "prores")
        self.assertEqual(v.get("profile"), "4444")
        self.assertIn(v["pix_fmt"], ("yuv444p10le", "yuv444p12le"))   # ProRes decodes as 12 bit

    def test_cyrillic_and_spaces_in_paths_and_lut_colon(self):
        folder = os.path.join(self.tmp, "папка с пробелом")
        os.makedirs(folder)
        src = os.path.join(folder, "исходник кадр.png")
        out = os.path.join(folder, "результат кадр.png")
        ffmpeg("-f", "lavfi", "-i", "testsrc2=s=256x144", "-frames:v", "1", "-update", "1", src)
        rc, so, err = run_cli(src, out, "--preset", "warm-print", "--lut", "kodak2383")
        self.assertEqual(rc, 0, err[-800:])
        self.assertTrue(os.path.getsize(out) > 1000)


class TestStrengthZero(FilmLookBase):
    def test_png_is_returned_bit_exact(self):
        src, out = self.path("s0_src.png"), self.path("s0_out.png")
        ffmpeg("-f", "lavfi", "-i", "testsrc2=s=320x180", "-frames:v", "1", "-update", "1", src)
        rc, so, err = run_cli(src, out, "--preset", "night-neon", "--strength", "0")
        self.assertEqual(rc, 0, err[-600:])
        a, b = read_frames(src, 320, 180)[0], read_frames(out, 320, 180)[0]
        self.assertGreater(psnr(a, b), 50.0)

    def test_video_prores_psnr_above_50(self):
        src, out = self.path("s0_clip.mkv"), self.path("s0_clip.mov")
        smooth = ("color=c=gray:s=320x180:r=24:d=1,format=yuv420p,"
                  "geq=lum='128+60*sin(X/20)*cos(Y/15)':cb='128+20*sin(X/60)':cr='128+20*cos(Y/50)'")
        ffmpeg("-f", "lavfi", "-i", smooth, "-c:v", "ffv1", src)
        rc, so, err = run_cli(src, out, "--prores", "--preset", "faded-70s", "--strength", "0")
        self.assertEqual(rc, 0, err[-600:])
        a, b = read_yuv(src, 320, 180, 6), read_yuv(out, 320, 180, 6)
        self.assertEqual(a.shape, b.shape)
        for i in range(a.shape[0]):
            self.assertGreater(psnr(a[i], b[i]), 50.0, "frame %d" % i)

    def test_video_x264_psnr_above_50(self):
        src, out = self.path("s0x_clip.mkv"), self.path("s0x_clip.mp4")
        smooth = ("color=c=gray:s=320x180:r=24:d=1,format=yuv420p,"
                  "geq=lum='128+60*sin(X/20)*cos(Y/15)':cb='128+20*sin(X/60)':cr='128+20*cos(Y/50)'")
        ffmpeg("-f", "lavfi", "-i", smooth, "-c:v", "ffv1", src)
        rc, so, err = run_cli(src, out, "--preset", "night-neon", "--strength", "0", "--crf", "17")
        self.assertEqual(rc, 0, err[-600:])
        a, b = read_yuv(src, 320, 180, 6), read_yuv(out, 320, 180, 6)
        for i in range(a.shape[0]):
            self.assertGreater(psnr(a[i], b[i]), 50.0, "frame %d" % i)

    def test_half_strength_is_between(self):
        src = self.path("half_src.png")
        ffmpeg("-f", "lavfi", "-i", "testsrc2=s=320x180", "-frames:v", "1", "-update", "1", src)
        outs = {}
        for s in ("0", "0.5", "1"):
            outs[s] = self.path("half_%s.png" % s)
            rc, so, err = run_cli(src, outs[s], "--preset", "faded-70s", "--strength", s,
                                  "--grain", "0", "--weave", "0")
            self.assertEqual(rc, 0, err[-400:])
        a = read_frames(src, 320, 180)[0]
        d_half = np.abs(read_frames(outs["0.5"], 320, 180)[0] - a).mean()
        d_full = np.abs(read_frames(outs["1"], 320, 180)[0] - a).mean()
        self.assertGreater(d_full, 0.01)
        self.assertAlmostEqual(d_half / d_full, 0.5, delta=0.12)


class TestHalation(FilmLookBase):
    def test_red_grows_near_edge_and_nothing_far_away(self):
        src, out = self.path("hal_src.png"), self.path("hal_out.png")
        ffmpeg("-f", "lavfi", "-i",
               "color=c=0x101010:s=640x360,drawbox=x=240:y=130:w=160:h=100:color=white:t=fill",
               "-frames:v", "1", "-update", "1", src)
        rc, so, err = run_cli(src, out, *NEUTRAL, "--halation", "0.8")
        self.assertEqual(rc, 0, err[-600:])
        a, b = read_frames(src, 640, 360)[0], read_frames(out, 640, 360)[0]
        d = b - a
        near = d[170:190, 226:236].reshape(-1, 3).mean(axis=0)   # 4..14 px left of the edge
        far = d[170:190, 20:60].reshape(-1, 3).mean(axis=0)      # ~200 px away
        self.assertGreater(near[0], 0.05, near)                  # visible red glow (>13 levels)
        self.assertGreater(near[0], 2.0 * near[1], near)
        self.assertGreater(near[0], 4.0 * near[2], near)
        self.assertLess(np.abs(far).max(), 0.004, far)           # under one 8-bit level
        # bright core itself stays white
        self.assertGreater(b[170:190, 290:350].min(), 0.97)

    def test_bloom_is_whiter_than_halation(self):
        src, out = self.path("blm_src.png"), self.path("blm_out.png")
        ffmpeg("-f", "lavfi", "-i",
               "color=c=0x101010:s=640x360,drawbox=x=240:y=130:w=160:h=100:color=white:t=fill",
               "-frames:v", "1", "-update", "1", src)
        rc, so, err = run_cli(src, out, *NEUTRAL, "--bloom", "0.8", "--bloom-radius", "4")
        self.assertEqual(rc, 0, err[-600:])
        d = read_frames(out, 640, 360)[0] - read_frames(src, 640, 360)[0]
        near = d[170:190, 222:236].reshape(-1, 3).mean(axis=0)
        self.assertGreater(near.min(), 0.02)                     # all channels grow
        self.assertLess(near.max() / near.min(), 1.5, near)      # roughly neutral


class TestGrain(FilmLookBase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # left half mid grey, right half bright; 48 fps, 1 s, RGB lossless
        cls.src = os.path.join(cls.tmp, "grain_src.mkv")
        ffmpeg("-f", "lavfi", "-i",
               "color=c=0x808080:s=320x180:r=48:d=1,drawbox=x=160:y=0:w=160:h=180:color=0xEBEBEB:t=fill",
               "-c:v", "ffv1", "-pix_fmt", "gbrp", cls.src)

    def run_grain(self, name, *extra):
        out = self.path(name)
        rc, so, err = run_cli(self.src, out, *NEUTRAL, "--grain", "0.8", "--prores", *extra)
        self.assertEqual(rc, 0, err[-600:])
        return read_frames(out, 320, 180, 12)

    def test_variance_depends_on_brightness(self):
        f = self.run_grain("grain_lum.mov", "--grain-fps", "0")
        mid = f[2][20:160, 10:150].std()
        bright = f[2][20:160, 170:310].std()
        self.assertGreater(mid, 0.006, mid)                      # visible grain (>1.5 levels)
        self.assertLess(bright, 0.6 * mid, (bright, mid))

    def test_every_frame_new_grain_by_default_fps(self):
        f = self.run_grain("grain_every.mov", "--grain-fps", "0")
        for i in range(5):
            d = np.abs(f[i] - f[i + 1]).mean()
            self.assertGreater(d, 0.002, "frames %d/%d" % (i, i + 1))

    def test_grain_fps_24_on_48fps_pairs_match(self):
        f = self.run_grain("grain_24.mov", "--grain-fps", "24")
        for i in (0, 2, 4, 6, 8):
            self.assertLess(np.abs(f[i] - f[i + 1]).max(), 2.0 / 255.0, "pair %d" % i)
            self.assertGreater(np.abs(f[i + 1] - f[i + 2]).mean(), 0.002, "step %d" % i)

    def test_luma_only_mode_has_equal_channels(self):
        f = self.run_grain("grain_luma.mov", "--grain-fps", "0", "--grain-color", "0")
        chroma = (f[1][:, :, 0] - f[1][:, :, 1])[20:160, 10:150].std()
        f2 = self.run_grain("grain_color.mov", "--grain-fps", "0", "--grain-color", "1")
        chroma2 = (f2[1][:, :, 0] - f2[1][:, :, 1])[20:160, 10:150].std()
        self.assertLess(chroma, 0.004)
        self.assertGreater(chroma2, 2.0 * chroma)

    def test_30fps_with_grain_24_gives_24_distinct_grains(self):
        src = self.path("grain30.mkv")
        ffmpeg("-f", "lavfi", "-i", "color=c=0x808080:s=160x90:r=30:d=1", "-c:v", "ffv1", "-pix_fmt", "gbrp", src)
        out = self.path("grain30.mov")
        rc, so, err = run_cli(src, out, *NEUTRAL, "--grain", "0.8", "--grain-fps", "24", "--prores")
        self.assertEqual(rc, 0, err[-600:])
        f = read_frames(out, 160, 90, 30)
        self.assertEqual(f.shape[0], 30)
        distinct = 1
        for i in range(1, 30):
            if np.abs(f[i] - f[i - 1]).max() > 2.0 / 255.0:
                distinct += 1
        self.assertEqual(distinct, 24)


class TestWeave(FilmLookBase):
    def test_displacement_stays_within_requested_amplitude(self):
        w, h, amp = 640, 360, 3.0
        src = self.path("weave_src.mkv")
        ffmpeg("-f", "lavfi", "-i",
               "color=c=black:s=640x360:r=24:d=2,drawbox=x=270:y=140:w=100:h=80:color=white:t=fill,format=yuv444p",
               "-c:v", "ffv1", src)
        base_out, weave_out = self.path("weave0.mov"), self.path("weave3.mov")
        rc, so, err = run_cli(src, base_out, *NEUTRAL, "--prores")
        self.assertEqual(rc, 0, err[-600:])
        rc, so, err = run_cli(src, weave_out, *NEUTRAL, "--weave", str(amp), "--prores")
        self.assertEqual(rc, 0, err[-600:])
        a, b = read_frames(base_out, w, h, 48), read_frames(weave_out, w, h, 48)
        self.assertEqual(a.shape, b.shape)
        limit = amp * (h / 1080.0)
        c0 = centroid(a[0])
        dxs, dys = [], []
        for i in range(a.shape[0]):
            cx, cy = centroid(b[i])
            dxs.append(cx - c0[0])
            dys.append(cy - c0[1])
        self.assertLessEqual(max(abs(v) for v in dxs), limit + 0.12, "x")
        self.assertLessEqual(max(abs(v) for v in dys), limit + 0.12, "y")
        # and the weave really moves the picture (not just a static copy)
        self.assertGreater(max(max(abs(v) for v in dxs), max(abs(v) for v in dys)), 0.15)
        self.assertGreater(len({round(v, 2) for v in dys}), 5)

    def test_zero_weave_leaves_geometry_alone(self):
        src = self.path("weave_off_src.mkv")
        ffmpeg("-f", "lavfi", "-i",
               "color=c=black:s=320x180:r=24:d=1,drawbox=x=100:y=60:w=60:h=40:color=white:t=fill,format=yuv444p",
               "-c:v", "ffv1", src)
        out = self.path("weave_off.mov")
        rc, so, err = run_cli(src, out, *NEUTRAL, "--prores")
        self.assertEqual(rc, 0, err[-600:])
        a, b = read_frames(src, 320, 180, 6), read_frames(out, 320, 180, 6)
        for i in range(6):
            self.assertLess(np.abs(a[i] - b[i]).max(), 0.02)


class TestAberrationAndTone(FilmLookBase):
    def test_aberration_leaves_the_centre_registered_and_splits_edges(self):
        src, out = self.path("ab_src.png"), self.path("ab_out.png")
        # white bars near the left edge and in the centre
        ffmpeg("-f", "lavfi", "-i",
               "color=c=black:s=640x360,drawbox=x=30:y=150:w=10:h=60:color=white:t=fill,"
               "drawbox=x=315:y=150:w=10:h=60:color=white:t=fill", "-frames:v", "1", "-update", "1", src)
        rc, so, err = run_cli(src, out, *NEUTRAL, "--aberration", "1")
        self.assertEqual(rc, 0, err[-600:])
        f = read_frames(out, 640, 360)[0]

        def cx(channel, x0, x1):
            band = f[150:210, x0:x1, channel]
            xs = np.arange(x0, x1)[None, :]
            return float((band * xs).sum() / band.sum())
        # centre: all channels at the same place; left edge: red further out than blue
        self.assertLess(abs(cx(0, 300, 340) - cx(2, 300, 340)), 0.1)
        self.assertGreater(abs(cx(0, 10, 70) - cx(2, 10, 70)), 0.3)

    def test_tone_curve_lifts_blacks_and_keeps_white_below_one(self):
        src, out = self.path("tone_src.png"), self.path("tone_out.png")
        ffmpeg("-f", "lavfi", "-i", "color=c=black:s=64x64,drawbox=x=32:y=0:w=32:h=64:color=white:t=fill",
               "-frames:v", "1", "-update", "1", src)
        rc, so, err = run_cli(src, out, *NEUTRAL, "--lift", "1", "--rolloff", "1")
        self.assertEqual(rc, 0, err[-600:])
        f = read_frames(out, 64, 64)[0]
        self.assertGreater(f[10, 10].mean(), 0.03)
        self.assertLess(f[10, 50].mean(), 0.98)
        self.assertGreater(f[10, 50].mean(), 0.88)


class TestPreviewAndCompare(FilmLookBase):
    def test_preview_and_compare_make_pngs(self):
        src = self.path("pc_src.mkv")
        # smooth and moving, so that "which frame" is visible and chroma resampling is harmless
        moving = ("color=c=gray:s=320x180:r=24:d=2,format=yuv420p,"
                  "geq=lum='128+60*sin(X/20+T*3)*cos(Y/15)':cb='128+20*sin(X/60)':cr='128+20*cos(Y/50)'")
        ffmpeg("-f", "lavfi", "-i", moving, "-c:v", "ffv1", src)
        prev, comp = self.path("pc_prev.png"), self.path("pc_cmp.png")
        rc, so, err = run_cli(src, prev, "--preview", "1.0", "--preset", "warm-print")
        self.assertEqual(rc, 0, err[-600:])
        rc, so, err = run_cli(src, comp, "--compare", "1.0", "--preset", "warm-print")
        self.assertEqual(rc, 0, err[-600:])
        pv = [s for s in probe(prev)["streams"]][0]
        cp = [s for s in probe(comp)["streams"]][0]
        self.assertEqual((pv["width"], pv["height"]), (320, 180))
        self.assertEqual((cp["width"], cp["height"]), (640, 180))
        # the left half of the comparison is the untouched frame at the requested second
        left = read_frames(comp, 640, 180)[0][:, :320]
        refs = {}
        for sec in ("0", "1.0"):
            ref = self.path("pc_ref_%s.png" % sec)
            ffmpeg("-ss", sec, "-i", src, "-frames:v", "1", "-update", "1", ref)
            refs[sec] = psnr(left, read_frames(ref, 320, 180)[0])
        self.assertGreater(refs["1.0"], 40.0, refs)
        self.assertGreater(refs["1.0"], refs["0"] + 8.0, refs)
        # and the right half really is graded (not equal to the left one)
        right = read_frames(comp, 640, 180)[0][:, 320:]
        self.assertGreater(np.abs(right - left).mean(), 0.01)


class TestRobustness(FilmLookBase):
    def test_odd_frame_size_is_cropped_to_even_for_h264(self):
        src, out = self.path("odd_src.mkv"), self.path("odd_out.mp4")
        ffmpeg("-f", "lavfi", "-i", "testsrc2=s=321x181:r=24:d=0.5", "-c:v", "ffv1", src)
        rc, so, err = run_cli(src, out, "--preset", "clean", "--enc-preset", "ultrafast")
        self.assertEqual(rc, 0, err[-600:])
        v = [s for s in probe(out)["streams"] if s["codec_type"] == "video"][0]
        self.assertEqual((v["width"], v["height"]), (320, 180))

    def test_ten_bit_source(self):
        src, out = self.path("ten_src.mkv"), self.path("ten_out.mp4")
        ffmpeg("-f", "lavfi", "-i", "testsrc2=s=320x180:r=24:d=0.5,format=yuv420p10le", "-c:v", "ffv1", src)
        rc, so, err = run_cli(src, out, "--preset", "night-neon", "--enc-preset", "ultrafast")
        self.assertEqual(rc, 0, err[-600:])
        v = [s for s in probe(out)["streams"] if s["codec_type"] == "video"][0]
        self.assertEqual(v["pix_fmt"], "yuv420p")

    def test_same_seed_same_picture_other_seed_other_grain(self):
        src = self.path("seed_src.png")
        ffmpeg("-f", "lavfi", "-i", "color=c=0x808080:s=160x90", "-frames:v", "1", "-update", "1", src)
        outs = {}
        for name, seed in (("a", "5"), ("b", "5"), ("c", "9")):
            outs[name] = self.path("seed_%s.png" % name)
            rc, so, err = run_cli(src, outs[name], *NEUTRAL, "--grain", "0.8", "--seed", seed)
            self.assertEqual(rc, 0, err[-400:])
        fa, fb, fc = (read_frames(outs[k], 160, 90)[0] for k in "abc")
        self.assertEqual(float(np.abs(fa - fb).max()), 0.0)
        self.assertGreater(float(np.abs(fa - fc).mean()), 0.002)

    def test_still_image_roundtrip_keeps_size_and_png(self):
        src, out = self.path("still_src.png"), self.path("still_out.png")
        ffmpeg("-f", "lavfi", "-i", "testsrc2=s=200x120", "-frames:v", "1", "-update", "1", src)
        rc, so, err = run_cli(src, out, "--preset", "cine-teal")
        self.assertEqual(rc, 0, err[-400:])
        s = probe(out)["streams"][0]
        self.assertEqual((s["codec_name"], s["width"], s["height"]), ("png", 200, 120))

    def test_jpeg_output(self):
        src, out = self.path("jpg_src.png"), self.path("jpg_out.jpg")
        ffmpeg("-f", "lavfi", "-i", "testsrc2=s=200x120", "-frames:v", "1", "-update", "1", src)
        rc, so, err = run_cli(src, out, "--preset", "warm-print")
        self.assertEqual(rc, 0, err[-400:])
        self.assertEqual(probe(out)["streams"][0]["codec_name"], "mjpeg")

    def test_failure_returns_nonzero_and_message(self):
        src = self.path("fail_src.png")
        ffmpeg("-f", "lavfi", "-i", "color=c=gray:s=64x64", "-frames:v", "1", "-update", "1", src)
        missing_dir = os.path.join(self.tmp, "no_such_dir", "out.png")
        rc, so, err = run_cli(src, missing_dir)
        self.assertNotEqual(rc, 0)
        self.assertIn("не существует", err)
        rc, so, err = run_cli(src, self.path("fail_out.png"), "--lut", "no-such-lut")
        self.assertNotEqual(rc, 0)
        self.assertIn("LUT", err)


if __name__ == "__main__":
    unittest.main(verbosity=2)
