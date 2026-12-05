#!/usr/bin/env python3
"""
render_editorial_diagram.py — Self-contained HTML+SVG editorial diagram generator.
Provenance: origin: cathrynlavery/diagram-design (#315, MIT), adapted for Antigravity skill hub.
Rule: No drop shadows. No Mermaid slop. Self-contained single HTML+SVG file.
"""

from __future__ import annotations
import argparse
import html
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List

ARCHETYPES_45: List[str] = [
    "architecture", "architecture-delta", "it-current-state", "flowchart", "sequence",
    "state-machine", "er-data-model", "deployment", "dependency-graph", "loop",
    "flywheel", "hub-spoke", "nested", "concentric-rings", "tree",
    "org-chart", "layered-stack", "exploded-axonometric", "axonometric-plan", "matrix-2x2",
    "venn", "pyramid", "funnel", "comparison", "radar",
    "polar", "treemap", "heatmap", "timeline", "process-flow",
    "swimlane", "data-flow", "medallion", "high-level-stack", "dp-integration",
    "dp-security-matrix", "sankey", "fishbone", "wardley-map", "kanban",
    "user-journey", "service-blueprint", "story-map", "uml-class", "db-schema",
]

THEMES: Dict[str, Dict[str, str]] = {
    "minimal-light": {
        "paper": "#F5F5F3",
        "paper2": "#FFFFFF",
        "ink": "#2D3142",
        "muted": "#6B7082",
        "rule": "#D8DBE2",
        "accent": "#BF4520",
        "accent_tint": "#F9EBE6",
    },
    "minimal-dark": {
        "paper": "#0D0E12",
        "paper2": "#161821",
        "ink": "#F3F4F6",
        "muted": "#9CA3AF",
        "rule": "#2A2E3D",
        "accent": "#FFD600",
        "accent_tint": "#2B2608",
    },
    "full-editorial": {
        "paper": "#FAF7F2",
        "paper2": "#F2ECE1",
        "ink": "#1E1E1C",
        "muted": "#6E6A63",
        "rule": "#DED6C8",
        "accent": "#C83E2B",
        "accent_tint": "#F7E4E1",
    },
}


def esc(text: Any) -> str:
    return html.escape(str(text or ""), quote=True)


def default_spec_for(dtype: str) -> Dict[str, Any]:
    return {
        "type": dtype,
        "eyebrow": f"EDITORIAL SCHEMATIC · {dtype.upper()}",
        "title": f"Архитектурный паттерн: {dtype}",
        "subtitle": "Ортогональная сетка, 1–2 фокусных узла, нулевой визуальный шум",
        "caption": "Источник: внутренний инженерный канон · Самодостаточный HTML+SVG артефакт",
        "hub": {"label": "Core Engine", "sub": "STATE & ROUTING"},
        "nodes": [
            {"id": "n1", "tag": "01 · INGEST", "label": "Входной сигнал", "sub": "Raw context & telemetry", "focal": False},
            {"id": "n2", "tag": "02 · SYNTHESIS", "label": "Семантический фильтр", "sub": "Decision routing", "focal": True},
            {"id": "n3", "tag": "03 · EXECUTION", "label": "Генерация артефакта", "sub": "Verified output", "focal": False},
            {"id": "n4", "tag": "04 · FEEDBACK", "label": "Контур калибровки", "sub": "Auto-learning loop", "focal": False},
        ],
    }


