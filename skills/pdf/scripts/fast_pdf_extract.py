#!/usr/bin/env python3
"""
fast_pdf_extract — 3-tier PDF extraction: pdf_oxide -> PyMuPDF -> MinerU.

origin: yfedoseev/pdf_oxide, opendatalab/MinerU
    pdf_oxide  https://github.com/yfedoseev/pdf_oxide  (MIT OR Apache-2.0), tested with 0.3.78
    MinerU     https://github.com/opendatalab/MinerU   (MinerU Open Source License, Apache-2.0 based)
    Staged copies reviewed 2026-11-02: <state-dir>/tmp/pdf-extract/{pdf_oxide,MinerU}

TIERS
    1  oxide    pdf_oxide (Rust core): text via extract_text(), Markdown with detected
                headings via to_markdown(), images via extract_image_bytes(). MIT-licensed,
                so it may ship inside commercial packs, unlike AGPL PyMuPDF.
    2  pymupdf  PyMuPDF / fitz. Taken when pdf_oxide raises (tier auto) or when --blocks asks
                for per-block bounding boxes. No Markdown renderer: --format markdown yields
                plain text.
    3  mineru   MinerU CLI (mineru-kit 4.x, mineru 2.x/3.x, magic-pdf 0.x/1.x) for scans,
                dense tables, LaTeX formulas, multi-column papers. Taken on --tier mineru, or by
                tier auto when the selected pages carry 0 characters of text layer. Emits
                Markdown whatever --format says.

SPEED — upstream claim vs this machine
    pdf_oxide README: 0.8 ms mean per document, 5x faster than PyMuPDF (3,830-PDF corpus).
    Measured here 2026-11-02 (6 PDFs, open + full text, median of 5 runs): mixed. pdf_oxide
    was 2.2-2.5x faster on 2 files, PyMuPDF 1.7-4.6x faster on the other 4. Run --benchmark
    on your own files before relying on either number.

MINERU GUARD (~/.brain/HEAVY_JOBS.md #8) — checked before every MinerU launch
    * stop-file  <jobs dir>/STOP_MINERU exists -> refuse
    * GPU        nvidia-smi: free VRAM < --min-free-vram-mb (4000) -> refuse; GPU state
                 unknown -> refuse; --force-gpu overrides both. Utilization >= 80% -> warning.
    * disk       job dir <state-dir>/tmp/mineru-jobs/<stamp>-<name>-<pid>/, TMP/TEMP point
                 inside it; a jobs dir on C: is refused.
    * priority   the child starts at BELOW_NORMAL_PRIORITY_CLASS (0x00004000), so MinerU's own
                 workers inherit it; nice +10 on POSIX.
    * timeout    --mineru-timeout (3600 s) -> the whole process tree is killed.
    --dry-run prints the plan and the guard verdict without launching anything.
    Not covered: the idle-check and TG notifications of HEAVY_JOBS — this is a one-document
    run the owner asked for, not a background batch.

USAGE
    python fast_pdf_extract.py --input doc.pdf                           # text to stdout
    python fast_pdf_extract.py --input doc.pdf --format markdown --out doc.md
    python fast_pdf_extract.py --input doc.pdf --format json --pages 1-3,7 --extract-images imgs
    python fast_pdf_extract.py --input doc.pdf --format json --blocks    # PyMuPDF bbox blocks
    python fast_pdf_extract.py --input scan.pdf --tier mineru --dry-run  # plan + guard verdict
    python fast_pdf_extract.py --input doc.pdf --benchmark               # time the engines

    --pages is 1-based and inclusive: "1-3,5,8-" (8- = to the end); default all pages.
    Text output separates pages with a form feed, so it pipes straight into
    clean_pdftotext.py --stdin; Markdown pages are separated by "---".
    Extracted text passes through ~/.claude/scripts/text_sanitize.py (invisible Unicode is
    stripped and reported on stderr); --no-sanitize turns that off.

EXIT CODES
    0 ok · 1 engine error · 2 usage error · 3 explicit tier found no text (output still written)
    4 MinerU guard refused · 5 MinerU missing, failed or timed out
"""

from __future__ import annotations

