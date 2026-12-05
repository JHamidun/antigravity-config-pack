#!/usr/bin/env python3
"""
gen_subs.py — Convert SRT (with optional word-level timings JSON) to ASS subtitles for 4 markets.

Features:
- Platform safe zones (`reels`, `tiktok`, `shorts`, `landscape`) with proper MarginL/MarginR/MarginV.
- Escapes literal `{` and `}` (`\\{`, `\\}`) in subtitle text while preserving leading ASS positioning
  tags (`{\\an8}`, `{\\pos(...)}`) if present at the start of an SRT cue.
- Auto-detects Arabic script (`MR` market `ar` / `ar+fr`) and switches non-Arabic presets
  (`Impact` / `Helvetica Neue`) to Windows `Tahoma` with `Encoding=-1` + RLM (`\\u200F`) BiDi anchoring.
- Smart 4-market preposition/conjunction/particle non-dangling in `chunk_words` (`RU`, `PT`, `FR`).
- Optional `--words-json` alignment to exact Whisper/Deepgram word timestamps instead of uniform division.

Usage:
    python gen_subs.py input.srt output.ass
    python gen_subs.py input.srt output.ass --font helvetica --platform tiktok
    python gen_subs.py input.srt output.ass --words-json words.json --offset 0.10 --max-words 2
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

ASS_HEADER_TEMPLATE = """[Script Info]
Title: Reel Subtitles
ScriptType: v4.00+
YCbCr Matrix: TV.709
PlayResX: {play_res_x}
PlayResY: {play_res_y}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
{style_lines}

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

FONT_PRESETS = {
    "impact":    dict(fontname="Impact", fontsize=90, outline=8, spacing=2),
    "helvetica": dict(fontname="Helvetica Neue", fontsize=80, outline=3, spacing=2),
    "arial":     dict(fontname="Arial", fontsize=86, outline=5, spacing=1),
    "tahoma":    dict(fontname="Tahoma", fontsize=86, outline=5, spacing=0),
}

# (MarginL, MarginR, MarginV, PlayResX, PlayResY)
PLATFORM_SAFE_ZONES = {
    "reels":     (60, 120, 420, 1080, 1920),
    "tiktok":    (60, 140, 420, 1080, 1920),
    "shorts":    (60, 120, 350, 1080, 1920),
    "landscape": (80,  80,  80, 1920, 1080),
}

NON_ARABIC_FONTS = {"impact", "helvetica", "helvetica neue"}
ARABIC_RE = re.compile(r"[\u0600-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")
LEADING_ASS_TAG_RE = re.compile(r"^(\{\\(?:an[1-9]|a\d+|pos\([^)]*\)|move\([^)]*\)|fad\([^)]*\))\})+")

RU_FWD = frozenset({
    "в", "во", "на", "с", "со", "к", "ко", "и", "а", "но", "о", "об", "обо",
    "у", "не", "ни", "по", "за", "из", "изо", "от", "ото", "до", "для", "при", "про", "без", "над", "под",
})
PT_FWD = frozenset({
    "a", "o", "os", "as", "e", "é", "de", "da", "do", "das", "dos",
    "em", "no", "na", "nos", "nas", "um", "uma", "se", "ao", "à", "por", "com",
})
FR_FWD = frozenset({
    "à", "y", "en", "le", "la", "les", "de", "du", "des",
    "un", "une", "et", "ou", "ne", "au", "aux", "ce", "se",
})
FWD_STOPWORDS = RU_FWD | PT_FWD | FR_FWD
RU_ENCLITICS = frozenset({"же", "ли", "бы", "ж", "ль", "б"})

SENTENCE_END_RE = re.compile(r"[.!?؟…;]+[\"'»”)\]]*$")
WORD_CLEAN_RE = re.compile(r"^[\"'«“(\[{]+|[\"'»”)\]},.:;!?؟…]+$")


def has_arabic(text: str) -> bool:
    """Return True if text contains Arabic characters."""
    return bool(ARABIC_RE.search(text or ""))


def escape_ass_braces(text: str) -> str:
    """Escape literal `{` and `}` so ASS does not drop bracketed text."""
    return text.replace("{", r"\{").replace("}", r"\}")