def render_node_box(x: float, y: float, w: float, h: float, node: Dict[str, Any]) -> str:
    focal = bool(node.get("focal"))
    fill = "var(--accent-tint)" if focal else "var(--paper-2)"
    stroke = "var(--accent)" if focal else "var(--rule)"
    sw = "1.75" if focal else "1"
    tag = esc(node.get("tag", "NODE"))
    label = esc(node.get("label", "Node"))
    sub = esc(node.get("sub", ""))
    tag_color = "var(--accent)" if focal else "var(--muted)"
    return f"""
    <g class="ed-node">
      <rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="6" fill="var(--paper)" />
      <rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="6" fill="{fill}" stroke="{stroke}" stroke-width="{sw}" />
      <text x="{x + 14:.1f}" y="{y + 22:.1f}" fill="{tag_color}" font-family="var(--font-mono)" font-size="10.5" font-weight="600" letter-spacing="0.06em">{tag}</text>
      <text x="{x + 14:.1f}" y="{y + 44:.1f}" fill="var(--ink)" font-family="var(--font-sans)" font-size="14.5" font-weight="600">{label}</text>
      <text x="{x + 14:.1f}" y="{y + 64:.1f}" fill="var(--muted)" font-family="var(--font-mono)" font-size="11.5">{sub}</text>
    </g>"""


def render_svg_body(spec: Dict[str, Any]) -> str:
    dtype = spec.get("type", "process-flow").lower()
    nodes = spec.get("nodes") or default_spec_for(dtype)["nodes"]
    n = len(nodes)
    parts: List[str] = []

    if dtype in ("flywheel", "loop", "hub-spoke", "polar", "radar", "concentric-rings"):
        cx, cy, r = 460.0, 210.0, 145.0
        parts.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="var(--rule)" stroke-width="1.25" stroke-dasharray="5,4" />')
        hub = spec.get("hub") or {"label": "Core Hub", "sub": "ACCUMULATOR"}
        parts.append(
            f'<circle cx="{cx}" cy="{cy}" r="54" fill="var(--paper-2)" stroke="var(--accent)" stroke-width="1.75" />'
            f'<text x="{cx}" y="{cy - 4}" text-anchor="middle" fill="var(--ink)" font-family="var(--font-sans)" font-size="13.5" font-weight="600">{esc(hub.get("label"))}</text>'
            f'<text x="{cx}" y="{cy + 14}" text-anchor="middle" fill="var(--accent)" font-family="var(--font-mono)" font-size="10">{esc(hub.get("sub"))}</text>'
        )
        bw, bh = 185.0, 76.0
        for i, node in enumerate(nodes[:6]):
            angle = -math.pi / 2 + (2 * math.pi * i) / max(len(nodes[:6]), 1)
            nx = cx + math.cos(angle) * r - bw / 2
            ny = cy + math.sin(angle) * r - bh / 2
            lx = cx + math.cos(angle) * 56
            ly = cy + math.sin(angle) * 56
            ex = cx + math.cos(angle) * (r - 42)
            ey = cy + math.sin(angle) * (r - 42)
            parts.insert(0, f'<line x1="{lx:.1f}" y1="{ly:.1f}" x2="{ex:.1f}" y2="{ey:.1f}" stroke="var(--muted)" stroke-width="1.25" marker-end="url(#arrow)" />')
            parts.append(render_node_box(nx, ny, bw, bh, node))

    elif dtype in ("funnel", "pyramid", "layered-stack", "medallion"):
        top_y = 36.0
        row_h = 74.0
        gap = 14.0
        for i, node in enumerate(nodes[:5]):
            ratio = 1.0 - (i * 0.11 if dtype == "funnel" else (4 - i) * 0.11 if dtype == "pyramid" else 0.0)
            w = 720.0 * ratio
            x = (920.0 - w) / 2.0
            y = top_y + i * (row_h + gap)
            if i < len(nodes[:5]) - 1:
                parts.append(f'<line x1="460" y1="{y + row_h:.1f}" x2="460" y2="{y + row_h + gap:.1f}" stroke="var(--muted)" stroke-width="1.25" marker-end="url(#arrow)" />')
            parts.append(render_node_box(x, y, w, row_h, node))

    elif dtype in ("matrix-2x2", "quadrant", "comparison", "dp-security-matrix"):
        parts.append('<line x1="460" y1="24" x2="460" y2="396" stroke="var(--rule)" stroke-width="1.25" stroke-dasharray="4,4" />')
        parts.append('<line x1="80" y1="210" x2="840" y2="210" stroke="var(--rule)" stroke-width="1.25" stroke-dasharray="4,4" />')
        coords = [(110, 44), (490, 44), (110, 232), (490, 232)]
        for i, node in enumerate(nodes[:4]):
            x, y = coords[i]
            parts.append(render_node_box(x, y, 320, 140, node))

    elif dtype in ("venn",):
        parts.append('<circle cx="370" cy="210" r="135" fill="var(--paper-2)" fill-opacity="0.75" stroke="var(--ink)" stroke-width="1.25" />')
        parts.append('<circle cx="550" cy="210" r="135" fill="var(--accent-tint)" fill-opacity="0.65" stroke="var(--accent)" stroke-width="1.5" />')
        n0 = nodes[0] if len(nodes) > 0 else {"label": "Set A", "sub": "Domain 1"}
        n1 = nodes[1] if len(nodes) > 1 else {"label": "Set B", "sub": "Domain 2"}
        n2 = nodes[2] if len(nodes) > 2 else {"label": "Synthesis", "sub": "Sweet Spot"}
        parts.append(f'<text x="295" y="205" text-anchor="middle" fill="var(--ink)" font-family="var(--font-sans)" font-size="15" font-weight="600">{esc(n0.get("label"))}</text>')
        parts.append(f'<text x="295" y="225" text-anchor="middle" fill="var(--muted)" font-family="var(--font-mono)" font-size="11">{esc(n0.get("sub"))}</text>')
        parts.append(f'<text x="625" y="205" text-anchor="middle" fill="var(--ink)" font-family="var(--font-sans)" font-size="15" font-weight="600">{esc(n1.get("label"))}</text>')
        parts.append(f'<text x="625" y="225" text-anchor="middle" fill="var(--muted)" font-family="var(--font-mono)" font-size="11">{esc(n1.get("sub"))}</text>')
        parts.append(f'<text x="460" y="205" text-anchor="middle" fill="var(--accent)" font-family="var(--font-sans)" font-size="14" font-weight="700">{esc(n2.get("label"))}</text>')
        parts.append(f'<text x="460" y="225" text-anchor="middle" fill="var(--ink)" font-family="var(--font-mono)" font-size="10.5">{esc(n2.get("sub"))}</text>')

    else:
        # Default orthogonal horizontal process-flow / timeline / architecture pipeline
        cols = min(max(n, 1), 4)
        bw = 192.0
        bh = 92.0
        total_w = cols * bw + (cols - 1) * 36.0
        start_x = (920.0 - total_w) / 2.0
        y = 160.0
        for i, node in enumerate(nodes[:cols]):
            x = start_x + i * (bw + 36.0)
            if i < cols - 1:
                x1 = x + bw
                x2 = x + bw + 36.0
                ym = y + bh / 2.0
                stroke = "var(--accent)" if node.get("focal") else "var(--muted)"
                marker = "url(#arrow-accent)" if node.get("focal") else "url(#arrow)"
                parts.insert(0, f'<line x1="{x1:.1f}" y1="{ym:.1f}" x2="{x2 - 4:.1f}" y2="{ym:.1f}" stroke="{stroke}" stroke-width="1.35" marker-end="{marker}" />')
            parts.append(render_node_box(x, y, bw, bh, node))

    return "\n".join(parts)


