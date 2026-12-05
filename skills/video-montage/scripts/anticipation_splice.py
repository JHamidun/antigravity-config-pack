#!/usr/bin/env python3
"""anticipation_splice.py — open-loop "anticipation hook" + main clip, one hard cut.

Idea (Reel 3, "Anticipation Open-Loop Cut"): the reel opens with 1.5-3.2 s of a
physical action that is cut BEFORE it resolves (open loop), then hard-cuts into
the talking-head / main clip. This tool does only the mechanical part: takes
`[0, min(max_hook_sec, hook_duration - cut_before_end)]` of the hook clip, conforms
both clips to one house format and joins them with `concat=n=2:v=1:a=1`
(no crossfade, no transition).

House format of the result: 1080x1920, 30 fps CFR, H.264 (libx264, CRF 18),
yuv420p limited range tagged bt709, AAC 48 kHz stereo, +faststart, no metadata.
A clip without an audio stream gets digital silence, so the audio stream always exists.

Examples:
    python anticipation_splice.py --hook-clip hook.mp4 --main-clip talk.mp4 --out reel.mp4
    python anticipation_splice.py --hook-clip hook.mp4 --main-clip talk.mp4 --out reel.mp4 \
        --cut-before-end 0.25 --max-hook-sec 2.8 --json
    python anticipation_splice.py --hook-clip hook.mp4 --main-clip talk.mp4 --out reel.mp4 --dry-run

Loudness (why not `loudnorm`): each segment is brought to the target LUFS (default -14)
separately, so the hook is neither louder nor quieter than the main part. `loudnorm` is
not used on purpose: its one-pass mode needs a 3 s look-ahead and ramps the gain on a
1.5-3 s hook, and its two-pass mode dies on digital silence (`measured_I=-inf`).
Instead every segment is measured with `ebur128` (integrated loudness + true peak) and
gets ONE static gain (`volume`). A look-ahead limiter (`alimiter`, ceiling -2 dBFS) is
added only when the gain would push peaks above the ceiling, and it may take at most
6 dB — beyond that the gain is capped and a warning is issued. Digital silence, a
missing audio stream and segments too short/quiet to measure (below the -70 LUFS gate)
are left at 0 dB instead of failing. The loudness of both halves is re-measured on the
READY file and reported in the JSON.

Colour (ffmpeg 8 specifics, verified on this machine): `-color_range 2` from
edl_render.py makes ffprobe report yuvj420p, so limited range (`tv`) is used here;
`-color_trc/-color_primaries` output flags no longer land, so the tags are set with
`setparams` inside the graph; an untagged source is pre-tagged (bt709 for HD,
smpte170m for SD), otherwise ffmpeg converts it as if it were BT.601 and shifts colours.

Rules of the house kept here: the result is never written inside ~/.claude (and other
protected roots); an existing --out is not overwritten without --overwrite; exactly ONE
file is produced (the temp file lives next to --out and is always removed); the facts in
the JSON (codec, size, fps, duration, sha256) are probed from the READY file.

Exit codes:
    0  done (or --dry-run plan printed)
    2  bad arguments / bad input / refusal to write (exists, protected path)
    1  ffmpeg failed or the result did not pass the post-render checks
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import pathlib
import re
import subprocess
import sys

WIDTH, HEIGHT, FPS = 1080, 1920, 30
SAMPLE_RATE = 48000
SAMPLES_PER_FRAME = SAMPLE_RATE // FPS      # 1600: one video frame == exactly 1600 samples
DEFAULT_LUFS = -14.0
PEAK_CEILING_DB = -2.0                      # limiter ceiling; AAC adds ~1 dB of overshoot on top
MAX_LIMITER_REDUCTION_DB = 6.0              # the limiter may eat at most this much
MAX_BOOST_DB = 20.0                         # never amplify a noise floor by more than this
SILENCE_GATE_LUFS = -69.9                   # ebur128 reports -70.0 when nothing passed the gate
MIN_HOOK_TAIL = 0.5                         # the hook clip must be longer than cut_before_end + this
DRIFT_LIMIT = 0.25                          # allowed |planned - actual| duration, seconds
TAIL_PAD = 1.0                              # cloned last frame reserve, removed by the frame-exact trim

BRIDGE_REMINDER = (
    "Смысловой мостик обязателен: для B2B/EdTech на отметке ~0:03 (сразу после стыка) первая "
    "фраза и/или плашка должны связать действие крючка с темой ролика и дать развязку обещания "
    "— иначе зритель, остановившийся на действии, уйдёт на склейке. Удержание проверять ПОСЛЕ "
    "5-й секунды (досмотр, сохранения, подписки), а не только 3-секундный стоп-скролл. "
    "Крючок — только свой или лицензированный клип: публичная доступность видео не лицензия."
)

LIMITER = (f"alimiter=limit={10 ** (PEAK_CEILING_DB / 20):.4f}:attack=5:release=50"
           f":level=disabled:latency=1")
FINAL_VIDEO = ("format=pix_fmts=yuv420p:color_spaces=bt709:color_ranges=tv,"
               "setparams=color_primaries=bt709:color_trc=bt709")
_YUV_PREFIXES = ("yuv", "nv", "p0", "p2", "p4", "uyvy", "yuyv", "yvyu")
_HDR_TRANSFERS = ("smpte2084", "arib-std-b67")


class ToolError(Exception):
    """Base error carrying the process exit code."""
    exit_code = 2


class InputError(ToolError):
    """Bad arguments, bad input file or a refused write (exit code 2)."""
    exit_code = 2


class RenderError(ToolError):
    """ffmpeg failed or the result did not pass the checks (exit code 1)."""
    exit_code = 1


# --------------------------------------------------------------------------- console

def setup_console() -> None:
    """The Windows console is not UTF-8: make stdout/stderr safe for Cyrillic."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


