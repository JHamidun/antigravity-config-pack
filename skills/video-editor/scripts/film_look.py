#!/usr/bin/env python3
"""film_look.py - own film-look emulation for video and stills (ffmpeg only).

Physics-flavoured effects, honest names: this is a "look", not a copy of any
particular stock. Every effect has a strength 0..1; presets are plain dicts and
any command-line flag overrides the preset.

Effects (applied in this order, one ffmpeg pass, no temp files):
  weave      gate weave: sub-pixel jitter of the frame (perspective, cubic)
  soften     mild loss of digital sharpness (small gaussian)
  aberration lateral chromatic aberration growing toward the edges
  lut        optional .cube LUT (same catalogue/escaping as color_grade.py)
  tone       S-curve + lifted blacks + highlight roll-off (+ split toning)
  halation   red-orange glow around bright areas (threshold -> blur -> tint -> screen)
  bloom      wider, whiter, weaker glow
  color      saturation with muted highlights/shadows, warmth/tint
  vignette   radial light fall-off
  grain      luminance dependent, size scaled to frame, held per film frame
  strength   cross-fade of the result with the untouched original

Usage:
  python film_look.py in.mp4 out.mp4 --preset warm-print
  python film_look.py in.mp4 --preview 3.5            # one frame -> PNG
  python film_look.py in.mp4 --compare 3.5            # before | after -> PNG
  python film_look.py in.mp4 out.mov --prores --preset night-neon
  python film_look.py --list-presets
  # two passes around burned-in subtitles: look without grain, then grain and weave only
  python film_look.py cut.mp4 s1.mov --prores --only tone,color,halation,bloom,soften,aberration,vignette
  python film_look.py s2.mov out.mp4 --only grain,weave

Apply it as the LAST video step (after edits and subtitles of the picture, before
loudness normalisation). Audio is copied untouched.
"""
import argparse
import json
import math
import os
import shlex
import shutil
import subprocess
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REF_H = 1080.0  # pixel-based parameters are given for a 1080-line frame

# --- reuse color_grade.py: same LUT catalogue and same path escaping ----------
try:
    if SCRIPT_DIR not in sys.path:
        sys.path.insert(0, SCRIPT_DIR)
    import color_grade as _cg
    LUT_DIR = _cg.LUT_DIR
    BUNDLED = _cg.BUNDLED
    fesc = _cg.fesc
    resolve_lut = _cg.resolve_lut
except Exception:  # pragma: no cover - fallback if color_grade.py is moved
    LUT_DIR = os.path.expanduser("~/.claude/skills/video-generation/luts")
    BUNDLED = {"kodak2383": "Kodak2383_D55.cube"}

    def fesc(p):
        return p.replace("\\", "/").replace(":", "\\:")

    def resolve_lut(name):
        return fesc(os.path.join(LUT_DIR, BUNDLED[name]) if name in BUNDLED else name)


# --- parameters ---------------------------------------------------------------
# key: (lo, hi, help). All numeric; "lut" is a string handled separately.
RANGES = {
    "strength": (0.0, 1.0, "общая сила: 0 даёт исходный кадр, 1 полный эффект"),
    "lut_strength": (0.0, 1.0, "сила LUT"),
    "curve": (0.0, 1.0, "S-кривая (контраст с мягкими тенями и светами)"),
    "lift": (0.0, 1.0, "приподнятые чёрные (выцветшие тени)"),
    "rolloff": (0.0, 1.0, "мягкое плечо светов (света не упираются в белый)"),
    "split": (0.0, 1.0, "тонирование: тени бирюзовые, света тёплые"),
    "warmth": (-1.0, 1.0, "тепло (+) / холод (-)"),
    "tint": (-1.0, 1.0, "оттенок: пурпурный (+) / зелёный (-)"),
    "saturation": (0.0, 2.0, "насыщенность, 1 = без изменений, 0 = чёрно-белое"),
    "sat_hi": (0.0, 1.0, "приглушить цвет в самых светлых областях"),
    "sat_lo": (0.0, 1.0, "приглушить цвет в самых тёмных областях"),
    "halation": (0.0, 1.0, "красно-оранжевое свечение вокруг ярких областей"),
    "halation_radius": (0.2, 8.0, "радиус halation, % высоты кадра"),
    "halation_threshold": (0.2, 0.98, "порог яркости для halation, 0..1"),
    "bloom": (0.0, 1.0, "широкое белое свечение (ниже порог, слабее сила)"),
    "bloom_radius": (0.5, 15.0, "радиус bloom, % высоты кадра"),
    "bloom_threshold": (0.1, 0.98, "порог яркости для bloom, 0..1"),
    "grain": (0.0, 1.0, "сила зерна"),
    "grain_size": (0.8, 6.0, "размер зерна, пикселей при 1080p"),
    "grain_fps": (0.0, 240.0, "частота смены зерна, к/с (0 = каждый кадр); 24 даёт плёночный ритм"),
    "grain_color": (0.0, 1.0, "цветность зерна: 0 только яркость, 1 независимо по каналам"),
    "weave": (0.0, 6.0, "gate weave: дрожание кадра, пикселей при 1080p"),
    "aberration": (0.0, 1.0, "хроматическая аберрация к краям"),
    "vignette": (0.0, 1.0, "виньетка"),
    "soften": (0.0, 1.0, "смягчение цифровой резкости"),
}

BASE = {
    "strength": 1.0, "lut": None, "lut_strength": 1.0,
    "curve": 0.0, "lift": 0.0, "rolloff": 0.0, "split": 0.0,
    "warmth": 0.0, "tint": 0.0, "saturation": 1.0, "sat_hi": 0.0, "sat_lo": 0.0,
    "halation": 0.0, "halation_radius": 1.6, "halation_threshold": 0.72,
    "bloom": 0.0, "bloom_radius": 4.0, "bloom_threshold": 0.60,
    "grain": 0.0, "grain_size": 1.6, "grain_fps": 24.0, "grain_color": 0.30,
    "weave": 0.0, "aberration": 0.0, "vignette": 0.0, "soften": 0.0,
    "seed": 1,
}

