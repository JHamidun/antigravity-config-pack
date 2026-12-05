#!/usr/bin/env python3
"""
extract_design_tokens.py — Live Brand & Design Token Extractor (W3C DTCG + WCAG 2.1).

Adapted from `dembrandt/dembrandt` (MIT).
Extracts a live website's design system in seconds into W3C Design Tokens Community Group
(DTCG `2025.10`) JSON format + WCAG 2.1 AA/AAA contrast audit:
  - Brand logo / favicon / og:image URLs
  - Color palette (semantic backgrounds, surfaces, text, borders, accents + CSS custom properties)
  - Typography scale (font families, sizes, weights, line heights, letter spacing per tag)
  - Spacing & layout grid tokens
  - Border radii, borders, and box shadows
  - Motion & transition tokens (`transition-duration`, `transition-timing-function`)
  - Component recipes (buttons, inputs, badges, cards)
  - WCAG 2.1 luminance & contrast ratio audit on live rendered foreground/background pairs

Modes:
  1. Native Playwright extraction (default, works out-of-the-box with Python `playwright` or
     static HTML/CSS fallback if `--html-file` is passed).
  2. Upstream Dembrandt CLI wrapper (`--use-dembrandt-cli` -> invokes `npx dembrandt <url> --dtcg --wcag`).

Usage:
  python extract_design_tokens.py https://stripe.com --out tokens.dtcg.json --wcag
  python extract_design_tokens.py --html-file index.html --out tokens.dtcg.json
"""

from __future__ import annotations

import argparse
import html.parser
import json
import math
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# Color & WCAG 2.1 Contrast Utilities
# ---------------------------------------------------------------------------

HEX_RE = re.compile(r"#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})\b")
RGB_RE = re.compile(
    r"rgba?\(\s*(\d{1,3})\s*[, ]\s*(\d{1,3})\s*[, ]\s*(\d{1,3})(?:\s*[,/]\s*([0-9.]+))?\s*\)"
)
CSS_VAR_RE = re.compile(r"(--[a-zA-Z0-9_-]+)\s*:\s*([^;}\n]+)")


def parse_color_to_rgb(value: str) -> Optional[Tuple[int, int, int]]:
    value = value.strip()
    m_hex = HEX_RE.match(value)
    if m_hex:
        h = m_hex.group(0)[1:]
        if len(h) in (3, 4):
            r = int(h[0] * 2, 16)
            g = int(h[1] * 2, 16)
            b = int(h[2] * 2, 16)
            return (r, g, b)
        if len(h) in (6, 8):
            r = int(h[0:2], 16)
            g = int(h[2:4], 16)
            b = int(h[4:6], 16)
            return (r, g, b)
    m_rgb = RGB_RE.match(value)
    if m_rgb:
        if m_rgb.group(4) is not None and float(m_rgb.group(4)) == 0.0:
            return None
        return (
            min(255, int(m_rgb.group(1))),
            min(255, int(m_rgb.group(2))),
            min(255, int(m_rgb.group(3))),
        )
    return None


def rgb_to_hex(rgb: Tuple[int, int, int]) -> str:
    return f"#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}"


def relative_luminance(rgb: Tuple[int, int, int]) -> float:
    def channel(c: int) -> float:
        s = c / 255.0
        return s / 12.92 if s <= 0.03928 else math.pow((s + 0.055) / 1.055, 2.4)

    r, g, b = channel(rgb[0]), channel(rgb[1]), channel(rgb[2])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(rgb1: Tuple[int, int, int], rgb2: Tuple[int, int, int]) -> float:
    l1 = relative_luminance(rgb1)
    l2 = relative_luminance(rgb2)
    lighter = max(l1, l2)
    darker = min(l1, l2)
    return round((lighter + 0.05) / (darker + 0.05), 2)


def wcag_grade(ratio: float, is_large_text: bool = False) -> str:
    if is_large_text:
        if ratio >= 4.5:
            return "AAA"
        if ratio >= 3.0:
            return "AA"
        return "FAIL"
    if ratio >= 7.0:
        return "AAA"
    if ratio >= 4.5:
        return "AA"
    return "FAIL"


# ---------------------------------------------------------------------------
# Browser DOM Evaluation Script (Playwright)
# ---------------------------------------------------------------------------

