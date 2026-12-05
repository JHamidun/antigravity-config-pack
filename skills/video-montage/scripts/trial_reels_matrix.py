#!/usr/bin/env python3
"""trial_reels_matrix.py — a batch of Trial Reels: N hooks x M b-rolls, FFmpeg + Pillow only.

Reel 1 ("Trial Reels matrix"). Every variant = one b-roll + one on-screen hook:
  * the b-roll is cover-cropped to 1080x1920, brought to 30 fps CFR and LOOPED when it is
    shorter than --duration (the loop is bounded by an input-side -t: without it the
    ffmpeg 8 scheduler can hang on a -stream_loop input);
  * the hook is a Pillow plate — a full-frame RGBA PNG 1080x1920 (dark neutral plate,
    white text, colour emoji drawn as a separate run of Segoe UI Emoji) burnt in with the
    FFmpeg `overlay` filter as a separate -i input. No drawtext: Cyrillic, ₽, — and emoji
    look exactly as in the PNG. The plate lives inside the Reels safe band
    x 120..960, y 320..520; text wraps on spaces only, 1-3 lines, the font size is fitted;
  * light per-variant jitter applied BEFORE the plate: zoom 1.01-1.035, start shift of the
    picture 0.05-0.35 s and of the sound 0.05-0.35 s. No flips and no speed changes.
    Jitter is NOT a way to fool the duplicate filter — uniqueness comes from different
    hooks and b-rolls; it only keeps two variants from being byte/pixel twins;
  * optional --anticipation-hook: an open-loop clip hard-cut in front of every variant via
    anticipation_splice.splice(); the plate starts with the main part, never on the hook.

Zero LLM tokens: the hooks are written by a human (or scored beforehand with hook_score.py).

Hooks file:
    .txt  — one hook per line; empty lines and lines starting with # are skipped;
            ids are h01, h02, ...
    .json — [{"id": "ru", "on_screen": "текст плашки", "bridge": "фраза-мостик"}, ...]
            (a plain string instead of an object is accepted as on_screen).

Balanced cap: when N x M combinations exceed --max-variants, pairs are taken along the
diagonals (i, (i + d) mod M) with a greedy balance — every hook and every b-roll gets a
variant before any of them gets a second one. More than 30 variants is allowed but warned:
Meta folds near-identical reels as duplicates.

Result: <out-dir>/<id>.mp4 (exactly one mp4 per variant in the folder root), plate PNGs in
<out-dir>/overlays/, and <out-dir>/manifest.json. Facts in the manifest (duration, codecs,
size, fps, sha256) are probed from the READY files. House format (shared with
anticipation_splice.py): H.264 yuv420p limited range bt709, 1080x1920, 30 fps CFR,
AAC 48 kHz stereo, -14 LUFS per b-roll (ebur128 + static gain), +faststart.

Rules of the house: never writes inside ~/.claude (and other protected roots); a second
run into the same --out-dir is refused BEFORE rendering unless --overwrite; --dry-run does
not decode b-rolls and creates nothing.

Exit codes:
    0  done (or --dry-run plan printed)
    2  bad arguments / bad input / refusal to write (results exist, protected path)
    1  ffmpeg failed or a result did not pass the post-render checks
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import itertools
import json
import os
import pathlib
import random
import re
import sys
import unicodedata

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import anticipation_splice as asp  # noqa: E402  (sibling brick module, stdlib-only import)

TOOL = "trial_reels_matrix.py"
VERSION = "1.0"
WIDTH, HEIGHT, FPS = asp.WIDTH, asp.HEIGHT, asp.FPS

DEFAULT_JOBS_ROOT = r"./video-jobs"
DEFAULT_MAX_VARIANTS = 15
DUPLICATE_WARN_ABOVE = 30
DEFAULT_DURATION = 10.0
MIN_DURATION, MAX_DURATION = 3.0, 90.0
DEFAULT_MAX_HOOK_SEC = 3.0
ZOOM_RANGE = (1.01, 1.035)
SHIFT_RANGE = (0.05, 0.35)
VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".mts", ".m2ts"}

FONT_DIR = pathlib.Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
MAIN_FONT = FONT_DIR / "segoeuib.ttf"         # has Cyrillic, ₽ (U+20BD) and — (U+2014)
EMOJI_FONT = FONT_DIR / "seguiemj.ttf"        # colour emoji (Pillow without raqm: no fallback)

SAFE_BOX = (120, 320, 960, 520)               # x0, y0, x1, y1 (ends exclusive): Reels top text band
PAD_X, PAD_Y = 34, 20
RADIUS = 22
PLATE_RGBA = (20, 20, 20, 255)                # dark NEUTRAL: chroma subsampling of yuv420p cannot tint it
TEXT_RGBA = (255, 255, 255, 255)
FONT_SIZES = tuple(range(76, 29, -2))
LINE_PITCH = 1.16
MAX_LINES = 3
SHORT_GLUE = 2                                # 1-2 character words hang onto the next word
ZERO_WIDTH = {"\ufe0e", "\ufe0f", "\u200d"}  # not drawable without shaping (no raqm)
INTERMEDIATE = {"crf": "10", "preset": "veryfast"}   # main part before the anticipation splice

PRE_OVERLAY = "format=pix_fmts=yuv420p:color_spaces=bt709:color_ranges=tv"
PLATE_CONFORM = ("scale=out_range=tv:out_color_matrix=bt709,"
                 "format=pix_fmts=yuva420p:color_spaces=bt709:color_ranges=tv")


class _Collector(asp.Reporter):
    """Reporter for the inner splice(): collects warnings silently, the caller re-reports them."""

    def warn(self, message: str) -> None:
        if message not in self.warnings:
            self.warnings.append(message)


# --------------------------------------------------------------------------- inputs

def load_hooks(path) -> list[dict]:
    """Hooks from .txt (one per line) or .json ([{id, on_screen, bridge}])."""
    path = pathlib.Path(path).expanduser()
    if not path.is_file():
        raise asp.InputError(f"файл хуков не найден: {path}")
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise asp.InputError(f"не удалось прочитать {path} как UTF-8: {exc}") from exc
    entries: list[tuple] = []
    if path.suffix.lower() == ".json":
        try:
            data = json.loads(raw)
        except ValueError as exc:
            raise asp.InputError(f"{path}: невалидный JSON ({exc})") from exc
        if isinstance(data, dict) and isinstance(data.get("hooks"), list):
            data = data["hooks"]
        if not isinstance(data, list):
            raise asp.InputError(f'{path}: нужен JSON-массив [{{"id", "on_screen", "bridge"}}, ...]')
        for n, item in enumerate(data, 1):
            if isinstance(item, str):
                item = {"on_screen": item}
            if not isinstance(item, dict):
                raise asp.InputError(f"{path}: элемент {n} — не объект и не строка")
            text = item.get("on_screen", item.get("text"))
            bridge = item.get("bridge")
            if not isinstance(text, str) or not text.strip():
                raise asp.InputError(f"{path}: у элемента {n} пустой on_screen")
            if bridge is not None and not isinstance(bridge, str):
                raise asp.InputError(f"{path}: у элемента {n} bridge — не строка")
            hook_id = item.get("id")
            entries.append((None if hook_id in (None, "") else str(hook_id).strip(), text, bridge))
    else:
        for line in raw.splitlines():
            if line.strip() and not line.lstrip().startswith("#"):
                entries.append((None, line, None))
    if not entries:
        raise asp.InputError(f"в {path} нет ни одного хука (пустые строки и # пропускаются)")
    hooks, seen_ids, seen_slugs = [], set(), set()
    for n, (hook_id, text, bridge) in enumerate(entries, 1):
        hook_id = hook_id or f"h{n:02d}"
        if hook_id in seen_ids:
            raise asp.InputError(f"{path}: id хука {hook_id!r} повторяется")
        seen_ids.add(hook_id)
        slug = _unique_slug(hook_id, f"h{n:02d}", seen_slugs)
        hooks.append({"id": hook_id, "slug": slug,
                      "on_screen": re.sub(r"[\r\n\t]+", " ", text).strip(),
                      "bridge": bridge.strip() if isinstance(bridge, str) and bridge.strip() else None})
    return hooks


def collect_brolls(items) -> list[pathlib.Path]:
    """Files as given + video files of given folders (non-recursive, by name); dedup by path."""
    found, seen = [], set()
    for item in items:
        path = pathlib.Path(item).expanduser()
        if path.is_dir():
            files = sorted((f for f in path.iterdir() if f.is_file() and not f.name.startswith(".")
                            and f.suffix.lower() in VIDEO_EXTS), key=lambda f: f.name.casefold())
            if not files:
                raise asp.InputError(f"в папке подложек нет видео ({', '.join(sorted(VIDEO_EXTS))}): {path}")
        elif path.is_file():
            files = [path]
        else:
            raise asp.InputError(f"подложка не найдена: {path}")
        for file in files:
            resolved = file.resolve()
            key = os.path.normcase(str(resolved))
            if key not in seen:
                seen.add(key)
                found.append(resolved)
    if not found:
        raise asp.InputError("не задано ни одной подложки (--brolls)")
    return found


def resolve_out_dir(value) -> pathlib.Path:
    if value is None or not str(value).strip():
        value = pathlib.Path(DEFAULT_JOBS_ROOT) / f"trial-matrix-{_dt.date.today():%Y-%m-%d}"
    path = pathlib.Path(os.path.abspath(os.path.expanduser(str(value))))
    asp.output_allowed(path)                       # ~/.claude, ~/.codex, ~/.brain, ... -> exit 2
    config_dir = os.environ.get("CLAUDE_CONFIG_DIR")
    if config_dir:
        root, resolved = pathlib.Path(config_dir).expanduser().resolve(), path.resolve()
        if resolved == root or resolved.is_relative_to(root):
            raise asp.InputError(f"запись внутрь каталога конфигурации Claude запрещена: {path}")
    if path.exists() and not path.is_dir():
        raise asp.InputError(f"--out-dir указывает на файл, а не на папку: {path}")
    return path


def _unique_slug(text: str, fallback: str, taken: set) -> str:
    slug = re.sub(r"[^0-9A-Za-z_-]+", "_", text).strip("_-")[:40] or fallback
    base, n = slug, 2
    while slug.casefold() in taken:
        slug, n = f"{base}_{n}", n + 1
    taken.add(slug.casefold())
    return slug


# --------------------------------------------------------------------------- planning

def select_pairs(n_hooks: int, n_brolls: int, cap: int) -> list[tuple[int, int]]:
    """(hook, broll) index pairs: diagonal order; under a cap — greedy balanced coverage."""
    order = [(i, (i + d) % n_brolls) for d in range(n_brolls) for i in range(n_hooks)]
    if cap >= len(order):
        return order
    use_h, use_b = [0] * n_hooks, [0] * n_brolls
    remaining, picked = list(order), []
    for _ in range(cap):
        best = min(range(len(remaining)), key=lambda k: (
            use_h[remaining[k][0]] + use_b[remaining[k][1]],
            max(use_h[remaining[k][0]], use_b[remaining[k][1]]), k))
        i, j = remaining.pop(best)
        use_h[i] += 1
        use_b[j] += 1
        picked.append((i, j))
    return picked


def make_jitter(hook_id: str, broll_name: str, seed, taken: set) -> dict:
    """Deterministic per-variant jitter: sha256 of (seed, hook id, b-roll file name)."""
    key = f"{'' if seed is None else seed}|{hook_id}|{broll_name}"
    rng = random.Random(int.from_bytes(hashlib.sha256(key.encode("utf-8")).digest()[:8], "big"))
    jitter = {}
    for _ in range(100):
        jitter = {"zoom": round(rng.uniform(*ZOOM_RANGE), 4),
                  "video_start_shift": round(rng.uniform(*SHIFT_RANGE), 3),
                  "audio_start_shift": round(rng.uniform(*SHIFT_RANGE), 3)}
        signature = (jitter["zoom"], jitter["video_start_shift"], jitter["audio_start_shift"])
        if signature not in taken:
            taken.add(signature)
            break
    return jitter


def _even(value: float) -> int:
    return int(round(value / 2.0)) * 2


# --------------------------------------------------------------------------- the plate (Pillow)

def _is_emoji(ch: str) -> bool:
    cp = ord(ch)
    return cp >= 0x1F000 or 0x2600 <= cp <= 0x27BF or 0x2300 <= cp <= 0x23FF or 0x2B00 <= cp <= 0x2BFF


class _GlyphPlan:
    """Which font draws which character, decided by real glyph presence (mask != .notdef)."""

    def __init__(self, text: str, main_font: pathlib.Path):
        from PIL import ImageFont
        self.main_path = str(main_font)
        self.emoji_path = str(EMOJI_FONT) if EMOJI_FONT.is_file() else None
        fonts = {"main": ImageFont.truetype(self.main_path, 48)}
        if self.emoji_path:
            fonts["emoji"] = ImageFont.truetype(self.emoji_path, 48)
        notdef = {kind: bytes(font.getmask("\uffff")) for kind, font in fonts.items()}
        self.kind: dict[str, str] = {}
        self.missing: list[str] = []
        for ch in dict.fromkeys(text):
            if ch in ZERO_WIDTH or unicodedata.category(ch) in ("Zs", "Cc", "Cf", "Zl", "Zp"):
                continue
            order = ("emoji", "main") if _is_emoji(ch) else ("main", "emoji")
            for kind in order:
                if kind in fonts and bytes(fonts[kind].getmask(ch)) != notdef[kind]:
                    self.kind[ch] = kind
                    break
            else:
                self.kind[ch] = "main"
                self.missing.append(ch)
        self.uses_emoji = "emoji" in self.kind.values()

    def sized(self, size: int) -> "_SizedFonts":
        return _SizedFonts(self, size)


class _SizedFonts:
    def __init__(self, plan: _GlyphPlan, size: int):
        from PIL import ImageFont
        self.plan, self.size = plan, size
        self.main = ImageFont.truetype(plan.main_path, size)
        self.emoji = ImageFont.truetype(plan.emoji_path, size) if plan.uses_emoji else None
        self._width: dict[str, float] = {}

    def runs(self, text: str) -> list[list]:
        """[(font, piece, is_emoji)] runs; zero-width selectors/joiners are dropped."""
        runs: list[list] = []
        for ch in text:
            if ch in ZERO_WIDTH:
                continue
            emoji = self.plan.kind.get(ch) == "emoji" and self.emoji is not None
            font = self.emoji if emoji else self.main
            if runs and runs[-1][0] is font:
                runs[-1][1] += ch
            else:
                runs.append([font, ch, emoji])
        return runs

    def width(self, text: str) -> float:
        if text not in self._width:
            self._width[text] = sum(font.getlength(piece) for font, piece, _ in self.runs(text))
        return self._width[text]

    def vextent(self, text: str) -> tuple[int, int]:
        """Ink extent above (negative) and below the baseline."""
        top = bottom = 0
        for font, piece, _ in self.runs(text):
            if piece.strip():
                box = font.getbbox(piece, anchor="ls")
                top, bottom = min(top, box[1]), max(bottom, box[3])
        return top, bottom


def _words(text: str) -> list[str]:
    return [w for w in text.split(" ") if w]           # split on plain spaces ONLY (keep NBSP)


def _units(text: str) -> list[str]:
    """Unbreakable units: dash/₽/emoji stick to the previous word, digit groups stay together,
    1-2 character words (в, я, на, 5) hang onto the next word."""
    groups: list[list[str]] = []
    for word in _words(text):
        if groups and (not any(ch.isalnum() for ch in word)
                       or (word.isdigit() and groups[-1][-1].isdigit())):
            groups[-1].append(word)
        else:
            groups.append([word])
    units, pending = [], []
    for group in groups:
        if len(group) == 1 and len(group[0]) <= SHORT_GLUE and group[0].isalnum():
            pending += group
            continue
        units.append(" ".join(pending + group))
        pending = []
    if pending:
        if units:
            units[-1] += " " + " ".join(pending)
        else:
            units.append(" ".join(pending))
    return units


def _best_lines(units: list[str], n: int, width_of) -> list[str] | None:
    """Split units into n lines minimising the widest line (balanced wrap)."""
    if n > len(units):
        return None
    best, best_width = None, None
    for cuts in itertools.combinations(range(1, len(units)), n - 1):
        bounds = (0, *cuts, len(units))
        lines = [" ".join(units[a:b]) for a, b in zip(bounds, bounds[1:])]
        widest = max(width_of(line) for line in lines)
        if best_width is None or widest < best_width - 0.5:
            best, best_width = lines, widest
    return best


def layout_plate(text: str, main_font: pathlib.Path) -> dict:
    """Font size + 1-3 line wrap that fits the safe band; nothing is drawn here."""
    plan = _GlyphPlan(text, main_font)
    box_w, box_h = SAFE_BOX[2] - SAFE_BOX[0], SAFE_BOX[3] - SAFE_BOX[1]
    for units in (_units(text), _words(text)):
        for size in FONT_SIZES:
            fonts = plan.sized(size)
            pitch = round(size * LINE_PITCH)
            for n in range(1, MAX_LINES + 1):
                lines = _best_lines(units, n, fonts.width)
                if lines is None:
                    break
                widest = max(fonts.width(line) for line in lines)
                if widest > box_w - 2 * PAD_X:
                    continue                             # too wide: try one more line
                extents = [fonts.vextent(line) for line in lines]
                top = min(k * pitch + e[0] for k, e in enumerate(extents))
                bottom = max(k * pitch + e[1] for k, e in enumerate(extents))
                plate_h = min(box_h, -(-(bottom - top + 2 * PAD_Y) // 4) * 4)
                if bottom - top + 2 * PAD_Y > box_h:
                    break                                # more lines only get taller: smaller size
                plate_w = min(box_w, -(-int(widest + 2 * PAD_X + 0.999) // 4) * 4)
                x0 = WIDTH // 2 - plate_w // 2
                y0 = SAFE_BOX[1] + (box_h - plate_h) // 2
                y0 -= y0 % 2
                free = plate_h - (bottom - top)
                first_baseline = free // 2 - top
                return {"font": str(pathlib.Path(plan.main_path)), "font_size": size, "lines": lines,
                        "plate_box": [x0, y0, x0 + plate_w, y0 + plate_h],
                        "missing_glyphs": list(plan.missing),
                        "emoji_font": plan.emoji_path if plan.uses_emoji else None,
                        "_baselines": [first_baseline + k * pitch for k in range(len(lines))],
                        "_plan": plan}
    raise asp.InputError(f"хук не помещается в плашку даже кеглем {FONT_SIZES[-1]} в {MAX_LINES} строки "
                         f"({len(text)} символов): «{text}» — сократи текст")


def draw_plate(layout: dict, png_path: pathlib.Path) -> None:
    """Full-frame RGBA PNG: transparent everywhere except the plate (clipped to its box)."""
    from PIL import Image, ImageDraw
    x0, y0, x1, y1 = layout["plate_box"]
    width, height = x1 - x0, y1 - y0
    fonts = layout["_plan"].sized(layout["font_size"])
    plate = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(plate)
    draw.rounded_rectangle((0, 0, width - 1, height - 1), radius=RADIUS, fill=PLATE_RGBA)
    for line, baseline in zip(layout["lines"], layout["_baselines"]):
        x = (width - fonts.width(line)) / 2
        for font, piece, emoji in fonts.runs(line):
            draw.text((x, baseline), piece, font=font, fill=TEXT_RGBA, anchor="ls", embedded_color=emoji)
            x += font.getlength(piece)
    canvas = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    canvas.paste(plate, (x0, y0))
    png_path.parent.mkdir(parents=True, exist_ok=True)
    temp = png_path.with_name(f".{png_path.stem}.{os.getpid()}.tmp.png")
    canvas.save(temp, "PNG")
    os.replace(temp, png_path)


def public_overlay(layout: dict, png: pathlib.Path) -> dict:
    data = {"png": str(png), "font": layout["font"], "font_size": layout["font_size"],
            "lines": list(layout["lines"]), "plate_box": list(layout["plate_box"]),
            "missing_glyphs": list(layout["missing_glyphs"])}
    if layout.get("emoji_font"):
        data["emoji_font"] = layout["emoji_font"]
    return data


# --------------------------------------------------------------------------- ffmpeg

def variant_cmd(info: dict, png: pathlib.Path, frames: int, jitter: dict | None, loud: dict,
                temp_path: pathlib.Path, *, crf: str | None = None, preset: str | None = None) -> list[str]:
    """One ffmpeg run: b-roll (looped if short) -> jitter -> plate overlay -> house encode."""
    zoom = jitter["zoom"] if jitter else 1.0
    video_shift = jitter["video_start_shift"] if jitter else 0.0
    audio_shift = jitter["audio_start_shift"] if jitter else 0.0
    zoom_wh = None
    if zoom > 1.0:
        zoom_wh = (max(WIDTH, _even(WIDTH * zoom)), max(HEIGHT, _even(HEIGHT * zoom)))
    need = frames / FPS + max(video_shift, audio_shift) + asp.TAIL_PAD
    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-y", "-v", "error"]
    if _source_length(info) < need:
        cmd += ["-stream_loop", "-1"]
    cmd += ["-t", f"{need:.3f}", "-i", info["path"], "-i", str(png)]
    video = asp.video_conform(info, frames, fit="cover", zoom_wh=zoom_wh, start_shift=video_shift)
    graph = [f"[0:{info['video_index']}]{video},{PRE_OVERLAY}[bv]",
             f"[1:v]{PLATE_CONFORM}[ov]",
             f"[bv][ov]overlay=x=0:y=0:format=yuv420:eof_action=repeat,{asp.FINAL_VIDEO}[v]"]
    if info["has_audio"]:
        audio = asp.audio_conform(frames, gain_db=loud["gain_db"], limiter=loud["limiter"],
                                  start_shift=audio_shift)
        graph.append(f"[0:{info['audio_index']}]{audio}[a]")
    else:
        graph.append(f"{asp.silence_source(frames)}[a]")
    encode = asp.encode_args()
    if crf:
        encode[encode.index("-crf") + 1] = crf
    if preset:
        encode[encode.index("-preset") + 1] = preset
    return cmd + ["-filter_complex", ";".join(graph), "-map", "[v]", "-map", "[a]", *encode, str(temp_path)]


def _source_length(info: dict) -> float:
    lengths = [d for d in (info.get("duration"), info.get("format_duration")) if d and d > 0]
    return min(lengths) if lengths else 0.0


def format_problems(facts: dict, expected: float) -> list[str]:
    problems = []
    video, audio = facts.get("video") or {}, facts.get("audio")
    if (video.get("codec"), video.get("pix_fmt")) != ("h264", "yuv420p"):
        problems.append(f"видео {video.get('codec')}/{video.get('pix_fmt')} вместо h264/yuv420p")
    if (video.get("width"), video.get("height")) != (WIDTH, HEIGHT):
        problems.append(f"кадр {video.get('width')}x{video.get('height')} вместо {WIDTH}x{HEIGHT}")
    if abs((video.get("fps") or 0) - FPS) > 0.01:
        problems.append(f"{video.get('fps')} fps вместо {FPS}")
    if audio is None:
        problems.append("нет аудиопотока")
    elif (audio.get("codec"), audio.get("sample_rate"), audio.get("channels")) != ("aac", asp.SAMPLE_RATE, 2):
        problems.append(f"звук {audio} вместо aac 48 кГц stereo")
    if abs(facts.get("duration", 0) - expected) > asp.DRIFT_LIMIT:
        problems.append(f"длительность {facts.get('duration')} с вместо {expected:.2f} с")
    return problems


# --------------------------------------------------------------------------- the batch

def build_plan(args, reporter: asp.Reporter) -> dict:
    checks = (("--duration", args.duration, MIN_DURATION, MAX_DURATION),
              ("--hook-cut-before-end", args.hook_cut_before_end, 0.0, 30.0),
              ("--max-hook-sec", args.max_hook_sec, 0.1, 60.0),
              ("--lufs", args.lufs, -40.0, -5.0))
    for name, value, low, high in checks:
        if not low <= value <= high:
            raise asp.InputError(f"{name}: нужно число {low:g}..{high:g}, получено {value:g}")
    if args.max_variants < 1:
        raise asp.InputError(f"--max-variants: нужно целое ≥ 1, получено {args.max_variants}")

    out_dir = resolve_out_dir(args.out_dir)
    hooks = load_hooks(args.hooks)
    brolls = collect_brolls(args.brolls)
    font = pathlib.Path(args.font).expanduser() if args.font else MAIN_FONT
    if not font.is_file():
        raise asp.InputError(f"шрифт не найден: {font} (укажи --font)")

    hook_clip, hook_used = None, 0.0
    if args.anticipation_hook:
        hook_clip = asp.probe(args.anticipation_hook)
        if hook_clip["duration"] < args.hook_cut_before_end + asp.MIN_HOOK_TAIL:
            raise asp.InputError(f"--anticipation-hook слишком короткий: {hook_clip['duration']:.2f} с при "
                                 f"--hook-cut-before-end {args.hook_cut_before_end:g}")
        hook_used = asp.frames_for(asp.plan_hook_segment(
            hook_clip["duration"], args.hook_cut_before_end, args.max_hook_sec)) / FPS

    combos = len(hooks) * len(brolls)
    pairs = select_pairs(len(hooks), len(brolls), args.max_variants)
    skipped = combos - len(pairs)
    if skipped:
        covered_h, covered_b = len({i for i, _ in pairs}), len({j for _, j in pairs})
        reporter.warn(f"лимит --max-variants {args.max_variants}: из {combos} комбинаций берём {len(pairs)}, "
                      f"пропущено {skipped}; выбор сбалансирован — охвачено хуков {covered_h}/{len(hooks)}, "
                      f"подложек {covered_b}/{len(brolls)}")
    if len(pairs) > DUPLICATE_WARN_ABOVE:
        reporter.warn(f"{len(pairs)} вариантов — больше {DUPLICATE_WARN_ABOVE}: Meta склеивает почти одинаковые "
                      f"ролики как дубли (фильтр дублей) и режет им охват; для trial reels держи 5–15 "
                      f"сильных вариантов, джиттер от дублей не спасает")

    layouts: dict[str, dict] = {}
    for index in sorted({i for i, _ in pairs}):
        hook = hooks[index]
        layout = layout_plate(hook["on_screen"], font)
        layouts[hook["id"]] = layout
        if layout["missing_glyphs"]:
            message = (f"хук {hook['id']!r}: в шрифтах нет глифов для {''.join(layout['missing_glyphs'])!r} "
                       f"— на плашке будет «тофу»; замени символы или укажи --font")
            if not args.dry_run:
                raise asp.InputError(message)
            reporter.warn(message)

    frames = asp.frames_for(args.duration)
    width = max(2, len(str(len(pairs))))
    broll_slugs: dict[int, str] = {}
    taken_slugs: set = set()
    for j in sorted({j for _, j in pairs}):
        broll_slugs[j] = _unique_slug(brolls[j].stem, f"b{j + 1:02d}", taken_slugs)
    taken_jitter: set = set()
    variants = []
    for k, (i, j) in enumerate(pairs, 1):
        hook, broll = hooks[i], brolls[j]
        vid = f"v{k:0{width}d}-{hook['slug']}-{broll_slugs[j]}"
        variants.append({
            "id": vid, "file": out_dir / f"{vid}.mp4", "hook": hook, "broll": broll,
            "jitter": make_jitter(hook["id"], broll.name, args.seed, taken_jitter) if args.jitter else None,
            "png": out_dir / "overlays" / f"{hook['slug']}.png", "layout": layouts[hook["id"]],
            "expected": round(frames / FPS + hook_used, 3)})
    settings = {"max_variants": args.max_variants, "duration": args.duration, "jitter": bool(args.jitter),
                "seed": args.seed, "font": str(font),
                "anticipation_hook": hook_clip["path"] if hook_clip else None,
                "hook_cut_before_end": args.hook_cut_before_end, "max_hook_sec": args.max_hook_sec,
                "lufs": args.lufs, "overwrite": bool(args.overwrite)}
    return {"out_dir": out_dir, "hooks": hooks, "brolls": brolls, "variants": variants, "frames": frames,
            "combos": combos, "skipped": skipped, "settings": settings, "hook_clip": hook_clip,
            "hook_used": hook_used, "hooks_file": str(pathlib.Path(args.hooks).expanduser().resolve())}


def _variant_head(v: dict) -> dict:
    return {"id": v["id"], "file": str(v["file"]), "hook_id": v["hook"]["id"],
            "on_screen": v["hook"]["on_screen"], "bridge": v["hook"]["bridge"],
            "broll": str(v["broll"]), "jitter": v["jitter"]}


def dry_run_report(plan: dict, reporter: asp.Reporter) -> dict:
    manifest_path = plan["out_dir"] / "manifest.json"
    existing = [p for p in [v["file"] for v in plan["variants"]] + [manifest_path] if p.exists()]
    if existing and not plan["settings"]["overwrite"]:
        reporter.warn(f"в {plan['out_dir']} уже есть результаты ({len(existing)} файл.) — настоящий запуск "
                      f"потребует новой --out-dir или --overwrite")
    variants = []
    for v in plan["variants"]:
        entry = _variant_head(v)
        entry["overlay"] = public_overlay(v["layout"], v["png"])
        entry["anticipation"] = None if not plan["hook_clip"] else {
            "hook_clip": plan["hook_clip"]["path"], "hook_used_sec": round(plan["hook_used"], 3),
            "cut_before_end": plan["settings"]["hook_cut_before_end"]}
        entry["expected_duration"] = v["expected"]
        variants.append(entry)
    return {"tool": TOOL, "version": VERSION, "dry_run": True, "out_dir": str(plan["out_dir"]),
            "hooks_file": plan["hooks_file"], "settings": plan["settings"],
            "counts": {"hooks": len(plan["hooks"]), "brolls": len(plan["brolls"]),
                       "combinations": plan["combos"], "planned": len(variants),
                       "skipped_by_cap": plan["skipped"]},
            "variants": variants,
            "bridge_reminder": asp.BRIDGE_REMINDER if plan["hook_clip"] else None,
            "warnings": reporter.warnings, "notes": reporter.notes}


def _write_json(path: pathlib.Path, data: dict) -> None:
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp, path)


def render_all(plan: dict, reporter: asp.Reporter) -> dict:
    out_dir, settings = plan["out_dir"], plan["settings"]
    manifest_path = out_dir / "manifest.json"
    existing = [p for p in [v["file"] for v in plan["variants"]] + [manifest_path] if p.exists()]
    if existing and not settings["overwrite"]:
        raise asp.InputError(f"в {out_dir} уже есть результаты прошлого прогона ({existing[0].name} и др.) — "
                             f"выбери новую --out-dir или добавь --overwrite")

    # fail fast: every b-roll is probed and measured BEFORE the first render
    infos, louds = {}, {}
    for broll in {v["broll"] for v in plan["variants"]}:
        info = asp.probe(broll)
        label = f"подложка {broll.name}"
        need = plan["frames"] / FPS + SHIFT_RANGE[1] + asp.TAIL_PAD
        if _source_length(info) < need:
            reporter.note(f"{label}: {_source_length(info):.2f} с короче нужных {need:.2f} с — зациклена")
        asp.source_notes(info, label, "cover", reporter)
        louds[broll] = asp.loudness_plan(info, settings["lufs"], duration=min(need, info["format_duration"]),
                                         label=label, reporter=reporter)
        infos[broll] = info

    out_dir.mkdir(parents=True, exist_ok=True)
    stale = sorted(p.name for p in out_dir.glob("*.mp4") if p not in {v["file"] for v in plan["variants"]})
    if stale:
        reporter.warn(f"в {out_dir} лежат посторонние mp4 ({len(stale)}): {', '.join(stale[:5])}")
    drawn = set()
    for v in plan["variants"]:
        if v["png"] not in drawn:
            draw_plate(v["layout"], v["png"])
            drawn.add(v["png"])

    manifest = {"tool": TOOL, "version": VERSION, "dry_run": False, "status": "rendering",
                "created_at": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
                "out_dir": str(out_dir), "hooks_file": plan["hooks_file"], "settings": settings,
                "counts": {"hooks": len(plan["hooks"]), "brolls": len(plan["brolls"]),
                           "combinations": plan["combos"], "rendered": 0, "skipped_by_cap": plan["skipped"]},
                "variants": [],
                "bridge_reminder": asp.BRIDGE_REMINDER if plan["hook_clip"] else None,
                "warnings": reporter.warnings, "notes": reporter.notes}
    work_dir = out_dir / ".work"
    total = len(plan["variants"])
    try:
        for k, v in enumerate(plan["variants"], 1):
            info, loud = infos[v["broll"]], louds[v["broll"]]
            reporter.say(f"  [{k}/{total}] {v['file'].name}")
            anticipation = None
            if plan["hook_clip"]:
                work_dir.mkdir(exist_ok=True)
                main_tmp = work_dir / f"{v['id']}.main.mp4"
                temp = asp.temp_path_for(main_tmp)
                asp.render(variant_cmd(info, v["png"], plan["frames"], v["jitter"], loud, temp,
                                       **INTERMEDIATE), temp, main_tmp)
                inner = _Collector(quiet=True)
                try:
                    result = asp.splice(plan["hook_clip"]["path"], main_tmp, v["file"],
                                        cut_before_end=settings["hook_cut_before_end"],
                                        max_hook_sec=settings["max_hook_sec"], lufs=settings["lufs"],
                                        overwrite=True, reporter=inner)
                finally:
                    main_tmp.unlink(missing_ok=True)
                for message in inner.warnings:
                    reporter.warn(f"склейка: {message}")
                facts = {"duration": result["duration"], "video": result["video"], "audio": result["audio"]}
                digest = result["sha256"]
                anticipation = {"hook_clip": result["hook_clip"], "hook_used_sec": result["hook_used_sec"],
                                "cut_before_end": result["cut_before_end"],
                                "max_hook_sec": result["max_hook_sec"], "bridge_at_sec": result["bridge_at_sec"],
                                "main_duration": result["main_duration"], "loudness": result["loudness"]}
            else:
                temp = asp.temp_path_for(v["file"])
                asp.render(variant_cmd(info, v["png"], plan["frames"], v["jitter"], loud, temp), temp, v["file"])
                facts = asp.probe_output(v["file"])
                asp.verify_decode(v["file"])
                digest = asp.sha256_file(v["file"])
            problems = format_problems(facts, v["expected"])
            if problems:
                raise asp.RenderError(f"{v['file'].name} не прошёл проверку: {'; '.join(problems)}")
            entry = _variant_head(v)
            entry.update({"overlay": public_overlay(v["layout"], v["png"]), "anticipation": anticipation,
                          "duration": facts["duration"], "sha256": digest,
                          "video": facts["video"], "audio": facts["audio"],
                          "loudness": {"target_lufs": settings["lufs"], **loud}})
            manifest["variants"].append(entry)
            manifest["counts"]["rendered"] = len(manifest["variants"])
            _write_json(manifest_path, manifest)          # crash-safe: progress is on disk after each variant
            reporter.say(f"      {facts['duration']:.2f} с, {facts['video']['width']}x{facts['video']['height']} "
                         f"@ {facts['video']['fps']:g} fps, sha256 {digest[:16]}…")
    except BaseException as exc:
        manifest["status"] = "failed"
        manifest["error"] = str(exc) or exc.__class__.__name__
        _write_json(manifest_path, manifest)
        raise
    finally:
        try:
            work_dir.rmdir()
        except OSError:
            pass
    manifest["status"] = "done"
    _write_json(manifest_path, manifest)
    return manifest


# --------------------------------------------------------------------------- CLI

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=TOOL, allow_abbrev=False, formatter_class=argparse.RawDescriptionHelpFormatter,
        description=("Пакет Trial Reels: N хуков × M подложек, чистый FFmpeg + Pillow, ноль токенов LLM.\n"
                     "Каждый вариант: подложка (cover 1080x1920, 30 fps, зациклена при нехватке длины)\n"
                     "+ плашка хука (Pillow PNG через overlay, кириллица/₽/—/эмодзи без тофу)\n"
                     "+ лёгкий джиттер (зум 1.01–1.035, сдвиг старта картинки и звука 0.05–0.35 с;\n"
                     "без отражений и смены скорости). Потолок --max-variants сбалансирован по хукам\n"
                     "и подложкам; больше 30 вариантов — громкое предупреждение про фильтр дублей Meta."),
        epilog=("Коды выхода: 0 — готово; 2 — ошибка аргументов/входа или отказ записи; "
                "1 — упал ffmpeg или проверка результата.\n"
                "Примеры:\n"
                "  python trial_reels_matrix.py --hooks hooks.json --brolls D:\\broll --dry-run\n"
                "  python trial_reels_matrix.py --hooks hooks.txt --brolls a.mp4 b.mp4 --duration 8 --json\n"
                "  python trial_reels_matrix.py --hooks hooks.json --brolls D:\\broll "
                "--anticipation-hook hook.mp4 --out-dir ./video-jobs\\trial-x"))
    parser.add_argument("--hooks", required=True, metavar="TXT|JSON",
                        help=".txt — хук на строку (# и пустые пропускаются); .json — [{id, on_screen, bridge}]")
    parser.add_argument("--brolls", required=True, nargs="+", metavar="DIR_OR_FILE",
                        help="папки (видео внутри, по имени) и/или файлы подложек")
    parser.add_argument("--out-dir", metavar="DIR",
                        help=f"папка результата (деф. {DEFAULT_JOBS_ROOT}\\trial-matrix-<ГГГГ-ММ-ДД>); не в ~/.claude")
    parser.add_argument("--max-variants", type=int, default=DEFAULT_MAX_VARIANTS, metavar="N",
                        help=f"потолок числа роликов (деф. {DEFAULT_MAX_VARIANTS}; >{DUPLICATE_WARN_ABOVE} — предупреждение)")
    parser.add_argument("--duration", type=float, default=DEFAULT_DURATION, metavar="SEC",
                        help=f"длина основной части, {MIN_DURATION:g}..{MAX_DURATION:g} с (деф. {DEFAULT_DURATION:g})")
    parser.add_argument("--jitter", action=argparse.BooleanOptionalAction, default=True,
                        help="лёгкий джиттер зума и старта (деф. включён; --no-jitter выключает)")
    parser.add_argument("--seed", type=int, metavar="INT",
                        help="зерно джиттера (без него — детерминированно от id хука и имени подложки)")
    parser.add_argument("--anticipation-hook", metavar="MP4",
                        help="open-loop клип-крючок жёстким стыком перед каждым вариантом (плашка — после стыка)")
    parser.add_argument("--hook-cut-before-end", type=float, default=0.2, metavar="SEC",
                        help="оборвать крючок за столько секунд до конца (деф. 0.2)")
    parser.add_argument("--max-hook-sec", type=float, default=DEFAULT_MAX_HOOK_SEC, metavar="SEC",
                        help=f"потолок длины крючка (деф. {DEFAULT_MAX_HOOK_SEC:g})")
    parser.add_argument("--lufs", type=float, default=asp.DEFAULT_LUFS, metavar="LUFS",
                        help="целевая громкость звука подложки (деф. -14)")
    parser.add_argument("--font", metavar="TTF", help=f"основной шрифт плашки (деф. {MAIN_FONT})")
    parser.add_argument("--overwrite", action="store_true", help="разрешить перезапись результатов в --out-dir")
    parser.add_argument("--dry-run", action="store_true", help="только план: подложки не читаются, ничего не создаётся")
    parser.add_argument("--json", action="store_true", help="в stdout — один JSON (manifest или план)")
    return parser


def main(argv: list[str] | None = None) -> int:
    asp.setup_console()
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as exc:                    # argparse: --help -> 0, usage error -> 2
        return exc.code if isinstance(exc.code, int) else 2
    reporter = asp.Reporter(json_mode=args.json)
    try:
        plan = build_plan(args, reporter)
        if args.dry_run:
            result = dry_run_report(plan, reporter)
            reporter.say(f"dry-run: {result['counts']['planned']} вариант(ов) из {plan['combos']} комбинаций "
                         f"→ {plan['out_dir']}")
            for v in result["variants"]:
                reporter.say(f"  {v['id']}: «{v['on_screen']}» × {pathlib.Path(v['broll']).name} "
                             f"| {v['overlay']['font_size']} pt, строк {len(v['overlay']['lines'])}")
        else:
            reporter.say(f"рендер {len(plan['variants'])} вариант(ов) → {plan['out_dir']}")
            result = render_all(plan, reporter)
            reporter.say(f"готово: {result['counts']['rendered']} mp4 + manifest.json в {plan['out_dir']}")
            if result["bridge_reminder"]:
                reporter.say(f"мостик: {result['bridge_reminder']}")
    except asp.ToolError as exc:
        print(f"ОШИБКА: {exc}", file=sys.stderr, flush=True)
        if args.json:
            print(json.dumps({"error": str(exc), "exit_code": exc.exit_code, "warnings": reporter.warnings},
                             ensure_ascii=False, indent=2))
        return exc.exit_code
    except OSError as exc:
        print(f"ОШИБКА ввода-вывода: {exc}", file=sys.stderr, flush=True)
        return 1
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
