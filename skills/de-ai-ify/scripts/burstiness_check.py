#!/usr/bin/env python3
"""Measure how even a draft reads: sentence rhythm, concrete detail, stock figures.

A diagnostic for Russian and English drafts. It reports
  - burstiness: coefficient of variation of sentence length in words;
  - concrete markers per 100 words: numbers, names, brands;
  - invisible characters: zero-width, tag watermarks, bidi controls, soft hyphens;
  - dash overuse: 3+ dashes in a short Russian paragraph, 3+ em dashes in a
    short English text;
  - structural figures: negative parallelism, lead-ins, staged questions,
    engagement closers, bullets of one length.

It only measures and warns. It never rewrites: there is no --fix or --out mode,
no cleaned text is printed, no word is swapped for another and no dash is
turned into a comma. One dash in «Москва — столица России» is normal Russian
punctuation and is left alone.

It does not prove authorship: REVIEW says where to look, not that a model wrote
the text, and OK does not say a human did. Do not make the result a mandatory
PASS gate before publication. A text under 25 words gets INSUFFICIENT_TEXT
instead of a verdict.

Usage:
    python burstiness_check.py draft.txt [--lang auto|ru|en] [--json] [--strict]
    python burstiness_check.py - < draft.txt
Exit codes: 0 by default for any status (OK, REVIEW, INSUFFICIENT_TEXT);
with --strict 1 for REVIEW only; 2 when the input could not be read.

Fenced code, inline code, table rows and URLs are left out of the counts;
invisible characters are counted everywhere, code and URLs included.
Thresholds and the idea of the checks follow detect.py and humanize.py of
Jakeschincariol/instagram-agent-skill (MIT) and the passes of linkedin-humanizer;
none of their rewriting was taken. Invisible kinds come from artifact_scan.py.
"""
import argparse
import json
import os
import re
import statistics
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import artifact_scan  # noqa: E402  (same folder)

LANGS = ("auto", "ru", "en")

# Thresholds. Each number says where it comes from; "source" is the MIT repo
# Jakeschincariol/instagram-agent-skill, skills/ig-human.
MIN_WORDS = 25             # under this nothing is judged (source detect.py:76; its defect T3)
MIN_SENTENCES = 4          # burstiness needs four sentences (source detect.py:65)
CV_EVEN = 0.35             # variation under this reads even (source humanize.py:183)
CV_VARIED = 0.55           # variation from this reads varied (source detect.py:70, "want 0.55+")
CONCRETE_MIN_PER_100 = 1.0  # one specific number per 100 words (linkedin-humanizer, Pass 3)
RU_SHARE = 0.3             # Cyrillic share of letters that makes a text Russian (track contract)
RU_DASH_MIN = 3            # 3+ dashes on a short text (de-ai-ify SKILL.md, item 5)
RU_SHORT_PARAGRAPH = 80    # words; what "short paragraph" means for that rule (track contract)
EN_DASH_MIN = 3            # 3+ em dashes ... (linkedin-humanizer, forensic tier)
EN_SHORT_TEXT = 300        # ... in a post under 300 words (same rule)
STRUCTURAL_MIN = 2         # one figure is not evidence, a cluster is (SKILL.md, "Не переусердствуй")
BULLETS_MIN = 3            # uniform bullets: at least three items ... (source detect.py:140)
BULLETS_PSTDEV = 1.6       # ... whose word counts deviate by less than this (source detect.py:140)
BULLETS_MIN_MEAN = 2.0     # one-word items are an enumeration of names, not a figure
HARD_WRAP_MIN = 60         # a line this long with no end mark is a wrapped line, not a sentence

# A word: letters and digits; a hyphen or an apostrophe joins inside a word,
# a dot or a comma joins inside a number. A lone dash is not a word.
WORD_RE = re.compile(
    r"[$€£¥₽]?[^\W_]+(?:(?:[-‐‑'’]|(?<=\d)[.,](?=\d))[^\W_]+)*%?")
# Invisible joiners inside a word must not split it in two.
WORD_GLUE = re.compile("[\xad\u200c\u200d⁠\ufeff\U000E0000-\U000E007F]")
LETTER = re.compile(r"[^\W\d_]")
CYRILLIC = re.compile(r"[Ѐ-ӿ]")

URL = re.compile(r"https?://\S+|www\.\S+")
TABLE_ROW = re.compile(r"^\s*\|")
RULE_LINE = re.compile(r"^\s*([-*_])(?:\s*\1){2,}\s*$")
LIST_MARKER = re.compile(r"^\s*(?:[-*+•–—]|\d{1,3}[.)])\s+(?=\S)")
LEADING_MARKUP = re.compile(r"^\s*(?:#{1,6}\s+|>\s*)+")

