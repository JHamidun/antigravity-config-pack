#!/usr/bin/env python3
"""SRT linter with an optional strict profile: encoding, structure, order, media bounds and the thresholds you supply.

Adapted from: Manus video kit scripts/check_subtitles.py (owner export 2026-10-13, no LICENSE shipped; independent rewrite, see LICENSE-manus-video-kit.txt).

It never edits the file. Characters are counted on NFC text without combining marks, so Arabic harakat, French
accents (NFC or NFD spelling) and Russian stress marks do not change the numbers. Threshold numbers come only from
a profile with a cited source (the shipped profiles are empty on purpose) or from flags you pass.
"""
from __future__ import annotations

import re
import sys
import unicodedata

sys.dont_write_bytecode = True  # no __pycache__ inside the skill folder
from pathlib import Path  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))  # python -I drops the script folder from sys.path
import _qa_common as qa  # noqa: E402

TOOL = "check_subtitles"
SRT_MAX_BYTES = 8 << 20          # 8 MiB: a feature-length SRT is under 200 KB; larger is not a subtitle file
MAX_TIMING_LINE = 300            # a real timing line is about 30 characters, plus optional position coordinates
MAX_ENTRIES = 200                # findings kept per list; the rest is counted (a broken file must not print megabytes)
DROPPED_CATEGORIES = {"Mn", "Me", "Cf", "Cc"}  # combining marks, enclosing marks, format controls, control codes

# One cue timing line; position coordinates after the end time are tolerated. Every part is bounded.
TIMING = re.compile(r"(\d{1,3}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{1,3}):(\d{2}):(\d{2})[,.](\d{3})(?:[ \t]+\S[^\n]{0,100})?", re.ASCII)  # ASCII digits and spaces only: ffmpeg cannot read Arabic-Indic digits or NBSP in a timing line (review F-06)
# Tags exclude their own opening delimiter and are length-bounded: '<' repeated with no '>' stays linear (audit F10).
TAG = re.compile(r"<[^<>\n]{0,256}>")
ASS_OVERRIDE = re.compile(r"\{\\[^{}\n]{0,64}\}")
STRESS = re.compile("[Ѐ-ӿ]́")  # Cyrillic letter followed by an acute: a TTS stress mark in on-screen text

THRESHOLDS = ("max_characters_per_second", "max_characters_per_line", "max_lines",
              "min_cue_duration_seconds", "max_cue_duration_seconds", "max_cue_overlap_seconds")
INTEGER_THRESHOLDS = ("max_characters_per_line", "max_lines")

LIMITS = ("Checks SRT structure, order, encoding, media bounds and the thresholds you supplied. It does not check "
          "translation accuracy, speaker attribution, SDH completeness, contrast, safe area or reading quality: "
          "read the whole track against the picture.")

DESCRIPTION = """\
SRT linter: encoding, structure, cue order, media bounds and the thresholds you supply
(from a profile with a cited source, or from flags). It never edits the file.
One JSON verdict on stdout, one summary line on stderr. Without thresholds only the
structure is proven; the report says so. Shipped profiles are empty on purpose.

Examples:
  check_subtitles.py subs.srt --media final.mp4
  check_subtitles.py subs.srt --profile subtitle-profiles.json --profile-name ru --strict-profile
"""

EPILOG = qa.EXIT_TABLE + "\nSee video-editor/references/qa-delivery.md\n"


def build_parser() -> qa.ArgParser:
    ap = qa.ArgParser(prog="check_subtitles.py", description=DESCRIPTION, epilog=EPILOG)
    ap.add_argument("srt", metavar="SRT", help="subtitle file, UTF-8, at most 8 MiB (a name starting with - works after --)")
    ap.add_argument("--media", metavar="FILE", help="video or audio file: cues must end inside its duration")
    ap.add_argument("--media-slack", metavar="SEC", default="0.05", help="tolerance past the media end (default 0.05)")
    ap.add_argument("--profile", metavar="FILE", help="subtitle profile set (templates/delivery_qa/subtitle-profiles.json)")
    ap.add_argument("--profile-name", metavar="NAME", help="profile inside the set (required with --profile)")
    ap.add_argument("--strict-profile", action="store_true",
                    help="violations become errors; an incomplete or empty profile fails")
    ap.add_argument("--max-cps", metavar="N", help="characters per second limit")
    ap.add_argument("--max-line-chars", metavar="N", help="characters per line limit")
    ap.add_argument("--max-lines", metavar="N", help="lines per cue limit")
    ap.add_argument("--min-cue-duration", metavar="SEC", help="shortest allowed cue")
    ap.add_argument("--max-cue-duration", metavar="SEC", help="longest allowed cue")
    ap.add_argument("--max-overlap", metavar="SEC", help="longest allowed overlap with the previous cue")
    ap.add_argument("--report", metavar="PATH", help="also write the JSON report to PATH (never overwrites silently)")
    ap.add_argument("--force", action="store_true", help="allow --report to replace an existing file")
    return ap