class Reporter:
    """Human lines go to stdout, or to stderr when stdout is reserved for JSON."""

    def __init__(self, json_mode: bool = False, quiet: bool = False):
        self.json_mode = json_mode
        self.quiet = quiet
        self.warnings: list[str] = []
        self.notes: list[str] = []

    def say(self, message: str) -> None:
        if self.quiet:
            return
        print(message, file=sys.stderr if self.json_mode else sys.stdout, flush=True)

    def warn(self, message: str) -> None:
        if message not in self.warnings:
            self.warnings.append(message)
            print(f"ПРЕДУПРЕЖДЕНИЕ: {message}", file=sys.stderr, flush=True)

    def note(self, message: str) -> None:
        if message not in self.notes:
            self.notes.append(message)
            self.say(f"  · {message}")


# --------------------------------------------------------------------------- small bricks

def run_cmd(cmd: list[str]) -> subprocess.CompletedProcess:
    """Run a tool with an argument list (never through a shell)."""
    try:
        return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", stdin=subprocess.DEVNULL)
    except FileNotFoundError as exc:
        raise InputError(f"не найден исполняемый файл {cmd[0]!r} (нужны ffmpeg и ffprobe в PATH)") from exc


def output_allowed(path) -> pathlib.Path:
    """Refuse to write inside protected roots (config, memory, CLAUDE.md) — as edl_render.py."""
    path = pathlib.Path(path).expanduser().resolve()
    home = pathlib.Path.home()
    for root in (home / ".claude", home / ".agents", home / ".codex", home / ".brain",
                 home / "_casebook", home / "CLAUDE.md"):
        root = root.resolve()
        if path == root or path.is_relative_to(root):
            raise InputError(f"запись внутрь защищённого каталога запрещена: {path}")
    return path


