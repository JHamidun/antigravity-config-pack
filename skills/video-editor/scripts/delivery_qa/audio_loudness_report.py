#!/usr/bin/env python3
"""Grade the loudness of ONE audio stream against a named profile or explicit gates (ffmpeg ebur128).

Adapted from: Manus video kit scripts/audio_loudness_report.py (owner export 2026-10-13, no LICENSE shipped; independent rewrite, see LICENSE-manus-video-kit.txt).

The kit exited 0 even when a gate failed and could never reach `pass` with explicit flags; this version
returns 0 / 1 / 2 / 3 honestly and measures with ebur128 (the measurer six of the seven existing readers use).
Importable: review_cut.py calls check() instead of running a sixth measurer.
"""
from __future__ import annotations

import json
import re
import sys

sys.dont_write_bytecode = True  # no __pycache__ inside the skill folder
from pathlib import Path  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))  # python -I drops the script folder from sys.path
import _qa_common as qa  # noqa: E402

TOOL = "audio_loudness_report"
MEASURER = "ffmpeg ebur128=peak=true"
FLOOR_LUFS = -70.0  # ebur128 prints -70.0 for silence, for audio shorter than 400 ms and when nothing passes its absolute gate
GATES = ("integrated_lufs", "true_peak", "loudness_range")

_NUMBER = r"(-?[0-9]+(?:\.[0-9]+)?|-?inf)"
_INTEGRATED = re.compile(r"^\s*I:\s+" + _NUMBER + r"\s+LUFS\s*$", re.M)
_RANGE = re.compile(r"^\s*LRA:\s+" + _NUMBER + r"\s+LU\s*$", re.M)
_PEAK = re.compile(r"^\s*Peak:\s+" + _NUMBER + r"\s+dBFS\s*$", re.M)
_SUMMARY_TAG = re.compile(r"^\[Parsed_ebur128_\d+ @ [0-9a-fA-F]+\] Summary:", re.M)  # a container tag line never starts like this

LIMITS = ("Measures integrated loudness, true peak and loudness range of one audio stream with ffmpeg ebur128 over its "
          "whole length. It does not judge speech clarity, music versus voice balance, clipping character or acceptance "
          "by a platform; listen to the file. AAC re-encoding after the measured master can raise the true peak. ffmpeg prints "
          "loudness with 0.1 resolution, so a value within 0.05 of a limit is not conclusive.")

DESCRIPTION = """\
Grade the loudness of ONE audio stream against a named profile or explicit gates (ffmpeg ebur128:
integrated LUFS, true peak, loudness range). One JSON verdict on stdout, one summary line on stderr.
Give EITHER --profile/--profile-name OR at least one explicit gate (never both).

Examples:
  audio_loudness_report.py final.mp4 --profile loudness-profiles.json --profile-name story-v3-house
  audio_loudness_report.py final.mp4 --target-lufs -16 --lufs-tolerance 0.3 --true-peak-dbtp -1.0
"""

EPILOG = qa.EXIT_TABLE + "\nSee video-editor/references/qa-delivery.md\n"


def build_parser() -> qa.ArgParser:
    ap = qa.ArgParser(prog="audio_loudness_report.py", description=DESCRIPTION, epilog=EPILOG)
    ap.add_argument("file", metavar="FILE", help="audio or video file (a name starting with - works after --)")
    ap.add_argument("--profile", metavar="FILE", help="loudness profile set (templates/delivery_qa/loudness-profiles.json)")
    ap.add_argument("--profile-name", metavar="NAME", help="profile inside the set (required with --profile)")
    ap.add_argument("--target-lufs", metavar="X", help="explicit integrated-loudness target in LUFS")
    ap.add_argument("--lufs-tolerance", metavar="T", help="allowed distance from the target in LU (needs --target-lufs)")
    ap.add_argument("--true-peak-dbtp", metavar="C", help="explicit true-peak ceiling in dBTP, below 0")
    ap.add_argument("--max-lra", metavar="L", help="explicit loudness-range limit in LU (inclusive)")
    ap.add_argument("--stream", metavar="N", default="0", help="audio stream to measure, 0-based among audio streams (default 0)")
    ap.add_argument("--report", metavar="PATH", help="also write the JSON report to PATH (never overwrites silently)")
    ap.add_argument("--force", action="store_true", help="allow --report to replace an existing file")
    return ap