import argparse
import functools
import json
import os
import re
import shutil
import signal
import statistics
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ORIGIN = "yfedoseev/pdf_oxide, opendatalab/MinerU"

MINERU_JOBS_DIR = Path(os.environ.get("AGY_STATE_DIR") or str(Path.home() / ".gemini" / "antigravity-bridge" / "state")) / "tmp" / "mineru-jobs"
MINERU_VENV_SCRIPTS = Path.home() / ".claude" / "mcps" / "mineru" / ".venv" / "Scripts"
MINERU_FLAVORS = {"mineru-kit": "kit", "magic-pdf": "magic"}
STOP_FILE = "STOP_MINERU"
MIN_FREE_VRAM_MB = 4000
GPU_UTIL_WARN_PCT = 80
BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
PAGE_SEP = {"text": "\f", "markdown": "\n\n---\n\n"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".gif"}
UPSTREAM_CLAIM = ("pdf_oxide README: 0.8 ms mean per document, 5x faster than PyMuPDF "
                  "(3,830-PDF corpus, not this file)")

EXIT_OK, EXIT_ENGINE, EXIT_USAGE, EXIT_NO_TEXT, EXIT_GUARD, EXIT_MINERU = 0, 1, 2, 3, 4, 5

sys.path.insert(0, str(Path.home() / ".claude" / "scripts"))
try:
    from text_sanitize import sanitize as _sanitize_unicode, format_report as _sanitize_fmt
except Exception:  # sanitizer missing — do not block extraction
    def _sanitize_unicode(text, *a, **kw):
        return text, {"removed": 0, "by_class": {}, "by_codepoint": {}, "decoded_tags": ""}

    def _sanitize_fmt(report, source=""):
        return ""


class CliError(Exception):
    def __init__(self, message: str, code: int = EXIT_ENGINE):
        super().__init__(message)
        self.code = code


def note(msg: str) -> None:
    print(f"fast_pdf_extract: {msg}", file=sys.stderr)


# ---------------------------------------------------------------- page selection

def parse_pages(spec: str | None, page_count: int) -> list[int]:
    """'1-3,5,8-' (1-based, inclusive) -> sorted 0-based indices; None/'all' -> every page."""
    if page_count < 1:
        raise CliError("PDF has no pages")
    if not spec or spec.strip().lower() == "all":
        return list(range(page_count))
    picked: set[int] = set()
    for item in spec.split(","):
        item = item.strip()
        m = re.fullmatch(r"(\d*)\s*-\s*(\d*)", item)
        if m:
            lo = int(m.group(1)) if m.group(1) else 1
            hi = int(m.group(2)) if m.group(2) else page_count
        elif item.isdigit():
            lo = hi = int(item)
        else:
            raise CliError(f"bad --pages item {item!r}; expected e.g. 1-3,5,8-", EXIT_USAGE)
        if not 1 <= lo <= hi <= page_count:
            raise CliError(f"--pages {item!r} is outside 1-{page_count}", EXIT_USAGE)
        picked.update(range(lo - 1, hi))
    return sorted(picked)


def to_ranges(pages: list[int]) -> str:
    """Sorted 0-based indices -> 1-based range string, as MinerU 4.x --pages takes it."""
    runs, start, prev = [], pages[0], pages[0]
    for p in pages[1:] + [None]:
        if p is not None and p == prev + 1:
            prev = p
            continue
        runs.append(f"{start + 1}" if start == prev else f"{start + 1}-{prev + 1}")
        if p is not None:
            start = prev = p
    return ",".join(runs)


# ---------------------------------------------------------------- tiers 1 and 2

@functools.cache
def _oxide():
    import pdf_oxide
    pdf_oxide.set_log_level("error")  # recoverable-parse warnings would flood stderr
    return pdf_oxide


def _open_fitz(pdf: Path, password: str | None):
    import fitz
    doc = fitz.open(str(pdf))
    if doc.needs_pass and not doc.authenticate(password or ""):
        doc.close()
        raise CliError("PDF is encrypted: pass --password")
    return doc