def sha256_file(path) -> str:
    digest = hashlib.sha256()
    with pathlib.Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _float(value, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _rate(value) -> float:
    """'30000/1001' -> 29.97."""
    try:
        num, _, den = str(value).partition("/")
        number = float(num) / (float(den) if den else 1.0)
    except (TypeError, ValueError, ZeroDivisionError):
        return 0.0
    return number if math.isfinite(number) else 0.0


def _ffprobe(path) -> dict:
    result = run_cmd(["ffprobe", "-v", "error", "-print_format", "json",
                      "-show_format", "-show_streams", str(path)])
    if result.returncode:
        raise InputError(f"ffprobe не смог прочитать {path}: {result.stderr.strip()[-400:]}")
    try:
        return json.loads(result.stdout)
    except ValueError as exc:
        raise InputError(f"ffprobe вернул не JSON для {path}") from exc


def probe(path) -> dict:
    """Facts about a source clip.

    Returns: duration (video stream, falls back to container), format_duration,
    audio_duration, has_audio, width/height AS DISPLAYED (rotation applied), fps,
    plus stream indexes and colour tags used to build the filter graph.
    """
    path = pathlib.Path(path).expanduser()
    if not path.is_file():
        raise InputError(f"файл не найден: {path}")
    data = _ffprobe(path)
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not (s.get("disposition") or {}).get("attached_pic")), None)
    if video is None:
        raise InputError(f"в файле нет видеопотока: {path}")
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)

    coded_w, coded_h = int(video.get("width") or 0), int(video.get("height") or 0)
    rotation = int(_float((video.get("tags") or {}).get("rotate")))
    for side in video.get("side_data_list") or []:
        if isinstance(side, dict) and "rotation" in side:
            rotation = int(_float(side["rotation"]))
    width, height = (coded_h, coded_w) if abs(rotation) % 180 == 90 else (coded_w, coded_h)

    format_duration = _float(data.get("format", {}).get("duration"))
    video_duration = _float(video.get("duration")) or format_duration
    audio_duration = _float(audio.get("duration")) if audio else 0.0
    if video_duration <= 0:
        raise InputError(f"не удалось определить длительность: {path}")
    return {
        "path": str(path.resolve()),
        "duration": video_duration,
        "format_duration": format_duration or video_duration,
        "audio_duration": audio_duration,
        "has_audio": audio is not None,
        "width": width, "height": height,
        "coded_width": coded_w, "coded_height": coded_h, "rotation": rotation,
        "fps": _rate(video.get("avg_frame_rate")) or _rate(video.get("r_frame_rate")),
        "video_index": int(video.get("index", 0)),
        "audio_index": int(audio.get("index", 0)) if audio else None,
        "pix_fmt": video.get("pix_fmt") or "",
        "color_space": video.get("color_space") or "",
        "color_transfer": video.get("color_transfer") or "",
        "color_primaries": video.get("color_primaries") or "",
        "color_range": video.get("color_range") or "",
    }


def probe_output(path) -> dict:
    """Facts about a READY file — what goes into JSON/manifest (never the intentions)."""
    data = _ffprobe(path)
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if video is None:
        raise RenderError(f"в результате нет видеопотока: {path}")
    return {
        "duration": round(_float(data.get("format", {}).get("duration")), 3),
        "video": {
            "codec": video.get("codec_name"),
            "pix_fmt": video.get("pix_fmt"),
            "width": int(video.get("width") or 0),
            "height": int(video.get("height") or 0),
            "fps": round(_rate(video.get("avg_frame_rate")) or _rate(video.get("r_frame_rate")), 3),
        },
        "audio": None if audio is None else {
            "codec": audio.get("codec_name"),
            "sample_rate": int(_float(audio.get("sample_rate"))),
            "channels": int(audio.get("channels") or 0),
        },
    }


def plan_hook_segment(hook_duration: float, cut_before_end: float, max_hook_sec: float) -> float:
    """Length of the hook part: cut `cut_before_end` before the action ends, capped by the ceiling."""
    return round(max(0.0, min(float(max_hook_sec), float(hook_duration) - float(cut_before_end))), 6)


def frames_for(seconds: float) -> int:
    """Whole frames inside `seconds` (floor: never longer than planned, never past the cut)."""
    return max(0, int(math.floor(float(seconds) * FPS + 1e-6)))


# --------------------------------------------------------------------------- filter bricks

def color_pretag(info: dict) -> list[str]:
    """Tag an untagged YUV source so ffmpeg 8 does not 'convert' it from assumed BT.601."""
    tagged = (info.get("color_space") or "").lower() not in ("", "unknown", "unspecified", "reserved")
    if tagged or not (info.get("pix_fmt") or "").lower().startswith(_YUV_PREFIXES):
        return []
    dims = (info.get("coded_width") or 0, info.get("coded_height") or 0)
    is_sd = max(dims) < 1280 and min(dims) <= 576
    return ["setparams=colorspace=" + ("smpte170m" if is_sd else "bt709")]


