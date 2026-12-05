#!/usr/bin/env python3
"""
md_to_html_page.py — Convert a compact Markdown draft (~600 tokens with fenced kpi / flowchart / table / callout / timeline blocks)
into a self-contained single-file offline HTML page/dashboard in 4 themes:
- blueprint (engineering grid & cyan accents)
- shadcn (modern clean SaaS Zinc/Slate cards)
- paper (warm editorial cream & serif headings)
- exec-sketch (canonical dark/yellow #0D0E12 + #FFD600)

Provenance: origin: QingYunA/answer-me-with-html (#464), clean 100% offline Python stdlib implementation (8x token savings vs raw HTML).
"""

from __future__ import annotations
import argparse
import html
import re
import sys
from pathlib import Path
from typing import Dict, List, Tuple

THEMES: Dict[str, Dict[str, str]] = {
    "blueprint": {
        "bg": "#0B132B",
        "surface": "#1C2541",
        "ink": "#E0FBFC",
        "muted": "#8D99AE",
        "border": "#3A506B",
        "accent": "#5BC0BE",
        "badge_bg": "#153243",
        "font_head": "'IBM Plex Mono', Consolas, monospace",
        "font_body": "'Inter', system-ui, sans-serif",
        "extra_bg": "background-image: linear-gradient(rgba(91,192,190,0.07) 1px, transparent 1px), linear-gradient(90deg, rgba(91,192,190,0.07) 1px, transparent 1px); background-size: 24px 24px;",
    },
    "shadcn": {
        "bg": "#09090B",
        "surface": "#18181B",
        "ink": "#FAFAFA",
        "muted": "#A1A1AA",
        "border": "#27272A",
        "accent": "#38BDF8",
        "badge_bg": "#27272A",
        "font_head": "'Geist', 'Inter', system-ui, sans-serif",
        "font_body": "'Geist', 'Inter', system-ui, sans-serif",
        "extra_bg": "",
    },
    "paper": {
        "bg": "#FAF8F5",
        "surface": "#FFFFFF",
        "ink": "#1C1917",
        "muted": "#78716C",
        "border": "#E7E5E4",
        "accent": "#B91C1C",
        "badge_bg": "#F5F5F4",
        "font_head": "Georgia, 'Instrument Serif', serif",
        "font_body": "'Inter', system-ui, sans-serif",
        "extra_bg": "",
    },
    "exec-sketch": {
        "bg": "#0D0E12",
        "surface": "#161821",
        "ink": "#F3F4F6",
        "muted": "#9CA3AF",
        "border": "#FFD600",
        "accent": "#FFD600",
        "badge_bg": "#2B2608",
        "font_head": "'Inter', system-ui, sans-serif",
        "font_body": "'Inter', system-ui, sans-serif",
        "extra_bg": "",
    },
}


def esc(text: str) -> str:
    return html.escape(str(text or "").strip(), quote=True)


def parse_frontmatter(md_text: str) -> Tuple[Dict[str, str], str]:
    meta: Dict[str, str] = {}
    lines = md_text.splitlines()
    if lines and lines[0].strip() == "---":
        for idx in range(1, len(lines)):
            if lines[idx].strip() == "---":
                body = "\n".join(lines[idx + 1 :])
                return meta, body
            if ":" in lines[idx]:
                k, v = lines[idx].split(":", 1)
                meta[k.strip().lower()] = v.strip().strip('"').strip("'")
    return meta, md_text