def count_pages(pdf: Path, password: str | None) -> int:
    try:
        with _oxide().PdfDocument(str(pdf), password) as doc:
            return int(doc.page_count)
    except Exception:
        pass
    try:
        with _open_fitz(pdf, password) as doc:
            return doc.page_count
    except CliError:
        raise
    except Exception as e:
        raise CliError(f"cannot open {pdf.name}: {type(e).__name__}: {e}")


def text_oxide(pdf: Path, pages: list[int], fmt: str, password: str | None) -> list[dict]:
    with _oxide().PdfDocument(str(pdf), password) as doc:
        render = doc.to_markdown if fmt == "markdown" else doc.extract_text
        return [{"page": i + 1, "text": render(i)} for i in pages]


def text_pymupdf(pdf: Path, pages: list[int], password: str | None, blocks: bool) -> list[dict]:
    out = []
    with _open_fitz(pdf, password) as doc:
        for i in pages:
            page = doc[i]
            entry = {"page": i + 1, "text": page.get_text("text")}
            if blocks:
                entry["blocks"] = [
                    {"bbox": [round(float(v), 2) for v in b[:4]], "type": "image" if b[6] else "text",
                     "text": b[4]}
                    for b in page.get_text("blocks")
                ]
            out.append(entry)
    return out


def images_oxide(pdf: Path, pages: list[int], password: str | None, out_dir: Path) -> list[dict]:
    saved = []
    with _oxide().PdfDocument(str(pdf), password) as doc:
        for i in pages:
            for k, img in enumerate(doc.extract_image_bytes(i), 1):
                path = out_dir / f"p{i + 1:03d}_img{k:02d}.{img['format'].lower()}"
                path.write_bytes(img["data"])
                saved.append({"page": i + 1, "path": str(path),
                              "width": img["width"], "height": img["height"]})
    return saved


def images_pymupdf(pdf: Path, pages: list[int], password: str | None, out_dir: Path) -> list[dict]:
    saved = []
    with _open_fitz(pdf, password) as doc:
        for i in pages:
            for k, ref in enumerate(doc[i].get_images(full=True), 1):
                img = doc.extract_image(ref[0])
                path = out_dir / f"p{i + 1:03d}_img{k:02d}.{img['ext']}"
                path.write_bytes(img["image"])
                saved.append({"page": i + 1, "path": str(path),
                              "width": img["width"], "height": img["height"]})
    return saved


# ---------------------------------------------------------------- tier 3: MinerU

def find_mineru(explicit: str | None) -> tuple[Path, str] | None:
    """Locate the MinerU CLI -> (executable, flavor): kit = mineru-kit 4.x, legacy = mineru
    2.x/3.x, magic = magic-pdf 0.x/1.x. In 4.x `mineru` is the document-library CLI, so a
    `mineru` with a sibling `mineru-kit` resolves to the kit."""
    if explicit:
        if not Path(explicit).is_file():
            raise CliError(f"MinerU executable {explicit} does not exist", EXIT_MINERU)
        candidates = [Path(explicit)]
    else:
        names = ("mineru-kit", "mineru", "magic-pdf")
        candidates = [Path(hit) for hit in map(shutil.which, names) if hit]
        candidates += [MINERU_VENV_SCRIPTS / f"{name}.exe" for name in names]
    for exe in candidates:
        if not exe.is_file():
            continue
        stem = exe.stem.lower()
        if stem == "mineru":
            kit = exe.with_name("mineru-kit" + exe.suffix)
            return (kit, "kit") if kit.is_file() else (exe, "legacy")
        if stem in MINERU_FLAVORS:
            return exe, MINERU_FLAVORS[stem]
        raise CliError(f"cannot tell the MinerU generation from {exe.name}; "
                       "expected mineru-kit, mineru or magic-pdf", EXIT_USAGE)
    return None