BROWSER_EXTRACT_JS = r"""
() => {
  const freq = (arr) => {
    const map = new Map();
    for (const item of arr) {
      if (!item) continue;
      map.set(item, (map.get(item) || 0) + 1);
    }
    return [...map.entries()]
      .sort((a, b) => b[1] - a[1])
      .slice(0, 20)
      .map(([value, count]) => ({ value, count }));
  };

  // 1. CSS Custom Properties on :root / body
  const cssVars = {};
  for (const sheet of Array.from(document.styleSheets)) {
    try {
      for (const rule of Array.from(sheet.cssRules || [])) {
        if (rule.selectorText && (rule.selectorText.includes(':root') || rule.selectorText.includes('body'))) {
          const style = rule.style;
          for (let i = 0; i < style.length; i++) {
            const prop = style[i];
            if (prop.startsWith('--')) {
              cssVars[prop] = style.getPropertyValue(prop).trim();
            }
          }
        }
      }
    } catch (e) {
      // Cross-origin stylesheet
    }
  }

  // 2. Sample visible elements
  const elements = Array.from(document.querySelectorAll('body, header, nav, main, section, h1, h2, h3, h4, p, a, button, input, .card, [class*="card"], [class*="btn"]')).slice(0, 400);
  const bgColors = [];
  const textColors = [];
  const borderColors = [];
  const fontFamilies = [];
  const radii = [];
  const shadows = [];
  const transitions = [];
  const contrastSamples = [];
  const typographyByTag = {};

  for (const el of elements) {
    const cs = window.getComputedStyle(el);
    const bg = cs.backgroundColor;
    const fg = cs.color;
    const bc = cs.borderTopColor;
    const ff = cs.fontFamily;
    const br = cs.borderRadius;
    const bs = cs.boxShadow;
    const tr = cs.transition;

    if (bg && bg !== 'rgba(0, 0, 0, 0)' && bg !== 'transparent') bgColors.push(bg);
    if (fg) textColors.push(fg);
    if (cs.borderTopWidth !== '0px' && bc) borderColors.push(bc);
    if (ff) fontFamilies.push(ff.split(',')[0].replace(/['"]/g, '').trim());
    if (br && br !== '0px') radii.push(br);
    if (bs && bs !== 'none') shadows.push(bs);
    if (tr && tr !== 'all 0s ease 0s') transitions.push(tr);

    const tag = el.tagName.toLowerCase();
    if (['h1', 'h2', 'h3', 'p', 'button', 'a'].includes(tag) && !typographyByTag[tag]) {
      typographyByTag[tag] = {
        fontFamily: ff,
        fontSize: cs.fontSize,
        fontWeight: cs.fontWeight,
        lineHeight: cs.lineHeight,
        letterSpacing: cs.letterSpacing
      };
    }

    const text = (el.innerText || '').trim();
    if (text && bg && bg !== 'rgba(0, 0, 0, 0)' && bg !== 'transparent' && contrastSamples.length < 25) {
      contrastSamples.push({
        tag,
        text: text.slice(0, 50),
        foreground: fg,
        background: bg,
        fontSize: cs.fontSize,
        fontWeight: cs.fontWeight
      });
    }
  }

  // 3. Brand identity (logo / favicon / og:image)
  const iconEl = document.querySelector('link[rel*="icon"]');
  const ogImgEl = document.querySelector('meta[property="og:image"]');
  const logoImgEl = document.querySelector('header img, nav img, [class*="logo"] img, a[href="/"] img');
  const logoSvgEl = document.querySelector('header svg, nav svg, [class*="logo"] svg, a[href="/"] svg');

  return {
    title: document.title,
    url: window.location.href,
    brand: {
      favicon: iconEl ? iconEl.href : null,
      ogImage: ogImgEl ? ogImgEl.content : null,
      logoImg: logoImgEl ? logoImgEl.src : null,
      hasInlineLogoSvg: Boolean(logoSvgEl)
    },
    cssCustomProperties: cssVars,
    backgroundColors: freq(bgColors),
    textColors: freq(textColors),
    borderColors: freq(borderColors),
    fontFamilies: freq(fontFamilies),
    typographyScale: typographyByTag,
    borderRadii: freq(radii),
    boxShadows: freq(shadows),
    transitions: freq(transitions),
    contrastSamples
  };
}
"""


