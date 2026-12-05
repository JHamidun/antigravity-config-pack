#!/usr/bin/env python3
"""
brag_launch_spec.py — 20-Second Product Launch Video Spec Generator (/brag-slim Canon)
Origin: Adapted from latent-spaces/brag (MIT License) for Antigravity video-shotcraft & hyperframes.

Inspects a local repository directory or live HTTP(S) URL in strictly read-only mode,
extracts product identity (title, value prop, hero metrics, UI highlights, CSS palette/fonts),
and outputs:
  1. brag-plan.json (6-beat 20s motion spec snapped to BPM beat grid + reading-time check)
  2. brag-plan.md   (human-readable production storyboard with video-shotcraft shot recipes)
  3. share-copy.txt (post-ready launch copy for Telegram @your_handle, LinkedIn, and X)
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import math
import os
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

TONE_PRESETS: Dict[str, Dict[str, Any]] = {
    "default": {
        "feel": "Punchy, playful, clean",
        "bpm": 120,
        "transitions": "Soft spring transitions snapped to downbeats",
        "shot_recipes": ["opening/hero-reveal", "ui-entrance/card-stack", "interaction/cursor-click", "data/metric-counter", "rhythm/beat-cut", "outro/cta-lockup"],
    },
    "polished": {
        "feel": "Serious, elegant, restrained",
        "bpm": 108,
        "transitions": "Long holds, dip-through-background fades (no muddy crossfades)",
        "shot_recipes": ["opening/minimal-title", "camera/2.5d-glide", "ui-entrance/glass-panel", "data/clean-chart", "transition/dip-to-dark", "outro/brand-monolith"],
    },
    "yc-parody": {
        "feel": "Deadpan startup launch, played straight",
        "bpm": 128,
        "transitions": "One stark claim per scene, hard straight cuts on beat",
        "shot_recipes": ["typography/stark-claim", "ui-entrance/instant-snap", "interaction/fast-command", "data/giant-number", "rhythm/hard-cut", "outro/deadpan-url"],
    },
    "chaotic": {
        "feel": "FAST, LOUD, ALL CAPS, high-energy",
        "bpm": 140,
        "transitions": "Rapid whip/zoom/flash cuts under 2.5s per beat",
        "shot_recipes": ["opening/kinetic-slam", "rhythm/stutter-cut", "interaction/rapid-fire", "effects/rgb-punch", "data/speed-ticker", "outro/flash-cta"],
    },
    "deadpan": {
        "feel": "Calm, dry, high-contrast negative space",
        "bpm": 96,
        "transitions": "Generous whitespace, deliberate slow fades",
        "shot_recipes": ["typography/quiet-statement", "ui-entrance/clean-frame", "interaction/single-click", "data/plain-fact", "transition/breathing-space", "outro/minimal-link"],
    },
    "cinematic": {
        "feel": "Trailer-scale, dramatic lighting and depth",
        "bpm": 110,
        "transitions": "Dramatic wipes, 2.5D camera push-ins, rim-lit UI",
        "shot_recipes": ["opening/cinematic-rise", "camera/dolly-push", "effects/spotlight-sweep", "data/hero-stat-reveal", "transition/luma-wipe", "outro/epic-title"],
    },
    "app-store": {
        "feel": "Clean feature cards in smooth motion",
        "bpm": 120,
        "transitions": "Smooth horizontal/vertical card slides with tactile clicks",
        "shot_recipes": ["opening/app-icon-burst", "ui-entrance/feature-bento", "interaction/tap-ripple", "data/badge-highlight", "transition/card-swipe", "outro/download-card"],
    },
}

FORMAT_SPECS: Dict[str, Tuple[int, int, str]] = {
    "landscape": (1920, 1080, "16:9"),
    "vertical": (1080, 1920, "9:16"),
    "square": (1080, 1080, "1:1"),
}

IGNORED_DIRS = {
    "node_modules", "dist", "build", "venv",
    "__pycache__", "secrets", "credentials",
}
IGNORED_FILE_PATTERNS = re.compile(
    r"(\.env(\..+)?|.*\.(pem|key|pfx|p12|sqlite|db|lock)|id_rsa.*|.*secret.*|.*credential.*|.*oauth.*\.json)$",
    re.IGNORECASE,
)
HEX_COLOR_RE = re.compile(r"#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b")
METRIC_RE = re.compile(
    r"\b(\d+(?:[.,]\d+)?\s*(?:x|×|%|ms|s|сек|мин|ч|GB|MB|KB|TB|fps|k\+|M\+|\$|₽|€|배|倍))\b",
    re.IGNORECASE,
)


def is_url(source: str) -> bool:
    parsed = urllib.parse.urlparse(source)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def redact_sensitive(text: str) -> str:
    """Strip potential emails, bearer tokens, or private keys from extracted text."""
    text = re.sub(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+", "[redacted-email]", text)
    text = re.sub(r"\b(sk-[a-zA-Z0-9]{16,}|ghp_[a-zA-Z0-9]{16,}|AIza[0-9A-Za-z-_]{20,})\b", "[redacted-key]", text)
    return text


def inspect_repo(repo_path: Path) -> Dict[str, Any]:
    title = repo_path.name
    tagline = ""
    highlights: List[str] = []
    metrics: List[str] = []
    colors: List[str] = []
    fonts: List[str] = []
    components: List[str] = []

    # 1. Check package.json or pyproject.toml
    pkg_json = repo_path / "package.json"
    if pkg_json.is_file():
        try:
            data = json.loads(pkg_json.read_text(encoding="utf-8", errors="ignore"))
            if isinstance(data.get("name"), str) and data["name"].strip():
                title = data["name"].strip()
            if isinstance(data.get("description"), str) and data["description"].strip():
                tagline = redact_sensitive(data["description"].strip())
        except Exception:
            pass

    pyproject = repo_path / "pyproject.toml"
    if pyproject.is_file() and not tagline:
        try:
            raw = pyproject.read_text(encoding="utf-8", errors="ignore")
            m_name = re.search(r'^\s*name\s*=\s*["\']([^"\']+)["\']', raw, re.MULTILINE)
            m_desc = re.search(r'^\s*description\s*=\s*["\']([^"\']+)["\']', raw, re.MULTILINE)
            if m_name:
                title = m_name.group(1).strip()
            if m_desc:
                tagline = redact_sensitive(m_desc.group(1).strip())
        except Exception:
            pass

    # 2. Check README.md
    for readme_name in ("README.md", "readme.md", "PRODUCT.md", "SKILL.md"):
        readme_file = repo_path / readme_name
        if readme_file.is_file():
            try:
                lines = readme_file.read_text(encoding="utf-8", errors="ignore").splitlines()
                for line in lines[:80]:
                    clean = redact_sensitive(line.strip())
                    if clean.startswith("# ") and len(clean) > 2 and title == repo_path.name:
                        title = re.sub(r"^#+\s*", "", clean).strip()
                    elif not tagline and clean and not clean.startswith(("#", "!", "[", "<", "|", "-", "`", ">")):
                        if len(clean) >= 20:
                            tagline = clean[:180]
                    elif clean.startswith(("- ", "* ")) and len(clean) > 12 and len(highlights) < 6:
                        bullet = re.sub(r"^[-*]\s+", "", clean)
                        bullet = re.sub(r"\*\*([^*]+)\*\*", r"\1", bullet)
                        highlights.append(bullet[:110])
                full_text = "\n".join(lines[:150])
                for m in METRIC_RE.findall(full_text):
                    if m not in metrics and len(metrics) < 6:
                        metrics.append(m)
            except Exception:
                pass
            break

    # 3. Walk top 2 levels for CSS colors, fonts, and UI component names
    scanned_files = 0
    for root, dirs, files in os.walk(repo_path):
        dirs[:] = [d for d in dirs if d not in IGNORED_DIRS and not d.startswith(".")]
        rel_depth = len(Path(root).relative_to(repo_path).parts)
        if rel_depth > 3:
            continue
        for fname in files:
            if IGNORED_FILE_PATTERNS.match(fname):
                continue
            fpath = Path(root) / fname
            suffix = fpath.suffix.lower()
            if suffix in (".tsx", ".jsx", ".vue", ".svelte") and len(components) < 8:
                comp_name = fpath.stem
                if comp_name.lower() not in ("index", "app", "main", "layout", "page"):
                    components.append(comp_name)
            if suffix in (".css", ".scss", ".ts", ".tsx", ".html") and scanned_files < 20:
                scanned_files += 1
                try:
                    chunk = fpath.read_text(encoding="utf-8", errors="ignore")[:16000]
                    for hex_col in HEX_COLOR_RE.findall(chunk):
                        norm = hex_col.upper()
                        if norm not in colors and len(colors) < 6:
                            colors.append(norm)
                    for font_m in re.findall(r"font-family\s*:\s*([^;}{]+)", chunk, re.IGNORECASE):
                        f_clean = font_m.strip().split(",")[0].strip(" '\"")
                        if f_clean and f_clean not in fonts and len(fonts) < 4:
                            fonts.append(f_clean)
                except Exception:
                    pass

    if not tagline:
        tagline = f"{title} — fast, automated workflow built for immediate results."
    if not highlights:
        highlights = [
            f"Instant setup and zero-config launch for {title}",
            "Real-time execution with deterministic output",
            "Production-ready artifacts in a single command",
        ]
    if not colors:
        colors = ["#0F172A", "#FACC15", "#38BDF8", "#F8FAFC"]
    if not fonts:
        fonts = ["Inter", "JetBrains Mono"]

    return {
        "source_type": "repository",
        "source": str(repo_path.resolve()),
        "title": title,
        "tagline": tagline,
        "highlights": highlights[:4],
        "hero_metrics": metrics[:4] or ["20s", "30fps", "0 config"],
        "ui_components": components[:6] or ["HeroView", "ActionFlow", "ResultCard"],
        "palette": colors[:5],
        "fonts": fonts[:3],
    }


def inspect_url(url: str) -> Dict[str, Any]:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"Unsupported URL scheme: {parsed.scheme}")
    host = parsed.netloc
    title = host
    tagline = ""
    highlights: List[str] = []
    colors: List[str] = []
    metrics: List[str] = []

    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) BragLaunchInspector/1.0"},
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw_html = resp.read(250_000).decode("utf-8", errors="ignore")
        # Strip script and style execution blocks before text extraction (Prompt-Injection Gate)
        for hex_col in HEX_COLOR_RE.findall(raw_html):
            norm = hex_col.upper()
            if norm not in colors and len(colors) < 5:
                colors.append(norm)
        clean_html = re.sub(r"<script\b[^>]*>.*?</script>", " ", raw_html, flags=re.IGNORECASE | re.DOTALL)
        clean_html = re.sub(r"<style\b[^>]*>.*?</style>", " ", clean_html, flags=re.IGNORECASE | re.DOTALL)

        m_title = re.search(r"<title[^>]*>(.*?)</title>", clean_html, re.IGNORECASE | re.DOTALL)
        if m_title:
            title = html.unescape(re.sub(r"\s+", " ", m_title.group(1)).strip())[:80]

        m_desc = re.search(
            r'<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']+)["\']',
            clean_html,
            re.IGNORECASE,
        )
        if not m_desc:
            m_desc = re.search(
                r'<meta[^>]+property=["\']og:description["\'][^>]+content=["\']([^"\']+)["\']',
                clean_html,
                re.IGNORECASE,
            )
        if m_desc:
            tagline = redact_sensitive(html.unescape(m_desc.group(1).strip()))[:180]

        for h_match in re.findall(r"<h[1-3][^>]*>(.*?)</h[1-3]>", clean_html, re.IGNORECASE | re.DOTALL):
            h_text = redact_sensitive(html.unescape(re.sub(r"<[^>]+>", " ", h_match)))
            h_text = re.sub(r"\s+", " ", h_text).strip()
            if 6 <= len(h_text) <= 100 and h_text not in highlights and len(highlights) < 5:
                highlights.append(h_text)

        for m in METRIC_RE.findall(clean_html):
            if m not in metrics and len(metrics) < 5:
                metrics.append(m)
    except Exception as exc:
        tagline = f"Live web product at {host} (offline/fallback inspection: {type(exc).__name__})"

    if not tagline:
        tagline = f"{title} — modern web platform at {host}."
    if not highlights:
        highlights = [
            f"Entry flow on {host}",
            "Core interactive workflow in one click",
            "Instant verified output",
        ]
    if not colors:
        colors = ["#090D16", "#FACC15", "#3B82F6", "#FFFFFF"]

    return {
        "source_type": "website",
        "source": url,
        "title": title,
        "tagline": tagline,
        "highlights": highlights[:4],
        "hero_metrics": metrics[:4] or ["10x faster", "100% live"],
        "ui_components": ["LandingHero", "InteractiveDemo", "LiveResult"],
        "palette": colors[:5],
        "fonts": ["Inter", "System UI"],
    }


def compute_min_read_sec(text: str) -> float:
    words = [w for w in re.split(r"\s+", text.strip()) if w]
    return round(max(1.2, len(words) * 0.3 + 0.4), 2)


def build_six_beat_spec(
    info: Dict[str, Any],
    tone_key: str,
    fmt_key: str,
    duration_sec: float,
    bpm_override: Optional[int],
) -> Dict[str, Any]:
    preset = TONE_PRESETS[tone_key]
    bpm = bpm_override or int(preset["bpm"])
    beat_sec = 60.0 / bpm
    width, height, aspect = FORMAT_SPECS[fmt_key]
    fps = 30
    total_frames = int(round(duration_sec * fps))

    hl = info["highlights"]
    h1 = hl[0] if len(hl) > 0 else "One command from input to finished output"
    h2 = hl[1] if len(hl) > 1 else "Real UI components in live action"
    h3 = hl[2] if len(hl) > 2 else "Ready to ship with zero manual boilerplate"
    metric = info["hero_metrics"][0] if info["hero_metrics"] else "20s"

    # Proportional 6-beat windows (sum = 1.0 of duration_sec), snapped to nearest frame
    raw_windows = [
        ("beat_1_hook", "Hook — Stop the Scroll", 0.00, 0.125, f"{info['title']}: {metric}", "Immediate visual hook + bold claim"),
        ("beat_2_reveal", "Reveal — Product in Context", 0.125, 0.300, info["tagline"][:90], "Real shell entrance + brand palette lock"),
        ("beat_3_action_1", "Highlight 1 — Entry to Action", 0.300, 0.500, h1[:85], f"Live interaction in {info['ui_components'][0]}"),
        ("beat_4_action_2", "Highlight 2 — Action to Proof", 0.500, 0.700, h2[:85], "Data counter / live result verification"),
        ("beat_5_payoff", "Payoff — Speed & Scale", 0.700, 0.875, h3[:85], "Rapid beat-synced payoff sequence"),
        ("beat_6_outro", "Punchline & CTA Outro (Poster Frame)", 0.875, 1.000, f"{info['title']} — Try it now", "Settled lockup for Frame-0 poster thumbnail"),
    ]

    beats: List[Dict[str, Any]] = []
    for idx, (beat_id, label, r_start, r_end, on_screen_text, visual_action) in enumerate(raw_windows):
        start_s = round(duration_sec * r_start, 2)
        end_s = round(duration_sec * r_end, 2)
        dur_s = round(end_s - start_s, 2)
        start_frame = int(round(start_s * fps))
        end_frame = total_frames if idx == len(raw_windows) - 1 else int(round(end_s * fps))
        min_read_s = compute_min_read_sec(on_screen_text)
        nearest_beat_index = int(round(start_s / beat_sec))

        beats.append({
            "index": idx + 1,
            "id": beat_id,
            "label": label,
            "start_sec": start_s,
            "end_sec": end_s,
            "duration_sec": dur_s,
            "start_frame": start_frame,
            "end_frame": end_frame,
            "beat_grid_index": nearest_beat_index,
            "shot_recipe": preset["shot_recipes"][idx],
            "on_screen_copy": on_screen_text,
            "min_settled_read_sec": min_read_s,
            "reading_budget_ok": dur_s >= min_read_s,
            "visual_direction": visual_action,
            "transition_out": "dip-through-background (staggered out/in, zero muddy crossfade)" if idx < 5 else "hold-settled-for-poster",
        })

    share_copy = {
        "telegram_channel_ru": (
            f"Я собрал {info['title']} — {info['tagline']}\n\n"
            f"Что внутри на практике:\n"
            f"— {h1}\n"
            f"— {h2}\n"
            f"— Ключевой замер: {metric}\n\n"
            f"Двадцать секунд живого интерфейса — в ролике выше."
        ),
        "linkedin_en": (
            f"Built {info['title']}: {info['tagline']}\n\n"
            f"Instead of slides describing the workflow, here is the actual product in a 20-second cut:\n"
            f"• {h1}\n"
            f"• {h2}\n"
            f"• Key benchmark: {metric}\n\n"
            f"Source / live link: {info['source']}"
        ),
        "x_twitter_en": (
            f"{info['title']} — {info['tagline'][:110]}\n\n"
            f"{h1[:70]}. {metric}.\n"
            f"20s launch cut ↓"
        ),
    }

    return {
        "schema": "antigravity.brag_launch_spec.v1",
        "origin": "latent-spaces/brag (MIT)",
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "model_canon": "claude-opus-5-5",
        "product": info,
        "video_spec": {
            "tone": tone_key,
            "tone_feel": preset["feel"],
            "format": fmt_key,
            "aspect_ratio": aspect,
            "width": width,
            "height": height,
            "fps": fps,
            "duration_sec": duration_sec,
            "total_frames": total_frames,
            "soundtrack": {
                "bpm": bpm,
                "beat_interval_sec": round(beat_sec, 4),
                "mix_rule": "Music + UI SFX in one key on the same frame-0 beat grid; duck bed -5 dB under voice if narrated",
                "transitions_rule": preset["transitions"],
            },
            "poster_rule": "Extract strongest settled frame to brag.jpg and replace frame 0 of brag.mp4 without shifting duration or audio sync",
        },
        "beats": beats,
        "share_copy": share_copy,
    }


def render_markdown_plan(spec: Dict[str, Any]) -> str:
    p = spec["product"]
    v = spec["video_spec"]
    lines = [
        f"# /brag-slim Launch Plan — {p['title']}",
        "",
        f"- **Source (`{p['source_type']}`)**: `{p['source']}`",
        f"- **Model Canon**: `{spec['model_canon']}`",
        f"- **Format**: `{v['format']}` (`{v['width']}x{v['height']}`, `{v['aspect_ratio']}`, `{v['fps']}fps`, `{v['duration_sec']}s` / `{v['total_frames']} frames`)",
        f"- **Tone**: `{v['tone']}` — {v['tone_feel']}",
        f"- **Sound Grid**: `{v['soundtrack']['bpm']} BPM` (`{v['soundtrack']['beat_interval_sec']}s` per beat)",
        f"- **Palette**: `{', '.join(p['palette'])}` | **Fonts**: `{', '.join(p['fonts'])}`",
        "",
        "## 1. Product Positioning",
        f"- **One-line pitch**: {p['tagline']}",
        f"- **Hero metrics**: `{', '.join(p['hero_metrics'])}`",
        f"- **UI surfaces to animate**: `{', '.join(p['ui_components'])}`",
        "",
        "## 2. Six-Beat 20-Second Storyboard",
        "",
        "| # | Window | Frames | Shot Recipe | On-Screen Copy | Min Read | Visual Action |",
        "|---|---|---|---|---|---|---|",
    ]
    for b in spec["beats"]:
        ok_badge = "PASS" if b["reading_budget_ok"] else "TRIM COPY"
        lines.append(
            f"| {b['index']} | `{b['start_sec']:.1f}–{b['end_sec']:.1f}s` | `{b['start_frame']}–{b['end_frame']}` | "
            f"`{b['shot_recipe']}` | {b['on_screen_copy']} | `{b['min_settled_read_sec']}s` ({ok_badge}) | {b['visual_direction']} |"
        )

    lines.extend([
        "",
        "## 3. Pre-Render QA Checklist",
        "- [ ] Inspect settled still from every beat (1–6) AND mid-transition frames.",
        "- [ ] Zero muddy crossfades between busy UI screens (stagger out → in or dip through background).",
        "- [ ] Extract strongest settled frame to `brag.jpg` and bake into frame 0 of `brag.mp4`.",
        "- [ ] Run `python ~/.gemini/config/skills/video-editor/scripts/delivery_qa/validate_render.py brag.mp4`.",
        "",
    ])
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate a 20-second /brag-slim product launch video spec, storyboard, and social copy."
    )
    parser.add_argument("source", help="Path to local project repository or live HTTP(S) URL")
    parser.add_argument(
        "--tone",
        choices=sorted(TONE_PRESETS.keys()),
        default="default",
        help="Visual and rhythmic tone preset (default: default)",
    )
    parser.add_argument(
        "--format",
        choices=sorted(FORMAT_SPECS.keys()),
        default="landscape",
        help="Output aspect ratio format (landscape=1920x1080, vertical=1080x1920, square=1080x1080)",
    )
    parser.add_argument("--duration", type=float, default=20.0, help="Target duration in seconds (sweet spot: 18-22s)")
    parser.add_argument("--bpm", type=int, default=None, help="Override music BPM grid")
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path("./video-jobs/brag-output"),
        help="Output directory for brag-plan.json, brag-plan.md, and share-copy.txt",
    )
    parser.add_argument("--json", action="store_true", help="Print generated JSON spec to stdout")
    args = parser.parse_args(argv)

    if args.duration < 10.0 or args.duration > 45.0:
        parser.error("--duration must be between 10 and 45 seconds (sweet spot is 20s).")

    if is_url(args.source):
        info = inspect_url(args.source)
    else:
        repo_path = Path(args.source)
        if not repo_path.exists():
            parser.error(f"Source path does not exist and is not an HTTP(S) URL: {args.source}")
        info = inspect_repo(repo_path if repo_path.is_dir() else repo_path.parent)

    spec = build_six_beat_spec(info, args.tone, args.format, args.duration, args.bpm)

    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "work").mkdir(parents=True, exist_ok=True)

    plan_json_path = out_dir / "brag-plan.json"
    plan_md_path = out_dir / "brag-plan.md"
    share_path = out_dir / "share-copy.txt"

    plan_json_path.write_text(json.dumps(spec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    plan_md_path.write_text(render_markdown_plan(spec), encoding="utf-8")

    sc = spec["share_copy"]
    share_text = (
        "=== TELEGRAM (@your_handle) ===\n"
        f"{sc['telegram_channel_ru']}\n\n"
        "=== LINKEDIN ===\n"
        f"{sc['linkedin_en']}\n\n"
        "=== X / TWITTER ===\n"
        f"{sc['x_twitter_en']}\n"
    )
    share_path.write_text(share_text, encoding="utf-8")

    if args.json:
        print(json.dumps(spec, indent=2, ensure_ascii=False))
    else:
        print(f"[brag-slim] Generated 20s launch spec for '{info['title']}' in: {out_dir}")
        print(f"  - Plan JSON : {plan_json_path}")
        print(f"  - Storyboard: {plan_md_path}")
        print(f"  - Share Copy: {share_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