# Original looks. Descriptions are ours, they do not imitate any named stock.
PRESETS = {
    "clean": {
        "desc": "почти незаметно: лёгкий контраст, чуть приподнятые чёрные, едва заметное зерно",
        "curve": 0.25, "lift": 0.12, "rolloff": 0.20, "warmth": 0.05,
        "sat_hi": 0.15, "sat_lo": 0.10, "grain": 0.16, "grain_size": 1.4,
        "grain_color": 0.15, "vignette": 0.10, "soften": 0.15,
    },
    "warm-print": {
        "desc": "тёплая печать: мягкие света, выцветшие тени, красноватое гало, живое зерно",
        "curve": 0.55, "lift": 0.35, "rolloff": 0.45, "warmth": 0.35, "tint": 0.08,
        "saturation": 1.04, "sat_hi": 0.35, "sat_lo": 0.22,
        "halation": 0.38, "halation_radius": 1.6, "halation_threshold": 0.74,
        "bloom": 0.20, "bloom_radius": 4.0, "bloom_threshold": 0.62,
        "grain": 0.38, "grain_size": 1.7, "grain_color": 0.30,
        "weave": 0.30, "aberration": 0.12, "vignette": 0.25, "soften": 0.30,
    },
    "cine-teal": {
        "desc": "кино-контраст: бирюзовые тени, тёплые света, умеренное свечение и зерно",
        "curve": 0.62, "lift": 0.25, "rolloff": 0.40, "split": 0.70, "warmth": -0.05,
        "saturation": 1.02, "sat_hi": 0.30, "sat_lo": 0.15,
        "halation": 0.28, "halation_radius": 1.5, "halation_threshold": 0.75,
        "bloom": 0.15, "bloom_radius": 3.5, "bloom_threshold": 0.65,
        "grain": 0.30, "grain_size": 1.6, "grain_color": 0.25,
        "weave": 0.25, "aberration": 0.10, "vignette": 0.30, "soften": 0.25,
    },
    "night-neon": {
        "desc": "ночь и неон: сильные halation и bloom вокруг огней, глубокие тени, цветное зерно",
        "curve": 0.55, "lift": 0.20, "rolloff": 0.30, "split": 0.25, "warmth": -0.05,
        "saturation": 1.12, "sat_hi": 0.20, "sat_lo": 0.12,
        "halation": 0.80, "halation_radius": 2.2, "halation_threshold": 0.58,
        "bloom": 0.55, "bloom_radius": 5.5, "bloom_threshold": 0.45,
        "grain": 0.32, "grain_size": 1.5, "grain_color": 0.40,
        "weave": 0.20, "aberration": 0.35, "vignette": 0.35, "soften": 0.30,
    },
    "bw-contrast": {
        "desc": "чёрно-белое с плотным контрастом, зерно только по яркости, мягкое свечение огней",
        "curve": 0.85, "lift": 0.10, "rolloff": 0.35, "saturation": 0.0,
        "halation": 0.30, "halation_radius": 1.6, "halation_threshold": 0.72,
        "bloom": 0.18, "bloom_radius": 4.0, "bloom_threshold": 0.62,
        "grain": 0.50, "grain_size": 1.8, "grain_color": 0.0,
        "weave": 0.25, "vignette": 0.30, "soften": 0.20,
    },
    "faded-70s": {
        "desc": "выцветшая плёнка 70-х: приподнятые чёрные, тёплые пастельные цвета, крупное зерно",
        "curve": 0.25, "lift": 0.75, "rolloff": 0.60, "warmth": 0.45, "tint": 0.15,
        "saturation": 0.85, "sat_hi": 0.50, "sat_lo": 0.40,
        "halation": 0.30, "halation_radius": 2.0, "halation_threshold": 0.70,
        "bloom": 0.30, "bloom_radius": 5.0, "bloom_threshold": 0.58,
        "grain": 0.55, "grain_size": 2.1, "grain_color": 0.35,
        "weave": 0.45, "aberration": 0.20, "vignette": 0.40, "soften": 0.50,
    },
}
DEFAULT_PRESET = "warm-print"

# effect groups for --only: which parameters each group owns
EFFECT_KEYS = {
    "soften": ("soften",),
    "aberration": ("aberration",),
    "lut": ("lut",),
    "tone": ("curve", "lift", "rolloff", "split"),
    "halation": ("halation",),
    "bloom": ("bloom",),
    "color": ("warmth", "tint", "saturation", "sat_hi", "sat_lo"),
    "vignette": ("vignette",),
    "grain": ("grain",),
    "weave": ("weave",),
}

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}
GRAIN_SIGMA_MAX = 11.0   # 8-bit levels of grain RMS at grain=1 in mid-grey
GRAIN_BLUR = 0.45        # softening of the noise, in low-resolution pixels
LUMA = (0.2126, 0.7152, 0.0722)
PF = "gbrp16le"         # pixel format of the whole chain: planar RGB, 16 bit


def die(msg, code=2):
    print("film_look: ошибка: %s" % msg, file=sys.stderr)
    sys.exit(code)


# --- probing --------------------------------------------------------------------
class Info:
    """What we need to know about the input."""

    def __init__(self):
        self.W = self.H = 0
        self.fps_str = "25"
        self.fps = 25.0
        self.pix_fmt = ""
        self.color_space = ""
        self.color_trc = ""
        self.has_audio = False
        self.is_image = False
        self.duration = 0.0


def _rate(s):
    try:
        n, d = str(s).split("/")
        n, d = float(n), float(d)
        return n / d if d else 0.0
    except Exception:
        try:
            return float(s)
        except Exception:
            return 0.0


def probe(path):
    exe = shutil.which("ffprobe")
    if not exe:
        die("ffprobe не найден в PATH (он идёт вместе с ffmpeg)", 127)
    r = subprocess.run([exe, "-v", "error", "-print_format", "json", "-show_streams",
                        "-show_format", path], capture_output=True)
    if r.returncode != 0:
        die("ffprobe не смог прочитать файл «%s»:\n%s" % (
            path, r.stderr.decode("utf-8", "replace").strip()), 1)
    data = json.loads(r.stdout.decode("utf-8", "replace") or "{}")
    streams = data.get("streams", [])
    vs = [s for s in streams if s.get("codec_type") == "video"
          and not s.get("disposition", {}).get("attached_pic")]
    if not vs:
        die("в файле «%s» нет видео-потока" % path, 1)
    v = vs[0]
    info = Info()
    w, h = int(v.get("width", 0)), int(v.get("height", 0))
    rot = 0
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            try:
                rot = int(round(float(sd["rotation"])))
            except Exception:
                pass
    try:
        rot = rot or int(v.get("tags", {}).get("rotate", 0))
    except Exception:
        pass
    if abs(rot) % 180 == 90:  # ffmpeg autorotates, the graph sees the rotated frame
        w, h = h, w
    info.W, info.H = w, h
    for key in ("avg_frame_rate", "r_frame_rate"):
        if _rate(v.get(key)) > 0.5:
            info.fps_str, info.fps = v[key], _rate(v[key])
            break
    info.pix_fmt = v.get("pix_fmt", "")
    info.color_space = (v.get("color_space") or "").lower()
    info.color_trc = (v.get("color_transfer") or "").lower()
    info.has_audio = any(s.get("codec_type") == "audio" for s in streams)
    fmt = data.get("format", {})
    info.duration = float(fmt.get("duration") or v.get("duration") or 0.0)
    ext = os.path.splitext(path)[1].lower()
    fname = (fmt.get("format_name") or "")
    info.is_image = ext in IMAGE_EXTS or "image2" in fname or fname.endswith("_pipe")
    if info.is_image:
        info.fps_str, info.fps = "25", 25.0
    return info