# --------------------------------------------------------------------------- profiles

def read_loudness_profile(profile: dict) -> dict:
    """Types of a loudness profile checked and normalised: {"enforce", "values", "tolerance"}. Mistyped numbers are exit 3."""
    values = qa.json_object(profile.get("values"), "values")
    tolerance = qa.json_object(profile.get("tolerance"), "tolerance")
    parsed = {"integrated_lufs": None, "true_peak_max_dbtp": None, "loudness_range_max_lu": None}
    if values.get("integrated_lufs") is not None:
        parsed["integrated_lufs"] = qa.parse_number(values["integrated_lufs"], "values.integrated_lufs", json_value=True)
    if values.get("true_peak_max_dbtp") is not None:
        parsed["true_peak_max_dbtp"] = qa.parse_number(values["true_peak_max_dbtp"], "values.true_peak_max_dbtp", json_value=True)
        if parsed["true_peak_max_dbtp"] >= 0:
            raise qa.QAInputError("values.true_peak_max_dbtp must be below 0")
    if values.get("loudness_range_max_lu") is not None:
        parsed["loudness_range_max_lu"] = qa.parse_number(values["loudness_range_max_lu"], "values.loudness_range_max_lu",
                                                          minimum=0, json_value=True)
    tol = {"integrated_lufs": None}
    if tolerance.get("integrated_lufs") is not None:
        tol["integrated_lufs"] = qa.parse_number(tolerance["integrated_lufs"], "tolerance.integrated_lufs", minimum=0, json_value=True)
    enforce_raw = profile.get("enforce", [])
    if not isinstance(enforce_raw, list) or not all(isinstance(x, str) for x in enforce_raw):
        raise qa.QAInputError("enforce must be a list of gate names")
    for name in enforce_raw:
        if name not in GATES:
            raise qa.QAInputError(f"enforce names an unknown gate {qa.one_line(name, 40)!r}; known: {', '.join(GATES)}")
    enforce = [g for i, g in enumerate(enforce_raw) if g not in enforce_raw[:i]]
    return {"enforce": enforce, "values": parsed, "tolerance": tol}


def load_profile(path, name) -> dict:
    """The named loudness profile as a dict plus {"file": <resolved path>, "name": name}; QAInputError on a bad file or name."""
    pset = qa.load_profile_set(path, "loudness")
    profile = qa.pick_profile(pset, name)
    read_loudness_profile(profile)
    result = dict(profile)
    result["file"] = pset["_resolved_file"]
    result["name"] = name
    return result


# --------------------------------------------------------------------------- measurement

def _audio_stream_count(src: Path) -> int:
    argv = [qa.tool_path("ffprobe"), "-hide_banner", "-v", "error", "-protocol_whitelist", "file", "-select_streams", "a",
            "-show_entries", "stream=index", "-of", "json", "-i", str(src)]
    rc, out, err = qa.run_tool(argv, timeout=qa.PROBE_TIMEOUT_S, label="ffprobe")
    if rc != 0:
        raise qa.QAProbeFailed("ffprobe could not read the file", qa.tail(err), "probe")
    try:
        streams = json.loads(out).get("streams", [])
    except (ValueError, AttributeError, RecursionError):
        raise qa.QAProbeFailed("ffprobe printed invalid JSON", "", "probe") from None
    return len(streams) if isinstance(streams, list) else 0


def parse_summary(stderr: str) -> dict:
    """Integrated loudness, loudness range and true peak from the text AFTER the last `Summary:` of an ebur128 run.

    Nothing else of ffmpeg's stderr is read: container tags echoed there are untrusted text (audit F02).
    """
    if len(_SUMMARY_TAG.findall(stderr)) > 1:  # review F-04: a format change inside the stream makes ffmpeg print one summary per segment
        raise qa.QAToolError("ffmpeg printed several ebur128 Summary blocks: the audio parameters change inside the stream, "
                             "so one loudness value would describe only a part of the file")
    index = stderr.rfind("Summary:")
    if index < 0:
        raise qa.QAToolError("ffmpeg printed no ebur128 Summary block")
    block = stderr[index:]
    found = {}
    for key, pattern in (("integrated_lufs", _INTEGRATED), ("loudness_range_lu", _RANGE), ("true_peak_dbtp", _PEAK)):
        match = pattern.search(block)
        if not match:
            raise qa.QAToolError(f"the ebur128 Summary block has no {key} line")
        found[key] = None if match.group(1).endswith("inf") else float(match.group(1))
    return found


