#!/usr/bin/env python3
"""video_remake.py - Zero-Prompt Video Remake (analogue of @VeoSeeBot Remake / Higgsfield Genjutsu).

Five stages:
  1. intake + shot segmentation  (yt-dlp, ffmpeg normalisation, adaptive OpenCV cut detector,
                                  original_audio.m4a)
  2. character detection + identity clustering (Haar faces + HOG persons + colour-contour
                                  fallback for stylised characters -> char_1..N,
                                  characters.json, characters_sheet.png, optional Gemini labels)
  3. zero-prompt surgical keyframe swap (auto-synthesised edit instruction, cloud image model
                                  or deterministic local seamless-clone preview)
  4. motion-preserving synthesis  (--engine auto|seedance|veo|comfy|ffmpeg-preview)
  5. original audio re-mux + ffprobe QA

Usage:
  python video_remake.py detect   --video <path|url> [--out-dir DIR] [--max-shots 8] [--vlm]
                                  [--vlm-model gemini-3.8-flash|gemini-4-carbon|fast|precise]
  python video_remake.py remake   --video <path|url> --swap char_1=hero.jpg [--swap char_2=...]
                                  [--bg-swap bg.jpg] [--object-swap char_3=thing.png]
                                  [--engine auto|seedance|veo|comfy|ffmpeg-preview]
                                  [--image-model gemini-3.1-flash-image-preview|gpt-image-2.5-sunburst]
                                  [--out out.mp4] [--work-dir DIR] [--dry-run] [--yes] [--vlm]
  python video_remake.py selftest [--keep]
  python video_remake.py doctor   [--online]

There is deliberately NO argument for a text prompt: the edit instruction is synthesised
from the footage itself (zero-prompt UX).

Trust boundaries: --video URLs pass validate_video_url (public http(s) only, SSRF guard) before
yt-dlp; every VLM answer is validated before it may reach a paid model; provider/SDK failures
become per-keyframe / per-shot fallbacks. Exit codes: 0 ok, 1 input/render error, 2 engine
unavailable, 3 internal error - stdout is JSON in every case.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import ipaddress
import json
import math
import os
import re
import shlex
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import uuid
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

import numpy as np

try:
    import cv2
except ImportError:  # pragma: no cover - environment problem, not a code path
    print("opencv-python is required: pip install opencv-python numpy", file=sys.stderr)
    raise

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001 - not a TextIOWrapper (pytest capture etc.)
        pass

VERSION = "1.1.0"
SCRIPT_PATH = Path(__file__).resolve()
SKILL_DIR = SCRIPT_PATH.parent.parent
SKILLS_ROOT = SKILL_DIR.parent

# VLM chain (slot labels + surgical/motion prompt refinement). Resolved with the free models.get,
# first model that exists on the key wins. gemini-3.1-flash-preview -> 404 on the owner's key
# (10.11.2026) and is no longer in the chain; it still works as an explicit --vlm-model (falls through).
VLM_FAST_MODEL = "gemini-3.8-flash"        # fast multimodal - default
VLM_PRECISE_MODEL = "gemini-4-carbon"      # high-precision multimodal reasoning, 1M context
VLM_LEGACY_MODELS = ("gemini-3-flash-preview", "gemini-flash-latest")
VLM_MODEL_CHAIN = (VLM_FAST_MODEL, VLM_PRECISE_MODEL, *VLM_LEGACY_MODELS)
VLM_ALIASES = {"fast": VLM_FAST_MODEL, "precise": VLM_PRECISE_MODEL, "carbon": VLM_PRECISE_MODEL}
DEFAULT_VLM_MODEL = VLM_FAST_MODEL
VLM_FALLBACK_MODELS = VLM_MODEL_CHAIN      # kept for callers of the 1.0 name
DOCTOR_EXTRA_MODELS = ("gemini-4-argon", "gemini-3.1-flash-preview")   # reported by doctor --online only
VLM_CATEGORIES = ("person", "animal", "cartoon", "object")
IMAGE_MODELS = ("gemini-3.1-flash-image-preview", "gpt-image-2.5-sunburst")
DEFAULT_IMAGE_MODEL = IMAGE_MODELS[0]
# keyframe canvases: the source frame is padded to the closest supported ratio and the result is
# cropped back, so a 9:16 / 4:5 frame is never re-framed by a centre cover-crop
GEMINI_IMAGE_ASPECTS = ("9:16", "2:3", "3:4", "4:5", "1:1", "5:4", "4:3", "3:2", "16:9", "21:9")
OPENAI_IMAGE_SIZES = ((1024, 1536), (1024, 1024), (1536, 1024))
VEO_FAST_MODEL = "veo-3.1-fast-generate-preview"
VEO_FULL_MODEL = "veo-3.1-generate-preview"
VEO_DURATIONS = (4, 6, 8)
ENGINES = ("auto", "seedance", "veo", "comfy", "ffmpeg-preview")
CLOUD_ENGINES = ("seedance", "veo")
ENGINE_MAX_SECONDS = {"seedance": 30.0, "veo": 8.0, "comfy": (81 - 1) / 16.0}

CREDENTIALS_FILE = Path(os.environ.get(
    "VIDEO_REMAKE_CREDENTIALS", str(Path.home() / ".claude" / ".credentials.master.env")))
RUNWAY_CLIENT_PATH = Path(os.environ.get(
    "VIDEO_REMAKE_RUNWAY_CLIENT", str(SKILLS_ROOT / "video-generation" / "scripts" / "runway_client.py")))
COMFY_URL = os.environ.get("COMFY_URL", "http://127.0.0.1:8188").rstrip("/")
COMFY_DIR = Path(os.environ.get("COMFY_DIR", r"~/ComfyUI"))
WAN_VACE_UNETS = ("wan2.1_vace_14B_fp16.safetensors", "wan2.1_vace_1.3B_fp16.safetensors")
WAN_TEXT_ENCODER = "umt5_xxl_fp8_e4m3fn_scaled.safetensors"
WAN_VAE = "wan_2.1_vae.safetensors"
WAN_FPS = 16
WAN_MAX_FRAMES = 81
WAN_LONG_SIDE = 832

SEEDANCE_CREDITS_PER_SEC = {"480p": 20, "720p": 30, "1080p": 68}  # config/models.md, 09.09.2026
NEGATIVE_PROMPT = ("subtitles, captions, watermark, on-screen text, logo, extra people, extra limbs, "
                   "deformed face, identity drift, flicker, morphing, warped background, jump cut")

SLOT_COLORS = [(0, 200, 255), (255, 120, 0), (80, 220, 80), (220, 60, 220), (0, 90, 255),
               (255, 220, 0), (160, 100, 255), (0, 255, 170), (180, 180, 180), (60, 60, 230)]  # BGR
MIME_BY_EXT = {".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp", ".gif": "image/gif"}


class RemakeError(RuntimeError):
    """Expected, user-facing failure: bad input, missing binary, provider error."""


class EngineUnavailable(RemakeError):
    """Engine pre-flight failed: no key/token, model 404, server down, models missing."""


def log(msg: str) -> None:
    print(f"[video-remake] {msg}", file=sys.stderr, flush=True)


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


# ============================================================== image bytes (magic first)
def _detect_image_ext(data: bytes) -> str:
    """Real image format by magic bytes: '.jpg' | '.png' | '.webp' | '.gif'.

    The requested filename is never trusted - JPEG bytes must never land in a .png file.
    """
    if not data or len(data) < 12:
        raise ValueError("empty or truncated image data")
    if data[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    raise ValueError(f"unknown image format, magic={data[:12]!r}")


def image_mime(data: bytes) -> str:
    return MIME_BY_EXT[_detect_image_ext(data)]


def save_image_bytes(data: bytes, path: Path | str) -> Path:
    """Write image bytes; the extension is ALWAYS taken from the magic bytes."""
    ext = _detect_image_ext(data)
    path = Path(path)
    real = path.with_suffix(ext)
    if real.suffix.lower() != path.suffix.lower():
        log(f"magic bytes say {ext}: {path.name} -> {real.name}")
    real.parent.mkdir(parents=True, exist_ok=True)
    real.write_bytes(data)
    return real


def encode_image(img: np.ndarray, ext: str = ".jpg", quality: int = 92) -> bytes:
    params = [cv2.IMWRITE_JPEG_QUALITY, int(quality)] if ext == ".jpg" else []
    ok, buf = cv2.imencode(ext, img, params)
    if not ok:
        raise RemakeError(f"cv2.imencode failed for {ext}")
    return buf.tobytes()


def imwrite(path: Path | str, img: np.ndarray, quality: int = 92) -> Path:
    """Unicode-safe write (cv2.imwrite breaks on Cyrillic paths on Windows)."""
    ext = Path(path).suffix.lower()
    ext = ".jpg" if ext in (".jpg", ".jpeg") else (ext if ext in (".png", ".webp") else ".png")
    return save_image_bytes(encode_image(img, ext, quality), path)


def imread(path: Path | str, unchanged: bool = False) -> np.ndarray:
    """Unicode-safe read; decodes by content, never by extension."""
    data = np.fromfile(str(path), dtype=np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_UNCHANGED if unchanged else cv2.IMREAD_COLOR)
    if img is None:
        raise RemakeError(f"cannot decode image: {path}")
    if img.dtype != np.uint8:
        img = (img / 257.0).clip(0, 255).astype(np.uint8)
    if img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    return img


# ============================================================== processes / ffprobe
def _bin(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise RemakeError(f"'{name}' not found in PATH (Windows: winget install Gyan.FFmpeg)")
    return path


def _run(cmd: list[Any], *, timeout: float | None = 900,
         input_bytes: bytes | None = None) -> subprocess.CompletedProcess:
    cmd = [str(c) for c in cmd]
    try:
        cp = subprocess.run(cmd, input=input_bytes, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, timeout=timeout)
    except FileNotFoundError as exc:
        raise RemakeError(f"binary not found: {cmd[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise RemakeError(f"{Path(cmd[0]).name} timed out after {timeout}s") from exc
    if cp.returncode != 0:
        tail = cp.stderr.decode("utf-8", "replace").strip()[-1500:]
        raise RemakeError(f"{Path(cmd[0]).name} failed (exit {cp.returncode}): {tail}")
    return cp


def ffprobe_json(path: Path | str) -> dict:
    cp = _run([_bin("ffprobe"), "-v", "error", "-show_streams", "-show_format", "-of", "json",
               str(path)], timeout=120)
    return json.loads(cp.stdout.decode("utf-8", "replace") or "{}")


def _rate(value: str | None) -> float:
    try:
        num, _, den = str(value or "0/1").partition("/")
        den_f = float(den or 1)
        return float(num) / den_f if den_f else 0.0
    except ValueError:
        return 0.0


def _rotation(stream: dict) -> int:
    rot = 0
    tags = stream.get("tags") or {}
    for raw in [tags.get("rotate")] + [sd.get("rotation") for sd in stream.get("side_data_list") or []]:
        if raw is not None:
            try:
                rot = int(float(raw))
            except (TypeError, ValueError):
                pass
    return abs(rot) % 360


def _num(value: Any, kind: type = int) -> Any:
    """ffprobe numbers arrive as strings and sometimes as 'N/A' - never crash on them."""
    try:
        return kind(float(value)) if kind is int else kind(value)
    except (TypeError, ValueError):
        return kind(0)


def _sar(stream: dict) -> tuple[float, str | None]:
    raw = stream.get("sample_aspect_ratio")
    num, _, den = str(raw or "").partition(":")
    try:
        n, d = float(num), float(den)
    except ValueError:
        return 1.0, raw
    return (n / d if n > 0 and d > 0 else 1.0), raw


def media_info(path: Path | str) -> dict:
    j = ffprobe_json(path)
    streams = j.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"
              and not (s.get("disposition") or {}).get("attached_pic")), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fmt = j.get("format") or {}
    dur = _num(fmt.get("duration"), float) or _num((v or {}).get("duration"), float)
    info: dict[str, Any] = {"path": str(path), "duration": round(dur, 3),
                            "has_video": v is not None, "has_audio": a is not None}
    if v:
        w, h = _num(v.get("width")), _num(v.get("height"))
        rot = _rotation(v)
        if rot in (90, 270):
            w, h = h, w
        fps = _rate(v.get("avg_frame_rate")) or _rate(v.get("r_frame_rate"))
        sar, sar_raw = _sar(v)
        info.update(width=w, height=h, fps=round(fps, 4),
                    fps_rational=v.get("avg_frame_rate") or v.get("r_frame_rate"),
                    video_codec=v.get("codec_name"), pix_fmt=v.get("pix_fmt"),
                    nb_frames=_num(v.get("nb_frames")), rotation=rot, sar=round(sar, 6), sar_raw=sar_raw)
    if a:
        info.update(audio_codec=a.get("codec_name"), audio_channels=_num(a.get("channels")),
                    audio_sample_rate=_num(a.get("sample_rate")), audio_duration=round(_num(a.get("duration"), float), 3))
    return info


def fps_arg(info: dict) -> str:
    rational = info.get("fps_rational") or ""
    if _rate(rational) and abs(_rate(rational) - float(info.get("fps") or 0)) < 0.01:
        return rational
    return f"{float(info.get('fps') or 30.0):.6f}"


# ============================================================== stage 1: intake
_VIDEO_EXTS = {".mp4", ".mkv", ".webm", ".mov", ".m4v", ".avi", ".flv", ".ts"}
URL_MAX_LEN = 2048
# never valid unencoded in a URL (RFC 3986) and/or shell-active: rejected before yt-dlp, logs and hints
_URL_FORBIDDEN = frozenset('"\'`\\<>|^{}$;')
_INTERNAL_HOST_SUFFIXES = (".localhost", ".local", ".internal", ".intranet", ".lan", ".home.arpa", ".corp")


def is_url(value: str) -> bool:
    """Anything with a URI scheme (http:, https:, file:, data:, ftp: ...); validate_video_url decides.
    A Windows drive letter ('C:\\clip.mp4') is a one-letter 'scheme' and stays a local path."""
    return bool(re.match(r"^\s*[A-Za-z][A-Za-z0-9+.\-]+:", str(value)))


def _host_ip(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """IP literal behind a URL host, including legacy forms that inet_aton accepts and HTTP stacks
    still connect to: 2130706433, 0x7f.1 and 0177.0.0.1 all mean 127.0.0.1."""
    h = host.strip("[]").split("%", 1)[0]
    try:
        return ipaddress.ip_address(h)
    except ValueError:
        pass
    if re.fullmatch(r"(0[xX][0-9a-fA-F]+|\d+)(\.(0[xX][0-9a-fA-F]+|\d+)){0,3}", h):
        try:
            return ipaddress.ip_address(socket.inet_aton(h))
        except (OSError, ValueError):
            return None
    return None


def _ip_block_reason(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> str | None:
    if ip.version == 6 and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if (not ip.is_global or ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast
            or ip.is_reserved or ip.is_unspecified):
        return f"non-public address {ip}"
    return None


def _resolve_host(host: str) -> list[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        return []                      # unresolvable: yt-dlp reports the network error itself
    addrs = []
    for info in infos:
        try:
            addrs.append(ipaddress.ip_address(str(info[4][0]).split("%", 1)[0]))
        except ValueError:
            pass
    return addrs


def validate_video_url(url: str, *, resolve_dns: bool = True) -> str:
    """Trust boundary for --video URLs (user / LLM output): only public http(s) pages reach yt-dlp.

    Rejected: other schemes (file:, data:, ftp:, ...), shell metacharacters, whitespace, control and
    non-ASCII characters, credentials in the URL, explicit ports, localhost / single-label / internal
    names, and private, loopback, link-local, metadata (169.254.169.254) and other non-global IPs -
    literal or, with resolve_dns, behind DNS. Redirects followed by yt-dlp itself are out of reach.
    """
    u = str(url).strip()
    if not u:
        raise RemakeError("empty --video URL")
    if len(u) > URL_MAX_LEN:
        raise RemakeError(f"URL rejected: longer than {URL_MAX_LEN} characters")
    bad = sorted({c for c in u if ord(c) < 0x21 or ord(c) > 0x7e or c in _URL_FORBIDDEN})
    if bad:
        raise RemakeError("URL rejected: forbidden character(s) " + " ".join(repr(c) for c in bad[:8])
                          + " (shell metacharacters, whitespace and raw non-ASCII are not allowed; "
                            "percent-encode real URL characters)")
    parts = urllib.parse.urlsplit(u)
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        raise RemakeError(f"URL scheme {scheme + ':' if scheme else '?'} is not allowed - only http(s) links "
                          "to public video pages; for a local file pass its path")
    if parts.username is not None or parts.password is not None:
        raise RemakeError("URL rejected: credentials (user:pass@host) are not allowed")
    host = (parts.hostname or "").rstrip(".").lower()
    if not host:
        raise RemakeError("URL rejected: no host")
    ip = _host_ip(host)                     # the host verdict first: it names the real risk (SSRF)
    if ip is not None:
        reason = _ip_block_reason(ip)
        if reason:
            raise RemakeError(f"URL rejected (SSRF guard): {reason}; download LAN media yourself and pass the file")
    elif host == "localhost" or host.endswith(_INTERNAL_HOST_SUFFIXES) or "." not in host:
        raise RemakeError(f"URL rejected (SSRF guard): internal host name {host!r}")
    elif not re.fullmatch(r"[a-z0-9._-]+", host):
        raise RemakeError(f"URL rejected: invalid host {host!r}")
    try:
        port = parts.port
    except ValueError as exc:
        raise RemakeError(f"URL rejected: bad port ({exc})") from exc
    if port is not None and port not in (80, 443):
        raise RemakeError(f"URL rejected: explicit port {port} (public video pages never need one)")
    if ip is None and resolve_dns:
        for addr in _resolve_host(host):
            reason = _ip_block_reason(addr)
            if reason:
                raise RemakeError(f"URL rejected (SSRF guard): {host} resolves to a {reason}")
    return u


def source_key(video: str) -> str:
    return video.strip() if is_url(video) else str(Path(video).expanduser().resolve())


def source_slug(video: str) -> str:
    if is_url(video):
        return "url_" + hashlib.sha1(video.strip().encode("utf-8")).hexdigest()[:10]
    p = Path(video).expanduser()
    stem = re.sub(r"[^\w\-]+", "_", p.stem).strip("_")[:40] or "video"
    return f"{stem}_{hashlib.sha1(source_key(video).encode('utf-8')).hexdigest()[:6]}"


def default_work_dir(video: str) -> Path:
    """$VIDEO_REMAKE_HOME, else ./video-jobs (owner's job root) when present, else ./video_remake_work."""
    home = os.environ.get("VIDEO_REMAKE_HOME")
    if home:
        return Path(home) / f"remake-{source_slug(video)}"
    if Path("./video-jobs").is_dir():
        return Path("./video-jobs") / f"remake-{source_slug(video)}"
    return Path.cwd() / "video_remake_work" / source_slug(video)


def file_fingerprint(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        h.update(fh.read(4 * 1024 * 1024))
    return f"{h.hexdigest()[:16]}:{path.stat().st_size}"


DOWNLOAD_META = "source.url.json"


def _finished_download(work: Path) -> Path | None:
    """work/source.<video ext> only: yt-dlp intermediates (source.f137.mp4 = video-only stream left
    by a failed merge, *.part, *.ytdl) never count as a finished download."""
    c = [p for p in work.glob("source.*") if p.stem == "source" and p.suffix.lower() in _VIDEO_EXTS
         and p.is_file() and p.stat().st_size > 0]
    return max(c, key=lambda p: p.stat().st_size) if c else None


def _download_owner(work: Path) -> str | None:
    try:
        return json.loads((work / DOWNLOAD_META).read_text(encoding="utf-8")).get("url")
    except (OSError, ValueError, AttributeError):
        return None


def download_video(url: str, work: Path) -> Path:
    """Social URL (TikTok / Reels / Shorts / public t.me post) -> work/source.<ext> via yt-dlp.

    The download is cached per URL (sidecar source.url.json): a work dir reused for another link, or
    a leftover from an older run, is cleared instead of being silently processed as this video."""
    work.mkdir(parents=True, exist_ok=True)
    owner = _download_owner(work)
    cached = _finished_download(work) if owner == url else None
    if cached:
        log(f"intake: reuse downloaded {cached.name}")
        return cached
    if owner != url:
        for p in work.glob("source.*"):          # other URL / unknown origin: never reuse, never resume
            if p.is_file():
                try:
                    p.unlink()
                except OSError as exc:
                    raise RemakeError(f"cannot remove stale download {p} ({exc}); close the program "
                                      "holding it or use another --work-dir") from exc
        write_json(work / DOWNLOAD_META, {"url": url, "started": now_iso()})
    tmpl = str(work / "source.%(ext)s")
    fmt = "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b"
    ffmpeg_dir = str(Path(_bin("ffmpeg")).parent)
    log(f"intake: yt-dlp {url}")
    err = ""
    try:
        import yt_dlp  # type: ignore
        opts = {"outtmpl": tmpl, "format": fmt, "merge_output_format": "mp4", "noplaylist": True,
                "quiet": True, "no_warnings": True, "noprogress": True, "retries": 3,
                "ffmpeg_location": ffmpeg_dir}
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([url])
    except ImportError:
        exe = shutil.which("yt-dlp")
        if not exe:
            raise RemakeError("yt-dlp is not installed: pip install yt-dlp")
        try:
            _run([exe, "-f", fmt, "--merge-output-format", "mp4", "--no-playlist",
                  "--ffmpeg-location", ffmpeg_dir, "-o", tmpl, url], timeout=1800)
        except RemakeError as exc:
            err = str(exc)
    except Exception as exc:  # noqa: BLE001 - yt_dlp.utils.DownloadError and friends
        err = str(exc)
    got = _finished_download(work)
    if got:
        return got
    leftovers = sorted(p.name for p in work.glob("source.*") if p.name != DOWNLOAD_META)
    hint = f" (unfinished: {', '.join(leftovers[:4])})" if leftovers else ""
    if "t.me/" in url or "telegram" in url.lower():
        hint += (" Telegram: yt-dlp only handles public posts; download the media with "
                 "~/tools/tg_client.py and pass the local file to --video.")
    raise RemakeError(f"download failed for {url}: {err[-400:] or 'no finished file'}{hint}")


def resolve_source(video: str, work: Path) -> Path:
    if is_url(video):
        return download_video(validate_video_url(video, resolve_dns=True), work)
    src = Path(video).expanduser()
    if not src.is_file():
        raise RemakeError(f"video not found: {video}")
    return src.resolve()


def _even(x: float) -> int:
    return max(2, int(round(x / 2.0)) * 2)


def count_frames(path: Path) -> int:
    cp = _run([_bin("ffprobe"), "-v", "error", "-count_frames", "-select_streams", "v:0",
               "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", str(path)], timeout=600)
    try:
        return int(cp.stdout.decode().strip().split(",")[0])
    except ValueError:
        return 0


def normalize_video(src: Path, out: Path, max_side: int = 1280) -> dict:
    """CFR H.264 yuv420p working copy with SQUARE pixels: display geometry (anamorphic SAR and
    rotation applied), long side <= max_side, both sides even (odd sources would break yuv420p),
    setsar=1 (the scale filter would otherwise keep a fractional SAR after even-rounding), no audio."""
    info = media_info(src)
    if not info["has_video"]:
        raise RemakeError(f"no video stream in {src}")
    w, h = int(info.get("width") or 0), int(info.get("height") or 0)
    if w <= 0 or h <= 0:
        raise RemakeError(f"{src}: video stream reports no frame size ({w}x{h})")
    sar = float(info.get("sar") or 1.0)
    if abs(sar - 1.0) > 0.01:          # anamorphic: process in display geometry, square pixels
        if info.get("rotation") in (90, 270):
            h = h * sar
        else:
            w = w * sar
        log(f"intake: sample aspect ratio {info.get('sar_raw')} -> display {w:.0f}x{h:.0f}")
    k = min(1.0, max_side / float(max(w, h)))
    tw, th = _even(w * k), _even(h * k)
    if not 5.0 <= float(info.get("fps") or 0) <= 120.0:
        info["fps"], info["fps_rational"] = 30.0, "30/1"
    _run([_bin("ffmpeg"), "-y", "-v", "error", "-nostdin", "-i", str(src), "-map", "0:v:0",
          "-vf", f"scale={tw}:{th}:flags=bicubic,setsar=1,fps={fps_arg(info)},format=yuv420p",
          "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-an", str(out)], timeout=1800)
    norm = media_info(out)
    if not norm.get("nb_frames"):
        norm["nb_frames"] = count_frames(out)
    return norm


def extract_audio(src: Path, out: Path) -> Path | None:
    if not media_info(src).get("has_audio"):
        log("intake: source has no audio track")
        return None
    _run([_bin("ffmpeg"), "-y", "-v", "error", "-nostdin", "-i", str(src), "-map", "0:a:0", "-vn",
          "-c:a", "aac", "-b:a", "192k", str(out)], timeout=900)
    return out


SELECT_EXPR_MAX = 6000   # Windows CreateProcess caps the WHOLE command line at 32767 characters


def iter_frames(video: Path, width: int, height: int, *, size: tuple[int, int] | None = None,
                select: list[int] | None = None) -> Iterator[tuple[int, np.ndarray]]:
    """Decode frames through an ffmpeg pipe (Unicode-safe paths, exact CFR frame indices).

    select=[...] decodes only those frames; a long, scattered list (e.g. a 16 fps resample of a long
    shot) becomes one between() range filtered here instead of an eq() chain that overflows the
    Windows command line. select=[] yields nothing (it used to decode the whole video)."""
    tw, th = size or (width, height)
    filters: list[str] = []
    order: list[int] | None = None
    wanted: set[int] | None = None
    if select is not None:
        order = sorted(set(int(i) for i in select if int(i) >= 0))
        if not order:
            return
        expr = "+".join(f"eq(n,{i})" for i in order)
        if len(expr) > SELECT_EXPR_MAX:
            wanted = set(order)
            filters.append(f"select='between(n,{order[0]},{order[-1]})'")
        else:
            filters.append(f"select='{expr}'")
    if (tw, th) != (width, height):
        filters.append(f"scale={tw}:{th}:flags=area")
    cmd = [_bin("ffmpeg"), "-v", "error", "-nostdin", "-i", str(video)]
    if filters:
        cmd += ["-vf", ",".join(filters)]
    if order is not None:
        cmd += ["-fps_mode", "passthrough"]
    cmd += ["-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    errf = tempfile.TemporaryFile()
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=errf)
    nbytes = tw * th * 3
    if order is None:
        indices: Iterator[int] | None = None
    else:
        indices = iter(range(order[0], order[-1] + 1)) if wanted is not None else iter(order)
    n, decoded, early = 0, 0, False
    try:
        while True:
            buf = proc.stdout.read(nbytes)
            if len(buf) < nbytes:
                break
            decoded += 1
            idx = next(indices, None) if indices is not None else n
            if idx is None:
                break
            n += 1
            if wanted is not None and idx not in wanted:
                continue
            yield idx, np.frombuffer(buf, np.uint8).reshape(th, tw, 3)
    except GeneratorExit:
        early = True
        raise
    finally:
        proc.stdout.close()
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        errf.seek(0)
        err = errf.read().decode("utf-8", "replace").strip()
        errf.close()
        if not early and decoded == 0 and proc.returncode != 0:
            raise RemakeError(f"ffmpeg decode failed for {video}: {err[-600:]}")


def grab_frames(video: Path, info: dict, indices: list[int]) -> dict[int, np.ndarray]:
    return {i: f.copy() for i, f in iter_frames(video, info["width"], info["height"], select=indices)}


class FrameWriter:
    """Raw BGR frames -> H.264 yuv420p mp4 through an ffmpeg pipe (no cv2.VideoWriter codec lottery).

    Use as a context manager: an exception inside the block kills ffmpeg, otherwise a half-fed
    encoder stays alive and keeps the output file locked on Windows."""

    def __init__(self, out: Path, width: int, height: int, rate: str, crf: int = 18):
        width, height = int(width), int(height)
        if width < 2 or height < 2 or width % 2 or height % 2:
            raise RemakeError(f"FrameWriter: {width}x{height} - libx264 yuv420p needs even sides >= 2 "
                              "(normalise the source first)")
        self.out = Path(out)
        self.out.parent.mkdir(parents=True, exist_ok=True)
        self.errf = tempfile.TemporaryFile()
        self.size = (width, height)
        cmd = [_bin("ffmpeg"), "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24",
               "-s", f"{width}x{height}", "-r", rate, "-i", "-", "-an", "-c:v", "libx264",
               "-preset", "veryfast", "-crf", str(crf), "-pix_fmt", "yuv420p", str(self.out)]
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=self.errf)
        self.frames = 0
        self.done = False

    def __enter__(self) -> "FrameWriter":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if exc_type is not None:
            self.abort()
        elif not self.done:
            self.close()

    def _err(self) -> str:
        self.errf.seek(0)
        return self.errf.read().decode("utf-8", "replace")[-800:]

    def write(self, frame: np.ndarray) -> None:
        if (frame.shape[1], frame.shape[0]) != self.size:
            frame = cv2.resize(frame, self.size, interpolation=cv2.INTER_AREA)
        try:
            self.proc.stdin.write(np.ascontiguousarray(frame, dtype=np.uint8).tobytes())
        except (BrokenPipeError, OSError) as exc:
            raise RemakeError(f"ffmpeg encoder died: {self._err()}") from exc
        self.frames += 1

    def abort(self) -> None:
        if self.done:
            return
        self.done = True
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait()
        self.errf.close()

    def close(self) -> Path:
        if self.done:
            return self.out
        self.done = True
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        rc = self.proc.wait()
        err = self._err()
        self.errf.close()
        if rc != 0:
            raise RemakeError(f"ffmpeg encode failed (exit {rc}): {err}")
        return self.out


# ============================================================== geometry
Box = tuple[int, int, int, int]  # x, y, w, h


def clip_box(b: Any, W: int, H: int) -> Box:
    x, y, w, h = [float(v) for v in b]
    x0, y0 = max(0, int(round(x))), max(0, int(round(y)))
    x1, y1 = min(W, int(round(x + w))), min(H, int(round(y + h)))
    return (x0, y0, max(0, x1 - x0), max(0, y1 - y0))


def iou(a: Box, b: Box) -> float:
    iw = max(0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
    ih = max(0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
    inter = iw * ih
    union = a[2] * a[3] + b[2] * b[3] - inter
    return inter / union if union > 0 else 0.0


def center(b: Box) -> tuple[float, float]:
    return (b[0] + b[2] / 2.0, b[1] + b[3] / 2.0)


def expand_box(b: Box, sx: float, sy: float | None = None, W: int | None = None,
               H: int | None = None) -> Box:
    sy = sx if sy is None else sy
    cx, cy = center(b)
    w, h = b[2] * sx, b[3] * sy
    nb = (cx - w / 2, cy - h / 2, w, h)
    return clip_box(nb, W, H) if W else tuple(int(round(v)) for v in nb)  # type: ignore[return-value]


def lerp_box(a: Box, b: Box, t: float) -> Box:
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(4))  # type: ignore[return-value]


def nms(items: list[tuple[Box, float]], thr: float = 0.3) -> list[tuple[Box, float]]:
    keep: list[tuple[Box, float]] = []
    for b, s in sorted(items, key=lambda t: -t[1]):
        if all(iou(b, k[0]) < thr for k in keep):
            keep.append((b, s))
    return keep


def transform_poly(poly: np.ndarray, src: Box, dst: Box) -> np.ndarray:
    sx = dst[2] / float(max(1, src[2]))
    sy = dst[3] / float(max(1, src[3]))
    p = poly.reshape(-1, 2).astype(np.float32)
    p[:, 0] = (p[:, 0] - src[0]) * sx + dst[0]
    p[:, 1] = (p[:, 1] - src[1]) * sy + dst[1]
    return np.round(p).astype(np.int32)


@dataclass
class Det:
    kind: str                         # face | person | contour
    bbox: Box
    score: float = 1.0
    face_bbox: Box | None = None
    poly: np.ndarray | None = None    # Nx2 int32 silhouette in full-frame coordinates

    def to_json(self) -> dict:
        return {"kind": self.kind, "bbox": [int(v) for v in self.bbox],
                "score": round(float(self.score), 3),
                "face_bbox": [int(v) for v in self.face_bbox] if self.face_bbox else None,
                "poly": self.poly.reshape(-1, 2).astype(int).tolist() if self.poly is not None else None}

    @staticmethod
    def from_json(d: dict) -> "Det":
        poly = np.array(d["poly"], np.int32).reshape(-1, 2) if d.get("poly") else None
        fb = tuple(int(v) for v in d["face_bbox"]) if d.get("face_bbox") else None
        return Det(d["kind"], tuple(int(v) for v in d["bbox"]), float(d.get("score", 1.0)), fb, poly)


# ============================================================== stage 2: detectors
_CASCADES: dict[str, Any] = {}
_HOG: Any = None


def _cascade(name: str) -> Any:
    if name not in _CASCADES:
        c = cv2.CascadeClassifier(os.path.join(cv2.data.haarcascades, name))
        _CASCADES[name] = None if c.empty() else c
        if c.empty():
            log(f"warning: Haar cascade {name} failed to load - that detector is off")
    return _CASCADES[name]


def detect_faces_roi(frame: np.ndarray, roi: Box, min_face: int) -> list[tuple[Box, float]]:
    """Face search inside a window around the predicted face (tracking): ~10x cheaper, fewer FPs."""
    H, W = frame.shape[:2]
    x, y, w, h = clip_box(roi, W, H)
    if w < 24 or h < 24:
        return []
    found = detect_faces(frame[y:y + h, x:x + w], min_face=min_face)
    return [((b[0] + x, b[1] + y, b[2], b[3]), s) for b, s in found]


def detect_faces(frame: np.ndarray, min_face: int | None = None) -> list[tuple[Box, float]]:
    """Haar frontal faces; profile cascades (both directions) only when no frontal face is found."""
    gray = cv2.equalizeHist(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY))
    H, W = gray.shape
    mins = min_face or max(24, int(min(H, W) * 0.06))
    found: list[tuple[Box, float]] = []
    for name, weight, flips in (("haarcascade_frontalface_default.xml", 1.0, (False,)),
                                ("haarcascade_profileface.xml", 0.8, (False, True))):
        casc = _cascade(name)
        if casc is None or (found and weight < 1.0):
            continue
        for flipped in flips:
            g = cv2.flip(gray, 1) if flipped else gray
            rects, _, weights = casc.detectMultiScale3(g, scaleFactor=1.1, minNeighbors=6,
                                                       minSize=(mins, mins), outputRejectLevels=True)
            for r, wgt in zip(rects, np.ravel(weights) if len(rects) else []):
                x, y, ww, hh = (int(v) for v in r)
                if flipped:
                    x = W - x - ww
                if float(wgt) > 0.5:
                    found.append(((x, y, ww, hh), float(wgt) * weight))
    return nms(found, 0.3)


def _hog() -> Any:
    global _HOG
    if _HOG is None:
        _HOG = cv2.HOGDescriptor()
        _HOG.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())
    return _HOG