def pick_matrix(info):
    """YCbCr matrix of the source: tagged value, else what players assume."""
    cs = info.color_space
    if cs == "bt709":
        return "bt709"
    if cs in ("smpte170m", "bt470bg", "bt470m", "fcc", "smpte240m"):
        return "bt601"
    if cs.startswith("bt2020"):
        return "bt2020"
    if info.pix_fmt.startswith("yuvj"):
        return "bt601"  # JFIF
    return "bt709" if (info.H >= 720 or info.W >= 1280) else "bt601"


MATRIX_TAGS = {
    "bt709": ("bt709", "bt709", "bt709"),
    "bt601": ("smpte170m", "smpte170m", "smpte170m"),
    "bt2020": ("bt2020nc", "bt2020", "bt709"),
}


# --- curves ---------------------------------------------------------------------
def _smooth(x):
    return x * x * (3.0 - 2.0 * x)


def _clip(x, lo=0.0, hi=1.0):
    return lo if x < lo else hi if x > hi else x


def _solve_shoulder(ratio):
    """p > 0 with p / (1 - exp(-p)) == ratio (ratio >= 1): slope of the shoulder at its knee."""
    if ratio <= 1.0 + 1e-9:
        return 0.0
    lo, hi = 1e-6, 80.0
    for _ in range(100):
        mid = 0.5 * (lo + hi)
        if mid / (1.0 - math.exp(-mid)) < ratio:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def tone_fn(curve, lift, rolloff):
    """Display-referred film tone curve: S-curve, then shoulder, then lifted blacks."""
    k = 0.6 * curve
    lift_v = 0.10 * lift
    white = 1.0 - 0.07 * rolloff
    knee = 0.82 - 0.17 * rolloff
    p = _solve_shoulder((1.0 - knee) / (white - knee)) if rolloff > 1e-6 else 0.0

    def f(x):
        s = (1.0 - k) * x + k * _smooth(x)
        if p > 0.0 and s > knee:
            t = (s - knee) / (1.0 - knee)
            s = knee + (white - knee) * (1.0 - math.exp(-p * t)) / (1.0 - math.exp(-p))
        return lift_v + (1.0 - lift_v) * s
    return f


# split toning: additive tint for shadows (teal) and highlights (warm orange)
_SPLIT_SHADOW = (-0.035, 0.010, 0.030)
_SPLIT_HIGH = (0.040, 0.005, -0.050)


def curve_strings(P, n=33):
    """Per-channel point lists for ffmpeg `curves`, or None if the tone stage is identity."""
    if P["curve"] <= 0 and P["lift"] <= 0 and P["rolloff"] <= 0 and P["split"] <= 0:
        return None
    f = tone_fn(P["curve"], P["lift"], P["rolloff"])
    out = []
    for c in range(3):
        pts = []
        for i in range(n):
            x = i / (n - 1.0)
            y = f(x)
            y += P["split"] * (_SPLIT_SHADOW[c] * (1.0 - y) ** 2 + _SPLIT_HIGH[c] * y ** 2)
            pts.append("%.5f/%.5f" % (x, _clip(y)))
        out.append(" ".join(pts))
    return out


def color_gains(warmth, tint):
    """Per-channel gains, luma-neutral (mid-grey keeps its brightness)."""
    gr = 1.0 + 0.09 * warmth + 0.02 * tint
    gg = 1.0 - 0.07 * tint
    gb = 1.0 - 0.13 * warmth + 0.02 * tint
    norm = LUMA[0] * gr + LUMA[1] * gg + LUMA[2] * gb
    return gr / norm, gg / norm, gb / norm


def ccm(rows):
    """colorchannelmixer filter string from a 3x3 matrix (rows = output R,G,B)."""
    names = ("rr", "rg", "rb", "gr", "gg", "gb", "br", "bg", "bb")
    flat = [rows[i][j] for i in range(3) for j in range(3)]
    return "colorchannelmixer=" + ":".join("%s=%.5f" % (n, v) for n, v in zip(names, flat))


def mute_curve(P, n=17):
    pts = []
    for i in range(n):
        L = i / (n - 1.0)
        hi = 0.7 * P["sat_hi"] * _smooth(_clip((L - 0.60) / 0.40))
        lo = 0.7 * P["sat_lo"] * (1.0 - _smooth(_clip(L / 0.28)))
        pts.append("%.4f/%.4f" % (L, _clip(hi + lo)))
    return " ".join(pts)


GRAIN_WEIGHT_SHAPE = [(0.0, 0.55), (0.12, 0.90), (0.25, 1.0), (0.50, 1.0),
                      (0.75, 0.62), (1.0, 0.28)]


def _grain_shape(L):
    pts = GRAIN_WEIGHT_SHAPE
    if L <= pts[0][0]:
        return pts[0][1]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if L <= x1:
            t = (L - x0) / (x1 - x0)
            return y0 + (y1 - y0) * _smooth(t)
    return pts[-1][1]


def grain_weights(amount, color):
    """Luminance -> weight points for the grain mask (weight 1.0 = full noise)."""
    s0 = 1.8 * GRAIN_SIGMA_MAX
    fc = math.sqrt((1.0 + 2.0 * color * color) / 3.0)
    k = GRAIN_SIGMA_MAX / (s0 * fc)
    pts = []
    for i in range(17):
        L = i / 16.0
        pts.append("%.4f/%.4f" % (L, _clip(amount * _grain_shape(L) * k)))
    return " ".join(pts)