# --------------------------------------------------------------------------- findings with a cap

class Findings:
    """errors / review / notes lists that stop growing at MAX_ENTRIES and count what they dropped."""

    def __init__(self):
        self.errors: list[dict] = []
        self.review: list[dict] = []
        self.notes: list[dict] = []
        self._omitted = {"errors": 0, "review": 0, "notes": 0}

    def _add(self, bucket: str, item: dict) -> None:
        target = getattr(self, bucket)
        if len(target) < MAX_ENTRIES:
            target.append(item)
        else:
            self._omitted[bucket] += 1

    def error(self, item: dict) -> None:
        self._add("errors", item)

    def warn(self, item: dict) -> None:  # goes to review
        self._add("review", item)

    def note(self, item: dict) -> None:
        self._add("notes", item)

    def seal(self) -> None:
        for bucket, count in self._omitted.items():
            if count:
                getattr(self, bucket).append(qa.entry("findings_truncated",
                                                      f"{count} more {bucket} entries were omitted to keep the report small.",
                                                      omitted=count))


# --------------------------------------------------------------------------- reading and parsing

def read_srt(path: Path) -> tuple[str | None, dict, dict | None]:
    """Decode the file. Returns (text or None, encoding info, error entry or None). Oversized files are exit 3."""
    try:
        with open(path, "rb") as handle:
            raw = handle.read(SRT_MAX_BYTES + 1)
    except OSError as exc:
        raise qa.QAInputError(f"SRT cannot be read: {qa.one_line(exc.strerror or exc, 120)}") from None
    if len(raw) > SRT_MAX_BYTES:
        raise qa.QAInputError("srt_too_large: the SRT is larger than 8 MiB")
    info = {"decoded_as": None, "bom": False, "line_endings": "none"}
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        info["bom"] = True
        return None, info, qa.entry("encoding_not_utf8", "The file starts with a UTF-16 byte order mark; SRT must be UTF-8.", byte_offset=0)
    bom = raw.startswith(b"\xef\xbb\xbf")
    body = raw[3:] if bom else raw
    info["bom"] = bom
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError as exc:
        return None, info, qa.entry("encoding_not_utf8", "The file is not valid UTF-8 (another code page, or binary).",
                                    byte_offset=exc.start + (3 if bom else 0))
    info["decoded_as"] = "utf-8"
    crlf = text.count("\r\n")
    lone_cr = text.count("\r") - crlf
    lone_lf = text.count("\n") - crlf
    kinds = [name for name, count in (("crlf", crlf), ("lf", lone_lf), ("cr", lone_cr)) if count]
    info["line_endings"] = "none" if not kinds else (kinds[0] if len(kinds) == 1 else "mixed")
    return text, info, None


def split_blocks(text: str) -> list[list[str]]:
    """Blocks are runs of lines separated by lines that are empty after strip(); no regex."""
    blocks: list[list[str]] = []
    current: list[str] = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if line.strip() == "":
            if current:
                blocks.append(current)
                current = []
        else:
            current.append(line)
    if current:
        blocks.append(current)
    return blocks


def stamp(ms: int | None) -> str | None:
    if ms is None:
        return None
    hours, rest = divmod(ms, 3600000)
    minutes, rest = divmod(rest, 60000)
    seconds, millis = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def visible_lines(text_lines: list[str]) -> tuple[list[str], bool]:
    """Countable text per line (tags and ASS overrides removed, NFC, no combining marks or controls) and the stress flag."""
    shown, stress = [], False
    for line in text_lines:
        plain = unicodedata.normalize("NFC", ASS_OVERRIDE.sub("", TAG.sub("", line)))
        if STRESS.search(plain):
            stress = True
        shown.append("".join(ch for ch in plain if unicodedata.category(ch) not in DROPPED_CATEGORIES).strip())
    return shown, stress


