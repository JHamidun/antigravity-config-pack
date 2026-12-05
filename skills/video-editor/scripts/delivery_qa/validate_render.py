#!/usr/bin/env python3
"""Strict ffprobe gate plus optional full decode for ONE rendered video file.

Adapted from: Manus video kit scripts/validate_render.py (owner export 2026-10-13, no LICENSE shipped; independent rewrite, see LICENSE-manus-video-kit.txt).

Run it on the file AFTER the last mux, burn-in or transcode: any later change invalidates the result.
One JSON verdict on stdout, one summary line on stderr, exit code 0 / 1 / 2 / 3 (see --help).
"""
from __future__ import annotations

import re
import sys

sys.dont_write_bytecode = True  # no __pycache__ inside the skill folder
from pathlib import Path  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))  # python -I drops the script folder from sys.path
import _qa_common as qa  # noqa: E402

TOOL = "validate_render"
VFR_REL_TOL = 0.001  # constant-rate files print identical avg and r frame rates; the VFR fixture differs by 23 %
FRAME_RATE_REL_TOL = 0.0001  # a profile may say 29.97 for a 30000/1001 file; 29.97 against 30 still differs by 0.1 % (review F-02, F-03)

VIDEO_KEYS = ("codec_name", "width", "height", "frame_rate", "pixel_format", "bit_rate_min", "bit_rate_max",
              "color_primaries", "color_transfer", "color_space", "color_range")
AUDIO_KEYS = ("required", "codec_name", "sample_rate_hz", "channels", "channel_layout", "bit_rate_min", "bit_rate_max",
              "bit_depth")
VALUE_KEYS = ("video_stream_count", "audio_stream_count", "subtitle_stream_count", "duration_seconds",
              "av_duration_delta_max_s", "video", "audio")
COLOR_KEYS = ("color_primaries", "color_transfer", "color_space", "color_range")
SAR_TEXT = re.compile(r"[0-9]{1,9}:[0-9]{1,9}")

LIMITS = ("ffprobe metadata and, with --decode, a full decode of all video and audio streams show that the container "
          "is well formed and decodable and that stream parameters match the profile. They do not show motion, "
          "captions, lip sync, audio quality or taste: watch and listen to the whole file.")

DESCRIPTION = """\
Strict ffprobe gate for ONE rendered video, with an optional full decode. Run it on the file
AFTER the last mux, burn-in or transcode; any later change invalidates the result.
One JSON verdict on stdout, one summary line on stderr.

Examples:
  validate_render.py final.mp4 --decode
  validate_render.py final.mp4 --profile render-profiles.json --profile-name story-v3-house --strict-profile --decode
"""

EPILOG = qa.EXIT_TABLE + "\nSee video-editor/references/qa-delivery.md\n"


def build_parser() -> qa.ArgParser:
    ap = qa.ArgParser(prog="validate_render.py", description=DESCRIPTION, epilog=EPILOG)
    ap.add_argument("file", metavar="FILE", help="video file to check (a name starting with - works after --)")
    ap.add_argument("--aspect", choices=("landscape", "portrait"),
                    help="required DISPLAY orientation (rotation applied); a square fails both")
    ap.add_argument("--audio", choices=("required", "forbidden", "optional"), default="optional",
                    help="policy for the presence of an audio STREAM (default optional)")
    ap.add_argument("--min-duration", metavar="SEC", help="inclusive lower duration bound in seconds")
    ap.add_argument("--max-duration", metavar="SEC", help="inclusive upper duration bound in seconds")
    ap.add_argument("--max-av-delta", metavar="SEC",
                    help="review when first video and first audio stream durations differ by more")
    ap.add_argument("--profile", metavar="FILE", help="render profile set (templates/delivery_qa/render-profiles.json)")
    ap.add_argument("--profile-name", metavar="NAME", help="profile inside the set (required with --profile)")
    ap.add_argument("--strict-profile", action="store_true",
                    help="fail when the profile lacks its source, date or required fields")
    ap.add_argument("--decode", action="store_true", help="decode every video and audio stream completely")
    ap.add_argument("--report", metavar="PATH", help="also write the JSON report to PATH (never overwrites silently)")
    ap.add_argument("--force", action="store_true", help="allow --report to replace an existing file")
    return ap


