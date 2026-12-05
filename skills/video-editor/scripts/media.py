#!/usr/bin/env python3
"""Local, explicit-input FFmpeg recipes. No network, credentials or implicit music."""
from __future__ import annotations

import argparse
from bisect import bisect_left
import hashlib
import io
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def local_file(value: str | Path) -> Path:
    path = Path(value).expanduser().resolve(strict=True)
    if not path.is_file():
        raise ValueError("Input must be a local file")
    return path


def safe_root(value: str | Path, sources=()) -> Path:
    raw = Path(value).expanduser()
    if not raw.is_absolute():
        raise ValueError("--output-root must be absolute")
    root = raw.resolve()
    home = Path.home()
    protected = [home / name for name in (".claude", ".agents", ".brain", ".agent-memory/")]
    protected += [home / ".codex" / name for name in ("skills", "plugins")]
    for base in protected:
        if root.is_relative_to(base.resolve()):
            raise ValueError("Output root is a protected configuration/source path")
    for source in sources:
        if root.is_relative_to(Path(source).resolve().parent):
            raise ValueError("Output root must be separate from the input media directory")
    return root


def destination(root: Path, name: str) -> Path:
    if Path(name).name != name or name in ("", ".", "..") or ":" in name:
        raise ValueError("Output name must be a simple filename")
    result = (root / name).resolve()
    if not result.is_relative_to(root.resolve()):
        raise ValueError("Output escapes the declared output root")
    if result.exists():
        raise FileExistsError(result)
    return result


def run(args: list[str], timeout: int = 1800) -> subprocess.CompletedProcess:
    binary = shutil.which(args[0])
    if not binary:
        raise RuntimeError(f"Missing executable: {args[0]}")
    result = subprocess.run([binary, *map(str, args[1:])], capture_output=True,
                            text=True, encoding="utf-8", errors="replace", timeout=timeout)
    if result.returncode:
        raise RuntimeError(f"{args[0]} failed ({result.returncode}): {result.stderr[-3000:]}")
    return result


def probe(source: Path) -> dict:
    data = json.loads(run(["ffprobe", "-v", "error", "-show_format", "-show_streams",
                           "-of", "json", str(source)]).stdout)
    data["source"] = str(source)
    data["sha256"] = sha256(source)
    return data


def duration(info: dict) -> float:
    value = float(info["format"]["duration"])
    if not math.isfinite(value) or value <= 0:
        raise ValueError("Finite positive media duration required")
    return value


def save_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


def video_packets(source: Path) -> dict:
    data = json.loads(run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                           "-show_packets", "-show_data_hash", "sha256", "-show_entries",
                           "packet=pts_time,dts_time,duration_time,size,data_hash",
                           "-of", "json", str(source)]).stdout)["packets"]
    hashes = [p["data_hash"] for p in data]
    times = [[p.get(k) for k in ("pts_time", "dts_time", "duration_time")] for p in data]
    digest = lambda obj: hashlib.sha256(json.dumps(obj, separators=(",", ":")).encode()).hexdigest()
    return {"count": len(data), "payload_sha256": digest(hashes), "timing_sha256": digest(times)}