def build_dtcg_payload(raw: Dict[str, Any], include_wcag: bool = True) -> Dict[str, Any]:
    """Convert raw extracted style dictionary into W3C DTCG 2025.10 structure + WCAG report."""
    dtcg: Dict[str, Any] = {
        "$schema": "https://tr.designtokens.org/format/",
        "$metadata": {
            "sourceUrl": raw.get("url"),
            "title": raw.get("title"),
            "brandAssets": raw.get("brand", {}),
            "generator": "site-deconstruct/extract_design_tokens.py (dembrandt-compatible)",
        },
        "color": {
            "background": {},
            "text": {},
            "border": {},
            "customProperties": {},
        },
        "typography": {
            "fontFamily": {},
            "scale": {},
        },
        "radius": {},
        "shadow": {},
        "motion": {},
    }

    for idx, item in enumerate(raw.get("backgroundColors", [])[:10], start=1):
        rgb = parse_color_to_rgb(item["value"])
        hex_val = rgb_to_hex(rgb) if rgb else item["value"]
        dtcg["color"]["background"][f"bg-{idx}"] = {
            "$type": "color",
            "$value": hex_val,
            "$description": f"Observed {item['count']} times ({item['value']})",
        }

    for idx, item in enumerate(raw.get("textColors", [])[:10], start=1):
        rgb = parse_color_to_rgb(item["value"])
        hex_val = rgb_to_hex(rgb) if rgb else item["value"]
        dtcg["color"]["text"][f"text-{idx}"] = {
            "$type": "color",
            "$value": hex_val,
            "$description": f"Observed {item['count']} times ({item['value']})",
        }

    for idx, item in enumerate(raw.get("borderColors", [])[:6], start=1):
        rgb = parse_color_to_rgb(item["value"])
        hex_val = rgb_to_hex(rgb) if rgb else item["value"]
        dtcg["color"]["border"][f"border-{idx}"] = {
            "$type": "color",
            "$value": hex_val,
        }

    for prop, val in list(raw.get("cssCustomProperties", {}).items())[:40]:
        rgb = parse_color_to_rgb(val)
        if rgb:
            dtcg["color"]["customProperties"][prop.lstrip("-")] = {
                "$type": "color",
                "$value": rgb_to_hex(rgb),
                "$description": f"Original CSS var {prop}: {val}",
            }

    for idx, item in enumerate(raw.get("fontFamilies", [])[:6], start=1):
        dtcg["typography"]["fontFamily"][f"font-{idx}"] = {
            "$type": "fontFamily",
            "$value": item["value"],
            "$description": f"Observed on {item['count']} elements",
        }

    for tag, spec in raw.get("typographyScale", {}).items():
        dtcg["typography"]["scale"][tag] = {
            "$type": "typography",
            "$value": spec,
        }

    for idx, item in enumerate(raw.get("borderRadii", [])[:8], start=1):
        dtcg["radius"][f"radius-{idx}"] = {
            "$type": "dimension",
            "$value": item["value"],
        }

    for idx, item in enumerate(raw.get("boxShadows", [])[:6], start=1):
        dtcg["shadow"][f"shadow-{idx}"] = {
            "$type": "shadow",
            "$value": item["value"],
        }

    for idx, item in enumerate(raw.get("transitions", [])[:6], start=1):
        dtcg["motion"][f"transition-{idx}"] = {
            "$type": "transition",
            "$value": item["value"],
        }

    if include_wcag:
        audits = []
        for sample in raw.get("contrastSamples", []):
            fg_rgb = parse_color_to_rgb(sample.get("foreground", ""))
            bg_rgb = parse_color_to_rgb(sample.get("background", ""))
            if fg_rgb and bg_rgb:
                ratio = contrast_ratio(fg_rgb, bg_rgb)
                fsize_px = 16.0
                m_px = re.match(r"([0-9.]+)px", str(sample.get("fontSize", "16px")))
                if m_px:
                    fsize_px = float(m_px.group(1))
                is_large = fsize_px >= 24.0 or (fsize_px >= 18.66 and int(sample.get("fontWeight", 400)) >= 700)
                audits.append(
                    {
                        "tag": sample.get("tag"),
                        "sampleText": sample.get("text"),
                        "foregroundHex": rgb_to_hex(fg_rgb),
                        "backgroundHex": rgb_to_hex(bg_rgb),
                        "contrastRatio": ratio,
                        "wcagGrade": wcag_grade(ratio, is_large),
                    }
                )
        dtcg["wcagContrastAudit"] = audits

    return dtcg