# --------------------------------------------------------------------------- profile rules

def _bounded(parent: dict, key: str, label: str, *, minimum=None) -> float | None:
    value = parent.get(key)
    return None if value is None else qa.parse_number(value, label, minimum=minimum, json_value=True)


def _whole(parent: dict, key: str, label: str, *, minimum=None) -> int | None:
    value = parent.get(key)
    return None if value is None else qa.parse_int(value, label, minimum=minimum, json_value=True)


def read_render_profile(profile: dict) -> dict:
    """Validate the types of a render profile and normalise it; hostile or mistyped numbers are exit 3."""
    values = qa.json_object(profile.get("values"), "values")
    unknown = [f"values.{k}" for k in values if k not in VALUE_KEYS]
    video_raw = qa.json_object(values.get("video"), "values.video")
    audio_raw = qa.json_object(values.get("audio"), "values.audio")
    unknown += [f"values.video.{k}" for k in video_raw if k not in VIDEO_KEYS]
    unknown += [f"values.audio.{k}" for k in audio_raw if k not in AUDIO_KEYS]
    duration_raw = qa.json_object(values.get("duration_seconds"), "values.duration_seconds")
    unknown += [f"values.duration_seconds.{k}" for k in duration_raw if k not in ("minimum", "maximum")]

    duration = {"minimum": _bounded(duration_raw, "minimum", "values.duration_seconds.minimum", minimum=0),
                "maximum": _bounded(duration_raw, "maximum", "values.duration_seconds.maximum", minimum=0)}
    if None not in duration.values() and duration["minimum"] > duration["maximum"]:
        raise qa.QAInputError("values.duration_seconds.minimum is greater than maximum")

    frame_rate = video_raw.get("frame_rate")
    video = {
        "codec_name": qa.json_text(video_raw.get("codec_name"), "values.video.codec_name"),
        "width": _whole(video_raw, "width", "values.video.width", minimum=1),
        "height": _whole(video_raw, "height", "values.video.height", minimum=1),
        "frame_rate": None if frame_rate in (None, "") else qa.parse_ratio(frame_rate, "values.video.frame_rate"),
        "frame_rate_text": None if frame_rate in (None, "") else str(frame_rate),
        "pixel_format": qa.json_text(video_raw.get("pixel_format"), "values.video.pixel_format"),
        "bit_rate_min": _bounded(video_raw, "bit_rate_min", "values.video.bit_rate_min", minimum=0),
        "bit_rate_max": _bounded(video_raw, "bit_rate_max", "values.video.bit_rate_max", minimum=0),
    }
    for key in COLOR_KEYS:
        video[key] = qa.json_text(video_raw.get(key), f"values.video.{key}")
    required = audio_raw.get("required")
    if required is not None and not isinstance(required, bool):
        raise qa.QAInputError("values.audio.required must be true, false or null")
    audio = {
        "required": required,
        "codec_name": qa.json_text(audio_raw.get("codec_name"), "values.audio.codec_name"),
        "sample_rate_hz": _whole(audio_raw, "sample_rate_hz", "values.audio.sample_rate_hz", minimum=1),
        "channels": _whole(audio_raw, "channels", "values.audio.channels", minimum=1),
        "channel_layout": qa.json_text(audio_raw.get("channel_layout"), "values.audio.channel_layout"),
        "bit_depth": _whole(audio_raw, "bit_depth", "values.audio.bit_depth", minimum=1),
        "bit_rate_min": _bounded(audio_raw, "bit_rate_min", "values.audio.bit_rate_min", minimum=0),
        "bit_rate_max": _bounded(audio_raw, "bit_rate_max", "values.audio.bit_rate_max", minimum=0),
    }
    for section, label in ((video, "video"), (audio, "audio")):
        low, high = section["bit_rate_min"], section["bit_rate_max"]
        if low is not None and high is not None and low > high:
            raise qa.QAInputError(f"values.{label}.bit_rate_min is greater than bit_rate_max")
    return {
        "counts": {key: _whole(values, key, f"values.{key}", minimum=0)
                   for key in ("video_stream_count", "audio_stream_count", "subtitle_stream_count")},
        "duration": duration,
        "av_delta": _bounded(values, "av_duration_delta_max_s", "values.av_duration_delta_max_s", minimum=0),
        "video": video, "audio": audio, "unknown_fields": unknown,
        "required_checks": profile.get("required_checks"),
    }