def measure(path, stream=0) -> dict:
    """Measure one audio stream. Zero audio streams is not an exception: audio_streams_total comes back 0."""
    qa.require_tools(["ffprobe", "ffmpeg"])
    src = qa.safe_input_path(path)
    number = qa.parse_int(stream, "--stream", minimum=0)
    total = _audio_stream_count(src)
    result = {"integrated_lufs": None, "true_peak_dbtp": None, "loudness_range_lu": None,
              "stream_index": number, "audio_streams_total": total, "measurer": MEASURER}
    if total == 0:
        return result
    if number >= total:
        raise qa.QAInputError(f"file has {total} audio stream{'s' if total != 1 else ''}; --stream {number} does not exist")
    argv = [qa.tool_path("ffmpeg"), "-nostdin", "-hide_banner", "-nostats", "-v", "info", "-protocol_whitelist", "file",
            "-i", str(src), "-map", f"0:a:{number}", "-vn", "-af", "ebur128=peak=true:framelog=quiet", "-f", "null", "-"]
    rc, _out, err = qa.run_tool(argv, timeout=qa.LONG_TIMEOUT_S, label="ffmpeg loudness measurement")
    if rc != 0:
        raise qa.QAProbeFailed("ffmpeg could not decode the audio stream", qa.tail(err), "measure")
    result.update(parse_summary(err))
    return result


# --------------------------------------------------------------------------- grading (pure)

def _within(measured: float, target: float, tolerance: float) -> bool:
    """round(x, 6) on both sides: abs(-16.3 + 16.0) is 0.30000000000000071 in floats and must pass a 0.3 tolerance."""
    return round(abs(measured - target), 6) <= round(tolerance, 6)


def evaluate(measured: dict, gates: dict, *, profile_meta=None) -> dict:
    """Pure grading. gates = {"enforce": [...], "values": {...}, "tolerance": {...}}. Returns checks/errors/review/notes."""
    enforce = list(gates.get("enforce") or [])
    values = gates.get("values") or {}
    tolerance = gates.get("tolerance") or {}
    target, ceiling, limit = values.get("integrated_lufs"), values.get("true_peak_max_dbtp"), values.get("loudness_range_max_lu")
    tol = tolerance.get("integrated_lufs")
    total = measured.get("audio_streams_total", 1)
    loud, peak, lra = measured.get("integrated_lufs"), measured.get("true_peak_dbtp"), measured.get("loudness_range_lu")
    errors: list[dict] = []
    review: list[dict] = []
    notes: list[dict] = []
    checks = {"audio_stream": total > 0, "measurable": None, "integrated_lufs": None, "true_peak": None,
              "loudness_range": None, "profile_metadata": None if profile_meta is None else bool(profile_meta.get("complete"))}
    if profile_meta is not None and not profile_meta.get("complete"):
        review.append(qa.entry("profile_metadata_incomplete",
                               "The profile has no spec_source or no valid checked_at, so its numbers are not documented."))
    if profile_meta is not None and not enforce:
        review.append(qa.entry("no_enforced_gates", "The profile enforces no gate, so there is nothing to grade."))
    if total <= 0:
        errors.append(qa.entry("no_audio_stream", "The file has no audio stream."))
        return {"checks": checks, "errors": errors, "review": review, "notes": notes}
    if total > 1:
        notes.append(qa.entry("stream_selected", f"The file has {total} audio streams; stream {measured.get('stream_index', 0)} was measured.",
                              stream=measured.get("stream_index", 0), total=total))
    if loud is None or loud <= FLOOR_LUFS:
        checks["measurable"] = False
        errors.append(qa.entry("not_measurable",
                               "The audio is silent, shorter than 0.4 s or below the ebur128 absolute gate, so loudness cannot be measured."))
        return {"checks": checks, "errors": errors, "review": review, "notes": notes}
    checks["measurable"] = True

    if "integrated_lufs" in enforce:
        if target is None:
            review.append(qa.entry("integrated_target_missing", "The integrated-loudness target is not set."))
        elif tol is None:
            review.append(qa.entry("integrated_tolerance_missing",
                                   "The integrated-loudness target has no tolerance, so the result needs a human decision."))
        else:
            checks["integrated_lufs"] = _within(loud, target, tol)
            if not checks["integrated_lufs"]:
                errors.append(qa.entry("integrated_out_of_range",
                                       f"Integrated loudness {loud} LUFS is {abs(loud - target):.1f} LU from the target {target} LUFS (tolerance {tol} LU).",
                                       value=loud, target=target, tolerance=tol))
    elif target is not None and tol is not None and not _within(loud, target, tol):
        notes.append(qa.entry("advisory_integrated_outside_tolerance",
                              f"Integrated loudness {loud} LUFS is outside the advisory target {target} +-{tol} LUFS."))

    if "true_peak" in enforce:
        if ceiling is None:
            review.append(qa.entry("true_peak_ceiling_missing", "The true-peak ceiling is not set."))
        elif peak is not None:
            checks["true_peak"] = round(peak, 6) <= round(ceiling, 6)
            if not checks["true_peak"]:
                errors.append(qa.entry("true_peak_above_ceiling",
                                       f"True peak {peak} dBTP is above the ceiling {ceiling} dBTP.", value=peak, ceiling=ceiling))
    elif ceiling is not None and peak is not None and round(peak, 6) > round(ceiling, 6):
        notes.append(qa.entry("advisory_true_peak_above_ceiling", f"True peak {peak} dBTP is above the advisory ceiling {ceiling} dBTP."))

    if "loudness_range" in enforce:
        if limit is None:
            review.append(qa.entry("loudness_range_limit_missing", "The loudness-range limit is not set."))
        elif lra is not None:
            checks["loudness_range"] = round(lra, 6) <= round(limit, 6)
            if not checks["loudness_range"]:
                errors.append(qa.entry("loudness_range_above_limit",
                                       f"Loudness range {lra} LU is above the limit {limit} LU.", value=lra, limit=limit))
    elif limit is not None and lra is not None and round(lra, 6) > round(limit, 6):
        notes.append(qa.entry("advisory_lra_above_limit", f"Loudness range {lra} LU is above the advisory limit {limit} LU."))
    return {"checks": checks, "errors": errors, "review": review, "notes": notes}