def mineru_command(exe: Path, flavor: str, pdf: Path, job_dir: Path, pages: list[int],
                   page_count: int, args) -> list[str]:
    partial = len(pages) != page_count
    if flavor == "kit":
        cmd = [str(exe), "parse", str(pdf), "-o", str(job_dir)]
        if args.mineru_tier:
            cmd += ["--tier", args.mineru_tier]
        if args.mineru_backend:
            note("--mineru-backend applies to mineru 2.x/3.x only; ignored")
        if partial:
            cmd += ["--pages", to_ranges(pages)]
        return cmd
    cmd = [str(exe), "-p", str(pdf), "-o", str(job_dir)]
    if args.mineru_tier:
        note("--mineru-tier applies to mineru-kit 4.x only; ignored")
    if args.mineru_backend:
        if flavor == "legacy":
            cmd += ["-b", args.mineru_backend]
        else:
            note("--mineru-backend applies to mineru 2.x/3.x only; ignored")
    if partial:
        if pages[-1] - pages[0] + 1 != len(pages):
            note(f"{exe.name} takes one contiguous range: parsing pages {pages[0] + 1}-{pages[-1] + 1}")
        cmd += ["-s", str(pages[0]), "-e", str(pages[-1])]
    return cmd


def gpu_status() -> dict:
    """nvidia-smi snapshot of the GPU MinerU will land on (first CUDA_VISIBLE_DEVICES, else 0)."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return {"available": False, "reason": "nvidia-smi not found"}
    query = "--query-gpu=index,name,memory.total,memory.used,memory.free,utilization.gpu"
    try:
        r = subprocess.run([exe, query, "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"available": False, "reason": f"nvidia-smi failed: {e}"}
    if r.returncode != 0:
        return {"available": False,
                "reason": f"nvidia-smi exit {r.returncode}: {r.stderr.strip()[:200]}"}
    gpus = []
    for line in r.stdout.splitlines():
        f = [x.strip() for x in line.split(",")]
        try:
            gpus.append({"index": int(f[0]), "name": f[1], "total_mb": int(f[2]),
                         "used_mb": int(f[3]), "free_mb": int(f[4]),
                         "util_pct": int(f[5]) if f[5].isdigit() else None})
        except (IndexError, ValueError):  # "[N/A]" memory fields, blank lines
            continue
    if not gpus:
        return {"available": False, "reason": "nvidia-smi printed no readable GPU rows"}
    visible = os.environ.get("CUDA_VISIBLE_DEVICES", "").split(",")[0].strip()
    target = next((g for g in gpus if str(g["index"]) == visible), gpus[0])
    return {"available": True, "gpu": target}


def mineru_guard(args) -> tuple[Path, dict, list[str]]:
    """HEAVY_JOBS.md #8 checks -> (jobs root, GPU snapshot, refusals); no refusals = clear."""
    jobs_root = Path(args.mineru_jobs_dir or os.environ.get("MINERU_JOBS_DIR")
                     or MINERU_JOBS_DIR).resolve()
    refusals = []
    if jobs_root.drive.upper() == "C:":
        refusals.append(f"jobs dir {jobs_root} is on C:; heavy-job output belongs on D:")
    if (jobs_root / STOP_FILE).exists():
        refusals.append(f"stop-file {jobs_root / STOP_FILE} exists; delete it to allow MinerU")
    gpu = gpu_status()
    problem = ""
    if not gpu["available"]:
        problem = f"GPU state unknown ({gpu['reason']})"
    else:
        g = gpu["gpu"]
        if g["free_mb"] < args.min_free_vram_mb:
            problem = (f"GPU {g['index']} {g['name']}: {g['free_mb']} MB VRAM free, "
                       f"below {args.min_free_vram_mb} MB")
        if g["util_pct"] is not None and g["util_pct"] >= GPU_UTIL_WARN_PCT:
            note(f"warning: GPU {g['index']} is {g['util_pct']}% busy; MinerU will compete with it")
    if problem:
        if args.force_gpu:
            note(f"warning: {problem}; continuing because of --force-gpu")
        else:
            refusals.append(f"{problem}; --force-gpu overrides")
    return jobs_root, gpu, refusals


def _lower_priority() -> None:
    os.nice(10)  # POSIX child, between fork and exec


