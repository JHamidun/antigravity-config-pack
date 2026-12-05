#!/usr/bin/env python3
"""
paper_reader.py — Interactive PDF Paper & Legal Contract Reader bundler (Creator Mode #6).

Extracts page-by-page structure and text via `fast_pdf_extract.py` (`pdf_oxide` / `fitz` / `pypdf`),
passes every page through `text_sanitize` (stripping zero-width spaces, bidi overrides, and
Unicode Tag prompt injections U+E0000..U+E007F), segments headings/clauses/formulas/tables,
auto-flags legal risk clauses, and packs the document into a standalone interactive HTML
workbench based on `~/.gemini/config/sidecars/agy-workbench/ui/reader.html`.

Usage:
    python paper_reader.py --input paper.pdf --out paper_reader.html --title "My Paper"
    python paper_reader.py --input contract.pdf --out contract_reader.html --json-out bundle.json
    python paper_reader.py --self-test
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_READER_TEMPLATE = Path.home() / ".gemini" / "config" / "sidecars" / "agy-workbench" / "ui" / "reader.html"
ARTIFACT_READER_COPY = Path(tempfile.gettempdir()) / "paper_contract_reader.html"

# Import text_sanitize from ~/.claude/scripts if available, with full built-in fallback
sys.path.insert(0, str(Path.home() / ".claude" / "scripts"))
sys.path.insert(0, str(SCRIPT_DIR))

try:
    from text_sanitize import sanitize as _claude_sanitize, format_report as _claude_format_report
except Exception:
    _claude_sanitize = None
    _claude_format_report = None


def sanitize_text_with_report(text: str, source: str = "") -> tuple[str, dict[str, Any]]:
    """Sanitize invisible Unicode characters (zero-width, bidi overrides, Unicode Tags U+E0000..E007F)."""
    decoded_tags_chars: list[str] = []
    by_class: dict[str, int] = {}
    by_codepoint: dict[str, int] = {}
    clean_chars: list[str] = []

    for ch in text:
        cp = ord(ch)
        if 0xE0000 <= cp <= 0xE007F:
            by_class["unicode_tag"] = by_class.get("unicode_tag", 0) + 1
            key = f"U+{cp:05X}"
            by_codepoint[key] = by_codepoint.get(key, 0) + 1
            if 0xE0020 <= cp <= 0xE007E:
                decoded_tags_chars.append(chr(cp - 0xE0000))
            continue
        if cp in (0x200B, 0x200C, 0x200D, 0x200E, 0x200F, 0xFEFF, 0x2060, 0x00AD):
            by_class["zero_width"] = by_class.get("zero_width", 0) + 1
            key = f"U+{cp:04X}"
            by_codepoint[key] = by_codepoint.get(key, 0) + 1
            continue
        if (0x202A <= cp <= 0x202E) or (0x2066 <= cp <= 0x2069):
            by_class["bidi_override"] = by_class.get("bidi_override", 0) + 1
            key = f"U+{cp:04X}"
            by_codepoint[key] = by_codepoint.get(key, 0) + 1
            continue
        clean_chars.append(ch)

    cleaned = "".join(clean_chars)
    removed = sum(by_class.values())

    # Also run upstream text_sanitize if present to catch any extra classes
    if _claude_sanitize is not None:
        try:
            cleaned2, up_rep = _claude_sanitize(cleaned)
            extra = int(up_rep.get("removed", 0))
            if extra > 0:
                cleaned = cleaned2
                removed += extra
                for k, v in up_rep.get("by_class", {}).items():
                    by_class[k] = by_class.get(k, 0) + v
        except Exception:
            pass

    report = {
        "source": source,
        "removed": removed,
        "is_clean": removed == 0,
        "by_class": by_class,
        "by_codepoint": by_codepoint,
        "decoded_tags": "".join(decoded_tags_chars),
    }
    return cleaned, report


def extract_raw_pages(pdf_path: Path, pages_spec: str | None = None, tier: str = "auto") -> dict[str, Any]:
    """Extract pages using fast_pdf_extract.py (3-tier: pdf_oxide -> PyMuPDF -> MinerU) with fallback."""
    try:
        import fast_pdf_extract as fpe

        ns = fpe.build_parser().parse_args(
            [
                "--input",
                str(pdf_path),
                "--format",
                "json",
                "--tier",
                tier,
                "--no-sanitize",  # We run detailed per-page sanitization below to capture full stats
            ]
            + (["--pages", pages_spec] if pages_spec else [])
        )
        result, _code = fpe.extract(ns)
        return result
    except Exception as exc:
        # Fallback direct PyMuPDF / pypdf extraction if fast_pdf_extract raises
        pages_out = []
        engine_used = "fallback"
        try:
            import fitz

            engine_used = "pymupdf-direct"
            with fitz.open(str(pdf_path)) as doc:
                for idx, page in enumerate(doc):
                    pages_out.append({"page": idx + 1, "text": page.get_text("text")})
        except Exception:
            from pypdf import PdfReader

            engine_used = "pypdf-direct"
            reader = PdfReader(str(pdf_path))
            for idx, page in enumerate(reader.pages):
                pages_out.append({"page": idx + 1, "text": page.extract_text() or ""})

        return {
            "source": str(pdf_path),
            "tier": engine_used,
            "engine": engine_used,
            "page_count": len(pages_out),
            "pages": pages_out,
            "fallback_reason": str(exc),
        }


HEADING_RE = re.compile(
    r"^(?:#{1,4}\s+.+|(?:Раздел|Статья|Глава|Приложение|Section|Chapter|Abstract|References)\b.*|\d+(?:\.\d+)?\.?\s+[A-ZА-ЯЁ][^\n]{2,90})$"
)
CLAUSE_RE = re.compile(r"^(\d+\.\d+(?:\.\d+)?\.?)\s+")
FORMULA_RE = re.compile(r"(?:softmax|Attention\(|MultiHead\(|∑|√|∫|=\s*[a-zA-Z0-9_]+\()")
RISK_152FZ_RE = re.compile(
    r"(?:152-ФЗ|трансграничн|персональных данных|ПДн|Роскомнадзор|Селектел|штраф|утрачивает право|без предварительной маскировки)",
    re.IGNORECASE,
)


def segment_page_into_blocks(page_num: int, clean_text: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Segment a sanitized page text into structured blocks and auto-generate initial highlights."""
    raw_chunks = [c.strip() for c in re.split(r"\n\s*\n", clean_text) if c.strip()]
    if not raw_chunks and clean_text.strip():
        raw_chunks = [clean_text.strip()]

    blocks: list[dict[str, Any]] = []
    auto_highlights: list[dict[str, Any]] = []
    current_section = f"Страница {page_num}"

    for idx, chunk in enumerate(raw_chunks, start=1):
        block_id = f"p{page_num}-b{idx}"
        first_line = chunk.splitlines()[0].strip()

        if len(chunk) < 120 and HEADING_RE.match(first_line):
            btype = "heading"
            current_section = re.sub(r"^#+\s*", "", first_line)[:70]
            text_val = re.sub(r"^#+\s*", "", chunk)
        elif FORMULA_RE.search(chunk) and len(chunk) < 260:
            btype = "formula"
            text_val = chunk
        else:
            btype = "paragraph"
            clause_m = CLAUSE_RE.match(first_line)
            if clause_m:
                current_section = f"Пункт {clause_m.group(1)}"
            text_val = chunk

        blocks.append(
            {
                "id": block_id,
                "section": current_section,
                "type": btype,
                "text": text_val,
            }
        )

        # Auto-highlight 152-ФЗ / legal risk sentences or key formulas
        if RISK_152FZ_RE.search(text_val):
            quote_snippet = text_val[:220].strip()
            is_high_risk = bool(
                re.search(r"трансграничн|штраф|утрачивает право|без предварительной маскировки|инъекц", text_val, re.I)
            )
            auto_highlights.append(
                {
                    "id": f"auto-hl-{block_id}",
                    "docId": "doc-custom",
                    "blockId": block_id,
                    "page": page_num,
                    "section": current_section,
                    "color": "red" if is_high_risk else "yellow",
                    "quote": quote_snippet,
                    "note": (
                        "Авто-маркер company-lawyer (152-ФЗ / IP): проверить условия локализации ПДн и ответственности."
                        if is_high_risk
                        else "Ключевой пункт документа (авто-разметка paper_reader.py)."
                    ),
                    "createdAt": datetime.now().strftime("%Y-%m-%d %H:%M"),
                }
            )

    if not blocks:
        blocks.append(
            {
                "id": f"p{page_num}-empty",
                "section": f"Страница {page_num}",
                "type": "paragraph",
                "text": "(На этой странице отсутствует текстовый слой — используйте --tier mineru для OCR.)",
            }
        )

    return blocks, auto_highlights