# Sentence end: . ! ? … (a run of them, closing quotes allowed), then a space or the end.
TERMINATOR = re.compile(r"[.!?…]+[\"'»”’)\]]*(?=\s|$)")
# Abbreviations whose dot never ends a sentence: the next word belongs to them.
ABBR_INNER = re.compile(
    r"(?:^|[^\w.])(?:т\.\s?е|т\.\s?к|т\.\s?н|e\.\s?g|i\.\s?e|mr|mrs|ms|dr|prof|vs"
    r"|г|ул|д|стр|см|п|ст|напр|т)$", re.IGNORECASE)
# Abbreviations that may close a sentence: a break only before a capital letter.
ABBR_FINAL = re.compile(
    r"(?:^|[^\w.])(?:т\.\s?д|т\.\s?п|др|руб|коп|тыс|млн|млрд|гг|вв?|etc|inc|ltd|[ap]\.\s?m)$",
    re.IGNORECASE)
INITIAL = re.compile(r"(?:^|[^\w])[A-ZА-ЯЁ]$")   # «А. С. Пушкин», "J. K. Rowling", "U.S."


def words(text):
    """Tokens of the text: `из-за`, `state-of-the-art`, `$18,000`, `50%` are one word each."""
    return WORD_RE.findall(WORD_GLUE.sub("", text))


def detect_lang(text):
    """'ru' when Cyrillic makes up at least RU_SHARE of the letters, else 'en'."""
    letters = LETTER.findall(text)
    if not letters:
        return "en"
    cyrillic = sum(1 for ch in letters if CYRILLIC.match(ch))
    return "ru" if cyrillic / len(letters) >= RU_SHARE else "en"


def _first_letter(s):
    return next((ch for ch in s if ch.isalpha() or ch.isdigit()), "")


def _is_boundary(line, m):
    """Does the terminator match `m` end a sentence inside `line`?"""
    rest = line[m.end():].strip()
    if not rest:
        return True
    if m.start() and line[m.start() - 1] in "([":      # "(!)" and "(?)" are remarks
        return False
    run, before = m.group(0), line[:m.start()]
    nxt = _first_letter(rest)
    if "…" in run or run.startswith(".."):              # an ellipsis inside a phrase
        return not nxt.islower()
    if run[0] == ".":
        if ABBR_FINAL.search(before):
            return nxt.isupper()
        if ABBR_INNER.search(before) or INITIAL.search(before):
            return False
    return True


def _join_wrapped(lines):
    """Glue hard-wrapped lines: a long line with no end mark runs on into a lowercase line."""
    out = []
    for line in lines:
        line = line.strip()
        prev = out[-1] if out else ""
        if (prev and line and len(prev) >= HARD_WRAP_MIN and prev[-1] not in ".!?…:;"
                and not LIST_MARKER.match(line) and not LEADING_MARKUP.match(line)
                and _first_letter(line).islower()):
            out[-1] = prev + " " + line
        else:
            out.append(line)
    return out


def split_sentences(text):
    """Sentences of the text. A line break ends a sentence, a list item is its own sentence.

    Not cut: abbreviations (т.е., и т.д., г., ул., руб., тыс., млн., e.g., i.e., Mr., Dr.,
    vs.), decimals (3.5), an ellipsis inside a phrase, a hard-wrapped line.
    """
    out = []
    for line in _join_wrapped(text.replace("\r\n", "\n").replace("\r", "\n").split("\n")):
        line = LIST_MARKER.sub("", LEADING_MARKUP.sub("", line))
        start = 0
        for m in TERMINATOR.finditer(line):
            if _is_boundary(line, m):
                out.append(line[start:m.end()])
                start = m.end()
        out.append(line[start:])
    return [s.strip() for s in out if words(s)]


# --- analysis ---------------------------------------------------------------

FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
INLINE_CODE = re.compile(r"`[^`\n]+`")
PARAGRAPH_BREAK = re.compile(r"\n[ \t]*\n")
# A dash used as punctuation: an em or en dash with whitespace after it (« — », «— » at a line start).
# A hyphen inside a word («из-за») and a range («5–10») are not punctuation dashes.
RU_DASH = re.compile(r"(?:(?<=\s)|^)[—–](?=\s)", re.MULTILINE)
EM_DASH = "—"
BIDI = re.compile("[‪-‮⁦-⁩]")
SOFT_HYPHEN = "\xad"