def qa(source: Path, root: Path, name="qa.json", expected_duration=None, expected_frames=None) -> dict:
    report_path = destination(root, name)
    log_path = destination(root, Path(name).stem + "-decode.log")
    info = probe(source)
    videos = [s for s in info["streams"] if s["codec_type"] == "video"]
    audios = [s for s in info["streams"] if s["codec_type"] == "audio"]
    if not videos:
        raise ValueError("QA requires a video stream")
    command = ["ffmpeg", "-hide_banner", "-nostats", "-xerror", "-i", str(source),
               "-map", "0:v:0", "-vf", "blackdetect=d=0.12:pix_th=0.1:pic_th=0.98,freezedetect=n=-50dB:d=1"]
    if audios:
        command += ["-map", "0:a:0", "-af", "ebur128=peak=true"]
    command += ["-f", "null", "-"]
    decoded = run(command)
    root.mkdir(parents=True, exist_ok=True)
    with log_path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(decoded.stderr)
    summary = decoded.stderr.rsplit("Summary:", 1)[-1]
    def number(pattern):
        match = re.search(pattern, summary)
        if not match:
            return None
        value = float(match.group(1))
        return value if math.isfinite(value) else None
    count = json.loads(run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames",
                            "-show_entries", "stream=nb_read_frames", "-of", "json", str(source)]).stdout)
    frames = int(count["streams"][0]["nb_read_frames"])
    measured_duration = duration(info)
    checks = {"full_decode": True, "positive_duration": measured_duration > 0, "decoded_frames": frames > 0}
    if expected_duration is not None:
        checks["expected_duration"] = abs(measured_duration - expected_duration) <= 0.05
    if expected_frames is not None:
        checks["expected_frames"] = frames == expected_frames
    report = {
        "schema": "codex-local-media-qa-v1", "source": str(source), "source_sha256": info["sha256"],
        "technical_status": "PASS" if all(checks.values()) else "FAIL", "checks": checks,
        "duration_seconds": measured_duration, "decoded_frame_count": frames,
        "video": {k: videos[0].get(k) for k in ("codec_name", "width", "height", "avg_frame_rate", "pix_fmt")},
        "audio_stream_count": len(audios), "integrated_lufs": number(r"I:\s+(-?[\d.]+) LUFS"),
        "true_peak_dbtp": number(r"Peak:\s+(-?[\d.]+) dBFS"),
        "decode_scope": "Entire duration of first video and first audio stream; additional tracks are not reviewed",
        "review_flags": [line for line in decoded.stderr.splitlines()
                         if "black_start:" in line or "lavfi.freezedetect." in line],
        "review_flags_are_not_automatic_failures": True,
        "full_audiovisual_review": "NOT_PERFORMED",
        "limits": "Decode/measurements do not prove identity, anatomy, lip sync, pronunciation, emotion or story quality. Intentional title cards can trigger freeze/black detectors.",
        "ffmpeg_version": run(["ffmpeg", "-version"]).stdout.splitlines()[0], "decode_log": str(log_path),
    }
    save_json(report_path, report)
    return report


def sample_times(frame_times: list[float], count: int) -> list[float]:
    if count < 2 or count > 240:
        raise ValueError("Samples must be between 2 and 240")
    if not frame_times:
        raise ValueError("Decoded video frame timestamps required")
    start, end = frame_times[0], frame_times[-1]
    return [frame_times[min(bisect_left(frame_times, start + (end - start) * i / (count - 1)),
                            len(frame_times) - 1)] for i in range(count)]


def video_frame_times(source: Path, info: dict) -> list[float]:
    data = json.loads(run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                           "-show_frames", "-show_entries", "frame=best_effort_timestamp_time",
                           "-of", "json", str(source)]).stdout)
    start = float(info.get("format", {}).get("start_time", 0))
    if not math.isfinite(start):
        raise ValueError("Finite media start time required")
    times = []
    for frame in data.get("frames", []):
        try:
            seconds = float(frame["best_effort_timestamp_time"]) - start
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise ValueError("Finite video frame timestamps required") from exc
        if not math.isfinite(seconds) or seconds < -0.000001:
            raise ValueError("Finite nonnegative relative video frame timestamps required")
        times.append(max(0.0, seconds))
    return sorted(set(times))


