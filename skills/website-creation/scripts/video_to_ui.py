#!/usr/bin/env python3
"""
video_to_ui.py (v1.1) — UI Motion & 3D Reference Search + High-FPS Video-to-Component Decompiler.

Commands:
  python video_to_ui.py search [query] [--category Motion|Product|Web|3D|Illustration|Branding|Print] [-n 15] [--json]
  python video_to_ui.py extract <id|slug|https-url|local-video-path> [--out ./work/video2ui/<slug>] [--max-tiles 16]
"""

from __future__ import annotations

import argparse
import http.client
import ipaddress
import json
import math
import re
import shutil
import socket
import ssl
import subprocess
import sys
import urllib.parse
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageDraw, ImageFont


SKILL_DIR = Path(__file__).resolve().parent.parent
CATALOG_PATH = SKILL_DIR / "references" / "ui-motion-gallery-267.json"
DEFAULT_WORK_ROOT = Path(r"./work\video2ui")
SAMPLE_W = 256  # Strictly even dimensions (prevents yuv420p odd-row truncation)
SAMPLE_H = 144
MAX_ANALYSIS_FRAMES = 360
MAX_REDIRECTS = 5


class VideoToUIError(RuntimeError):
    """Base named error for video_to_ui failures."""


class CatalogLookupError(VideoToUIError):
    """Raised when catalog file or requested ID/slug is missing."""


class UnsafeVideoURLError(VideoToUIError):
    """Raised when a remote URL violates HTTPS, global-IP SSRF, or path confinement rules."""


class VideoTooLargeError(VideoToUIError):
    """Raised when remote video exceeds --max-mb cap."""


class FFmpegProbeError(VideoToUIError):
    """Raised when ffprobe/ffmpeg fails or input has no valid video stream."""


def sanitize_slug(raw: str, fallback: str = "clip") -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", str(raw).lower()).strip("-")
    return cleaned[:80] or fallback


def confined_work_dir(slug: str, root: Path = DEFAULT_WORK_ROOT) -> Path:
    safe = sanitize_slug(slug)
    root_resolved = root.resolve()
    candidate = (root_resolved / safe).resolve()
    if not candidate.is_relative_to(root_resolved) or candidate == root_resolved:
        raise UnsafeVideoURLError(f"Refusing path outside work root: {candidate}")
    return candidate


def load_catalog(catalog_path: Path = CATALOG_PATH) -> list[dict[str, Any]]:
    if not catalog_path.is_file():
        raise CatalogLookupError(f"Catalog file not found: {catalog_path}")
    data = json.loads(catalog_path.read_text(encoding="utf-8"))
    items = data.get("items")
    if not isinstance(items, list):
        raise CatalogLookupError(f"Invalid catalog schema in {catalog_path}")
    return items


def search_catalog(
    items: list[dict[str, Any]],
    query: str = "",
    category: str = "",
    limit: int = 15,
) -> list[dict[str, Any]]:
    q_tokens = [t for t in re.split(r"\s+", query.lower().strip()) if t]
    cat_norm = category.strip().lower()
    scored: list[tuple[float, dict[str, Any]]] = []

    for it in items:
        it_cat = str(it.get("category", "")).lower()
        if cat_norm and it_cat != cat_norm:
            continue
        if not q_tokens:
            scored.append((1.0, it))
            continue
        hay_name = f"{it.get('name', '')} {it.get('slug', '')}".lower()
        hay_meta = f"{it_cat} {it.get('creator', '')} {it.get('handle', '')}".lower()
        score = 0.0
        matched_all = True
        for tok in q_tokens:
            if tok in hay_name:
                score += 3.0 + (1.5 if hay_name.startswith(tok) else 0.0)
            elif tok in hay_meta:
                score += 1.5
            else:
                matched_all = False
                break
        if matched_all:
            scored.append((score, it))

    scored.sort(key=lambda pair: (-pair[0], int(pair[1].get("id", 0))))
    return [it for _, it in scored[: max(1, limit)]]