def grain_alls(grain_px):
    """`noise` strength giving RMS S0 levels after blur and up-scaling."""
    s0 = 1.8 * GRAIN_SIGMA_MAX
    att = 0.62 + 0.09 * _clip((1.25 - grain_px) / 0.25)
    return math.sqrt(3.0) * s0 / att


# --- graph building -------------------------------------------------------------
class Graph:
    def __init__(self):
        self.stmts = []
        self.n = 0

    def new(self, base="v"):
        self.n += 1
        return "%s%d" % (base, self.n)

    def add(self, ins, filters, out=None):
        out = out or self.new()
        self.stmts.append("".join("[%s]" % i for i in ins) + ",".join(filters) + "[%s]" % out)
        return out

    def multi(self, ins, filters, outs):
        self.stmts.append("".join("[%s]" % i for i in ins) + ",".join(filters)
                          + "".join("[%s]" % o for o in outs))
        return outs

    def text(self, sep=";"):
        return sep.join(self.stmts)


def _q(s):
    return "'%s'" % s


def weave_filter(P, info, gfps, k):
    """perspective filter that shifts the frame by a sub-pixel amount per film frame.

    Shift = sine over time + hash noise per film frame, |dy| <= amp, |dx| <= 0.6 amp.
    """
    amp = P["weave"] * k
    if amp <= 0:
        return None
    vfps = info.fps
    idx = "floor(in*%.6f/%.6f)" % (gfps, vfps) if gfps < vfps - 1e-6 else "in"

    def comp(seed, freq, phase, w):
        # hash(n) = frac(sin(n*12.9898 + seed)*43758.5453), mapped to [-1, 1)
        h = ("(2*mod(mod(sin(%s*12.9898+%.4f)*43758.5453,1)+1,1)-1)" % (idx, seed))
        s = "sin(6.283185*%.4f*%s/%.4f+%.4f)" % (freq, idx, gfps if gfps < vfps - 1e-6 else vfps, phase)
        return "(%.5f*(0.6*%s+0.4*%s))" % (w, s, h)
    dx = comp(1.7, 0.83, 0.7, 0.6 * amp)
    dy = comp(5.3, 1.31, 2.1, amp)
    opts = {
        "x0": dx, "y0": dy, "x1": "W+" + dx, "y1": dy,
        "x2": dx, "y2": "H+" + dy, "x3": "W+" + dx, "y3": "H+" + dy,
    }
    body = ":".join("%s=%s" % (kx, _q(v)) for kx, v in opts.items())
    return "perspective=%s:interpolation=cubic:eval=frame" % body


def _soften_filter(amount, sigma):
    """convolution kernel = (1 - amount) * identity + amount * gaussian(sigma), integers only."""
    sigma = min(sigma, 1.3)
    n = 1 if sigma <= 1.0 else 2          # 3x3 or 5x5
    idx = range(-n, n + 1)
    gauss = [[math.exp(-(dx * dx + dy * dy) / (2.0 * sigma * sigma)) for dx in idx] for dy in idx]
    total = sum(sum(r) for r in gauss)
    rows = []
    for yi, dy in enumerate(idx):
        for xi, dx in enumerate(idx):
            v = amount * gauss[yi][xi] / total + ((1.0 - amount) if dx == 0 and dy == 0 else 0.0)
            rows.append(str(int(round(1024.0 * v))))
    flat = " ".join(rows)
    return "convolution=" + ":".join("%dm='%s'" % (i, flat) for i in range(3))