def geometry_filters(fit: str = "cover", zoom_wh: tuple[int, int] | None = None,
                     crop_xy: tuple[int, int] | None = None) -> list[str]:
    """Bring any frame to 1080x1920 SAR 1:1: centre cover-crop (optionally via a zoomed field) or contain."""
    if fit == "contain":
        return [f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease:force_divisible_by=2",
                f"pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2:color=black", "setsar=1"]
    zoom_w, zoom_h = zoom_wh or (WIDTH, HEIGHT)
    filters = [f"scale={zoom_w}:{zoom_h}:force_original_aspect_ratio=increase:force_divisible_by=2",
               f"crop={zoom_w}:{zoom_h}"]
    if (zoom_w, zoom_h) != (WIDTH, HEIGHT):
        crop_x, crop_y = crop_xy or ((zoom_w - WIDTH) // 2, (zoom_h - HEIGHT) // 2)
        filters.append(f"crop={WIDTH}:{HEIGHT}:{int(crop_x)}:{int(crop_y)}")
    filters.append("setsar=1")
    return filters


def video_conform(info: dict, frames: int, *, fit: str = "cover",
                  zoom_wh: tuple[int, int] | None = None, crop_xy: tuple[int, int] | None = None,
                  start_shift: float = 0.0, tail_pad: float = TAIL_PAD) -> str:
    """Filter chain: source video -> exactly `frames` frames of 1080x1920 @ 30 fps CFR."""
    filters = color_pretag(info)
    if start_shift > 0:
        filters += [f"trim=start={start_shift:.3f}", "setpts=PTS-STARTPTS"]
    filters += geometry_filters(fit, zoom_wh, crop_xy)
    filters += [f"fps={FPS}:start_time=0",
                f"tpad=stop_mode=clone:stop_duration={tail_pad:.3f}",
                f"trim=end_frame={int(frames)}", "setpts=PTS-STARTPTS"]
    return ",".join(filters)


def audio_conform(frames: int, *, gain_db: float = 0.0, limiter: bool = False,
                  start_shift: float = 0.0) -> str:
    """Filter chain: source audio -> exactly frames*1600 samples of 48 kHz stereo."""
    filters: list[str] = []
    if start_shift > 0:
        filters += [f"atrim=start={start_shift:.3f}", "asetpts=PTS-STARTPTS"]
    filters += [f"aresample={SAMPLE_RATE}:async=1:first_pts=0",
                "aformat=sample_fmts=fltp:channel_layouts=stereo"]
    if abs(gain_db) >= 0.05:
        filters.append(f"volume={gain_db:.2f}dB")
    if limiter:
        filters.append(LIMITER)
    filters += ["apad", f"atrim=end_sample={int(frames) * SAMPLES_PER_FRAME}", "asetpts=N/SR/TB"]
    return ",".join(filters)


def silence_source(frames: int) -> str:
    """Digital silence of exactly frames*1600 samples (for clips without an audio stream)."""
    return (f"anullsrc=r={SAMPLE_RATE}:cl=stereo,"
            f"atrim=end_sample={int(frames) * SAMPLES_PER_FRAME},asetpts=N/SR/TB")


def encode_args() -> list[str]:
    """One house encode for both tools (flags from edl_render.py, see the docstring for the two deviations)."""
    return ["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
            "-r", str(FPS),
            "-color_range", "tv", "-colorspace", "bt709",
            "-color_trc", "bt709", "-color_primaries", "bt709",
            "-c:a", "aac", "-b:a", "192k", "-ar", str(SAMPLE_RATE), "-ac", "2",
            "-movflags", "+faststart", "-map_metadata", "-1", "-map_chapters", "-1", "-f", "mp4"]


# --------------------------------------------------------------------------- loudness

_SUMMARY_I = re.compile(r"\bI:\s+(-?\d+(?:\.\d+)?|-?inf|nan)\s+LUFS", re.IGNORECASE)
_SUMMARY_PEAK = re.compile(r"\bPeak:\s+(-?\d+(?:\.\d+)?|-?inf|nan)\s+dBFS", re.IGNORECASE)


def measure_loudness(path, *, has_audio: bool = True, audio_index: int | None = None,
                     start: float | None = None, duration: float | None = None) -> dict:
    """Integrated loudness (LUFS) and true peak (dBFS) of [start, start+duration] via ebur128.

    status: ok | silent (digital silence or below the gate) | no_audio | unmeasurable.
    Never raises on silence or on a clip shorter than the 400 ms gating block.
    """
    if not has_audio:
        return {"status": "no_audio", "lufs": None, "peak_db": None}
    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-nostats"]
    if start:
        cmd += ["-ss", f"{start:.6f}"]
    if duration:
        cmd += ["-t", f"{duration:.6f}"]
    cmd += ["-i", str(path), "-map", f"0:{audio_index}" if audio_index is not None else "0:a:0",
            "-vn", "-sn", "-dn",
            "-af", (f"aresample={SAMPLE_RATE},aformat=sample_fmts=fltp:channel_layouts=stereo,"
                    "ebur128=peak=true:framelog=quiet"),
            "-f", "null", "-"]
    result = run_cmd(cmd)
    summary = result.stderr.rsplit("Summary:", 1)[-1] if "Summary:" in result.stderr else ""
    found_i, found_peak = _SUMMARY_I.search(summary), _SUMMARY_PEAK.search(summary)
    if result.returncode or not found_i:
        return {"status": "unmeasurable", "lufs": None, "peak_db": None}
    lufs = _float(found_i.group(1), default=-math.inf)
    peak = _float(found_peak.group(1), default=-math.inf) if found_peak else -math.inf
    if lufs <= SILENCE_GATE_LUFS:
        return {"status": "silent", "lufs": None,
                "peak_db": None if peak == -math.inf else round(peak, 1)}
    return {"status": "ok", "lufs": round(lufs, 1),
            "peak_db": None if peak == -math.inf else round(peak, 1)}


def plan_gain(measured: dict, target_lufs: float) -> dict:
    """One static gain that brings a measured segment to the target; see the module docstring."""
    plan = {"gain_db": 0.0, "limiter": False, "capped": None}
    if measured.get("status") != "ok":
        return plan
    gain = float(target_lufs) - float(measured["lufs"])
    if gain > MAX_BOOST_DB:
        gain, plan["capped"] = MAX_BOOST_DB, "boost"
    peak = measured.get("peak_db")
    if peak is not None and gain > PEAK_CEILING_DB - peak:
        plan["limiter"] = True
        ceiling_gain = PEAK_CEILING_DB - peak + MAX_LIMITER_REDUCTION_DB
        if gain > ceiling_gain:
            gain, plan["capped"] = ceiling_gain, "peak"
    plan["gain_db"] = round(gain, 2)
    return plan


def loudness_plan(info: dict, target_lufs: float, *, duration: float | None, label: str,
                  reporter: "Reporter") -> dict:
    """Measure one source segment and decide its gain; notes/warnings go to the reporter."""
    measured = measure_loudness(info["path"], has_audio=info["has_audio"],
                                audio_index=info["audio_index"], duration=duration)
    plan = plan_gain(measured, target_lufs)
    status = measured["status"]
    if status == "no_audio":
        reporter.note(f"{label}: аудиопотока нет — подставлена цифровая тишина")
    elif status == "silent":
        reporter.note(f"{label}: цифровая тишина или сигнал ниже -70 LUFS — громкость не трогаем")
    elif status == "unmeasurable":
        reporter.warn(f"{label}: громкость измерить не удалось — сегмент оставлен без нормализации")
    if plan["capped"] == "peak":
        reporter.warn(f"{label}: пики не дают дотянуть до {target_lufs:g} LUFS без жёсткого лимитера — "
                      f"усиление ограничено {plan['gain_db']:+.1f} дБ")
    elif plan["capped"] == "boost":
        reporter.warn(f"{label}: очень тихий исходник — усиление ограничено {MAX_BOOST_DB:+.0f} дБ, "
                      f"цель {target_lufs:g} LUFS не достигнута")
    return {"measured_lufs": measured["lufs"], "measured_peak_db": measured["peak_db"],
            "status": status, "gain_db": plan["gain_db"], "limiter": plan["limiter"]}


# --------------------------------------------------------------------------- render helpers

def temp_path_for(out_path: pathlib.Path) -> pathlib.Path:
    return out_path.with_name(f".{out_path.stem}.{os.getpid()}.part.mp4")


def render(cmd: list[str], temp_path: pathlib.Path, out_path: pathlib.Path) -> None:
    """Run ffmpeg into a temp file and move it into place; the temp file never survives."""
    try:
        result = run_cmd(cmd)
        if result.returncode != 0 or not temp_path.is_file() or temp_path.stat().st_size == 0:
            raise RenderError("ffmpeg упал (код %s):\n%s" % (result.returncode, result.stderr.strip()[-1500:]))
        os.replace(temp_path, out_path)
    finally:
        try:
            temp_path.unlink()
        except OSError:
            pass


def verify_decode(path) -> None:
    """Full decode of the result: a file that cannot be decoded is not a result."""
    result = run_cmd(["ffmpeg", "-v", "error", "-xerror", "-nostdin", "-i", str(path), "-f", "null", "-"])
    if result.returncode != 0:
        raise RenderError(f"результат не декодируется: {path}\n{result.stderr.strip()[-800:]}")


def source_notes(info: dict, label: str, fit: str, reporter: "Reporter") -> None:
    """Informational notes about a source: heavy cover-crop, HDR without tone mapping."""
    if fit == "cover" and info["width"] and info["height"]:
        source, target = info["width"] / info["height"], WIDTH / HEIGHT
        kept = min(source, target) / max(source, target)
        if kept < 0.75:
            reporter.note(f"{label}: кадр {info['width']}x{info['height']} — cover-кроп оставляет "
                          f"{kept * 100:.0f}% площади")
    if (info.get("color_transfer") or "").lower() in _HDR_TRANSFERS:
        reporter.note(f"{label}: HDR-исходник ({info['color_transfer']}) сводится в bt709 без "
                      f"тонмаппинга — цвета могут выглядеть плоско")


# --------------------------------------------------------------------------- the splice

def splice(hook_clip, main_clip, out, *, cut_before_end: float = 0.2, max_hook_sec: float = 3.2,
           min_hook_sec: float = 1.5, lufs: float = DEFAULT_LUFS, fit: str = "cover",
           overwrite: bool = False, dry_run: bool = False, reporter: Reporter | None = None) -> dict:
    """Join [0, hook_used] of `hook_clip` and the whole `main_clip` with a hard cut.

    Returns the result dict (the same object the CLI prints with --json).
    Raises InputError (exit code 2) or RenderError (exit code 1).
    """
    reporter = reporter or Reporter(quiet=True)
    for name, value, low, high in (("--cut-before-end", cut_before_end, 0.0, 30.0),
                                   ("--max-hook-sec", max_hook_sec, 0.1, 60.0),
                                   ("--min-hook-sec", min_hook_sec, 0.0, 60.0),
                                   ("--lufs", lufs, -40.0, -5.0)):
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value) \
                or not low <= value <= high:
            raise InputError(f"{name}: нужно число в диапазоне {low:g}..{high:g}, получено {value!r}")
    if fit not in ("cover", "contain"):
        raise InputError(f"--fit: cover или contain, получено {fit!r}")

    hook, main_info = probe(hook_clip), probe(main_clip)
    out_path = output_allowed(out)
    if out_path.suffix.lower() != ".mp4":
        raise InputError("--out должен быть .mp4 (H.264/AAC)")
    if out_path in (pathlib.Path(hook["path"]), pathlib.Path(main_info["path"])):
        raise InputError("--out совпадает с одним из исходников")
    if out_path.is_dir():
        raise InputError(f"--out указывает на каталог: {out_path}")

    if hook["duration"] < cut_before_end + MIN_HOOK_TAIL:
        raise InputError(f"hook-клип слишком короткий: {hook['duration']:.2f} с при "
                         f"--cut-before-end {cut_before_end:g} (нужно не меньше "
                         f"{cut_before_end + MIN_HOOK_TAIL:.2f} с)")
    planned_hook = plan_hook_segment(hook["duration"], cut_before_end, max_hook_sec)
    hook_frames = frames_for(planned_hook)
    main_frames = max(1, int(round(main_info["format_duration"] * FPS)))
    if hook_frames < 1:
        raise InputError("от hook-клипа не осталось ни одного кадра — проверь --max-hook-sec и --cut-before-end")
    hook_used = round(hook_frames / FPS, 3)
    main_used = round(main_frames / FPS, 3)
    expected = round((hook_frames + main_frames) / FPS, 3)

    if hook_used < min_hook_sec:
        reporter.warn(f"крючок вышел {hook_used:.2f} с — короче --min-hook-sec {min_hook_sec:g}: "
                      f"действие может не успеть считаться")
    tail_gap = main_info["audio_duration"] - main_info["duration"]
    if main_info["has_audio"] and abs(tail_gap) > 0.5:
        reporter.warn("main-клип: звук {} картинки на {:.2f} с — {}".format(
            "длиннее" if tail_gap > 0 else "короче", abs(tail_gap),
            "последний кадр заморожен до конца звука" if tail_gap > 0 else "хвост без звука"))
    source_notes(hook, "hook-клип", fit, reporter)
    source_notes(main_info, "main-клип", fit, reporter)

    if out_path.exists() and not overwrite:
        if not dry_run:
            raise InputError(f"файл уже существует: {out_path} — выбери новое имя или добавь --overwrite")
        reporter.warn(f"{out_path} уже существует: настоящий запуск потребует --overwrite")

    hook_loud = loudness_plan(hook, lufs, duration=hook_used, label="hook-клип", reporter=reporter)
    main_loud = loudness_plan(main_info, lufs, duration=None, label="main-клип", reporter=reporter)

    main_pad = TAIL_PAD + max(0.0, main_info["format_duration"] - main_info["duration"])
    graph = [f"[0:{hook['video_index']}]{video_conform(hook, hook_frames, fit=fit)}[hv]",
             f"[1:{main_info['video_index']}]"
             f"{video_conform(main_info, main_frames, fit=fit, tail_pad=main_pad)}[mv]"]
    for tag, index, info, frames, loud in (("ha", 0, hook, hook_frames, hook_loud),
                                           ("ma", 1, main_info, main_frames, main_loud)):
        if info["has_audio"]:
            chain = audio_conform(frames, gain_db=loud["gain_db"], limiter=loud["limiter"])
            graph.append(f"[{index}:{info['audio_index']}]{chain}[{tag}]")
        else:
            graph.append(f"{silence_source(frames)}[{tag}]")
    graph += ["[hv][ha][mv][ma]concat=n=2:v=1:a=1[cv][ca]", f"[cv]{FINAL_VIDEO}[v]"]

    temp_path = temp_path_for(out_path)
    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-y", "-v", "error",
           "-t", f"{hook_used + 1.0:.3f}", "-i", hook["path"],
           "-i", main_info["path"],
           "-filter_complex", ";".join(graph), "-map", "[v]", "-map", "[ca]",
           *encode_args(), str(temp_path)]

    result = {
        "out": str(out_path), "sha256": None, "duration": None,
        "hook_used_sec": hook_used, "cut_before_end": cut_before_end, "main_duration": main_used,
        "expected_duration": expected, "bridge_at_sec": hook_used,
        "hook_clip": hook["path"], "main_clip": main_info["path"],
        "hook_clip_duration": round(hook["duration"], 3),
        "max_hook_sec": max_hook_sec, "min_hook_sec": min_hook_sec, "fit": fit,
        "video": None, "audio": None,
        "loudness": {"target_lufs": lufs, "hook": hook_loud, "main": main_loud},
        "warnings": reporter.warnings, "notes": reporter.notes,
        "bridge_reminder": BRIDGE_REMINDER,
    }
    reporter.say(f"  крючок: {hook['path']}")
    reporter.say(f"    {hook['duration']:.2f} с, берём 0.00–{hook_used:.2f} с "
                 f"(обрыв за {hook['duration'] - hook_used:.2f} с до конца, потолок {max_hook_sec:g} с)")
    reporter.say(f"  основной: {main_info['path']}")
    reporter.say(f"    {main_used:.2f} с целиком; стык на {hook_used:.2f} с; итог ≈ {expected:.2f} с")
    for label, loud in (("крючок", hook_loud), ("основной", main_loud)):
        measured = "—" if loud["measured_lufs"] is None else f"{loud['measured_lufs']:.1f} LUFS"
        reporter.say(f"    громкость {label}: {measured} → усиление {loud['gain_db']:+.2f} дБ"
                     + (" + лимитер" if loud["limiter"] else ""))

    if dry_run:
        result.pop("sha256")
        result.update({"dry_run": True, "ffmpeg_cmd": cmd[:-1] + [str(out_path)]})
        reporter.say("  dry-run: ничего не рендерим. Команда:")
        reporter.say("    " + subprocess.list2cmdline(result["ffmpeg_cmd"]))
        return result

    out_path.parent.mkdir(parents=True, exist_ok=True)
    render(cmd, temp_path, out_path)
    facts = probe_output(out_path)
    result.update({"duration": facts["duration"], "video": facts["video"], "audio": facts["audio"],
                   "sha256": sha256_file(out_path)})
    problems = []
    if abs(facts["duration"] - expected) > DRIFT_LIMIT:
        problems.append(f"длительность {facts['duration']:.2f} с вместо {expected:.2f} с")
    if facts["audio"] is None:
        problems.append("в результате нет аудиопотока")
    if problems:
        raise RenderError(f"результат не прошёл проверку ({'; '.join(problems)}): {out_path}")
    verify_decode(out_path)
    for key, kwargs in (("hook", {"duration": hook_used}), ("main", {"start": hook_used})):
        after = measure_loudness(out_path, **kwargs)
        result["loudness"][key]["result_lufs"] = after["lufs"]
        result["loudness"][key]["result_peak_db"] = after["peak_db"]
        normalised = result["loudness"][key]["status"] == "ok"
        if normalised and after["lufs"] is not None and abs(after["lufs"] - lufs) > 1.0:
            reporter.warn(f"{'крючок' if key == 'hook' else 'основной'}: в готовом файле "
                          f"{after['lufs']:.1f} LUFS при цели {lufs:g} — расхождение больше 1 LU")
    reporter.say(f"\n  готово: {out_path}")
    reporter.say(f"    {facts['duration']:.2f} с, {facts['video']['codec']} {facts['video']['pix_fmt']} "
                 f"{facts['video']['width']}x{facts['video']['height']} @ {facts['video']['fps']:g} fps, "
                 f"{facts['audio']['codec']} {facts['audio']['sample_rate']} Гц")
    reporter.say(f"    sha256 {result['sha256']}")
    reporter.say(f"  мостик на {hook_used:.2f} с: {BRIDGE_REMINDER}")
    return result