# --------------------------------------------------------------------------- profile and thresholds

def read_subtitle_profile(profile: dict) -> dict:
    """Validate a subtitle profile's threshold types; returns {"values": {...}, "locale", "caption_type"}."""
    raw = qa.json_object(profile.get("values"), "values")
    values: dict = {}
    for key in THRESHOLDS:
        item = raw.get(key)
        if item is None:
            values[key] = None
        elif key in INTEGER_THRESHOLDS:
            values[key] = qa.parse_int(item, f"values.{key}", minimum=1, json_value=True)
        else:
            values[key] = qa.parse_number(item, f"values.{key}", minimum=0, json_value=True)
    return {"values": values, "locale": qa.json_text(profile.get("locale"), "locale"),
            "caption_type": qa.json_text(profile.get("caption_type"), "caption_type")}


def strict_missing(profile: dict, parsed: dict) -> list[str]:
    missing = []
    for key in ("locale", "caption_type"):
        if not parsed[key]:
            missing.append(key)
    spec = profile.get("spec_source")
    if not isinstance(spec, str) or not spec.strip():
        missing.append("spec_source")
    if not qa.valid_date(profile.get("checked_at")):
        missing.append("checked_at")
    values = parsed["values"]
    if all(v is None for v in values.values()):
        missing.append("thresholds")
    low, high = values["min_cue_duration_seconds"], values["max_cue_duration_seconds"]
    if low is not None and high is not None and low > high:
        missing.append("min_cue_duration_seconds must not exceed max_cue_duration_seconds")
    return missing


def effective_thresholds(profile_values: dict | None, cli: dict) -> tuple[dict, dict]:
    """CLI flags override the profile value of the same meaning; sources record which one applied."""
    values, sources = {}, {}
    for key in THRESHOLDS:
        if cli.get(key) is not None:
            values[key], sources[key] = cli[key], "cli"
        elif profile_values is not None and profile_values.get(key) is not None:
            values[key], sources[key] = profile_values[key], "profile"
        else:
            values[key], sources[key] = None, None
    low, high = values["min_cue_duration_seconds"], values["max_cue_duration_seconds"]
    if low is not None and high is not None and low > high:
        raise qa.QAInputError("the minimum cue duration is greater than the maximum cue duration")
    return values, sources


# --------------------------------------------------------------------------- the gate