def strict_missing(profile: dict, rules: dict) -> list[str]:
    """Everything a strict render profile lacks, as short field names (empty list = complete)."""
    missing: list[str] = []
    spec = profile.get("spec_source")
    if not isinstance(spec, str) or not spec.strip():
        missing.append("spec_source")
    if not qa.valid_date(profile.get("checked_at")):
        missing.append("checked_at")
    checks = rules["required_checks"]
    if not isinstance(checks, dict):
        missing.append("required_checks")
        checks = {}
    if not isinstance(checks.get("duration"), bool):
        missing.append("required_checks.duration")
    lists: dict[str, list] = {}
    for kind, allowed in (("video", VIDEO_KEYS), ("audio", AUDIO_KEYS)):
        raw = checks.get(kind)
        if not isinstance(raw, list) or not all(isinstance(x, str) for x in raw):
            missing.append(f"required_checks.{kind}")
            raw = []
        for name in raw:
            if name not in allowed:
                missing.append(f"required_checks.{kind}.{name} (unknown field)")
        lists[kind] = [x for x in raw if x in allowed]
    for name in ("codec_name", "width", "height", "frame_rate"):
        if name not in lists["video"]:
            missing.append(f"required_checks.video.{name}")
    audio_required = rules["audio"]["required"]
    if audio_required is not False:
        for name in ("codec_name", "sample_rate_hz"):
            if name not in lists["audio"]:
                missing.append(f"required_checks.audio.{name}")
    if audio_required is None:
        missing.append("values.audio.required")
    for kind in ("video", "audio"):
        for name in lists[kind]:
            if rules[kind].get(name) is None:
                missing.append(f"values.{kind}.{name}")
    if checks.get("duration") is True and rules["duration"]["minimum"] is None and rules["duration"]["maximum"] is None:
        missing.append("values.duration_seconds")
    return missing


# --------------------------------------------------------------------------- measurement

def _rotation(stream: dict) -> tuple[int, bool]:
    """Display rotation in degrees (0/90/180/270) and whether the stored value was not a multiple of 90."""
    raw = None
    for item in stream.get("side_data_list") or []:
        if isinstance(item, dict) and item.get("side_data_type") == "Display Matrix":
            raw = qa.safe_float(item.get("rotation"))
            break
    if raw is None and isinstance(stream.get("tags"), dict):
        raw = qa.safe_float(stream["tags"].get("rotate"))  # older ffprobe builds
    if raw is None:
        return 0, False
    degrees = int(round(raw)) % 360
    return (0, True) if degrees % 90 else (degrees, False)


def _ratio_text(value) -> str | None:
    return value if qa.ratio_or_none(value) is not None else None


