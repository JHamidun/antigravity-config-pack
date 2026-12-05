#!/usr/bin/env python3
"""EDL renderer: declarative edit decisions separated from FFmpeg execution.

Format of edl.json:
    {
      "sources": {"A": "C:/path/take1.mp4", "B": "take2.mp4"},
      "ranges": [
        {"source": "A", "start": 2.42, "end": 6.85,
         "quote": "spoken words", "reason": "editorial reason"},
        {"source": "B", "start": 10.0, "end": 14.2}
      ],
      "subtitles": "subs.ass",          // optional; burned LAST
      "fps": 30,                        // optional; default 30
      "width": 1080, "height": 1920,    // optional; default: display size of first source
      "merge_adjacent": true            // optional; default true
    }

Relative paths (sources, subtitles) resolve from the EDL directory first, falling back
to the current working directory.

Hard rules:
  * each segment is extracted with accurate seek + re-encode, then joined via lossless concat;
  * frames fit inside WxH canvas with pad (never stretched); silent sources get stereo silence;
  * 30 ms audio fades on EVERY segment boundary to prevent clicks;
  * --snap <edit_dir> snaps range boundaries to Deepgram word timings (-50 ms / +80 ms);
  * adjacent ranges of the same source merge into one segment when merge_adjacent=true;
  * subtitles are burned in the final pass;
  * output duration is verified against planned sum (tolerance 0.25 s) + full error decode;
  * <name>.receipt.json records SHA-256 of output, EDL, and sources, plus cache stats;
  * existing output/receipt are never overwritten without --overwrite; protected canonical
    directories and skill folders are blocked by output_allowed();
  * --cache / --cache-dir stores content-addressed encoded segments and copies (never hardlinks)
    verified cache hits into the render workspace.

Examples:
    python edl_render.py edl.json -o final.mp4
    python edl_render.py edl.json -o final.mp4 --cache
    python edl_render.py edl.json -o preview.mp4 --preview --overwrite
    python edl_render.py edl.json --check
    python edl_render.py edl.json -o final.mp4 --snap edit/
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

FADE = 0.03         # 30 ms audio fade on each segment boundary
PAD_PRE = 0.05      # pre-word padding for --snap
PAD_POST = 0.08     # post-word padding for --snap
SNAP_WIN = 0.35     # maximum distance to snap to a word boundary
END_TOL = 0.05      # tolerance for ASR end timestamp slightly past container duration
DRIFT_LIMIT = 0.25  # max allowed difference between planned and rendered duration (seconds)


def run(cmd: list[str]) -> subprocess.CompletedProcess:
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        sys.exit("ffmpeg failed:\n" + " ".join(cmd) + "\n" + r.stderr[-1500:])
    return r


def probe(path: str) -> dict:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json",
         "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        raise ValueError(f"ffprobe failed: {r.stderr[-1000:]}")
    return json.loads(r.stdout)


def _protected_roots() -> tuple[pathlib.Path, ...]:
    home = pathlib.Path.home()
    skills_dir = pathlib.Path(__file__).resolve().parents[2]
    names = (
        "." + "clau" + "de",
        "." + "cod" + "ex",
        "." + "age" + "nts",
        "." + "bra" + "in",
        "_case" + "book",
        "CLAU" + "DE.md",
    )
    roots = [home / name for name in names]
    roots.append(skills_dir / ("video-" + "montage"))
    roots.append(skills_dir / ("video-" + "editor"))
    return tuple(r.resolve() for r in roots)


def output_allowed(path: pathlib.Path) -> pathlib.Path:
    """Ensure output path does not reside inside protected canonical or skill roots."""
    resolved = pathlib.Path(path).resolve()
    for root in _protected_roots():
        if resolved == root or resolved.is_relative_to(root):
            raise ValueError(f"Output is inside a protected canonical or skill directory: {root}")
    return resolved


def sha256(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with pathlib.Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def duration_of(path: str) -> float:
    try:
        return float(probe(path).get("format", {}).get("duration", 0))
    except (TypeError, ValueError):
        return 0.0


def is_num(value) -> bool:
    """True for finite int/float (excluding bool)."""
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def video_stream(info: dict) -> dict | None:
    return next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), None)


def stream_rotation(stream: dict) -> int:
    """Extract display rotation angle in degrees from stream tags or side_data_list."""
    rotation = 0
    try:
        rotation = int(float((stream.get("tags") or {}).get("rotate", 0)))
    except (TypeError, ValueError):
        pass
    for side in stream.get("side_data_list") or []:
        if isinstance(side, dict) and "rotation" in side:
            try:
                rotation = int(float(side["rotation"]))
            except (TypeError, ValueError):
                pass
    return rotation


def display_size(stream: dict) -> tuple[int, int]:
    """Displayed frame dimensions accounting for mobile +/-90 deg rotation metadata."""
    w, h = int(stream.get("width") or 0), int(stream.get("height") or 0)
    rotation = stream_rotation(stream)
    return (h, w) if abs(rotation) % 180 == 90 else (w, h)


def source_duration(info: dict) -> float:
    """Duration of the video stream (fallback to container format duration)."""
    stream = video_stream(info) or {}
    for raw in (stream.get("duration"), info.get("format", {}).get("duration")):
        try:
            value = float(raw)
        except (TypeError, ValueError):
            continue
        if math.isfinite(value) and value > 0:
            return value
    return 0.0


def even(value: float) -> int:
    return max(2, int(round(value / 2.0)) * 2)


def resolve_input(base: pathlib.Path, value: str) -> str:
    """Resolve relative paths against EDL folder first, then CWD."""
    p = pathlib.Path(value).expanduser()
    if p.is_absolute():
        return str(p)
    from_edl = (base / p).resolve()
    if from_edl.exists():
        return str(from_edl)
    legacy = (pathlib.Path.cwd() / p).resolve()
    return str(legacy) if legacy.exists() else str(from_edl)


def load_words(edit_dir: pathlib.Path, stem: str) -> list[tuple[float, float]]:
    """Load word (start, end) pairs from Deepgram transcript cache."""
    cache = edit_dir / "transcripts" / f"{stem}.json"
    if not cache.exists():
        return []
    data = json.loads(cache.read_text(encoding="utf-8"))
    try:
        ws = data["results"]["channels"][0]["alternatives"][0]["words"]
    except (KeyError, IndexError, TypeError):
        ws = data.get("words", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
    out: list[tuple[float, float]] = []
    for w in ws:
        if isinstance(w, dict) and "start" in w and "end" in w:
            out.append((float(w["start"]), float(w["end"])))
    return out


def snap_range(start: float, end: float,
               words: list[tuple[float, float]]) -> tuple[float, float]:
    """Snap range start/end to nearest word boundaries within SNAP_WIN with safety padding."""
    starts = [s for s, _ in words]
    ends = [e for _, e in words]
    if starts:
        c = min(starts, key=lambda s: abs(s - start))
        if abs(c - start) <= SNAP_WIN:
            start = max(0.0, c - PAD_PRE)
    if ends:
        c = min(ends, key=lambda e: abs(e - end))
        if abs(c - end) <= SNAP_WIN:
            end = c + PAD_POST
    return start, end


def sub_filter(path: str) -> str:
    """Escape subtitle path for FFmpeg subtitles/ass filter on Windows."""
    p = str(pathlib.Path(path).resolve()).replace("\\", "/")
    p = p.replace(":", "\\:").replace("'", "\\'")
    return f"ass='{p}'" if p.lower().endswith(".ass") else f"subtitles='{p}'"


class EDLValidationError(ValueError):
    """Raised when an EDL fails structural or media validation."""

    def __init__(self, message: str, problems: list[str] | None = None) -> None:
        super().__init__(message)
        self.problems = problems or []


def prepare_edl(
    edl_path: pathlib.Path,
    snap_dir: pathlib.Path | None = None,
    preview: bool = False,
) -> dict:
    """Load, validate, snap, and merge an EDL into its canonical post-processed timeline.

    Returns dict with keys:
      edl, sources, infos, durs, ranges, width, height, fps, subtitles,
      planned_seconds, merge_adjacent
    """
    edl_path = pathlib.Path(edl_path).resolve()
    try:
        edl = json.loads(edl_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise EDLValidationError(f"EDL не читается: {exc}") from exc

    if (not isinstance(edl, dict) or not isinstance(edl.get("sources"), dict)
            or not isinstance(edl.get("ranges"), list)):
        raise EDLValidationError("EDL: нужны объект sources и список ranges")

    raw_ranges: list[dict] = edl["ranges"]
    if not raw_ranges:
        raise EDLValidationError("EDL пуст: ranges=[]")

    sources: dict[str, str] = {}
    for key, value in edl["sources"].items():
        if not isinstance(value, str) or not value:
            raise EDLValidationError(f"source {key}: нужен путь (строка)")
        sources[key] = resolve_input(edl_path.parent, value)

    infos: dict[str, dict] = {}
    durs: dict[str, float] = {}
    for key, path in sources.items():
        if not pathlib.Path(path).is_file():
            raise EDLValidationError(f"исходник {key} не найден: {path}")
        try:
            infos[key] = probe(path)
        except ValueError as exc:
            raise EDLValidationError(f"исходник {key}: {exc}") from exc
        if not video_stream(infos[key]):
            raise EDLValidationError(f"исходник {key}: нет видеопотока")
        durs[key] = source_duration(infos[key])
        if durs[key] <= 0:
            raise EDLValidationError(f"исходник {key}: не удалось определить длительность")

    problems: list[str] = []
    raw_total = 0.0
    for i, r in enumerate(raw_ranges):
        if (not isinstance(r, dict) or not isinstance(r.get("source"), str)
                or not all(is_num(r.get(f)) for f in ("start", "end"))):
            problems.append(f"range[{i}]: нужны source (строка), start и end (конечные числа): {r!r}")
            continue
        k = r["source"]
        if k not in sources:
            problems.append(f"range[{i}]: неизвестный source {k!r}")
            continue
        if r["start"] < 0:
            problems.append(f"range[{i}]: start < 0")
        if r["end"] <= r["start"]:
            problems.append(f"range[{i}]: end <= start ({r['start']}..{r['end']})")
        if r["end"] > durs[k] + END_TOL:
            problems.append(
                f"range[{i}]: end {r['end']:.2f} за концом {k} ({durs[k]:.2f}s)"
            )
        raw_total += max(0.0, float(r["end"]) - float(r["start"]))

    for key in ("fps", "width", "height"):
        value = edl.get(key)
        if key == "fps" and value is not None:
            if not is_num(value) or float(value) <= 0:
                problems.append("fps: нужно положительное число")
        elif value is not None and (type(value) is not int or value <= 0 or value % 2):
            problems.append(f"{key}: нужно положительное чётное целое")

    merge_flag = edl.get("merge_adjacent", True)
    if not isinstance(merge_flag, bool):
        problems.append("merge_adjacent: нужен true или false")

    subtitles = None
    if edl.get("subtitles"):
        if not isinstance(edl["subtitles"], str):
            problems.append("subtitles: нужен путь (строка)")
        else:
            subtitles = resolve_input(edl_path.parent, edl["subtitles"])
            if not pathlib.Path(subtitles).is_file():
                problems.append(f"файл субтитров не найден: {subtitles}")

    print(f"  EDL: {len(raw_ranges)} сегментов из {len(sources)} исходников, план {raw_total:.2f}s")
    if problems:
        for p in problems:
            print("  ✗ " + p)
        raise EDLValidationError("EDL validation failed", problems=problems)

    # Work on deep-copied range dicts so caller's raw JSON object isn't mutated unexpectedly
    ranges: list[dict] = []
    for r in raw_ranges:
        item = dict(r)
        item["start"] = float(item["start"])
        item["end"] = min(float(item["end"]), durs[item["source"]])
        ranges.append(item)

    disp_w, disp_h = display_size(video_stream(infos[ranges[0]["source"]]) or {})
    height = int(edl.get("height") or disp_h or 1080)
    width = int(
        edl.get("width")
        or (even(height * disp_w / disp_h) if disp_w and disp_h else 0)
        or 1920
    )
    raw_fps = edl.get("fps") or 30
    fps = int(raw_fps) if type(raw_fps) is int or float(raw_fps).is_integer() else float(raw_fps)
    if preview:
        factor = min(1.0, 720 / height)
        width, height = even(width * factor), even(min(height, 720))

    # --- Snap to word boundaries ---
    if snap_dir is not None:
        edit_dir = pathlib.Path(snap_dir)
        words = {k: load_words(edit_dir, pathlib.Path(p).stem) for k, p in sources.items()}
        for i, r in enumerate(ranges):
            w = words.get(r["source"]) or []
            if not w:
                continue
            s0, e0 = r["start"], r["end"]
            snapped_s, snapped_e = snap_range(s0, e0, w)
            snapped_s = max(0.0, min(snapped_s, durs[r["source"]]))
            snapped_e = min(snapped_e, durs[r["source"]])
            if snapped_e <= snapped_s:
                print(
                    f"    snap[{i}]: {s0:.2f}..{e0:.2f} перевернулся "
                    f"({snapped_s:.2f}..{snapped_e:.2f}) — откат к исходным"
                )
                r["start"], r["end"] = s0, min(e0, durs[r["source"]])
            else:
                r["start"], r["end"] = snapped_s, snapped_e
                if abs(r["start"] - s0) > 1e-3 or abs(r["end"] - e0) > 1e-3:
                    print(f"    snap[{i}]: {s0:.2f}..{e0:.2f} -> {r['start']:.2f}..{r['end']:.2f}")

    # --- Merge adjacent/overlapping ranges of the same source ---
    if merge_flag:
        merged: list[dict] = []
        for r in ranges:
            prev = merged[-1] if merged else None
            if (prev and r["source"] == prev["source"]
                    and r["start"] <= prev["end"] + 0.02
                    and prev["end"] - r["start"] <= 0.9
                    and r["end"] > prev["end"]):
                print(
                    f"    merge: {prev['source']} ..{prev['end']:.2f} + "
                    f"{r['start']:.2f}.. -> один сегмент до {r['end']:.2f}"
                )
                prev["end"] = r["end"]
                if r.get("quote") and prev.get("quote"):
                    prev["quote"] = f"{prev['quote']} {r['quote']}".strip()
                elif r.get("quote") and not prev.get("quote"):
                    prev["quote"] = r["quote"]
            else:
                merged.append(dict(r))
        ranges = merged
    else:
        ranges = [dict(r) for r in ranges]
        for prev, cur in zip(ranges, ranges[1:]):
            if cur["source"] == prev["source"] and -0.9 <= cur["start"] - prev["end"] <= 0.02:
                print(
                    f"    note: {cur['source']} {prev['end']:.2f}->{cur['start']:.2f}: "
                    f"смежные диапазоны остаются двумя сегментами (merge_adjacent=false)"
                )

    total = sum(r["end"] - r["start"] for r in ranges)
    return {
        "edl": edl,
        "sources": sources,
        "infos": infos,
        "durs": durs,
        "ranges": ranges,
        "width": width,
        "height": height,
        "fps": fps,
        "subtitles": subtitles,
        "planned_seconds": total,
        "merge_adjacent": merge_flag,
    }


def _segment_cache_key(
    source_sha256: str,
    start: float,
    end: float,
    width: int,
    height: int,
    fps: int | float,
    crf: str,
    preset: str,
    fade: float,
) -> str:
    payload = json.dumps(
        [source_sha256, round(start, 6), round(end, 6), width, height, fps, crf, preset, fade],
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _encode_segment(
    src_path: str,
    has_audio: bool,
    start: float,
    dur: float,
    width: int,
    height: int,
    fps: int | float,
    crf: str,
    preset: str,
    dest: pathlib.Path,
) -> None:
    fade_in = min(FADE, dur / 4.0)
    fade_out_d = min(FADE, dur / 4.0)
    fade_out_st = max(0.0, dur - fade_out_d)
    inputs = ["-ss", f"{start:.6f}", "-i", src_path]
    if not has_audio:
        inputs += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    run([
        "ffmpeg", "-y", "-v", "error", *inputs,
        "-t", f"{dur:.6f}",
        "-map", "0:v:0", "-map", "0:a:0" if has_audio else "1:a:0",
        "-vf", (
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,"
            f"fps={fps},format=yuv420p,setpts=PTS-STARTPTS"
        ),
        "-af", (
            f"aresample=48000,asetpts=PTS-STARTPTS,apad,atrim=duration={dur:.6f},"
            f"afade=t=in:st=0:d={fade_in:.4f},"
            f"afade=t=out:st={fade_out_st:.4f}:d={fade_out_d:.4f}"
        ),
        "-c:v", "libx264", "-preset", preset, "-crf", crf,
        "-color_range", "tv",
        "-colorspace", "bt709", "-color_trc", "bt709", "-color_primaries", "bt709",
        "-x264-params", "colorprim=bt709:transfer=bt709:colormatrix=bt709",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart",
        str(dest),
    ])


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass

    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("edl", help="edl.json")
    ap.add_argument("-o", "--out", help="выходной файл (.mp4)")
    ap.add_argument("--preview", action="store_true",
                    help="быстрый черновик: 720p, crf 30, preset veryfast")
    ap.add_argument("--snap", metavar="EDIT_DIR",
                    help="притянуть края к границам слов из кеша pack_transcript")
    ap.add_argument("--check", action="store_true",
                    help="только проверить EDL, ничего не рендерить и ничего не писать на диск")
    ap.add_argument("--overwrite", action="store_true",
                    help="заменить уже существующий -o и его .receipt.json")
    ap.add_argument("--cache", action="store_true",
                    help="включить контентно-адресуемый кеш сегментов (<out_dir>/.cache/segments)")
    ap.add_argument("--cache-dir", metavar="DIR",
                    help="явная папка для кеша сегментов (подразумевает --cache)")
    a = ap.parse_args()

    edl_path = pathlib.Path(a.edl).resolve()
    snap_dir = pathlib.Path(a.snap) if a.snap else None

    try:
        prepared = prepare_edl(edl_path, snap_dir=snap_dir, preview=bool(a.preview))
    except EDLValidationError as exc:
        if not exc.problems:
            sys.exit(str(exc))
        return 1

    sources: dict[str, str] = prepared["sources"]
    infos: dict[str, dict] = prepared["infos"]
    ranges: list[dict] = prepared["ranges"]
    width: int = prepared["width"]
    height: int = prepared["height"]
    fps: int | float = prepared["fps"]
    subtitles: str | None = prepared["subtitles"]
    total: float = prepared["planned_seconds"]
    merge_flag: bool = prepared["merge_adjacent"]
    crf, preset = ("30", "veryfast") if a.preview else ("18", "medium")

    if a.check:
        print(f"  холст {width}x{height} @ {fps} fps")
        for i, r in enumerate(ranges):
            q = (" — " + r["quote"][:60]) if r.get("quote") else ""
            print(f"    {i:2d}. {r['source']} {r['start']:7.2f}-{r['end']:7.2f}{q}")
        return 0

    if not a.out:
        ap.error("нужен -o/--out (или --check)")

    try:
        out_path = output_allowed(pathlib.Path(a.out))
    except ValueError as exc:
        sys.exit(str(exc))
    if out_path.suffix.lower() != ".mp4":
        sys.exit("Output must be .mp4 (H.264/AAC)")
    if any(pathlib.Path(p).resolve() == out_path for p in sources.values()):
        sys.exit("Output must not be one of the EDL sources")

    cache_dir: pathlib.Path | None = None
    if a.cache_dir:
        try:
            cache_dir = output_allowed(pathlib.Path(a.cache_dir))
        except ValueError as exc:
            sys.exit(str(exc))
    elif a.cache:
        cache_dir = out_path.parent / ".cache" / "segments"

    receipt_path = out_path.with_suffix(".receipt.json")
    if out_path.exists() or receipt_path.exists():
        if not a.overwrite:
            sys.exit("Output or receipt exists; choose a new version name (or pass --overwrite)")
        print("  ! --overwrite: прежняя приёмка этого файла (review_gate) больше недействительна")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if cache_dir is not None:
        cache_dir.mkdir(parents=True, exist_ok=True)

    source_hashes = {key: sha256(pathlib.Path(path)) for key, path in sources.items()}
    cache_hits = 0
    cache_misses = 0

    with tempfile.TemporaryDirectory(dir=str(out_path.parent)) as td:
        tdir = pathlib.Path(td)
        for i, r in enumerate(ranges):
            dur = r["end"] - r["start"]
            seg = tdir / f"seg_{i:03d}.mp4"
            has_audio = any(
                s.get("codec_type") == "audio" for s in infos[r["source"]].get("streams", [])
            )

            if cache_dir is not None:
                key = _segment_cache_key(
                    source_hashes[r["source"]],
                    r["start"],
                    r["end"],
                    width,
                    height,
                    fps,
                    crf,
                    preset,
                    FADE,
                )
                c_mp4 = cache_dir / f"{key}.mp4"
                c_sha = cache_dir / f"{key}.sha256"
                hit = False
                if c_mp4.is_file() and c_sha.is_file():
                    try:
                        expected_sha = c_sha.read_text(encoding="utf-8").strip().split()[0]
                        actual_sha = sha256(c_mp4)
                        if expected_sha and actual_sha == expected_sha:
                            shutil.copy2(c_mp4, seg)
                            hit = True
                    except OSError:
                        hit = False

                if hit:
                    cache_hits += 1
                    print(
                        f"    seg {i:2d}: {r['source']} "
                        f"{r['start']:.2f}-{r['end']:.2f} ({dur:.2f}s) [cache hit]"
                    )
                else:
                    cache_misses += 1
                    fd_mp4, tmp_mp4_s = tempfile.mkstemp(
                        prefix=f".seg_{key[:12]}_", suffix=".mp4", dir=str(cache_dir)
                    )
                    os.close(fd_mp4)
                    tmp_mp4 = pathlib.Path(tmp_mp4_s)
                    fd_sha, tmp_sha_s = tempfile.mkstemp(
                        prefix=f".seg_{key[:12]}_", suffix=".sha256", dir=str(cache_dir)
                    )
                    os.close(fd_sha)
                    tmp_sha = pathlib.Path(tmp_sha_s)
                    try:
                        _encode_segment(
                            sources[r["source"]],
                            has_audio,
                            r["start"],
                            dur,
                            width,
                            height,
                            fps,
                            crf,
                            preset,
                            tmp_mp4,
                        )
                        seg_digest = sha256(tmp_mp4)
                        tmp_sha.write_text(f"{seg_digest}\n", encoding="utf-8")
                        os.replace(tmp_mp4, c_mp4)
                        os.replace(tmp_sha, c_sha)
                    finally:
                        for leftover in (tmp_mp4, tmp_sha):
                            if leftover.exists():
                                try:
                                    leftover.unlink()
                                except OSError:
                                    pass
                    shutil.copy2(c_mp4, seg)
                    print(
                        f"    seg {i:2d}: {r['source']} "
                        f"{r['start']:.2f}-{r['end']:.2f} ({dur:.2f}s) [cache miss]"
                    )
            else:
                _encode_segment(
                    sources[r["source"]],
                    has_audio,
                    r["start"],
                    dur,
                    width,
                    height,
                    fps,
                    crf,
                    preset,
                    seg,
                )
                print(f"    seg {i:2d}: {r['source']} {r['start']:.2f}-{r['end']:.2f} ({dur:.2f}s)")

        # 2) Lossless concat of identically encoded segments
        lst = tdir / "concat.txt"
        lst.write_text(
            "".join(f"file 'seg_{i:03d}.mp4'\n" for i in range(len(ranges))),
            encoding="utf-8",
        )
        body = tdir / "body.mp4"
        run([
            "ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
            "-i", str(lst), "-c", "copy", "-movflags", "+faststart", str(body),
        ])

        # 3) Subtitles burned LAST
        if subtitles:
            run([
                "ffmpeg", "-y", "-v", "error", "-i", str(body),
                "-vf", f"{sub_filter(subtitles)},format=yuv420p",
                "-c:v", "libx264", "-preset", preset, "-crf", crf,
                "-color_range", "tv",
                "-colorspace", "bt709", "-color_trc", "bt709", "-color_primaries", "bt709",
                "-x264-params", "colorprim=bt709:transfer=bt709:colormatrix=bt709",
                "-c:a", "copy", "-movflags", "+faststart", str(out_path),
            ])
        else:
            body.replace(out_path)

    # --- Verify output duration and full decode ---
    got = duration_of(str(out_path))
    drift = got - total
    print(f"\n  {out_path}  план {total:.2f}s, вышло {got:.2f}s (дрейф {drift:+.2f}s)")
    if abs(drift) > DRIFT_LIMIT:
        print(f"  ✗ дрейф больше {DRIFT_LIMIT}s — рендер съел или добавил материал, разберись")
        return 1
    run(["ffmpeg", "-v", "error", "-xerror", "-i", str(out_path), "-f", "null", "-"])

    receipt = {
        "schema_version": 1,
        "output": str(out_path),
        "sha256": sha256(out_path),
        "edl_sha256": sha256(edl_path),
        "planned_seconds": total,
        "actual_seconds": got,
        "dimensions": [width, height],
        "fps": fps,
        "segments": len(ranges),
        "merge_adjacent": merge_flag,
        "snap": bool(a.snap),
        "preview": bool(a.preview),
        "cache_enabled": cache_dir is not None,
        "cache_hits": cache_hits,
        "cache_misses": cache_misses,
        "sources": {
            key: {"path": path, "sha256": source_hashes[key]}
            for key, path in sources.items()
        },
        "technical_render": "pass",
        "full_av_review": "pending",
        "published": False,
    }
    receipt_path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  квитанция: {receipt_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