def check(srt, *, media=None, media_slack=0.05, profile=None, profile_name=None, strict=False, max_cps=None,
          max_line_chars=None, max_lines=None, min_cue_duration=None, max_cue_duration=None, max_overlap=None) -> dict:
    """Lint one SRT and return the report envelope. Never prints, never exits."""
    slack = qa.parse_number(media_slack, "--media-slack", minimum=0)
    cli = {
        "max_characters_per_second": None if max_cps is None else qa.parse_number(max_cps, "--max-cps", minimum=0),
        "max_characters_per_line": None if max_line_chars is None else qa.parse_int(max_line_chars, "--max-line-chars", minimum=1),
        "max_lines": None if max_lines is None else qa.parse_int(max_lines, "--max-lines", minimum=1),
        "min_cue_duration_seconds": None if min_cue_duration is None else qa.parse_number(min_cue_duration, "--min-cue-duration", minimum=0),
        "max_cue_duration_seconds": None if max_cue_duration is None else qa.parse_number(max_cue_duration, "--max-cue-duration", minimum=0),
        "max_cue_overlap_seconds": None if max_overlap is None else qa.parse_number(max_overlap, "--max-overlap", minimum=0),
    }
    if strict and profile is None:
        raise qa.QAInputError("--strict-profile requires --profile")
    if profile is None and profile_name is not None:
        raise qa.QAInputError("--profile-name requires --profile")
    qa.refuse_unc(srt)
    for extra in (profile, media):
        if extra is not None:
            qa.refuse_unc(extra)
    tools = qa.require_tools(["ffprobe"]) if media is not None else {"version": None, "unparsed": False}
    src = qa.safe_input_path(srt)
    media_src = qa.safe_input_path(media) if media is not None else None

    meta = parsed = pset_profile = None
    if profile is not None:
        pset = qa.load_profile_set(profile, "subtitle")
        pset_profile = qa.pick_profile(pset, profile_name)
        meta = qa.profile_block(pset, profile_name, pset_profile, "subtitle")
        parsed = read_subtitle_profile(pset_profile)
    limits, sources = effective_thresholds(parsed["values"] if parsed else None, cli)
    applied = [key for key in THRESHOLDS if limits[key] is not None]

    found = Findings()
    checks = {"encoding": None, "structure": None, "order": None, "media_bounds": None, "thresholds": None}
    report = qa.new_report(TOOL, src, ffmpeg_version=tools["version"], profile=meta)
    if tools["unparsed"]:
        found.note(qa.entry("ffmpeg_version_unparsed", "The FFmpeg version string has no number; the 5.1 minimum could not be confirmed."))

    if strict:
        missing = strict_missing(pset_profile, parsed)
        if missing:
            found.error(qa.entry("strict_profile_incomplete", "The strict profile lacks: " + ", ".join(missing) + ".", missing=missing))
    elif parsed is not None and all(v is None for v in parsed["values"].values()):
        found.note(qa.entry("profile_empty", "The profile has no thresholds; it documents nothing to check against."))

    text, encoding, bad = read_srt(src)
    stats = {"max_cps": None, "max_line_chars": None, "max_lines": None, "min_cue_duration_seconds": None,
             "max_cue_duration_seconds": None, "max_overlap_seconds": None, "overlap_count": 0, "cues_with_stress_marks": 0}
    report.update(cue_count=0, block_count=0, encoding=encoding,
                  thresholds=dict(limits, sources=sources), stats=stats,
                  coverage={"structure": False, "thresholds_applied": applied, "media_bounds": False})
    if bad is not None:
        checks["encoding"] = False
        found.error(bad)
        found.seal()
        return qa.close_report(report, checks=checks, errors=found.errors, review=found.review, notes=found.notes, limits=LIMITS)
    checks["encoding"] = True

    media_ms = None
    if media_src is not None:
        try:
            media_info = qa.ffprobe_json(media_src)
            seconds = qa.safe_float((media_info.get("format") or {}).get("duration")) if isinstance(media_info.get("format"), dict) else None
            if seconds is None:
                found.warn(qa.entry("media_duration_unknown", "The media file does not state its duration, so cue ends cannot be bounded."))
            else:
                media_ms = round(seconds * 1000)
        except qa.QAProbeFailed as exc:
            found.warn(qa.entry("media_unreadable", "ffprobe could not read the media file, so cue ends cannot be bounded.",
                                details={"tool_stderr_tail": exc.tail}))
    slack_ms = round(slack * 1000)

    blocks = split_blocks(text)
    report["block_count"] = len(blocks)
    if not blocks:
        checks["structure"] = False
        found.error(qa.entry("srt_empty", "The file contains no subtitle blocks."))
        found.seal()
        return qa.close_report(report, checks=checks, errors=found.errors, review=found.review, notes=found.notes, limits=LIMITS)

    structure_ok = order_ok = True
    media_ok: bool | None = True if media_ms is not None else None
    thresholds_ok: bool | None = True if applied else None
    previous = None
    cues = []
    stress_cues = 0
    overlaps: list[int] = []
    limit_ms = {key: (None if limits[key] is None else round(limits[key] * 1000))
                for key in ("min_cue_duration_seconds", "max_cue_duration_seconds", "max_cue_overlap_seconds")}
    sink = found.error if strict else found.warn

    def violation(code, message, number, label, start_ms, end_ms, value, limit, excerpt_text, **extra):
        nonlocal thresholds_ok
        thresholds_ok = False
        sink(qa.entry(code, message, cue=number, sequence=label, start=stamp(start_ms), end=stamp(end_ms),
                      value=value, limit=limit, text_excerpt=qa.excerpt(excerpt_text), **extra))

    for number, block in enumerate(blocks, 1):
        label_text = block[0].strip()
        label = int(label_text) if label_text.isascii() and label_text.isdigit() and len(label_text) <= 9 else None
        timing = block[1].strip() if len(block) > 1 else ""
        match = TIMING.fullmatch(timing) if 0 < len(timing) <= MAX_TIMING_LINE else None
        if match is None:
            structure_ok = False
            found.error(qa.entry("srt_block_malformed",
                                 "The block is not a label line, a timing line and text.", cue=number, sequence=label,
                                 start=None, end=None))
            continue
        if any(TIMING.fullmatch(t.strip()) for t in block[2:] if 0 < len(t.strip()) <= MAX_TIMING_LINE):
            structure_ok = False  # review F-07: the cues run together, every statistic would describe one merged cue
            found.error(qa.entry("srt_block_malformed", "A text line is itself a timing line: a blank line between two cues is missing.",
                                 cue=number, sequence=label, start=None, end=None))
            continue
        if label is None:
            found.note(qa.entry("sequence_label_not_numeric", "The cue label is not a number.", cue=number,
                                label_excerpt=qa.one_line(label_text, 20)))
        h1, m1, s1, ms1, h2, m2, s2, ms2 = (int(g) for g in match.groups())
        if m1 >= 60 or s1 >= 60 or m2 >= 60 or s2 >= 60:
            structure_ok = False
            found.error(qa.entry("timestamp_invalid", "A timestamp has minutes or seconds of 60 or more.", cue=number,
                                 sequence=label, start=None, end=None))
            continue
        start_ms = ((h1 * 60 + m1) * 60 + s1) * 1000 + ms1
        end_ms = ((h2 * 60 + m2) * 60 + s2) * 1000 + ms2
        shown, stressed = visible_lines(block[2:])
        joined = " ".join(shown)
        duration_ms = end_ms - start_ms
        cues.append(number)

        if end_ms <= start_ms:
            structure_ok = False
            found.error(qa.entry("end_not_after_start", "The cue ends at or before its start.", cue=number, sequence=label,
                                 start=stamp(start_ms), end=stamp(end_ms)))
        if joined == "":
            structure_ok = False
            found.error(qa.entry("empty_cue", "The cue has no visible text.", cue=number, sequence=label,
                                 start=stamp(start_ms), end=stamp(end_ms)))
        if previous is not None and start_ms < previous["start"]:
            order_ok = False
            found.error(qa.entry("order_start_decreases", "The cue starts before the previous cue starts.", cue=number,
                                 sequence=label, start=stamp(start_ms), end=stamp(end_ms), previous_cue=previous["number"]))
        if media_ms is not None and end_ms > media_ms + slack_ms:
            media_ok = False
            found.error(qa.entry("cue_after_media_end",
                                 f"The cue ends at {stamp(end_ms)}, after the media duration {stamp(media_ms)}.",
                                 cue=number, sequence=label, start=stamp(start_ms), end=stamp(end_ms),
                                 value=round(end_ms / 1000, 3), limit=round((media_ms + slack_ms) / 1000, 3)))
        if stressed:
            stress_cues += 1
            if stress_cues <= MAX_ENTRIES:
                found.warn(qa.entry("stress_mark_present",
                                    "A Cyrillic letter carries an acute stress mark (U+0301), probably leaked from TTS text into the subtitle.",
                                    cue=number, text_excerpt=qa.excerpt(joined)))
        if duration_ms > 0:
            cps = len(joined) / (duration_ms / 1000)
            stats["max_cps"] = cps if stats["max_cps"] is None else max(stats["max_cps"], cps)
            seconds = duration_ms / 1000
            stats["min_cue_duration_seconds"] = seconds if stats["min_cue_duration_seconds"] is None else min(stats["min_cue_duration_seconds"], seconds)
            stats["max_cue_duration_seconds"] = seconds if stats["max_cue_duration_seconds"] is None else max(stats["max_cue_duration_seconds"], seconds)
        else:
            cps = None
        longest = max((len(line) for line in shown), default=0)
        stats["max_line_chars"] = longest if stats["max_line_chars"] is None else max(stats["max_line_chars"], longest)
        line_count = len(block) - 2
        stats["max_lines"] = line_count if stats["max_lines"] is None else max(stats["max_lines"], line_count)

        if limits["max_lines"] is not None and line_count > limits["max_lines"]:
            violation("too_many_lines", f"The cue has {line_count} lines; the limit is {limits['max_lines']}.", number, label,
                      start_ms, end_ms, line_count, limits["max_lines"], joined)
        if limits["max_characters_per_line"] is not None and longest > limits["max_characters_per_line"]:
            violation("line_too_long", f"A line has {longest} visible characters; the limit is {limits['max_characters_per_line']}.",
                      number, label, start_ms, end_ms, longest, limits["max_characters_per_line"], joined)
        if cps is not None and limits["max_characters_per_second"] is not None \
                and round(cps, 6) > round(limits["max_characters_per_second"], 6):
            violation("cps_exceeded", f"The cue shows {cps:.1f} characters per second; the limit is {limits['max_characters_per_second']}.",
                      number, label, start_ms, end_ms, round(cps, 3), limits["max_characters_per_second"], joined)
        if duration_ms > 0 and limit_ms["min_cue_duration_seconds"] is not None and duration_ms < limit_ms["min_cue_duration_seconds"]:
            violation("cue_too_short", f"The cue lasts {duration_ms / 1000:.3f} s; the minimum is {limits['min_cue_duration_seconds']} s.",
                      number, label, start_ms, end_ms, round(duration_ms / 1000, 3), limits["min_cue_duration_seconds"], joined)
        if duration_ms > 0 and limit_ms["max_cue_duration_seconds"] is not None and duration_ms > limit_ms["max_cue_duration_seconds"]:
            violation("cue_too_long", f"The cue lasts {duration_ms / 1000:.3f} s; the maximum is {limits['max_cue_duration_seconds']} s.",
                      number, label, start_ms, end_ms, round(duration_ms / 1000, 3), limits["max_cue_duration_seconds"], joined)
        if previous is not None:
            overlap_ms = previous["end"] - start_ms
            if overlap_ms > 0:
                overlaps.append(overlap_ms)
                if limit_ms["max_cue_overlap_seconds"] is not None and overlap_ms > limit_ms["max_cue_overlap_seconds"]:
                    violation("overlap_exceeds",
                              f"The cue overlaps the previous cue by {overlap_ms / 1000:.3f} s; the limit is {limits['max_cue_overlap_seconds']} s.",
                              number, label, start_ms, end_ms, round(overlap_ms / 1000, 3), limits["max_cue_overlap_seconds"], joined,
                              previous_cue=previous["number"])
        previous = {"number": number, "start": start_ms, "end": end_ms}

    if stress_cues > MAX_ENTRIES:
        found.note(qa.entry("stress_mark_entries_truncated", "Only the first stress-mark cues are listed.", cues_with_stress_marks=stress_cues))
    if overlaps:
        stats["overlap_count"] = len(overlaps)
        stats["max_overlap_seconds"] = round(max(overlaps) / 1000, 3)
        if limits["max_cue_overlap_seconds"] is None:
            found.note(qa.entry("overlap_present", "Cues overlap in time; no overlap limit was supplied, so this is reported only.",
                                count=len(overlaps), max_seconds=round(max(overlaps) / 1000, 3)))
    elif cues:
        stats["max_overlap_seconds"] = 0.0
    stats["cues_with_stress_marks"] = stress_cues
    for key in ("max_cps", "min_cue_duration_seconds", "max_cue_duration_seconds"):
        stats[key] = qa.round3(stats[key])
    if not applied:
        found.note(qa.entry("thresholds_not_applied", "No threshold was supplied: only structure, order and encoding are proven."))

    report["cue_count"] = len(cues)
    report["coverage"] = {"structure": True, "thresholds_applied": applied, "media_bounds": media_ms is not None}
    checks.update(structure=structure_ok, order=order_ok, media_bounds=media_ok, thresholds=thresholds_ok)
    found.seal()
    return qa.close_report(report, checks=checks, errors=found.errors, review=found.review, notes=found.notes, limits=LIMITS)


def main(argv=None) -> int:
    qa.setup_streams()
    try:
        args = build_parser().parse_args(argv)
        if args.force and args.report is None:
            raise qa.QAInputError("--force only makes sense with --report")
        report_path = None
        if args.report is not None:
            inputs = [qa.lexical_resolve(args.srt)]
            inputs += [qa.lexical_resolve(p) for p in (args.profile, args.media) if p]
            report_path = qa.prepare_report_path(args.report, inputs=inputs, force=args.force)
        report = check(args.srt, media=args.media, media_slack=args.media_slack, profile=args.profile,
                       profile_name=args.profile_name, strict=args.strict_profile, max_cps=args.max_cps,
                       max_line_chars=args.max_line_chars, max_lines=args.max_lines,
                       min_cue_duration=args.min_cue_duration, max_cue_duration=args.max_cue_duration,
                       max_overlap=args.max_overlap)
        if report_path is not None:
            qa.write_report(report_path, report, force=args.force)
        return qa.emit(report)
    except qa.QAError as exc:
        return qa.not_run(exc)
    except Exception as exc:  # noqa: BLE001 - last line of defence: a crash is exit 3 with a name, not a traceback
        return qa.internal_error(exc)


if __name__ == "__main__":
    sys.exit(main())