# --------------------------------------------------------------------------- CLI

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="anticipation_splice.py", allow_abbrev=False,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=("Open-loop крючок ожидания + основной ролик одним жёстким стыком.\n"
                     "Берёт [0, min(max-hook-sec, длина − cut-before-end)] hook-клипа, приводит оба\n"
                     "клипа к 1080x1920 / 30 fps / yuv420p / AAC 48 кГц stereo, выравнивает громкость\n"
                     "сегментов и склеивает через concat (без кроссфейдов)."),
        epilog=("Коды выхода: 0 — готово; 2 — ошибка аргументов/входа или отказ записи; "
                "1 — упал ffmpeg или проверка результата.\n"
                "Пример: python anticipation_splice.py --hook-clip hook.mp4 --main-clip talk.mp4 "
                "--out reel.mp4 --json"))
    parser.add_argument("--hook-clip", required=True, metavar="MP4", help="клип-крючок (свой или лицензированный)")
    parser.add_argument("--main-clip", required=True, metavar="MP4", help="основной ролик (идёт целиком)")
    parser.add_argument("--out", required=True, metavar="MP4", help="результат (.mp4); не в ~/.claude")
    parser.add_argument("--cut-before-end", type=float, default=0.2, metavar="SEC",
                        help="оборвать крючок за столько секунд до конца клипа (деф. 0.2)")
    parser.add_argument("--max-hook-sec", type=float, default=3.2, metavar="SEC",
                        help="потолок длины крючка (деф. 3.2)")
    parser.add_argument("--min-hook-sec", type=float, default=1.5, metavar="SEC",
                        help="короче — предупреждение, не ошибка (деф. 1.5)")
    parser.add_argument("--lufs", type=float, default=DEFAULT_LUFS, metavar="LUFS",
                        help="целевая громкость каждого сегмента (деф. -14)")
    parser.add_argument("--fit", choices=("cover", "contain"), default="cover",
                        help="cover — кроп по центру (деф.); contain — вписать с полями")
    parser.add_argument("--overwrite", action="store_true", help="разрешить перезапись существующего --out")
    parser.add_argument("--dry-run", action="store_true", help="показать план и команду ffmpeg, не рендерить")
    parser.add_argument("--json", action="store_true", help="в stdout — один JSON-объект с результатом")
    return parser


def main(argv: list[str] | None = None) -> int:
    setup_console()
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as exc:              # argparse: --help -> 0, usage error -> 2
        return exc.code if isinstance(exc.code, int) else 2
    reporter = Reporter(json_mode=args.json)
    try:
        result = splice(args.hook_clip, args.main_clip, args.out,
                        cut_before_end=args.cut_before_end, max_hook_sec=args.max_hook_sec,
                        min_hook_sec=args.min_hook_sec, lufs=args.lufs, fit=args.fit,
                        overwrite=args.overwrite, dry_run=args.dry_run, reporter=reporter)
    except ToolError as exc:
        print(f"ОШИБКА: {exc}", file=sys.stderr, flush=True)
        if args.json:
            print(json.dumps({"error": str(exc), "exit_code": exc.exit_code,
                              "warnings": reporter.warnings}, ensure_ascii=False, indent=2))
        return exc.exit_code
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