def detect_persons(frame: np.ndarray) -> list[tuple[Box, float]]:
    H, W = frame.shape[:2]
    k = min(1.0, 640.0 / max(H, W))
    small = cv2.resize(frame, (int(W * k), int(H * k)), interpolation=cv2.INTER_AREA) if k < 1 else frame
    if min(small.shape[:2]) < 140:
        return []
    rects, weights = _hog().detectMultiScale(small, winStride=(8, 8), padding=(8, 8), scale=1.05)
    out: list[tuple[Box, float]] = []
    for r, wgt in zip(rects, np.ravel(weights) if len(rects) else []):
        if float(wgt) < 0.6:
            continue
        b = clip_box([v / k for v in r], W, H)
        if b[2] * b[3] >= 0.01 * W * H:
            out.append((b, float(wgt)))
    return nms(out, 0.35)


def _bg_model(lab: np.ndarray, band: float = 0.05) -> tuple[np.ndarray, float]:
    """Background colour centres from the frame border (k-means, rare clusters dropped)."""
    h, w = lab.shape[:2]
    b = max(2, int(band * min(h, w)))
    border = np.concatenate([lab[:b].reshape(-1, 3), lab[-b:].reshape(-1, 3),
                             lab[:, :b].reshape(-1, 3), lab[:, -b:].reshape(-1, 3)]).astype(np.float32)
    if len(border) > 6000:
        border = border[np.linspace(0, len(border) - 1, 6000).astype(int)]
    k = 5
    crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 25, 0.5)
    _, labels, centers = cv2.kmeans(border, k, None, crit, 2, cv2.KMEANS_PP_CENTERS)
    support = np.bincount(labels.ravel(), minlength=k) / float(len(labels))
    keep = centers[support >= 0.06]
    if len(keep) == 0:
        keep = centers[[int(np.argmax(support))]]
    d_border = np.min(np.linalg.norm(border[:, None, :] - keep[None, :, :], axis=2), axis=1)
    thr = max(18.0, float(np.percentile(d_border, 90)) * 1.6)
    return keep, thr


def foreground_mask(frame: np.ndarray, max_side: int = 480) -> tuple[np.ndarray, float]:
    """uint8 mask of pixels unlike the border colours (works for flat/stylised backgrounds)."""
    H, W = frame.shape[:2]
    k = min(1.0, float(max_side) / max(H, W))
    small = (cv2.resize(frame, (max(8, int(W * k)), max(8, int(H * k))), interpolation=cv2.INTER_AREA)
             if k < 1 else frame)
    lab = cv2.cvtColor(cv2.GaussianBlur(small, (3, 3), 0), cv2.COLOR_BGR2LAB).astype(np.float32)
    centers, thr = _bg_model(lab)
    flat = lab.reshape(-1, 1, 3)
    dist = np.min(np.linalg.norm(flat - centers[None, :, :], axis=2), axis=1).reshape(lab.shape[:2])
    fg = (dist > thr).astype(np.uint8) * 255
    fg = cv2.morphologyEx(fg, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    fg = cv2.morphologyEx(fg, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)))
    return fg, k


def detect_contour_subjects(frame: np.ndarray, *, min_frac: float = 0.006,
                            max_frac: float = 0.6) -> list[Det]:
    """Colour-contour fallback for stylised / synthetic characters and objects."""
    H, W = frame.shape[:2]
    fg, k = foreground_mask(frame)
    h, w = fg.shape
    contours, _ = cv2.findContours(fg, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    dets: list[Det] = []
    for c in contours:
        area = cv2.contourArea(c)
        frac = area / float(h * w)
        if frac < min_frac or frac > max_frac:
            continue
        x, y, cw, ch = cv2.boundingRect(c)
        touches = int(x <= 1) + int(y <= 1) + int(x + cw >= w - 1) + int(y + ch >= h - 1)
        if touches >= 3:
            continue
        hull_area = cv2.contourArea(cv2.convexHull(c))
        solidity = area / hull_area if hull_area > 0 else 0.0
        if solidity < 0.3:
            continue
        poly = np.round(cv2.approxPolyDP(c, 1.0, True).reshape(-1, 2).astype(np.float32) / k).astype(np.int32)
        bx, by, bw, bh = cv2.boundingRect(poly.reshape(-1, 1, 2))
        dets.append(Det("contour", clip_box((bx, by, bw, bh), W, H),
                        float(solidity * min(1.0, frac * 25)), None, poly))
    return dets


def head_box(face: Box, W: int, H: int) -> Box:
    x, y, w, h = face
    return clip_box((x - 0.75 * w, y - 0.45 * h, 2.5 * w, 3.3 * h), W, H)


def detect_subjects(frame: np.ndarray, *, use_hog: bool = True) -> list[Det]:
    """Haar faces + HOG persons; colour contours only as fallback (or to tighten a silhouette)."""
    H, W = frame.shape[:2]
    faces = detect_faces(frame)
    persons = detect_persons(frame) if use_hog else []
    contours = detect_contour_subjects(frame)
    dets: list[Det] = []
    used: set[int] = set()
    for pb, ps in persons:
        best = None
        for i, (fb, fs) in enumerate(faces):
            cx, cy = center(fb)
            if i not in used and pb[0] <= cx <= pb[0] + pb[2] and pb[1] <= cy <= pb[1] + 0.45 * pb[3]:
                if best is None or fs > faces[best][1]:
                    best = i
        if best is not None:
            used.add(best)
        dets.append(Det("person", pb, ps, faces[best][0] if best is not None else None))
    for i, (fb, fs) in enumerate(faces):
        if i not in used:
            dets.append(Det("face", head_box(fb, W, H), fs, fb))
    if not dets:
        return contours
    for d in dets:
        match = max(contours, key=lambda c: iou(c.bbox, d.bbox), default=None)
        if match is not None and iou(match.bbox, d.bbox) >= 0.4:
            d.poly = match.poly
    return dets


def region_mask(det: Det, W: int, H: int) -> np.ndarray:
    """uint8 full-frame mask of the subject: silhouette polygon, else an ellipse in the bbox."""
    m = np.zeros((H, W), np.uint8)
    if det.poly is not None and len(det.poly) >= 3:
        cv2.fillPoly(m, [det.poly.reshape(-1, 1, 2).astype(np.int32)], 255)
    else:
        x, y, w, h = det.bbox
        cv2.ellipse(m, (int(x + w / 2), int(y + h / 2)), (max(1, int(w * 0.45)), max(1, int(h * 0.48))),
                    0, 0, 360, 255, -1)
    return m


DESC_LEN = 18 * 8 + 8


def appearance_descriptor(frame: np.ndarray, det: Det) -> np.ndarray:
    """HSV colour embedding of the subject region (silhouette-masked when known)."""
    H, W = frame.shape[:2]
    x, y, w, h = clip_box(det.bbox, W, H)
    if w < 2 or h < 2:
        return np.full(DESC_LEN, 1.0 / DESC_LEN, np.float32)
    roi = frame[y:y + h, x:x + w]
    m = region_mask(det, W, H)[y:y + h, x:x + w]
    mask = m if cv2.countNonZero(m) >= 16 else None
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    h2 = cv2.calcHist([hsv], [0, 1], mask, [18, 8], [0, 180, 0, 256]).ravel()
    hv = cv2.calcHist([hsv], [2], mask, [8], [0, 256]).ravel() * 0.5
    vec = np.concatenate([h2, hv]).astype(np.float32)
    s = float(vec.sum())
    return vec / s if s > 0 else np.full(DESC_LEN, 1.0 / DESC_LEN, np.float32)


def hellinger(p: Any, q: Any) -> float:
    bc = float(np.sum(np.sqrt(np.asarray(p, np.float64) * np.asarray(q, np.float64))))
    return math.sqrt(max(0.0, 1.0 - bc))


# ============================================================== stage 1b: shot segmentation
def detect_shots(video: Path, info: dict, *, max_shots: int = 8, min_shot_sec: float = 0.5,
                 ratio: float = 3.0, min_score: float = 0.18) -> list[dict]:
    """Adaptive cut detector: a frame-to-frame change score that spikes vs its neighbourhood.

    score = 0.7 * Hellinger(HSV hist) + 0.3 * mean |dGray|; a cut needs score >= min_score AND
    score >= ratio * mean(neighbours) (motion raises the neighbourhood, a cut is an isolated spike).
    """
    W, H, fps = info["width"], info["height"], float(info["fps"])
    sw = 160
    sh = max(16, _even(H * sw / float(W)))
    prev_hist = prev_gray = None
    scores: list[float] = []
    for _, fr in iter_frames(video, W, H, size=(sw, sh)):
        hsv = cv2.cvtColor(fr, cv2.COLOR_BGR2HSV)
        hist = cv2.calcHist([hsv], [0, 1], None, [16, 8], [0, 180, 0, 256]).ravel()
        hist /= max(1e-6, float(hist.sum()))
        gray = cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY).astype(np.float32)
        if prev_hist is None:
            scores.append(0.0)
        else:
            dp = float(np.mean(np.abs(gray - prev_gray))) / 255.0
            scores.append(0.7 * hellinger(hist, prev_hist) + 0.3 * min(1.0, dp * 3.0))
        prev_hist, prev_gray = hist, gray
    n = len(scores)
    if n == 0:
        raise RemakeError(f"no frames decoded from {video}")
    min_len = max(2, int(round(min_shot_sec * fps)))
    s = np.array(scores)
    cands = []
    for i in range(1, n):
        neigh = np.concatenate([s[max(1, i - 3):i], s[i + 1:min(n, i + 4)]])
        base = float(np.mean(neigh)) if len(neigh) else 0.0
        if s[i] >= min_score and s[i] >= ratio * base + 0.02:
            cands.append((i, float(s[i])))
    cuts: list[tuple[int, float]] = []
    for i, sc in sorted(cands, key=lambda t: -t[1]):
        if min_len <= i <= n - min_len and all(abs(i - c) >= min_len for c, _ in cuts):
            cuts.append((i, sc))
    cuts = sorted(cuts, key=lambda t: -t[1])[:max(0, max_shots - 1)]
    cut_scores = dict(cuts)
    bounds = [0] + sorted(cut_scores) + [n]
    shots = []
    for k in range(len(bounds) - 1):
        a, b = bounds[k], bounds[k + 1]
        shots.append({"id": f"shot_{k + 1:02d}", "index": k + 1, "start_frame": a, "end_frame": b,
                      "start": round(a / fps, 3), "end": round(b / fps, 3),
                      "duration": round((b - a) / fps, 3), "cut_score": round(cut_scores.get(a, 0.0), 3)})
    return shots