def render_fenced_block(lang: str, content: str) -> str:
    lang = lang.lower().strip()
    rows = [ln.strip() for ln in content.splitlines() if ln.strip()]

    if lang == "kpi":
        cards = []
        for r in rows:
            parts = [p.strip() for p in r.split("|")]
            label = esc(parts[0]) if len(parts) > 0 else "Metric"
            val = esc(parts[1]) if len(parts) > 1 else "—"
            delta = esc(parts[2]) if len(parts) > 2 else ""
            cards.append(
                f'<div class="kpi-card"><div class="kpi-label">{label}</div>'
                f'<div class="kpi-val">{val}</div>'
                f'{f"<div class=kpi-delta>{delta}</div>" if delta else ""}</div>'
            )
        return f'<div class="kpi-grid">{"".join(cards)}</div>'

    if lang in ("flowchart", "flow"):
        steps_html = []
        for r in rows:
            if "->" in r:
                lhs, rhs = r.split("->", 1)
                lbl = ""
                if ":" in rhs:
                    rhs, lbl = rhs.split(":", 1)
                steps_html.append(
                    f'<div class="flow-edge"><span class="flow-node">{esc(lhs)}</span>'
                    f'<span class="flow-arrow">→{f" <em>{esc(lbl)}</em> →" if lbl else ""}</span>'
                    f'<span class="flow-node flow-node-accent">{esc(rhs)}</span></div>'
                )
            else:
                steps_html.append(f'<div class="flow-edge"><span class="flow-node">{esc(r)}</span></div>')
        return f'<div class="flow-wrap">{"".join(steps_html)}</div>'

    if lang == "table":
        trs = []
        for idx, r in enumerate(rows):
            if set(r.replace("|", "").strip()) <= {"-", ":"}:
                continue
            cells = [c.strip() for c in r.strip("|").split("|")]
            tag = "th" if idx == 0 else "td"
            trs.append("<tr>" + "".join(f"<{tag}>{esc(c)}</{tag}>" for c in cells) + "</tr>")
        return f'<div class="table-wrap"><table>{"".join(trs)}</table></div>'

    if lang == "timeline":
        items = []
        for r in rows:
            parts = [p.strip() for p in r.split("|", 1)]
            when = esc(parts[0])
            what = esc(parts[1]) if len(parts) > 1 else ""
            items.append(f'<div class="tl-item"><span class="tl-when">{when}</span><span class="tl-what">{what}</span></div>')
        return f'<div class="tl-list">{"".join(items)}</div>'

    if lang == "callout":
        return f'<div class="callout-box">{ "<br/>".join(esc(r) for r in rows) }</div>'

    return f"<pre><code>{esc(content)}</code></pre>"


def render_markdown_panel(panel_md: str) -> str:
    fenced_re = re.compile(r"```([a-zA-Z0-9_-]*)\n(.*?)```", re.DOTALL)
    pos = 0
    out: List[str] = []
    for m in fenced_re.finditer(panel_md):
        before = panel_md[pos : m.start()]
        out.append(render_prose_and_tables(before))
        out.append(render_fenced_block(m.group(1), m.group(2)))
        pos = m.end()
    out.append(render_prose_and_tables(panel_md[pos:]))
    return "\n".join(out)


def render_prose_and_tables(chunk: str) -> str:
    lines = chunk.splitlines()
    html_parts: List[str] = []
    in_list = False
    table_buf: List[str] = []

    def flush_table() -> None:
        nonlocal table_buf
        if table_buf:
            html_parts.append(render_fenced_block("table", "\n".join(table_buf)))
            table_buf = []

    for ln in lines:
        s = ln.strip()
        if not s:
            flush_table()
            if in_list:
                html_parts.append("</ul>")
                in_list = False
            continue
        if s.startswith("|") and s.endswith("|"):
            if in_list:
                html_parts.append("</ul>")
                in_list = False
            table_buf.append(s)
            continue
        flush_table()
        if s.startswith("### "):
            if in_list:
                html_parts.append("</ul>")
                in_list = False
            html_parts.append(f"<h3>{esc(s[4:])}</h3>")
        elif s.startswith("- ") or s.startswith("* "):
            if not in_list:
                html_parts.append("<ul>")
                in_list = True
            html_parts.append(f"<li>{esc(s[2:])}</li>")
        elif s.startswith("> "):
            if in_list:
                html_parts.append("</ul>")
                in_list = False
            html_parts.append(f'<div class="callout-box">{esc(s[2:])}</div>')
        else:
            if in_list:
                html_parts.append("</ul>")
                in_list = False
            html_parts.append(f"<p>{esc(s)}</p>")

    flush_table()
    if in_list:
        html_parts.append("</ul>")
    return "\n".join(html_parts)