def _describe_video(stream: dict) -> dict:
    width, height = qa.safe_int(stream.get("width")), qa.safe_int(stream.get("height"))
    rotation, unusual = _rotation(stream)
    swap = rotation in (90, 270)
    shown_w, shown_h = (height, width) if swap else (width, height)
    if shown_w and shown_h:
        orientation = "landscape" if shown_w > shown_h else "portrait" if shown_h > shown_w else "square"
    else:
        orientation = None
    avg, real = _ratio_text(stream.get("avg_frame_rate")), _ratio_text(stream.get("r_frame_rate"))
    rate = avg if avg is not None else real
    mode = "unknown"
    if avg is not None and real is not None:
        a, r = qa.ratio_or_none(avg), qa.ratio_or_none(real)
        mode = "vfr" if abs(a - r) / r > VFR_REL_TOL else "cfr"
    sar = stream.get("sample_aspect_ratio")
    return {
        "index": qa.safe_int(stream.get("index")), "codec": qa.token(stream.get("codec_name")),
        "width": width, "height": height, "rotation_deg": rotation, "display_width": shown_w, "display_height": shown_h,
        "orientation": orientation, "frame_rate": rate, "r_frame_rate": real, "frame_rate_mode": mode,
        "pixel_format": qa.token(stream.get("pix_fmt")),
        "sample_aspect_ratio": sar if isinstance(sar, str) and SAR_TEXT.fullmatch(sar) else None,
        "bit_rate": qa.safe_int(stream.get("bit_rate")), "duration_seconds": qa.safe_float(stream.get("duration")),
        "color_tags": {key: qa.token(stream.get(key)) for key in COLOR_KEYS},
        "_unusual_rotation": unusual,
    }


def _describe_audio(stream: dict) -> dict:
    depth = qa.safe_int(stream.get("bits_per_raw_sample")) or qa.safe_int(stream.get("bits_per_sample")) or None
    return {
        "index": qa.safe_int(stream.get("index")), "codec": qa.token(stream.get("codec_name")),
        "sample_rate": qa.safe_int(stream.get("sample_rate")), "channels": qa.safe_int(stream.get("channels")),
        "channel_layout": qa.token(stream.get("channel_layout")), "bit_depth": depth,
        "bit_rate": qa.safe_int(stream.get("bit_rate")), "duration_seconds": qa.safe_float(stream.get("duration")),
    }


def _square_sar(text) -> bool | None:
    """True/False for a known sample aspect ratio, None when unknown (0:1 or absent)."""
    if not isinstance(text, str) or ":" not in text:
        return None
    left, right = text.split(":", 1)
    if not (left.isdigit() and right.isdigit()) or int(left) == 0 or int(right) == 0:
        return None
    return int(left) == int(right)


def describe_media(data: dict) -> dict:
    streams = [s for s in data.get("streams") or [] if isinstance(s, dict)]
    video, audio, ignored = [], [], 0
    subtitles = 0
    for stream in streams:
        kind = stream.get("codec_type")
        if kind == "video":
            if isinstance(stream.get("disposition"), dict) and stream["disposition"].get("attached_pic") == 1:
                ignored += 1  # cover art is not a video track
                continue
            video.append(_describe_video(stream))
        elif kind == "audio":
            audio.append(_describe_audio(stream))
        elif kind == "subtitle":
            subtitles += 1
    fmt = data.get("format") if isinstance(data.get("format"), dict) else {}
    duration = qa.safe_float(fmt.get("duration"))
    if duration is None and video:
        duration = video[0]["duration_seconds"]
    delta = None
    if video and audio and video[0]["duration_seconds"] is not None and audio[0]["duration_seconds"] is not None:
        delta = abs(video[0]["duration_seconds"] - audio[0]["duration_seconds"])
    return {"container": qa.token(fmt.get("format_name"), 128), "duration_seconds": duration,
            "video_stream_count": len(video), "audio_stream_count": len(audio), "subtitle_stream_count": subtitles,
            "attached_picture_count": ignored, "video": video, "audio": audio,
            "av_duration_delta_seconds": delta}


def public_media(media: dict) -> dict:
    """The `media` report key: internal underscore fields dropped, cover-art count shown only when present."""
    shown = {k: v for k, v in media.items() if k != "attached_picture_count" or v}
    shown["video"] = [{k: v for k, v in stream.items() if not k.startswith("_")} for stream in media["video"]]
    return shown