DIGIT = re.compile(r"\d")
LATIN = re.compile(r"[A-Za-z]")
NAME_RU = re.compile(r"^[А-ЯЁ][а-яё]{2,}$")
NAME_EN = re.compile(r"^[A-Z][a-z]{2,}$")
ACRONYM_EN = re.compile(r"^[A-Z]{3,}$")

_A = "['’]"   # straight or typographic apostrophe
STRUCTURES = {
    "ru": [
        ("negative-parallelism", re.compile(
            r"\bне\s+просто\b[^.!?\n]{1,80}?,\s*а\b"
            r"|\bэто\s+не\b[^.!?\n]{1,60}?(?:,|[.!?]\s+)\s*это\b"
            r"|\b(?:дело|вопрос|суть|проблема|главное)\s+не\s+в\b[^.!?\n]{1,60}?,\s*а\s+в\b",
            re.IGNORECASE)),
        ("lead-in", re.compile(
            r"\bдавайте\s+(?:разбер[её]мся|поговорим|рассмотрим)\b|\bв\s+этой\s+статье\b"
            r"|\b(?:важно|стоит)\s+отметить\b|\bв\s+современном\s+мире\b|\bв\s+заключение\b"
            r"|\bподводя\s+итоги?\b", re.IGNORECASE)),
        ("question-hook", re.compile(
            r"(?:^|(?<=[.!?…]\s))(?:Результат|Итог|Вывод|Секрет|Почему|Зачем|Что\s+дальше|И\s+что)\?(?=\s|$)",
            re.MULTILINE)),
    ],
    "en": [
        ("negative-parallelism", re.compile(
            rf"\bit{_A}?s\s+not\s+just\b[^.!?\n]{{1,80}}?,\s*it{_A}?s\b"
            rf"|\bit{_A}?s\s+not\s+about\b[^.!?\n]{{1,80}}?,\s*it{_A}?s\s+about\b"
            rf"|\bthe\s+question\s+isn{_A}?t\b"
            rf"|\bthis\s+isn{_A}?t\b[^.!?\n]{{1,60}}?[.!?]\s+this\s+is\b"
            r"|\bnot\s+\w+(?:\s+\w+){0,3},\s+but\s+\w+", re.IGNORECASE)),
        ("lead-in", re.compile(
            rf"\bin\s+today{_A}?s\s+(?:fast-paced|rapidly\s+evolving|digital)\b|\bat\s+the\s+end\s+of\s+the\s+day\b"
            rf"|\blet{_A}?s\s+dive\s+in\b|\bhere{_A}?s\s+the\s+thing\b|\bin\s+the\s+age\s+of\s+ai\b",
            re.IGNORECASE)),
        ("engagement-closer", re.compile(
            r"\bwhat\s+do\s+you\s+think\?|\btag\s+someone\s+who\b|\bdrop\s+a\s+comment\b"
            r"|\blet\s+me\s+know\s+in\s+the\s+comments\b", re.IGNORECASE)),
        ("knowledge-cutoff", re.compile(
            r"\bas\s+of\s+my\s+(?:last\s+update|knowledge\s+cutoff)\b", re.IGNORECASE)),
    ],
}
HINTS = {
    "negative-parallelism": "противопоставление через отрицание: проверь по месту, не прямое ли утверждение имелось в виду",
    "lead-in": "подводка вместо мысли: проверь, несёт ли фраза что-то кроме разгона",
    "question-hook": "вопрос-крючок с ответом сразу следом: проверь, нужен ли он здесь",
    "engagement-closer": "дежурный призыв к комментариям в конце: оставить, только если он заработан текстом",
    "knowledge-cutoff": "оговорка про дату знаний модели: в тексте автора её быть не должно",
    "uniform-bullets": "пункты списка почти одной длины: проверь, не ровный ли это ряд ради ряда",
}


def _prose(text):
    """Text for counting: fenced and inline code, table rows, rules and URLs blanked out."""
    out, fence = [], None
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        m = FENCE.match(line)
        if fence:
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence):
                fence = None
            out.append("")
            continue
        if m:
            fence = m.group(1)
            out.append("")
            continue
        if TABLE_ROW.match(line) or RULE_LINE.match(line):
            out.append("")
            continue
        out.append(URL.sub(" ", INLINE_CODE.sub(" ", line)))
    return "\n".join(out)


