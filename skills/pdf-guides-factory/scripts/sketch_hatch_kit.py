#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
sketch_hatch_kit.py — Procedural Black-and-Yellow Hatched Sketch Engine (100% Vector SVG + CSS).
Part of the `pdf-guides-factory` skill (Style 01: `exec-sketch-hatched`).

Features:
- Warm Sketchbook Paper (#FBF8F1), Rapidograph Charcoal Ink (#18181B), Signature Yellow Marker (#FFD447),
  plus subtle ExampleProduct LMS Indigo (#1F267A) & Terracotta (#B8583C) ink accents.
- Deterministic procedural hand-drawn primitives:
  * svg_hatch_defs() — 10 vector <pattern> hatches (45° rapidograph, dense shadow hatch, cross-hatch,
    yellow chisel marker hatch, red risk cross-hatch, green safe hatch, indigo/terracotta hatches).
  * rough_line() — double-pass bowed rapidograph stroke with corner overshoots.
  * rough_rect() — sketched rectangle with hatched drop-shadow, base fill, optional hatch overlay,
    and double-pass rapidograph border.
  * marker_sweep() — angled chisel-tip highlighter sweep (#FFD447) behind headings/metrics.
  * rough_circle() — double-loop hand-sketched circle/badge.
  * rough_arrow() — curved hand-drawn connector arrow with two-stroke pen arrowhead and optional pill label.
  * sketch_stamp() — tilted double-border stamp with hatched tint.
  * hatched_bar() — sketched meter/bar chart cell with marker + diagonal pen hatching.
"""

from __future__ import annotations
import html
import math
import random
from typing import Optional


PALETTE = {
    "paper": "#FBF8F1",
    "paper_card": "#FFFDF9",
    "paper_warm": "#F5EFE2",
    "ink": "#18181B",
    "ink_soft": "#3F3F46",
    "ink_muted": "#71717A",
    "yellow": "#FFD447",
    "yellow_soft": "#FFF3B0",
    "yellow_deep": "#D97706",
    "red": "#E11D48",
    "red_soft": "#FFE4E6",
    "green": "#15803D",
    "green_soft": "#DCFCE7",
    "lms_indigo": "#1F267A",
    "lms_indigo_soft": "#EEF0FA",
    "lms_terra": "#B8583C",
    "lms_terra_soft": "#F9ECE7",
}


def esc(text: str) -> str:
    return html.escape(str(text), quote=True)


def svg_hatch_defs() -> str:
    """Return <defs> block with procedural pen/marker hatching patterns for inline SVGs."""
    return """
    <defs>
      <!-- Subtle sketchbook dot grid -->
      <pattern id="paper-dots" width="14" height="14" patternUnits="userSpaceOnUse">
        <circle cx="2" cy="2" r="0.7" fill="#D6CFC2" opacity="0.55"/>
      </pattern>

      <!-- 45-deg fine rapidograph pen hatching -->
      <pattern id="hatch-ink-45" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
        <line x1="0" y1="0" x2="0" y2="7" stroke="#18181B" stroke-width="1.05" stroke-opacity="0.15"/>
      </pattern>

      <!-- Dense 45-deg rapidograph drop-shadow hatching -->
      <pattern id="hatch-ink-dense" width="4.5" height="4.5" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
        <line x1="0" y1="0" x2="0" y2="4.5" stroke="#18181B" stroke-width="1.35" stroke-opacity="0.32"/>
      </pattern>

      <!-- Cross-hatching (45 + 135 deg) for dark architectural accents -->
      <pattern id="hatch-ink-cross" width="7" height="7" patternUnits="userSpaceOnUse">
        <path d="M 0,7 L 7,0 M -1,1 L 1,-1 M 6,8 L 8,6" stroke="#18181B" stroke-width="0.95" stroke-opacity="0.17"/>
        <path d="M 0,0 L 7,7 M -1,6 L 1,8 M 6,-1 L 8,1" stroke="#18181B" stroke-width="0.95" stroke-opacity="0.14"/>
      </pattern>

      <!-- Signature Yellow Marker diagonal hatching -->
      <pattern id="hatch-yellow-45" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(-38)">
        <rect width="8" height="8" fill="#FFF7CC" fill-opacity="0.65"/>
        <line x1="0" y1="0" x2="0" y2="8" stroke="#FFD447" stroke-width="3.6" stroke-opacity="0.65"/>
        <line x1="4" y1="0" x2="4" y2="8" stroke="#F59E0B" stroke-width="0.7" stroke-opacity="0.22"/>
      </pattern>

      <!-- Yellow + black pen hatch for highlighted hero bars -->
      <pattern id="hatch-yellow-ink" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
        <rect width="7" height="7" fill="#FFD447" fill-opacity="0.82"/>
        <line x1="0" y1="0" x2="0" y2="7" stroke="#18181B" stroke-width="1.0" stroke-opacity="0.20"/>
      </pattern>

      <!-- Crimson risk cross-hatching -->
      <pattern id="hatch-red-cross" width="7" height="7" patternUnits="userSpaceOnUse">
        <rect width="7" height="7" fill="#FFE4E6" fill-opacity="0.55"/>
        <path d="M 0,7 L 7,0 M -1,1 L 1,-1 M 6,8 L 8,6" stroke="#E11D48" stroke-width="1.05" stroke-opacity="0.24"/>
        <path d="M 0,0 L 7,7 M -1,6 L 1,8 M 6,-1 L 8,1" stroke="#E11D48" stroke-width="0.9" stroke-opacity="0.15"/>
      </pattern>

      <!-- Forest green verified diagonal hatching -->
      <pattern id="hatch-green-45" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
        <rect width="7" height="7" fill="#DCFCE7" fill-opacity="0.55"/>
        <line x1="0" y1="0" x2="0" y2="7" stroke="#15803D" stroke-width="1.15" stroke-opacity="0.24"/>
      </pattern>

      <!-- LMS Indigo diagonal hatching -->
      <pattern id="hatch-indigo-45" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
        <rect width="7" height="7" fill="#EEF0FA" fill-opacity="0.7"/>
        <line x1="0" y1="0" x2="0" y2="7" stroke="#1F267A" stroke-width="1.1" stroke-opacity="0.20"/>
      </pattern>

      <!-- LMS Terracotta diagonal hatching -->
      <pattern id="hatch-terra-45" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
        <rect width="7" height="7" fill="#F9ECE7" fill-opacity="0.7"/>
        <line x1="0" y1="0" x2="0" y2="7" stroke="#B8583C" stroke-width="1.1" stroke-opacity="0.22"/>
      </pattern>
    </defs>
    """


def rough_line(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    seed: int = 1,
    stroke: str = "#18181B",
    sw: float = 1.8,
    passes: int = 2,
    overshoot: float = 2.0,
    dash: str = "",
) -> str:
    """Draw a hand-sketched rapidograph line using 1 or 2 slightly bowed quadratic Bezier passes."""
    rng = random.Random(seed)
    dx = x2 - x1
    dy = y2 - y1
    length = math.hypot(dx, dy)
    if length < 1e-3:
        return ""
    ux, uy = dx / length, dy / length
    nx, ny = -uy, ux

    out = []
    dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
    for p in range(passes):
        ov1 = rng.uniform(0.3, overshoot) if p == 0 else rng.uniform(-0.5, overshoot * 0.6)
        ov2 = rng.uniform(0.3, overshoot) if p == 0 else rng.uniform(-0.5, overshoot * 0.6)
        sx = x1 - ux * ov1 + nx * rng.uniform(-0.55, 0.55)
        sy = y1 - uy * ov1 + ny * rng.uniform(-0.55, 0.55)
        ex = x2 + ux * ov2 + nx * rng.uniform(-0.55, 0.55)
        ey = y2 + uy * ov2 + ny * rng.uniform(-0.55, 0.55)
        bow = rng.uniform(-1.3, 1.3) * min(1.0, length / 120.0)
        mx = (sx + ex) * 0.5 + nx * bow
        my = (sy + ey) * 0.5 + ny * bow
        w = sw if p == 0 else max(0.8, sw * 0.62)
        op = 0.95 if p == 0 else 0.55
        out.append(
            f'<path d="M {sx:.1f} {sy:.1f} Q {mx:.1f} {my:.1f} {ex:.1f} {ey:.1f}" '
            f'fill="none" stroke="{stroke}" stroke-width="{w:.2f}" stroke-opacity="{op}" '
            f'stroke-linecap="round"{dash_attr}/>'
        )
    return "\n".join(out)


def marker_sweep(
    x: float,
    y: float,
    w: float,
    h: float,
    color: str = "#FFD447",
    seed: int = 7,
    opacity: float = 0.90,
    slant: float = 5.0,
) -> str:
    """Draw a chisel-tip marker highlighter sweep with organic edges and subtle fiber streaks."""
    rng = random.Random(seed)
    j1 = rng.uniform(-1.2, 1.2)
    j2 = rng.uniform(-1.2, 1.2)
    j3 = rng.uniform(-1.2, 1.2)
    j4 = rng.uniform(-1.2, 1.2)
    mx = x + w * 0.5
    top_bow = rng.uniform(-1.4, 1.0)
    bot_bow = rng.uniform(-1.0, 1.4)
    path = (
        f"M {x + slant:.1f} {y + j1:.1f} "
        f"Q {mx:.1f} {y + top_bow:.1f} {x + w:.1f} {y + j2:.1f} "
        f"L {x + w - slant:.1f} {y + h + j3:.1f} "
        f"Q {mx:.1f} {y + h + bot_bow:.1f} {x:.1f} {y + h + j4:.1f} Z"
    )
    streak_y = y + h * 0.72
    return (
        f'<g class="marker-sweep">'
        f'<path d="{path}" fill="{color}" fill-opacity="{opacity}"/>'
        f'<line x1="{x + slant + 2:.1f}" y1="{streak_y:.1f}" x2="{x + w - slant - 2:.1f}" y2="{streak_y:.1f}" '
        f'stroke="#D97706" stroke-width="0.9" stroke-opacity="0.22" stroke-linecap="round"/>'
        f'</g>'
    )


def rough_rect(
    x: float,
    y: float,
    w: float,
    h: float,
    seed: int = 10,
    fill: str = "#FFFDF9",
    hatch: Optional[str] = None,
    stroke: str = "#18181B",
    sw: float = 1.9,
    shadow: bool = True,
    shadow_dx: float = 5.0,
    shadow_dy: float = 5.0,
    overshoot: float = 2.2,
    header_band: Optional[str] = None,
    header_h: float = 26.0,
) -> str:
    """
    Draw a sketched card/box:
    1) Hatched drop-shadow offset by (shadow_dx, shadow_dy)
    2) Base paper/color fill
    3) Optional procedural SVG hatch pattern overlay
    4) Optional top header band (e.g. yellow marker or charcoal ink)
    5) Four double-pass rapidograph edges with slight corner overshoots
    """
    parts = ['<g class="rough-rect">']
    if shadow:
        parts.append(
            f'<rect x="{x + shadow_dx:.1f}" y="{y + shadow_dy:.1f}" width="{w:.1f}" height="{h:.1f}" '
            f'fill="url(#hatch-ink-dense)" stroke="#18181B" stroke-width="0.9" stroke-opacity="0.45"/>'
        )
    if fill and fill != "none":
        parts.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" fill="{fill}"/>'
        )
    if hatch:
        parts.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" fill="url(#{hatch})"/>'
        )
    if header_band:
        parts.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{header_h:.1f}" fill="{header_band}"/>'
        )
        parts.append(
            rough_line(x, y + header_h, x + w, y + header_h, seed=seed + 99, stroke=stroke, sw=sw * 0.85, passes=2, overshoot=1.5)
        )

    parts.append(rough_line(x, y, x + w, y, seed=seed + 1, stroke=stroke, sw=sw, overshoot=overshoot))
    parts.append(rough_line(x + w, y, x + w, y + h, seed=seed + 2, stroke=stroke, sw=sw, overshoot=overshoot))
    parts.append(rough_line(x + w, y + h, x, y + h, seed=seed + 3, stroke=stroke, sw=sw, overshoot=overshoot))
    parts.append(rough_line(x, y + h, x, y, seed=seed + 4, stroke=stroke, sw=sw, overshoot=overshoot))
    parts.append("</g>")
    return "\n".join(parts)


def rough_circle(
    cx: float,
    cy: float,
    r: float,
    seed: int = 21,
    fill: str = "#FFD447",
    hatch: Optional[str] = None,
    stroke: str = "#18181B",
    sw: float = 1.9,
    shadow: bool = True,
) -> str:
    """Draw a double-loop hand-sketched circle/badge with optional hatched shadow."""
    rng = random.Random(seed)
    parts = ['<g class="rough-circle">']
    if shadow:
        parts.append(
            f'<circle cx="{cx + 3.2:.1f}" cy="{cy + 3.2:.1f}" r="{r:.1f}" '
            f'fill="url(#hatch-ink-dense)" stroke="#18181B" stroke-width="0.7" stroke-opacity="0.35"/>'
        )
    if fill and fill != "none":
        parts.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="{fill}"/>')
    if hatch:
        parts.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="url(#{hatch})"/>')

    for p in range(2):
        pts = []
        steps = 16
        for i in range(steps + 1):
            ang = (2 * math.pi * i) / steps
            rad = r + rng.uniform(-1.1, 1.1) * (0.8 if p == 0 else 1.2)
            px = cx + math.cos(ang) * rad
            py = cy + math.sin(ang) * rad
            pts.append(f"{px:.1f},{py:.1f}")
        w = sw if p == 0 else max(0.85, sw * 0.65)
        op = 0.95 if p == 0 else 0.55
        parts.append(
            f'<polyline points="{" ".join(pts)}" fill="none" stroke="{stroke}" '
            f'stroke-width="{w:.2f}" stroke-opacity="{op}" stroke-linecap="round" stroke-linejoin="round"/>'
        )
    parts.append("</g>")
    return "\n".join(parts)


def rough_arrow(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    seed: int = 33,
    color: str = "#18181B",
    sw: float = 2.0,
    curve: float = 0.08,
    label: str = "",
    label_bg: str = "#FBF8F1",
    dash: str = "",
) -> str:
    """Draw a slightly curved hand-sketched arrow with open pen arrowhead and optional pill label."""
    rng = random.Random(seed)
    dx = x2 - x1
    dy = y2 - y1
    length = math.hypot(dx, dy)
    if length < 1e-3:
        return ""
    ux, uy = dx / length, dy / length
    nx, ny = -uy, ux
    mx = (x1 + x2) * 0.5 + nx * (length * curve)
    my = (y1 + y2) * 0.5 + ny * (length * curve)

    # Tangent at endpoint (x2, y2) for quadratic Bezier from (mx, my) to (x2, y2)
    tx, ty = x2 - mx, y2 - my
    tlen = math.hypot(tx, ty) or 1.0
    tx, ty = tx / tlen, ty / tlen
    px, py = -ty, tx

    head_len = 9.5
    head_w = 4.6
    hx1 = x2 - tx * head_len + px * head_w + rng.uniform(-0.5, 0.5)
    hy1 = y2 - ty * head_len + py * head_w + rng.uniform(-0.5, 0.5)
    hx2 = x2 - tx * head_len - px * head_w + rng.uniform(-0.5, 0.5)
    hy2 = y2 - ty * head_len - py * head_w + rng.uniform(-0.5, 0.5)

    dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
    parts = [
        f'<g class="rough-arrow">',
        f'<path d="M {x1:.1f} {y1:.1f} Q {mx:.1f} {my:.1f} {x2:.1f} {y2:.1f}" '
        f'fill="none" stroke="{color}" stroke-width="{sw:.2f}" stroke-linecap="round"{dash_attr}/>',
        f'<path d="M {x1 + 0.6:.1f} {y1 - 0.5:.1f} Q {mx - 0.7:.1f} {my + 0.6:.1f} {x2:.1f} {y2:.1f}" '
        f'fill="none" stroke="{color}" stroke-width="{sw * 0.58:.2f}" stroke-opacity="0.55" stroke-linecap="round"{dash_attr}/>',
        f'<path d="M {hx1:.1f} {hy1:.1f} L {x2:.1f} {y2:.1f} L {hx2:.1f} {hy2:.1f}" '
        f'fill="none" stroke="{color}" stroke-width="{sw * 1.05:.2f}" stroke-linecap="round" stroke-linejoin="round"/>',
    ]
    if label:
        lx = 0.25 * x1 + 0.5 * mx + 0.25 * x2
        ly = 0.25 * y1 + 0.5 * my + 0.25 * y2
        bw = max(44.0, len(label) * 6.4 + 14.0)
        bh = 17.0
        parts.append(
            f'<rect x="{lx - bw / 2:.1f}" y="{ly - bh / 2:.1f}" width="{bw:.1f}" height="{bh:.1f}" '
            f'rx="3" fill="{label_bg}" stroke="{color}" stroke-width="1.2"/>'
        )
        parts.append(
            f'<text x="{lx:.1f}" y="{ly + 3.8:.1f}" text-anchor="middle" '
            f'font-family="JetBrains Mono, Consolas, monospace" font-size="9.5" font-weight="700" fill="{color}">'
            f'{esc(label)}</text>'
        )
    parts.append("</g>")
    return "\n".join(parts)


def sketch_stamp(
    x: float,
    y: float,
    w: float,
    h: float,
    text: str,
    color: str = "#E11D48",
    hatch: str = "hatch-red-cross",
    angle: float = -3.5,
    seed: int = 55,
) -> str:
    """Draw an angled hand-stamped badge with double rough border and hatched background."""
    cx = x + w * 0.5
    cy = y + h * 0.5
    inner = rough_rect(
        x, y, w, h, seed=seed, fill="#FFFDF9", hatch=hatch, stroke=color, sw=2.1, shadow=False, overshoot=1.8
    )
    return (
        f'<g transform="rotate({angle:.1f} {cx:.1f} {cy:.1f})">'
        f'{inner}'
        f'<rect x="{x + 3:.1f}" y="{y + 3:.1f}" width="{w - 6:.1f}" height="{h - 6:.1f}" '
        f'fill="none" stroke="{color}" stroke-width="0.9" stroke-dasharray="4,2"/>'
        f'<text x="{cx:.1f}" y="{cy + 4.2:.1f}" text-anchor="middle" '
        f'font-family="JetBrains Mono, Inter, sans-serif" font-size="11" font-weight="800" '
        f'letter-spacing="0.08em" fill="{color}">{esc(text)}</text>'
        f'</g>'
    )


def hatched_bar(
    x: float,
    y: float,
    w: float,
    h: float,
    pct: float,
    fill_color: str = "#FFD447",
    hatch_id: str = "hatch-ink-45",
    seed: int = 77,
) -> str:
    """Draw a sketched progress/metric bar with marker base + diagonal rapidograph hatching."""
    pct_clamped = max(0.0, min(100.0, pct))
    fw = max(4.0, w * (pct_clamped / 100.0))
    parts = [
        f'<g class="hatched-bar">',
        f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" fill="#F3EEE3"/>',
        f'<rect x="{x:.1f}" y="{y:.1f}" width="{fw:.1f}" height="{h:.1f}" fill="{fill_color}"/>',
        f'<rect x="{x:.1f}" y="{y:.1f}" width="{fw:.1f}" height="{h:.1f}" fill="url(#{hatch_id})"/>',
        rough_line(x + fw, y, x + fw, y + h, seed=seed + 5, stroke="#18181B", sw=1.6, passes=1, overshoot=1.0),
        rough_rect(x, y, w, h, seed=seed, fill="none", hatch=None, stroke="#18181B", sw=1.6, shadow=False, overshoot=1.5),
        f'</g>',
    ]
    return "\n".join(parts)


def sketch_base_css() -> str:
    """Return print-ready A4 CSS for Style 01 (`exec-sketch-hatched`)."""
    return """
    @page {
      size: A4 portrait;
      margin: 0;
    }
    * {
      box-sizing: border-box;
      margin: 0;
      padding: 0;
      -webkit-print-color-adjust: exact !important;
      print-color-adjust: exact !important;
    }
    body {
      background: #FBF8F1;
      color: #18181B;
      font-family: 'Inter', 'Segoe UI', system-ui, -apple-system, sans-serif;
      font-size: 9.4pt;
      line-height: 1.38;
    }
    .sketch-page {
      width: 210mm;
      height: 297mm;
      position: relative;
      overflow: hidden;
      background-color: #FBF8F1;
      background-image: radial-gradient(#D5CEC0 0.75px, transparent 0.75px);
      background-size: 14px 14px;
      padding: 11mm 12mm 10mm 12mm;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
      page-break-after: always;
    }
    .sketch-page:last-child {
      page-break-after: auto;
    }
    .sketch-topbar {
      display: flex;
      justify-content: space-between;
      align-items: center;
      border-bottom: 2.2px solid #18181B;
      padding-bottom: 5px;
      margin-bottom: 7px;
      font-family: 'JetBrains Mono', 'Consolas', monospace;
      font-size: 7.8pt;
      font-weight: 700;
      letter-spacing: 0.05em;
      text-transform: uppercase;
    }
    .sketch-tag {
      background: #FFD447;
      color: #18181B;
      border: 1.8px solid #18181B;
      padding: 1.5px 7px;
      box-shadow: 2.5px 2.5px 0 #18181B;
      font-weight: 800;
    }
    .sketch-tag-indigo {
      background: #EEF0FA;
      color: #1F267A;
      border: 1.6px solid #1F267A;
      padding: 1.5px 7px;
      box-shadow: 2px 2px 0 #1F267A;
      font-weight: 800;
    }
    .sketch-tag-terra {
      background: #F9ECE7;
      color: #B8583C;
      border: 1.6px solid #B8583C;
      padding: 1.5px 7px;
      box-shadow: 2px 2px 0 #B8583C;
      font-weight: 800;
    }
    .sketch-card {
      background: #FFFDF9;
      border: 2px solid #18181B;
      box-shadow: 4px 4px 0 #18181B;
      padding: 8px 10px;
      position: relative;
    }
    .sketch-card-yellow {
      background: #FFFBEB;
      border: 2px solid #18181B;
      box-shadow: 4px 4px 0 #18181B;
      padding: 8px 10px;
      position: relative;
    }
    .sketch-hl {
      background: linear-gradient(104deg, rgba(255,212,71,0) 0.9%, rgba(255,212,71,0.95) 2.4%, rgba(255,212,71,0.85) 97%, rgba(255,212,71,0) 99%);
      padding: 0 4px;
      font-weight: 800;
    }
    .sketch-footer {
      display: flex;
      justify-content: space-between;
      align-items: center;
      border-top: 2px solid #18181B;
      padding-top: 4px;
      margin-top: 6px;
      font-family: 'JetBrains Mono', 'Consolas', monospace;
      font-size: 7.4pt;
      color: #3F3F46;
    }
    """