def _kill_tree(proc: subprocess.Popen) -> None:
    """MinerU forks render/inference workers; killing only the parent would orphan them."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
    else:
        os.killpg(proc.pid, signal.SIGKILL)
    proc.wait(timeout=30)


def run_mineru(pdf: Path, pages: list[int], page_count: int, args) -> dict:
    """Guarded MinerU run -> {"markdown", "job_dir", "plan"}; markdown is None on --dry-run."""
    found = find_mineru(args.mineru_bin or os.environ.get("MINERU_BIN"))
    jobs_root, gpu, refusals = mineru_guard(args)
    exe, flavor = found or (Path("mineru-kit"), "kit")
    slug = re.sub(r"[^\w.-]+", "_", pdf.stem)[:40]
    job_dir = jobs_root / f"{datetime.now():%Y%m%d-%H%M%S}-{slug}-{os.getpid()}"
    plan = {"cli": str(exe) if found else None, "flavor": flavor,
            "cmd": mineru_command(exe, flavor, pdf, job_dir, pages, page_count, args),
            "job_dir": str(job_dir),
            "priority": "BELOW_NORMAL_PRIORITY_CLASS" if os.name == "nt" else "nice +10",
            "gpu": gpu, "refusals": refusals}
    if args.dry_run:
        return {"markdown": None, "job_dir": job_dir, "plan": plan}
    if not found:
        raise CliError("MinerU CLI not found (mineru-kit / mineru / magic-pdf on PATH, "
                       f"MINERU_BIN or {MINERU_VENV_SCRIPTS}); installing it is a heavy job, "
                       "see ~/.brain/HEAVY_JOBS.md #8", EXIT_MINERU)
    if refusals:
        raise CliError("MinerU guard refused: " + "; ".join(refusals), EXIT_GUARD)

    tmp = job_dir / "tmp"
    tmp.mkdir(parents=True)
    env = dict(os.environ, TMP=str(tmp), TEMP=str(tmp), TMPDIR=str(tmp))
    nt = os.name == "nt"
    log_path = job_dir / "mineru.log"
    note(f"MinerU ({flavor}) started at below-normal priority; log: {log_path}")
    started = time.perf_counter()
    with open(log_path, "wb") as log:
        proc = subprocess.Popen(plan["cmd"], stdout=log, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, env=env, cwd=str(job_dir),
                                creationflags=BELOW_NORMAL_PRIORITY_CLASS if nt else 0,
                                preexec_fn=None if nt else _lower_priority,
                                start_new_session=not nt)
        try:
            rc = proc.wait(timeout=args.mineru_timeout)
        except subprocess.TimeoutExpired:
            _kill_tree(proc)
            raise CliError(f"MinerU ran past --mineru-timeout {args.mineru_timeout}s; process "
                           f"tree killed. Log: {log_path}", EXIT_MINERU)
        except KeyboardInterrupt:
            _kill_tree(proc)
            raise
    plan["elapsed_s"] = round(time.perf_counter() - started, 1)
    if rc != 0:
        tail = log_path.read_text(encoding="utf-8", errors="replace")[-2000:]
        raise CliError(f"MinerU exit {rc}. Log: {log_path}\n{tail}", EXIT_MINERU)
    produced = sorted(job_dir.rglob("*.md"), key=lambda p: p.stat().st_size, reverse=True)
    if not produced:
        raise CliError(f"MinerU finished but wrote no .md under {job_dir}. Log: {log_path}",
                       EXIT_MINERU)
    plan["markdown_file"] = str(produced[0])
    return {"markdown": produced[0].read_text(encoding="utf-8", errors="replace"),
            "job_dir": job_dir, "plan": plan}


def images_mineru(job_dir: Path, out_dir: Path) -> list[dict]:
    saved = []
    for src in sorted(job_dir.rglob("*")):
        if src.suffix.lower() not in IMAGE_EXTS or src.relative_to(job_dir).parts[0] == "tmp":
            continue
        dst = out_dir / src.name
        if dst.exists():
            dst = out_dir / f"{len(saved):03d}_{src.name}"
        shutil.copy2(src, dst)
        saved.append({"page": None, "path": str(dst), "source": str(src)})
    return saved


# ---------------------------------------------------------------- orchestration

def sanitize_pages(pages: list[dict], source: str) -> int:
    total = {"removed": 0, "by_class": {}, "by_codepoint": {}, "decoded_tags": ""}

    def clean(text: str) -> str:
        text, rep = _sanitize_unicode(text)
        if rep.get("removed"):
            total["removed"] += rep["removed"]
            for key in ("by_class", "by_codepoint"):
                for k, v in rep.get(key, {}).items():
                    total[key][k] = total[key].get(k, 0) + v
            total["decoded_tags"] += rep.get("decoded_tags", "")
        return text

    for p in pages:
        p["text"] = clean(p["text"])
        for b in p.get("blocks", []):
            b["text"] = clean(b["text"])
    if total["removed"]:
        print(_sanitize_fmt(total, source), file=sys.stderr)
    return total["removed"]


def engine_label(engine: str, mineru: dict | None) -> str:
    if engine == "oxide":
        return f"pdf_oxide {_oxide().VERSION}"
    if engine == "pymupdf":
        import fitz
        return f"PyMuPDF {fitz.VersionBind}"
    return f"MinerU ({mineru['plan']['flavor']})"


def extract(args) -> tuple[dict, int]:
    pdf = Path(args.input).expanduser()
    if not pdf.is_file():
        raise CliError(f"no such file: {pdf}", EXIT_USAGE)
    if args.blocks and args.format != "json":
        raise CliError("--blocks needs --format json", EXIT_USAGE)
    if args.blocks and args.tier == "mineru":
        raise CliError("--blocks needs PyMuPDF coordinates; the MinerU tier has none", EXIT_USAGE)
    started = time.perf_counter()
    page_count = count_pages(pdf, args.password)
    pages = parse_pages(args.pages, page_count)
    auto = args.tier == "auto"
    engine, fallbacks, out, mineru = args.tier, [], None, None

    if args.blocks and engine != "pymupdf":
        fallbacks.append({"from": engine, "to": "pymupdf",
                          "reason": "--blocks: bounding boxes come from PyMuPDF"})
        engine = "pymupdf"
    if engine in ("auto", "oxide"):
        try:
            out, engine = text_oxide(pdf, pages, args.format, args.password), "oxide"
        except Exception as e:  # pdf_oxide missing, or the file trips its parser
            if not auto:
                raise CliError(f"pdf_oxide failed: {type(e).__name__}: {e}")
            fallbacks.append({"from": "oxide", "to": "pymupdf", "reason": f"{type(e).__name__}: {e}"})
            engine = "pymupdf"
    if engine == "pymupdf":
        out = text_pymupdf(pdf, pages, args.password, args.blocks)
        if args.format == "markdown":
            note("PyMuPDF tier has no Markdown renderer; emitting plain text")
    if out is not None and auto and not any(p["text"].strip() for p in out):
        fallbacks.append({"from": engine, "to": "mineru",
                          "reason": "0 characters on the text layer: image-only or outlined-text PDF"})
        engine = "mineru"
    if engine == "mineru":
        try:
            mineru = run_mineru(pdf, pages, page_count, args)
        except CliError as e:
            if auto:
                raise CliError(f"no text layer on the selected pages; {e}", e.code) from e
            raise
        if mineru["markdown"] is None:
            plan = mineru["plan"]
            code = EXIT_MINERU if plan["cli"] is None else EXIT_GUARD if plan["refusals"] else EXIT_OK
            return {"origin": ORIGIN, "source": str(pdf), "dry_run": True, "fallbacks": fallbacks,
                    "mineru": plan}, code
        if args.format == "text":
            note("MinerU renders Markdown; --format text returns it as is")
        out = [{"page": None, "text": mineru["markdown"]}]

    images = []
    if args.extract_images:
        img_dir = Path(args.extract_images).expanduser()
        img_dir.mkdir(parents=True, exist_ok=True)
        if engine == "mineru":
            images = images_mineru(mineru["job_dir"], img_dir)
        elif engine == "pymupdf":
            images = images_pymupdf(pdf, pages, args.password, img_dir)
        else:
            try:
                images = images_oxide(pdf, pages, args.password, img_dir)
            except Exception as e:
                if not auto:
                    raise CliError(f"pdf_oxide image extraction failed: {type(e).__name__}: {e}")
                fallbacks.append({"from": "oxide", "to": "pymupdf",
                                  "reason": f"images: {type(e).__name__}: {e}"})
                images = images_pymupdf(pdf, pages, args.password, img_dir)

    removed = 0 if args.no_sanitize else sanitize_pages(out, pdf.name)
    chars = sum(len(p["text"].strip()) for p in out)
    empty = [p["page"] for p in out if p["page"] is not None and not p["text"].strip()]
    code = EXIT_OK
    if chars == 0 and not auto:
        note(f"0 characters extracted by tier {engine}: scanned PDF? try --tier mineru")
        code = EXIT_NO_TEXT
    elif empty:
        ranges = to_ranges([p - 1 for p in empty])
        note(f"{len(empty)} page(s) without a text layer: {ranges}; "
             f"for OCR run --tier mineru --pages {ranges}")
    result = {
        "origin": ORIGIN, "source": str(pdf), "tier": engine, "engine": engine_label(engine, mineru),
        "format": args.format, "page_count": page_count,
        "pages_selected": [i + 1 for i in pages], "chars": chars, "pages_without_text": empty,
        "fallbacks": fallbacks, "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
        "invisible_chars_removed": removed, "images": images,
    }
    if mineru:
        result["mineru"] = mineru["plan"]
    result["pages"] = out
    return result, code


def benchmark(pdf: Path, pages: list[int], password: str | None, runs: int) -> dict:
    """Median wall time of open + extract per engine. MinerU is left out on purpose: it is a
    guarded GPU job, not something to loop over."""

    def oxide_pass(method: str) -> int:
        with _oxide().PdfDocument(str(pdf), password) as doc:
            render = getattr(doc, method)
            return sum(len(render(i)) for i in pages)

    def pymupdf_pass() -> int:
        with _open_fitz(pdf, password) as doc:
            return sum(len(doc[i].get_text("text")) for i in pages)

    engines = {"oxide text (extract_text)": lambda: oxide_pass("extract_text"),
               "oxide markdown (to_markdown)": lambda: oxide_pass("to_markdown"),
               "pymupdf text (get_text)": pymupdf_pass}
    rows = []
    for name, run in engines.items():
        try:
            run()  # warm-up: imports, font caches
            times, chars = [], 0
            for _ in range(runs):
                t0 = time.perf_counter()
                chars = run()
                times.append((time.perf_counter() - t0) * 1000)
        except Exception as e:
            rows.append({"engine": name, "error": f"{type(e).__name__}: {e}"})
            continue
        median = statistics.median(times)
        rows.append({"engine": name, "median_ms": round(median, 2), "min_ms": round(min(times), 2),
                     "ms_per_page": round(median / len(pages), 3), "chars": chars})
    return {"origin": ORIGIN, "source": str(pdf), "pages": len(pages), "runs": runs,
            "results": rows, "upstream_claim": UPSTREAM_CLAIM}


def render_benchmark(report: dict) -> str:
    lines = [f"{Path(report['source']).name}: {report['pages']} page(s), median of {report['runs']} runs",
             f"{'engine':30s} {'median ms':>10s} {'min ms':>9s} {'ms/page':>8s} {'chars':>8s}"]
    timed = {}
    for r in report["results"]:
        if "error" in r:
            lines.append(f"{r['engine']:30s} unavailable: {r['error']}")
            continue
        timed[r["engine"]] = r["median_ms"]
        lines.append(f"{r['engine']:30s} {r['median_ms']:10.2f} {r['min_ms']:9.2f} "
                     f"{r['ms_per_page']:8.3f} {r['chars']:8d}")
    ox, mu = timed.get("oxide text (extract_text)"), timed.get("pymupdf text (get_text)")
    if ox and mu:
        verdict = (f"pdf_oxide {mu / ox:.2f}x faster" if ox < mu
                   else f"PyMuPDF {ox / mu:.2f}x faster")
        lines.append(f"text, oxide vs PyMuPDF on this file: {verdict}")
    lines.append(f"upstream claim: {report['upstream_claim']}")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="3-tier PDF extraction: pdf_oxide -> PyMuPDF -> MinerU (guarded).",
        epilog=f"origin: {ORIGIN}. Exit codes: 0 ok, 1 engine, 2 usage, 3 no text, "
               "4 MinerU guard refused, 5 MinerU missing/failed.")
    ap.add_argument("--input", "-i", required=True, help="PDF file")
    ap.add_argument("--format", "-f", choices=("text", "markdown", "json"), default="text")
    ap.add_argument("--pages", "-p", help="1-based, inclusive: 1-3,5,8- (default: all)")
    ap.add_argument("--extract-images", metavar="DIR",
                    help="write embedded images (MinerU tier: its figure crops) to DIR")
    ap.add_argument("--tier", choices=("auto", "oxide", "pymupdf", "mineru"), default="auto",
                    help="auto: oxide, PyMuPDF if oxide fails, MinerU if there is no text layer; "
                         "an explicit tier runs that engine only")
    ap.add_argument("--out", "-o", help="write the result to this file (UTF-8) instead of stdout")
    ap.add_argument("--benchmark", action="store_true",
                    help="time pdf_oxide vs PyMuPDF on --pages instead of extracting")
    ap.add_argument("--bench-runs", type=int, default=5, help="timed runs per engine (default 5)")
    ap.add_argument("--blocks", action="store_true",
                    help="per-block bounding boxes from PyMuPDF (needs --format json)")
    ap.add_argument("--password", help="user password of an encrypted PDF")
    ap.add_argument("--no-sanitize", action="store_true", help="keep invisible Unicode as is")
    g = ap.add_argument_group("MinerU tier (guard: ~/.brain/HEAVY_JOBS.md #8)")
    g.add_argument("--force-gpu", action="store_true",
                   help="run MinerU even when VRAM is short or the GPU state is unknown")
    g.add_argument("--min-free-vram-mb", type=int, default=MIN_FREE_VRAM_MB,
                   help=f"refuse MinerU below this much free VRAM (default {MIN_FREE_VRAM_MB})")
    g.add_argument("--mineru-bin", help="MinerU executable (default: MINERU_BIN, PATH, then "
                                        "the HEAVY_JOBS venv)")
    g.add_argument("--mineru-tier", choices=("flash", "basic", "standard", "advanced"),
                   help="mineru-kit 4.x quality tier (default: MinerU's own, standard)")
    g.add_argument("--mineru-backend", help="mineru 2.x/3.x -b backend, e.g. pipeline, "
                                            "vlm-transformers")
    g.add_argument("--mineru-jobs-dir",
                   help=f"job root (default: MINERU_JOBS_DIR or {MINERU_JOBS_DIR}); C: is refused")
    g.add_argument("--mineru-timeout", type=int, default=3600,
                   help="seconds before the MinerU process tree is killed (default 3600)")
    g.add_argument("--dry-run", action="store_true",
                   help="print the MinerU plan and guard verdict, launch nothing")
    return ap


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    try:
        if args.benchmark:
            pdf = Path(args.input).expanduser()
            if not pdf.is_file():
                raise CliError(f"no such file: {pdf}", EXIT_USAGE)
            pages = parse_pages(args.pages, count_pages(pdf, args.password))
            report = benchmark(pdf, pages, args.password, max(1, args.bench_runs))
            payload = (json.dumps(report, ensure_ascii=False, indent=2) if args.format == "json"
                       else render_benchmark(report))
            code, summary = EXIT_OK, "benchmark done"
        else:
            result, code = extract(args)
            if result.get("dry_run") or args.format == "json":
                payload = json.dumps(result, ensure_ascii=False, indent=2)
            else:
                payload = PAGE_SEP[args.format].join(p["text"] for p in result["pages"])
            summary = ("MinerU dry run" if result.get("dry_run") else
                       f"tier={result['tier']} pages={len(result['pages_selected'])}/"
                       f"{result['page_count']} chars={result['chars']} "
                       f"images={len(result['images'])} {result['elapsed_ms']} ms"
                       + "".join(f" [{f['from']}->{f['to']}: {f['reason']}]"
                                 for f in result["fallbacks"]))
    except CliError as e:
        note(str(e))
        return e.code
    if args.out:
        out = Path(args.out).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(payload, encoding="utf-8")
        summary += f" -> {out}"
    else:
        sys.stdout.write(payload if payload.endswith("\n") else payload + "\n")
    note(summary)
    return code


if __name__ == "__main__":
    sys.exit(main())