def build_html(spec: Dict[str, Any], theme_name: str) -> str:
    theme = THEMES.get(theme_name, THEMES["minimal-light"])
    eyebrow = esc(spec.get("eyebrow", "EDITORIAL DIAGRAM"))
    title = esc(spec.get("title", "Editorial Schematic"))
    subtitle = esc(spec.get("subtitle", ""))
    caption = esc(spec.get("caption", "Generated by editorial-diagrams · Zero drop shadows · Orthogonal SVG"))
    svg_content = render_svg_body(spec)
    grid_bg = (
        "background-image: radial-gradient(var(--rule) 1px, transparent 1px); background-size: 18px 18px;"
        if theme_name == "full-editorial"
        else ""
    )

    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{title}</title>
<style>
  :root {{
    --paper: {theme['paper']};
    --paper-2: {theme['paper2']};
    --ink: {theme['ink']};
    --muted: {theme['muted']};
    --rule: {theme['rule']};
    --accent: {theme['accent']};
    --accent-tint: {theme['accent_tint']};
    --font-title: "Instrument Serif", Georgia, "Times New Roman", serif;
    --font-sans: "Geist", "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    --font-mono: "Geist Mono", "IBM Plex Mono", Consolas, monospace;
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    background: var(--paper);
    color: var(--ink);
    font-family: var(--font-sans);
    padding: 36px 24px;
    display: flex;
    justify-content: center;
  }}
  .ed-frame {{
    width: 100%;
    max-width: 980px;
    border: 1px solid var(--rule);
    background: var(--paper);
    padding: 28px 32px 22px;
    {grid_bg}
  }}
  .ed-eyebrow {{
    font-family: var(--font-mono);
    font-size: 11px;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    color: var(--accent);
    margin-bottom: 6px;
  }}
  .ed-title {{
    font-family: var(--font-title);
    font-size: 30px;
    font-weight: 400;
    line-height: 1.18;
    color: var(--ink);
    margin-bottom: 6px;
  }}
  .ed-subtitle {{
    font-size: 14px;
    color: var(--muted);
    margin-bottom: 20px;
  }}
  .ed-canvas {{
    width: 100%;
    height: auto;
    display: block;
    border-top: 1px solid var(--rule);
    border-bottom: 1px solid var(--rule);
    background: var(--paper);
  }}
  .ed-footer {{
    margin-top: 12px;
    display: flex;
    justify-content: space-between;
    font-family: var(--font-mono);
    font-size: 11px;
    color: var(--muted);
  }}