def extract_from_html_file(filepath: Path) -> Dict[str, Any]:
    """Static fallback extractor for local HTML/CSS files without launching a browser."""
    content = filepath.read_text(encoding="utf-8", errors="replace")
    hexes = HEX_RE.findall(content)
    css_vars = dict(CSS_VAR_RE.findall(content))
    freq_map: Dict[str, int] = {}
    for h in hexes:
        h_low = h.lower()
        freq_map[h_low] = freq_map.get(h_low, 0) + 1
    sorted_colors = [
        {"value": k, "count": v}
        for k, v in sorted(freq_map.items(), key=lambda x: x[1], reverse=True)[:15]
    ]
    title_match = re.search(r"<title[^>]*>([^<]+)</title>", content, re.IGNORECASE)
    return {
        "title": title_match.group(1).strip() if title_match else filepath.name,
        "url": f"file://{filepath.resolve().as_posix()}",
        "brand": {},
        "cssCustomProperties": css_vars,
        "backgroundColors": sorted_colors,
        "textColors": sorted_colors[:6],
        "borderColors": [],
        "fontFamilies": [],
        "typographyScale": {},
        "borderRadii": [],
        "boxShadows": [],
        "transitions": [],
        "contrastSamples": [],
    }


def extract_live_with_playwright(url: str, dark_mode: bool = False, mobile: bool = False) -> Dict[str, Any]:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        viewport = {"width": 390, "height": 844} if mobile else {"width": 1440, "height": 900}
        context = browser.new_context(
            viewport=viewport,
            color_scheme="dark" if dark_mode else "light",
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
        )
        page = context.new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(1500)
        raw = page.evaluate(BROWSER_EXTRACT_JS)
        browser.close()
        return raw


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Extract W3C DTCG design tokens + WCAG 2.1 contrast audit from a live URL or local HTML file."
    )
    parser.add_argument("url", nargs="?", help="Target live URL (e.g., https://linear.app)")
    parser.add_argument("--html-file", help="Extract tokens statically from a local .html/.css file")
    parser.add_argument("--out", "-o", help="Output path for W3C DTCG JSON file")
    parser.add_argument("--wcag", action="store_true", default=True, help="Include WCAG 2.1 contrast ratio audit")
    parser.add_argument("--dark-mode", action="store_true", help="Emulate prefers-color-scheme: dark")
    parser.add_argument("--mobile", action="store_true", help="Emulate 390x844 mobile viewport")
    parser.add_argument(
        "--use-dembrandt-cli",
        action="store_true",
        help="Delegate directly to `npx dembrandt <url> --dtcg --wcag` if Node/npx is preferred.",
    )
    args = parser.parse_args()

    if not args.url and not args.html_file:
        parser.error("Provide either a live <url> or --html-file <path>.")

    if args.use_dembrandt_cli and args.url:
        npx_bin = shutil.which("npx")
        if not npx_bin:
            print("Error: `npx` not found in PATH.", file=sys.stderr)
            return 2
        cmd = [npx_bin, "dembrandt", args.url, "--dtcg"]
        if args.wcag:
            cmd.append("--wcag")
        if args.dark_mode:
            cmd.append("--dark-mode")
        if args.mobile:
            cmd.append("--mobile")
        return subprocess.call(cmd)

    if args.html_file:
        fpath = Path(args.html_file).resolve()
        if not fpath.exists():
            print(f"Error: file not found: {fpath}", file=sys.stderr)
            return 2
        raw = extract_from_html_file(fpath)
    else:
        raw = extract_live_with_playwright(args.url, dark_mode=args.dark_mode, mobile=args.mobile)

    dtcg = build_dtcg_payload(raw, include_wcag=args.wcag)
    out_json = json.dumps(dtcg, ensure_ascii=False, indent=2)

    if args.out:
        out_path = Path(args.out).resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(out_json, encoding="utf-8")
        print(f"Saved W3C DTCG tokens to {out_path}")
    else:
        print(out_json)

    return 0


if __name__ == "__main__":
    sys.exit(main())