def contact(source: Path, root: Path, samples=24, cols=4, width=240, prefix="contact") -> dict:
    from PIL import Image, ImageDraw, ImageFont
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("Missing executable: ffmpeg")
    if not 1 <= cols <= 8 or not 100 <= width <= 640:
        raise ValueError("Bounded contact sheet dimensions required")
    target = destination(root, prefix + ".jpg")
    receipt = destination(root, prefix + ".json")
    info = probe(source)
    times = sample_times(video_frame_times(source, info), samples)
    font = ImageFont.load_default(size=16)
    tiles = []
    for seconds in times:
        # ffprobe prints rounded timestamps; do not seek just beyond the actual frame.
        seek = f"{max(0.0, seconds - 0.000001):.6f}"
        cmd = [ffmpeg, "-v", "error", "-ss", seek, "-i", str(source), "-map", "0:v:0",
               "-frames:v", "1", "-vf", f"scale={width}:-2", "-f", "image2pipe", "-vcodec", "png", "-"]
        frame = subprocess.run(cmd, capture_output=True, timeout=90, check=True).stdout
        if not frame:
            raise RuntimeError(f"No video frame decoded at {seconds:.6f}s")
        try:
            tile = Image.open(io.BytesIO(frame)).convert("RGB")
        except OSError as exc:
            raise RuntimeError(f"Invalid decoded video frame at {seconds:.6f}s") from exc
        tiles.append(tile)
    height = tiles[0].height
    sheet = Image.new("RGB", (cols * width, math.ceil(samples / cols) * (height + 28)), "#101820")
    draw = ImageDraw.Draw(sheet)
    for i, (tile, seconds) in enumerate(zip(tiles, times)):
        x, y = (i % cols) * width, (i // cols) * (height + 28)
        sheet.paste(tile, (x, y))
        draw.text((x + 5, y + height + 4), f"{seconds:07.3f}s", font=font, fill="white")
    root.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as stream:
        sheet.save(stream, format="JPEG", quality=92)
    result = {"source": str(source), "source_sha256": info["sha256"], "sheet": str(target),
              "samples_seconds": times,
              "coverage": "First video stream: uniform time targets snapped forward to decoded frame timestamps, including first and last frames; repeated frames are possible. Intervals are not watched.",
              "audio_review": "NOT_PERFORMED"}
    save_json(receipt, result)
    return result


def cut(source: Path, root: Path, start: float, end: float, name="cut.mp4") -> dict:
    info = probe(source)
    if not all(math.isfinite(v) for v in (start, end)) or not 0 <= start < end <= duration(info) + 0.001:
        raise ValueError("Cut must satisfy 0 <= start < end <= source duration")
    target = destination(root, name)
    receipt = destination(root, Path(name).stem + "-receipt.json")
    root.mkdir(parents=True, exist_ok=True)
    run(["ffmpeg", "-v", "error", "-n", "-i", str(source), "-ss", str(start), "-t", str(end - start),
         "-map", "0:v:0", "-map", "0:a:0?", "-c:v", "libx264", "-crf", "18", "-preset", "fast",
         "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(target)])
    data = {"operation": "accurate_cut_reencode", "source": str(source), "source_sha256": info["sha256"],
            "source_window_seconds": [start, end], "output": str(target), "output_sha256": sha256(target),
            "video_stream_copied": False, "audio_reencoded": True}
    save_json(receipt, data)
    return data


def mux(source: Path, audio: Path, root: Path, name="mux.mp4") -> dict:
    video_info, audio_info = probe(source), probe(audio)
    seconds = duration(video_info)
    if not any(s["codec_type"] == "audio" for s in audio_info["streams"]):
        raise ValueError("Replacement source has no audio stream")
    if duration(audio_info) + 0.005 < seconds:
        raise ValueError("Replacement audio is too short; no implicit loop/padding")
    target = destination(root, name)
    receipt = destination(root, Path(name).stem + "-receipt.json")
    root.mkdir(parents=True, exist_ok=True)
    run(["ffmpeg", "-v", "error", "-n", "-i", str(source), "-i", str(audio), "-map", "0:v:0",
         "-map", "1:a:0", "-t", str(seconds), "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
         "-movflags", "+faststart", str(target)])
    before, after = video_packets(source), video_packets(target)
    data = {"operation": "replace_audio", "source": str(source), "source_sha256": video_info["sha256"],
            "audio": str(audio), "audio_sha256": audio_info["sha256"], "output": str(target),
            "output_sha256": sha256(target), "source_video_packets": before, "output_video_packets": after,
            "identical_video_packets_and_timing": before == after, "audio_reencoded": True,
            "audio_end_policy": "Explicit trim to video duration; never looped or padded"}
    save_json(receipt, data)
    if before != after:
        raise RuntimeError("Mux output exists but packet/timing identity gate failed; do not release")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="command", required=True)
    for name in ("probe", "qa", "contact", "cut", "mux"):
        sub = subs.add_parser(name)
        sub.add_argument("source")
        if name != "probe":
            sub.add_argument("--output-root", required=True)
        if name == "qa":
            sub.add_argument("--name", default="qa.json")
            sub.add_argument("--expected-duration", type=float)
            sub.add_argument("--expected-frames", type=int)
        elif name == "contact":
            sub.add_argument("--samples", type=int, default=24)
            sub.add_argument("--cols", type=int, default=4)
            sub.add_argument("--width", type=int, default=240)
            sub.add_argument("--prefix", default="contact")
        elif name == "cut":
            sub.add_argument("--start", required=True, type=float)
            sub.add_argument("--end", required=True, type=float)
            sub.add_argument("--name", default="cut.mp4")
        elif name == "mux":
            sub.add_argument("--audio", required=True)
            sub.add_argument("--name", default="mux.mp4")
    args = parser.parse_args()
    source = local_file(args.source)
    if args.command == "probe":
        result = probe(source)
    else:
        sources = [source]
        if args.command == "mux":
            audio = local_file(args.audio)
            sources.append(audio)
        root = safe_root(args.output_root, sources)
        if args.command == "qa":
            result = qa(source, root, args.name, args.expected_duration, args.expected_frames)
        elif args.command == "contact":
            result = contact(source, root, args.samples, args.cols, args.width, args.prefix)
        elif args.command == "cut":
            result = cut(source, root, args.start, args.end, args.name)
        else:
            result = mux(source, audio, root, args.name)
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    if result.get("technical_status") == "FAIL":
        raise SystemExit(2)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, FileNotFoundError, FileExistsError, subprocess.SubprocessError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