</style>
</head>
<body>
  <article class="ed-frame">
    <div class="ed-eyebrow">{eyebrow}</div>
    <h1 class="ed-title">{title}</h1>
    <p class="ed-subtitle">{subtitle}</p>
    <svg class="ed-canvas" viewBox="0 0 920 420" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="{title}">
      <defs>
        <marker id="arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
          <path d="M 0 1.5 L 8 5 L 0 8.5 z" fill="var(--muted)" />
        </marker>
        <marker id="arrow-accent" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
          <path d="M 0 1.5 L 8 5 L 0 8.5 z" fill="var(--accent)" />
        </marker>
      </defs>
      {svg_content}
    </svg>
    <footer class="ed-footer">
      <span>{caption}</span>
      <span>THEME: {esc(theme_name.upper())}</span>
    </footer>
  </article>
</body>
</html>
"""


def main() -> int:
    parser = argparse.ArgumentParser(description="Render self-contained editorial HTML+SVG diagrams.")
    parser.add_argument("--list-types", action="store_true", help="List all 45 editorial diagram archetypes.")
    parser.add_argument("--type", default="process-flow", help="Archetype name (e.g., flywheel, loop, funnel, matrix-2x2, venn, process-flow).")
    parser.add_argument("--theme", default="minimal-light", choices=list(THEMES.keys()), help="Editorial theme preset.")
    parser.add_argument("--spec", help="Path to JSON spec file or inline JSON string.")
    parser.add_argument("--out", help="Output .html or .svg file path.")
    args = parser.parse_args()

    if args.list_types:
        print(f"Supported Editorial Diagram Archetypes ({len(ARCHETYPES_45)}):")
        for idx, name in enumerate(ARCHETYPES_45, 1):
            print(f"  {idx:02d}. {name}")
        return 0

    if args.spec:
        spec_path = Path(args.spec)
        if spec_path.exists():
            spec = json.loads(spec_path.read_text(encoding="utf-8"))
        else:
            spec = json.loads(args.spec)
        if "type" not in spec:
            spec["type"] = args.type
    else:
        spec = default_spec_for(args.type)

    html_out = build_html(spec, args.theme)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(html_out, encoding="utf-8")
        print(f"OK: wrote {out_path} ({len(html_out)} bytes, type={spec.get('type')}, theme={args.theme})")
    else:
        sys.stdout.write(html_out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