# --------------------------------------------------------------------------- comparisons

def _mismatch(field: str, expected, actual) -> dict:
    return qa.entry("profile_mismatch", f"{field} is {actual!r} but the profile requires {expected!r}.",
                    field=field, expected=expected, actual=actual)


def _unverifiable(field: str) -> dict:
    return qa.entry("profile_unverifiable", f"{field} is asserted by the profile but the file does not state it.", field=field)


def _same_number(a: float, b: float) -> bool:
    return round(a, 6) == round(b, 6)


def _expect_text(errors, field, actual, expected):
    if expected is not None and (actual is None or actual.lower() != expected.lower()):
        errors.append(_mismatch(field, expected, actual))


def _expect_whole(errors, field, actual, expected):
    if expected is None:
        return
    if actual is None:
        errors.append(_unverifiable(field))
    elif actual != expected:
        errors.append(_mismatch(field, expected, actual))


def _expect_range(errors, field, actual, low, high):
    if low is None and high is None:
        return
    if actual is None:
        errors.append(_unverifiable(field))
    elif (low is not None and actual < low) or (high is not None and actual > high):
        errors.append(_mismatch(field, {"minimum": low, "maximum": high}, actual))


def compare_profile(rules: dict, media: dict, errors: list) -> None:
    for key, actual in (("video_stream_count", media["video_stream_count"]), ("audio_stream_count", media["audio_stream_count"]),
                        ("subtitle_stream_count", media["subtitle_stream_count"])):
        _expect_whole(errors, key, actual, rules["counts"][key])
    duration = rules["duration"]
    if duration["minimum"] is not None or duration["maximum"] is not None:
        value = media["duration_seconds"]
        if value is None:
            errors.append(_unverifiable("duration_seconds"))
        elif ((duration["minimum"] is not None and round(value, 6) < round(duration["minimum"], 6))
              or (duration["maximum"] is not None and round(value, 6) > round(duration["maximum"], 6))):
            errors.append(_mismatch("duration_seconds", {"minimum": duration["minimum"], "maximum": duration["maximum"]},
                                    round(value, 3)))
    wanted = rules["video"]
    asserts_video = any(v is not None for k, v in wanted.items() if k != "frame_rate_text")
    if asserts_video and not media["video"]:
        errors.append(qa.entry("profile_unverifiable", "The profile asserts video fields but the file has no video stream.",
                               field="video_stream[1]"))
    for number, stream in enumerate(media["video"], 1):
        prefix = f"video_stream[{number}]"
        _expect_text(errors, f"{prefix}.codec_name", stream["codec"], wanted["codec_name"])
        _expect_whole(errors, f"{prefix}.width", stream["width"], wanted["width"])
        _expect_whole(errors, f"{prefix}.height", stream["height"], wanted["height"])
        _expect_text(errors, f"{prefix}.pixel_format", stream["pixel_format"], wanted["pixel_format"])
        for key in COLOR_KEYS:
            _expect_text(errors, f"{prefix}.{key}", stream["color_tags"][key], wanted[key])
        if wanted["frame_rate"] is not None:
            # A constant-rate stream is judged by its nominal rate (r_frame_rate), as the house gate final_check.py does: the average depends on
            # the track time scale (181000/6033 for 30 fps at 1/1000). Every other stream is judged by its average.
            shown_rate = stream["r_frame_rate"] if stream["frame_rate_mode"] == "cfr" and stream["r_frame_rate"] else stream["frame_rate"]
            actual = qa.ratio_or_none(shown_rate)
            if actual is None:
                errors.append(_unverifiable(f"{prefix}.frame_rate"))
            elif abs(float(actual) - float(wanted["frame_rate"])) / float(wanted["frame_rate"]) > FRAME_RATE_REL_TOL:
                errors.append(_mismatch(f"{prefix}.frame_rate", wanted["frame_rate_text"], shown_rate))
        _expect_range(errors, f"{prefix}.bit_rate", stream["bit_rate"], wanted["bit_rate_min"], wanted["bit_rate_max"])
    audio = rules["audio"]
    if audio["required"] is True and not media["audio"]:
        errors.append(_mismatch("audio.required", True, False))
    if audio["required"] is False and media["audio"]:
        errors.append(_mismatch("audio.required", False, True))
    for number, stream in enumerate(media["audio"], 1):
        prefix = f"audio_stream[{number}]"
        _expect_text(errors, f"{prefix}.codec_name", stream["codec"], audio["codec_name"])
        _expect_whole(errors, f"{prefix}.sample_rate_hz", stream["sample_rate"], audio["sample_rate_hz"])
        _expect_whole(errors, f"{prefix}.channels", stream["channels"], audio["channels"])
        _expect_text(errors, f"{prefix}.channel_layout", stream["channel_layout"], audio["channel_layout"])
        _expect_whole(errors, f"{prefix}.bit_depth", stream["bit_depth"], audio["bit_depth"])
        _expect_range(errors, f"{prefix}.bit_rate", stream["bit_rate"], audio["bit_rate_min"], audio["bit_rate_max"])