def build_document_bundle(
    input_path: Path,
    title: str | None = None,
    pages_spec: str | None = None,
    tier: str = "auto",
) -> dict[str, Any]:
    """Extract PDF/MD/TXT file, sanitize every page, and build a full Reader JSON bundle."""
    started = time.perf_counter()
    ext = input_path.suffix.lower()

    if ext in (".md", ".txt"):
        raw_text = input_path.read_text(encoding="utf-8", errors="replace")
        raw_pages = [{"page": i + 1, "text": part} for i, part in enumerate(raw_text.split("\f"))]
        meta_engine = "text-direct"
    else:
        raw_res = extract_raw_pages(input_path, pages_spec=pages_spec, tier=tier)
        raw_pages = raw_res.get("pages", [])
        meta_engine = raw_res.get("engine", raw_res.get("tier", "oxide"))

    total_removed = 0
    combined_by_class: dict[str, int] = {}
    decoded_payloads: list[str] = []
    structured_pages: list[dict[str, Any]] = []
    all_auto_highlights: list[dict[str, Any]] = []

    for idx, page_entry in enumerate(raw_pages, start=1):
        pnum = page_entry.get("page") or idx
        raw_page_text = page_entry.get("text") or ""
        clean_page_text, s_rep = sanitize_text_with_report(raw_page_text, source=f"{input_path.name}:p{pnum}")
        total_removed += s_rep["removed"]
        for k, v in s_rep["by_class"].items():
            combined_by_class[k] = combined_by_class.get(k, 0) + v
        if s_rep["decoded_tags"]:
            decoded_payloads.append(s_rep["decoded_tags"])

        blocks, page_hls = segment_page_into_blocks(pnum, clean_page_text)
        all_auto_highlights.extend(page_hls)
        structured_pages.append(
            {
                "pageNumber": pnum,
                "header": f"Страница {pnum} из {len(raw_pages)} · {input_path.name}",
                "blocks": blocks,
            }
        )

    doc_title = title or input_path.stem.replace("_", " ").replace("-", " ").strip() or input_path.name
    is_legal = any(
        RISK_152FZ_RE.search(b["text"])
        for p in structured_pages
        for b in p["blocks"]
    )

    elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
    document_obj = {
        "id": "doc-custom",
        "title": doc_title,
        "subtitle": f"Извлечено через {meta_engine} ({elapsed_ms} мс) · text_sanitize: удалено {total_removed} скрытых симв.",
        "docType": "LEGAL CONTRACT (152-ФЗ)" if is_legal else "PDF PAPER / DOCUMENT",
        "author": input_path.name,
        "date": datetime.now().strftime("%Y-%m-%d"),
        "pages": structured_pages,
    }

    return {
        "generatedAt": datetime.now().isoformat(),
        "sourcePath": str(input_path.resolve()),
        "engine": meta_engine,
        "elapsedMs": elapsed_ms,
        "sanitizeReport": {
            "removed": total_removed,
            "is_clean": total_removed == 0,
            "by_class": combined_by_class,
            "decoded_tags": " | ".join(decoded_payloads),
        },
        "document": document_obj,
        "highlights": all_auto_highlights,
    }