def build_graph(P, info, mode="video"):
    """Return (filter_complex text, output label).

    mode: 'video' | 'image' (single frame out) | 'compare' (before|after, single frame).
    """
    W, H = info.W, info.H
    k = H / REF_H
    single = mode in ("image", "compare") or info.is_image
    matrix = pick_matrix(info)
    vfps = info.fps
    gfps = P["grain_fps"] if P["grain_fps"] > 0 else vfps
    gfps = min(gfps, vfps)   # grain never changes faster than the picture
    g = Graph()
    to_rgb = "scale=flags=bicubic+accurate_rnd+full_chroma_int:in_color_matrix=%s" % matrix

    strength = P["strength"]
    if strength <= 0.0 and mode != "compare":
        # nothing to do: only the output conversion happens (pure re-encode)
        return _output(g, "0:v", info, P, mode, matrix)

    need_ref = mode == "compare" or strength < 1.0
    wv = None if single else weave_filter(P, info, gfps, k)
    src = "0:v"
    ref = None
    if need_ref and wv:
        # the untouched reference must not be weaved: it is converted from its own branch
        a, b = g.multi([src], ["split=2"], [g.new("sw"), g.new("sr")])
        ref = g.add([b], [to_rgb, "format=" + PF], g.new("ref"))
        src = a
    cur = g.add([src], ([wv] if wv else []) + [to_rgb, "format=" + PF], g.new("in"))
    if need_ref and not wv:
        cur, ref = g.multi([cur], ["split=2"], [g.new("wk"), g.new("ref")])

    # soften (film MTF is lower than digital sharpness): the original mixed with a small
    # gaussian, folded into ONE integer kernel (convolution is linear), far cheaper than gblur
    if P["soften"] > 0 and k >= 0.4:
        cur = g.add([cur], [_soften_filter(P["soften"], 0.75 * k)])

    # lateral chromatic aberration: R magnified most, then G, B untouched
    if P["aberration"] > 0:
        a_k = 0.003 * P["aberration"]
        r_, g_, b_ = g.multi([cur], ["split=3"], [g.new("p"), g.new("p"), g.new("p")])
        pr = g.add([r_], ["extractplanes=r",
                          "lenscorrection=cx=0.5:cy=0.5:k1=%.6f:k2=0:i=bilinear" % (-2.0 * a_k)])
        pg = g.add([g_], ["extractplanes=g",
                          "lenscorrection=cx=0.5:cy=0.5:k1=%.6f:k2=0:i=bilinear" % (-a_k)])
        pb = g.add([b_], ["extractplanes=b",
                          "lenscorrection=cx=0.5:cy=0.5:k1=0:k2=0:i=bilinear"])
        # output planes of gbrp are G, B, R: take plane 0 of inputs 0, 1, 2 (pg, pb, pr)
        cur = g.add([pg, pb, pr],
                    ["mergeplanes=map0s=0:map0p=0:map1s=1:map1p=0:map2s=2:map2p=0:format=" + PF])

    # optional LUT
    if P["lut"]:
        lut = "lut3d=file='%s':interp=tetrahedral" % resolve_lut(P["lut"])
        if P["lut_strength"] >= 0.999:
            cur = g.add([cur], [lut])
        elif P["lut_strength"] > 0:
            a, b = g.multi([cur], ["split=2"], [g.new("l"), g.new("l")])
            lb = g.add([b], [lut])
            cur = g.add([a, lb], ["blend=all_mode=normal:all_opacity=%.4f" % (1.0 - P["lut_strength"])])

    # tone: one `curves` pass, per-channel (split toning differs by channel)
    cs = curve_strings(P)
    if cs:
        cur = g.add([cur], ["curves=r='%s':g='%s':b='%s':interp=pchip" % tuple(cs)])

    cur = _glow(g, cur, P, W, H)
    cur = _color(g, cur, P)

    # vignette: static radial mask, built once at low resolution
    if P["vignette"] > 0:
        wl, hl = max(16, W // 8), max(9, H // 8)
        e = ("65535*(1-%.4f*pow(hypot(((X+0.5)/W-0.5)*2,((Y+0.5)/H-0.5)*2)/1.41421356,2))"
             % (0.55 * P["vignette"]))
        mask = g.add([], ["color=c=white:s=%dx%d:r=1:d=1" % (wl, hl), "format=" + PF,
                          "geq=r='%s':g='%s':b='%s'" % (e, e, e),
                          "scale=%d:%d:flags=bicubic" % (W, H)])
        cur = g.add([cur, mask], ["blend=all_mode=multiply"])

    cur = _grain(g, cur, P, info, k, gfps)

    if need_ref:
        left = ref
        if strength < 1.0:
            if mode == "compare":   # the reference is needed twice: as the left half and for the mix
                left, mixref = g.multi([ref], ["split=2"], [g.new("rl"), g.new("rm")])
            else:
                mixref = ref
            cur = g.add([mixref, cur], ["blend=all_mode=normal:all_opacity=%.4f" % (1.0 - strength)])
        if mode == "compare":
            cur = g.add([left, cur], ["hstack=inputs=2"])
    return _output(g, cur, info, P, mode, matrix)


HAL_BOOST = 5.0   # clipped highlights count this much more than "merely bright" ones
BLM_BOOST = 3.0


def _exposure_expr(t, power, boost):
    """lutrgb expression: display value -> normalised 'exposure' of a highlight.

    Display-referred input is clipped at 1.0, but the lights that cause halation are far
    brighter than a white wall. Values close to clipping get an extra weight (boost);
    the result is divided by (1 + boost) so it stays inside 0..1.
    """
    ramp = "clip((val/maxval-%.4f)/%.4f,0,1)" % (t, 1.0 - t)
    if abs(power - 1.0) > 1e-6:
        ramp = "pow(%s,%.3f)" % (ramp, power)
    if boost <= 0:
        return ramp + "*maxval"
    u = "clip((val/maxval-0.9)/0.1,0,1)"
    s = "(%s*%s*(3-2*%s))" % (u, u, u)
    return "%s*(1+%.3f*%s)/%.3f*maxval" % (ramp, boost, s, 1.0 + boost)


# x positions for the glow response: dense near zero (that is where the glow lives), but never
# closer than one 8-bit step, otherwise `curves` refuses the points in 8-bit mode
_GLOW_X = (0.0, 0.004, 0.008, 0.014, 0.022, 0.032, 0.045, 0.06, 0.08, 0.105, 0.135, 0.17,
           0.22, 0.29, 0.38, 0.5, 0.65, 0.82, 1.0)


def _glow_curve(kk, scale):
    """curves points: blurred normalised exposure x -> soft-saturating glow 0..1.

    scale undoes the normalisation, so a blurred clipped light reaches full glow quickly.
    """
    d = 1.0 - math.exp(-kk)
    pts = []
    for x in _GLOW_X:
        y = (1.0 - math.exp(-kk * min(1.0, x * scale))) / d
        pts.append("%.5f/%.5f" % (x, min(1.0, y)))
    return " ".join(pts)


def _glow(g, cur, P, W, H):
    """Halation (red-orange, tight core + long tail) and bloom (wide, whiter) in one screen blend.

    Each glow: threshold at full resolution (lut), area down-scale, blur, soft response,
    tint; then both are added at low resolution and brought back with one bicubic scale.
    """
    h_on, b_on = P["halation"] > 0, P["bloom"] > 0
    if not (h_on or b_on):
        return cur
    sig_h = P["halation_radius"] / 100.0 * H
    sig_b = P["bloom_radius"] / 100.0 * H
    core_h, wide_h = 0.40 * sig_h, 1.70 * sig_h

    def pick_ds(sig):
        # largest down-scale that still leaves the blur a sigma of at least 1.5 low-res pixels
        for cand in (8, 4, 2):
            if sig / cand >= 1.5:
                return cand
        return 1

    def lutrgb(e):
        return "lutrgb=r='%s':g='%s':b='%s'" % (e, e, e)

    def diag(v):
        return ccm([[v[0], 0.0, 0.0], [0.0, v[1], 0.0], [0.0, 0.0, v[2]]])

    n = int(h_on) + int(b_on)
    ids = g.multi([cur], ["split=%d" % (n + 1)], [g.new("gk")] + [g.new("gs") for _ in range(n)])
    keep, srcs = ids[0], ids[1:]
    results = []   # (label, low-res width, low-res height)
    if h_on:
        ds = pick_ds(core_h)
        lw, lh = max(2, W // ds), max(2, H // ds)
        # red layer is exposed by light that went through the base: mostly red, some green
        pre = [lutrgb(_exposure_expr(P["halation_threshold"], 1.35, HAL_BOOST)),
               ccm([[0.70, 0.30, 0.0]] * 3)]
        if ds > 1:
            pre.append("scale=%d:%d:flags=area" % (lw, lh))
        s0 = g.add([srcs[0]], pre)
        s1, s2, s3 = g.multi([s0], ["split=3"], [g.new("hs"), g.new("hs"), g.new("hs")])
        c1 = g.add([s1], ["gblur=sigma=%.3f:steps=3" % max(0.3, core_h / ds)])
        c2 = g.add([s2], ["gblur=sigma=%.3f:steps=3" % max(0.3, wide_h / ds)])
        mix = g.add([c1, c2], ["blend=all_mode=normal:all_opacity=0.5"])
        # the glow belongs OUTSIDE the source: take most of the source back out
        sub = g.add([mix, s3], ["blend=all_mode=subtract:all_opacity=0.8"])
        gain = 0.50 * P["halation"]
        tint = (1.00, 0.32, 0.08)  # red-orange
        lab = g.add([sub], ["curves=all='%s':interp=pchip" % _glow_curve(2.0, 1.0 + HAL_BOOST),
                            diag([gain * t for t in tint])])
        results.append((lab, lw, lh))
    if b_on:
        ds = pick_ds(sig_b)
        lw, lh = max(2, W // ds), max(2, H // ds)
        d = 0.5  # how far the bloom is pulled toward white
        warm = (1.00, 0.96, 0.88)
        rows = [[d * warm[i] * LUMA[j] + ((1.0 - d) if i == j else 0.0) for j in range(3)]
                for i in range(3)]
        pre = [lutrgb(_exposure_expr(P["bloom_threshold"], 1.0, BLM_BOOST)), ccm(rows)]
        if ds > 1:
            pre.append("scale=%d:%d:flags=area" % (lw, lh))
        s0 = g.add([srcs[-1]], pre)
        a, c = g.multi([s0], ["split=2"], [g.new("bs"), g.new("bs")])
        bl = g.add([a], ["gblur=sigma=%.3f:steps=3" % max(0.3, sig_b / ds)])
        sub = g.add([bl, c], ["blend=all_mode=subtract:all_opacity=0.5"])
        gain = 0.45 * P["bloom"]
        lab = g.add([sub], ["curves=all='%s':interp=pchip" % _glow_curve(1.5, 1.0 + BLM_BOOST),
                            diag([gain, gain, gain])])
        results.append((lab, lw, lh))

    if len(results) == 2:
        (la, wa, ha), (lb, wb, hb) = results
        if (wa, ha) != (wb, hb):   # bring the smaller one up to the larger low-res size
            if wb < wa:
                lb = g.add([lb], ["scale=%d:%d:flags=bicubic" % (wa, ha)])
            else:
                la, wa, ha = g.add([la], ["scale=%d:%d:flags=bicubic" % (wb, hb)]), wb, hb
        glow, gw, gh = g.add([la, lb], ["blend=all_mode=addition"]), wa, ha
    else:
        glow, gw, gh = results[0]
    if (gw, gh) != (W, H):
        glow = g.add([glow], ["scale=%d:%d:flags=bicubic" % (W, H)])
    return g.add([keep, glow], ["blend=all_mode=screen"])


def _color(g, cur, P):
    gains = color_gains(P["warmth"], P["tint"])
    s = P["saturation"]
    mute = P["sat_hi"] > 0 or P["sat_lo"] > 0
    neutral_gain = all(abs(v - 1.0) < 1e-4 for v in gains)
    if abs(s - 1.0) < 1e-4 and neutral_gain and not mute:
        return cur
    rows = []
    for i in range(3):
        rows.append([gains[i] * ((1.0 - s) * LUMA[j] + (s if i == j else 0.0)) for j in range(3)])
    if not mute:
        return g.add([cur], [ccm(rows)])
    a, b = g.multi([cur], ["split=2"], [g.new("c"), g.new("c")])
    sat = g.add([a], [ccm(rows)])
    gray = g.add([b], [ccm([[gains[i] * LUMA[j] for j in range(3)] for i in range(3)])])
    # the mask is read from the grey image itself (its channels differ by the few per cent of
    # the colour gains, which does not matter for a smooth muting curve)
    gray_a, gray_m = g.multi([gray], ["split=2"], [g.new("gy"), g.new("gy")])
    mask = g.add([gray_m], ["curves=all='%s':interp=pchip" % mute_curve(P)])
    return g.add([sat, gray_a, mask], ["maskedmerge"])


def _grain(g, cur, P, info, k, gfps):
    amount = P["grain"]
    if amount <= 0:
        return cur
    W, H = info.W, info.H
    px = max(1.0, P["grain_size"] * k)
    wg, hg = max(8, int(round(W / px))), max(8, int(round(H / px)))
    vfps = info.fps
    mid = "(maxval+1)/2"
    midf = "lutrgb=r='%s':g='%s':b='%s'" % (mid, mid, mid)
    c = P["grain_color"]
    keep, small = g.multi([cur], ["split=2"], [g.new("gf"), g.new("gs")])
    mask = g.add([small], [
        "scale=%d:%d:flags=area" % (wg, hg), ccm([list(LUMA)] * 3),
        "curves=all='%s':interp=pchip" % grain_weights(amount, c)])
    held = gfps < vfps - 1e-6   # grain slower than the picture: held over several frames
    nrate = "%.5f" % gfps if held else info.fps_str
    # The grain streams are paired with picture frames by timestamp ("latest grain frame not
    # later than the picture frame"). Picture timestamps in a 1 ms time base (mkv) are rounded
    # and can fall a hair BEFORE the exact k/fps, which would pair them with the previous
    # grain frame. Putting the grain slightly earlier makes the pairing immune to that.
    # (the stream first gets a microsecond time base, otherwise the shift would round away)
    early = "settb=expr=1/1000000,setpts=PTS-%d" % int(min(0.002, 0.25 / max(vfps, 1.0)) * 1e6)
    gmid = g.add([], ["color=c=black:s=%dx%d:r=%s" % (wg, hg, info.fps_str), "format=" + PF, midf,
                      early])
    nchain = ["color=c=black:s=%dx%d:r=%s" % (wg, hg, nrate), "format=" + PF, midf,
              "noise=all_seed=%d:alls=%.3f:allf=t" % (P["seed"], grain_alls(px)),
              _soften_filter(1.0, GRAIN_BLUR)]
    avg = ccm([[1.0 / 3.0] * 3] * 3)
    if c >= 0.999:
        nraw = g.add([], nchain)
    elif c <= 0.001:
        nraw = g.add([], nchain + [avg])
    else:
        full = g.add([], nchain)
        f1, f2 = g.multi([full], ["split=2"], [g.new("nc"), g.new("nl")])
        lum = g.add([f2], [avg])
        nraw = g.add([lum, f1], ["blend=all_mode=normal:all_opacity=%.4f" % (1.0 - c)])
    nraw = g.add([nraw], (["fps=fps=%s" % info.fps_str] if held else []) + [early])
    nmask = g.add([gmid, nraw, mask], ["maskedmerge"])
    up = g.add([nmask], ["scale=%d:%d:flags=bicubic" % (W, H)])
    return g.add([keep, up], ["blend=all_mode=grainmerge:shortest=1"])


def _output(g, cur, info, P, mode, matrix):
    """Output conversion. Returns (graph text, output label)."""
    flags = "bicubic+accurate_rnd+full_chroma_int+error_diffusion"
    chain = []
    if mode in ("image", "compare") or info.is_image:
        if P.get("_out_ext") in (".jpg", ".jpeg"):
            chain += ["scale=flags=%s:out_color_matrix=bt601:out_range=pc" % flags, "format=yuvj420p"]
        else:
            chain += ["scale=flags=%s" % flags, "format=rgb24"]
    else:
        if (info.W % 2) or (info.H % 2):
            chain.append("crop=trunc(iw/2)*2:trunc(ih/2)*2")
        pix = "yuv444p10le" if P.get("_prores") else "yuv420p"
        chain += ["scale=flags=%s:out_color_matrix=%s:out_range=tv" % (flags, matrix), "format=" + pix]
    g.add([cur], chain, "vout")
    return g.text(), "vout"


# --- command line ---------------------------------------------------------------
def _range_type(name, lo, hi):
    def conv(s):
        try:
            v = float(s)
        except ValueError:
            raise argparse.ArgumentTypeError("«%s» не число" % s)
        if v < lo or v > hi or v != v:
            raise argparse.ArgumentTypeError(
                "значение %s вне допустимого диапазона %g..%g" % (s, lo, hi))
        return v
    return conv


def build_parser():
    ap = argparse.ArgumentParser(
        prog="film_look.py",
        description="Плёночный look: halation, bloom, зерно, gate weave, аберрация, тон и цвет "
                    "за один проход ffmpeg. Любой флаг перекрывает пресет.")
    ap.add_argument("input", nargs="?", help="видео (mp4/mov/mkv) или картинка (png/jpg)")
    ap.add_argument("output", nargs="?", help="результат (по умолчанию рядом с входом)")
    ap.add_argument("--preset", default=None, help="пресет (см. --list-presets), по умолчанию %s" % DEFAULT_PRESET)
    ap.add_argument("--list-presets", action="store_true", help="показать пресеты и выйти")
    ap.add_argument("--lut", default=None, help="LUT: имя из каталога (kodak2383) или путь к .cube")
    for key, (lo, hi, help_) in RANGES.items():
        # argparse applies %-formatting to help once more: a bare "%" must be doubled
        ap.add_argument("--" + key.replace("_", "-"), dest=key, default=None,
                        type=_range_type(key, lo, hi), metavar="X",
                        help=("%s [%g..%g]" % (help_, lo, hi)).replace("%", "%%"))
    ap.add_argument("--only", default=None, metavar="EFFECT[,EFFECT]",
                    help="оставить только названные эффекты, остальные выключить (%s); "
                         "нужно для двух проходов: look без зерна, потом субтитры, потом только зерно"
                         % ", ".join(EFFECT_KEYS))
    ap.add_argument("--seed", type=int, default=None, help="зерно воспроизводимо: другое число даёт другое зерно")
    ap.add_argument("--prores", action="store_true", help="prores_ks 4444 10-бит вместо h264 (для дальнейшего монтажа)")
    ap.add_argument("--crf", type=int, default=17, help="качество libx264, по умолчанию 17 (с зерном 20-23 экономит битрейт)")
    ap.add_argument("--enc-preset", default="medium", help="скорость libx264, по умолчанию medium")
    ap.add_argument("--preview", nargs="?", type=float, const=0.0, default=None, metavar="T",
                    help="один кадр на секунде T -> PNG")
    ap.add_argument("--compare", nargs="?", type=float, const=0.0, default=None, metavar="T",
                    help="PNG «до | после» на секунде T")
    ap.add_argument("--dry-run", action="store_true", help="только напечатать команду ffmpeg")
    ap.add_argument("--keep-filter", action="store_true", help="сохранить filter_complex в файл рядом с результатом")
    return ap


def resolve_params(args):
    name = args.preset or DEFAULT_PRESET
    if name not in PRESETS:
        die("неизвестный пресет «%s». Доступно: %s" % (name, ", ".join(PRESETS)))
    P = dict(BASE)
    P.update({k: v for k, v in PRESETS[name].items() if k != "desc"})
    for key in list(RANGES) + ["seed"]:
        v = getattr(args, key, None)
        if v is not None:
            P[key] = v
    if args.lut:
        P["lut"] = args.lut
    if args.only:
        wanted = [w.strip() for w in args.only.split(",") if w.strip()]
        unknown = [w for w in wanted if w not in EFFECT_KEYS]
        if unknown or not wanted:
            die("--only: неизвестный эффект «%s». Доступно: %s" % (
                ", ".join(unknown) or args.only, ", ".join(EFFECT_KEYS)))
        for effect, keys in EFFECT_KEYS.items():
            if effect not in wanted:
                for key in keys:
                    P[key] = BASE[key]
    P["_preset"] = name
    return P


def lut_check(P):
    lut = P.get("lut")
    if not lut:
        return
    if "'" in lut:
        die("в пути к LUT не должно быть апострофа: %s" % lut)
    if lut not in BUNDLED and not os.path.isfile(lut):
        die("LUT не найден: %s (в каталоге есть: %s)" % (lut, ", ".join(BUNDLED)))
    if lut in BUNDLED and not os.path.isfile(os.path.join(LUT_DIR, BUNDLED[lut])):
        die("файл LUT каталога не найден: %s" % os.path.join(LUT_DIR, BUNDLED[lut]))


def default_output(inp, info, args):
    stem, ext = os.path.splitext(inp)
    if args.preview is not None:
        return stem + "_film_preview.png"
    if args.compare is not None:
        return stem + "_film_compare.png"
    if info.is_image:
        return stem + "_film" + (ext if ext.lower() in IMAGE_EXTS else ".png")
    return stem + "_film" + (".mov" if args.prores else ".mp4")


def build_command(P, info, inp, out, args, graph, label, mode):
    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-y", "-loglevel", "warning", "-stats"]
    seek = args.preview if args.preview is not None else args.compare
    if mode in ("image", "compare") and not info.is_image and seek:
        cmd += ["-ss", "%.3f" % seek]
    cmd += ["-i", inp, "-filter_complex", graph, "-map", "[%s]" % label]
    single = mode in ("image", "compare") or info.is_image
    ext = os.path.splitext(out)[1].lower()
    if single:
        cmd += ["-frames:v", "1", "-an", "-update", "1"]
        if ext in (".jpg", ".jpeg"):
            cmd += ["-q:v", "2"]
    else:
        tags = MATRIX_TAGS[pick_matrix(info)]
        if info.has_audio:
            cmd += ["-map", "0:a?", "-c:a", "copy"]
        if P.get("_prores"):
            cmd += ["-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", "yuv444p10le",
                    "-vendor", "apl0"]
        else:
            cmd += ["-c:v", "libx264", "-crf", str(args.crf), "-preset", args.enc_preset,
                    "-pix_fmt", "yuv420p"]
            if ext in (".mp4", ".mov", ".m4v"):
                cmd += ["-movflags", "+faststart"]
        cmd += ["-colorspace", tags[0], "-color_primaries", tags[1], "-color_trc", tags[2],
                "-color_range", "tv"]
    cmd.append(out)
    return cmd


def run_ffmpeg(cmd):
    try:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stderr=subprocess.PIPE)
    except FileNotFoundError:
        die("ffmpeg не найден в PATH", 127)
    tail = bytearray()
    stream = p.stderr
    while True:
        chunk = stream.read1(4096) if hasattr(stream, "read1") else stream.read(4096)
        if not chunk:
            break
        try:
            sys.stderr.buffer.write(chunk)
            sys.stderr.buffer.flush()
        except Exception:
            pass
        tail += chunk
        del tail[:-8000]
    rc = p.wait()
    if rc >= 1 << 31:  # Windows reports negative ffmpeg codes as unsigned
        rc -= 1 << 32
    return rc, tail.decode("utf-8", "replace")


def explain_failure(rc, tail):
    print("\nfilm_look: ошибка: ffmpeg завершился с кодом %d, результат не создан." % rc,
          file=sys.stderr)
    low = tail.lower()
    hints = [
        ("no such file", "файл или папка не найдены: проверь пути входа и выхода"),
        ("permission denied", "нет прав на запись в папку результата"),
        ("invalid argument", "ffmpeg отклонил параметр: сравни команду из --dry-run"),
        ("error initializing filter", "фильтр не собрался: смотри строку выше и файл --keep-filter"),
        ("height not divisible", "нечётный размер кадра для h264"),
        ("not currently supported in container", "контейнер не принимает этот кодек: смени расширение (.mov для --prores)"),
        ("could not write header", "контейнер не принимает звук или видео как есть: смени расширение результата"),
    ]
    for needle, text in hints:
        if needle in low:
            print("  подсказка: " + text, file=sys.stderr)
            break


def print_presets():
    width = max(len(n) for n in PRESETS)
    for n, d in PRESETS.items():
        mark = " (по умолчанию)" if n == DEFAULT_PRESET else ""
        print("  %-*s  %s%s" % (width, n, d["desc"], mark))


def main(argv=None):
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = build_parser()
    args = ap.parse_args(argv)
    if args.list_presets:
        print_presets()
        return 0
    if not args.input:
        ap.error("укажи входной файл (или --list-presets)")
    if not os.path.isfile(args.input):
        die("входной файл не найден: %s" % args.input, 1)
    if args.preview is not None and args.compare is not None:
        ap.error("--preview и --compare вместе не нужны: выбери один")
    if args.crf < 0 or args.crf > 51:
        ap.error("--crf должен быть от 0 до 51")
    P = resolve_params(args)
    lut_check(P)
    if not (args.dry_run or shutil.which("ffmpeg")):
        die("ffmpeg не найден в PATH", 127)
    info = probe(args.input)
    if info.color_trc in ("smpte2084", "arib-std-b67"):
        print("film_look: внимание: вход помечен как HDR (%s). Look рассчитан на Rec.709: "
              "сначала приведи картинку к SDR." % info.color_trc, file=sys.stderr)
    if info.color_space.startswith("bt2020"):
        print("film_look: внимание: матрица BT.2020, тон и цвет рассчитаны на Rec.709.", file=sys.stderr)

    if args.preview is not None:
        mode = "image"
    elif args.compare is not None:
        mode = "compare"
    else:
        mode = "image" if info.is_image else "video"
    P["_prores"] = bool(args.prores) and mode == "video"
    out = args.output or default_output(args.input, info, args)
    if P["_prores"] and os.path.splitext(out)[1].lower() not in (".mov", ".mkv"):
        out = os.path.splitext(out)[0] + ".mov"
        print("film_look: ProRes кладётся в .mov, результат: %s" % out, file=sys.stderr)
    if mode in ("image", "compare") and os.path.splitext(out)[1].lower() not in IMAGE_EXTS:
        out = os.path.splitext(out)[0] + ".png"
    P["_out_ext"] = os.path.splitext(out)[1].lower()
    if os.path.abspath(out) == os.path.abspath(args.input):
        die("результат совпадает со входом: укажи другое имя выходного файла")
    out_dir = os.path.dirname(os.path.abspath(out))
    if not os.path.isdir(out_dir):
        die("папка результата не существует: %s" % out_dir, 1)

    graph, label = build_graph(P, info, mode)
    cmd = build_command(P, info, args.input, out, args, graph, label, mode)

    if args.keep_filter or args.dry_run:
        fpath = out + ".filter.txt"
        try:
            with open(fpath, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(graph.replace(";", ";\n") + "\n")
            print("film_look: filter_complex сохранён: %s" % fpath, file=sys.stderr)
        except OSError as exc:
            print("film_look: не удалось сохранить фильтр: %s" % exc, file=sys.stderr)
    if args.dry_run:
        print(subprocess.list2cmdline(cmd) if os.name == "nt" else shlex.join(cmd))
        return 0

    print("film_look: пресет %s, %dx%d, %s -> %s" % (P["_preset"], info.W, info.H, mode, out),
          file=sys.stderr)
    rc, tail = run_ffmpeg(cmd)
    if rc != 0:
        explain_failure(rc, tail)
        return rc if 0 < rc < 256 else 1
    print("film_look: готово: %s" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