def _paragraphs(prose):
    return [p for p in PARAGRAPH_BREAK.split(prose) if words(p)]


def _invisible(text):
    """Invisible characters everywhere (code and URLs included), counted like artifact_scan.py."""
    kinds = Counter()
    for _, kind, count in artifact_scan.scan_text(text):
        kinds[kind] += count
    bidi = len(BIDI.findall(text))
    if bidi:
        kinds["bidi-control"] += bidi
    soft = text.count(SOFT_HYPHEN)
    if soft:
        kinds["soft-hyphen"] += soft
    return {"total": sum(kinds.values()), "kinds": dict(sorted(kinds.items()))}


def _concrete(sentences, lang):
    """Numbers, names in mid-sentence, Latin brands inside a Russian text."""
    hits = 0
    for sentence in sentences:
        for i, token in enumerate(words(sentence)):
            if DIGIT.search(token):
                hits += 1
            elif lang == "ru" and LATIN.search(token) and len(token) >= 2:
                hits += 1                          # Claude, ChatGPT, GPT, n8n in a Russian text
            elif i and (NAME_RU.match(token) or NAME_EN.match(token) or ACRONYM_EN.match(token)):
                hits += 1                          # the first word of a sentence is not a name
    return hits


def _uniform_bullets(prose):
    """Blocks of 3+ consecutive list items whose word counts barely differ."""
    blocks, current = [], []
    for line in prose.split("\n"):
        if LIST_MARKER.match(line):
            current.append(len(words(LIST_MARKER.sub("", line))))
        else:
            if current:
                blocks.append(current)
            current = []
    if current:
        blocks.append(current)
    return sum(1 for b in blocks if len(b) >= BULLETS_MIN and statistics.mean(b) >= BULLETS_MIN_MEAN
               and statistics.pstdev(b) < BULLETS_PSTDEV)


def _dash_overuse(prose, lang, total_words):
    found = []
    if lang == "ru":
        for n, paragraph in enumerate(_paragraphs(prose), 1):
            count, size = len(RU_DASH.findall(paragraph)), len(words(paragraph))
            if count >= RU_DASH_MIN and size <= RU_SHORT_PARAGRAPH:
                found.append({"paragraph": n, "dashes": count, "words": size})
    else:
        count = prose.count(EM_DASH)
        if count >= EN_DASH_MIN and total_words < EN_SHORT_TEXT:
            found.append({"paragraph": 0, "dashes": count, "words": total_words})   # 0 = the whole text
    return found


def analyse(text, lang="auto"):
    """Measure the text. Returns a dict; the text itself is never changed or returned."""
    if lang not in LANGS:
        raise ValueError(f"lang must be one of {LANGS}, got {lang!r}")
    prose = _prose(text)
    lang = detect_lang(prose) if lang == "auto" else lang
    total = len(words(prose))
    sentences = split_sentences(prose)
    result = {
        "status": "OK", "lang": lang, "words": total, "sentences": len(sentences),
        "burstiness_cv": None, "burstiness_band": None,
        "concrete_markers": None, "concrete_per_100": None,
        "invisible": _invisible(text), "dash_overuse": [], "structural": [],
        "warnings": [], "text_modified": False,
    }
    warnings = result["warnings"]
    inv = result["invisible"]
    if inv["total"]:
        kinds = ", ".join(f"{k} ×{v}" for k, v in inv["kinds"].items())
        warnings.append(f"невидимые символы: {inv['total']} ({kinds}); выясни, откуда пришёл текст")

    if total < MIN_WORDS:
        result["status"] = "INSUFFICIENT_TEXT"
        warnings.insert(0, f"слов {total}, меньше {MIN_WORDS}: ритм и конкретику по такому объёму не меряем")
        return result

    lengths = [len(words(s)) for s in sentences]
    if len(lengths) >= MIN_SENTENCES and statistics.mean(lengths):
        cv = statistics.pstdev(lengths) / statistics.mean(lengths)
        result["burstiness_cv"] = round(cv, 3)
        result["burstiness_band"] = ("even" if cv < CV_EVEN else "varied" if cv >= CV_VARIED else "moderate")
        if cv < CV_EVEN:
            warnings.append(f"длина предложений почти одинаковая (CV {cv:.2f} < {CV_EVEN}): ритм метронома")

    markers = _concrete(sentences, lang)
    per100 = round(markers * 100 / total, 2)
    result["concrete_markers"], result["concrete_per_100"] = markers, per100
    if per100 < CONCRETE_MIN_PER_100:
        warnings.append(f"конкретики {per100} на 100 слов (ориентир от {CONCRETE_MIN_PER_100}): "
                        "числа, имена, даты, если они есть у автора; не выдумывать")

    result["dash_overuse"] = _dash_overuse(prose, lang, total)
    for d in result["dash_overuse"]:
        where = "во всём тексте" if d["paragraph"] == 0 else f"в абзаце {d['paragraph']}"
        warnings.append(f"{where} {d['dashes']} тире на {d['words']} слов: частота выдаёт шаблон; "
                        "какие оставить, решает редактор, автозамены нет")

    structural = []
    for sid, rx in STRUCTURES.get(lang, []):
        count = len(rx.findall(prose))
        if count:
            structural.append({"id": sid, "count": count, "hint": HINTS[sid]})
    bullets = _uniform_bullets(prose)
    if bullets:
        structural.append({"id": "uniform-bullets", "count": bullets, "hint": HINTS["uniform-bullets"]})
    result["structural"] = structural
    figures = sum(s["count"] for s in structural)
    if figures >= STRUCTURAL_MIN:
        warnings.append(f"структурных штампов {figures}: читать кластером, переписывать вручную")

    review = (result["burstiness_band"] == "even" or per100 < CONCRETE_MIN_PER_100 or inv["total"] > 0
              or bool(result["dash_overuse"]) or figures >= STRUCTURAL_MIN)
    result["status"] = "REVIEW" if review else "OK"
    return result


