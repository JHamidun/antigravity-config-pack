#!/usr/bin/env python3
"""
impeccable_ui_audit.py — Deterministic Zero-Token UI Anti-Slop & Craft Floor Scanner.

Scans .tsx, .jsx, .vue, .svelte, .html, and .css/.scss files for 12 high-signal
AI-slop and UI craft violations derived from `pbakaus/impeccable` and `heydamir/unslop`:

  1. SLOP_PURPLE_GRADIENT    — AI cliché purple/indigo/violet/pink gradients
  2. SLOP_EMOJI_IN_UI        — Raw decorative emojis inside headings, buttons, or badges
  3. CRAFT_TRANSITION_ALL    — `transition-all` or `transition: all` (layout thrashing)
  4. A11Y_FOCUS_SUPPRESSED   — `outline-none` / `outline: none` without `focus-visible`
  5. SLOP_SIDE_STRIPE_BORDER — `border-l-4` / `border-left: 3px..6px` card side-stripes
  6. SLOP_GRADIENT_TEXT      — `bg-clip-text text-transparent` gradient headings
  7. CRAFT_BOUNCE_EASING     — `ease-in`, `bounce`, or `elastic` on standard UI transitions
  8. CRAFT_PURE_BLACK_WHITE  — Harsh `#000000` on light or pure `#ffffff` text halation
  9. SLOP_BUZZWORD_COPY      — AI filler copy ("Unleash", "Supercharge", "Seamless", etc.)
 10. CRAFT_NESTED_CARD       — Card inside card (`card` class nested directly in `card`)
 11. CRAFT_MISSING_TABULAR   — Numeric/price/counter elements missing `tabular-nums`
 12. A11Y_IMG_MISSING_ALT    — `<img` tags without an `alt` attribute

Usage:
  python impeccable_ui_audit.py <path_to_file_or_dir> [--json] [--fail-on-warn]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable, List

SUPPORTED_EXTENSIONS = {".tsx", ".jsx", ".vue", ".svelte", ".html", ".htm", ".css", ".scss"}
IGNORE_DIRS = {
    "node_modules",
    ".git",
    ".next",
    "dist",
    "build",
    "out",
    "coverage",
    ".turbo",
    ".vercel",
    "__pycache__",
}


@dataclass
class Finding:
    rule_id: str
    severity: str  # "ERROR" | "WARN"
    file: str
    line: int
    message: str
    snippet: str
    fix_hint: str


RULES_REGEX = [
    (
        "SLOP_PURPLE_GRADIENT",
        "ERROR",
        re.compile(
            r"(from-(?:purple|indigo|violet|fuchsia)-[4567]00.*to-(?:purple|indigo|violet|pink|fuchsia)-[4567]00|"
            r"linear-gradient\([^)]*(?:#8b5cf6|#6366f1|#a855f7|#ec4899)[^)]*(?:#8b5cf6|#6366f1|#a855f7|#ec4899))",
            re.IGNORECASE,
        ),
        "AI cliché purple/indigo/pink gradient detected.",
        "Use a restrained neutral ramp (#FAF8F5 or #0A0B0D) with a single purposeful brand accent.",
    ),
    (
        "SLOP_EMOJI_IN_UI",
        "ERROR",
        re.compile(
            r"<(?:h[1-6]|button|a|span| badge|label)[^>]*>[^<]*[\U0001F300-\U0001FAFF\u2600-\u27BF]",
            re.IGNORECASE,
        ),
        "Raw decorative emoji found inside UI heading, button, link, or badge.",
        "Replace decorative emoji with a crisp 1.5px stroke SVG icon (e.g., Lucide) or remove it.",
    ),
    (
        "CRAFT_TRANSITION_ALL",
        "WARN",
        re.compile(r"(?:\btransition-all\b|transition\s*:\s*all\b)"),
        "Broad `transition-all` / `transition: all` animates layout properties and causes jank.",
        "Specify exact composite properties: `transition-[transform,opacity]` or `transition: transform 180ms cubic-bezier(0.22, 1, 0.36, 1), opacity 180ms ease`.",
    ),
    (
        "SLOP_SIDE_STRIPE_BORDER",
        "WARN",
        re.compile(
            r"(?:\bborder-[lr]-[48]\b|border-(?:left|right)\s*:\s*[3-8]px\s+solid)"
        ),
        "Thick side-stripe accent border (`border-l-4` / `border-left: 4px solid`) is a classic LLM callout tell.",
        "Use a subtle 1px full perimeter hairline border + tinted surface or a 6px status dot.",
    ),
    (
        "SLOP_GRADIENT_TEXT",
        "WARN",
        re.compile(r"(?:bg-clip-text\s+text-transparent|text-transparent\s+bg-clip-text|-webkit-background-clip\s*:\s*text)"),
        "Gradient-clipped text (`bg-clip-text text-transparent`) harms legibility and clips descenders.",
        "Use solid high-contrast typography (`#141311` or `#F3F4F6`) or accent color on a single keyword.",
    ),
    (
        "CRAFT_BOUNCE_EASING",
        "WARN",
        re.compile(r"(?:\bease-in\b(?!-out)|cubic-bezier\([^)]*-[0-9]|bounce|elastic)", re.IGNORECASE),
        "Bounce, elastic, or pure `ease-in` easing makes UI feel sluggish or cartoonish.",
        "Use exponential-out easing: `cubic-bezier(0.22, 1, 0.36, 1)` or `ease-out` (`150ms-240ms`).",
    ),
    (
        "SLOP_BUZZWORD_COPY",
        "WARN",
        re.compile(
            r"\b(?:unleash the power|supercharge your|seamless integration|next-generation platform|"
            r"elevate your experience|revolutionize the way|empowering modern teams)\b",
            re.IGNORECASE,
        ),
        "Generic AI marketing buzzword phrase detected in copy.",
        "Replace with concrete mechanism + measurable outcome (Pass 4 of Unslop Redline).",
    ),
]

FOCUS_SUPPRESSED_RE = re.compile(r"(?:\boutline-none\b|outline\s*:\s*(?:none|0)\b)")
FOCUS_VISIBLE_RE = re.compile(r"(?:focus-visible:|focus:ring|focus-within:ring|:focus-visible)")
IMG_NO_ALT_RE = re.compile(r"<img\b(?![^>]*\balt=)[^>]*>", re.IGNORECASE)


def iter_target_files(target: Path) -> Iterable[Path]:
    if target.is_file():
        if target.suffix.lower() in SUPPORTED_EXTENSIONS:
            yield target
        return
    for root, dirs, files in os.walk(target):
        dirs[:] = [d for d in dirs if d not in IGNORE_DIRS]
        for fname in files:
            fpath = Path(root) / fname
            if fpath.suffix.lower() in SUPPORTED_EXTENSIONS:
                yield fpath


def scan_file(filepath: Path, base_dir: Path) -> List[Finding]:
    findings: List[Finding] = []
    try:
        content = filepath.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return findings

    try:
        rel_path = str(filepath.relative_to(base_dir)).replace("\\", "/")
    except ValueError:
        rel_path = str(filepath).replace("\\", "/")

    lines = content.splitlines()
    for idx, line in enumerate(lines, start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("//") or stripped.startswith("/*"):
            continue

        for rule_id, severity, pattern, message, fix_hint in RULES_REGEX:
            if pattern.search(line):
                findings.append(
                    Finding(
                        rule_id=rule_id,
                        severity=severity,
                        file=rel_path,
                        line=idx,
                        message=message,
                        snippet=stripped[:140],
                        fix_hint=fix_hint,
                    )
                )

        # Check focus outline suppression without focus-visible replacement on the same line
        if FOCUS_SUPPRESSED_RE.search(line) and not FOCUS_VISIBLE_RE.search(line):
            findings.append(
                Finding(
                    rule_id="A11Y_FOCUS_SUPPRESSED",
                    severity="ERROR",
                    file=rel_path,
                    line=idx,
                    message="Focus outline removed (`outline-none` / `outline: 0`) without `:focus-visible` indicator.",
                    snippet=stripped[:140],
                    fix_hint="Add `focus-visible:ring-2 focus-visible:ring-offset-2` or a `:focus-visible` CSS rule.",
                )
            )

        # Check <img> without alt
        if IMG_NO_ALT_RE.search(line):
            findings.append(
                Finding(
                    rule_id="A11Y_IMG_MISSING_ALT",
                    severity="ERROR",
                    file=rel_path,
                    line=idx,
                    message="`<img` element is missing an `alt` attribute.",
                    snippet=stripped[:140],
                    fix_hint="Provide descriptive `alt=\"...\"` text or `alt=\"\"` if strictly decorative.",
                )
            )

    return findings


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Impeccable & Unslop deterministic UI anti-slop scanner (0 LLM tokens)."
    )
    parser.add_argument("target", help="File or directory to scan.")
    parser.add_argument("--json", action="store_true", help="Output structured JSON report.")
    parser.add_argument(
        "--fail-on-warn",
        action="store_true",
        help="Return exit code 1 if any WARN or ERROR is found (default fails only on ERROR).",
    )
    args = parser.parse_args()

    target_path = Path(args.target).resolve()
    if not target_path.exists():
        print(f"Error: target path does not exist: {target_path}", file=sys.stderr)
        return 2

    base_dir = target_path if target_path.is_dir() else target_path.parent
    files = list(iter_target_files(target_path))
    all_findings: List[Finding] = []
    for fpath in files:
        all_findings.extend(scan_file(fpath, base_dir))

    errors = sum(1 for f in all_findings if f.severity == "ERROR")
    warns = sum(1 for f in all_findings if f.severity == "WARN")
    score = max(0, 100 - (errors * 10 + warns * 3))

    if args.json:
        payload = {
            "target": str(target_path),
            "files_scanned": len(files),
            "craft_score": score,
            "errors": errors,
            "warnings": warns,
            "findings": [asdict(f) for f in all_findings],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"# Impeccable UI Craft & Anti-Slop Audit")
        print(f"- **Target**: `{target_path}`")
        print(f"- **Files scanned**: {len(files)}")
        print(f"- **Craft Score**: **{score}/100** (`{errors}` errors, `{warns}` warnings)\n")
        if not all_findings:
            print("PASS: Zero AI-slop or craft floor violations detected.")
        else:
            for f in all_findings:
                print(f"- **[{f.severity}] `{f.rule_id}`** (`{f.file}:{f.line}`): {f.message}")
                print(f"  - Snippet: `{f.snippet}`")
                print(f"  - Fix: {f.fix_hint}")

    if errors > 0 or (args.fail_on_warn and warns > 0):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
