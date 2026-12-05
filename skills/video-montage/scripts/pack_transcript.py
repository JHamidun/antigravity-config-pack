#!/usr/bin/env python3
"""Упакованная расшифровка: плотный текстовый вид материала вместо гоняния по видео.

Идея из video-use (browser-use): агент монтирует не «просматривая» видео, а читая
компактное пофразовое представление с таймкодами — ~12 КБ текста вместо мегабайтов
кадров. Решения о склейках принимаются по границам слов и паузам в речи; картинка
подтягивается следом.

Что делает скрипт:
  1. Извлекает звук (16 кГц моно), шлёт в Deepgram nova-3 (word-level + диаризация).
  2. Кеширует сырой JSON в <edit_dir>/transcripts/<имя>.json — повторный запуск
     НЕ перетранскрибирует (правило: кеш священен).
  3. Пакует всё в <edit_dir>/takes_packed.md: пофразовые строки с таймкодами,
     спикерами и явными метками пауз — готовые точки реза.

Формат упаковки:
    ## clip_name  (duration 43.0s, 8 phrases, speech 31.2s)
      [002.52-005.36] S0 Девяносто процентов работы веб-агента уходит впустую.
      ~~ gap 0.82s ~~
      [006.18-006.74] S0 Мы это починили.

Фраза рвётся на паузе >= 0.5 с или смене спикера. Паузы >= 0.4 с печатаются
отдельной строкой — это кандидаты на склейку (150-400 мс годятся, < 150 мс резать
опасно). Дальше по конвейеру: выбор диапазонов -> edl.json -> edl_render.py.

    python pack_transcript.py clip1.mp4 clip2.mov -o edit/
    python pack_transcript.py *.mp4 -o edit/ --lang ru
    python pack_transcript.py voice.mp3 -o edit/ --gap 0.6
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import subprocess
import sys
import tempfile

PHRASE_GAP = 0.5      # разрыв фразы: пауза длиннее этого
MARK_GAP = 0.4        # паузы от этого порога печатаются как точки реза
MAX_PHRASE = 15.0     # длиннее — дорезаем по самой большой внутренней паузе
SOFT_GAP = 0.2        # минимальная пауза, годная для дореза длинной фразы


def load_key() -> str:
    key = os.getenv("DEEPGRAM_API_KEY")
    if not key:
        env = pathlib.Path.home() / ".claude" / ".credentials.master.env"
        if env.exists():
            for line in env.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.startswith("DEEPGRAM_API_KEY="):
                    key = line.split("=", 1)[1].strip().strip('"')
                    break
    if not key:
        sys.exit("DEEPGRAM_API_KEY не найден ни в окружении, ни в .credentials.master.env")
    return key


def probe_duration(path: pathlib.Path) -> float:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


def transcribe(media: pathlib.Path, cache: pathlib.Path, lang: str) -> dict:
    """Deepgram nova-3 REST; сырой ответ кешируется рядом с проектом."""
    if cache.exists():
        return json.loads(cache.read_text(encoding="utf-8"))

    import requests  # локальный импорт: при работе из кеша сеть не нужна

    with tempfile.TemporaryDirectory() as td:
        wav = pathlib.Path(td) / "audio.mp3"
        r = subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(media),
             "-vn", "-ac", "1", "-ar", "16000", "-b:a", "64k", str(wav)],
            capture_output=True, text=True)
        if r.returncode != 0 or not wav.exists():
            sys.exit(f"ffmpeg не извлёк звук из {media.name}: {r.stderr.strip()[:300]}")
        audio = wav.read_bytes()

    resp = requests.post(
        "https://api.deepgram.com/v1/listen",
        params={"model": "nova-3", "language": lang, "diarize": "true",
                "punctuate": "true", "smart_format": "true",
                "filler_words": "true"},
        headers={"Authorization": f"Token {load_key()}",
                 "Content-Type": "audio/mpeg"},
        data=audio, timeout=1800)
    if resp.status_code != 200:
        sys.exit(f"Deepgram {resp.status_code}: {resp.text[:300]}")
    data = resp.json()
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


def words_of(data: dict) -> list[dict]:
    """Плоский список слов из ответа Deepgram: start, end, word, speaker."""
    try:
        alt = data["results"]["channels"][0]["alternatives"][0]
    except (KeyError, IndexError):
        return []
    out = []
    for w in alt.get("words", []):
        out.append({"start": float(w["start"]), "end": float(w["end"]),
                    "word": w.get("punctuated_word") or w["word"],
                    "speaker": w.get("speaker", 0)})
    return out


def phrases_of(words: list[dict], gap: float) -> list[dict]:
    """Фразы: рвём на паузе >= gap или смене спикера."""
    out: list[dict] = []
    cur: list[dict] = []
    for w in words:
        if cur and (w["start"] - cur[-1]["end"] >= gap
                    or w["speaker"] != cur[-1]["speaker"]):
            out.extend(_split_long(cur))
            cur = []
        cur.append(w)
    if cur:
        out.extend(_split_long(cur))
    return out


def _split_long(ws: list[dict]) -> list[dict]:
    """Фраза длиннее MAX_PHRASE без таймкодов внутри бесполезна для выбора
    реза — дорезаем рекурсивно по самой большой внутренней паузе >= SOFT_GAP."""
    if ws[-1]["end"] - ws[0]["start"] <= MAX_PHRASE or len(ws) < 2:
        return [_mk_phrase(ws)]
    gaps = [(ws[i + 1]["start"] - ws[i]["end"], i) for i in range(len(ws) - 1)]
    g, i = max(gaps)
    if g < SOFT_GAP:
        return [_mk_phrase(ws)]
    return _split_long(ws[:i + 1]) + _split_long(ws[i + 1:])


def _mk_phrase(ws: list[dict]) -> dict:
    return {"start": ws[0]["start"], "end": ws[-1]["end"],
            "speaker": ws[0]["speaker"],
            "text": " ".join(w["word"] for w in ws)}


def pack_one(name: str, duration: float, words: list[dict], gap: float) -> str:
    ph = phrases_of(words, gap)
    if duration > 0:  # ASR даёт концы слов за концом контейнера — такой
        for p in ph:  # таймкод не пройдёт валидацию EDL, прижимаем заранее
            p["start"] = min(p["start"], duration)
            p["end"] = min(p["end"], duration)
        ph = [p for p in ph if p["end"] > p["start"]]
    speech = sum(p["end"] - p["start"] for p in ph)
    L = [f"## {name}  (duration {duration:.1f}s, {len(ph)} phrases, "
         f"speech {speech:.1f}s)"]
    if not ph:
        L.append("  (речи не найдено)")
        return "\n".join(L)
    if ph[0]["start"] >= MARK_GAP:
        L.append(f"  ~~ lead-in {ph[0]['start']:.2f}s ~~")
    for i, p in enumerate(ph):
        L.append(f"  [{p['start']:06.2f}-{p['end']:06.2f}] "
                 f"S{p['speaker']} {p['text']}")
        nxt = ph[i + 1]["start"] if i + 1 < len(ph) else max(duration, p["end"])
        g = nxt - p["end"]
        if g >= MARK_GAP:
            tag = "tail" if i + 1 == len(ph) else "gap"
            L.append(f"  ~~ {tag} {g:.2f}s ~~")
    return "\n".join(L)


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("media", nargs="+", help="видео/аудио файлы")
    ap.add_argument("-o", "--edit-dir", required=True,
                    help="рабочая папка проекта (transcripts/ и takes_packed.md)")
    ap.add_argument("--lang", default="ru")
    ap.add_argument("--gap", type=float, default=PHRASE_GAP,
                    help="пауза, рвущая фразу (сек, деф. 0.5)")
    a = ap.parse_args()

    edit = pathlib.Path(a.edit_dir)
    edit.mkdir(parents=True, exist_ok=True)
    blocks, sources = [], {}
    for m in a.media:
        media = pathlib.Path(m)
        if not media.exists():
            sys.exit(f"нет файла: {media}")
        dur = probe_duration(media)
        cache = edit / "transcripts" / f"{media.stem}.json"
        fresh = not cache.exists()
        data = transcribe(media, cache, a.lang)
        words = words_of(data)
        blocks.append(pack_one(media.stem, dur, words, a.gap))
        sources[media.stem] = str(media.resolve()).replace("\\", "/")
        print(f"  {media.stem}: {len(words)} слов, {dur:.1f}s"
              f"  ({'транскрибирован' if fresh else 'из кеша'})")

    packed = edit / "takes_packed.md"
    head = ("# Packed transcript\n"
            "# фраза рвётся на паузе >= %.1fs или смене спикера;\n"
            "# ~~ gap ~~ >= %.1fs — кандидаты на склейку "
            "(рез внутри слова запрещён)\n\n" % (a.gap, MARK_GAP))
    src = "sources:\n" + "".join(f"  {k}: {v}\n" for k, v in sources.items())
    packed.write_text(head + src + "\n" + "\n\n".join(blocks) + "\n",
                      encoding="utf-8")
    size = packed.stat().st_size
    print(f"\n  {packed}  ({size/1024:.1f} КБ)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
