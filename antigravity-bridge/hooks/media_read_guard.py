#!/usr/bin/env python3
"""Block oversized raw media and binary reads that bloat chat trajectories.

PreToolUse hook for `read_file` / `view_file`. Answers `{"decision": "allow"}` or `{"decision": "deny", "reason": ...}`
and fails open on any error.

v7.5:
- `.ts` is no longer a video extension: it selected the 128 KB video cap for TypeScript sources (`lib.dom.d.ts` is
  1.8 MB). A `.ts` file is treated as video only when its first bytes ARE an MPEG transport stream (0x47 sync bytes).
- `.jpg` / `.jpeg` joined the image cap (15 MB).
- The large-PDF advice names a command that works: `fast_pdf_extract.py --input <pdf> --pages 1-3 --tier pymupdf`
  (`office_render.py` exits 2 on a PDF).
- Paths: UNC `file://host/share/x` keeps its authority (`\\\\host\\share\\x`), MSYS `/d/x` and WSL `/mnt/d/x` map to
  `D:/x`, a relative name resolves against the tool's working directory, JSON-string `toolCall.args` are decoded.
- Latency: a payload that names none of the guarded extensions is allowed before any JSON parsing; `json` (and the
  `re` it pulls in) is imported only to print a deny, `urllib.parse` only for a `file:` URI.
"""

from __future__ import annotations

import os
import sys

ALLOW = '{"decision": "allow"}'
VIDEO_EXTS = frozenset(
    {
        ".mp4",
        ".m4v",
        ".mov",
        ".mkv",
        ".avi",
        ".webm",
    }
)
AUDIO_EXTS = frozenset(
    {
        ".mp3",
        ".wav",
        ".m4a",
        ".flac",
        ".ogg",
        ".opus",
        ".aac",
    }
)
HEAVY_MEDIA_EXTS = VIDEO_EXTS | AUDIO_EXTS
MAX_VIDEO_BYTES = 128 * 1024
MAX_AUDIO_BYTES = 1024 * 1024
BINARY_EXTS = frozenset({
    ".db", ".sqlite", ".sqlite3", ".db-wal", ".db-shm", ".npz", ".npy", ".onnx",
    ".pt", ".pth", ".safetensors", ".gguf", ".bin", ".zip", ".7z", ".rar", ".tar",
    ".gz", ".bz2", ".xz", ".exe", ".dll", ".pyd", ".so", ".iso", ".dmg",
})
IMAGE_EXTS = frozenset({".bmp", ".tif", ".tiff", ".png", ".webp", ".jpg", ".jpeg"})
MAX_BINARY_BYTES = 256 * 1024
MAX_PDF_BYTES = 10 * 1024**2
MAX_IMAGE_BYTES = 15 * 1024**2
TS_EXT = ".ts"  # TypeScript source OR MPEG transport stream: decided by content, never by the name alone
GUARDED_EXTS = HEAVY_MEDIA_EXTS | BINARY_EXTS | IMAGE_EXTS | {".pdf", TS_EXT}
READ_TOOLS = ("read_file", "view_file")
PATH_KEYS = ("Path", "path", "AbsolutePath", "absolutePath", "TargetFile", "file_path", "filePath")
PDF_EXTRACTOR = "~/.gemini/config/skills/pdf/scripts/fast_pdf_extract.py"


class _ScanCtx:
    """Attributes the C scanner of `_json` reads (the same ones json.JSONDecoder exposes)."""

    strict = True
    object_hook = None
    object_pairs_hook = None
    parse_float = float
    parse_int = int
    parse_constant = float


def _loads(text: str):
    """json.loads without importing json / re (C scanner of `_json`); falls back to json.loads on any surprise."""
    s = text.strip()
    try:
        import _json

        obj, end = _json.make_scanner(_ScanCtx())(s, 0)  # type: ignore[arg-type]
        if end == len(s):
            return obj
    except Exception:
        pass
    import json

    return json.loads(s)


def _normalize_path(raw_path: str, cwd: str = "") -> str:
    """The file a tool path really names on this machine: `file:` URIs (local drive AND `file://host/share` UNC),
    MSYS / Git Bash `/d/x`, WSL `/mnt/d/x`, `~`, `%VAR%`; a relative name resolves against `cwd`."""
    s = (raw_path or "").strip().strip("\"'")
    if s[:5].lower() == "file:":
        from urllib.parse import unquote  # lazy: only a file: URI pays for urllib (it imports re)

        rest = unquote(s[5:])
        if rest.startswith("//"):
            host, _, tail = rest[2:].partition("/")
            # `file:///D:/x` and `file://localhost/D:/x` are local; any other authority is a UNC host
            if host.lower() in ("", "localhost"):
                rest = "/" + tail
            elif len(host) == 2 and host[0].isalpha() and host[1] == ":":
                rest = host + "/" + tail
            else:
                rest = "//" + host + "/" + tail
        if len(rest) >= 3 and rest[0] == "/" and rest[2] == ":":
            rest = rest[1:]  # `/D:/x` -> `D:/x`
        s = rest
    s = os.path.expandvars(os.path.expanduser(s))
    if os.name == "nt" and s:
        p = s.replace("\\", "/")
        if p.startswith("//"):
            s = p.replace("/", "\\")  # UNC `//host/share/x` -> `\\host\share\x`
        elif p[:5].lower() == "/mnt/" and p[5:6].isascii() and p[5:6].isalpha() and p[6:7] in ("/", ""):
            s = p[5] + ":/" + p[7:]  # WSL `/mnt/d/x` -> `d:/x`
        elif p[:1] == "/" and p[1:2].isascii() and p[1:2].isalpha() and p[2:3] in ("/", ""):
            s = p[1] + ":/" + p[3:]  # MSYS `/d/x` -> `d:/x`
    if cwd and s and not os.path.isabs(s):
        s = os.path.join(_normalize_path(cwd), s)
    return os.path.normpath(s) if s else ""