def _extract_leading_ass_tags(text: str) -> tuple[str, str]:
    """Separate explicit leading ASS layout tags (like `{\\an8}`) from spoken cue text."""
    m = LEADING_ASS_TAG_RE.match(text.strip())
    if m:
        return m.group(0), text.strip()[m.end():].strip()
    return "", text.strip()


def _norm_token(token: str) -> str:
    return WORD_CLEAN_RE.sub("", token.strip()).lower()


def parse_srt_time(s: str) -> float:
    """Parse SRT timestamp '00:00:01,234' to float seconds."""
    s = s.strip().replace(",", ".")
    h, m, rest = s.split(":")
    sec, ms = rest.split(".")
    return int(h) * 3600 + int(m) * 60 + int(sec) + int(ms.ljust(3, "0")[:3]) / 1000.0


def fmt_ass_time(t: float) -> str:
    """Format float seconds to ASS timestamp '0:00:01.23'."""
    t = max(0.0, float(t))
    h = int(t // 3600)
    m = int((t % 3600) // 60)
    s = t % 60
    cs = round((s - int(s)) * 100)
    if cs >= 100:
        cs = 99
    return f"{h}:{m:02d}:{int(s):02d}.{cs:02d}"


def chunk_word_tokens(words: list[str], max_words: int = 3) -> list[list[str]]:
    """Split word list into smart chunks of ~max_words without leaving dangling prepositions."""
    max_words = max(1, int(max_words))
    tokens = [w for w in words if w.strip()]
    if not tokens:
        return []

    chunks: list[list[str]] = []
    cur: list[str] = []
    n = len(tokens)

    for idx, w in enumerate(tokens):
        clean = _norm_token(w)
        nxt = tokens[idx + 1] if idx + 1 < n else None

        if not cur and chunks and clean in RU_ENCLITICS and not SENTENCE_END_RE.search(chunks[-1][-1]):
            chunks[-1].append(w)
            continue

        cur.append(w)
        if SENTENCE_END_RE.search(w):
            chunks.append(cur)
            cur = []
            continue

        if len(cur) >= max_words:
            if nxt is not None and _norm_token(nxt) in RU_ENCLITICS:
                chunks.append(cur)
                cur = []
                continue

            last_clean = _norm_token(cur[-1])
            if nxt is not None and last_clean in FWD_STOPWORDS:
                if len(cur) > 1:
                    dangling = cur.pop()
                    chunks.append(cur)
                    cur = [dangling]
                else:
                    continue
            else:
                chunks.append(cur)
                cur = []

    if cur:
        chunks.append(cur)
    return chunks


def chunk_words(text: str, max_words: int = 3) -> list[str]:
    """Split text into smart chunks of max N words for subtitle pacing."""
    return [" ".join(grp) for grp in chunk_word_tokens(text.split(), max_words=max_words)]


def _load_words_list(words_json_path: str | None) -> list[dict]:
    if not words_json_path:
        return []
    with open(words_json_path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    if isinstance(data, list):
        raw = data
    elif isinstance(data, dict):
        if "words" in data and isinstance(data["words"], list):
            raw = data["words"]
        elif "segments" in data and isinstance(data["segments"], list):
            raw = [w for seg in data["segments"] for w in (seg.get("words") or [])]
        else:
            raw = []
    else:
        raw = []
    out = []
    for item in raw:
        w = str(item.get("word", "")).strip()
        if w and item.get("start") is not None and item.get("end") is not None:
            out.append({"word": w, "norm": _norm_token(w), "start": float(item["start"]), "end": float(item["end"])})
    return out


def _align_chunks_to_words(
    token_groups: list[list[str]],
    raw_cue_start: float,
    raw_cue_end: float,
    word_pool: list[dict],
    pool_cursor: int,
    offset: float,
) -> tuple[list[tuple[float, float]], int, int]:
    """Match cue token groups to `--words-json` timings; fall back to uniform timing if unmatched."""
    total_tokens = sum(len(g) for g in token_groups)
    if not word_pool or total_tokens == 0:
        dur = max(0.05, raw_cue_end - raw_cue_start)
        step = dur / len(token_groups)
        return [
            (raw_cue_start + offset + i * step, raw_cue_start + offset + (i + 1) * step)
            for i in range(len(token_groups))
        ], pool_cursor, 0

    # Find candidate window inside word_pool overlapping [raw_cue_start - 0.5, raw_cue_end + 0.5]
    idx = pool_cursor
    while idx < len(word_pool) and word_pool[idx]["end"] < raw_cue_start - 0.35:
        idx += 1

    matched: list[dict | None] = []
    scan = idx
    for grp in token_groups:
        for tok in grp:
            tnorm = _norm_token(tok)
            found = None
            for look in range(scan, min(len(word_pool), scan + 6)):
                cand = word_pool[look]
                if cand["start"] > raw_cue_end + 0.75:
                    break
                if cand["norm"] == tnorm or (not tnorm and cand["word"] == tok):
                    found = cand
                    scan = look + 1
                    break
            if found is None and scan < len(word_pool) and word_pool[scan]["start"] <= raw_cue_end + 0.35:
                found = word_pool[scan]
                scan += 1
            matched.append(found)

    matched_cnt = sum(1 for x in matched if x is not None)
    if matched_cnt == 0:
        dur = max(0.05, raw_cue_end - raw_cue_start)
        step = dur / len(token_groups)
        return [
            (raw_cue_start + offset + i * step, raw_cue_start + offset + (i + 1) * step)
            for i in range(len(token_groups))
        ], pool_cursor, 0

    spans: list[tuple[float, float]] = []
    pos = 0
    for grp in token_groups:
        sub = [x for x in matched[pos: pos + len(grp)] if x is not None]
        pos += len(grp)
        if sub:
            cs = sub[0]["start"] + offset
            ce = max(cs + 0.05, sub[-1]["end"] + offset)
            spans.append((cs, ce))
        else:
            prev_e = spans[-1][1] if spans else (raw_cue_start + offset)
            spans.append((prev_e, prev_e + 0.25))

    # Tile contiguous chunks within cue cleanly so next chunk starts at its first word start
    tiled: list[tuple[float, float]] = []
    for i, (cs, ce) in enumerate(spans):
        if i + 1 < len(spans) and spans[i + 1][0] > cs:
            ce = min(max(ce, cs + 0.04), spans[i + 1][0]) if ce > spans[i + 1][0] else spans[i + 1][0]
        if ce <= cs:
            ce = cs + 0.05
        tiled.append((cs, ce))

    return tiled, scan, matched_cnt


def _format_chunk_text(lead_tag: str, grp: list[str]) -> str:
    escaped = [escape_ass_braces(w) for w in grp]
    joined = " ".join(escaped)
    if has_arabic(joined) or (ARABIC_RE.search(joined) is not None):
        tail_rlm = "\u200f" if joined.endswith(("؟", "?", "!")) or re.search(r"[0-9A-Za-z][?!؟….:)]+$", joined) else ""
        return f"{lead_tag}\u200f{joined}{tail_rlm}"
    return f"{lead_tag}{joined}"


def srt_to_ass(
    srt_path: str,
    ass_path: str,
    offset: float = 0.0,
    max_words: int = 3,
    font: str = "impact",
    *,
    words_json: str | None = None,
    platform: str = "reels",
) -> None:
    """Convert SRT file to ASS with smart word chunking, 4-market BiDi, and platform safe zones."""
    with open(srt_path, "r", encoding="utf-8-sig") as f:
        content = f.read()

    word_pool = _load_words_list(words_json)
    pool_cursor = 0
    word_timed_chunks = 0

    norm_content = content.replace("\r\n", "\n").strip()
    blocks = re.split(r"\n\s*\n+", norm_content) if norm_content else []
    entries: list[tuple[str, str, str]] = []
    any_arabic = has_arabic(norm_content) or any(has_arabic(w["word"]) for w in word_pool)

    for block in blocks:
        lines = [ln.strip() for ln in block.strip().split("\n") if ln.strip()]
        if len(lines) < 2:
            continue
        time_idx = 0 if "-->" in lines[0] else (1 if len(lines) >= 2 and "-->" in lines[1] else -1)
        if time_idx < 0 or time_idx + 1 >= len(lines):
            continue
        m = re.match(r"(\S+)\s+-->\s+(\S+)", lines[time_idx])
        if not m:
            continue
        raw_start = parse_srt_time(m.group(1))
        raw_end = parse_srt_time(m.group(2))
        cue_raw_text = " ".join(lines[time_idx + 1:]).strip()
        lead_tag, spoken_text = _extract_leading_ass_tags(cue_raw_text)

        token_groups = chunk_word_tokens(spoken_text.split(), max_words=max_words)
        if not token_groups:
            continue

        # Propagate Arabic RLM awareness across all chunks of an Arabic-starting cue (e.g. trailing "Academy 2026؟")
        cue_is_arabic = has_arabic(spoken_text)

        spans, pool_cursor, matched_cnt = _align_chunks_to_words(
            token_groups, raw_start, raw_end, word_pool, pool_cursor, offset
        )
        if matched_cnt > 0:
            word_timed_chunks += len(token_groups)

        for (cs, ce), grp in zip(spans, token_groups):
            if cue_is_arabic and not has_arabic(" ".join(grp)):
                escaped = [escape_ass_braces(w) for w in grp]
                joined = " ".join(escaped)
                tail_rlm = "\u200f" if joined.endswith(("؟", "?", "!")) or re.search(r"[0-9A-Za-z][?!؟….:)]+$", joined) else ""
                chunk_str = f"{lead_tag}\u200f{joined}{tail_rlm}"
            else:
                chunk_str = _format_chunk_text(lead_tag, grp)
            entries.append((fmt_ass_time(cs), fmt_ass_time(ce), chunk_str))

    ml, mr, mv, prx, pry = PLATFORM_SAFE_ZONES.get(platform, PLATFORM_SAFE_ZONES["reels"])
    preset = FONT_PRESETS.get(font.lower(), dict(fontname=font, fontsize=86, outline=5, spacing=1))
    eff_font = preset["fontname"]
    eff_spacing = preset["spacing"]
    eff_outline = preset["outline"]
    eff_size = preset["fontsize"]

    if any_arabic and eff_font.lower() in NON_ARABIC_FONTS:
        eff_font = "Tahoma"
        eff_spacing = 0
        eff_outline = min(eff_outline, 5)
    encoding = -1 if any_arabic else 1

    style_line = (
        f"Style: Default,{eff_font},{eff_size},&H00FFFFFF,&H000000FF,&H00000000,&H00000000,"
        f"-1,0,0,0,100,100,{eff_spacing},0,1,{eff_outline},0,2,{ml},{mr},{mv},{encoding}"
    )
    header = ASS_HEADER_TEMPLATE.format(
        play_res_x=prx,
        play_res_y=pry,
        style_lines=style_line,
    )

    out_dir = os.path.dirname(os.path.abspath(ass_path))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    with open(ass_path, "w", encoding="utf-8") as f:
        f.write(header)
        for s, e, t in entries:
            f.write(f"Dialogue: 0,{s},{e},Default,,0,0,0,,{t}\n")

    extras = [f"offset={offset:.2f}s", f"font={eff_font}", f"platform={platform}"]
    if any_arabic:
        extras.append("arabic RTL")
    if word_timed_chunks:
        extras.append(f"{word_timed_chunks} word-timed")
    print(f"Done: {len(entries)} subtitle chunks ({', '.join(extras)}) -> {ass_path}")


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    parser = argparse.ArgumentParser(description="Convert SRT to ASS subtitles for 4-market reels/landscape")
    parser.add_argument("srt", help="Input SRT file")
    parser.add_argument("ass", help="Output ASS file")
    parser.add_argument(
        "--offset",
        type=float,
        default=0.0,
        help="Time offset in seconds (e.g. for intro duration)",
    )
    parser.add_argument(
        "--max-words",
        type=int,
        default=3,
        help="Max words per subtitle chunk (default: 3)",
    )
    parser.add_argument(
        "--font",
        default="impact",
        help="Font style preset (impact, helvetica, arial, tahoma) or Windows system font name",
    )
    parser.add_argument(
        "--words-json",
        default=None,
        help="Optional Deepgram/Whisper word timings JSON ([{\"word\":..., \"start\":..., \"end\":...}])",
    )
    parser.add_argument(
        "--platform",
        default="reels",
        choices=list(PLATFORM_SAFE_ZONES.keys()),
        help="Platform safe-zone preset (default: reels, MarginV=420)",
    )
    args = parser.parse_args()
    srt_to_ass(
        args.srt,
        args.ass,
        offset=args.offset,
        max_words=args.max_words,
        font=args.font,
        words_json=args.words_json,
        platform=args.platform,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