# --- output -----------------------------------------------------------------

def render(a, name="<stdin>", out=None):
    out = out or sys.stdout          # resolved per call: redirect_stdout and tests must see it
    head =f"BURSTINESS CHECK · {name} · {a['lang']} · слов {a['words']} · предложений {a['sentences']}"
    print(head, file=out)
    print("=" * min(max(len(head), 60), 100), file=out)
    print(f"  статус        {a['status']}", file=out)
    if a["burstiness_cv"] is not None:
        print(f"  ритм (CV)     {a['burstiness_cv']:.2f}  {a['burstiness_band']}", file=out)
    else:
        print("  ритм (CV)     не меряется (мало предложений или текста)", file=out)
    if a["concrete_per_100"] is not None:
        print(f"  конкретика    {a['concrete_markers']} ({a['concrete_per_100']} на 100 слов)", file=out)
    print(f"  невидимые     {a['invisible']['total']}", file=out)
    print(f"  тире          {len(a['dash_overuse'])} абзац(ев) с передозом", file=out)
    for s in a["structural"]:
        print(f"  штамп         {s['id']} ×{s['count']}: {s['hint']}", file=out)
    if a["warnings"]:
        print("предупреждения:", file=out)
        for w in a["warnings"]:
            print(f"  - {w}", file=out)
    print("Текст не изменён: скрипт только измеряет и не переписывает.", file=out)


def _read(path):
    data = sys.stdin.buffer.read() if path == "-" else open(path, "rb").read()
    return data.decode("utf-8-sig")


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="burstiness_check.py",
        description="Диагностика черновика RU/EN: вариативность длины предложений (CV), конкретика на "
                    "100 слов, невидимые символы, передоз тире, структурные штампы. Только измеряет: "
                    "текст не меняется, замен не предлагается. Меньше 25 слов -> INSUFFICIENT_TEXT.",
        epilog="Коды выхода: 0 при любом статусе; с --strict 1 при REVIEW; 2 если вход не прочитан.")
    ap.add_argument("input", help="файл с текстом или - для stdin")
    ap.add_argument("--lang", choices=LANGS, default="auto", help="язык текста (по умолчанию auto)")
    ap.add_argument("--json", action="store_true", help="машинный вывод: один JSON-объект")
    ap.add_argument("--strict", action="store_true", help="код 1 при статусе REVIEW")
    a = ap.parse_args(argv)

    name = "<stdin>" if a.input == "-" else os.path.basename(a.input)
    if a.input != "-" and os.path.isdir(a.input):
        print(f"{name}: это папка, передай файл", file=sys.stderr)
        return 2
    try:
        text = _read(a.input)
    except (OSError, UnicodeDecodeError) as exc:
        hint = " (файл не в UTF-8?)" if isinstance(exc, UnicodeDecodeError) else ""
        print(f"{name}: не прочитан, {type(exc).__name__}{hint}", file=sys.stderr)
        return 2

    result = analyse(text, lang=a.lang)
    if a.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        render(result, name)
    return 1 if (a.strict and result["status"] == "REVIEW") else 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