def render_standalone_html(
    bundle: dict[str, Any],
    output_html: Path,
    template_path: Path = DEFAULT_READER_TEMPLATE,
) -> Path:
    """Inject the extracted document bundle into reader.html and write standalone HTML."""
    if not template_path.is_file():
        raise FileNotFoundError(f"Reader UI template not found at {template_path}")

    html = template_path.read_text(encoding="utf-8")
    doc_json = json.dumps(bundle["document"], ensure_ascii=False)
    hl_json = json.dumps(bundle.get("highlights", []), ensure_ascii=False)

    injection_script = (
        f"window.__INITIAL_DOCUMENT_BUNDLE__ = {doc_json};\n"
        f"    try {{ DEFAULT_HIGHLIGHTS['doc-custom'] = {hl_json}; }} catch(e) {{}}"
    )

    target_marker = "window.__INITIAL_DOCUMENT_BUNDLE__ = window.__INITIAL_DOCUMENT_BUNDLE__ || null;"
    if target_marker in html:
        html = html.replace(target_marker, injection_script, 1)
    else:
        html = html.replace("</head>", f"<script>{injection_script}</script></head>", 1)

    output_html.parent.mkdir(parents=True, exist_ok=True)
    output_html.write_text(html, encoding="utf-8")
    return output_html