def shot_det_frames(shot: dict) -> list[int]:
    a, b = shot["start_frame"], shot["end_frame"]
    L = b - a
    return sorted(i for i in {a, a + L // 6, a + L // 2, a + (5 * L) // 6, b - 1} if a <= i < b)


def shot_of_frame(shots: list[dict], idx: int) -> dict:
    for s in shots:
        if s["start_frame"] <= idx < s["end_frame"]:
            return s
    return shots[-1]


# ============================================================== credentials / Gemini
_CREDS: dict[str, str] | None = None
_MODEL_CACHE: dict[str, bool] = {}


def load_credentials() -> dict[str, str]:
    """Read-only parse of ~/.claude/.credentials.master.env (never written, never printed)."""
    global _CREDS
    if _CREDS is None:
        _CREDS = {}
        try:
            for line in CREDENTIALS_FILE.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.lstrip().startswith("#"):
                    continue
                m = re.match(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$", line)
                if m:
                    _CREDS.setdefault(m.group(1), m.group(2).strip().strip('"').strip("'"))
        except OSError:
            pass
    return _CREDS


def secret(name: str) -> str | None:
    return os.environ.get(name) or load_credentials().get(name) or None


def _genai_module() -> Any:
    try:
        from google import genai  # type: ignore
    except ImportError as exc:
        raise EngineUnavailable("google-genai is not installed: pip install google-genai") from exc
    return genai


def _genai_types() -> Any:
    try:
        from google.genai import types  # type: ignore
    except ImportError as exc:
        raise EngineUnavailable("google-genai is not installed: pip install google-genai") from exc
    return types


def genai_client() -> Any:
    """google-genai client on GOOGLE_API_KEY (`from google import genai`, never google.generativeai).

    GEMINI_API_KEY is popped from os.environ on EVERY call, before the Client exists: the SDK
    prefers that variable over the explicit key. Its value is only a last-resort fallback."""
    popped = os.environ.pop("GEMINI_API_KEY", None)
    key = secret("GOOGLE_API_KEY") or popped or load_credentials().get("GEMINI_API_KEY")
    if not key:
        raise EngineUnavailable("GOOGLE_API_KEY is not set (env or ~/.claude/.credentials.master.env)")
    genai = _genai_module()
    os.environ.pop("GEMINI_API_KEY", None)      # an import side effect must not bring it back
    return genai.Client(api_key=key)


_MODEL_ID_RE = re.compile(r"[a-z0-9][a-z0-9.\-]{1,62}")


def vlm_model_arg(value: str) -> str:
    """argparse type for --vlm-model: alias (fast | precise | carbon) or a plain Gemini model id."""
    v = str(value).strip()
    v = v[len("models/"):] if v.startswith("models/") else v
    v = VLM_ALIASES.get(v.lower(), v)
    if not _MODEL_ID_RE.fullmatch(v):
        raise argparse.ArgumentTypeError(
            f"bad model id {value!r}; use {VLM_FAST_MODEL}, {VLM_PRECISE_MODEL} or an alias: "
            + ", ".join(sorted(VLM_ALIASES)))
    return v


def vlm_chain(requested: str | None = None) -> list[str]:
    """Requested model first (alias resolved), then gemini-3.8-flash -> gemini-4-carbon ->
    gemini-3-flash-preview -> gemini-flash-latest; duplicates dropped."""
    req = (requested or "").strip()
    first = VLM_ALIASES.get(req.lower(), req)
    out: list[str] = []
    for m in (first, *VLM_MODEL_CHAIN):
        if m and m not in out:
            out.append(m)
    return out


def model_exists(client: Any, name: str) -> bool:
    """Free models.get. 404 / NOT_FOUND / 403 PERMISSION_DENIED = not usable on this key -> False;
    anything else (network, 5xx, 429) is raised, never mistaken for 'model missing'."""
    if name not in _MODEL_CACHE:
        try:
            client.models.get(model=name)
            _MODEL_CACHE[name] = True
        except Exception as exc:  # noqa: BLE001
            msg = str(exc)
            if any(tag in msg for tag in ("404", "NOT_FOUND", "403", "PERMISSION_DENIED")):
                _MODEL_CACHE[name] = False
            else:
                raise RemakeError(f"models.get({name}) failed: {msg[:300]}") from exc
    return _MODEL_CACHE[name]


def resolve_model(client: Any, candidates: list[str] | tuple[str, ...]) -> str:
    """First candidate that exists on this key (free models.get), 404 -> next."""
    seen: list[str] = []
    for c in candidates:
        if c and c not in seen:
            seen.append(c)
            if model_exists(client, c):
                if c != seen[0]:
                    log(f"model {seen[0]} -> 404 on this key, using {c}")
                return c
    raise EngineUnavailable(f"none of these models is available on this key (models.get -> 404): {seen}")


def parse_json_loose(text: str) -> Any:
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", (text or "").strip())
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        m = re.search(r"(\{.*\}|\[.*\])", t, re.S)
        if m:
            return json.loads(m.group(1))
        raise


def _ascii(s: Any) -> str:
    return str(s).encode("ascii", "replace").decode("ascii")


# control characters and bidi overrides (trojan-source) never pass from an LLM answer into
# prompts, JSON, logs or the sheet
_LLM_JUNK = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]")
VLM_SURGICAL_MAX = 4000
VLM_MOTION_MAX = 1000


def clean_llm_text(value: Any, max_len: int, *, multiline: bool = False) -> str:
    """LLM output -> plain text: junk characters removed, whitespace normalised, length capped."""
    if value is None or isinstance(value, (dict, list)):
        return ""
    s = _LLM_JUNK.sub("", str(value).replace("\r\n", "\n").replace("\r", "\n"))
    if multiline:
        s = re.sub(r"[ \t]+", " ", s)
        s = re.sub(r"\n{3,}", "\n\n", s)
    else:
        s = re.sub(r"\s+", " ", s)
    return s.strip()[:max_len].strip()


def apply_vlm_labels(chars: list[dict], items: Any) -> int:
    """Validated VLM slot labels -> chars (in place); returns how many slots got one.
    Unknown slots are ignored, category must be one of VLM_CATEGORIES (it is pasted into the
    surgical prompt), same_as must name ANOTHER known slot; free text is cleaned and capped."""
    known = {c["slot"] for c in chars}
    by_slot: dict[str, dict] = {}
    for it in items if isinstance(items, list) else []:
        if isinstance(it, dict) and str(it.get("slot")) in known:
            by_slot.setdefault(str(it.get("slot")), it)
    n = 0
    for ch in chars:
        it = by_slot.get(ch["slot"])
        if not it:
            continue
        cat = clean_llm_text(it.get("category"), 20).lower()
        same = clean_llm_text(it.get("same_as"), 20)
        ch["label"] = _ascii(clean_llm_text(it.get("label"), 60)) or None
        ch["vlm"] = {"category": cat if cat in VLM_CATEGORIES else None,
                     "appearance": clean_llm_text(it.get("appearance"), 200) or None,
                     "same_as": same if same in known and same != ch["slot"] else None}
        n += 1
    return n


def validate_refined_prompts(data: Any, base_motion: str, slots: list[str], image_indices: list[int]) -> dict:
    """VLM rewrite of the surgical / motion prompts is LLM output going straight into paid models:
    it must be a JSON object, keep every [char_N] tag and every IMAGE k reference of the draft,
    and is cleaned and capped. Anything else -> RemakeError, the template prompt stays."""
    if not isinstance(data, dict):
        raise RemakeError("VLM answer is not a JSON object")
    sp = clean_llm_text(data.get("surgical_prompt"), VLM_SURGICAL_MAX, multiline=True)
    if len(sp) < 40:
        raise RemakeError("VLM returned no usable surgical_prompt")
    missing = [f"[{s}]" for s in slots if f"[{s}]" not in sp]
    missing += [f"IMAGE {k}" for k in image_indices if not re.search(rf"\bIMAGE {k}\b", sp)]
    if missing:
        raise RemakeError(f"VLM rewrite dropped {', '.join(missing)} - template prompt kept")
    mp = clean_llm_text(data.get("motion_prompt"), VLM_MOTION_MAX, multiline=True)
    return {"surgical_prompt": sp, "motion_prompt": mp if len(mp) >= 20 else base_motion}


# ============================================================== stage 2: identity clustering
@dataclass
class Tracklet:
    shot: str
    dets: dict[int, Det] = field(default_factory=dict)
    descs: list[np.ndarray] = field(default_factory=list)

    @property
    def desc(self) -> np.ndarray:
        d = np.mean(self.descs, axis=0)
        return d / max(1e-9, float(d.sum()))

    def last(self) -> Det:
        return self.dets[max(self.dets)]


def box_contains(b: Box, pt: tuple[float, float]) -> bool:
    return b[0] <= pt[0] <= b[0] + b[2] and b[1] <= pt[1] <= b[1] + b[3]


def predicted_center(t: Tracklet, fi: int) -> tuple[float, float]:
    """Constant-velocity guess of a tracklet's centre at frame fi (from its last two detections)."""
    fr = sorted(t.dets)
    c1 = center(t.dets[fr[-1]].bbox)
    if len(fr) < 2:
        return c1
    c0 = center(t.dets[fr[-2]].bbox)
    k = (fi - fr[-1]) / float(max(1, fr[-1] - fr[-2]))
    return (c1[0] + (c1[0] - c0[0]) * k, c1[1] + (c1[1] - c0[1]) * k)


def is_merged_blob(d: Det, centers: list[tuple[float, float]]) -> bool:
    """A silhouette/person box that covers the expected centres of 2+ characters is their union
    (overlap / crossing), not a character: it must not move anyone's anchor, silhouette or descriptor."""
    return d.kind != "face" and sum(1 for c in centers if box_contains(d.bbox, c)) >= 2


def link_tracklets(shot_id: str, frame_dets: dict[int, list[Det]], frames: dict[int, np.ndarray],
                   W: int, H: int) -> list[Tracklet]:
    """Link detections of the sampled frames of ONE shot (position + overlap + appearance).
    Merged blobs of overlapping characters are dropped; the gap is interpolated later."""
    diag = math.hypot(W, H)
    tracks: list[Tracklet] = []
    prev_fi: int | None = None
    for fi in sorted(frame_dets):
        alive = [t for t in tracks if prev_fi is not None and max(t.dets) == prev_fi]
        centers = [predicted_center(t, fi) for t in alive]
        dets = [d for d in frame_dets[fi] if not is_merged_blob(d, centers)]
        prev_fi = fi
        descs = [appearance_descriptor(frames[fi], d) for d in dets]
        pairs = []
        for ti, t in enumerate(tracks):
            ld = t.last()
            for di, d in enumerate(dets):
                cd = math.dist(center(ld.bbox), center(d.bbox)) / diag
                ov = iou(ld.bbox, d.bbox)
                hd = hellinger(t.desc, descs[di])
                if (ov >= 0.1 or cd <= 0.25) and hd <= 0.6:
                    pairs.append((cd + 0.5 * (1 - ov) + 0.7 * hd, ti, di))
        used_t: set[int] = set()
        used_d: set[int] = set()
        for _, ti, di in sorted(pairs):
            if ti in used_t or di in used_d:
                continue
            used_t.add(ti)
            used_d.add(di)
            tracks[ti].dets[fi] = dets[di]
            tracks[ti].descs.append(descs[di])
        for di, d in enumerate(dets):
            if di not in used_d:
                tracks.append(Tracklet(shot_id, {fi: d}, [descs[di]]))
    return tracks


def cluster_tracklets(tracks: list[Tracklet], thr: float = 0.45) -> list[list[Tracklet]]:
    """Average-linkage agglomerative clustering across shots with a cannot-link constraint:
    two tracklets seen in the same sampled frame are never the same character."""
    clusters = [[t] for t in tracks]

    def conflict(A: list[Tracklet], B: list[Tracklet]) -> bool:
        return any(a.shot == b.shot and set(a.dets) & set(b.dets) for a in A for b in B)

    def dist(A: list[Tracklet], B: list[Tracklet]) -> float:
        return float(np.mean([hellinger(a.desc, b.desc) for a in A for b in B]))

    while len(clusters) > 1:
        best = None
        for i in range(len(clusters)):
            for j in range(i + 1, len(clusters)):
                if conflict(clusters[i], clusters[j]):
                    continue
                d = dist(clusters[i], clusters[j])
                if best is None or d < best[0]:
                    best = (d, i, j)
        if best is None or best[0] > thr:
            break
        _, i, j = best
        clusters[i] = clusters[i] + clusters[j]
        del clusters[j]
    return clusters


def _sharpness(frame: np.ndarray, b: Box) -> float:
    x, y, w, h = b
    roi = frame[y:y + h, x:x + w]
    if roi.size == 0:
        return 0.0
    return float(cv2.Laplacian(cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var())


def _fit(img: np.ndarray, w: int, h: int, bg: tuple[int, int, int] = (24, 24, 28)):
    ih, iw = img.shape[:2]
    k = min(w / float(iw), h / float(ih))
    nw, nh = max(1, int(iw * k)), max(1, int(ih * k))
    canvas = np.full((h, w, 3), bg, np.uint8)
    x0, y0 = (w - nw) // 2, (h - nh) // 2
    canvas[y0:y0 + nh, x0:x0 + nw] = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_AREA)
    return canvas, k, x0, y0


def _label(img: np.ndarray, text: str, org: tuple[int, int], color: tuple[int, int, int],
           scale: float = 0.6, thick: int = 1) -> None:
    text = _ascii(text)
    (tw, th), base = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, thick)
    x, y = int(org[0]), int(org[1])
    cv2.rectangle(img, (x - 3, y - th - 5), (x + tw + 3, y + base + 1), (0, 0, 0), -1)
    cv2.putText(img, text, (x, y), cv2.FONT_HERSHEY_SIMPLEX, scale, color, thick, cv2.LINE_AA)


def slot_color(slot: str) -> tuple[int, int, int]:
    try:
        n = int(slot.split("_")[-1]) - 1
    except ValueError:
        n = 0
    return SLOT_COLORS[n % len(SLOT_COLORS)]


def nearest_appearance(char: dict, shot_id: str, frame: int) -> dict | None:
    aps = [a for a in char["appearances"] if a["shot"] == shot_id]
    return min(aps, key=lambda a: abs(a["frame"] - frame)) if aps else None


def render_characters_sheet(doc: dict, keyframes: dict[str, np.ndarray], crops: dict[str, np.ndarray],
                            out_path: Path) -> Path:
    """Contact sheet: shot keyframes with colour-coded [char_N] boxes + one card per slot."""
    shots, chars = doc["shots"], doc["characters"]
    W_sheet, pad = 1600, 16
    cols = min(4, max(1, len(shots)))
    tile_w = (W_sheet - pad * (cols + 1)) // cols
    tile_h = min(420, int(tile_w * doc["source"]["height"] / float(doc["source"]["width"])))
    rows = math.ceil(len(shots) / cols)
    card_w, card_h = 220, 300
    ccols = max(1, (W_sheet - pad) // (card_w + pad))
    crows = math.ceil(max(1, len(chars)) / ccols)
    shots_h = rows * (tile_h + pad + 28)
    H_sheet = 80 + shots_h + 50 + crows * (card_h + pad) + pad
    sheet = np.full((H_sheet, W_sheet, 3), (18, 18, 22), np.uint8)
    _label(sheet, f"video-remake  characters_sheet  |  {len(shots)} shot(s)  |  {len(chars)} character(s)"
                  f"  |  attach photos: --swap char_N=photo.jpg", (pad, 44), (255, 255, 255), 0.72, 2)
    y = 76
    for i, shot in enumerate(shots):
        r, c = divmod(i, cols)
        x0, y0 = pad + c * (tile_w + pad), y + r * (tile_h + pad + 28)
        kf = keyframes.get(shot["id"])
        if kf is None:
            continue
        tile, k, ox, oy = _fit(kf, tile_w, tile_h)
        for ch in chars:
            ap = nearest_appearance(ch, shot["id"], shot["keyframe_frame"])
            if ap is None:
                continue
            col = slot_color(ch["slot"])
            bx, by, bw, bh = ap["bbox"]
            p1 = (int(ox + bx * k), int(oy + by * k))
            p2 = (int(ox + (bx + bw) * k), int(oy + (by + bh) * k))
            cv2.rectangle(tile, p1, p2, col, 2)
            _label(tile, f"[{ch['slot']}]", (p1[0] + 4, max(18, p1[1] + 20)), col, 0.55, 1)
        sheet[y0:y0 + tile_h, x0:x0 + tile_w] = tile
        _label(sheet, f"{shot['id']}  {shot['start']:.2f}-{shot['end']:.2f}s",
               (x0 + 2, y0 + tile_h + 20), (220, 220, 220), 0.55, 1)
    y = 76 + shots_h + 30
    _label(sheet, "DETECTED CHARACTERS (slots)", (pad, y), (255, 255, 255), 0.7, 2)
    y += 16
    for i, ch in enumerate(chars):
        r, c = divmod(i, ccols)
        x0, y0 = pad + c * (card_w + pad), y + r * (card_h + pad)
        col = slot_color(ch["slot"])
        crop = crops.get(ch["slot"])
        if crop is not None and crop.size:
            tile, *_ = _fit(crop, card_w, card_h - 64)
            sheet[y0:y0 + card_h - 64, x0:x0 + card_w] = tile
        cv2.rectangle(sheet, (x0, y0), (x0 + card_w - 1, y0 + card_h - 65), col, 3)
        _label(sheet, f"[{ch['slot']}]", (x0 + 6, y0 + card_h - 38), col, 0.8, 2)
        _label(sheet, f"{ch['kind']} | {len(ch['shots'])} shot(s) | {ch['presence']:.0%}",
               (x0 + 6, y0 + card_h - 12), (210, 210, 210), 0.45, 1)
        if ch.get("label"):
            _label(sheet, str(ch["label"])[:30], (x0 + 6, y0 + 22), (255, 255, 255), 0.45, 1)
    return imwrite(out_path, sheet)


def vlm_label_characters(doc: dict, sheet_path: Path, work: Path, model: str) -> dict:
    """Optional semantic labels for the slots (Gemini VLM chain). Never merges slots by itself."""
    types = _genai_types()
    client = genai_client()
    used = resolve_model(client, vlm_chain(model))
    sheet_bytes = sheet_path.read_bytes()
    parts: list[Any] = [
        "You see a contact sheet of a video: shot keyframes with coloured boxes [char_N] and one card "
        "per detected character slot. For every slot return a neutral, visual-only description "
        "(no guesses about identity, ethnicity or other sensitive traits). Answer in English, JSON only: "
        '{"characters":[{"slot":"char_1","label":"<=5 words","category":"person|animal|cartoon|object",'
        '"appearance":"clothing, hair, colours","same_as":null}]} - same_as = another slot id only if it '
        "is clearly the same character.",
        types.Part.from_bytes(data=sheet_bytes, mime_type=image_mime(sheet_bytes))]
    for ch in doc["characters"]:
        crop = work / ch["crop"]
        if crop.is_file():
            data = crop.read_bytes()
            parts += [f"Crop of [{ch['slot']}]:", types.Part.from_bytes(data=data, mime_type=image_mime(data))]
    resp = client.models.generate_content(
        model=used, contents=parts,
        config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.2))
    data = parse_json_loose(resp.text or "{}")
    items = data.get("characters", []) if isinstance(data, dict) else data
    return {"model": used, "items": items if isinstance(items, list) else []}


def replace_retry(src: Path, dst: Path, attempts: int = 6) -> None:
    """os.replace that survives Windows sharing violations (AV scanner, indexer, a viewer holding
    the target for a moment: WinError 5 / 32) - a short backoff instead of losing the result."""
    for i in range(attempts):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if i == attempts - 1:
                raise
            time.sleep(0.05 * (2 ** i))


def write_json(path: Path, data: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        replace_retry(tmp, path)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise
    return path


def safe_rmtree(path: Path, attempts: int = 5) -> bool:
    """Remove a temp tree on Windows: clears read-only bits, retries files still held for a moment
    (ffmpeg just exited, AV scan). Returns False instead of silently leaving junk behind."""
    path = Path(path)

    def _onexc(func: Any, p: str, _exc: Any) -> None:
        try:
            os.chmod(p, stat.S_IWRITE)
            func(p)
        except OSError:
            pass

    for i in range(attempts):
        if not path.exists():
            return True
        try:
            if sys.version_info >= (3, 12):
                shutil.rmtree(path, onexc=_onexc)
            else:  # pragma: no cover - 3.11 and older
                shutil.rmtree(path, onerror=_onexc)
        except OSError:
            pass
        if not path.exists():
            return True
        time.sleep(0.1 * (2 ** i))
    return not path.exists()


def run_detect(video: str, work: Path, *, max_shots: int = 8, vlm: bool = False,
               vlm_model: str = DEFAULT_VLM_MODEL, max_side: int = 1280, cluster_threshold: float = 0.45,
               max_chars: int = 8, use_hog: bool = True, allow_cloud: bool = True) -> dict:
    """Stages 1-2: intake, shots, characters.json, crops/, keyframes/, characters_sheet.png."""
    t0 = time.time()
    work.mkdir(parents=True, exist_ok=True)
    src = resolve_source(video, work)
    norm = work / "source_norm.mp4"
    log(f"stage 1: normalise {src.name}")
    info = normalize_video(src, norm, max_side)
    audio = extract_audio(src, work / "original_audio.m4a")
    shots = detect_shots(norm, info, max_shots=max_shots)
    info["nb_frames"] = shots[-1]["end_frame"]
    W, H, fps = info["width"], info["height"], float(info["fps"])
    log(f"stage 1: {len(shots)} shot(s), {info['nb_frames']} frames @ {fps:g} fps, {W}x{H}")
    frames = grab_frames(norm, info, sorted({i for s in shots for i in shot_det_frames(s)}))
    tracks: list[Tracklet] = []
    kf_dir = work / "keyframes"
    keyframes: dict[str, np.ndarray] = {}
    for s in shots:
        fids = [i for i in shot_det_frames(s) if i in frames]
        if not fids:
            raise RemakeError(f"{s['id']}: frames were not decoded")
        mid = s["start_frame"] + (s["end_frame"] - s["start_frame"]) // 2
        s["keyframe_frame"] = mid if mid in frames else fids[len(fids) // 2]
        s["det_frames"] = fids
        keyframes[s["id"]] = frames[s["keyframe_frame"]]
        s["keyframe"] = imwrite(kf_dir / f"{s['id']}.jpg", frames[s["keyframe_frame"]]).relative_to(work).as_posix()
        fdets = {fi: detect_subjects(frames[fi], use_hog=use_hog) for fi in fids}
        s["detections"] = sum(len(v) for v in fdets.values())
        tracks += link_tracklets(s["id"], fdets, frames, W, H)
    area = float(W * H)
    tracks = [t for t in tracks if max(d.bbox[2] * d.bbox[3] for d in t.dets.values()) / area >= 0.004]
    clusters = cluster_tracklets(tracks, cluster_threshold)
    total_det_frames = float(sum(len(s["det_frames"]) for s in shots))

    def prominence(cl: list[Tracklet]) -> float:
        return sum(len(t.dets) * float(np.mean([d.bbox[2] * d.bbox[3] / area for d in t.dets.values()]))
                   for t in cl)

    clusters = sorted(clusters, key=prominence, reverse=True)[:max_chars]
    chars: list[dict] = []
    crops: dict[str, np.ndarray] = {}
    for n, cl in enumerate(clusters, start=1):
        slot = f"char_{n}"
        apps, best, best_score = [], None, -1.0
        for t in cl:
            for fi, d in sorted(t.dets.items()):
                apps.append({"shot": t.shot, "frame": fi, "t": round(fi / fps, 3), **d.to_json()})
                sc = d.bbox[2] * d.bbox[3] * (1.0 + math.log1p(_sharpness(frames[fi], d.bbox)))
                if sc > best_score:
                    best, best_score = (fi, d), sc
        apps.sort(key=lambda a: a["frame"])
        kinds = [a["kind"] for a in apps]
        has_face = sum(1 for a in apps if a["face_bbox"]) >= max(1, len(apps) // 2)
        kind = "face" if has_face and "person" not in kinds else max(set(kinds), key=kinds.count)
        assert best is not None
        bfi, bdet = best
        crop = frames[bfi][slice(*_span(expand_box(bdet.bbox, 1.15, 1.1, W, H), 1)),
                           slice(*_span(expand_box(bdet.bbox, 1.15, 1.1, W, H), 0))]
        crops[slot] = crop
        crop_path = imwrite(work / "crops" / f"{slot}.jpg", crop)
        desc = np.mean([t.desc for t in cl], axis=0)
        chars.append({
            "slot": slot, "kind": kind, "has_face": bool(has_face), "label": None,
            "shots": sorted({t.shot for t in cl}),
            "presence": round(len({(a['shot'], a['frame']) for a in apps}) / max(1.0, total_det_frames), 3),
            "screen_share": round(float(np.mean([a["bbox"][2] * a["bbox"][3] / area for a in apps])), 4),
            "crop": crop_path.relative_to(work).as_posix(),
            "best": {"shot": next(t.shot for t in cl if bfi in t.dets), "frame": bfi,
                     "bbox": [int(v) for v in bdet.bbox]},
            "appearances": apps,
            "descriptor": [round(float(v), 5) for v in desc / max(1e-9, float(desc.sum()))],
        })
    for s in shots:
        s["characters"] = [c["slot"] for c in chars if s["id"] in c["shots"]]
    doc: dict[str, Any] = {
        "version": 1, "tool": f"video_remake.py {VERSION}", "created": now_iso(),
        "source": {"input": video, "key": source_key(video), "path": str(src),
                   "fingerprint": file_fingerprint(src), "normalized": "source_norm.mp4",
                   "width": W, "height": H, "fps": fps, "fps_rational": info.get("fps_rational"),
                   "frames": info["nb_frames"], "duration": round(info["nb_frames"] / fps, 3),
                   "has_audio": audio is not None},
        "audio": audio.relative_to(work).as_posix() if audio else None,
        "shots": shots, "characters": chars,
        "detector": {"haar_faces": _cascade("haarcascade_frontalface_default.xml") is not None,
                     "hog_persons": use_hog, "contour_fallback": True,
                     "cluster_threshold": cluster_threshold, "embedding": "hsv-hist-152 / hellinger"},
        "vlm": None,
    }
    sheet = render_characters_sheet(doc, keyframes, crops, work / "characters_sheet.png")
    doc["sheet"] = sheet.relative_to(work).as_posix()
    if vlm and not allow_cloud:
        log("stage 2: --vlm ignored (no cloud calls in this mode)")
    elif vlm:
        try:
            res = vlm_label_characters(doc, sheet, work, vlm_model)
            labelled = apply_vlm_labels(chars, res["items"])
            doc["vlm"] = {"model_requested": vlm_model, "model_used": res["model"], "labelled": labelled}
            render_characters_sheet(doc, keyframes, crops, work / "characters_sheet.png")
        except Exception as exc:  # noqa: BLE001 - labels are optional, never fatal
            doc["vlm"] = {"model_requested": vlm_model, "error": str(exc)[:300]}
            log(f"stage 2: VLM labelling skipped: {exc}")
    doc["elapsed_sec"] = round(time.time() - t0, 2)
    write_json(work / "characters.json", doc)
    log(f"stage 2: {len(chars)} character(s) -> {work / 'characters.json'}")
    return doc


def _span(b: Box, axis: int) -> tuple[int, int]:
    """(start, stop) of a box along x (axis=0) or y (axis=1)."""
    return (b[0], b[0] + b[2]) if axis == 0 else (b[1], b[1] + b[3])


def load_characters(work: Path) -> dict:
    return json.loads((work / "characters.json").read_text(encoding="utf-8"))


# ============================================================== stage 3: shot analysis
def estimate_camera_motion(f0: np.ndarray, f1: np.ndarray) -> dict:
    """Global camera motion first->last frame: ORB + RANSAC similarity, phase correlation fallback."""
    def small(f: np.ndarray) -> np.ndarray:
        h, w = f.shape[:2]
        return cv2.cvtColor(cv2.resize(f, (320, max(8, int(320 * h / w))), interpolation=cv2.INTER_AREA),
                            cv2.COLOR_BGR2GRAY)

    g0, g1 = small(f0), small(f1)
    h, w = g0.shape
    scale, rot, dx, dy, inliers = 1.0, 0.0, 0.0, 0.0, 0
    orb = cv2.ORB_create(800)
    k0, d0 = orb.detectAndCompute(g0, None)
    k1, d1 = orb.detectAndCompute(g1, None)
    if d0 is not None and d1 is not None and len(k0) >= 12 and len(k1) >= 12:
        matches = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True).match(d0, d1)
        if len(matches) >= 12:
            p0 = np.float32([k0[m.queryIdx].pt for m in matches])
            p1 = np.float32([k1[m.trainIdx].pt for m in matches])
            A, inl = cv2.estimateAffinePartial2D(p0, p1, method=cv2.RANSAC, ransacReprojThreshold=3.0)
            if A is not None and inl is not None:
                inliers = int(inl.sum())
                scale = math.hypot(A[0, 0], A[1, 0])
                rot = math.degrees(math.atan2(A[1, 0], A[0, 0]))
                cx, cy = w / 2.0, h / 2.0
                nx = A[0, 0] * cx + A[0, 1] * cy + A[0, 2]
                ny = A[1, 0] * cx + A[1, 1] * cy + A[1, 2]
                dx, dy = (nx - cx) / w, (ny - cy) / h
    if inliers < 10:
        (tx, ty), _ = cv2.phaseCorrelate(np.float32(g0), np.float32(g1))
        scale, rot, dx, dy = 1.0, 0.0, tx / w, ty / h
    parts = []
    if scale > 1.04:
        parts.append("slow push-in (dolly / zoom in)")
    elif scale < 0.96:
        parts.append("slow pull-out (dolly / zoom out)")
    if dx < -0.03:
        parts.append("camera pans right")      # content drifts left
    elif dx > 0.03:
        parts.append("camera pans left")
    if dy < -0.03:
        parts.append("camera tilts down")
    elif dy > 0.03:
        parts.append("camera tilts up")
    if abs(rot) > 2.5:
        parts.append("slight roll")
    return {"label": ", ".join(parts) if parts else "static locked-off camera",
            "scale": round(scale, 3), "rotation_deg": round(rot, 2), "dx": round(dx, 3), "dy": round(dy, 3),
            "inliers": inliers}


def describe_lighting(frame: np.ndarray) -> dict:
    lab = cv2.cvtColor(frame, cv2.COLOR_BGR2LAB).astype(np.float32)
    L = lab[..., 0] * (100.0 / 255.0)
    mean_l, std_l = float(L.mean()), float(L.std())
    a, b = float(lab[..., 1].mean() - 128), float(lab[..., 2].mean() - 128)
    key = "low-key" if mean_l < 35 else ("high-key" if mean_l > 68 else "balanced mid-key")
    contrast = "high-contrast" if std_l > 24 else ("soft low-contrast" if std_l < 12 else "medium-contrast")
    temp = "warm" if b > 8 else ("cool" if b < -6 else "neutral")
    half = L.shape[1] // 2
    lr = float(L[:, :half].mean() - L[:, half:].mean())
    side = "key light from the left" if lr > 6 else ("key light from the right" if lr < -6 else "even frontal light")
    return {"label": f"{key}, {contrast}, {temp} colour temperature, {side}",
            "mean_luma": round(mean_l, 1), "contrast": round(std_l, 1), "lab_a": round(a, 1), "lab_b": round(b, 1)}


def describe_framing(det: Det, W: int, H: int) -> dict:
    x, y, w, h = det.bbox
    cx, cy = center(det.bbox)
    if det.face_bbox:
        r = det.face_bbox[3] / float(H)
        size = ("extreme close-up" if r > 0.35 else "close-up" if r > 0.18
                else "medium shot" if r > 0.08 else "wide shot")
    else:
        r = h / float(H)
        size = ("close-up" if r > 0.85 else "medium shot" if r > 0.5
                else "medium-wide shot" if r > 0.25 else "wide shot")
    horiz = "left third" if cx < W / 3 else ("right third" if cx > 2 * W / 3 else "centre")
    vert = "upper part" if cy < H / 3 else ("lower part" if cy > 2 * H / 3 else "middle")
    return {"shot_size": size, "position": f"{vert} of the {horiz}" if vert != "middle" else horiz,
            "bbox_pct": [round(100 * x / W), round(100 * y / H), round(100 * w / W), round(100 * h / H)]}


def describe_subject_motion(first: dict | None, last: dict | None, W: int, H: int) -> str:
    if not first or not last or first["frame"] == last["frame"]:
        return "holds position with subtle natural motion"
    (x0, y0), (x1, y1) = center(tuple(first["bbox"])), center(tuple(last["bbox"]))
    dx, dy = (x1 - x0) / W, (y1 - y0) / H
    grow = (last["bbox"][3] / max(1.0, first["bbox"][3])) - 1.0
    bits = []
    if abs(dx) > 0.05:
        bits.append("moves left-to-right across the frame" if dx > 0 else "moves right-to-left across the frame")
    if abs(dy) > 0.05:
        bits.append("moves down in frame" if dy > 0 else "rises in frame")
    if grow > 0.12:
        bits.append("approaches the camera")
    elif grow < -0.12:
        bits.append("moves away from the camera")
    return ", ".join(bits) if bits else "holds position with subtle natural motion"


def aspect_label(W: int, H: int, allowed: tuple[str, ...]) -> str:
    target = W / float(H)

    def val(a: str) -> float:
        n, d = a.split(":")
        return float(n) / float(d)

    return min(allowed, key=lambda a: abs(math.log(val(a) / target)))


# ============================================================== stage 3: zero-prompt synthesis
def synthesize_surgical_prompt(ctx: dict, edits: list[dict], W: int, H: int) -> str:
    """Deterministic surgical edit instruction - built from the footage, never from user text."""
    lines = ["ZERO-PROMPT SURGICAL EDIT of IMAGE 1 (a frame from an existing video shot). "
             "Change ONLY what is listed below; everything else must stay faithful to IMAGE 1.", "EDITS:"]
    for e in edits:
        k = e["image_index"]
        if e["type"] == "identity_swap":
            fr = e["framing"]
            lines.append(
                f"- [{e['slot']}] - the {e['category']} in the {fr['position']} of the frame ({fr['shot_size']}; "
                f"box x={fr['bbox_pct'][0]}% y={fr['bbox_pct'][1]}% w={fr['bbox_pct'][2]}% h={fr['bbox_pct'][3]}%): "
                f"replace their identity with the one in IMAGE {k}. Copy face shape, facial features, skin tone, "
                f"hairstyle and hair colour (for a non-human character: its whole look) from IMAGE {k}; keep "
                f"[{e['slot']}]'s exact pose, head angle, gaze direction, expression intensity, body proportions, "
                "scale, position and occlusions.")
        elif e["type"] == "object_swap":
            fr = e["framing"]
            lines.append(
                f"- [{e['slot']}] (object) in the {fr['position']}: replace it with the object in IMAGE {k}, "
                "matched to the original position, scale, perspective, contact shadows and occlusion.")
        elif e["type"] == "background_swap":
            lines.append(
                f"- BACKGROUND: replace the environment behind the subjects with the scene in IMAGE {k}, "
                "re-lit to match the subjects; keep every subject's silhouette, pose and contact shadows.")
    bg_locked = not any(e["type"] == "background_swap" for e in edits)
    lines.append(
        f"LOCK (do not change): camera angle and height, field of view and perspective (no reframing, no "
        f"focal-length change), framing and crop ({W}x{H}, {aspect_label(W, H, GEMINI_IMAGE_ASPECTS)}), "
        "composition, " + ("the background and set, " if bg_locked else "") +
        f"the lighting ({ctx['lighting']['label']}) with its direction and colour temperature, shadows, "
        "reflections, depth of field, motion blur, grain and colour grade; every other person and object; "
        "no added text, logos or watermarks.")
    lines.append("OUTPUT: one photorealistic frame with the same aspect ratio as IMAGE 1, continuous with the "
                 "source shot.")
    return "\n".join(lines)


def synthesize_motion_prompt(ctx: dict, edits: list[dict], duration: float) -> str:
    subj = [f"[{e['slot']}] {e['motion']}" for e in edits if e["type"] != "background_swap"]
    body = "; ".join(subj) if subj else "subjects keep their original motion"
    return (f"Continue this exact shot for {duration:.1f} s: {ctx['camera']['label']}. {body}. "
            "Keep every subject's identity exactly as in the first frame; preserve the original pose dynamics, "
            "timing, physics, lighting and camera path; no cuts, no new characters, no on-screen text.")


def vlm_refine_prompts(client: Any, model: str, keyframe: bytes, refs: list[bytes], base_surgical: str,
                       base_motion: str, slots: list[str] | tuple[str, ...] = (),
                       image_indices: list[int] | tuple[int, ...] = ()) -> dict:
    """VLM looks at the real keyframe + portraits and rewrites the auto instruction (still zero-prompt).
    The answer passes validate_refined_prompts before it may replace the template."""
    types = _genai_types()
    keep = ", ".join([f"[{s}]" for s in slots] + [f"IMAGE {k}" for k in image_indices])
    parts: list[Any] = [
        "You are a VFX supervisor. IMAGE 1 is a frame of a video shot; the next images are identity/object "
        "references in the order used by the draft below. Rewrite the draft into the most precise surgical "
        "edit instruction for an image-editing model: name the exact pose, head angle, gaze, camera angle, "
        "focal-length impression, lighting direction/temperature and background you SEE, and lock them; "
        "transfer only identity/look from the references. Keep these tokens verbatim, each with its "
        f"mapping: {keep or 'all [char_N] tags and IMAGE k references'}. Also write a motion prompt (at most "
        "900 characters) for image-to-video that reproduces the visible camera move and subject motion. "
        'JSON only: {"surgical_prompt": "...", "motion_prompt": "..."}\nDRAFT SURGICAL:\n' + base_surgical +
        "\nDRAFT MOTION:\n" + base_motion,
        types.Part.from_bytes(data=keyframe, mime_type=image_mime(keyframe))]
    parts += [types.Part.from_bytes(data=r, mime_type=image_mime(r)) for r in refs]
    resp = client.models.generate_content(
        model=model, contents=parts,
        config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.3))
    try:
        data = parse_json_loose(getattr(resp, "text", None) or "{}")
    except (ValueError, TypeError) as exc:
        raise RemakeError(f"VLM answer is not JSON: {exc}") from exc
    return validate_refined_prompts(data, base_motion, list(slots), list(image_indices))


# ============================================================== stage 3: local swap renderer
FACE_PAD = (1.32, 1.42)   # face box -> paste region (cheeks + jaw); same pad on the reference crop


def detect_eye_pair(face_bgr: np.ndarray) -> np.ndarray | None:
    """Two eye centres (left, right) in face-crop pixels via Haar eye cascades, or None."""
    h, w = face_bgr.shape[:2]
    if w < 40 or h < 40:
        return None
    upper = cv2.equalizeHist(cv2.cvtColor(face_bgr, cv2.COLOR_BGR2GRAY))[: int(h * 0.62)]
    mins, maxs = max(8, int(w * 0.07)), max(12, int(w * 0.4))
    for name in ("haarcascade_eye.xml", "haarcascade_eye_tree_eyeglasses.xml"):
        casc = _cascade(name)
        if casc is None:
            continue
        rects = casc.detectMultiScale(upper, scaleFactor=1.1, minNeighbors=5, minSize=(mins, mins),
                                      maxSize=(maxs, maxs))
        pairs = []
        for i in range(len(rects)):
            for j in range(i + 1, len(rects)):
                a, b = rects[i], rects[j]
                ca = (a[0] + a[2] / 2.0, a[1] + a[3] / 2.0)
                cb = (b[0] + b[2] / 2.0, b[1] + b[3] / 2.0)
                dx, dy = abs(ca[0] - cb[0]), abs(ca[1] - cb[1])
                if 0.18 * w <= dx <= 0.7 * w and dy <= 0.25 * dx:
                    pairs.append((dy / dx - min(a[2], b[2]) / max(a[2], b[2]), ca, cb))
        if pairs:
            _, ca, cb = min(pairs, key=lambda t: t[0])
            return np.array(sorted([ca, cb]), np.float32)
    return None


def similarity_from_pairs(src: np.ndarray, dst: np.ndarray) -> tuple[np.ndarray, float, float] | None:
    """2x3 similarity mapping src[0..1] onto dst[0..1] (exact for two points) + its scale and angle."""
    ds, dd = src[1] - src[0], dst[1] - dst[0]
    ns, nd = float(np.hypot(*ds)), float(np.hypot(*dd))
    if ns < 1.0 or nd < 1.0:
        return None
    s = nd / ns
    ang = math.atan2(float(dd[1]), float(dd[0])) - math.atan2(float(ds[1]), float(ds[0]))
    c, si = s * math.cos(ang), s * math.sin(ang)
    R = np.array([[c, -si], [si, c]], np.float32)
    t = dst.mean(0) - R @ src.mean(0)
    return np.array([[c, -si, t[0]], [si, c, t[1]]], np.float32), s, math.degrees(ang)


def face_eyes_norm(frame: np.ndarray, face_bbox: Box | None) -> np.ndarray | None:
    """Eye centres of a target face, normalised to its FACE_PAD paste region (stable per shot)."""
    if not face_bbox:
        return None
    H, W = frame.shape[:2]
    x, y, w, h = expand_box(face_bbox, FACE_PAD[0], FACE_PAD[1], W, H)
    eyes = detect_eye_pair(frame[y:y + h, x:x + w]) if w > 0 and h > 0 else None
    return None if eyes is None else eyes / np.array([w, h], np.float32)


@dataclass
class PreparedRef:
    path: str
    image: np.ndarray            # BGR, cropped to the subject
    alpha: np.ndarray            # float32 0..1 subject matte
    bled: np.ndarray             # subject colours bled into the transparent area (no halo on paste)
    face: np.ndarray | None      # face crop when a face is visible
    face_eyes: np.ndarray | None = None   # eye centres inside `face` (pixels)


def prepare_ref(path: Path | str) -> PreparedRef:
    raw = imread(path, unchanged=True)
    if raw.shape[2] == 4:
        img, alpha = raw[..., :3].copy(), raw[..., 3].astype(np.float32) / 255.0
        if alpha.min() > 0.98:
            alpha = None
    else:
        img, alpha = raw, None
    k = min(1.0, 640.0 / max(img.shape[:2]))
    if k < 1:
        img = cv2.resize(img, (int(img.shape[1] * k), int(img.shape[0] * k)), interpolation=cv2.INTER_AREA)
        if alpha is not None:
            alpha = cv2.resize(alpha, (img.shape[1], img.shape[0]), interpolation=cv2.INTER_AREA)
    if alpha is None:
        fg, _ = foreground_mask(img, max_side=320)
        fg = cv2.resize(fg, (img.shape[1], img.shape[0]), interpolation=cv2.INTER_NEAREST)
        n, lab, stats, _ = cv2.connectedComponentsWithStats(fg)
        alpha = np.ones(img.shape[:2], np.float32)
        if n > 1:
            i = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
            frac = stats[i, cv2.CC_STAT_AREA] / float(fg.size)
            if 0.04 <= frac <= 0.97:
                comp = (lab == i).astype(np.uint8) * 255
                cnts, _ = cv2.findContours(comp, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                comp = np.zeros_like(comp)
                cv2.drawContours(comp, cnts, -1, 255, -1)      # fill holes
                alpha = cv2.GaussianBlur(comp.astype(np.float32) / 255.0, (5, 5), 0)
    ys, xs = np.where(alpha > 0.5)
    if len(xs) > 16:
        mx, my = int(0.04 * img.shape[1]), int(0.04 * img.shape[0])
        x0, x1 = max(0, xs.min() - mx), min(img.shape[1], xs.max() + 1 + mx)
        y0, y1 = max(0, ys.min() - my), min(img.shape[0], ys.max() + 1 + my)
        img, alpha = img[y0:y1, x0:x1].copy(), alpha[y0:y1, x0:x1].copy()
    # re-fill the anti-aliased rim too (it carries the photo's background colour) - no light halo on paste
    hole = cv2.dilate((alpha < 0.5).astype(np.uint8) * 255, np.ones((5, 5), np.uint8))
    bled = img.copy()
    if 0 < cv2.countNonZero(hole) < hole.size:
        bled = cv2.inpaint(img, hole, 5, cv2.INPAINT_TELEA)
    faces = detect_faces(img)
    face = None
    if faces:
        fb = max(faces, key=lambda f: f[0][2] * f[0][3])[0]
        x, y, w, h = expand_box(fb, FACE_PAD[0], FACE_PAD[1], img.shape[1], img.shape[0])
        face = img[y:y + h, x:x + w].copy()
    return PreparedRef(str(path), img, alpha.astype(np.float32), bled, face,
                       detect_eye_pair(face) if face is not None else None)


def fit_cover(img: np.ndarray, w: int, h: int, anchor: str = "center") -> np.ndarray:
    """Scale to cover w x h and crop; anchor='top' keeps the head of a subject."""
    ih, iw = img.shape[:2]
    k = max(w / float(iw), h / float(ih))
    nw, nh = max(w, int(math.ceil(iw * k))), max(h, int(math.ceil(ih * k)))
    r = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_LINEAR)
    x0 = (nw - w) // 2
    y0 = 0 if anchor == "top" else (nh - h) // 2
    return r[y0:y0 + h, x0:x0 + w]


def color_transfer(src: np.ndarray, ref: np.ndarray, strength: float = 1.0) -> np.ndarray:
    """Reinhard LAB mean/std transfer from ref to src (lighting match)."""
    s = cv2.cvtColor(src, cv2.COLOR_BGR2LAB).astype(np.float32)
    r = cv2.cvtColor(ref, cv2.COLOR_BGR2LAB).astype(np.float32).reshape(-1, 3)
    sm, ss = s.reshape(-1, 3).mean(0), s.reshape(-1, 3).std(0) + 1e-6
    out = (s - sm) / ss * (r.std(0) + 1e-6) + r.mean(0)
    out = s + (out - s) * strength
    return cv2.cvtColor(np.clip(out, 0, 255).astype(np.uint8), cv2.COLOR_LAB2BGR)


def paste_face(dst: np.ndarray, face: np.ndarray, fbox: Box, face_eyes: np.ndarray | None = None,
               target_eyes: np.ndarray | None = None) -> np.ndarray:
    H, W = dst.shape[:2]
    # Haar boxes are tight (brows..mouth): widen to cover cheeks and jaw; FACE_PAD keeps the
    # reference crop (prepare_ref) at the same relative scale so the features line up
    x, y, w, h = expand_box(fbox, FACE_PAD[0], FACE_PAD[1], W, H)
    if w < 8 or h < 8:
        return dst
    src = None
    if face_eyes is not None and target_eyes is not None:
        sim = similarity_from_pairs(face_eyes, target_eyes * np.array([w, h], np.float32))
        if sim is not None and 0.6 <= sim[1] / (w / float(face.shape[1])) <= 1.6 and abs(sim[2]) <= 30:
            src = cv2.warpAffine(face, sim[0], (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
    if src is None:
        src = cv2.resize(face, (w, h), interpolation=cv2.INTER_AREA if w < face.shape[1] else cv2.INTER_LINEAR)
    src = color_transfer(src, dst[y:y + h, x:x + w], 0.65)
    mask = np.zeros((h, w), np.uint8)
    cv2.ellipse(mask, (w // 2, h // 2), (max(2, int(w * 0.44)), max(2, int(h * 0.47))), 0, 0, 360, 255, -1)
    if x > 1 and y > 1 and x + w < W - 1 and y + h < H - 1:
        try:
            return cv2.seamlessClone(src, dst, mask, (x + w // 2, y + h // 2), cv2.NORMAL_CLONE)
        except cv2.error:
            pass
    a = cv2.GaussianBlur(mask.astype(np.float32) / 255.0, (0, 0), max(1.0, w * 0.04))[..., None]
    out = dst.copy()
    out[y:y + h, x:x + w] = (src * a + out[y:y + h, x:x + w] * (1 - a)).astype(np.uint8)
    return out


def paste_subject(dst: np.ndarray, ref: PreparedRef, bbox: Box, alpha_full: np.ndarray,
                  shading: float = 0.5) -> np.ndarray:
    """Silhouette-preserving swap: the original subject's matte (so motion/pose stay) is filled with the
    reference's look; luminance is matched and part of the original shading is kept."""
    H, W = dst.shape[:2]
    x, y, w, h = clip_box(bbox, W, H)
    if w < 4 or h < 4:
        return dst
    a = alpha_full[y:y + h, x:x + w].astype(np.float32)
    if float(a.max()) <= 0.0:
        return dst
    src = fit_cover(ref.bled, w, h, anchor="top")
    tgt = dst[y:y + h, x:x + w]
    s_lab = cv2.cvtColor(src, cv2.COLOR_BGR2LAB).astype(np.float32)
    t_lab = cv2.cvtColor(tgt, cv2.COLOR_BGR2LAB).astype(np.float32)
    m = a > 0.5
    if int(m.sum()) > 16:
        lt = t_lab[..., 0]
        # half of the exposure difference + the original's soft illumination map (key-light side,
        # falloff); sharp internal edges of the old subject are deliberately NOT transferred
        exposure = 0.5 * (float(lt[m].mean()) - float(s_lab[..., 0][m].mean()))
        illum = cv2.GaussianBlur(lt, (0, 0), max(3.0, 0.12 * max(w, h)))
        illum_n = illum / max(1e-3, float(illum[m].mean()))
        s_lab[..., 0] = s_lab[..., 0] * (1.0 + shading * (illum_n - 1.0)) + exposure
    src = cv2.cvtColor(np.clip(s_lab, 0, 255).astype(np.uint8), cv2.COLOR_LAB2BGR)
    out = dst.copy()
    a3 = a[..., None]
    out[y:y + h, x:x + w] = (src.astype(np.float32) * a3 + tgt.astype(np.float32) * (1 - a3)).astype(np.uint8)
    return out


@dataclass
class SlotState:
    det: Det
    found: bool = True
    tpl: np.ndarray | None = None    # GrabCut matte (bbox-aligned) for subjects without a silhouette
    eyes: np.ndarray | None = None   # target eye centres, normalised to the face paste region
    hs: np.ndarray | None = None     # 18x8 hue/saturation table of the character (occlusion ownership)


def hs_hist(descriptor: Any) -> np.ndarray | None:
    """Hue x saturation part of the appearance descriptor as an 18x8 probability table."""
    d = np.asarray(descriptor if descriptor is not None else [], np.float32).ravel()
    if d.size < 144:
        return None
    h = d[:144].reshape(18, 8)
    s = float(h.sum())
    return h / s if s > 0 else None


def occlusion_keep(frame: np.ndarray, alpha: np.ndarray, slot: str, states: dict[str, SlotState]) -> np.ndarray:
    """Drop from a swap matte the pixels that belong to ANOTHER character overlapping this one.

    Where both mattes overlap, a pixel goes to the character whose hue/saturation table explains it
    clearly better - so whoever is visible in front keeps their pixels, whichever of the two is
    being swapped (no depth guess needed). Outside overlaps the matte is untouched."""
    me = states.get(slot)
    if me is None or me.hs is None:
        return alpha
    H, W = alpha.shape[:2]
    hsv = None
    theirs_mask = None
    for other, ost in states.items():
        if other == slot or ost.hs is None:
            continue
        if iou(expand_box(me.det.bbox, 1.15), expand_box(ost.det.bbox, 1.15)) <= 0.0:
            continue
        region = (alpha > 0.01) & (slot_alpha(ost, W, H) > 0.5)
        if not region.any():
            continue
        if hsv is None:
            hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        ys, xs = np.nonzero(region)
        hb = np.minimum(17, hsv[ys, xs, 0].astype(np.int32) * 18 // 180)
        sb = np.minimum(7, hsv[ys, xs, 1].astype(np.int32) * 8 // 256)
        theirs = ost.hs[hb, sb] > 1.5 * me.hs[hb, sb] + 0.002
        if theirs.any():
            if theirs_mask is None:
                theirs_mask = np.zeros((H, W), np.uint8)
            theirs_mask[ys[theirs], xs[theirs]] = 255
    if theirs_mask is None:
        return alpha
    g = max(1, int(round(0.004 * max(W, H))))
    theirs_mask = cv2.morphologyEx(theirs_mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    theirs_mask = cv2.dilate(theirs_mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * g + 1, 2 * g + 1)))
    keep = 1.0 - cv2.GaussianBlur(theirs_mask.astype(np.float32) / 255.0, (0, 0), max(1.0, g / 1.5))
    return alpha * keep


def slot_alpha(st: SlotState, W: int, H: int, grow: int = 0) -> np.ndarray:
    """Feathered subject matte; grow > 0 dilates it first so a swap also covers the old edge pixels."""
    if st.det.poly is None and st.tpl is not None:
        m = np.zeros((H, W), np.float32)
        x, y, w, h = clip_box(st.det.bbox, W, H)
        if w > 1 and h > 1:
            m[y:y + h, x:x + w] = cv2.resize(st.tpl, (w, h), interpolation=cv2.INTER_LINEAR).astype(np.float32) / 255.0
    else:
        m = region_mask(st.det, W, H).astype(np.float32) / 255.0
    if grow > 0:
        m = cv2.dilate(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * grow + 1, 2 * grow + 1)))
    return cv2.GaussianBlur(m, (0, 0), max(1.0, 0.006 * max(W, H) if grow == 0 else grow / 1.5))


def grabcut_template(frame: np.ndarray, bbox: Box) -> np.ndarray | None:
    H, W = frame.shape[:2]
    x, y, w, h = clip_box(bbox, W, H)
    if w < 16 or h < 16:
        return None
    X, Y = max(0, x - int(w * 0.15)), max(0, y - int(h * 0.1))
    X2, Y2 = min(W, x + w + int(w * 0.15)), min(H, y + h + int(h * 0.1))
    roi = frame[Y:Y2, X:X2].copy()
    mask = np.zeros(roi.shape[:2], np.uint8)
    try:
        cv2.grabCut(roi, mask, (x - X, y - Y, w, h), np.zeros((1, 65), np.float64),
                    np.zeros((1, 65), np.float64), 3, cv2.GC_INIT_WITH_RECT)
    except cv2.error:
        return None
    fg = np.where((mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD), 255, 0).astype(np.uint8)
    crop = fg[y - Y:y - Y + h, x - X:x - X + w]
    return crop if 0.05 < float(crop.mean()) / 255.0 < 0.98 else None


def prepare_background(bg: np.ndarray, frame: np.ndarray) -> np.ndarray:
    H, W = frame.shape[:2]
    fit = fit_cover(bg, W, H)
    return color_transfer(fit, frame, 0.35)


def render_frame(frame: np.ndarray, edits: list[dict], states: dict[str, SlotState],
                 refs: dict[str, PreparedRef], bg_fit: np.ndarray | None = None) -> np.ndarray:
    """Apply the shot's edits to one frame: background first, then identity/object swaps."""
    H, W = frame.shape[:2]
    out = frame.copy()
    if bg_fit is not None:
        fg = np.zeros((H, W), np.float32)
        for st in states.values():
            fg = np.maximum(fg, slot_alpha(st, W, H))
        a = fg[..., None]
        out = (out.astype(np.float32) * a + bg_fit.astype(np.float32) * (1 - a)).astype(np.uint8)
    for e in edits:
        if e["type"] == "background_swap":
            continue
        st = states.get(e["slot"])
        ref = refs.get(e["slot"])
        if st is None or ref is None:
            continue
        if e["type"] == "identity_swap" and st.det.face_bbox and ref.face is not None:
            out = paste_face(out, ref.face, st.det.face_bbox, ref.face_eyes, st.eyes)
        else:
            g = max(2, int(round(0.006 * max(W, H))))
            bx, by, bw, bh = st.det.bbox
            box = clip_box((bx - 2 * g, by - 2 * g, bw + 4 * g, bh + 4 * g), W, H)
            # ownership is judged on the SOURCE frame: earlier swaps must not change who owns a pixel
            alpha = occlusion_keep(frame, slot_alpha(st, W, H, grow=g), e["slot"], states)
            out = paste_subject(out, ref, box, alpha)
    return out


# ============================================================== stage 3: cloud keyframes
def gen_keyframe_gemini(model: str, prompt: str, source: bytes, refs: list[bytes], aspect: str) -> bytes:
    types = _genai_types()
    client = genai_client()
    resolve_model(client, [model])
    parts: list[Any] = [prompt, types.Part.from_bytes(data=source, mime_type=image_mime(source))]
    parts += [types.Part.from_bytes(data=r, mime_type=image_mime(r)) for r in refs]
    kwargs: dict[str, Any] = {"response_modalities": ["IMAGE", "TEXT"]}
    try:
        kwargs["image_config"] = types.ImageConfig(aspect_ratio=aspect)
    except Exception:  # noqa: BLE001 - older SDK without ImageConfig
        pass
    resp = client.models.generate_content(model=model, contents=parts,
                                          config=types.GenerateContentConfig(**kwargs))
    for cand in resp.candidates or []:
        for part in (cand.content.parts if cand.content else []) or []:
            data = getattr(getattr(part, "inline_data", None), "data", None)
            if data:
                return bytes(data)
    raise RemakeError(f"{model} returned no image (safety block or text-only answer)")


def gen_keyframe_openai(model: str, prompt: str, source: bytes, refs: list[bytes], size: str) -> bytes:
    key = secret("OPENAI_API_KEY")
    if not key:
        raise EngineUnavailable("OPENAI_API_KEY is not set")
    boundary = "----videoremake" + uuid.uuid4().hex
    fields = {"model": model, "prompt": prompt, "size": size, "quality": "high", "n": "1"}
    body = b"".join(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
                    for k, v in fields.items())
    for i, data in enumerate([source, *refs]):
        ext = _detect_image_ext(data)
        body += (f'--{boundary}\r\nContent-Disposition: form-data; name="image[]"; filename="img{i}{ext}"\r\n'
                 f"Content-Type: {MIME_BY_EXT[ext]}\r\n\r\n").encode() + data + b"\r\n"
    body += f"--{boundary}--\r\n".encode()
    req = urllib.request.Request("https://api.openai.com/v1/images/edits", data=body, headers={
        "Authorization": f"Bearer {key}", "Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(req, timeout=600) as resp:
            result = json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        raise RemakeError(f"{model} /v1/images/edits HTTP {exc.code}: "
                          f"{exc.read().decode('utf-8', 'replace')[:400]}") from exc
    except (urllib.error.URLError, OSError, ValueError) as exc:     # DNS, reset, timeout, bad JSON
        raise RemakeError(f"{model} /v1/images/edits: {type(exc).__name__}: {exc}") from exc
    try:
        return base64.b64decode(result["data"][0]["b64_json"])
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise RemakeError(f"{model}: unexpected response {str(result)[:300]}") from exc


def provider_call(what: str, fn: Any, *a: Any, **kw: Any) -> Any:
    """Run a provider/SDK call; ANY failure becomes RemakeError, so the per-keyframe / per-shot
    fallback really engages (SDK APIError, requests/httpx and socket errors used to escape it)."""
    try:
        return fn(*a, **kw)
    except RemakeError:
        raise
    except Exception as exc:  # noqa: BLE001 - provider boundary
        raise RemakeError(f"{what}: {type(exc).__name__}: {str(exc)[:400]}") from exc


def keyframe_canvas(image_model: str, W: int, H: int) -> tuple[int, int, str]:
    """(ratio w, ratio h, provider size/aspect argument) the image model will be asked for."""
    if image_model.startswith("gpt-image"):
        sw, sh = min(OPENAI_IMAGE_SIZES, key=lambda s: abs(math.log((s[0] / s[1]) / (W / float(H)))))
        return sw, sh, f"{sw}x{sh}"
    label = aspect_label(W, H, GEMINI_IMAGE_ASPECTS)
    n, d = label.split(":")
    return int(n), int(d), label


def pad_to_aspect(img: np.ndarray, aw: int, ah: int) -> tuple[np.ndarray, tuple[float, float, float, float]]:
    """Edge-replicate padding up to aw:ah; returns the canvas and the source rect in canvas fractions."""
    h, w = img.shape[:2]
    target = aw / float(ah)
    if abs(math.log((w / float(h)) / target)) < 0.002:
        return img, (0.0, 0.0, 1.0, 1.0)
    if w / float(h) > target:                       # too wide -> pad top and bottom
        nh = int(round(w / target))
        top = (nh - h) // 2
        canvas = cv2.copyMakeBorder(img, top, nh - h - top, 0, 0, cv2.BORDER_REPLICATE)
        return canvas, (0.0, top / float(nh), 1.0, h / float(nh))
    nw = int(round(h * target))                      # too tall -> pad left and right
    left = (nw - w) // 2
    canvas = cv2.copyMakeBorder(img, 0, 0, left, nw - w - left, cv2.BORDER_REPLICATE)
    return canvas, (left / float(nw), 0.0, w / float(nw), 1.0)


def crop_back(img: np.ndarray, rect: tuple[float, float, float, float], W: int, H: int) -> np.ndarray:
    gh, gw = img.shape[:2]
    x0, y0 = int(round(rect[0] * gw)), int(round(rect[1] * gh))
    x1, y1 = int(round((rect[0] + rect[2]) * gw)), int(round((rect[1] + rect[3]) * gh))
    sub = img[y0:max(y0 + 1, y1), x0:max(x0 + 1, x1)]
    return cv2.resize(sub, (W, H), interpolation=cv2.INTER_AREA if sub.shape[1] > W else cv2.INTER_LINEAR)


def generate_cloud_keyframe(image_model: str, prompt: str, source: bytes, refs: list[bytes],
                            W: int, H: int, out_stem: Path) -> Path:
    """Generated keyframe -> magic-checked file, exactly in the source frame geometry.

    The models only return a few canvases (gpt-image: 2:3 / 1:1 / 3:2). The source frame is padded
    to the closest one and the answer is cropped back, instead of a centre cover-crop that shifted
    and re-framed 9:16 Reels and 16:9 frames (the swapped hero near an edge could be cut off)."""
    src_img = cv2.imdecode(np.frombuffer(source, np.uint8), cv2.IMREAD_COLOR)
    if src_img is None:
        raise RemakeError("cannot decode the source frame for the keyframe request")
    aw, ah, arg = keyframe_canvas(image_model, W, H)
    canvas, rect = pad_to_aspect(src_img, aw, ah)
    padded = source if canvas is src_img else encode_image(canvas, ".png")
    if image_model.startswith("gpt-image"):
        data = provider_call(image_model, gen_keyframe_openai, image_model, prompt, padded, refs, arg)
    else:
        data = provider_call(image_model, gen_keyframe_gemini, image_model, prompt, padded, refs, arg)
    try:
        raw = save_image_bytes(data, out_stem.parent / (out_stem.name + "_raw.png"))
    except ValueError as exc:
        raise RemakeError(f"{image_model} returned bytes that are not an image ({exc})") from exc
    return imwrite(out_stem.with_suffix(".png"), crop_back(imread(raw), rect, W, H))


# ============================================================== stage 4: tracking for synthesis
def shift_box(box: Box, old_ref: Box | None, new_ref: Box | None) -> Box:
    if not old_ref or not new_ref:
        return box
    dx = center(new_ref)[0] - center(old_ref)[0]
    dy = center(new_ref)[1] - center(old_ref)[1]
    return (int(round(box[0] + dx)), int(round(box[1] + dy)), box[2], box[3])


def predict_det(anchors: list[tuple[int, Det]], idx: int, prev: SlotState | None = None) -> Det:
    """Subject geometry at frame idx: linear interpolation between sampled anchors (+ previous frame)."""
    before = [a for a in anchors if a[0] <= idx]
    after = [a for a in anchors if a[0] >= idx]
    if before and after:
        (f0, d0), (f1, d1) = before[-1], after[0]
        t = 0.0 if f1 == f0 else (idx - f0) / float(f1 - f0)
        box = lerp_box(d0.bbox, d1.bbox, t)
        fb = (lerp_box(d0.face_bbox, d1.face_bbox, t) if d0.face_bbox and d1.face_bbox
              else (d0.face_bbox or d1.face_bbox))
        base = d0 if t < 0.5 else d1
    else:
        base = (before[-1] if before else after[0])[1]
        box, fb = base.bbox, base.face_bbox
    if prev is not None and prev.found:
        box = lerp_box(prev.det.bbox, box, 0.5)
        if prev.det.face_bbox and fb:
            fb = lerp_box(prev.det.face_bbox, fb, 0.5)
    pdet = prev.det if (prev is not None and prev.det.poly is not None) else base
    poly = transform_poly(pdet.poly, pdet.bbox, box) if pdet.poly is not None else None
    return Det(base.kind, box, 0.0, fb, poly)


def shot_anchors(doc: dict, shot_id: str, slots: list[str]) -> dict[str, list[tuple[int, Det]]]:
    chars = {c["slot"]: c for c in doc["characters"]}
    out = {}
    for s in slots:
        aps = [(a["frame"], Det.from_json(a)) for a in chars[s]["appearances"] if a["shot"] == shot_id]
        if aps:
            out[s] = sorted(aps, key=lambda t: t[0])
    return out


def char_hs(doc: dict) -> dict[str, np.ndarray | None]:
    return {c["slot"]: hs_hist(c.get("descriptor")) for c in doc["characters"]}


def states_at(doc: dict, shot: dict, idx: int, slots: list[str]) -> dict[str, SlotState]:
    hs = char_hs(doc)
    return {s: SlotState(predict_det(a, idx), True, hs=hs.get(s))
            for s, a in shot_anchors(doc, shot["id"], slots).items()}


def _smooth(arr: np.ndarray, win: int = 5) -> np.ndarray:
    if len(arr) < 3:
        return arr
    pad = win // 2
    padded = np.pad(arr, ((pad, pad), (0, 0)), mode="edge")
    kern = np.ones(win) / win
    return np.stack([np.convolve(padded[:, j], kern, mode="valid") for j in range(arr.shape[1])], axis=1)


def track_slots(norm: Path, doc: dict, shot_slots: dict[str, list[str]]) -> dict[int, dict[str, SlotState]]:
    """Per-frame geometry of every needed slot: cheap per-frame detectors (Haar / colour contours)
    associated to the slot by position + overlap + appearance, anchor interpolation when missed.

    Pass ALL characters of an edited shot: the one-to-one assignment then cannot hand one
    character's detection to another, and a contour covering the predicted centres of 2+
    characters (they overlap / cross) is given to nobody - each keeps its own predicted silhouette."""
    src = doc["source"]
    W, H = src["width"], src["height"]
    diag = math.hypot(W, H)
    chars = {c["slot"]: c for c in doc["characters"]}
    descs = {s: np.asarray(c["descriptor"], np.float32) for s, c in chars.items()}
    hs = char_hs(doc)
    anchors = {sid: shot_anchors(doc, sid, slots) for sid, slots in shot_slots.items()}
    states: dict[int, dict[str, SlotState]] = {}
    prev: dict[str, SlotState] = {}
    cur = None
    for idx, frame in iter_frames(norm, W, H):
        shot = shot_of_frame(doc["shots"], idx)
        if shot["id"] != cur:
            prev, cur = {}, shot["id"]
        anc = anchors.get(shot["id"], {})
        slots = [s for s in shot_slots.get(shot["id"], []) if s in anc]
        if not slots:
            continue
        preds = {s: predict_det(anc[s], idx, prev.get(s)) for s in slots}
        cands: list[Det] = []
        face_hits: list[tuple[Box, float]] = []
        for s in slots:
            if chars[s]["has_face"]:
                ref = preds[s].face_bbox or preds[s].bbox
                face_hits += detect_faces_roi(frame, expand_box(ref, 2.6, 2.6), max(16, int(ref[3] * 0.55)))
        cands += [Det("face", head_box(fb, W, H), sc, fb) for fb, sc in nms(face_hits, 0.3)]
        if any(chars[s]["kind"] == "contour" for s in slots):
            cands += detect_contour_subjects(frame)
        pred_centers = [center(preds[s].bbox) for s in slots]
        merged = {ci for ci, c in enumerate(cands) if is_merged_blob(c, pred_centers)}
        cdesc = [appearance_descriptor(frame, c) for c in cands]
        pairs = []
        for s in slots:
            p = preds[s]
            for ci, c in enumerate(cands):
                if ci in merged:
                    continue
                if (c.kind == "face" and not chars[s]["has_face"]) or (c.kind == "contour" and chars[s]["kind"] != "contour"):
                    continue
                rb = p.face_bbox if (c.kind == "face" and p.face_bbox) else p.bbox
                cb = c.face_bbox if (c.kind == "face" and c.face_bbox) else c.bbox
                cd = math.dist(center(rb), center(cb)) / diag
                ov = iou(rb, cb)
                if cd > 0.2 and ov < 0.1:
                    continue
                pairs.append((cd + 0.5 * (1 - ov) + 0.6 * hellinger(descs[s], cdesc[ci]), s, ci))
        assigned: dict[str, int] = {}
        used: set[int] = set()
        for _, s, ci in sorted(pairs):
            if s not in assigned and ci not in used:
                assigned[s] = ci
                used.add(ci)
        fs: dict[str, SlotState] = {}
        for s in slots:
            p = preds[s]
            if s in assigned:
                c = cands[assigned[s]]
                if c.kind == "face":
                    body = c.bbox if chars[s]["kind"] == "face" else shift_box(p.bbox, p.face_bbox, c.face_bbox)
                    fs[s] = SlotState(Det(chars[s]["kind"], body, c.score, c.face_bbox, None), True, hs=hs.get(s))
                else:
                    fs[s] = SlotState(c, True, hs=hs.get(s))
            else:
                fs[s] = SlotState(p, False, hs=hs.get(s))
        states[idx] = fs
        prev = fs
    # temporal smoothing of box-only slots (silhouette slots follow their exact per-frame contour)
    for shot in doc["shots"]:
        for s in shot_slots.get(shot["id"], []):
            if s not in chars or chars[s]["kind"] == "contour":
                continue
            idxs = [i for i in range(shot["start_frame"], shot["end_frame"]) if s in states.get(i, {})]
            if len(idxs) < 3:
                continue
            boxes = _smooth(np.array([states[i][s].det.bbox for i in idxs], np.float32))
            for i, b in zip(idxs, boxes):
                d = states[i][s].det
                nb = tuple(int(round(v)) for v in b)
                d.face_bbox = shift_box(d.face_bbox, d.bbox, nb) if d.face_bbox else None  # type: ignore[arg-type]
                d.bbox = nb  # type: ignore[assignment]
    return states


def keyframe_template(work: Path, doc: dict, shot: dict, slot: str) -> np.ndarray | None:
    char = next(c for c in doc["characters"] if c["slot"] == slot)
    ap = nearest_appearance(char, shot["id"], shot["keyframe_frame"])
    if ap is None:
        return None
    return grabcut_template(imread(work / shot["keyframe"]), tuple(ap["bbox"]))  # type: ignore[arg-type]


def keyframe_eyes(work: Path, doc: dict, shot: dict, slot: str) -> np.ndarray | None:
    """One eye-alignment target per (shot, slot) from the keyframe - stable, no per-frame jitter."""
    char = next(c for c in doc["characters"] if c["slot"] == slot)
    ap = nearest_appearance(char, shot["id"], shot["keyframe_frame"])
    if ap is None or not ap.get("face_bbox"):
        return None
    return face_eyes_norm(imread(work / shot["keyframe"]), tuple(ap["face_bbox"]))  # type: ignore[arg-type]


def attach_eyes(edits: list[dict], states: dict[str, SlotState], cache: dict, key_prefix: str,
                compute: Any) -> None:
    for e in edits:
        st = states.get(e["slot"]) if e.get("slot") else None
        if e["type"] == "identity_swap" and st is not None and st.det.face_bbox:
            key = (key_prefix, e["slot"])
            if key not in cache:
                cache[key] = compute(e["slot"])
            st.eyes = cache[key]


def render_local_video(norm: Path, doc: dict, plan: dict, refs: dict[str, PreparedRef], bg: np.ndarray | None,
                       states: dict[int, dict[str, SlotState]], out: Path, work: Path) -> Path:
    """ffmpeg-preview engine: deterministic per-frame swap, motion/camera come from the source frames."""
    src = doc["source"]
    W, H = src["width"], src["height"]
    writer = FrameWriter(out, W, H, fps_arg(src))
    pshots = {s["id"]: s for s in plan["shots"]}
    bg_cache: dict[str, np.ndarray] = {}
    tpl_cache: dict[tuple[str, str], np.ndarray | None] = {}
    eye_cache: dict[tuple[str, str], np.ndarray | None] = {}
    try:
        for idx, frame in iter_frames(norm, W, H):
            shot = shot_of_frame(doc["shots"], idx)
            ps = pshots[shot["id"]]
            if ps["passthrough"]:
                writer.write(frame)
                continue
            fstates = states.get(idx, {})
            attach_eyes(ps["edits"], fstates, eye_cache, shot["id"],
                        lambda slot, _shot=shot: keyframe_eyes(work, doc, _shot, slot))
            bg_fit = None
            if bg is not None and ps["bg_swap"]:
                if shot["id"] not in bg_cache:
                    bg_cache[shot["id"]] = prepare_background(bg, frame)
                bg_fit = bg_cache[shot["id"]]
                for slot, st in fstates.items():
                    if st.det.poly is None:
                        key = (shot["id"], slot)
                        if key not in tpl_cache:
                            tpl_cache[key] = keyframe_template(work, doc, shot, slot)
                        st.tpl = tpl_cache[key]
            writer.write(render_frame(frame, ps["edits"], fstates, refs, bg_fit))
    except BaseException:
        writer.abort()
        raise
    return writer.close()


# ============================================================== stage 4: engines
def _jwt_days_left(token: str) -> float | None:
    try:
        payload = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        return (float(claims["exp"]) - time.time()) / 86400.0
    except (IndexError, KeyError, ValueError, TypeError):
        return None


def load_runway_module() -> Any:
    if not RUNWAY_CLIENT_PATH.is_file():
        raise EngineUnavailable(f"runway_client.py not found: {RUNWAY_CLIENT_PATH}")
    import importlib.util
    spec = importlib.util.spec_from_file_location("video_remake_runway_client", RUNWAY_CLIENT_PATH)
    if spec is None or spec.loader is None:
        raise EngineUnavailable(f"cannot import {RUNWAY_CLIENT_PATH}")
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except SystemExit as exc:
        raise EngineUnavailable(f"runway_client.py aborted on import ({exc}): pip install python-dotenv requests") from exc
    return mod


def _http_json(url: str, data: bytes | None = None, timeout: float = 10.0,
               headers: dict[str, str] | None = None) -> Any:
    hdrs = headers or ({"Content-Type": "application/json"} if data is not None else {})
    req = urllib.request.Request(url, data=data, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        raise RemakeError(f"HTTP {exc.code} {url}: {exc.read().decode('utf-8', 'replace')[:600]}") from exc
    return json.loads(body) if body.strip() else None


def comfy_preflight() -> dict:
    res: dict[str, Any] = {"engine": "comfy", "ok": False, "server": COMFY_URL, "comfy_dir": str(COMFY_DIR),
                           "installed": (COMFY_DIR / "main.py").is_file()}
    try:
        _http_json(f"{COMFY_URL}/system_stats", timeout=3)
    except Exception as exc:  # noqa: BLE001
        res["reason"] = (f"ComfyUI server not reachable at {COMFY_URL} ({type(exc).__name__}); start it: "
                         f'python "{COMFY_DIR / "main.py"}" --listen 127.0.0.1 --port 8188')
        return res
    try:
        if "WanVaceToVideo" not in (_http_json(f"{COMFY_URL}/object_info/WanVaceToVideo") or {}):
            res["reason"] = "ComfyUI has no WanVaceToVideo node - update ComfyUI"
            return res
        unets = _http_json(f"{COMFY_URL}/models/diffusion_models") or []
        encoders = _http_json(f"{COMFY_URL}/models/text_encoders") or []
        vaes = _http_json(f"{COMFY_URL}/models/vae") or []
    except RemakeError as exc:
        res["reason"] = f"ComfyUI API error: {exc}"
        return res
    unet = next((u for u in WAN_VACE_UNETS if u in unets), None)
    missing = [name for name, ok in ((f"{WAN_VACE_UNETS[0]} (or {WAN_VACE_UNETS[1]})", unet),
                                     (WAN_TEXT_ENCODER, WAN_TEXT_ENCODER in encoders),
                                     (WAN_VAE, WAN_VAE in vaes)) if not ok]
    if missing:
        res["reason"] = (f"missing models: {', '.join(missing)} -> {COMFY_DIR}\\models\\"
                         "(diffusion_models | text_encoders | vae)")
        return res
    try:
        lp = "LivePortraitProcess" in (_http_json(f"{COMFY_URL}/object_info/LivePortraitProcess") or {})
    except RemakeError:
        lp = False
    res.update(ok=True, unet=unet, liveportrait=lp, reason="ComfyUI live, Wan2.1-VACE models present")
    return res


def engine_preflight(name: str, *, online: bool = False) -> dict:
    """Can this engine run right now? Offline checks by default; online = free metadata calls only."""
    try:
        if name == "ffmpeg-preview":
            _bin("ffmpeg")
            _bin("ffprobe")
            return {"engine": name, "ok": True, "reason": "local OpenCV + ffmpeg, zero cloud cost"}
        if name == "comfy":
            return comfy_preflight()
        if name == "veo":
            if not (secret("GOOGLE_API_KEY") or secret("GEMINI_API_KEY")):
                raise EngineUnavailable("GOOGLE_API_KEY is not set")
            if not online:
                return {"engine": name, "ok": True, "verified": False,
                        "reason": "key present; model availability is checked online (models.get) before spend"}
            model = resolve_model(genai_client(), [VEO_FAST_MODEL, VEO_FULL_MODEL])
            return {"engine": name, "ok": True, "verified": True, "model": model, "reason": "models.get ok"}
        if name == "seedance":
            tok = secret("RUNWAY_JWT")
            if not tok:
                raise EngineUnavailable("RUNWAY_JWT is not set")
            days = _jwt_days_left(tok)
            if days is not None and days <= 0:
                raise EngineUnavailable(f"RUNWAY_JWT expired {int(-days)} day(s) ago - refresh it from "
                                        "app.runwayml.com localStorage RW_USER_TOKEN (runway_client.py token-status)")
            if not RUNWAY_CLIENT_PATH.is_file():
                raise EngineUnavailable(f"runway_client.py not found: {RUNWAY_CLIENT_PATH}")
            res = {"engine": name, "ok": True, "verified": False, "token_days_left": None if days is None else round(days, 1),
                   "reason": "token valid offline; paid plan is checked by runway_client.py profile"}
            if online:
                prof = load_runway_module().RunwayClient().profile()
                res.update(verified=True, profile_keys=sorted(prof)[:8] if isinstance(prof, dict) else None)
            return res
        raise EngineUnavailable(f"unknown engine {name}")
    except RemakeError as exc:
        return {"engine": name, "ok": False, "reason": str(exc)}


def resolve_engine(requested: str, *, dry_run: bool, allow_spend: bool) -> tuple[str, list[dict]]:
    online = not dry_run
    if requested != "auto":
        return requested, [engine_preflight(requested, online=online)]
    order = (["seedance", "veo"] if allow_spend else []) + ["comfy", "ffmpeg-preview"]
    trail = []
    for eng in order:
        pf = engine_preflight(eng, online=online)
        trail.append(pf)
        if pf["ok"]:
            return eng, trail
    return "ffmpeg-preview", trail


def split_segments(start: int, end: int, fps: float, max_sec: float) -> list[tuple[int, int]]:
    n = end - start
    max_frames = max(1, int(max_sec * fps))
    parts = max(1, math.ceil(n / float(max_frames)))
    edges = [start + round(k * n / parts) for k in range(parts + 1)]
    return [(edges[k], edges[k + 1]) for k in range(parts) if edges[k + 1] > edges[k]]


def gen_seedance(prompt: str, first: Path, last: Path | None, seconds: float, aspect: str,
                 resolution: str, out_raw: Path, name: str) -> Path:
    mod = load_runway_module()
    client = mod.RunwayClient()
    dur = int(min(30, max(4, math.ceil(seconds))))
    task = client.generate_seedance(prompt=prompt, image_path=str(first),
                                    end_image_path=str(last) if last else None, duration=dur,
                                    aspect_ratio=aspect, resolution=resolution, generate_audio=False,
                                    wait=True, name=name)
    if task.get("status") != "SUCCEEDED":
        raise RemakeError(f"Seedance task {task.get('id')} -> {task.get('status')}: "
                          f"{task.get('error') or task.get('failureReason') or ''}")
    urls = client.list_artifacts(task)
    if not urls:
        raise RemakeError(f"Seedance task {task.get('id')} has no artifacts")
    client.download(urls[0], str(out_raw))
    return out_raw


def gen_veo(prompt: str, first: bytes, last: bytes | None, seconds: float, aspect: str, out_raw: Path) -> Path:
    from google.genai import types  # type: ignore
    client = genai_client()
    model = resolve_model(client, [VEO_FAST_MODEL, VEO_FULL_MODEL])
    dur = next((d for d in VEO_DURATIONS if d >= seconds), VEO_DURATIONS[-1])
    cfg: dict[str, Any] = {"aspect_ratio": aspect, "duration_seconds": dur, "number_of_videos": 1,
                           "negative_prompt": NEGATIVE_PROMPT}
    if last:
        cfg["last_frame"] = types.Image(image_bytes=last, mime_type=image_mime(last))
        cfg["duration_seconds"] = 8
    op = client.models.generate_videos(model=model, prompt=prompt,
                                       image=types.Image(image_bytes=first, mime_type=image_mime(first)),
                                       config=types.GenerateVideosConfig(**cfg))
    t0 = time.time()
    while not op.done:
        if time.time() - t0 > 1500:
            raise RemakeError("Veo: no result in 25 min (operation still running server-side)")
        time.sleep(10)
        op = client.operations.get(op)
    if op.error:
        raise RemakeError(f"Veo error: {op.error}")
    vids = getattr(op.response, "generated_videos", None)
    if not vids:
        raise RemakeError("Veo returned no video (safety filter?)")
    client.files.download(file=vids[0].video)
    vids[0].video.save(str(out_raw))
    return out_raw


def wan_size(W: int, H: int) -> tuple[int, int]:
    k = WAN_LONG_SIDE / float(max(W, H))
    return (max(16, int(round(W * k / 16.0)) * 16), max(16, int(round(H * k / 16.0)) * 16))


def build_vace_workflow(*, control_video: str, mask_video: str, reference_image: str, positive: str,
                        negative: str, width: int, height: int, length: int, seed: int,
                        unet: str = WAN_VACE_UNETS[0], steps: int = 20, cfg: float = 6.0,
                        shift: float = 8.0, strength: float = 1.0, prefix: str = "video_remake/vace") -> dict:
    """ComfyUI API-format graph: Wan2.1-VACE masked character swap (core nodes of ComfyUI 0.44)."""
    return {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": unet, "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": WAN_TEXT_ENCODER, "type": "wan", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": WAN_VAE}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"text": positive, "clip": ["2", 0]}},
        "5": {"class_type": "CLIPTextEncode", "inputs": {"text": negative, "clip": ["2", 0]}},
        "6": {"class_type": "LoadVideo", "inputs": {"file": control_video}},
        "7": {"class_type": "GetVideoComponents", "inputs": {"video": ["6", 0]}},
        "8": {"class_type": "LoadVideo", "inputs": {"file": mask_video}},
        "9": {"class_type": "GetVideoComponents", "inputs": {"video": ["8", 0]}},
        "10": {"class_type": "ImageToMask", "inputs": {"image": ["9", 0], "channel": "red"}},
        "11": {"class_type": "LoadImage", "inputs": {"image": reference_image}},
        "12": {"class_type": "WanVaceToVideo", "inputs": {
            "positive": ["4", 0], "negative": ["5", 0], "vae": ["3", 0], "width": width, "height": height,
            "length": length, "batch_size": 1, "strength": strength, "control_video": ["7", 0],
            "control_masks": ["10", 0], "reference_image": ["11", 0]}},
        "13": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["1", 0], "shift": shift}},
        "14": {"class_type": "KSampler", "inputs": {
            "model": ["13", 0], "seed": seed, "steps": steps, "cfg": cfg, "sampler_name": "uni_pc",
            "scheduler": "simple", "positive": ["12", 0], "negative": ["12", 1], "latent_image": ["12", 2],
            "denoise": 1.0}},
        "15": {"class_type": "TrimVideoLatent", "inputs": {"samples": ["14", 0], "trim_amount": ["12", 3]}},
        "16": {"class_type": "VAEDecode", "inputs": {"samples": ["15", 0], "vae": ["3", 0]}},
        "17": {"class_type": "SaveImage", "inputs": {"images": ["16", 0], "filename_prefix": prefix}},
    }


def comfy_upload(path: Path, name: str) -> str:
    boundary = "----videoremake" + uuid.uuid4().hex
    head = "".join(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'
                   for k, v in (("subfolder", "video_remake"), ("type", "input"), ("overwrite", "true")))
    body = (head + f'--{boundary}\r\nContent-Disposition: form-data; name="image"; filename="{name}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n").encode() + path.read_bytes() + \
        f"\r\n--{boundary}--\r\n".encode()
    resp = _http_json(f"{COMFY_URL}/upload/image", data=body, timeout=180,
                      headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    sub = (resp or {}).get("subfolder") or ""
    return f"{sub}/{resp['name']}" if sub else resp["name"]


def comfy_run(workflow: dict, timeout: float = 3600.0) -> list[np.ndarray]:
    res = _http_json(f"{COMFY_URL}/prompt", timeout=30,
                     data=json.dumps({"prompt": workflow, "client_id": uuid.uuid4().hex}).encode("utf-8"))
    if not isinstance(res, dict) or not res.get("prompt_id"):
        raise RemakeError(f"ComfyUI /prompt answered without prompt_id: {str(res)[:300]}")
    if res.get("node_errors"):
        raise RemakeError(f"ComfyUI rejected the workflow: {json.dumps(res['node_errors'])[:600]}")
    pid, t0 = res["prompt_id"], time.time()
    while time.time() - t0 < timeout:
        hist = _http_json(f"{COMFY_URL}/history/{pid}", timeout=30) or {}
        entry = hist.get(pid)
        if entry:
            st = entry.get("status") or {}
            if st.get("status_str") == "error":
                raise RemakeError(f"ComfyUI execution error: {json.dumps(st.get('messages'))[:600]}")
            images = [im for out in (entry.get("outputs") or {}).values() for im in out.get("images", [])]
            if images or st.get("completed"):
                frames = []
                for im in sorted(images, key=lambda d: d["filename"]):
                    q = urllib.parse.urlencode({"filename": im["filename"], "subfolder": im.get("subfolder", ""),
                                                "type": im.get("type", "output")})
                    with urllib.request.urlopen(f"{COMFY_URL}/view?{q}", timeout=120) as resp:
                        img = cv2.imdecode(np.frombuffer(resp.read(), np.uint8), cv2.IMREAD_COLOR)
                    if img is None:
                        raise RemakeError(f"ComfyUI output {im['filename']} is not a decodable image")
                    frames.append(img)
                if not frames:
                    raise RemakeError("ComfyUI finished without output images")
                return frames
        time.sleep(3)
    raise RemakeError(f"ComfyUI prompt {pid} did not finish in {timeout:.0f}s")


def vace_control(frame: np.ndarray, alpha: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """VACE inputs for one frame: subject region greyed + its Canny edges (pose/motion), mask = region."""
    m = cv2.dilate((alpha > 0.3).astype(np.uint8) * 255, np.ones((9, 9), np.uint8))
    ctrl = frame.copy()
    edges = cv2.Canny(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), 80, 160)
    ctrl[m > 0] = 128
    ctrl[(m > 0) & (edges > 0)] = 255
    return ctrl, cv2.cvtColor(m, cv2.COLOR_GRAY2BGR)


def vace_positive(edit: dict, ctx: dict) -> str:
    return (f"the {edit['category']} from the reference image with exactly its look, performing the same "
            f"pose and motion as in the control video, {ctx['lighting']['label']}, {ctx['camera']['label']}, "
            "seamless with the untouched background, photorealistic, consistent identity in every frame")


def comfy_shot(norm: Path, doc: dict, shot: dict, ps: dict, refs: dict[str, PreparedRef],
               bg: np.ndarray | None, work: Path, seed: int) -> Path:
    """Wan2.1-VACE pass per edited slot (one reference per pass), chained; returns a 16 fps raw clip."""
    src = doc["source"]
    W, H, fps = src["width"], src["height"], float(src["fps"])
    tw, th = wan_size(W, H)
    pf = comfy_preflight()
    if not pf["ok"]:
        raise EngineUnavailable(pf["reason"])
    n_src = shot["end_frame"] - shot["start_frame"]
    n_out = max(1, int(round(n_src / fps * WAN_FPS)))
    src_idx = [shot["start_frame"] + min(n_src - 1, int(round(k * fps / WAN_FPS))) for k in range(n_out)]
    frames = grab_frames(norm, {"width": W, "height": H}, sorted(set(src_idx)))
    slots = shot["characters"]
    states = {i: states_at(doc, shot, i, slots) for i in set(src_idx)}
    seq = [frames[i] for i in src_idx]
    if ps["bg_swap"] and bg is not None:
        fit = prepare_background(bg, seq[0])
        seq = [render_frame(f, [], states[i], refs, fit) for f, i in zip(seq, src_idx)]
    cdir = work / "comfy"
    for e in [e for e in ps["edits"] if e["type"] != "background_swap"]:
        ref_path = imwrite(cdir / f"{shot['id']}_{e['slot']}_ref.png", refs[e["slot"]].image)
        ref_name = comfy_upload(ref_path, ref_path.name)
        out_seq: list[np.ndarray] = []
        for k, s0 in enumerate(range(0, len(seq), WAN_MAX_FRAMES)):
            seg, seg_idx = seq[s0:s0 + WAN_MAX_FRAMES], src_idx[s0:s0 + WAN_MAX_FRAMES]
            L = len(seg)
            Lw = ((L - 1 + 3) // 4) * 4 + 1
            stem = f"{shot['id']}_{e['slot']}_seg{k}"
            with FrameWriter(cdir / f"{stem}_control.mp4", tw, th, str(WAN_FPS)) as cw, \
                    FrameWriter(cdir / f"{stem}_mask.mp4", tw, th, str(WAN_FPS)) as mw:
                for j in range(Lw):
                    f, i = seg[min(j, L - 1)], seg_idx[min(j, L - 1)]
                    st = states[i].get(e["slot"])
                    alpha = occlusion_keep(f, slot_alpha(st, W, H), e["slot"], states[i]) if st \
                        else np.zeros((H, W), np.float32)
                    ctrl, mask = vace_control(f, alpha)
                    cw.write(cv2.resize(ctrl, (tw, th), interpolation=cv2.INTER_AREA))
                    mw.write(cv2.resize(mask, (tw, th), interpolation=cv2.INTER_NEAREST))
                ctrl_path, mask_path = cw.close(), mw.close()
            ctrl_name = comfy_upload(ctrl_path, f"{stem}_control.mp4")
            mask_name = comfy_upload(mask_path, f"{stem}_mask.mp4")
            wf = build_vace_workflow(control_video=ctrl_name, mask_video=mask_name, reference_image=ref_name,
                                     positive=vace_positive(e, ps["analysis"]), negative=NEGATIVE_PROMPT,
                                     width=tw, height=th, length=Lw, seed=seed + k,
                                     unet=pf.get("unet") or WAN_VACE_UNETS[0], prefix=f"video_remake/{stem}")
            write_json(cdir / f"{stem}_workflow_api.json", wf)
            log(f"comfy: {stem} ({Lw} frames {tw}x{th}) queued")
            out_seq += [cv2.resize(fr, (W, H), interpolation=cv2.INTER_LINEAR) for fr in comfy_run(wf)[:L]]
        seq = out_seq
    raw = work / "clips" / f"{shot['id']}_comfy_raw.mp4"
    with FrameWriter(raw, W, H, str(WAN_FPS)) as writer:
        for f in seq:
            writer.write(f)
        return writer.close()


# ============================================================== stage 5: assembly + QA
def conform_clip(raw: Path, out: Path, frames: int, rate: str, W: int, H: int, *, stretch: bool = False) -> Path:
    """Generated clip -> exact shot length / size / fps, square pixels.

    stretch=False (default): real-time motion is kept - the clip is trimmed (or clone-padded) to the
    shot. stretch=True: the clip's whole timeline is mapped onto the shot (first->last keyframe
    interpolation, Wan's 16 fps resample)."""
    fps = _rate(rate) or 30.0
    if frames < 1:
        raise RemakeError(f"conform_clip: empty target ({frames} frames)")
    vf = [f"scale={W}:{H}:force_original_aspect_ratio=increase", f"crop={W}:{H}", "setsar=1"]
    if stretch:
        rdur = float(media_info(raw).get("duration") or 0.0) or frames / fps
        vf.append(f"setpts={(frames / fps) / max(0.04, rdur):.6f}*PTS")
    vf += [f"fps={rate}", "tpad=stop_mode=clone:stop_duration=2", "format=yuv420p"]
    _run([_bin("ffmpeg"), "-y", "-v", "error", "-nostdin", "-i", raw, "-vf", ",".join(vf), "-frames:v", frames,
          "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", out])
    return out


def extract_clip(video: Path, out: Path, a: int, b: int, rate: str) -> Path:
    _run([_bin("ffmpeg"), "-y", "-v", "error", "-nostdin", "-i", video, "-vf",
          f"select='between(n,{a},{b - 1})',setpts=N/FRAME_RATE/TB,setsar=1,format=yuv420p", "-frames:v", b - a,
          "-r", rate, "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", out])
    return out


def concat_clips(clips: list[Path], out: Path) -> Path:
    lst = out.parent / (out.stem + "_concat.txt")
    lst.write_text("".join("file '" + str(Path(c).resolve()).replace("\\", "/").replace("'", "'\\''") + "'\n"
                           for c in clips), encoding="utf-8")
    _run([_bin("ffmpeg"), "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", out])
    return out


def remux_audio(video_only: Path, audio: Path | None, out: Path) -> Path:
    """Final delivery encode + original soundtrack, the VIDEO decides the length:
    -map 0:v -map 1:a? -af apad -shortest (a shorter soundtrack used to cut the video at its end;
    apad fills silence, a longer one is cut by -shortest)."""
    out.parent.mkdir(parents=True, exist_ok=True)
    if Path(out).resolve() == Path(video_only).resolve():
        raise RemakeError(f"remux_audio: output {out} would overwrite its own input")
    cmd: list[Any] = [_bin("ffmpeg"), "-y", "-v", "error", "-nostdin", "-i", video_only]
    if audio is not None and audio.is_file():
        cmd += ["-i", audio, "-map", "0:v", "-map", "1:a?", "-af", "apad", "-c:a", "aac", "-b:a", "192k",
                "-shortest"]
    else:
        cmd += ["-map", "0:v"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast", "-crf", "18"]
    if Path(out).suffix.lower() in (".mp4", ".mov", ".m4v"):
        cmd += ["-movflags", "+faststart"]       # mp4-family muxer option only
    _run(cmd + [out], timeout=3600)
    return out


def qa_validate(out: Path, expected_duration: float, expect_audio: bool, W: int, H: int) -> dict:
    info = media_info(out)
    checks: list[dict] = []

    def chk(name: str, ok: bool, detail: Any) -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    chk("video_stream_h264", info["has_video"] and info.get("video_codec") == "h264", info.get("video_codec"))
    chk("pix_fmt_yuv420p", info.get("pix_fmt") == "yuv420p", info.get("pix_fmt"))
    chk("resolution", (info.get("width"), info.get("height")) == (W, H), f"{info.get('width')}x{info.get('height')}")
    chk("even_dimensions", not (int(info.get("width") or 1) % 2 or int(info.get("height") or 1) % 2),
        f"{info.get('width')}x{info.get('height')}")
    chk("square_pixels", abs(float(info.get("sar") or 1.0) - 1.0) <= 0.01, info.get("sar_raw") or "1:1")
    tol = max(0.25, 0.03 * expected_duration)
    chk("duration", abs(info["duration"] - expected_duration) <= tol,
        f"{info['duration']}s vs source {expected_duration:.3f}s (tolerance {tol:.2f}s)")
    if expect_audio:
        chk("audio_stream", info["has_audio"], info.get("audio_codec"))
    try:
        cp = subprocess.run([_bin("ffmpeg"), "-v", "error", "-nostdin", "-i", str(out), "-f", "null", "-"],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=1800)
        err = cp.stderr.decode("utf-8", "replace").strip()
        chk("decodes_cleanly", cp.returncode == 0 and not err, err[:300] or "ffmpeg -f null: no errors")
    except subprocess.TimeoutExpired:
        chk("decodes_cleanly", False, "ffmpeg -f null timed out after 1800 s")
    return {"ok": all(c["ok"] for c in checks), "checks": checks, "probe": info}


def render_compare_sheet(rows: list[tuple[str, np.ndarray, np.ndarray]], out: Path, title: str) -> Path:
    tw, th = 560, 420
    width = 2 * tw + 48
    blocks = [np.full((54, width, 3), (18, 18, 22), np.uint8)]
    _label(blocks[0], title, (16, 36), (255, 255, 255), 0.62, 2)
    for label, a, b in rows:
        ta, *_ = _fit(a, tw, th)
        tb, *_ = _fit(b, tw, th)
        row = np.full((th + 40, width, 3), (18, 18, 22), np.uint8)
        row[34:34 + th, 16:16 + tw] = ta
        row[34:34 + th, 32 + tw:32 + 2 * tw] = tb
        _label(row, f"{label}  original", (16, 24), (220, 220, 220), 0.55, 1)
        _label(row, f"{label}  remake", (32 + tw, 24), (0, 220, 255), 0.55, 1)
        blocks.append(row)
    return imwrite(out, np.vstack(blocks))


# ============================================================== remake orchestration
def check_ref_image(p: Path) -> str:
    with open(p, "rb") as fh:
        head = fh.read(64)
    try:
        ext = _detect_image_ext(head)
    except ValueError as exc:
        raise RemakeError(f"{p}: not a JPEG/PNG/WEBP/GIF image ({exc})") from exc
    if p.suffix.lower().replace(".jpeg", ".jpg") != ext:
        log(f"note: {p.name} actually contains {ext} data - decoded by content, not by extension")
    return ext


def parse_slot_args(values: list[str] | None, flag: str) -> dict[str, Path]:
    out: dict[str, Path] = {}
    for v in values or []:
        if "=" not in v:
            raise RemakeError(f"{flag} expects SLOT=IMAGE (e.g. char_1=hero.jpg), got {v!r}")
        slot, _, raw = v.partition("=")
        slot, p = slot.strip(), Path(raw.strip().strip('"')).expanduser()
        if not re.fullmatch(r"[A-Za-z]+_\d+", slot):
            raise RemakeError(f"{flag}: bad slot name {slot!r} (expected char_N from characters_sheet.png)")
        if slot in out:
            raise RemakeError(f"{flag}: slot {slot} given twice")
        if not p.is_file():
            raise RemakeError(f"{flag} {slot}: image not found: {p}")
        check_ref_image(p)
        out[slot] = p.resolve()
    return out


def load_or_detect(args: argparse.Namespace, work: Path) -> tuple[dict, bool]:
    cj = work / "characters.json"
    if cj.is_file() and not getattr(args, "redetect", False):
        doc = load_characters(work)
        src = doc.get("source", {})
        ok = src.get("key") == source_key(args.video) and (work / src.get("normalized", "source_norm.mp4")).is_file()
        if ok and not is_url(args.video):
            ok = file_fingerprint(Path(args.video).expanduser().resolve()) == src.get("fingerprint")
        if ok:
            log(f"stage 2: reuse {cj}")
            return doc, False
        log("stage 2: characters.json belongs to another/changed source -> re-detect")
    doc = run_detect(args.video, work, max_shots=args.max_shots, vlm=args.vlm, vlm_model=args.vlm_model,
                     max_side=args.max_side, allow_cloud=not args.dry_run)
    return doc, True


def category_of(ch: dict) -> str:
    """Category pasted into the surgical prompt: only the whitelisted VLM values (also for a
    characters.json written before the VLM answer was validated), else from the detector kind."""
    cat = str((ch.get("vlm") or {}).get("category") or "").strip().lower()
    if cat in VLM_CATEGORIES:
        return cat
    return "person" if ch["kind"] in ("face", "person") else "character"


def engine_request(engine: str, shot: dict, W: int, H: int, fps: float, args: argparse.Namespace) -> dict:
    if engine == "seedance":
        segs = split_segments(shot["start_frame"], shot["end_frame"], fps, ENGINE_MAX_SECONDS["seedance"])
        return {"engine": engine, "mode": "keyframe: swapped first frame" + (" + swapped end frame" if args.lock_end_frame else ""),
                "segments": [{"frames": [a, b], "duration": int(min(30, max(4, math.ceil((b - a) / fps))))} for a, b in segs],
                "aspect_ratio": aspect_label(W, H, ("21:9", "16:9", "4:3", "1:1", "3:4", "9:16")),
                "resolution": args.resolution, "generate_audio": False,
                "motion_reference": "VLM/OpenCV-extracted camera + subject trajectory in motion_prompt "
                                    "(Seedance 2.5 Edit/Reference-video API slugs are unverified)"}
    if engine == "veo":
        segs = split_segments(shot["start_frame"], shot["end_frame"], fps, ENGINE_MAX_SECONDS["veo"])
        return {"engine": engine, "model": f"{VEO_FAST_MODEL} (fallback {VEO_FULL_MODEL})",
                "segments": [{"frames": [a, b], "duration_seconds": 8 if args.lock_end_frame else
                              next((d for d in VEO_DURATIONS if d >= (b - a) / fps), 8)} for a, b in segs],
                "aspect_ratio": "9:16" if H > W else "16:9", "last_frame": bool(args.lock_end_frame)}
    if engine == "comfy":
        tw, th = wan_size(W, H)
        n_out = max(1, int(round(shot["duration"] * WAN_FPS)))
        return {"engine": engine, "pipeline": "Wan2.1-VACE masked swap, one reference per pass (chained)",
                "size": [tw, th], "fps": WAN_FPS, "frames": n_out, "segments": math.ceil(n_out / WAN_MAX_FRAMES),
                "workflow_template": f"comfy/{shot['id']}_workflow_api.json",
                "liveportrait": "optional expression pass, only if ComfyUI-LivePortraitKJ is installed"}
    return {"engine": "ffmpeg-preview", "local": True, "cloud_cost": 0}


def plan_estimates(engine: str, shots_plan: list[dict], args: argparse.Namespace) -> dict:
    edited = [s for s in shots_plan if not s["passthrough"]]
    est: dict[str, Any] = {"edited_shots": len(edited), "passthrough_shots": len(shots_plan) - len(edited),
                           "edited_seconds": round(sum(s["duration"] for s in edited), 2)}
    if engine == "seedance":
        billed = sum(seg["duration"] for s in edited for seg in s["engine_request"]["segments"])
        est.update(seedance_seconds_billed=billed,
                   seedance_credits_estimate=billed * SEEDANCE_CREDITS_PER_SEC[args.resolution],
                   note="rate from config/models.md (09.09.2026); check runway_client.py estimate before a batch")
    elif engine == "veo":
        est["veo_seconds_billed"] = sum(seg["duration_seconds"] for s in edited for seg in s["engine_request"]["segments"])
    else:
        est["cloud_cost"] = 0
    if engine in CLOUD_ENGINES:
        segs = sum(len(s["engine_request"]["segments"]) for s in edited)
        est["keyframe_images"] = segs * (2 if args.lock_end_frame else 1)
    return est


def build_plan(doc: dict, work: Path, swaps: dict[str, Path], objs: dict[str, Path], bg_path: Path | None,
               engine: str, trail: list[dict], args: argparse.Namespace) -> dict:
    """Stage 3 plan: per-shot surgical spec synthesised from the footage (no user prompt)."""
    src = doc["source"]
    W, H, fps = src["width"], src["height"], float(src["fps"])
    chars = {c["slot"]: c for c in doc["characters"]}
    edit_slots = {**{s: ("identity_swap", p) for s, p in swaps.items()},
                  **{s: ("object_swap", p) for s, p in objs.items()}}
    need = sorted({i for s in doc["shots"] for i in (s["start_frame"], s["keyframe_frame"], s["end_frame"] - 1)})
    frames = grab_frames(work / src["normalized"], src, need)
    shots_plan = []
    for shot in doc["shots"]:
        a, b = shot["start_frame"], shot["end_frame"]
        f_first = frames.get(a, frames[shot["keyframe_frame"]])
        f_last = frames.get(b - 1, frames[shot["keyframe_frame"]])
        ctx = {"camera": estimate_camera_motion(f_first, f_last),
               "lighting": describe_lighting(frames[shot["keyframe_frame"]])}
        edits, refs_order = [], []
        for slot, (etype, path) in edit_slots.items():
            if slot not in shot["characters"]:
                continue
            ch = chars[slot]
            ap = nearest_appearance(ch, shot["id"], shot["keyframe_frame"])
            assert ap is not None
            edits.append({"type": etype, "slot": slot, "ref": str(path), "image_index": 2 + len(refs_order),
                          "category": category_of(ch), "label": ch.get("label"),
                          "framing": describe_framing(Det.from_json(ap), W, H),
                          "motion": describe_subject_motion(nearest_appearance(ch, shot["id"], a),
                                                            nearest_appearance(ch, shot["id"], b - 1), W, H)})
            refs_order.append(str(path))
        if bg_path:
            edits.append({"type": "background_swap", "slot": None, "ref": str(bg_path),
                          "image_index": 2 + len(refs_order)})
            refs_order.append(str(bg_path))
        passthrough = not edits
        sp: dict[str, Any] = {
            "id": shot["id"], "start": shot["start"], "end": shot["end"], "duration": shot["duration"],
            "start_frame": a, "end_frame": b, "frames": b - a, "keyframe": shot["keyframe"],
            "characters": shot["characters"], "passthrough": passthrough, "bg_swap": bool(bg_path),
            "analysis": ctx, "edits": edits, "reference_images": refs_order}
        if not passthrough:
            sp["surgical_prompt"] = synthesize_surgical_prompt(ctx, edits, W, H)
            sp["motion_prompt"] = synthesize_motion_prompt(ctx, edits, shot["duration"])
            sp["prompt_source"] = "auto:template"
            sp["engine_request"] = engine_request(engine, shot, W, H, fps, args)
        shots_plan.append(sp)
    return {
        "version": 1, "tool": f"video_remake.py {VERSION}", "created": now_iso(),
        "zero_prompt": True, "user_prompt": None, "dry_run": bool(args.dry_run), "work_dir": str(work),
        "source": {k: src.get(k) for k in ("input", "width", "height", "fps", "frames", "duration", "has_audio")},
        "audio": doc.get("audio"),
        "engine": {"requested": args.engine, "resolved": engine, "allow_spend": bool(args.yes), "preflight": trail},
        "image_model": args.image_model,
        "vlm": {"model_requested": args.vlm_model, "enabled": bool(args.vlm) or engine in CLOUD_ENGINES,
                "model_used": None},
        "mapping": {slot: {"type": t, "ref": str(p), "kind": chars[slot]["kind"], "crop": chars[slot]["crop"],
                           "label": chars[slot].get("label"),
                           "shots": [s["id"] for s in shots_plan if slot in s["characters"]]}
                    for slot, (t, p) in edit_slots.items()},
        "bg_swap": {"ref": str(bg_path)} if bg_path else None,
        "shots": shots_plan,
        "estimates": plan_estimates(engine, shots_plan, args),
        "output": None,
    }


def make_previews(doc: dict, plan: dict, refs: dict[str, PreparedRef], bg: np.ndarray | None,
                  work: Path) -> list[tuple[str, np.ndarray, np.ndarray]]:
    """Local, deterministic swapped keyframe per shot (zero cloud cost) -> swapped/<shot>_preview.jpg."""
    rows = []
    shots = {s["id"]: s for s in doc["shots"]}
    for sp in plan["shots"]:
        shot = shots[sp["id"]]
        kf = imread(work / shot["keyframe"])
        if sp["passthrough"]:
            rows.append((sp["id"], kf, kf))
            continue
        st = states_at(doc, shot, shot["keyframe_frame"], shot["characters"])
        attach_eyes(sp["edits"], st, {}, sp["id"], lambda slot: face_eyes_norm(kf, st[slot].det.face_bbox))
        bg_fit = None
        if bg is not None and sp["bg_swap"]:
            bg_fit = prepare_background(bg, kf)
            for state in st.values():
                if state.det.poly is None:
                    state.tpl = grabcut_template(kf, state.det.bbox)
        out = render_frame(kf, sp["edits"], st, refs, bg_fit)
        sp["swapped_preview"] = imwrite(work / "swapped" / f"{sp['id']}_preview.jpg", out).relative_to(work).as_posix()
        rows.append((sp["id"], kf, out))
    return rows


def write_comfy_templates(plan: dict, doc: dict, work: Path) -> None:
    """Dry-run artefact: the exact Wan2.1-VACE API graph per shot (upload names are placeholders)."""
    W, H = doc["source"]["width"], doc["source"]["height"]
    tw, th = wan_size(W, H)
    for sp in plan["shots"]:
        if sp["passthrough"]:
            continue
        for e in [e for e in sp["edits"] if e["type"] != "background_swap"]:
            stem = f"{sp['id']}_{e['slot']}_seg0"
            n = min(WAN_MAX_FRAMES, sp["engine_request"]["frames"])
            wf = build_vace_workflow(control_video=f"video_remake/{stem}_control.mp4",
                                     mask_video=f"video_remake/{stem}_mask.mp4",
                                     reference_image=f"video_remake/{sp['id']}_{e['slot']}_ref.png",
                                     positive=vace_positive(e, sp["analysis"]), negative=NEGATIVE_PROMPT,
                                     width=tw, height=th, length=((n - 1 + 3) // 4) * 4 + 1, seed=42,
                                     prefix=f"video_remake/{stem}")
            path = write_json(work / "comfy" / f"{sp['id']}_workflow_api.json" if len(sp["edits"]) == 1
                              else work / "comfy" / f"{stem}_workflow_api.json", wf)
            sp["engine_request"].setdefault("workflow_files", []).append(path.relative_to(work).as_posix())


def refine_prompts(plan: dict, work: Path, args: argparse.Namespace) -> None:
    plan["vlm"]["chain"] = vlm_chain(args.vlm_model)
    try:
        client = genai_client()
        model = resolve_model(client, plan["vlm"]["chain"])
    except RemakeError as exc:
        plan["vlm"]["error"] = str(exc)[:300]
        log(f"stage 3: VLM prompt refinement skipped: {exc}")
        return
    plan["vlm"]["model_used"] = model
    for sp in plan["shots"]:
        if sp["passthrough"]:
            continue
        try:
            refs = [Path(p).read_bytes() for p in sp["reference_images"]]
            r = vlm_refine_prompts(client, model, (work / sp["keyframe"]).read_bytes(), refs,
                                   sp["surgical_prompt"], sp["motion_prompt"],
                                   slots=[e["slot"] for e in sp["edits"] if e.get("slot")],
                                   image_indices=[e["image_index"] for e in sp["edits"]])
            sp["surgical_prompt_template"] = sp["surgical_prompt"]
            sp.update(r)
            sp["prompt_source"] = f"auto:vlm:{model}"
        except Exception as exc:  # noqa: BLE001 - template prompt stays, failure is recorded
            sp["vlm_error"] = str(exc)[:300]


def synthesize_local(doc: dict, plan: dict, refs: dict[str, PreparedRef], bg: np.ndarray | None,
                     work: Path, out: Path, mark_engine: bool = True) -> Path:
    # every character of an edited shot is tracked (not only the swapped ones): needed for the
    # one-to-one assignment, merged-blob detection and occlusion ownership
    shot_slots = {sp["id"]: list(sp["characters"]) for sp in plan["shots"] if not sp["passthrough"]}
    norm = work / doc["source"]["normalized"]
    log("stage 4: ffmpeg-preview tracking pass")
    states = track_slots(norm, doc, shot_slots)
    log("stage 4: ffmpeg-preview render pass")
    render_local_video(norm, doc, plan, refs, bg, states, out, work)
    if mark_engine:   # as a per-shot fallback it must not overwrite the shots the cloud engine made
        for sp in plan["shots"]:
            sp["engine_used"] = "passthrough" if sp["passthrough"] else "ffmpeg-preview"
    return out


def cloud_shot(engine: str, doc: dict, sp: dict, refs: dict[str, PreparedRef], bg: np.ndarray | None,
               work: Path, args: argparse.Namespace) -> list[Path]:
    src = doc["source"]
    W, H, fps, rate = src["width"], src["height"], float(src["fps"]), fps_arg(src)
    shot = next(s for s in doc["shots"] if s["id"] == sp["id"])
    norm = work / src["normalized"]
    ref_bytes = [Path(p).read_bytes() for p in sp["reference_images"]]
    slots = list(shot["characters"])
    clips = []
    for k, seg in enumerate(sp["engine_request"]["segments"]):
        a, b = seg["frames"]
        need = [a] + ([b - 1] if args.lock_end_frame else [])
        frames = grab_frames(norm, src, need)
        kfs: list[tuple[Path, str]] = []
        for tag, idx in zip(("first", "last"), need):
            stem = work / "swapped" / f"{sp['id']}_seg{k}_{tag}"
            try:
                path = generate_cloud_keyframe(args.image_model, sp["surgical_prompt"],
                                               encode_image(frames[idx], ".png"), ref_bytes, W, H, stem)
                origin = args.image_model
            except RemakeError as exc:
                log(f"{sp['id']}: cloud keyframe failed ({exc}) -> local swap keyframe")
                st = states_at(doc, shot, idx, slots)
                fit = prepare_background(bg, frames[idx]) if (bg is not None and sp["bg_swap"]) else None
                path = imwrite(stem.with_suffix(".png"), render_frame(frames[idx], sp["edits"], st, refs, fit))
                origin = f"local (cloud failed: {str(exc)[:160]})"
            kfs.append((path, origin))
        sp.setdefault("keyframes", []).append({"segment": k, "first": kfs[0][0].relative_to(work).as_posix(),
                                               "last": kfs[1][0].relative_to(work).as_posix() if len(kfs) > 1 else None,
                                               "source": kfs[0][1]})
        raw = work / "clips" / f"{sp['id']}_seg{k}_{engine}_raw.mp4"
        raw.parent.mkdir(parents=True, exist_ok=True)
        last = kfs[1][0] if len(kfs) > 1 else None
        if engine == "seedance":
            provider_call("seedance", gen_seedance, sp["motion_prompt"], kfs[0][0], last, (b - a) / fps,
                          sp["engine_request"]["aspect_ratio"], args.resolution, raw, f"video-remake {sp['id']} seg{k}")
        else:
            provider_call("veo", gen_veo, sp["motion_prompt"], kfs[0][0].read_bytes(),
                          last.read_bytes() if last else None, (b - a) / fps,
                          sp["engine_request"]["aspect_ratio"], raw)
        # first+last keyframes: the model paces the move over ITS clip -> stretch onto the shot;
        # first frame only: real-time motion -> keep the speed, trim (a 4-8 s minimum clip used to be
        # squeezed into a 1-2 s shot = 4x fast-forward)
        clips.append(conform_clip(raw, work / "clips" / f"{sp['id']}_seg{k}.mp4", b - a, rate, W, H,
                                  stretch=last is not None))
    return clips


def synthesize_remote(engine: str, doc: dict, plan: dict, refs: dict[str, PreparedRef], bg: np.ndarray | None,
                      work: Path, args: argparse.Namespace, out: Path) -> Path:
    """seedance / veo / comfy per shot; a failed shot falls back to ffmpeg-preview and is flagged."""
    src = doc["source"]
    W, H, rate = src["width"], src["height"], fps_arg(src)
    norm = work / src["normalized"]
    clips: list[Path] = []
    preview: Path | None = None
    for sp in plan["shots"]:
        cdir = work / "clips"
        cdir.mkdir(parents=True, exist_ok=True)
        if sp["passthrough"]:
            clips.append(extract_clip(norm, cdir / f"{sp['id']}_orig.mp4", sp["start_frame"], sp["end_frame"], rate))
            sp["engine_used"] = "passthrough"
            continue
        try:
            if engine == "comfy":
                shot = next(s for s in doc["shots"] if s["id"] == sp["id"])
                raw = provider_call("comfy", comfy_shot, norm, doc, shot, sp, refs, bg, work, seed=42)
                clips.append(conform_clip(raw, cdir / f"{sp['id']}_comfy.mp4", sp["frames"], rate, W, H,
                                          stretch=True))
            else:
                clips += cloud_shot(engine, doc, sp, refs, bg, work, args)
            sp["engine_used"] = engine
        except Exception as exc:  # noqa: BLE001 - one failed shot must not sink the shots already paid for
            log(f"{sp['id']}: {engine} failed -> ffmpeg-preview fallback: {type(exc).__name__}: {exc}")
            if preview is None:
                preview = synthesize_local(doc, plan, refs, bg, work, work / "remake_preview_full.mp4",
                                           mark_engine=False)
            clips.append(extract_clip(preview, cdir / f"{sp['id']}_fallback.mp4", sp["start_frame"], sp["end_frame"], rate))
            sp["engine_used"] = f"ffmpeg-preview (fallback: {str(exc)[:200]})"
            plan["degraded"] = True
    return concat_clips(clips, out)


def checked_video_arg(video: str) -> str:
    """--video gate, before any work dir or file is created: a URL must pass validate_video_url
    (syntax, scheme, SSRF literals; DNS is checked again right before the download)."""
    v = str(video or "").strip()
    if not v:
        raise RemakeError("--video is empty")
    return validate_video_url(v, resolve_dns=False) if is_url(v) else v


OUT_SUFFIXES = (".mp4", ".mov", ".m4v", ".mkv")


def cmd_detect(args: argparse.Namespace) -> dict:
    args.video = checked_video_arg(args.video)
    work = Path(args.out_dir).expanduser().resolve() if args.out_dir else default_work_dir(args.video)
    doc = run_detect(args.video, work, max_shots=args.max_shots, vlm=args.vlm, vlm_model=args.vlm_model,
                     max_side=args.max_side, cluster_threshold=args.cluster_threshold, max_chars=args.max_chars,
                     use_hog=not args.no_hog)
    return {"ok": True, "work_dir": str(work), "characters_json": str(work / "characters.json"),
            "characters_sheet": str(work / doc["sheet"]), "audio": str(work / doc["audio"]) if doc["audio"] else None,
            "shots": len(doc["shots"]),
            "characters": [{"slot": c["slot"], "kind": c["kind"], "shots": c["shots"], "crop": str(work / c["crop"]),
                            "label": c.get("label")} for c in doc["characters"]],
            # shell-quoted: this line gets copy-pasted (by people and by agents) into a terminal
            "next": "python video_remake.py remake --video " + shlex.quote(args.video) + " --work-dir "
                    + shlex.quote(str(work)) + "".join(f" --swap {c['slot']}=<photo>" for c in doc["characters"][:2]),
            "elapsed_sec": doc["elapsed_sec"]}


def cmd_remake(args: argparse.Namespace) -> dict:
    t0 = time.time()
    args.video = checked_video_arg(args.video)
    out_path = Path(args.out).expanduser().resolve() if args.out else None
    if out_path is not None:
        if out_path.suffix.lower() not in OUT_SUFFIXES:
            raise RemakeError(f"--out must end with {'/'.join(OUT_SUFFIXES)}, got {out_path.name!r}")
        if not is_url(args.video) and out_path == Path(args.video).expanduser().resolve():
            raise RemakeError("--out points at the source video - refusing to overwrite the original")
    work = Path(args.work_dir).expanduser().resolve() if args.work_dir else default_work_dir(args.video)
    work.mkdir(parents=True, exist_ok=True)
    swaps = parse_slot_args(args.swap, "--swap")
    objs = parse_slot_args(args.object_swap, "--object-swap")
    bg_path: Path | None = None
    if args.bg_swap:
        bg_path = Path(args.bg_swap).expanduser()
        if not bg_path.is_file():
            raise RemakeError(f"--bg-swap image not found: {bg_path}")
        check_ref_image(bg_path)
        bg_path = bg_path.resolve()
    if not swaps and not objs and not bg_path:
        raise RemakeError("nothing to remake: attach at least one photo with --swap char_N=photo.jpg "
                          "(or --object-swap / --bg-swap); no text prompt is needed")
    if set(swaps) & set(objs):
        raise RemakeError(f"slot(s) {sorted(set(swaps) & set(objs))} given in both --swap and --object-swap")
    doc, detected = load_or_detect(args, work)
    known = {c["slot"] for c in doc["characters"]}
    unknown = sorted((set(swaps) | set(objs)) - known)
    if unknown:
        raise RemakeError(f"unknown slot(s) {unknown}; detected: {sorted(known) or 'none'} "
                          f"- open {work / 'characters_sheet.png'}")
    engine, trail = resolve_engine(args.engine, dry_run=args.dry_run, allow_spend=args.yes)
    log(f"stage 4: engine {args.engine} -> {engine}")
    plan = build_plan(doc, work, swaps, objs, bg_path, engine, trail, args)
    refs = {slot: prepare_ref(p) for slot, p in {**swaps, **objs}.items()}
    bg = imread(bg_path) if bg_path else None
    rows = make_previews(doc, plan, refs, bg, work)
    if engine == "comfy":
        write_comfy_templates(plan, doc, work)
    plan_path = write_json(work / "remake_plan.json", plan)
    src = doc["source"]
    W, H = src["width"], src["height"]
    summary: dict[str, Any] = {
        "ok": True, "mode": "dry-run" if args.dry_run else "render", "zero_prompt": True,
        "work_dir": str(work), "detected_now": detected, "characters_json": str(work / "characters.json"),
        "characters_sheet": str(work / doc["sheet"]), "plan": str(plan_path), "engine": engine,
        "engine_preflight": trail[-1], "mapping": {k: v["ref"] for k, v in plan["mapping"].items()},
        "swapped_previews": [str(work / sp["swapped_preview"]) for sp in plan["shots"] if sp.get("swapped_preview")],
        "estimates": plan["estimates"]}
    if args.dry_run:
        sheet = render_compare_sheet(rows, work / "remake_preview_sheet.png",
                                     f"video-remake DRY-RUN preview | engine={engine} | local swap, no cloud spend")
        summary.update(preview_sheet=str(sheet), elapsed_sec=round(time.time() - t0, 2))
        return summary
    if not trail[-1]["ok"]:
        raise EngineUnavailable(f"engine {engine}: {trail[-1]['reason']} (plan written to {plan_path})")
    if engine in CLOUD_ENGINES or args.vlm:
        refine_prompts(plan, work, args)
    video_only = work / "remake_video_only.mp4"
    if engine == "ffmpeg-preview":
        synthesize_local(doc, plan, refs, bg, work, video_only)
    else:
        synthesize_remote(engine, doc, plan, refs, bg, work, args, video_only)
    out = out_path or work / f"remake_{engine}.mp4"
    audio = work / doc["audio"] if doc.get("audio") else None
    log(f"stage 5: re-mux original audio -> {out}")
    remux_audio(video_only, audio, out)
    qa = qa_validate(out, src["frames"] / float(src["fps"]), audio is not None, W, H)
    write_json(work / "qa.json", qa)
    kf_idx = [s["keyframe_frame"] for s in doc["shots"]]
    out_frames = dict(iter_frames(out, W, H, select=kf_idx))
    rows_out = [(s["id"], imread(work / s["keyframe"]), out_frames.get(s["keyframe_frame"], imread(work / s["keyframe"])).copy())
                for s in doc["shots"]]
    compare = render_compare_sheet(rows_out, work / "remake_compare.png",
                                   f"video-remake | engine={engine} | original vs remake (keyframes)")
    plan["output"] = {"video": str(out), "qa": "qa.json", "qa_ok": qa["ok"], "compare_sheet": compare.name}
    write_json(plan_path, plan)
    summary.update(ok=qa["ok"], output=str(out), qa=qa["checks"], degraded=bool(plan.get("degraded")),
                   compare_sheet=str(compare), engines_used={sp["id"]: sp.get("engine_used") for sp in plan["shots"]},
                   prompt_source={sp["id"]: sp.get("prompt_source") for sp in plan["shots"] if not sp["passthrough"]},
                   elapsed_sec=round(time.time() - t0, 2))
    return summary


# ============================================================== selftest / doctor
def _draw_figure(img: np.ndarray, cx: float, base_y: float, bw: int, bh: int,
                 body: tuple[int, int, int], head: tuple[int, int, int]) -> None:
    x0, y0 = int(cx - bw / 2), int(base_y - bh)
    cv2.rectangle(img, (x0, y0), (x0 + bw, int(base_y)), body, -1)
    r = int(bw * 0.42)
    cv2.circle(img, (int(cx), y0 - int(r * 0.55)), r, head, -1, cv2.LINE_AA)


def _gradient(W: int, H: int, top: tuple[int, int, int], bottom: tuple[int, int, int]) -> np.ndarray:
    t = np.linspace(0.0, 1.0, H, dtype=np.float32)[:, None, None]
    img = np.asarray(top, np.float32)[None, None, :] * (1 - t) + np.asarray(bottom, np.float32)[None, None, :] * t
    return np.repeat(img, W, axis=1).astype(np.uint8)


SYNTH_CHARS = {"A": {"body": (60, 50, 210), "head": (90, 160, 235), "size": (0.18, 0.46)},
               "B": {"body": (200, 110, 40), "head": (150, 230, 240), "size": (0.15, 0.40)}}


def make_synthetic_clip(path: Path, *, size: tuple[int, int] = (640, 360), fps: int = 24,
                        shot_sec: float = 1.5, audio: bool = True) -> dict:
    """2 shots x 2 stylised characters (positions swap between shots) + 440/660 Hz tone."""
    W, H = size
    n = int(round(shot_sec * fps))
    path.parent.mkdir(parents=True, exist_ok=True)
    wav = path.with_name(path.stem + "_tone.wav")
    if audio:
        sr = 44100
        t = np.arange(int(sr * shot_sec)) / sr
        tone = np.concatenate([np.sin(2 * np.pi * 440 * t), np.sin(2 * np.pi * 660 * t)]) * 0.3
        with wave.open(str(wav), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes((tone * 32767).astype("<i2").tobytes())
    shots = [{"bg": ((70, 120, 60), (100, 160, 90)), "pos": {"A": 0.30, "B": 0.70}},
             {"bg": ((130, 70, 110), (170, 100, 150)), "pos": {"A": 0.68, "B": 0.32}}]
    cmd: list[Any] = [_bin("ffmpeg"), "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24",
                      "-s", f"{W}x{H}", "-r", str(fps), "-i", "-"]
    if audio:
        cmd += ["-i", wav, "-c:a", "aac", "-b:a", "128k", "-shortest"]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p", path]
    frames = bytearray()
    for shot in shots:
        bg = _gradient(W, H, *shot["bg"])
        for k in range(n):
            img = bg.copy()
            for name, spec in SYNTH_CHARS.items():
                cx = (shot["pos"][name] + 0.05 * k / max(1, n - 1)) * W
                _draw_figure(img, cx, 0.86 * H, int(spec["size"][0] * W), int(spec["size"][1] * H),
                             spec["body"], spec["head"])
            frames += img.tobytes()
    _run(cmd, input_bytes=bytes(frames), timeout=300)
    if audio:
        wav.unlink(missing_ok=True)
    return {"path": str(path), "shots": 2, "frames": 2 * n, "fps": fps, "size": [W, H], "audio": audio}


def make_hero_image(path: Path, body: tuple[int, int, int], head: tuple[int, int, int],
                    bg: tuple[int, int, int] = (250, 250, 250), fmt: str = ".jpg") -> Path:
    """Reference 'photo' of a new hero on a plain background; fmt decides the real encoding."""
    img = np.full((480, 360, 3), bg, np.uint8)
    _draw_figure(img, 180, 440, 130, 260, body, head)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(encode_image(img, fmt))
    return path


def workflow_links_ok(wf: dict) -> bool:
    for node in wf.values():
        for v in node["inputs"].values():
            if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) and v[0] not in wf:
                return False
    return True


def cmd_selftest(args: argparse.Namespace) -> dict:
    t0 = time.time()
    root = Path(args.work_dir).expanduser().resolve() if args.work_dir else Path(tempfile.mkdtemp(prefix="video_remake_selftest_"))
    root.mkdir(parents=True, exist_ok=True)
    checks: dict[str, Any] = {}
    parser = build_parser()
    try:
        jpg = encode_image(np.zeros((16, 16, 3), np.uint8), ".jpg")
        saved = save_image_bytes(jpg, root / "magic" / "frame.png")
        checks["magic_bytes"] = (_detect_image_ext(jpg) == ".jpg" and saved.suffix == ".jpg"
                                 and not (root / "magic" / "frame.png").exists()
                                 and _detect_image_ext(encode_image(np.zeros((16, 16, 3), np.uint8), ".png")) == ".png"
                                 and _detect_image_ext(encode_image(np.zeros((16, 16, 3), np.uint8), ".webp")) == ".webp")
        clip = Path(make_synthetic_clip(root / "synthetic_2shot.mp4")["path"])
        hero1 = make_hero_image(root / "heroes" / "hero1.jpg", (40, 200, 60), (60, 230, 255))
        hero2 = make_hero_image(root / "heroes" / "hero2.png", (200, 60, 200), (230, 200, 120), fmt=".jpg")
        work = root / "work"
        det = cmd_detect(parser.parse_args(["detect", "--video", str(clip), "--out-dir", str(work)]))
        doc = load_characters(work)
        top = [c for c in doc["characters"][:2]]
        checks["detect"] = {"shots": len(doc["shots"]), "characters": len(doc["characters"]),
                            "both_in_both_shots": len(top) == 2 and all(len(c["shots"]) == 2 for c in top),
                            "sheet_png": _detect_image_ext((work / doc["sheet"]).read_bytes()[:16]) == ".png",
                            "audio": bool(doc["audio"])}
        swap = ["--swap", f"char_1={hero1}", "--swap", f"char_2={hero2}"]
        dry = cmd_remake(parser.parse_args(["remake", "--video", str(clip), "--work-dir", str(work), "--dry-run",
                                            "--engine", "ffmpeg-preview", *swap]))
        plan = json.loads((work / "remake_plan.json").read_text(encoding="utf-8"))
        edited = [s for s in plan["shots"] if not s["passthrough"]]
        checks["dry_run"] = {"zero_prompt": plan["zero_prompt"] is True and plan["user_prompt"] is None,
                             "prompts": bool(edited) and all("[char_1]" in s["surgical_prompt"] for s in edited),
                             "previews": len(dry["swapped_previews"]) == len(edited),
                             "no_video": not any(work.glob("remake_*.mp4"))}
        rend = cmd_remake(parser.parse_args(["remake", "--video", str(clip), "--work-dir", str(work),
                                             "--engine", "ffmpeg-preview", *swap]))
        checks["ffmpeg_preview"] = {"qa_ok": rend["ok"], "output": rend["output"],
                                    "audio": media_info(Path(rend["output"]))["has_audio"]}
        wf = build_vace_workflow(control_video="c.mp4", mask_video="m.mp4", reference_image="r.png",
                                 positive="p", negative="n", width=832, height=480, length=81, seed=1)
        checks["comfy_workflow_graph"] = workflow_links_ok(wf) and len(wf) == 17
        rejected = []
        for bad in ("http://127.0.0.1:8188/view", "http://169.254.169.254/latest/meta-data/",
                    "file:///C:/Windows/win.ini", "https://x.com/v?a=$(whoami)", "http://2130706433/"):
            try:
                validate_video_url(bad, resolve_dns=False)
            except RemakeError:
                rejected.append(bad)
        checks["url_gate"] = len(rejected) == 5 and validate_video_url(
            "https://www.tiktok.com/@user/video/123?is_from_webapp=1&sender_device=pc", resolve_dns=False
        ).startswith("https://www.tiktok.com/")
        checks["vlm_chain"] = vlm_chain(None)[:3] == [VLM_FAST_MODEL, VLM_PRECISE_MODEL, "gemini-3-flash-preview"]
        ok = (checks["magic_bytes"] and checks["detect"]["shots"] == 2 and checks["detect"]["characters"] >= 2
              and checks["detect"]["both_in_both_shots"] and checks["detect"]["sheet_png"] and checks["detect"]["audio"]
              and all(checks["dry_run"].values()) and checks["ffmpeg_preview"]["qa_ok"]
              and checks["ffmpeg_preview"]["audio"] and checks["comfy_workflow_graph"]
              and checks["url_gate"] and checks["vlm_chain"])
        result = {"ok": bool(ok), "checks": checks, "detect_characters": [c["slot"] for c in det["characters"]],
                  "elapsed_sec": round(time.time() - t0, 2)}
    except Exception as exc:  # noqa: BLE001 - selftest must report, not crash
        result = {"ok": False, "checks": checks, "error": f"{type(exc).__name__}: {exc}",
                  "elapsed_sec": round(time.time() - t0, 2)}
    if args.keep or args.work_dir:
        result["work_dir"] = str(root)
    else:
        result["temp_cleanup"] = "ok" if safe_rmtree(root) else f"LEFT BEHIND: {root}"
    return result


def cmd_doctor(args: argparse.Namespace) -> dict:
    res: dict[str, Any] = {"ok": True, "version": VERSION, "python": sys.version.split()[0],
                           "opencv": cv2.__version__, "numpy": np.__version__,
                           "binaries": {b: shutil.which(b) for b in ("ffmpeg", "ffprobe", "yt-dlp")},
                           "keys_present": {k: bool(secret(k)) for k in ("GOOGLE_API_KEY", "OPENAI_API_KEY", "RUNWAY_JWT")},
                           "runway_client": str(RUNWAY_CLIENT_PATH), "comfy_dir": str(COMFY_DIR),
                           "engines": [engine_preflight(e, online=args.online) for e in ENGINES[1:]]}
    res["vlm_chain"] = vlm_chain(None)
    if args.online:
        models: dict[str, Any] = {}
        try:
            client = genai_client()
            for m in (*VLM_MODEL_CHAIN, *DOCTOR_EXTRA_MODELS, IMAGE_MODELS[0], VEO_FAST_MODEL, VEO_FULL_MODEL):
                models[m] = model_exists(client, m)
            res["vlm_resolved"] = next((m for m in VLM_MODEL_CHAIN if models.get(m)), None)
        except RemakeError as exc:
            models["error"] = str(exc)
        res["google_models"] = models
    res["ok"] = bool(res["binaries"]["ffmpeg"] and res["binaries"]["ffprobe"])
    return res


# ============================================================== CLI
def _int_range(lo: int, hi: int) -> Any:
    def parse(value: str) -> int:
        try:
            v = int(value)
        except ValueError as exc:
            raise argparse.ArgumentTypeError(f"not an integer: {value!r}") from exc
        if not lo <= v <= hi:
            raise argparse.ArgumentTypeError(f"must be in {lo}..{hi}, got {v}")
        return v
    return parse


def _threshold(value: str) -> float:
    try:
        v = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not a number: {value!r}") from exc
    if not 0.0 < v <= 1.0:
        raise argparse.ArgumentTypeError(f"Hellinger threshold must be in (0, 1], got {v}")
    return v


VLM_HELP = (f"VLM for slot labels / prompt refinement: {VLM_FAST_MODEL} (default, fast multimodal), "
            f"{VLM_PRECISE_MODEL} (high-precision multimodal reasoning, 1M context), aliases fast|precise|carbon, "
            "or any Gemini model id; 404 falls through the chain "
            + " -> ".join(VLM_MODEL_CHAIN))


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="video_remake.py",
        description="Zero-prompt video remake: detect characters, attach hero photos to slots, regenerate.")
    p.add_argument("--version", action="version", version=VERSION)
    sub = p.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("detect", help="download, split shots, detect characters -> characters.json + sheet")
    d.add_argument("--video", required=True, help="local file or social URL (TikTok, Reels, Shorts, t.me)")
    d.add_argument("--out-dir", help="work dir (default $VIDEO_REMAKE_HOME or ./video-jobs/remake-<slug>)")
    d.add_argument("--max-shots", type=_int_range(1, 200), default=8)
    d.add_argument("--vlm", action="store_true", help="Gemini VLM semantic labels for the slots (cloud)")
    d.add_argument("--vlm-model", type=vlm_model_arg, default=DEFAULT_VLM_MODEL, help=VLM_HELP)
    d.add_argument("--max-side", type=_int_range(64, 4096), default=1280, help="long side of the working copy")
    d.add_argument("--max-chars", type=_int_range(1, len(SLOT_COLORS) * 4), default=8)
    d.add_argument("--cluster-threshold", type=_threshold, default=0.45, help="Hellinger distance to merge identities")
    d.add_argument("--no-hog", action="store_true", help="skip the HOG person detector")

    r = sub.add_parser("remake", help="swap heroes by photo (no text prompt) and regenerate the video")
    r.add_argument("--video", required=True)
    r.add_argument("--swap", action="append", default=[], metavar="char_N=PHOTO", help="identity swap, repeatable")
    r.add_argument("--bg-swap", metavar="IMAGE", help="replace the background with this image")
    r.add_argument("--object-swap", action="append", default=[], metavar="SLOT=IMAGE", help="object swap, repeatable")
    r.add_argument("--engine", choices=ENGINES, default="auto")
    r.add_argument("--image-model", choices=IMAGE_MODELS, default=DEFAULT_IMAGE_MODEL,
                   help="keyframe model for cloud engines")
    r.add_argument("--out", help="output mp4 (default <work-dir>/remake_<engine>.mp4)")
    r.add_argument("--work-dir")
    r.add_argument("--dry-run", action="store_true", help="plan + local keyframe previews, zero cloud spend")
    r.add_argument("--yes", action="store_true", help="let --engine auto pick paid cloud engines")
    r.add_argument("--max-shots", type=_int_range(1, 200), default=8)
    r.add_argument("--max-side", type=_int_range(64, 4096), default=1280)
    r.add_argument("--vlm", action="store_true", help="VLM refines the auto instruction (always on for cloud)")
    r.add_argument("--vlm-model", type=vlm_model_arg, default=DEFAULT_VLM_MODEL, help=VLM_HELP)
    r.add_argument("--resolution", choices=("480p", "720p", "1080p"), default="720p", help="Seedance resolution")
    r.add_argument("--lock-end-frame", action="store_true", help="also swap the last frame (keyframe interpolation)")
    r.add_argument("--redetect", action="store_true", help="ignore an existing characters.json")

    s = sub.add_parser("selftest", help="end-to-end self-test on a synthetic 2-shot clip")
    s.add_argument("--keep", action="store_true", help="keep the temporary work dir")
    s.add_argument("--work-dir")

    dr = sub.add_parser("doctor", help="environment + engine availability")
    dr.add_argument("--online", action="store_true", help="also run free metadata calls (models.get, profile)")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    handlers = {"detect": cmd_detect, "remake": cmd_remake, "selftest": cmd_selftest, "doctor": cmd_doctor}
    try:
        result = handlers[args.cmd](args)
    except EngineUnavailable as exc:
        log(f"ERROR: {exc}")
        print(json.dumps({"ok": False, "error": str(exc), "kind": "engine_unavailable"}, ensure_ascii=False, indent=2))
        return 2
    except (RemakeError, ValueError) as exc:
        log(f"ERROR: {exc}")
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        return 1
    except Exception as exc:  # noqa: BLE001 - keep the JSON contract for callers; traceback -> stderr
        traceback.print_exc()
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}", "kind": "internal"},
                         ensure_ascii=False, indent=2))
        return 3
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