def convert_md_to_html(md_text: str, theme_name: str = "shadcn", title_override: str | None = None) -> str:
    meta, body = parse_frontmatter(md_text)
    theme_key = (theme_name or meta.get("theme", "shadcn")).lower()
    theme = THEMES.get(theme_key, THEMES["shadcn"])
    title = esc(title_override or meta.get("title", "Visual Explainer Dashboard"))
    subtitle = esc(meta.get("subtitle", f"Theme: {theme_key} · Single-file offline HTML"))

    sections = re.split(r"(?m)^##\s+", body.strip())
    panels_html: List[str] = []
    for idx, sec in enumerate(sections):
        sec = sec.strip()
        if not sec:
            continue
        first_nl = sec.find("\n")
        if first_nl == -1:
            sec_title, sec_body = sec, ""
        else:
            sec_title = sec[:first_nl].strip()
            sec_body = sec[first_nl + 1 :]
        if idx == 0 and not body.lstrip().startswith("## "):
            if sec_title.startswith("# "):
                title = esc(sec_title[2:].strip())
                panels_html.append(f'<section class="panel"><div class="panel-body">{render_markdown_panel(sec_body)}</div></section>')
            else:
                panels_html.append(f'<section class="panel"><div class="panel-body">{render_markdown_panel(sec)}</div></section>')
        else:
            panels_html.append(
                f'<section class="panel"><h2 class="panel-title">{esc(sec_title)}</h2>'
                f'<div class="panel-body">{render_markdown_panel(sec_body)}</div></section>'
            )

    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{title}</title>