def _is_mpeg_ts(path: str) -> bool:
    """Check three 188-byte MPEG-TS packet starts using one bounded read."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(377)
    except OSError:
        return False
    return head[::188] == b"GGG"


def _limit_and_advice(ext: str, path: str) -> tuple[int, str]:
    """(size cap in bytes, what to do instead) for one guarded extension."""
    if ext in BINARY_EXTS:
        return MAX_BINARY_BYTES, "Inspect metadata or extract bounded text with Python/CLI instead of read_file."
    if ext == ".pdf":
        return MAX_PDF_BYTES, (
            f'Extract bounded text instead of the raw file: python "{PDF_EXTRACTOR}" --input "{path}" --pages 1-3 '
            "--tier pymupdf (1-based page ranges). To LOOK at a page, render one with Poppler "
            f'(pdftoppm -f 1 -l 1 -r 80 -png "{path}" "<scratch/page>") and read that PNG.'
        )
    if ext in IMAGE_EXTS:
        return MAX_IMAGE_BYTES, "Downscale/crop to JPG first, then inspect that smaller image."
    if ext in VIDEO_EXTS or ext == TS_EXT:
        return MAX_VIDEO_BYTES, (
            "Use ffmpeg contact sheets (JPG), ffprobe, youtube-transcript/scripts/watch_video.py, "
            "whisperx/deepgram, or delivery_qa/validate_render.py. For audio/stress listening, extract "
            "a compact mono preview to scratch/: "
            f'ffmpeg -y -i "{path}" -vn -ac 1 -ar 22050 -b:a 48k "<scratch/listen.mp3>" -loglevel error'
        )
    return MAX_AUDIO_BYTES, (
        "For direct listening / RU stress QA without bloating SQLite, transcode a compact mono "
        "preview (<500 KB) to scratch/ first, then call read_file on it: "
        f'ffmpeg -y -i "{path}" -vn -ac 1 -ar 22050 -b:a 48k "<scratch/listen.mp3>" -loglevel error'
    )


def decide(payload: dict) -> str:
    """The hook's stdout line for one PreToolUse payload."""
    tool_call = payload.get("toolCall")
    tool_call = tool_call if isinstance(tool_call, dict) else {}
    tool_name = tool_call.get("name") or payload.get("tool_name") or ""
    if tool_name not in READ_TOOLS:
        return ALLOW
    args = tool_call.get("args") or payload.get("arguments") or {}
    if isinstance(args, str):  # transcript-style JSON string: decode once
        try:
            args = _loads(args)
        except Exception:
            args = {}
    if not isinstance(args, dict):
        return ALLOW
    raw_p = ""
    for key in PATH_KEYS:
        val = args.get(key)
        if isinstance(val, str) and val.strip():
            raw_p = val
            break
    if not raw_p:
        return ALLOW
    cwd = payload.get("cwd")
    if not (isinstance(cwd, str) and cwd.strip()):
        wps = payload.get("workspacePaths")
        cwd = wps[0] if isinstance(wps, list) and wps and isinstance(wps[0], str) else ""
    path = _normalize_path(raw_p, cwd)
    ext = os.path.splitext(path)[1].lower()
    if ext not in GUARDED_EXTS:
        return ALLOW
    try:
        sz = os.stat(path).st_size  # one stat: a missing file / a directory is not ours to judge
    except OSError:
        return ALLOW
    if not os.path.isfile(path):
        return ALLOW
    limit, advice = _limit_and_advice(ext, path)
    if sz <= limit:
        return ALLOW
    if ext == TS_EXT and (path.lower().endswith(".d.ts") or not _is_mpeg_ts(path)):
        return ALLOW  # TypeScript source: text, readable by line ranges
    import json

    mb = sz / (1024 * 1024)
    return json.dumps(
        {
            "decision": "deny",
            "reason": (
                f"BLOCKED by media_read_guard: reading raw {ext} ({mb:.1f} MB: {path}) via "
                f"read_file bloats conversation SQLite and breaks context summarization "
                f"(stream idle timeout 5m0s). {advice}"
            ),
        },
        ensure_ascii=False,
    )


def main() -> int:
    out = ALLOW
    try:
        if hasattr(sys.stdin, "reconfigure"):
            sys.stdin.reconfigure(encoding="utf-8", errors="replace")
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        raw = sys.stdin.read()
        # FAST PATH: no guarded extension anywhere in the payload -> allow without parsing it (`%2e`: an encoded dot)
        low = raw.lower()
        if raw.strip() and ("%2e" in low or any(ext in low for ext in GUARDED_EXTS)):
            payload = _loads(raw)
            if isinstance(payload, dict):
                out = decide(payload)
    except Exception:
        out = ALLOW
    print(out)
    return 0


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        print(ALLOW)