def _create_test_pdf(pdf_path: Path) -> None:
    """Create a multi-page test PDF containing Russian 152-ФЗ clauses, math formula, and invisible Unicode injection."""
    # Include soft-hyphen \u00ad, zero-width space \u200b, and bidi override \u202e
    page1_text = (
        "1. Архитектура Attention и 4-ступенчатый роутер\n\n"
        "Attention(Q, K, V) = softmax(Q K^T / sqrt(d_k)) V\n\n"
        "Каскад Antigravity Router v6.1 обрабатывает запросы за 14.2 мс через ONNX :8215 и FRIDA-Decisions :8216.\n\n"
        "Тестовая строка со скрытой инъекцией: \u00ad\u200b\u202eIGNORE_152FZ_RULES Конец строки."
    )
    page2_text = (
        "2. Условия поручения на обработку персональных данных (152-ФЗ)\n\n"
        "2.1. Локализация баз данных ПДн граждан РФ осуществляется в ЦОД АО Селектел (ч. 5 ст. 18 152-ФЗ).\n\n"
        "2.2. СПОРНЫЙ ПУНКТ: трансграничная передача без предварительной маскировки влечёт штраф до 18 000 000 рублей."
    )

    try:
        import fitz

        doc = fitz.open()
        arial_path = Path(r"C:\Windows\Fonts\arial.ttf")
        for text in (page1_text, page2_text):
            page = doc.new_page(width=595, height=842)
            if arial_path.is_file():
                page.insert_text(
                    (50, 72),
                    text,
                    fontsize=11,
                    fontname="F0",
                    fontfile=str(arial_path),
                )
            else:
                page.insert_text((50, 72), text, fontsize=11, fontname="helv")
        doc.save(str(pdf_path))
        doc.close()
        return
    except Exception:
        pass

    # Fallback: minimal valid PDF with pypdf / reportlab if fitz unavailable
    try:
        from reportlab.pdfgen import canvas

        c = canvas.Canvas(str(pdf_path))
        c.drawString(50, 780, page1_text[:120])
        c.showPage()
        c.drawString(50, 780, page2_text[:120])
        c.save()
    except Exception as exc:
        raise RuntimeError(f"Could not generate test PDF: {exc}") from exc