def normalize_https_url(url: str) -> tuple[str, str, int, str]:
    parsed = urllib.parse.urlsplit(url.strip())
    if parsed.scheme.lower() != "https":
        raise UnsafeVideoURLError(f"Only https:// URLs are allowed, got: {parsed.scheme or '<empty>'}")
    if parsed.username or parsed.password:
        raise UnsafeVideoURLError("Credentials in URL are not allowed")
    host = parsed.hostname
    if not host:
        raise UnsafeVideoURLError(f"Missing hostname in URL: {url}")
    try:
        ascii_host = host.encode("idna").decode("ascii").lower()
    except UnicodeError as exc:
        raise UnsafeVideoURLError(f"Invalid hostname {host}: {exc}") from exc

    if ascii_host in {"localhost", "localhost." + "localdomain"} or ascii_host.endswith(".local"):
        raise UnsafeVideoURLError(f"Blocked local hostname: {ascii_host}")

    try:
        port = parsed.port or 443
    except ValueError as exc:
        raise UnsafeVideoURLError(f"Invalid port in URL: {url}") from exc

    raw_path = parsed.path or "/"
    path_enc = urllib.parse.quote(urllib.parse.unquote(raw_path), safe="/:@!$&'()*+,;=-._~")
    query_enc = urllib.parse.quote(urllib.parse.unquote(parsed.query), safe="=&/:@!$'()*+,;-._~")
    request_target = f"{path_enc}?{query_enc}" if query_enc else path_enc
    netloc = f"{ascii_host}:{port}" if port != 443 else ascii_host
    normalized = urllib.parse.urlunsplit(("https", netloc, path_enc, query_enc, ""))
    return normalized, ascii_host, port, request_target


def validate_public_ip(ip_str: str, host_label: str = "") -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    ip_obj = ipaddress.ip_address(ip_str)
    # In Python 3.11+, is_global is False for private, loopback, link-local, CGNAT (RFC 6598),
    # multicast, reserved, documentation, benchmarking, and unspecified addresses.
    if (
        not ip_obj.is_global
        or ip_obj.is_multicast
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_private
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    ):
        raise UnsafeVideoURLError(f"Blocked non-global IP {ip_str} for host {host_label or '<ip>'}")
    return ip_obj


