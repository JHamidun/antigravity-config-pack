"""Explicit-window local audio DSP; no voices, providers, network or publication."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from typing import Any

import numpy as np

RATE = 48000
CHANNELS = 2
MAX_JSON = 1024 * 1024


def require(condition: bool, code: str) -> None:
    if not condition:
        raise ValueError(code)


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def finite(value: Any, minimum: float = 0.0) -> float:
    require(type(value) in (int, float) and math.isfinite(value) and minimum <= value <= 1e8,
            "INVALID_FINITE_NUMBER")
    return float(value)


def strict_json(path: Path) -> dict[str, Any]:
    require(path.stat().st_size <= MAX_JSON, "SPEC_TOO_LARGE")
    def pairs(rows):
        result = {}
        for key, value in rows:
            require(key not in result, "DUPLICATE_JSON_KEY")
            result[key] = value
        return result
    data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=pairs,
                      parse_constant=lambda _: require(False, "NONFINITE_JSON"))
    require(isinstance(data, dict), "SPEC_OBJECT_REQUIRED")
    return data


def input_path(value: Any, expected: Any) -> Path:
    require(isinstance(value, str) and Path(value).is_absolute(), "ABSOLUTE_LOCAL_INPUT_REQUIRED")
    require(not value.startswith(("\\\\", "//")) and "://" not in value, "NETWORK_INPUT_DENIED")
    path = Path(value).resolve(strict=True)
    require(path.is_file() and path.suffix.lower() in {".mp4", ".mov", ".mkv", ".webm", ".wav", ".flac", ".aac", ".mp3", ".m4a", ".ogg"},
            "SUPPORTED_MEDIA_FILE_REQUIRED")
    require(isinstance(expected, str) and len(expected) == 64 and sha(path) == expected,
            "SOURCE_SHA_MISMATCH")
    return path


def run(argv: list[str]) -> bytes:
    completed = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               timeout=300, check=False)
    require(completed.returncode == 0, "FFMPEG_OR_FFPROBE_FAILED")
    return completed.stdout


def pcm(path: Path) -> np.ndarray:
    raw = run(["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-protocol_whitelist", "file,pipe", "-i", str(path),
               "-map", "0:a:0", "-ar", str(RATE), "-ac", str(CHANNELS),
               "-f", "f32le", "pipe:1"])
    require(raw and len(raw) % (CHANNELS * 4) == 0, "INVALID_PCM_LENGTH")
    result = np.frombuffer(raw, dtype="<f4").reshape(-1, CHANNELS).copy()
    require(bool(np.isfinite(result).all()), "NONFINITE_AUDIO")
    return result


def bounds(start: Any, end: Any, frames: int) -> tuple[int, int]:
    a, b = round(finite(start) * RATE), round(finite(end) * RATE)
    require(0 <= a < b <= frames, "WINDOW_OUT_OF_RANGE")
    return a, b


def blend_window(base: np.ndarray, replacement: np.ndarray, start: int, end: int,
                 fade_frames: int) -> np.ndarray:
    require(base.ndim == replacement.ndim == 2 and base.shape[1] == replacement.shape[1] == CHANNELS,
            "STEREO_PCM_REQUIRED")
    require(0 <= start < end <= len(base) and len(replacement) == end - start, "EXACT_REPLACEMENT_LENGTH_REQUIRED")
    require(type(fade_frames) is int and 0 <= fade_frames <= (end - start) // 2, "INVALID_FADE")
    require(bool(np.isfinite(base).all() and np.isfinite(replacement).all()), "NONFINITE_AUDIO")
    weight = np.ones((end - start, 1), dtype=np.float32)
    if fade_frames:
        # Internal fades leave the source boundary sample unchanged.
        ramp = np.linspace(0, 1, fade_frames, dtype=np.float32)
        weight[:fade_frames, 0] = ramp
        weight[-fade_frames:, 0] = ramp[::-1]
    out = base.copy()
    out[start:end] = base[start:end] * (1 - weight) + replacement * weight
    return out


def verify_scope(before: np.ndarray, after: np.ndarray,
                 windows: list[tuple[int, int]]) -> dict[str, Any]:
    require(before.shape == after.shape and bool(np.isfinite(after).all()), "PCM_SHAPE_OR_VALUES_CHANGED")
    mask = np.zeros(len(before), dtype=bool)
    previous = -1
    for a, b in windows:
        require(type(a) is int and type(b) is int and 0 <= a < b <= len(before) and a >= previous,
                "OVERLAPPING_OR_UNSORTED_WINDOWS")
        mask[a:b] = True
        previous = b
        require(not np.array_equal(before[a:b], after[a:b]), "PATCH_DID_NOT_CHANGE_WINDOW")
    require(bool(mask.any()), "EMPTY_REPAIR_SCOPE")
    require(np.array_equal(before[~mask], after[~mask]), "PCM_OUTSIDE_APPROVED_WINDOWS_CHANGED")
    return {"outside_windows_exact_before_encoding": True,
            "outside_pcm_sha256": hashlib.sha256(before[~mask].tobytes()).hexdigest(),
            "approved_windows_samples": windows, "samples": len(before), "sample_rate": RATE,
            "channels": CHANNELS,
            "limit": "Exact decoded float PCM before encoding only; lossy AAC can change decoded samples globally."}


def duck_envelope(frames: int, windows: list[tuple[int, int]], gain_db: float,
                  attack_frames: int, release_frames: int) -> np.ndarray:
    require(type(frames) is int and frames > 0 and type(gain_db) in (int, float)
            and math.isfinite(gain_db) and -60 <= gain_db < 0, "INVALID_DUCK_GAIN_OR_LENGTH")
    require(type(attack_frames) is int and type(release_frames) is int
            and attack_frames >= 0 and release_frames >= 0, "INVALID_DUCK_RAMPS")
    low = 10 ** (gain_db / 20)
    env = np.ones(frames, dtype=np.float32)
    require(bool(windows), "EMPTY_DIALOGUE_WINDOWS")
    for a, b in windows:
        require(type(a) is int and type(b) is int and 0 <= a < b <= frames, "WINDOW_OUT_OF_RANGE")
        left, right = max(0, a - attack_frames), min(frames, b + release_frames)
        env[a:b] = np.minimum(env[a:b], low)
        if a > left:
            ramp = np.linspace(1, low, a - left, endpoint=False, dtype=np.float32)
            env[left:a] = np.minimum(env[left:a], ramp)
        if right > b:
            ramp = np.linspace(low, 1, right - b, endpoint=False, dtype=np.float32)
            env[b:right] = np.minimum(env[b:right], ramp)
    return env


def crossfade_tile(donor: np.ndarray, target_frames: int, fade_frames: int) -> np.ndarray:
    require(donor.ndim == 2 and donor.shape[1] == CHANNELS and bool(np.isfinite(donor).all()),
            "STEREO_FINITE_DONOR_REQUIRED")
    require(type(target_frames) is int and target_frames > 0 and type(fade_frames) is int
            and 0 < fade_frames < len(donor) // 2, "DONOR_TOO_SHORT_OR_BAD_FADE")
    chunks = [donor.copy()]
    total = len(donor)
    ramp = np.linspace(0, 1, fade_frames, dtype=np.float32)[:, None]
    while total < target_frames:
        chunks[-1][-fade_frames:] = chunks[-1][-fade_frames:] * (1 - ramp) + donor[:fade_frames] * ramp
        chunks.append(donor[fade_frames:].copy())
        total += len(donor) - fade_frames
    return np.concatenate(chunks, axis=0)[:target_frames].copy()


def correlation(a: np.ndarray, b: np.ndarray) -> float:
    require(a.shape == b.shape and a.size > 1 and bool(np.isfinite(a).all() and np.isfinite(b).all()),
            "CORRELATION_SHAPE_OR_VALUES_INVALID")
    x, y = a.astype(np.float64).ravel(), b.astype(np.float64).ravel()
    x -= x.mean(); y -= y.mean()
    denom = math.sqrt(float(x @ x) * float(y @ y))
    require(denom > 1e-20, "SILENT_OR_CONSTANT_BED_UNMEASURABLE")
    return float((x @ y) / denom)


def packets(path: Path) -> list[dict[str, Any]]:
    return json.loads(run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_packets",
                           "-show_data_hash", "sha256", "-show_entries",
                           "packet=pts,dts,duration,size,flags,data_hash", "-of", "json", str(path)]))["packets"]


def write_wav(path: Path, data: np.ndarray) -> None:
    require(not path.exists() and bool(np.isfinite(data).all()), "OUTPUT_EXISTS_OR_NONFINITE_PCM")
    require(float(np.max(np.abs(data))) < 1, "CLIPPING_REQUIRES_EXPLICIT_REMIX")
    with tempfile.TemporaryDirectory(prefix="codex-audio-pcm-") as directory:
        raw = Path(directory) / "audio.f32"
        raw.write_bytes(data.astype("<f4").tobytes())
        run(["ffmpeg", "-nostdin", "-n", "-v", "error", "-f", "f32le", "-ar", str(RATE),
             "-ac", str(CHANNELS), "-i", str(raw), "-c:a", "pcm_f32le", str(path)])
    require(np.array_equal(pcm(path), data.astype("<f4")), "FLOAT_WAV_READBACK_DIFFERENT")


def output_root(value: str, inputs: list[Path]) -> Path:
    raw = Path(value)
    require(raw.is_absolute() and not value.startswith(("\\\\", "//")), "ABSOLUTE_LOCAL_OUTPUT_REQUIRED")
    require(not raw.exists(), "OUTPUT_ROOT_ALREADY_EXISTS")
    # Check every existing ancestor to avoid symlink/junction redirection.
    for ancestor in raw.parents:
        require(not ancestor.is_symlink() and not getattr(ancestor, "is_junction", lambda: False)(),
                "REPARSE_OUTPUT_DENIED")
    root = raw.resolve()
    skill_root = Path(__file__).resolve().parents[1]
    protected = [Path.home() / n for n in (".claude", ".agents", ".brain", ".agent-memory/")]
    protected += [Path.home() / ".codex" / n for n in ("skills", "plugins")]
    require(not any(root.is_relative_to(p.resolve()) for p in protected), "PROTECTED_CONFIGURATION_OUTPUT_DENIED")
    require(not root.is_relative_to(skill_root) and all(not root.is_relative_to(p.parent) and not p.is_relative_to(root) for p in inputs),
            "OUTPUT_OVERLAPS_INPUT_OR_SKILL")
    root.mkdir(parents=True, exist_ok=False)
    return root


def execute(command: str, spec: dict[str, Any], output: str) -> dict[str, Any]:
    allowed = {
        "patch": {"source", "source_sha256", "windows", "video_sha256"},
        "duck-score": {"source", "source_sha256", "score", "score_sha256", "windows", "duck_db", "attack_seconds", "release_seconds"},
        "loop-bed": {"source", "source_sha256", "start", "end", "target_seconds", "fade_seconds"},
    }
    require(command in allowed and not (set(spec) - allowed[command]), "UNKNOWN_SPEC_FIELD")
    source = input_path(spec.get("source"), spec.get("source_sha256"))
    base = pcm(source)
    inputs = [source]
    declared_hashes = {source: spec["source_sha256"]}
    scope: dict[str, Any] = {}
    replacements = []
    if command == "patch":
        rows = spec.get("windows")
        require(isinstance(rows, list) and rows and all(isinstance(r, dict) for r in rows), "PATCH_WINDOWS_REQUIRED")
        windows = []
        result = base.copy()
        previous = -1
        for row in rows:
            require(set(row) <= {"start", "end", "replacement", "replacement_sha256", "fade_seconds"}, "UNKNOWN_WINDOW_FIELD")
            a, b = bounds(row.get("start"), row.get("end"), len(base))
            require(a >= previous, "OVERLAPPING_OR_UNSORTED_WINDOWS")
            previous = b
            path = input_path(row.get("replacement"), row.get("replacement_sha256"))
            require(path != source, "SOURCE_CANNOT_BE_ITS_OWN_REPLACEMENT")
            inputs.append(path)
            declared_hashes[path] = row["replacement_sha256"]
            replacement = pcm(path)
            fade = round(finite(row.get("fade_seconds", .04)) * RATE)
            result = blend_window(result, replacement, a, b, fade)
            windows.append((a, b))
            replacements.append({"name": path.name, "sha256": sha(path), "window_samples": [a, b]})
        scope = verify_scope(base, result, windows)
    elif command == "duck-score":
        score_path = input_path(spec.get("score"), spec.get("score_sha256"))
        require(score_path != source, "DRY_DIALOGUE_AND_SCORE_MUST_BE_SEPARATE")
        inputs.append(score_path)
        declared_hashes[score_path] = spec["score_sha256"]
        score = pcm(score_path)
        require(score.shape == base.shape, "EXACT_SCORE_LENGTH_REQUIRED")
        rows = spec.get("windows")
        require(isinstance(rows, list) and rows and all(isinstance(r, dict) and set(r) == {"start", "end"} for r in rows), "DIALOGUE_WINDOWS_REQUIRED")
        windows = [bounds(r["start"], r["end"], len(base)) for r in rows]
        env = duck_envelope(len(base), windows, spec.get("duck_db", -15),
                            round(finite(spec.get("attack_seconds", .15)) * RATE),
                            round(finite(spec.get("release_seconds", .30)) * RATE))
        score_out = score * env[:, None]
        result = base + score_out
        scope = {"dry_dialogue_gain_db": 0, "dry_dialogue_cut_or_stretch": False,
                 "dry_pcm_sha256": hashlib.sha256(base.tobytes()).hexdigest(),
                 "score_windows_samples": windows, "duck_db": spec.get("duck_db", -15)}
    else:
        a, b = bounds(spec.get("start"), spec.get("end"), len(base))
        result = crossfade_tile(base[a:b], round(finite(spec.get("target_seconds")) * RATE),
                                round(finite(spec.get("fade_seconds", .08)) * RATE))
        scope = {"donor_samples": [a, b], "review": "Caller must listen for breath, dialogue, bumps and repetitions before using the bed."}
    # Every source is rehashed before and after rendering.
    require(all(sha(p) == h for p, h in declared_hashes.items()), "SOURCE_CHANGED_DURING_DSP")
    source_hashes = declared_hashes
    before_packets = packets(source) if command == "patch" else []
    if "video_sha256" in spec:
        require(spec["video_sha256"] == spec["source_sha256"], "VIDEO_BINDING_MISMATCH")
    root = output_root(output, inputs)
    write_wav(root / "audio.wav", result)
    if command == "duck-score":
        write_wav(root / "ducked-score.wav", score_out)
    artifact = root / "audio.wav"
    if command == "patch" and before_packets:
        artifact = root / "repaired.mp4"
        run(["ffmpeg", "-nostdin", "-n", "-v", "error", "-i", str(source), "-i", str(root / "audio.wav"),
             "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
             "-ar", str(RATE), "-movflags", "+faststart", str(artifact)])
        require(packets(artifact) == before_packets, "VIDEO_PACKET_OR_TIMING_CHANGED")
        run(["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", str(artifact), "-f", "null", "-"])
        scope.update(video_packets_identical=True, video_packets=len(before_packets), audio_encoded_once="aac")
    require(all(sha(p) == h for p, h in source_hashes.items()), "SOURCE_CHANGED_DURING_RENDER")
    receipt = {"schema": "codex-audio-repair/v1", "operation": command,
               "sources": [{"name": p.name, "sha256": h} for p, h in source_hashes.items()],
               "replacements": replacements, "sample_rate": RATE, "channels": CHANNELS,
               "samples": len(result), "artifact": artifact.name, "sha256": sha(artifact),
               "script_sha256": sha(Path(__file__)), "scope": scope, "global_normalization": False,
               "tempo_or_pitch_change": False, "technical_decode": "PASS",
               "full_AV_review": "PENDING_NEW_FINAL_SHA", "owner_approval": "UNKNOWN", "published": False}
    (root / "receipt.json").write_text(json.dumps(receipt, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return receipt


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("patch", "duck-score", "loop-bed", "correlate-bed"))
    parser.add_argument("--spec", type=Path, required=True)
    parser.add_argument("--output-root")
    args = parser.parse_args()
    try:
        spec = strict_json(args.spec)
        if args.command == "correlate-bed":
            require(set(spec) <= {"source", "source_sha256", "candidate", "candidate_sha256", "threshold"}, "UNKNOWN_SPEC_FIELD")
            a = input_path(spec.get("source"), spec.get("source_sha256"))
            b = input_path(spec.get("candidate"), spec.get("candidate_sha256"))
            threshold = finite(spec.get("threshold", .95))
            require(0 < threshold <= 1, "INVALID_CORRELATION_THRESHOLD")
            value = correlation(pcm(a), pcm(b))
            result = {"operation": args.command, "correlation": value, "duplicate_rejected": value >= threshold,
                      "meaning": "Waveform repetition diagnostic, not perceptual or source-rights approval."}
            print(json.dumps(result))
            return 1 if result["duplicate_rejected"] else 0
        require(bool(args.output_root), "OUTPUT_ROOT_REQUIRED")
        print(json.dumps(execute(args.command, spec, args.output_root), ensure_ascii=True))
        return 0
    except (OSError, ValueError, TypeError, KeyError, OverflowError, subprocess.TimeoutExpired) as error:
        code = str(error) if isinstance(error, ValueError) and re.fullmatch(r"[A-Z_]+", str(error)) else "INVALID_INPUT_OR_LOCAL_RENDER_FAILED"
        print(json.dumps({"status": "ERROR", "error": code}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
