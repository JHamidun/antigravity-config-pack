#!/usr/bin/env python3
"""Wrapper for rea-video in Antigravity:
1. Accepts a local video path OR a video URL (Reels, TikTok, YouTube Shorts, VK, etc. — downloads via yt-dlp).
2. Runs `rea-video decompose` into ./video-jobs/rea-video/<slug> (keeping Disk C: clean).
3. Runs `rea-video review` to prepare `review_tasks.json` and `review_answers.json` for visual agent inspection.
4. Prints `rea-video summary` and key artifact paths.
"""
from __future__ import annotations

import argparse
import datetime
import re
import shutil
import subprocess
import sys
from pathlib import Path


def _slugify(val: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9_-]+", "-", val).strip("-").lower()
    return s[:48] or "video"


def _download_url(url: str, dest_dir: Path) -> Path:
    dest_dir.mkdir(parents=True, exist_ok=True)
    out_tmpl = str(dest_dir / "source.%(ext)s")
    cmd = [
        "yt-dlp",
        "--no-playlist",
        "-f",
        "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b",
        "--merge-output-format",
        "mp4",
        "-o",
        out_tmpl,
        url,
    ]
    print(f"[rea_run] Downloading URL via yt-dlp: {url}", file=sys.stderr)
    subprocess.run(cmd, check=True)
    mp4s = sorted(dest_dir.glob("source.*"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not mp4s:
        raise FileNotFoundError(f"yt-dlp did not produce a file in {dest_dir}")
    return mp4s[0]


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")

    ap = argparse.ArgumentParser(description="Run rea-video decompose + review preparation on a video file or URL.")
    ap.add_argument("target", help="Local video file path or URL (Reels/TikTok/Shorts/YouTube)")
    ap.add_argument("-o", "--out", help="Output directory (default: ./video-jobs/rea-video/<date>-<slug>)")
    ap.add_argument("--vlm", action="store_true", help="Enable VLM analysis (auto-uses GEMINI_API_KEY / OPENAI_API_KEY)")
    ap.add_argument("--no-stems", action="store_true", help="Skip UVR MDX-Net stem separation")
    ap.add_argument("--no-ocr", action="store_true", help="Skip RapidOCR subtitle/overlay text extraction")
    ap.add_argument("--no-packaging", action="store_true", help="Skip packaging layer analysis")
    ap.add_argument("--ocr-lang", choices=["zh", "ja"], help="OCR language (zh covers Chinese+English, ja for Japanese)")
    ap.add_argument("--lang", choices=["en", "zh"], default="en", help="Report language (default: en)")
    ap.add_argument("--workers", type=int, default=4, help="Parallel VLM/analysis workers")
    args = ap.parse_args()

    is_url = bool(re.match(r"^https?://", args.target, re.I))
    today = datetime.date.today().strftime("%Y-%m-%d")
    slug = _slugify(args.target.split("/")[-1].split("?")[0] if is_url else Path(args.target).stem)
    out_dir = Path(args.out) if args.out else Path(f"./video-jobs/rea-video/{today}-{slug}")
    out_dir.mkdir(parents=True, exist_ok=True)

    video_path = _download_url(args.target, out_dir) if is_url else Path(args.target).resolve()
    if not video_path.is_file():
        print(f"Error: video file not found: {video_path}", file=sys.stderr)
        return 1

    from rea_video.cli import main as rea_main

    dec_argv = ["decompose", str(video_path), "-o", str(out_dir), "--lang", args.lang, "--workers", str(args.workers)]
    if args.vlm:
        dec_argv.append("--vlm")
    if args.no_stems:
        dec_argv.append("--no-stems")
    if args.no_ocr:
        dec_argv.append("--no-ocr")
    if args.no_packaging:
        dec_argv.append("--no-packaging")
    if args.ocr_lang:
        dec_argv.extend(["--ocr-lang", args.ocr_lang])

    rc = rea_main(dec_argv)
    if rc != 0:
        return rc

    # Generate review_tasks.json and review_answers.json for agent visual inspection
    rea_main(["review", str(out_dir)])
    print("\n=== REA-VIDEO SUMMARY ===")
    rea_main(["summary", str(out_dir / "breakdown.json")])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