def resolve_and_validate_public_https(url: str) -> tuple[str, str, int, str, list[str]]:
    normalized, ascii_host, port, request_target = normalize_https_url(url)
    try:
        infos = socket.getaddrinfo(ascii_host, port, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise UnsafeVideoURLError(f"DNS resolution failed for {ascii_host}: {exc}") from exc

    if not infos:
        raise UnsafeVideoURLError(f"No DNS records returned for {ascii_host}")

    pinned_ips: list[str] = []
    for info in infos:
        ip_str = info[4][0]
        validate_public_ip(ip_str, ascii_host)
        if ip_str not in pinned_ips:
            pinned_ips.append(ip_str)
    return normalized, ascii_host, port, request_target, pinned_ips


def validate_public_https_url(url: str) -> str:
    normalized, *_ = resolve_and_validate_public_https(url)
    return normalized


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """Connects TCP directly to a pre-validated IP while verifying TLS SNI/cert against server_hostname."""

    def __init__(self, pinned_ip: str, server_hostname: str, port: int = 443, timeout: float = 30.0):
        context = ssl.create_default_context()
        super().__init__(pinned_ip, port=port, timeout=timeout, context=context)
        self._server_hostname = server_hostname

    def connect(self) -> None:
        raw_sock = socket.create_connection((self.host, self.port), self.timeout)
        try:
            self.sock = self._context.wrap_socket(raw_sock, server_hostname=self._server_hostname)
        except Exception:
            raw_sock.close()
            raise


def download_video(url: str, dest: Path, max_mb: float = 60.0) -> Path:
    max_bytes = int(max_mb * 1024 * 1024)
    current_url = url

    for _hop in range(MAX_REDIRECTS + 1):
        normalized, ascii_host, port, request_target, pinned_ips = resolve_and_validate_public_https(current_url)
        last_exc: Exception | None = None
        resp: http.client.HTTPResponse | None = None
        conn: _PinnedHTTPSConnection | None = None

        for pinned_ip in pinned_ips:
            try:
                conn = _PinnedHTTPSConnection(pinned_ip, server_hostname=ascii_host, port=port, timeout=30.0)
                host_hdr = f"{ascii_host}:{port}" if port != 443 else ascii_host
                conn.request(
                    "GET",
                    request_target,
                    headers={
                        "Host": host_hdr,
                        "User-Agent": "Mozilla/5.0 (VideoToUI/1.1)",
                        "Accept": "*/*",
                        "Connection": "close",
                    },
                )
                resp = conn.getresponse()
                break
            except UnsafeVideoURLError:
                if conn:
                    conn.close()
                raise
            except OSError as exc:
                last_exc = exc
                if conn:
                    conn.close()
                conn = None

        if resp is None or conn is None:
            raise VideoToUIError(f"Failed to connect to {normalized}: {last_exc}")

        try:
            if resp.status in {301, 302, 303, 307, 308}:
                loc = resp.getheader("Location")
                if not loc:
                    raise VideoToUIError(f"Redirect HTTP {resp.status} missing Location header from {normalized}")
                current_url = urllib.parse.urljoin(normalized, loc)
                continue

            if resp.status != 200:
                raise VideoToUIError(f"HTTP {resp.status} {resp.reason} from {normalized}")

            cl = resp.getheader("Content-Length")
            if cl and cl.isdigit() and int(cl) > max_bytes:
                raise VideoTooLargeError(
                    f"Remote video ({int(cl) / 1048576:.1f} MB) exceeds --max-mb {max_mb}"
                )

            total = 0
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("wb") as fh:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > max_bytes:
                        fh.close()
                        dest.unlink(missing_ok=True)
                        raise VideoTooLargeError(
                            f"Download exceeded --max-mb {max_mb} limit; aborted."
                        )
                    fh.write(chunk)

            if total == 0 or not dest.is_file() or dest.stat().st_size == 0:
                dest.unlink(missing_ok=True)
                raise VideoToUIError(f"Downloaded empty file from {normalized}")
            return dest
        finally:
            conn.close()

    raise VideoToUIError(f"Exceeded maximum redirects ({MAX_REDIRECTS}) for {url}")


def resolve_source(
    source: str,
    out_dir: Path | None,
    max_mb: float = 60.0,
    catalog_path: Path = CATALOG_PATH,
) -> tuple[Path, Path, dict[str, Any]]:
    src = source.strip()
    local_candidate = Path(src)
    if local_candidate.is_file():
        slug = sanitize_slug(local_candidate.stem, fallback="local-clip")
        work = out_dir.resolve() if out_dir else confined_work_dir(slug)
        work.mkdir(parents=True, exist_ok=True)
        dst = work / f"source{local_candidate.suffix.lower() or '.mp4'}"
        if local_candidate.resolve() != dst.resolve():
            shutil.copy2(local_candidate, dst)
        meta = {"origin": "local_file", "name": local_candidate.stem, "slug": slug}
        return dst, work, meta

    if src.startswith("http://") or src.startswith("https://") or "://" in src:
        parsed_name = Path(urllib.parse.urlsplit(src).path).stem or "remote-clip"
        slug = sanitize_slug(parsed_name, fallback="remote-clip")
        work = out_dir.resolve() if out_dir else confined_work_dir(slug)
        work.mkdir(parents=True, exist_ok=True)
        dst = download_video(src, work / "source.mp4", max_mb=max_mb)
        meta = {"origin": "remote_url", "name": parsed_name, "slug": slug, "video_url": src}
        return dst, work, meta

    items = load_catalog(catalog_path)
    id_str = src.lstrip("#")
    matched: dict[str, Any] | None = None
    if id_str.isdigit():
        target_id = int(id_str)
        matched = next((it for it in items if int(it.get("id", -1)) == target_id), None)
    if matched is None:
        slug_norm = sanitize_slug(src, fallback="")
        if slug_norm:
            matched = next((it for it in items if sanitize_slug(it.get("slug", "")) == slug_norm), None)
    if matched is None:
        hits = search_catalog(items, query=src, limit=1)
        if hits:
            matched = hits[0]
    if matched is None:
        raise CatalogLookupError(f"Could not resolve '{source}' as local file, HTTPS URL, or catalog item.")

    safe_cat_slug = sanitize_slug(f"{int(matched['id']):03d}-{matched.get('slug', 'item')}")
    work = out_dir.resolve() if out_dir else confined_work_dir(safe_cat_slug)
    work.mkdir(parents=True, exist_ok=True)
    dst = download_video(str(matched["video_url"]), work / "source.mp4", max_mb=max_mb)
    meta = {"origin": "catalog", **matched}
    return dst, work, meta


def probe_video(video_path: Path) -> dict[str, Any]:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise FFmpegProbeError("ffprobe not found in PATH")
    cmd = [
        ffprobe,
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=width,height,r_frame_rate,avg_frame_rate,nb_frames,duration:format=duration",
        "-of",
        "json",
        str(video_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0:
        raise FFmpegProbeError(f"ffprobe failed ({res.returncode}): {res.stderr.strip()}")
    payload = json.loads(res.stdout or "{}")
    streams = payload.get("streams") or []
    if not streams:
        raise FFmpegProbeError(f"No video stream found in {video_path}")
    st = streams[0]
    width = int(st.get("width") or 0)
    height = int(st.get("height") or 0)
    if width <= 0 or height <= 0:
        raise FFmpegProbeError(f"Invalid video dimensions {width}x{height} in {video_path}")

    dur_raw = st.get("duration") or (payload.get("format") or {}).get("duration") or "0"
    try:
        duration = max(0.05, float(dur_raw))
    except ValueError:
        duration = 1.0

    fps_raw = st.get("avg_frame_rate") or st.get("r_frame_rate") or "30/1"
    if "/" in fps_raw:
        num, den = fps_raw.split("/", 1)
        fps = float(num) / float(den) if float(den) != 0 else 30.0
    else:
        fps = float(fps_raw or 30.0)
    fps = max(1.0, min(240.0, fps))
    return {
        "width": width,
        "height": height,
        "duration_s": round(duration, 3),
        "fps": round(fps, 2),
    }


def _read_exact(stream, n_bytes: int) -> bytes:
    chunks: list[bytes] = []
    rem = n_bytes
    while rem > 0:
        piece = stream.read(rem)
        if not piece:
            break
        chunks.append(piece)
        rem -= len(piece)
    return b"".join(chunks)


def compute_all_motion_samples(video_path: Path, duration_s: float) -> list[dict[str, Any]]:
    """Streams rawvideo rgb24 in O(1) memory (~220 KB) and measures full R+G+B channel motion."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise FFmpegProbeError("ffmpeg not found in PATH")

    target_fps = min(12.0, max(0.5, MAX_ANALYSIS_FRAMES / max(0.25, duration_s)))
    # round=zero anchors sample 0 to t=0.000s so timestamps match -ss extraction
    vf = f"fps=fps={target_fps:.6f}:round=zero,scale={SAMPLE_W}:{SAMPLE_H}:flags=bilinear"
    cmd = [
        ffmpeg,
        "-v",
        "error",
        "-i",
        str(video_path),
        "-vf",
        vf,
        "-frames:v",
        str(MAX_ANALYSIS_FRAMES),
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "pipe:1",
    ]
    frame_bytes = SAMPLE_W * SAMPLE_H * 3
    norm_denom = float(frame_bytes * 255)
    samples: list[dict[str, Any]] = []
    prev_img: Image.Image | None = None

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdout is not None and proc.stderr is not None
    try:
        idx = 0
        while idx < MAX_ANALYSIS_FRAMES:
            buf = _read_exact(proc.stdout, frame_bytes)
            if len(buf) < frame_bytes:
                break
            cur_img = Image.frombytes("RGB", (SAMPLE_W, SAMPLE_H), buf)
            if prev_img is None:
                delta_pct = 0.0
            else:
                diff = ImageChops.difference(cur_img, prev_img)
                delta_pct = round((sum(diff.tobytes()) / norm_denom) * 100.0, 2)
            t_sec = round(min(duration_s, idx / target_fps), 3)
            samples.append({"index": idx, "time_s": t_sec, "motion_pct": delta_pct})
            prev_img = cur_img
            idx += 1
        stderr_txt = proc.stderr.read().decode("utf-8", "replace").strip()
    finally:
        proc.stdout.close()
        proc.stderr.close()
        proc.wait()

    if proc.returncode not in (0, None) and not samples:
        raise FFmpegProbeError(f"ffmpeg rawvideo decode failed ({proc.returncode}): {stderr_txt}")
    if not samples:
        raise FFmpegProbeError(f"Decoded 0 video frames from {video_path}")
    return samples


def select_four_phases(samples: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    if not samples:
        raise FFmpegProbeError("Cannot select phases from empty sample list")

    n = len(samples)
    rest = samples[0]
    max_motion = max(s["motion_pct"] for s in samples)

    if max_motion <= 0.01 or n == 1:
        # Static clip: preserve monotonic indices 0 <= trigger <= peak <= settle
        return {
            "01_rest": samples[0],
            "02_trigger": samples[min(n - 1, n // 4)],
            "03_peak_motion": samples[min(n - 1, n // 2)],
            "04_settle": samples[-1],
        }

    peak_pos = max(range(n), key=lambda i: samples[i]["motion_pct"])
    peak = samples[peak_pos]
    trig_threshold = max(0.25, max_motion * 0.20)

    trig_pos = next(
        (i for i in range(1, peak_pos + 1) if samples[i]["motion_pct"] >= trig_threshold),
        peak_pos,
    )
    trigger = samples[trig_pos]

    if peak_pos < n - 1:
        settle_threshold = max(0.35, max_motion * 0.25)
        # Prefer first settled frame after peak, otherwise minimum-motion frame after peak
        settled_candidates = [i for i in range(peak_pos + 1, n) if samples[i]["motion_pct"] <= settle_threshold]
        settle_pos = settled_candidates[-1] if settled_candidates else min(range(peak_pos + 1, n), key=lambda i: samples[i]["motion_pct"])
    else:
        settle_pos = n - 1

    return {
        "01_rest": rest,
        "02_trigger": trigger,
        "03_peak_motion": peak,
        "04_settle": samples[settle_pos],
    }


def subsample_for_sheet(
    all_samples: list[dict[str, Any]],
    phases: dict[str, dict[str, Any]],
    max_tiles: int = 16,
) -> list[dict[str, Any]]:
    if len(all_samples) <= max_tiles:
        return list(all_samples)

    pinned_indices = {p["index"] for p in phases.values()}
    pinned_indices.update({0, len(all_samples) - 1})
    keep = set(pinned_indices)
    for k in range(max_tiles):
        pos = round(k * (len(all_samples) - 1) / max(1, max_tiles - 1))
        keep.add(pos)

    ordered = sorted(keep)
    while len(ordered) > max_tiles:
        removable = [x for x in ordered if x not in pinned_indices]
        if not removable:
            break
        ordered.remove(removable[len(removable) // 2])
    return [all_samples[i] for i in ordered]


def extract_frame_png(video_path: Path, time_s: float, out_png: Path) -> Path:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise FFmpegProbeError("ffmpeg not found in PATH")
    out_png.parent.mkdir(parents=True, exist_ok=True)
    out_png.unlink(missing_ok=True)
    cmd = [
        ffmpeg,
        "-y",
        "-v",
        "error",
        "-ss",
        f"{max(0.0, time_s):.4f}",
        "-i",
        str(video_path),
        "-frames:v",
        "1",
        str(out_png),
    ]
    res = subprocess.run(cmd, capture_output=True, check=False)
    if res.returncode != 0 or not out_png.is_file() or out_png.stat().st_size == 0:
        out_png.unlink(missing_ok=True)
        # Fallback if seek landed past exact last PTS
        cmd_last = [
            ffmpeg,
            "-y",
            "-v",
            "error",
            "-sseof",
            "-0.100",
            "-i",
            str(video_path),
            "-frames:v",
            "1",
            str(out_png),
        ]
        subprocess.run(cmd_last, capture_output=True, check=False)
    if not out_png.is_file() or out_png.stat().st_size == 0:
        cmd[5] = "0.0000"
        subprocess.run(cmd, capture_output=True, check=False)
    if not out_png.is_file() or out_png.stat().st_size == 0:
        raise FFmpegProbeError(f"Failed to extract non-empty PNG frame at t={time_s:.3f}s from {video_path}")
    return out_png


def extract_dominant_palette(image_paths: list[Path], k: int = 6) -> list[str]:
    thumbs: list[Image.Image] = []
    for p in image_paths:
        if p.is_file():
            with Image.open(p) as im:
                rgb = im.convert("RGB")
                rgb.thumbnail((200, 200))
                thumbs.append(rgb)
    if not thumbs:
        return []

    total_w = sum(t.width for t in thumbs)
    max_h = max(t.height for t in thumbs)
    merged = Image.new("RGB", (total_w, max_h), (0, 0, 0))
    x_off = 0
    for t in thumbs:
        merged.paste(t, (x_off, 0))
        x_off += t.width

    quant = merged.quantize(colors=max(12, k * 2), method=Image.Quantize.MEDIANCUT)
    pal = quant.getpalette() or []
    counts = sorted(quant.getcolors() or [], reverse=True)
    chosen_rgb: list[tuple[int, int, int]] = []
    hexes: list[str] = []
    for _, color_idx in counts:
        base = color_idx * 3
        if base + 2 >= len(pal):
            continue
        r, g, b = pal[base], pal[base + 1], pal[base + 2]
        if any(abs(r - cr) + abs(g - cg) + abs(b - cb) < 24 for cr, cg, cb in chosen_rgb):
            continue
        chosen_rgb.append((r, g, b))
        hexes.append(f"#{r:02x}{g:02x}{b:02x}")
        if len(hexes) >= k:
            break
    return hexes


def build_contact_sheet(
    video_path: Path,
    samples: list[dict[str, Any]],
    out_jpg: Path,
    cols: int = 4,
    tile_w: int = 440,
) -> Path:
    tiles: list[tuple[Image.Image, dict[str, Any]]] = []
    tmp_dir = out_jpg.parent / "_tiles_tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    try:
        for n, s in enumerate(samples):
            p = tmp_dir / f"tile_{n:02d}.png"
            extract_frame_png(video_path, s["time_s"], p)
            with Image.open(p) as src_im:
                im = src_im.convert("RGB")
            ratio = im.height / max(1, im.width)
            tile_h = max(120, int(round(tile_w * ratio)))
            im = im.resize((tile_w, tile_h), Image.Resampling.LANCZOS)
            tiles.append((im, s))

        if not tiles:
            raise VideoToUIError("No tiles generated for contact sheet")

        cols_eff = min(cols, len(tiles))
        rows_eff = math.ceil(len(tiles) / cols_eff)
        th = tiles[0][0].height
        pad = 12
        header_h = 44
        sheet_w = cols_eff * tile_w + (cols_eff + 1) * pad
        sheet_h = header_h + rows_eff * th + (rows_eff + 1) * pad

        canvas = Image.new("RGB", (sheet_w, sheet_h), (12, 12, 16))
        draw = ImageDraw.Draw(canvas)
        font = ImageFont.load_default()
        draw.text(
            (pad, 14),
            f"UI Motion Contact Sheet ({len(tiles)} frames) - inspect spring timing, easing & layer choreography",
            fill=(235, 235, 245),
            font=font,
        )

        for idx, (im, s) in enumerate(tiles):
            r = idx // cols_eff
            c = idx % cols_eff
            x = pad + c * (tile_w + pad)
            y = header_h + pad + r * (th + pad)
            canvas.paste(im, (x, y))
            badge = f"#{idx + 1:02d}  t={s['time_s']:.2f}s  d={s['motion_pct']:.1f}%"
            draw.rectangle((x + 6, y + 6, x + 190, y + 26), fill=(0, 0, 0))
            draw.text((x + 11, y + 10), badge, fill=(255, 224, 102), font=font)

        out_jpg.parent.mkdir(parents=True, exist_ok=True)
        canvas.save(out_jpg, format="JPEG", quality=90)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    return out_jpg


def write_spec_prompt(
    out_md: Path,
    meta: dict[str, Any],
    probe: dict[str, Any],
    phases: dict[str, dict[str, Any]],
    palette: list[str],
    contact_sheet: Path,
    keyframe_paths: dict[str, Path],
) -> Path:
    title = meta.get("name", "UI Motion Component")
    cat = meta.get("category", "UI/Motion")
    creator_line = ""
    if meta.get("creator") or meta.get("handle"):
        creator_line = (
            f"- **Reference Attribution**: {meta.get('creator', '')} ({meta.get('handle', '')})"
            " - study motion physics & surface mechanics only; adapt branding/copy to the target project.\n"
        )

    phase_lines = "\n".join(
        f"- `{phase}`: `t = {info['time_s']:.2f}s` (motion delta `{info['motion_pct']:.2f}%`) -> `{keyframe_paths[phase].name}`"
        for phase, info in phases.items()
    )
    pal_str = ", ".join(f"`{h}`" for h in palette) if palette else "`#0a0a0a`, `#ffffff`"

    content = f"""# Video-to-UI Reconstruction Spec: {title}

- **Category**: `{cat}`
- **Source Dimensions & Timing**: `{probe['width']}x{probe['height']}` @ `{probe['fps']} fps`, duration `{probe['duration_s']}s`
{creator_line}- **Extracted Dominant Palette**: {pal_str}
- **Visual Contact Sheet**: `{contact_sheet}`

## 1. Detected Interaction Phases
{phase_lines}

## 2. Agent Build Protocol (React/Tailwind/Motion or Vanilla HTML/GSAP/Three.js)
1. **Inspect Visuals First**: Read `contact_sheet.jpg` plus `keyframes/01_rest.png` and `keyframes/03_peak_motion.png` with `read_file` to verify exact geometry, shadows, specular borders, blur radii, and overshoot.
2. **Map Physics & Timing**:
   - Trigger onset at `~{phases['02_trigger']['time_s']:.2f}s`, peak velocity at `~{phases['03_peak_motion']['time_s']:.2f}s`, settle by `~{phases['04_settle']['time_s']:.2f}s`.
   - Use physical springs (`stiffness: 280-380, damping: 22-30` in Motion, or `cubic-bezier(0.22, 1, 0.36, 1)` / GSAP `expo.out`), never linear transitions on transforms.
3. **Production Guardrails**:
   - Honour `prefers-reduced-motion: reduce`.
   - Keep `html, body` background aligned with `{palette[0] if palette else '#0a0a0a'}` (zero white flash).
   - Verify rendered component at `1440x900` and `390x844` in Playwright before delivery.
"""
    out_md.write_text(content, encoding="utf-8")
    return out_md


def run_extract(
    source: str,
    out_dir: Path | None = None,
    max_tiles: int = 16,
    max_mb: float = 60.0,
    catalog_path: Path = CATALOG_PATH,
) -> dict[str, Any]:
    video_path, work_dir, meta = resolve_source(source, out_dir=out_dir, max_mb=max_mb, catalog_path=catalog_path)
    probe = probe_video(video_path)
    all_samples = compute_all_motion_samples(video_path, probe["duration_s"])
    phases = select_four_phases(all_samples)
    sheet_samples = subsample_for_sheet(all_samples, phases, max_tiles=max(4, min(36, max_tiles)))

    kf_dir = work_dir / "keyframes"
    kf_paths: dict[str, Path] = {}
    for phase_name, p_info in phases.items():
        kf_paths[phase_name] = extract_frame_png(video_path, p_info["time_s"], kf_dir / f"{phase_name}.png")

    palette = extract_dominant_palette([kf_paths["01_rest"], kf_paths["03_peak_motion"]], k=6)
    contact_sheet = build_contact_sheet(video_path, sheet_samples, work_dir / "contact_sheet.jpg")
    spec_md = write_spec_prompt(work_dir / "spec_prompt.md", meta, probe, phases, palette, contact_sheet, kf_paths)

    summary = {
        "ok": True,
        "work_dir": str(work_dir),
        "source_video": str(video_path),
        "contact_sheet": str(contact_sheet),
        "spec_prompt": str(spec_md),
        "keyframes": {k: str(v) for k, v in kf_paths.items()},
        "meta": meta,
        "probe": probe,
        "palette": palette,
        "phases": phases,
        "analyzed_frames": len(all_samples),
        "tile_count": len(sheet_samples),
    }
    (work_dir / "analysis.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Search 267 UI/Motion/3D references or decompile a UI video into keyframes + build spec.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_search = sub.add_parser("search", help="Search local 267-item UI/Motion/3D video reference index")
    p_search.add_argument("query", nargs="?", default="", help="Keyword query (e.g. 'holo', 'glass', 'tooltip', 'keyboard', 'footer')")
    p_search.add_argument("--category", "-c", default="", help="Filter by category: Motion, Product, Web, Illustration, 3D, Branding, Print")
    p_search.add_argument("-n", "--limit", type=int, default=15, help="Max results (default: 15)")
    p_search.add_argument("--json", action="store_true", help="Output JSON")

    p_ext = sub.add_parser("extract", help="Decompile video (#id, slug, https URL, or local file) into contact sheet, 4 phase PNGs, palette & spec")
    p_ext.add_argument("source", help="Catalog #id / slug, https://...mp4 URL, or local video path")
    p_ext.add_argument("--out", default="", help="Output folder (default: ./work/video2ui/<slug>)")
    p_ext.add_argument("--max-tiles", type=int, default=16, help="Max tiles on contact sheet (default: 16)")
    p_ext.add_argument("--max-mb", type=float, default=60.0, help="Max remote download size in MB (default: 60)")

    args = parser.parse_args(argv)
    try:
        if args.cmd == "search":
            items = load_catalog()
            hits = search_catalog(items, query=args.query, category=args.category, limit=args.limit)
            if args.json:
                print(json.dumps({"ok": True, "count": len(hits), "results": hits}, indent=2, ensure_ascii=False))
            else:
                print(f"Found {len(hits)} UI/Motion reference(s):")
                for h in hits:
                    print(f"  #{h['id']:03d} [{h['category']}] {h['name']} - {h['creator']} ({h['handle']}) | slug: {h['slug']}")
            return 0

        if args.cmd == "extract":
            out_dir = Path(args.out) if args.out else None
            res = run_extract(
                args.source,
                out_dir=out_dir,
                max_tiles=max(4, min(36, args.max_tiles)),
                max_mb=args.max_mb,
            )
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0
    except VideoToUIError as exc:
        print(f"[{exc.__class__.__name__}] {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
