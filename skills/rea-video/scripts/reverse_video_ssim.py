#!/usr/bin/env python3
"""Local video comparison. Python stdlib + ffmpeg/ffprobe; no network calls.

Exit codes: 0 comparison passes, 1 completed below threshold, 2 execution error.
Infinite PSNR is serialized as the JSON string "inf" (never nonstandard Infinity).
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from fractions import Fraction
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


DEFAULT_OUT = Path(r"./video-jobs\ssim-check")
SELFTEST_OUT = Path(r"~/.gemini/antigravity-bridge/state\tmp\ssim-selftest")


def run(args, cwd=None):
    result = subprocess.run(
        [str(arg) for arg in args], cwd=cwd, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
    )
    if result.returncode:
        detail = result.stderr.decode("utf-8", errors="replace")[-7000:]
        raise RuntimeError(f"{Path(str(args[0])).name} exited {result.returncode}: {detail}")
    return result


def ffmpeg(*args, cwd=None):
    return run([
        "ffmpeg", "-hide_banner", "-nostdin", "-y", "-threads", "2",
        "-filter_threads", "2", "-filter_complex_threads", "2", *args,
    ], cwd=cwd)


def probe(path):
    data = json.loads(run([
        "ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
        "stream=width,height,duration,avg_frame_rate:stream_tags=rotate:stream_side_data=rotation:format=duration",
        "-of", "json", path,
    ]).stdout)
    if not data.get("streams"):
        raise ValueError(f"No video stream: {path}")
    stream = data["streams"][0]
    duration = float(stream.get("duration") or data.get("format", {}).get("duration") or 0)
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError(f"Cannot determine positive video duration: {path}")
    width, height = int(stream["width"]), int(stream["height"])
    rotation = float(stream.get("tags", {}).get("rotate", 0))
    for side_data in stream.get("side_data_list", []):
        rotation = float(side_data.get("rotation", rotation))
    if round(rotation) % 180 == 90:
        width, height = height, width
    return {"width": width, "height": height, "duration": duration,
            "fps": stream.get("avg_frame_rate", "0/0")}


def normalize(width, height, fps):
    return (f"setpts=PTS-STARTPTS,fps={fps:.9g},"
            f"scale={width}:{height}:flags=lanczos,setsar=1,format=yuv444p")


def read_stats(path, key):
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        fields = dict(re.findall(r"([A-Za-z0-9_]+):([^\s]+)", line))
        if "n" in fields and key in fields:
            rows.append((int(fields["n"]), float(fields[key])))
    if not rows:
        raise RuntimeError(f"No {key} samples in {path}")
    return rows


def make_sheet(reference, candidate, normalizer, worst, output, fps):
    """Six rows: reference | candidate | absolute RGB pixel difference.

    Differences are calculated before shrinking, so small details remain visible.
    Temporary PPMs keep this independent of Pillow and font installations.
    """
    with tempfile.TemporaryDirectory(prefix="ssim-frames-", dir=output.parent) as tmp:
        tmp = Path(tmp)
        for index, item in enumerate(worst):
            frame = item["frame"]
            selector = f"{normalizer},select=eq(n\\,{frame}),format=rgb24"
            # Decode exactly the same normalized frame indices used by the metrics.
            raw = []
            for video in (reference, candidate):
                raw.append(ffmpeg(
                    "-i", video, "-vf", selector, "-frames:v", "1",
                    "-fps_mode", "vfr", "-f", "image2pipe", "-c:v", "ppm", "pipe:1",
                ).stdout)
            decoded = []
            for blob in raw:
                match = re.match(rb"P6\s+(\d+)\s+(\d+)\s+255\s", blob)
                if not match:
                    raise RuntimeError(f"Could not extract frame {frame}")
                width, height = map(int, match.groups())
                pixels = blob[match.end():]
                if len(pixels) != width * height * 3:
                    raise RuntimeError("Invalid extracted RGB frame length")
                decoded.append(pixels)
            left, right = decoded
            difference = bytes(abs(a - b) for a, b in zip(left, right))
            # Write one PPM row, then downscale with FFmpeg to cap sheet memory.
            row = tmp / f"row{index:02d}.ppm"
            stride = width * 3
            with row.open("wb") as handle:
                handle.write(f"P6\n{width * 3} {height}\n255\n".encode("ascii"))
                for y in range(height):
                    start = y * stride
                    for pixels in (left, right, difference):
                        handle.write(pixels[start:start + stride])
            ffmpeg("-i", row, "-vf", "scale=1152:-2:flags=lanczos", "-frames:v", "1",
                   tmp / f"thumb{index:02d}.png")
        ffmpeg("-framerate", "1", "-i", tmp / "thumb%02d.png", "-vf",
               f"tile=1x{len(worst)}:padding=3:margin=3:color=gray", "-frames:v", "1",
               "-q:v", "2", output)


def compare(reference, candidate, out_dir, threshold=0.92, fps=15.0):
    reference, candidate = Path(reference).resolve(), Path(candidate).resolve()
    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    if not math.isfinite(threshold) or not 0 <= threshold <= 1:
        raise ValueError("--threshold must be between 0 and 1")
    if not math.isfinite(fps) or fps <= 0 or fps > 240:
        raise ValueError("--fps must be positive and at most 240")
    for path in (reference, candidate):
        if not path.is_file():
            raise FileNotFoundError(f"Input video not found: {path}")
    ref, cand = probe(reference), probe(candidate)
    normalizer = normalize(ref["width"], ref["height"], fps)
    # Relative stats filenames avoid FFmpeg's filter escaping of Windows drive colons.
    graph = (
        f"[0:v:0]{normalizer},split=2[rs][rp];"
        f"[1:v:0]{normalizer},split=2[cs][cp];"
        "[rs][cs]ssim=stats_file=ssim_stats.log:shortest=1:repeatlast=0[s];"
        "[rp][cp]psnr=stats_file=psnr_stats.log:shortest=1:repeatlast=0[p]"
    )
    result = ffmpeg("-i", reference, "-i", candidate, "-filter_complex", graph,
                    "-map", "[s]", "-map", "[p]", "-an", "-f", "null", "-", cwd=out_dir)
    stderr = result.stderr.decode("utf-8", errors="replace")
    (out_dir / "ffmpeg_metrics.log").write_text(stderr, encoding="utf-8")
    samples = read_stats(out_dir / "ssim_stats.log", "All")
    psnr_samples = read_stats(out_dir / "psnr_stats.log", "psnr_avg")
    if len(samples) != len(psnr_samples):
        raise RuntimeError("SSIM and PSNR frame counts differ")
    ssim_match = re.findall(r"SSIM .*?All:([0-9.eE+-]+)", stderr)
    ssim_all = float(ssim_match[-1]) if ssim_match else sum(v for _, v in samples) / len(samples)
    psnr_match = re.findall(r"PSNR .*?average:([0-9.eE+\-]+|inf)", stderr)
    if not psnr_match:
        raise RuntimeError("Missing aggregate PSNR in FFmpeg output")
    psnr = float(psnr_match[-1])
    if not math.isfinite(ssim_all) or math.isnan(psnr):
        raise RuntimeError("FFmpeg returned invalid comparison metrics")
    buckets = defaultdict(list)
    for n, score in samples:
        buckets[int((n - 1) / fps)].append(score)
    timeline = [{"second": second, "ssim": sum(values) / len(values), "frames": len(values)}
                for second, values in sorted(buckets.items())]
    worst = [{"frame": n - 1, "timestamp": round((n - 1) / fps, 6), "ssim": value}
             for n, value in sorted(samples, key=lambda entry: (entry[1], entry[0]))[:6]]
    sheet = out_dir / "worst_frames_diff.jpg"
    make_sheet(reference, candidate, normalizer, worst, sheet, fps)
    # Never silently pass a matching prefix of a truncated or extended candidate.
    duration_delta = cand["duration"] - ref["duration"]
    source_periods = []
    for info in (ref, cand):
        try:
            rate = float(Fraction(info["fps"]))
            if rate > 0:
                source_periods.append(1 / rate)
        except (ValueError, ZeroDivisionError):
            pass
    duration_tolerance = max([1 / fps, *source_periods]) + 0.001
    duration_ok = abs(duration_delta) <= duration_tolerance
    passed = ssim_all >= threshold and duration_ok
    if not duration_ok:
        hint = "Match video durations first; the metrics cover only their shared interval."
    elif not passed:
        hint = ("Inspect worst_frames_diff.jpg in worst_timestamps order (reference | candidate | "
                "absolute RGB diff). Fix cut timing, alignment, typography, colors and motion; render and rerun.")
    else:
        hint = "Threshold met. Review the worst frames visually; SSIM does not validate audio or meaning."
    report = {
        "ok": True, "pass": passed, "reference": str(reference), "candidate": str(candidate),
        "ssim_all": ssim_all, "psnr_avg": "inf" if math.isinf(psnr) else psnr,
        "threshold": threshold, "fps": fps, "frames_compared": len(samples),
        "resolution": {"width": ref["width"], "height": ref["height"]},
        "duration_reference": ref["duration"], "duration_candidate": cand["duration"],
        "duration_delta": duration_delta, "duration_ok": duration_ok,
        "ssim_timeline": timeline, "worst_timestamps": [item["timestamp"] for item in worst],
        "worst_frames": worst, "contact_sheet": str(sheet),
        "contact_sheet_columns": ["reference", "candidate", "absolute RGB pixel diff"],
        "iteration_hint": hint,
    }
    write_report(out_dir / "ssim_report.json", report)
    return report


def write_report(path, report):
    Path(path).write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
                          encoding="utf-8")


def selftest():
    SELFTEST_OUT.mkdir(parents=True, exist_ok=True)
    reference = SELFTEST_OUT / "reference.mp4"
    modified = SELFTEST_OUT / "modified.mp4"
    # Two synthetic two-second sources; modified has a localized middle-second change.
    base = ["-f", "lavfi", "-i", "testsrc2=size=320x180:rate=15:duration=2"]
    ffmpeg(*base, "-c:v", "libx264", "-threads", "2", "-crf", "18", "-pix_fmt", "yuv420p", reference)
    ffmpeg(*base, "-vf", "drawbox=x=30:y=20:w=220:h=120:color=red:t=fill:enable='between(t,0.5,1.5)'",
           "-c:v", "libx264", "-threads", "2", "-crf", "18", "-pix_fmt", "yuv420p", modified)
    identical = compare(reference, reference, SELFTEST_OUT / "identical")
    changed = compare(reference, modified, SELFTEST_OUT / "modified")
    if not (identical["ssim_all"] > 0.99 and identical["pass"]
            and changed["ssim_all"] < identical["ssim_all"] and not changed["pass"]
            and len(changed["worst_timestamps"]) == 6
            and Path(changed["contact_sheet"]).stat().st_size > 0
            and len(changed["ssim_timeline"]) == 2):
        raise RuntimeError("Selftest comparison invariants failed")
    report = {"ok": True, "selftest": "PASS", "identical_ssim": identical["ssim_all"],
              "modified_ssim": changed["ssim_all"], "contact_sheet": changed["contact_sheet"]}
    write_report(SELFTEST_OUT / "selftest_report.json", report)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path)
    parser.add_argument("--candidate", type=Path)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--threshold", type=float, default=0.92)
    parser.add_argument("--fps", type=float, default=15)
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)
    if not args.selftest and (args.reference is None or args.candidate is None):
        parser.error("--reference and --candidate are required unless --selftest is used")
    try:
        for executable in ("ffmpeg", "ffprobe"):
            if not shutil.which(executable):
                raise RuntimeError(f"{executable} must be on PATH")
        report = selftest() if args.selftest else compare(
            args.reference, args.candidate, args.out_dir, args.threshold, args.fps)
        print(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False))
        return 0 if args.selftest or report["pass"] else 1
    except (OSError, ValueError, RuntimeError) as exc:
        report = {"ok": False, "pass": False, "ssim_all": None, "psnr_avg": None,
                  "threshold": args.threshold if math.isfinite(args.threshold) else None,
                  "worst_timestamps": [], "iteration_hint": "Resolve the error and rerun.", "error": str(exc)}
        destination = SELFTEST_OUT if args.selftest else args.out_dir
        try:
            destination.mkdir(parents=True, exist_ok=True)
            write_report(destination / ("selftest_report.json" if args.selftest else "ssim_report.json"), report)
        except OSError:
            pass
        print(json.dumps(report, indent=2, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