# --------------------------------------------------------------------------- the gate

def _explicit_gates(target_lufs, lufs_tolerance, true_peak_dbtp, max_lra) -> dict:
    values = {"integrated_lufs": None, "true_peak_max_dbtp": None, "loudness_range_max_lu": None}
    tolerance = {"integrated_lufs": None}
    enforce = []
    if target_lufs is not None:
        values["integrated_lufs"] = qa.parse_number(target_lufs, "--target-lufs")
        enforce.append("integrated_lufs")
    if lufs_tolerance is not None:
        tolerance["integrated_lufs"] = qa.parse_number(lufs_tolerance, "--lufs-tolerance", minimum=0)
    if true_peak_dbtp is not None:
        values["true_peak_max_dbtp"] = qa.parse_number(true_peak_dbtp, "--true-peak-dbtp")
        if values["true_peak_max_dbtp"] >= 0:
            raise qa.QAInputError("--true-peak-dbtp must be below 0")
        enforce.append("true_peak")
    if max_lra is not None:
        values["loudness_range_max_lu"] = qa.parse_number(max_lra, "--max-lra", minimum=0)
        enforce.append("loudness_range")
    return {"enforce": enforce, "values": values, "tolerance": tolerance}


def check(path, *, profile=None, profile_name=None, target_lufs=None, lufs_tolerance=None,
          true_peak_dbtp=None, max_lra=None, stream=0) -> dict:
    """Measure and grade; returns the full report exactly as the CLI prints it. Never prints, never exits."""
    explicit_given = any(v is not None for v in (target_lufs, lufs_tolerance, true_peak_dbtp, max_lra))
    number = qa.parse_int(stream, "--stream", minimum=0)
    if profile is not None or profile_name is not None:
        if explicit_given:
            raise qa.QAInputError("--profile cannot be combined with --target-lufs, --lufs-tolerance, --true-peak-dbtp or --max-lra")
        if profile is None:
            raise qa.QAInputError("--profile-name requires --profile")
        mode = "profile"
    else:
        mode = "explicit"
        if lufs_tolerance is not None and target_lufs is None:
            raise qa.QAInputError("--lufs-tolerance requires --target-lufs")
        if not explicit_given:
            raise qa.QAInputError("give --profile/--profile-name or an explicit gate; "
                                  "for a plain measurement use media.py qa or code-cartoon qa_audio.py loud")
    gates = _explicit_gates(target_lufs, lufs_tolerance, true_peak_dbtp, max_lra) if mode == "explicit" else None
    qa.refuse_unc(path)
    if profile is not None:
        qa.refuse_unc(profile)
    tools = qa.require_tools(["ffprobe", "ffmpeg"])
    src = qa.safe_input_path(path)
    meta = None
    if mode == "profile":
        pset = qa.load_profile_set(profile, "loudness")
        chosen = qa.pick_profile(pset, profile_name)
        meta = qa.profile_block(pset, profile_name, chosen, "loudness")
        gates = read_loudness_profile(chosen)

    values, tolerance = gates["values"], gates["tolerance"]
    report = qa.new_report(TOOL, src, ffmpeg_version=tools["version"], profile=meta)
    report["mode"] = mode
    notes: list[dict] = []
    if tools["unparsed"]:
        notes.append(qa.entry("ffmpeg_version_unparsed", "The FFmpeg version string has no number; the 5.1 minimum could not be confirmed."))
    try:
        measured = measure(src, number)
    except qa.QAProbeFailed as exc:
        code = "probe_failed" if exc.stage == "probe" else "not_measurable"
        report.update(stream_index=number, audio_streams_total=None,
                      targets=_targets(values, tolerance, gates["enforce"]),
                      measured={"integrated_lufs": None, "true_peak_dbtp": None, "loudness_range_lu": None, "measurer": MEASURER},
                      deviation={"integrated_lu": None, "true_peak_margin_db": None})
        checks = {"audio_stream": None, "measurable": False, "integrated_lufs": None, "true_peak": None,
                  "loudness_range": None, "profile_metadata": None if meta is None else meta["complete"]}
        errors = [qa.entry(code, str(exc) + ".", details={"tool_stderr_tail": exc.tail})]
        return qa.close_report(report, checks=checks, errors=errors, review=[], notes=notes, limits=LIMITS)

    graded = evaluate(measured, gates, profile_meta=meta)
    deviation = {"integrated_lu": None, "true_peak_margin_db": None}
    if graded["checks"]["measurable"]:
        if values["integrated_lufs"] is not None:
            deviation["integrated_lu"] = qa.round3(measured["integrated_lufs"] - values["integrated_lufs"])
        if values["true_peak_max_dbtp"] is not None and measured["true_peak_dbtp"] is not None:
            deviation["true_peak_margin_db"] = qa.round3(values["true_peak_max_dbtp"] - measured["true_peak_dbtp"])
    report.update(
        stream_index=measured["stream_index"], audio_streams_total=measured["audio_streams_total"],
        targets=_targets(values, tolerance, gates["enforce"]),
        measured={"integrated_lufs": measured["integrated_lufs"], "true_peak_dbtp": measured["true_peak_dbtp"],
                  "loudness_range_lu": measured["loudness_range_lu"], "measurer": measured["measurer"]},
        deviation=deviation)
    return qa.close_report(report, checks=graded["checks"], errors=graded["errors"], review=graded["review"],
                           notes=notes + graded["notes"], limits=LIMITS)


def _targets(values: dict, tolerance: dict, enforce: list) -> dict:
    return {"integrated_lufs": values["integrated_lufs"], "integrated_lufs_tolerance": tolerance["integrated_lufs"],
            "true_peak_max_dbtp": values["true_peak_max_dbtp"], "loudness_range_max_lu": values["loudness_range_max_lu"],
            "enforced": list(enforce)}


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
        report = check(args.file, profile=args.profile, profile_name=args.profile_name, target_lufs=args.target_lufs,
                       lufs_tolerance=args.lufs_tolerance, true_peak_dbtp=args.true_peak_dbtp, max_lra=args.max_lra,
                       stream=args.stream)
        if report_path is not None:
            qa.write_report(report_path, report, force=args.force)
        return qa.emit(report)
    except qa.QAError as exc:
        return qa.not_run(exc)
    except Exception as exc:  # noqa: BLE001 - last line of defence: a crash is exit 3 with a name, not a traceback
        return qa.internal_error(exc)


if __name__ == "__main__":
    sys.exit(main())