<style>
  :root {{
    --bg: {theme['bg']};
    --surface: {theme['surface']};
    --ink: {theme['ink']};
    --muted: {theme['muted']};
    --border: {theme['border']};
    --accent: {theme['accent']};
    --badge-bg: {theme['badge_bg']};
    --font-head: {theme['font_head']};
    --font-body: {theme['font_body']};
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    background: var(--bg);
    color: var(--ink);
    font-family: var(--font-body);
    line-height: 1.55;
    padding: 32px 24px;
    {theme['extra_bg']}
  }}
  .container {{ max-width: 1180px; margin: 0 auto; }}
  header.hero {{
    border-bottom: 1.5px solid var(--border);
    padding-bottom: 18px;
    margin-bottom: 24px;
    display: flex;
    justify-content: space-between;
    align-items: flex-end;
    gap: 16px;
  }}
  .hero h1 {{ font-family: var(--font-head); font-size: 28px; color: var(--ink); }}
  .hero p {{ color: var(--muted); font-size: 13.5px; margin-top: 4px; }}
  .badge {{
    background: var(--badge-bg);
    color: var(--accent);
    border: 1px solid var(--border);
    padding: 4px 10px;
    border-radius: 4px;
    font-size: 11.5px;
    font-family: ui-monospace, Consolas, monospace;
  }}
  .grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(460px, 1fr));
    gap: 18px;
  }}
  .panel {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 20px 22px;
  }}
  .panel-title {{
    font-family: var(--font-head);
    font-size: 17px;
    color: var(--accent);
    margin-bottom: 14px;
    padding-bottom: 8px;
    border-bottom: 1px solid var(--border);
  }}
  .panel-body p, .panel-body ul {{ margin-bottom: 10px; font-size: 14px; }}
  .panel-body ul {{ padding-left: 18px; }}
  .kpi-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(135px, 1fr));
    gap: 12px;
    margin: 10px 0;
  }}
  .kpi-card {{
    background: var(--bg);
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 12px 14px;
  }}
  .kpi-label {{ font-size: 11.5px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }}
  .kpi-val {{ font-size: 24px; font-weight: 700; color: var(--ink); margin-top: 4px; }}
  .kpi-delta {{ font-size: 12px; color: var(--accent); margin-top: 2px; font-weight: 600; }}
  .flow-wrap {{ display: flex; flex-direction: column; gap: 10px; margin: 10px 0; }}
  .flow-edge {{ display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }}
  .flow-node {{
    background: var(--bg);
    border: 1px solid var(--border);
    padding: 6px 12px;
    border-radius: 5px;
    font-size: 13px;
    font-weight: 600;
  }}
  .flow-node-accent {{ border-color: var(--accent); color: var(--accent); }}
  .flow-arrow {{ color: var(--muted); font-size: 13px; font-family: ui-monospace, monospace; }}
  .table-wrap {{ overflow-x: auto; margin: 10px 0; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  th, td {{ border: 1px solid var(--border); padding: 8px 10px; text-align: left; }}
  th {{ background: var(--badge-bg); color: var(--accent); font-weight: 600; }}
  .callout-box {{
    background: var(--badge-bg);
    border-left: 3px solid var(--accent);
    padding: 10px 14px;
    border-radius: 4px;
    font-size: 13.5px;
    margin: 10px 0;
  }}
  .tl-list {{ display: flex; flex-direction: column; gap: 8px; margin: 10px 0; }}
  .tl-item {{ display: flex; gap: 12px; align-items: baseline; }}
  .tl-when {{
    font-family: ui-monospace, monospace;
    font-size: 12px;
    color: var(--accent);
    min-width: 90px;
    font-weight: 600;
  }}
</style>
</head>
<body>
  <div class="container">
    <header class="hero">
      <div>
        <h1>{title}</h1>
        <p>{subtitle}</p>
      </div>
      <span class="badge">THEME: {esc(theme_key.upper())}</span>
    </header>
    <main class="grid">
      {"".join(panels_html)}
    </main>
  </div>
</body>
</html>
"""


DEMO_MD = """---
title: Архитектура и Экономика ИИ-Конвейера
subtitle: Сжатый черновик (600 токенов) → автономная HTML-страница (экономия 8x токенов)
theme: exec-sketch
---

## A. Ключевые показатели (KPI)
```kpi
Скорость извлечения PDF | 0.8 мс | 5x быстрее PyMuPDF
Экономия токенов верстки | 8.2x | ~600 вместо 5000 токенов
Автономность артефакта | 100% | 0 внешних CDN и скриптов
```

## B. Маршрут обработки запроса
```flowchart
Markdown Draft -> md_to_html_page.py: парсинг секций
md_to_html_page.py -> HTML Dashboard: тема exec-sketch / shadcn
HTML Dashboard -> Playwright PDF/PNG: проверка глазами
```

## C. Сравнение тем оформления
| Тема | Основной фон | Акцент | Назначение |
|---|---|---|---|
| exec-sketch | #0D0E12 | #FFD600 | Контрастный тёмно-жёлтый стиль |
| blueprint | #0B132B | #5BC0BE | Инженерная сетка и архитектура |
| shadcn | #09090B | #38BDF8 | Чистый SaaS-дашборд |
| paper | #FAF8F5 | #B91C1C | Журнальная полоса / меморандум |

## D. Дорожная карта внедрения
```timeline
Шаг 1 | Написать компактный Markdown-черновик на 40–60 строк
Шаг 2 | Вызвать md_to_html_page.py с нужной темой (--theme exec-sketch)
Шаг 3 | Открыть готовый однофайловый HTML или экспортировать в PDF
```
"""


def main() -> int:
    parser = argparse.ArgumentParser(description="Convert compact Markdown draft into a single-file offline HTML dashboard.")
    parser.add_argument("--input", help="Input Markdown file path (or omit with --demo).")
    parser.add_argument("--demo", action="store_true", help="Render built-in demo Markdown draft.")
    parser.add_argument("--theme", default="exec-sketch", choices=list(THEMES.keys()), help="Visual theme preset.")
    parser.add_argument("--title", help="Optional page title override.")
    parser.add_argument("--out", required=True, help="Output .html file path.")
    args = parser.parse_args()

    if args.input:
        md_text = Path(args.input).read_text(encoding="utf-8")
    elif args.demo:
        md_text = DEMO_MD
    else:
        md_text = sys.stdin.read() if not sys.stdin.isatty() else DEMO_MD

    html_doc = convert_md_to_html(md_text, theme_name=args.theme, title_override=args.title)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html_doc, encoding="utf-8")
    print(f"OK: wrote {out_path} ({len(html_doc)} bytes, theme={args.theme})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