# --------------------------------------------------------------------------- the gate

def check(path, *, aspect=None, audio="optional", min_duration=None, max_duration=None, max_av_delta=None,
          profile=None, profile_name=None, strict=False, decode=False) -> dict:
    """Run the gate and return the report envelope. Never prints, never exits.

    Raises qa.QAInputError / qa.QAToolError for the exit-3 conditions (bad arguments, missing tools, hostile input).
    """
    if aspect not in (None, "landscape", "portrait"):
        raise qa.QAInputError("--aspect must be landscape or portrait")
    if audio not in ("required", "forbidden", "optional"):
        raise qa.QAInputError("--audio must be required, forbidden or optional")
    low = None if min_duration is None else qa.parse_number(min_duration, "--min-duration", minimum=0)
    high = None if max_duration is None else qa.parse_number(max_duration, "--max-duration", minimum=0)
    if low is not None and high is not None and low > high:
        raise qa.QAInputError("--min-duration is greater than --max-duration")
    cli_delta = None if max_av_delta is None else qa.parse_number(max_av_delta, "--max-av-delta", minimum=0)
    if strict and profile is None:
        raise qa.QAInputError("--strict-profile requires --profile")
    if profile is None and profile_name is not None:
        raise qa.QAInputError("--profile-name requires --profile")
    qa.refuse_unc(path)
    if profile is not None:
        qa.refuse_unc(profile)
    tools = qa.require_tools(["ffprobe"] + (["ffmpeg"] if decode else []))
    src = qa.safe_input_path(path)

    prof_meta = rules = prof = None
    if profile is not None:
        pset = qa.load_profile_set(profile, "render")
        prof = qa.pick_profile(pset, profile_name)
        prof_meta = qa.profile_block(pset, profile_name, prof, "render")
        rules = read_render_profile(prof)

    errors: list[dict] = []
    review: list[dict] = []
    notes: list[dict] = []
    checks = {"probe": None, "video_stream": None, "audio_policy": None, "duration": None, "aspect": None,
              "profile": None, "decode": None}
    delta_limit = cli_delta if cli_delta is not None else (rules["av_delta"] if rules else None)
    report = qa.new_report(TOOL, src, ffmpeg_version=tools["version"], profile=prof_meta)
    report["policy"] = {"aspect": aspect, "audio": audio, "min_duration": low, "max_duration": high,
                        "max_av_delta": delta_limit,
                        "max_av_delta_source": "cli" if cli_delta is not None else ("profile" if delta_limit is not None else None),
                        "decode": bool(decode), "strict_profile": bool(strict)}
    if tools["unparsed"]:
        notes.append(qa.entry("ffmpeg_version_unparsed", "The FFmpeg version string has no number; the 5.1 minimum could not be confirmed."))

    try:
        data = qa.ffprobe_json(src)
    except qa.QAProbeFailed as exc:
        checks["probe"] = False
        errors.append(qa.entry("probe_failed", "ffprobe could not read the file as media.",
                               details={"tool_stderr_tail": exc.tail}))
        report["media"] = None
        if decode:
            notes.append(qa.entry("decode_not_run", "The full decode was skipped because the file could not be probed."))
        return qa.close_report(report, checks=checks, errors=errors, review=review, notes=notes, limits=LIMITS)

    checks["probe"] = True
    media = describe_media(data)
    report["media"] = public_media(media)
    if media["attached_picture_count"]:
        notes.append(qa.entry("attached_picture_ignored", "Cover art streams are not counted as video.",
                              count=media["attached_picture_count"]))

    # Video presence, audio policy, duration bounds, orientation.
    checks["video_stream"] = bool(media["video"])
    if not media["video"]:
        errors.append(qa.entry("no_video_stream", "The file has no video stream."))
    if audio == "required":
        checks["audio_policy"] = bool(media["audio"])
        if not media["audio"]:
            errors.append(qa.entry("audio_required_missing", "An audio stream was required but the file has none."))
    elif audio == "forbidden":
        checks["audio_policy"] = not media["audio"]
        if media["audio"]:
            errors.append(qa.entry("audio_forbidden_present", "Audio was forbidden but the file has an audio stream."))
    duration = media["duration_seconds"]
    if low is not None or high is not None:
        if duration is None:
            checks["duration"] = False
            errors.append(qa.entry("duration_unverifiable", "A duration bound was given but the file does not state its duration."))
        else:
            ok = True
            if low is not None and round(duration, 6) < round(low, 6):
                ok = False
                errors.append(qa.entry("duration_below_min", f"Duration {duration:.3f} s is below the minimum {low} s.",
                                       value=round(duration, 3), limit=low))
            if high is not None and round(duration, 6) > round(high, 6):
                ok = False
                errors.append(qa.entry("duration_above_max", f"Duration {duration:.3f} s is above the maximum {high} s.",
                                       value=round(duration, 3), limit=high))
            checks["duration"] = ok
    elif duration is None:
        review.append(qa.entry("duration_unknown", "The file does not state its duration and no bound was requested."))
    if aspect and media["video"]:
        shown = media["video"][0]
        checks["aspect"] = shown["orientation"] == aspect
        if not checks["aspect"]:
            size = f"{shown['display_width']}x{shown['display_height']}" if shown["orientation"] else "unknown"
            errors.append(qa.entry("aspect_mismatch",
                                   f"Display size {size} is {shown['orientation'] or 'unreadable'}, not {aspect}.",
                                   expected=aspect, actual=shown["orientation"]))

    # Things that are legal but usually unintended: they need a person to say "fine".
    for number, stream in enumerate(media["video"], 1):
        if stream["rotation_deg"]:
            notes.append(qa.entry("rotation_applied", "A display rotation is stored in the file and was applied to the orientation.",
                                  stream=number, rotation_deg=stream["rotation_deg"]))
        if stream["_unusual_rotation"]:
            notes.append(qa.entry("rotation_unusual", "A rotation that is not a multiple of 90 degrees was ignored.", stream=number))
        if stream["frame_rate_mode"] == "vfr":
            review.append(qa.entry("vfr_suspected", "Average and nominal frame rates differ: the stream is probably variable frame rate.",
                                   stream=number, frame_rate=stream["frame_rate"], r_frame_rate=stream["r_frame_rate"]))
        if _square_sar(stream["sample_aspect_ratio"]) is False:
            review.append(qa.entry("sar_not_square", "The sample aspect ratio is not 1:1, so pixels are stretched on display.",
                                   stream=number, value=stream["sample_aspect_ratio"]))
    delta = media["av_duration_delta_seconds"]
    if delta is not None and delta_limit is not None and round(delta, 6) > round(delta_limit, 6):
        review.append(qa.entry("av_duration_delta", f"Video and audio durations differ by {delta:.3f} s.",
                               value=round(delta, 3), limit=delta_limit))
    if delta is None and media["video"] and media["audio"]:
        notes.append(qa.entry("av_delta_unknown", "A stream duration is not stated, so the audio/video length difference is unknown."))
        if delta_limit is not None:  # G8: a check somebody asked for that cannot be evaluated is never a pass (review F-01)
            review.append(qa.entry("av_duration_delta_unverifiable",
                                   "A limit for the audio/video length difference was given, but a stream duration is not stated, so it could not be checked.",
                                   limit=delta_limit))

    # Profile rules.
    if rules is not None:
        before = len(errors)
        for name in rules["unknown_fields"]:
            notes.append(qa.entry("profile_ignored_field", "The profile has a field this gate does not know; it was ignored.", field=name))
        if strict:
            missing = strict_missing(prof, rules)
            if missing:
                errors.append(qa.entry("strict_profile_incomplete",
                                       "The strict profile lacks: " + ", ".join(missing) + ".", missing=missing))
        else:
            checks_spec = rules["required_checks"]
            if isinstance(checks_spec, dict):
                for kind, allowed in (("video", VIDEO_KEYS), ("audio", AUDIO_KEYS)):
                    names = checks_spec.get(kind)
                    for name in names if isinstance(names, list) else []:
                        if isinstance(name, str) and name not in allowed:
                            notes.append(qa.entry("profile_ignored_field", "The profile names an unknown required field; it was ignored.",
                                                  field=f"required_checks.{kind}.{name}"))
        compare_profile(rules, media, errors)
        checks["profile"] = len(errors) == before

    # Full decode last: the slow step.
    if decode:
        argv = [qa.tool_path("ffmpeg"), "-nostdin", "-hide_banner", "-nostats", "-v", "error", "-xerror",
                "-protocol_whitelist", "file", "-i", str(src), "-map", "0:v?", "-map", "0:a?", "-f", "null", "-"]
        rc, _out, err = qa.run_tool(argv, timeout=qa.LONG_TIMEOUT_S, label="ffmpeg decode")
        if rc != 0:
            checks["decode"] = False
            errors.append(qa.entry("decode_failed", "A full decode of the video and audio streams failed.",
                                   details={"tool_stderr_tail": qa.tail(err)}))
        elif err.strip():
            review.append(qa.entry("decode_warnings", "The decode finished but FFmpeg reported problems.",
                                   details={"tool_stderr_tail": qa.tail(err)}))
        else:
            checks["decode"] = True
    else:
        notes.append(qa.entry("decode_not_run", "The full decode was not requested; use --decode to prove every frame and sample decodes."))
    return qa.close_report(report, checks=checks, errors=errors, review=review, notes=notes, limits=LIMITS)


def main(argv=None) -> int:
    qa.setup_streams()
    try:
        args = build_parser().parse_args(argv)
        if args.force and args.report is None:
            raise qa.QAInputError("--force only makes sense with --report")
        report_path = None
        if args.report is not None:
            inputs = [qa.lexical_resolve(args.file)] + ([qa.lexical_resolve(args.profile)] if args.profile else [])
            report_path = qa.prepare_report_path(args.report, inputs=inputs, force=args.force)
        report = check(args.file, aspect=args.aspect, audio=args.audio, min_duration=args.min_duration,
                       max_duration=args.max_duration, max_av_delta=args.max_av_delta, profile=args.profile,
                       profile_name=args.profile_name, strict=args.strict_profile, decode=args.decode)
        if report_path is not None:
            qa.write_report(report_path, report, force=args.force)
        return qa.emit(report)
    except qa.QAError as exc:
        return qa.not_run(exc)
    except Exception as exc:  # noqa: BLE001 - last line of defence: a crash is exit 3 with a name, not a traceback
        return qa.internal_error(exc)


if __name__ == "__main__":
    sys.exit(main())