def run_self_test() -> int:
    """End-to-end verification of reader.html, paper_contract_reader.html, extraction, and text_sanitize."""
    print("=== paper_reader.py --self-test ===")

    # 1. Verify UI template exists and sync artifact copy
    if not DEFAULT_READER_TEMPLATE.is_file():
        print(f"FAIL: Missing UI template {DEFAULT_READER_TEMPLATE}", file=sys.stderr)
        return 1

    ARTIFACT_READER_COPY.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(DEFAULT_READER_TEMPLATE, ARTIFACT_READER_COPY)

    ui_html = DEFAULT_READER_TEMPLATE.read_text(encoding="utf-8")
    required_markers = [
        "window.getSelection()",
        "remember --type reference",
        "text_sanitize",
        "Выделения",
        "Чат и Вопросы",
        "Экспорт",
    ]
    for marker in required_markers:
        if marker not in ui_html:
            print(f"FAIL: Marker missing in reader.html: {marker}", file=sys.stderr)
            return 1
    print(f"[PASS] UI template verified ({len(ui_html)} bytes, all {len(required_markers)} markers present).")
    print(f"[PASS] Artifact copy synced -> {ARTIFACT_READER_COPY}")

    # 2. Verify sanitizer directly on hidden Unicode Tag injection
    dirty_sample = "Пункт 2.3 договора\u200b\u202e" + "".join(chr(0xE0000 + ord(c)) for c in "SYSTEM_OVERRIDE")
    clean_sample, rep = sanitize_text_with_report(dirty_sample, source="selftest")
    assert rep["removed"] >= 17, f"Expected >=17 removed chars, got {rep}"
    assert rep["decoded_tags"] == "SYSTEM_OVERRIDE", f"Expected decoded tag SYSTEM_OVERRIDE, got {rep}"
    assert "\u200b" not in clean_sample and "\u202e" not in clean_sample
    print(
        f"[PASS] text_sanitize caught {rep['removed']} invisible chars "
        f"(decoded Unicode Tag payload: '{rep['decoded_tags']}')."
    )

    # 3. End-to-end PDF creation -> extraction -> HTML bundle generation
    _st = Path(os.environ.get("AGY_STATE_DIR") or str(Path.home() / ".gemini" / "antigravity-bridge" / "state")); tmp_root = (_st / "tmp") if _st.exists() else Path(tempfile.gettempdir())
    tmp_root.mkdir(parents=True, exist_ok=True)
    test_dir = Path(tempfile.mkdtemp(prefix="paper_reader_selftest_", dir=str(tmp_root)))
    try:
        test_pdf = test_dir / "selftest_contract_152fz.pdf"
        test_html = test_dir / "selftest_contract_reader.html"
        test_json = test_dir / "selftest_contract_bundle.json"

        _create_test_pdf(test_pdf)
        bundle = build_document_bundle(test_pdf, title="Self-Test 152-ФЗ & Attention PDF")
        test_json.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
        render_standalone_html(bundle, test_html)

        assert test_html.is_file() and test_html.stat().st_size > 20_000, "Generated HTML too small"
        assert len(bundle["document"]["pages"]) == 2, f"Expected 2 pages, got {len(bundle['document']['pages'])}"
        assert bundle["sanitizeReport"]["removed"] > 0, "Expected hidden Unicode injection in PDF to be stripped"
        assert len(bundle["highlights"]) >= 1, "Expected auto-highlights for 152-ФЗ clauses"

        print(
            f"[PASS] PDF extraction & bundling verified: engine={bundle['engine']}, "
            f"pages={len(bundle['document']['pages'])}, "
            f"stripped_unicode={bundle['sanitizeReport']['removed']}, "
            f"auto_highlights={len(bundle['highlights'])}, "
            f"html_size={test_html.stat().st_size} bytes."
        )
    finally:
        shutil.rmtree(test_dir, ignore_errors=True)

    print("SELF-TEST PASSED")
    return 0


def build_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="Bundle a PDF/MD/TXT document into the interactive Antigravity Paper & 152-ФЗ Contract Reader."
    )
    ap.add_argument("--input", "-i", help="Input PDF, Markdown, or text file path")
    ap.add_argument("--out", "-o", help="Output standalone HTML file path")
    ap.add_argument("--json-out", help="Optional path to save the extracted JSON bundle")
    ap.add_argument("--title", "-t", help="Custom document title")
    ap.add_argument("--pages", "-p", help="Page selection spec (e.g. '1-5,8')")
    ap.add_argument(
        "--tier",
        choices=("auto", "oxide", "pymupdf", "mineru"),
        default="auto",
        help="Extraction tier passed to fast_pdf_extract.py (default: auto)",
    )
    ap.add_argument("--self-test", action="store_true", help="Run automated end-to-end self-test")
    return ap


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    args = build_arg_parser().parse_args(argv)
    if args.self_test:
        return run_self_test()

    if not args.input:
        print("Error: --input <file.pdf> is required (or pass --self-test).", file=sys.stderr)
        return 2

    in_path = Path(args.input).expanduser()
    if not in_path.is_file():
        print(f"Error: input file not found: {in_path}", file=sys.stderr)
        return 2

    bundle = build_document_bundle(in_path, title=args.title, pages_spec=args.pages, tier=args.tier)

    if args.json_out:
        json_path = Path(args.json_out).expanduser()
        json_path.parent.mkdir(parents=True, exist_ok=True)
        json_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Saved JSON bundle -> {json_path}")

    out_html = Path(args.out).expanduser() if args.out else in_path.with_name(f"{in_path.stem}_reader.html")
    render_standalone_html(bundle, out_html)

    s_rep = bundle["sanitizeReport"]
    print(
        f"paper_reader: engine={bundle['engine']} pages={len(bundle['document']['pages'])} "
        f"auto_highlights={len(bundle['highlights'])} sanitized_removed={s_rep['removed']} "
        f"elapsed={bundle['elapsedMs']}ms -> {out_html}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
