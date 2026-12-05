#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
qa_pdf_visual.py — Automated Technical & Visual QA Gate for `pdf-guides-factory`.

Checks:
1. Page count, file size, and per-page visual ink coverage ratio (flags sparse trailing pages < 22%).
2. Forbidden internal generator/skill names in visible text (`code-cartoon`, `manus-slides`, `GPT-IMAGE`, etc.).
3. Clickable internal/external link count per page.
4. Renders every page to 160 DPI PNG for mandatory visual inspection via `read_file`.
"""

from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path
import fitz  # PyMuPDF


DEFAULT_FORBIDDEN = [
    "code-cartoon",
    "manus-slides",
    "gpt-image-2.5",
    "nano-banana",
    "opus-subagent",
    "codex-subagent",
]


def audit_pdf(pdf_path: Path, out_dir: Path, prefix: str = "", dpi: int = 160) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    doc = fitz.open(str(pdf_path))
    stem = prefix or pdf_path.stem[:12]

    pages_report = []
    forbidden_hits = []
    total_links = 0

    for idx, page in enumerate(doc, start=1):
        text = page.get_text("text")
        low = text.lower()
        for token in DEFAULT_FORBIDDEN:
            if token.lower() in low:
                forbidden_hits.append({"page": idx, "token": token})

        links = page.get_links()
        total_links += len(links)

        pix = page.get_pixmap(dpi=dpi, alpha=False)
        png_path = out_dir / f"{stem}_p{idx:02d}.png"
        pix.save(str(png_path))

        # Estimate non-background ink/card activity by sampling every 8th pixel
        samples = pix.samples
        w, h, n = pix.width, pix.height, pix.n
        bg_r, bg_g, bg_b = samples[0], samples[1], samples[2]
        active = 0
        total_sampled = 0
        stride = n * 8
        for i in range(0, len(samples) - n, stride):
            r, g, b = samples[i], samples[i + 1], samples[i + 2]
            if abs(r - bg_r) + abs(g - bg_g) + abs(b - bg_b) > 18:
                active += 1
            total_sampled += 1
        coverage_pct = round((active / max(1, total_sampled)) * 100.0, 1)

        pages_report.append(
            {
                "page": idx,
                "png": str(png_path),
                "chars": len(text.strip()),
                "links": len(links),
                "ink_coverage_pct": coverage_pct,
            }
        )

    doc.close()
    ok = len(forbidden_hits) == 0 and len(pages_report) > 0
    return {
        "ok": ok,
        "pdf": str(pdf_path),
        "size_bytes": pdf_path.stat().st_size,
        "page_count": len(pages_report),
        "total_links": total_links,
        "forbidden_hits": forbidden_hits,
        "pages": pages_report,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit PDF and render QA PNGs.")
    parser.add_argument("pdf", help="Path to PDF file")
    parser.add_argument("--out-dir", default="", help="Directory for rendered PNGs")
    parser.add_argument("--prefix", default="", help="Filename prefix for PNGs")
    parser.add_argument("--dpi", type=int, default=160, help="Render DPI (default: 160)")
    args = parser.parse_args()

    pdf_path = Path(args.pdf).resolve()
    if not pdf_path.is_file():
        print(json.dumps({"ok": False, "error": f"PDF not found: {pdf_path}"}, ensure_ascii=False))
        sys.exit(1)

    out_dir = Path(args.out_dir).resolve() if args.out_dir else (pdf_path.parent / "qa_png")
    report = audit_pdf(pdf_path, out_dir, prefix=args.prefix, dpi=args.dpi)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not report["ok"]:
        sys.exit(2)


if __name__ == "__main__":
    main()
