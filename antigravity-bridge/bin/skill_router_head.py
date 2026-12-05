#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
skill_router_head.py — Local Fast Skill & Memory Decision Head for Antigravity (router v7.5, memory recall v5.4).

v7.0: live Gemini Decision 1 Choice + per-skill Noul multi-label Stage 3 (offline-safe).
Bounded ONNX threads and disabled memory arenas/patterns reduce Windows Commit Charge.
Bilingual tech stems and trailing /goal /teamwork /boost /swarm preserve owner intent.

v6.4 (2026-11-10): forwarded/pasted post = TOPIC of the owner's command (owner tail -> instruction, post -> topic,
author negations ignored); co-occurrence rules (skill build/update in any word order, subscription pool vs
headless OAuth, Claude pool vs TG carousel); multi-intent Stage 2 (whole message + every clause in one batched
FRIDA forward); OOB/topic preservation after Stage 2; Stage-2 FRIDA auto-heal with a 120 s cross-process cooldown;
exclusive daemon bind; async catalog rebuild; ONNX prototype/index alignment guard; Fable 5.2 delegation hints.

The loopback router combines the following signals.

1. Contour 0 — Conversational `Noul` Gate:
   Filters out pure continuation/acknowledgment turns ("продолжай", "перезагружался", "ок", "давай")
   in < 0.1 ms so unrelated skills/memories are never injected on meta-turns.
2. Contour 1 — Deterministic Hot Triggers + Short-Token IDF Stemmer + bilingual synonym clusters
   + Explicit Negative Disambiguation Arithmetic (`НЕ X -> Y` parsed from the skill catalog).
3. Contour 2 — Multi-Prototype 384d Quantized ONNX Decision Head (`model_quantized.onnx`):
   Pre-computes 3 positive prototypes per skill (description, trigger phrases, when-to-use) + negative
   condition vectors (`skills_router_vectors.npz`). Computes calibrated `Choice` probabilities and
   `Noul` confidence (`needs_skill_prob`).
4. Contour 3 — Default System One Second-Opinion Reranker (offline-safe): Google `gemini-decision-1` (jev_client route
   `gemini`, GOOGLE_API_KEY) with fallback to `jev-1.14` (TypeSafe) inside a shared 2.2 s provider budget.
5. Warm Micro-Daemon (`127.0.0.1:8215`):
   Keeps ONNX session, tokenizer, `skills_router_vectors.npz`, and `notes_vectors.npz` warm in RAM (~60 MB)
   so `pre-invocation-router-hook.py` (running under `python -S -B`) gets full hybrid ONNX skill routing +
   5-layer vector/lexical memory recall in ~12 ms via stdlib `urllib.request`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

CODEX_AUDIT_MODEL = os.environ.get("AGY_CODEX_MODEL") or "gpt-6.2-astra"
CODEX_FAST_MODEL = "gpt-6.2-sol"

HOME = Path.home()
CLAUDE_DIR = HOME / ".claude"
CLAUDE_SKILLS_DIR = CLAUDE_DIR / "skills"
AGY_BRIDGE_DIR = HOME / ".gemini" / "antigravity-bridge"
ONNX_DIR = Path(os.environ.get("AGY_MODELS_DIR") or AGY_BRIDGE_DIR / "models") / "onnx"
if not ONNX_DIR.is_dir() and (CLAUDE_DIR / "memory-graph" / "onnx").is_dir():
    ONNX_DIR = CLAUDE_DIR / "memory-graph" / "onnx"
AGY_SKILLS_DIR = Path(os.environ.get("AGY_SKILLS_DIR") or HOME / ".gemini" / "config" / "skills")
BRIDGE_SKILLS_DIR = AGY_BRIDGE_DIR / "skills"
TMP_DIR = AGY_BRIDGE_DIR / "tmp"

ROUTER_INDEX_JSON = TMP_DIR / "skills_router_index.json"
ROUTER_VECS_NPZ = TMP_DIR / "skills_router_vectors.npz"
NOTES_INDEX_JSON = CLAUDE_DIR / "memory-graph" / "notes_index.json"
NOTES_VECS_NPZ = CLAUDE_DIR / "memory-graph" / "notes_vectors.npz"
NOTES_VECS_META = CLAUDE_DIR / "memory-graph" / "notes_vectors.json"

UNIFIED_MEM_DIR = AGY_BRIDGE_DIR / "memory-index"
UNIFIED_VECS_NPZ = UNIFIED_MEM_DIR / "unified_notes_vectors.npz"
UNIFIED_INDEX_JSON = UNIFIED_MEM_DIR / "unified_notes_index.json"
UNIFIED_GRAPH_DB = UNIFIED_MEM_DIR / "unified_graph.db"
_STATE_CHATS_DB = Path(os.environ.get("AGY_STATE_DIR") or str(Path.home() / ".gemini" / "antigravity-bridge" / "state")) / "agy_chats.db"
AGY_CHATS_DB = Path(os.environ.get("AGY_CHATS_DB") or (
    _STATE_CHATS_DB if _STATE_CHATS_DB.is_file() else UNIFIED_MEM_DIR / "agy_chats.db"
))
LEARNED_PROTOS_JSONL = UNIFIED_MEM_DIR / "learned_skill_prototypes.jsonl"
# v5.0: only verified promotions may enter learned_skill_prototypes.jsonl (raw post_tool_use -> pending queue)
# v6.6: `dream_promoter` = bin/promote_pending_prototypes.py (cluster medoid backed by >= 2 conversations)
VERIFIED_PROTO_SOURCES = {"dream", "dream_promoter", "transcript_forensics", "forensics", "manual", "verified", "owner"}

DAEMON_HOST = "127.0.0.1"
DAEMON_PORT = int(os.environ.get("AGY_ROUTER_PORT", "8215"))
DAEMON_URL = f"http://{DAEMON_HOST}:{DAEMON_PORT}"

FM_RE = re.compile(r"\A---\s*\r?\n(.*?)\r?\n---\s*\r?\n?(.*)\Z", re.S)
WHEN_RE = re.compile(
    r"^##\s*(?:Когда[ \t]+\w+|When\s+to\s+(?:use(?:\s+this\s+skill)?|activate)|Триггеры|Triggers|Назначение|Purpose)\b[^\n]*\n+(.*?)(?=\n## |\Z)",
    re.S | re.M | re.I,
)
TRIGGER_QUOTES_RE = re.compile(r"[«\"]([^»\"\n]{2,70})[»\"]")
# Match explicit uppercase `НЕ ...` disambiguation blocks (single or semicolon-chained `НЕ: A→x; B→y`)
NEG_BLOCK_RE = re.compile(
    r"(?:(?<=^)|(?<=[\.\;\!\?\n]\s)|(?<=\s))НЕ\s*:?\s+([^\n\.]+?)(?=\.\s|\.$|\n|$)"
)
NEG_CLAUSE_RE = re.compile(
    r"([^;\n→]+?)\s*(?:→|->)\s*`?([a-z0-9][a-z0-9_-]{1,45})`?",
    re.I,
)
NEG_RULE_RE = re.compile(
    r"(?<![А-Яа-яЁёA-Za-z])НЕ\s*:?\s+([^.;\n→]+?)\s*(?:→|->)\s*`?([a-z0-9][a-z0-9_-]{1,45})`?"
)
POS_DESC_NEG_TAIL_RE = re.compile(
    r"(?:(?<=[\.\;\!\?])|\s)\s*НЕ(?:\s*:|\s+(?:[^\n\.]*(?:→|->)|(?:правка|маркетинг|обычная|для|вместо|используй)\b)).*$"
)
SKILL_SLUG_RE = re.compile(r"`([a-z0-9][a-z0-9_-]{1,45})`")
WORD_RE = re.compile(r"[a-zа-я0-9][a-zа-я0-9_-]{1,}", re.I)

# Short 2-3 char domain tokens that MUST be preserved (never dropped by tokenizer!)
KEEP_SHORT_TOKENS = {
    "кп", "срм", "crm", "тг", "tg", "ии", "ai", "бд", "db", "вк", "vk",
    "рф", "ru", "бр", "br", "мр", "mr", "hh", "хх", "pr", "пр", "hr",
    "ui", "ux", "seo", "сео", "geo", "гео", "aeo", "cro", "ads", "b2b",
    "b2c", "pms", "lms", "mcp", "api", "cli", "sdk", "pdf", "пдф", "ppt",
    "doc", "xls", "csv", "pdf", "ppt", "sql", "api", "cli",
    "llm", "rag", "раг", "ssh", "dns", "ip", "tts", "stt", "srt", "vhs",
    "lut", "лут", "cfr", "dtw", "sfx", "3d", "3д", "cad", "кад", "dxf",
    "svg", "png", "jpg", "mp4", "mp3", "wav", "eml", "rss", "utm", "okr",
    "kpi", "prd", "sow", "nda", "cpo", "ceo", "cto", "icp", "ltv", "cac",
    "roi", "ctr", "cpc", "cpm", "cpa", "cpl", "rev", "gmv", "arr", "mrr",
    "jev", "d1", "veo", "gpt", "glm", "bot", "бот", "чат", "дом", "ha",
    "рбк", "rbc", "vc", "вс", "max", "смс",
    "sms", "im", "c1", "lcp", "cwv", "dom", "css", "jsx", "tsx", "sql",
    # v5.0: negation markers are preserved by the tokenizer (scoped negation parser), never scored lexically
    "не", "ни", "без", "кроме", "not", "no", "without", "dont", "don't",
}

STOP_WORDS = {
    "короче", "просто", "нужно", "надо", "можно", "сделай", "сделать", "давай",
    "когда", "чтобы", "такой", "такая", "такие", "вообще", "сейчас", "потом",
    "будет", "было", "есть", "очень", "также", "через", "после", "перед",
    "между", "потому", "например", "отлично", "хорошо", "поехали", "супер",
    "спасибо", "понял", "согласен", "продолжай", "работаем", "ладно", "тогда",
    "сначала", "посмотри", "давайте", "можешь", "нужна", "нужен", "нужны",
    "какой", "какая", "какие", "котор", "которые", "который", "которая",
    "этого", "этому", "этим", "этих", "всего", "вместе", "сразу", "только",
    "привет", "здравствуй", "пожалуйста", "скажи", "подскажи", "помоги",
    "хочу", "будем", "делать", "делаем", "сделаем", "сделали", "сделал", "сделала",
    "описать", "опиши", "коллеги", "коллеге", "коллега", "инфу", "инфа", "информация",
    "настройки", "настроить", "настрой", "настройка", "теперь", "может", "могут",
    "почему", "зачем", "куда",
    "откуда", "здесь", "тут", "там", "меня", "мне", "мой", "моя", "мои", "моем", "моего",
    "тебя", "тебе", "твой", "твоя", "наш", "наша", "наши", "этот", "эта", "эти",
    "это", "как", "что", "для", "или", "при", "под", "над", "без", "про", "все",
    "всё", "еще", "ещё", "уже", "вот", "так", "тут", "там", "где", "кто", "чем",
    "чего", "кому", "кем", "них", "ним", "ней", "него", "нее", "неё", "них", "ему", "его",
    # v5.0: intensifiers / filler that caused prefix false-positives (`максимально` -> max-messenger)
    "максимум", "максимально", "максимальный", "максимальная", "максимальное", "максимальные", "максимальной",
    "минимум", "минимально", "полностью", "целиком", "причем", "причём", "тоже", "кстати", "заодно", "вообще-то",
    "прям", "прямо", "реально", "кажется", "похоже", "видимо", "ладно", "типа",
    # v6.1: conditional/filler words that must never form standalone sub-clauses or match `runbook` ("если")
    "если", "общем", "целом", "даже", "будто", "мог", "могла", "могли", "поможет", "помочь",
    "более", "менее", "разок", "другой", "затем", "или", "и", "а", "но", "в", "на", "по",
    "с", "со", "к", "ко", "о", "об", "от", "до", "из", "за", "у", "же", "ли", "бы", "то", "нибудь", "кое",
}

# Pure conversational / continuation words (if a short message consists ONLY of these, Noul gate = False)
CONVERSATIONAL_ONLY_WORDS = STOP_WORDS | {
    "да", "нет", "ок", "окей", "ага", "угу", "продолжай", "продолжим", "дальше",
    "перезагружался", "перезагрузился", "перезапустил", "вернулся", "тут", "готово",
    "жду", "ждем", "супер", "класс", "огонь", "красава", "молодец", "верно",
    "точно", "правильно", "понятно", "ясно", "делай", "запускай", "жми", "го",
    "go", "ok", "okay", "yes", "no", "continue", "done", "great", "thanks",
    "делаем", "погнали", "валяй", "принято", "годится", "норм", "пойдет", "пойдёт", "отлично", "хорошо",
    "давай", "давайте", "запускаем", "продолжаем", "согласен", "согласна", "понял", "поняла", "ты", "закончил", "закончила", "закончили", "завершил", "завершено",
    "оставляем", "оставляй", "оставим", "вошел", "вошёл", "вошла", "зашел", "зашёл", "принял", "приняла", "берем", "берём", "подходит", "утверждаю", "я",
}

# Domain synonym clusters for query expansion (Russian + English + slang + abbreviations)
_TECH_STEM_CLUSTERS = [
    ["роутер", "роутинг", "router", "routing"],
    ["десижн", "decision", "jev"],
    ["компакт", "компактил", "compact", "compaction", "checkpoint", "сжат"],
    ["конфиг", "config", "harness"],
    ["скилл", "скил", "skill", "навык"],
    ["памят", "память", "memory"],
    ["вектор", "векторил", "vector", "onnx"],
    ["граф", "graph"],
    ["залипал", "зависал", "freeze", "timeout"],
]
CURATED_TRIGGERS = {
    'ultracode': ['parallel code review', 'параллельное ревью', 'аудит кода роем'],
    'graph-memory': ['knowledge graph', 'граф памяти', 'связи заметок'],
    'jev': ['decision model', 'модель решений', 'классификатор решений'],
    'config-health': ['configuration audit', 'аудит конфигурации', 'проверка конфигурации'],
    'skill-creator': ['create a skill', 'создай навык', 'новый скилл'],
    'harness-creator': ['build a harness', 'создай харнесс', 'каркас ассистента'],
    'multi-model-gateway': ['model gateway', 'шлюз моделей', 'маршрутизация моделей'],
    'docx': ['word document', 'документ word', 'отчет в docx'],
    'xlsx': ['excel workbook', 'таблица excel', 'сводная таблица'],
    'pptx': ['powerpoint deck', 'файл powerpoint', 'презентация pptx'],
    'pdf': ['extract pdf', 'страницы pdf', 'извлеки текст из pdf'],
    'slides': ['slide outline', 'структура презентации', 'план слайдов'],
    'meeting-analyzer': ['meeting transcript', 'протокол встречи', 'стенограмма встречи'],
    'promise-tracker': ['track commitments', 'проверь обещания', 'сроки обещаний'],
    'draft-outreach': ['cold email', 'холодное письмо', 'письмо потенциальному клиенту'],
    'de-ai-ify': ['humanize this draft', 'убери ии-штампы', 'убери канцелярит'],
    'brainstorming': ['brainstorm ideas', 'мозговой штурм', 'предложи идеи'],
    'feature-spec': ['feature specification', 'спецификация функции', 'требования к функции'],
    'stakeholder-comms': ['stakeholder update', 'отчет для руководства', 'статус для руководства'],
    'playwright-automation': ['browser automation', 'автоматизация браузера', 'тест в playwright'],
    'video-editor': ['edit the video', 'смонтируй видео', 'нарежь ролик'],
    'watch-video': ['analyze the video', 'посмотри видео', 'разбери видеозапись'],
}

SYNONYM_CLUSTERS = [*_TECH_STEM_CLUSTERS, *([name, *words] for name, words in CURATED_TRIGGERS.items())]
HOT_TRIGGERS = [
    ([name, *words], name, f"Прочитай {name}/SKILL.md.")
    for name, words in CURATED_TRIGGERS.items()
]
_HOT_CONTEXT_ONLY_START = len(HOT_TRIGGERS)


def _norm(text: str) -> str:
    return (text or "").lower().replace("ё", "е")


def _stem(word: str) -> str:
    if len(word) <= 4:
        return word
    return word[: max(4, len(word) - 2)]


_WB_LEFT = r"(?<![а-яёa-z0-9_-])"
_WB_LEFT_ASCII = r"(?<![а-яёa-z0-9_])"  # ASCII tokens >= 3 chars may follow a hyphen ("awesome-jev")
_WB_RIGHT = r"(?![а-яёa-z0-9_])"
# Short Cyrillic abbreviations that never inflect -> exact right word boundary
_ABBREV_EXACT_RU = {
    "кп", "тг", "бд", "вк", "ип", "миро", "рф", "ии", "пр", "хх", "бр", "мр", "вс", "срм", "пдф", "гео",
    "сео", "смс", "лут", "раг", "кад", "3д",
}
_RU_INFLECT_TAIL = r"(?:ом|ой|ей|ам|ям|ах|ях|ов|ев|ою|ею|ые|ых|ым|ую|ая|ое|ий|ый|ие|ии|ия|[аеёиоуыьюяй])?"


@__import__("functools").lru_cache(maxsize=16384)
def _prefix_matcher(p: str) -> tuple[str, Any]:
    esc = re.escape(p)
    if p == "макс":
        # MAX messenger: standalone word / prepositional case only — NEVER "максимум/максимально/Максим".
        return "re", re.compile(_WB_LEFT + r"макс(?:е|у|а|ом)?" + _WB_RIGHT)
    if re.fullmatch(r"[a-z0-9_.+-]+", p):
        if len(p) <= 5:
            plural = "s?" if len(p) >= 4 else ""
            left = _WB_LEFT_ASCII if len(p) >= 3 else _WB_LEFT
            return "re", re.compile(left + esc + plural + _WB_RIGHT)
        return "re", re.compile(_WB_LEFT_ASCII + esc)
    has_cyr = re.search(r"[а-яё]", p) is not None
    if has_cyr and len(p) <= 4 and " " not in p:
        if p in _ABBREV_EXACT_RU:
            return "re", re.compile(_WB_LEFT + esc + _WB_RIGHT)
        return "re", re.compile(_WB_LEFT + esc + _RU_INFLECT_TAIL + _WB_RIGHT)
    if has_cyr:
        return "tail", re.compile(_WB_LEFT + esc + r"([а-яёa-z0-9_]*)")
    return "re", re.compile(_WB_LEFT + esc)


@__import__("functools").lru_cache(maxsize=16384)
def _open_tail_matcher(p: str) -> Any:
    return re.compile(_WB_LEFT + re.escape(p) + r"([а-яёa-z0-9_]*)")


def _has_word_prefix(text: str, prefix: str, open_tail: bool = False) -> bool:
    """Word-prefix match with v5.0 boundaries.

    - left boundary always (no match inside a word);
    - ASCII prefixes <= 5 chars (`max`, `pr`, `vc`, `ha`, `hh`, `did`, `manus`, `miro`) need a FULL word boundary
      (plural `s` allowed for len >= 4);
    - `макс` never matches `максим*` (only `макс`, `в максе`, `через макс`, `мессенджер макс`);
    - Cyrillic <= 4 chars: exact right boundary for abbreviations (`кп`, `тг`, `бд`, `вк`, `ип`, `миро`), otherwise
      at most a 1-2 char case ending;
    - longer Cyrillic stems (and truncated query stems with `open_tail=True`): word tail must be <= 6 chars.
    """
    if not prefix or prefix not in text:
        return False
    if open_tail and prefix != "макс":
        rx = _open_tail_matcher(prefix)
        return any(len(m.group(1)) <= 6 for m in rx.finditer(text))
    kind, rx = _prefix_matcher(prefix)
    if kind == "re":
        return rx.search(text) is not None
    return any(len(m.group(1)) <= 6 for m in rx.finditer(text))


_S0_QUOTE_TOKEN_RE = re.compile(r"@\[Quote\]\s*", re.I)


def tokenize_query(query: str, max_tokens: int | None = 18) -> list[str]:
    """Tokenize query while preserving 2-3 char domain abbreviations (`кп`, `срм`, `crm`, `тг`, etc.)."""
    q_low = _norm(_S0_QUOTE_TOKEN_RE.sub("", query or ""))
    raw = WORD_RE.findall(q_low)
    expanded: list[str] = []
    for t in raw:
        expanded.append(t)
        if "_" in t:
            for sub in t.split("_"):
                if sub:
                    expanded.append(sub)
    out: list[str] = []
    for t in expanded:
        if t.isdigit():
            continue
        if t in KEEP_SHORT_TOKENS:
            out.append(t)
        elif len(t) >= 3 and t not in STOP_WORDS:
            out.append(t)
    return list(dict.fromkeys(out))[:max_tokens]


def is_conversational_only(query: str) -> bool:
    """Noul Gate: True if the user message is a short continuation/ack turn with zero domain intent."""
    q_low = _norm(_S0_QUOTE_TOKEN_RE.sub("", query or "")).strip()
    if not q_low or len(q_low) < 2:
        return True
    words = WORD_RE.findall(q_low)
    if not words:
        return True
    if len(words) <= 6 and all(w in CONVERSATIONAL_ONLY_WORDS for w in words):
        return True
    return False


def expand_synonyms(tokens: list[str], raw_query: str) -> tuple[list[str], list[str]]:
    """Return (base_stems, expanded_synonym_stems) using the 85 domain clusters."""
    q_low = _norm(raw_query)
    base_stems = list(dict.fromkeys(_stem(t) for t in tokens))
    syn_terms: list[str] = []
    for cluster in SYNONYM_CLUSTERS:
        matched = False
        for phrase in cluster:
            p_norm = _norm(phrase)
            if " " in p_norm:
                if p_norm in q_low:
                    matched = True
                    break
            else:
                st = _stem(p_norm)
                if p_norm in tokens or st in base_stems or _has_word_prefix(q_low, p_norm):
                    matched = True
                    break
        if matched:
            for phrase in cluster:
                for w in WORD_RE.findall(_norm(phrase)):
                    if len(w) >= 2 and w not in STOP_WORDS:
                        syn_terms.append(_stem(w))
    syn_stems = [s for s in dict.fromkeys(syn_terms) if s not in base_stems]
    return base_stems, syn_stems[:24]


def _parse_routing_tables() -> tuple[list[str], dict[str, list[str]]]:
    """Parse routing.md, routing-ext.md, and claude-bridge/rules/AGENTS.md.
    Returns (all_rows, skill_to_triggers_map).
    """
    rows: list[str] = []
    skill_trigs: dict[str, list[str]] = {}
    files = [
        CLAUDE_DIR / "rules" / "routing.md",
        CLAUDE_DIR / "config" / "routing-ext.md",
        HOME / ".gemini" / "config" / "plugins" / "claude-bridge" / "rules" / "AGENTS.md",
    ]
    seen_rows: set[str] = set()
    for rfile in files:
        if not rfile.is_file():
            continue
        try:
            for line in rfile.read_text(encoding="utf-8", errors="ignore").splitlines():
                s = line.strip()
                if not s.startswith("|") or s.startswith("|---") or "Категория" in s:
                    continue
                parts = [p.strip() for p in s.split("|")]
                if len(parts) < 4:
                    continue
                if s not in seen_rows:
                    seen_rows.add(s)
                    rows.append(s)
                cat_col = parts[1]
                trig_col = parts[2]
                target_col = parts[3]
                quoted = TRIGGER_QUOTES_RE.findall(trig_col) + TRIGGER_QUOTES_RE.findall(cat_col)
                # Exclude negative redirect targets (`НЕ X -> other-skill` / `НЕ other-skill`) from inheriting positive row triggers
                pos_target_col = re.sub(r"(?:^|[\s\.\;\(])(?:НЕ|NOT)\b[^|]*", "", target_col)
                raw_slugs = SKILL_SLUG_RE.findall(cat_col + " " + pos_target_col)
                valid_slugs = []
                for s_raw in raw_slugs:
                    sc_ = s_raw.strip().lower()
                    if "/" not in sc_ and "." not in sc_ and " " not in sc_ and sc_ not in valid_slugs:
                        valid_slugs.append(sc_)
                # Multi-skill rows (>= 2 skills) must NOT cross-contaminate triggers across sibling skills
                is_omnibus = len(valid_slugs) >= 2
                _generic_slug_words = {
                    "video", "post", "pdf", "api", "cli", "bot", "mcp", "pro",
                    "text", "data", "code", "design", "slide", "slides", "agent",
                    "tool", "tools", "file", "web", "app", "doc", "docs", "new",
                }
                for slug_clean in valid_slugs:
                    bucket = skill_trigs.setdefault(slug_clean, [])
                    slug_parts = [
                        sp for sp in slug_clean.split("-")
                        if len(sp) >= 3 and sp not in _generic_slug_words
                    ]
                    for q in quoted:
                        qn = q.strip()
                        if not qn or qn in bucket:
                            continue
                        if is_omnibus:
                            ql_ = qn.lower()
                            if not slug_parts or not any(sp in ql_ for sp in slug_parts):
                                continue
                        bucket.append(qn)
        except Exception:
            pass
    return rows, skill_trigs


# ---------------------------------------------------------------------------
# Subscription Model Recommendation & Live Pool Availability Engine
# ---------------------------------------------------------------------------

_POOL_STATUS_CACHE: dict[str, Any] = {"ts": 0.0, "pools": {}}

# Cluster 1: Procedural animation, pencil/sketch drawing, SVG/Canvas/Three.js/Remotion/HyperFrames, decks
MOTION_SKETCH_OPUS_SKILLS = {
    "code-cartoon", "sketch-course-video", "animations", "video-shotcraft",
    "hyperframes", "paper-collage-video", "remotion-best-practices", "video-export",
    "text-to-lottie", "anatomy", "excalidraw-flowchart", "d3-visualization",
    "manus-slides", "kp-deck-factory", "slides", "cards-creator", "marp-presentations",
    "cert-badge-factory", "autocad-com", "edit-banana",
}

# Cluster 2: Live UI deconstruction, screenshot-to-UI, design systems & visual diff
UI_DESIGN_HYBRID_SKILLS = {
    "site-deconstruct", "design-orchestrator", "design-taste", "design-guardrails",
    "frontend-design", "claude-design", "open-design", "interactive-prototype",
    "website-creation", "design-md-brands", "figma-api", "tilda", "generative_ui",
}

# Cluster 3: Deep static code audit, security, edge-case math, cross-model factcheck (Astra Ultra)
AUDIT_ASTRA_SKILLS = {
    "security-audit", "health-inline", "check-skill-solo", "llm-evals",
    "multi-model-gateway", "leak-scan", "privacy-filter",
    "config-health", "skill-manager", "build-fix", "codegraph", "memory-leak-debugging",
    "a11y-debugging", "cookie-debugging", "debug-optimize-lcp",
}

# Cluster 4: Long video/audio multimodal comprehension (1-3h webinars, MP4 frame/audio QA)
MULTIMODAL_GEMINI_VIDEO_SKILLS = {
    "video-editor", "video-montage", "viral-shorts-playbook",
    "screencast-agent", "course-factory", "meeting-analyzer", "tldv", "plaud",
    "deepgram", "youtube-transcript", "nvidia-broadcast", "void-video",
    "video-factory-pipeline", "youtube-analytics", "youtube-channel", "rutube-channel",
    "video-downloader", "submagic",
}

# Cluster 5: Live Web & X/Twitter OSINT, company/lead research, law, SEO/GEO
WEB_OSINT_PPLX_GROK_SKILLS = {
    "perplexity", "lead-research", "lead-enrichment", "social-intel", "osint-recon",
    "call-prep", "ad-spy", "tiktok-intel", "trend-engine", "tender-search-ru",
    "geo-aeo-ru", "seo-machine-ru", "deepwiki", "notebooklm",
    "shadowbroker-map", "book-mentions-monitor",
}

# Cluster 6: Russian Voice DNA copywriting, books, B2B offers, pricing, C-level strategy
COPY_STRATEGY_OPUS_SKILLS = {
    "de-ai-ify",
    "draft-outreach", "offers-ru", "pricing-strategy-ru", "churn-prevention-ru",
    "sales-enablement-ru", "revops-ru", "investor-materials",
    "ceo-council", "jtbd", "feature-spec", "roadmap-management",
    "metrics-tracking", "pr-outreach-ru", "referrals-ru", "content-engine",
    "ai-creative-factory-ru", "meta-ads-launch-ru", "meta-ads-analyzer",
    "yandex-direct-pro-ru", "vk-ads-pro-ru", "telegram-ads-pro-ru", "google-ads-pro-ru",
}

# Cluster 7: Instant decision gates, scoring, batch ranking (System One: gemini-decision-1 -> jev-1.14)
DECISION_SCORING_SKILLS = {
    "jev", "sales-manager-audit", "headhunter", "career-ops", "ozon-shopping", "stock-analysis",
}

# Cluster 8: Native Media Generation (Images, AI Video, Avatars, TTS, Music)
MEDIA_GEN_SKILLS = {
    "image-generation", "nano-banana-pro", "image-enhancer", "video-generation", "video-remake",
    "heygen", "did", "elevenlabs", "ace-step", "suno", "replicate",
}


def get_subscription_pools_status(force: bool = False) -> dict[str, dict[str, Any]]:
    """Fast (<0.5ms cached) check of live subscription pools on this machine."""
    now = time.time()
    if not force and _POOL_STATUS_CACHE["pools"] and (now - _POOL_STATUS_CACHE["ts"]) < 60.0:
        return _POOL_STATUS_CACHE["pools"]

    claude_slots_dir = AGY_BRIDGE_DIR / "claude-accounts" / "slots"
    claude_slots = [d.name for d in claude_slots_dir.iterdir() if d.is_dir()] if claude_slots_dir.is_dir() else []
    claude_default_ok = (CLAUDE_DIR / ".credentials.json").is_file()
    all_claude_slots = set(claude_slots) | ({"default"} if claude_default_ok else set())
    claude_total = len(all_claude_slots)
    claude_count = claude_total
    pool_state_file = AGY_BRIDGE_DIR / "claude-accounts" / "pool_state.json"
    if pool_state_file.is_file() and all_claude_slots:
        try:
            ps = json.loads(pool_state_file.read_text(encoding="utf-8", errors="ignore")).get("slots") or {}

            def _claude_slot_live(slot_name: str) -> bool:
                st = ps.get(slot_name) or {}
                if not isinstance(st, dict):
                    return True
                if float(st.get("cooldown_until") or 0.0) > now:
                    return False
                hold = str(st.get("hold") or "").lower()
                err_cls = str(st.get("error_class") or "").lower()
                if hold in ("billing", "auth", "disabled", "dead", "revoked"):
                    return False
                if err_cls in ("auth", "billing", "disabled", "dead", "revoked"):
                    return False
                err = str(st.get("last_error") or "").lower()
                return not any(
                    bad in err
                    for bad in (
                        "can't use your claude subscription",
                        "subscription canceled",
                        "failed to authenticate",
                        "oauth session expired",
                        "reached its time limit",
                        "invalid_grant",
                        "revoked",
                    )
                )

            claude_count = sum(1 for s in all_claude_slots if _claude_slot_live(s))
        except Exception:
            claude_count = claude_total
    claude_ok = claude_count > 0

    codex_slots_dir = AGY_BRIDGE_DIR / "codex-accounts" / "slots"
    codex_slots = [d.name for d in codex_slots_dir.iterdir() if d.is_dir()] if codex_slots_dir.is_dir() else []
    codex_default_ok = (HOME / ".codex" / "auth.json").is_file()
    codex_count = len(set(codex_slots) | ({"default"} if codex_default_ok else set()))
    codex_ok = codex_count > 0

    pplx_script = CLAUDE_DIR / "skills" / "perplexity" / "pplx-max.py"
    pplx_slots = 3 if pplx_script.is_file() else 0

    grok_script = Path(__file__).resolve().with_name("grok_cli.py")
    grok_ok = grok_script.is_file()

    heygen_script = CLAUDE_DIR / "skills" / "heygen" / "scripts" / "heygen_web_client.py"
    heygen_ok = heygen_script.is_file()

    pools = {
        "claude_max_pool": {
            "available": claude_ok,
            "slots": claude_count,
            "model_id": "claude-opus-5-5",
            "effort": "max",
            "status_badge": f"✓ ПОДПИСКА ДОСТУПНА ({claude_count}/{claude_total} живых слотов Claude Max 20x, $0{' — пачки ≤ ' + str(max(2, claude_count * 2)) + ' воркеров' if claude_count <= 2 else ''})" if claude_ok else f"⚠️ пул Claude Max на кулдауне (0/{claude_total} активно)",
            "dispatch": '@bridge opus --mode workspace-write "<ТЗ>" / @bridge opus-batch (0 кредитов AGY, рой до 250 Agent/Task внутри claude.exe)',
        },
        "codex_cli_pool": {
            "available": codex_ok,
            "slots": codex_count,
            "model_id": CODEX_AUDIT_MODEL,
            "effort": "ultra",
            "status_badge": f"✓ ПОДПИСКА ДОСТУПНА ({codex_count}/2 слота Codex Pro/Plus, $0)" if codex_ok else "⚠️ пул недоступен",
            "dispatch": '@bridge astra --mode read-only "<ТЗ>" / @bridge astra-batch (0 кредитов AGY)',
        },
        "perplexity_pro_pool": {
            "available": pplx_slots > 0,
            "slots": pplx_slots,
            "model_id": "perplexity-pro (copilot=inf)",
            "effort": "pro/deep-research",
            "status_badge": f"✓ ПОДПИСКА ДОСТУПНА ({pplx_slots} слот(ов) Perplexity Pro)" if pplx_slots > 0 else "⚠️ пул недоступен",
            "dispatch": '@bridge pplx "<запрос>" -m pro --json (или MCP perplexity-pro-pool)',
        },
        "grok_x_pool": {
            "available": grok_ok,
            "slots": 1 if grok_ok else 0,
            "model_id": "grok-4.7-expert (--x-search)",
            "effort": "expert",
            "status_badge": "✓ ПОДПИСКА ДОСТУПНА (Grok 4.7 + живой индекс X/Twitter, $0)" if grok_ok else "⚠️ сессия недоступна",
            "dispatch": '@bridge grok --x-search "<запрос>" --json',
        },
        "gemini_native": {
            "available": True,
            "slots": 1,
            "model_id": "gemini-4-argon / gemini-3.1-pro-preview",
            "effort": "high",
            "status_badge": "✓ ДОСТУПНА ПО ПОДПИСКЕ ($0 в сессии / AI Studio: gemini-4-argon 1M + gemini-3.1-pro)",
            "dispatch": "нативно в сессии / gemini-4-argon (до 45 мин целиком, >45 мин чанками по 40 мин через ffmpeg -c copy)",
        },
        "heygen_pool": {
            "available": heygen_ok,
            "slots": 2 if heygen_ok else 0,
            "model_id": "heygen-avatar-iv + runway-seedance-2.5 + veo-3.1 + gpt-image-2.5-sunburst",
            "effort": "pro",
            "status_badge": "✓ ПОДПИСКА ДОСТУПНА (HeyGen 7 200 кредитов + Runway Seedance 2.5 + NB2/Sunburst)",
            "dispatch": "heygen_web_client.py pool / runway_client.py / image-generation",
        },
        "decision_head": {
            "available": True,
            "slots": 1,
            "model_id": "local-onnx (26ms) + gemini-decision-1 (GOOGLE_API_KEY) + jev-1.14 (fallback, box)",
            "effort": "instant",
            "status_badge": "✓ ДОСТУПНА ($0 локальный ONNX + облачный gemini-decision-1, фолбэк jev-1.14; box — jev-1.14 за 0.5 с)",
            "dispatch": f"python \"{Path(__file__).resolve().parent / 'jev_client.py'}\" --route gemini ask / choose / score (box: --route jev-1.14)",
        },
    }
    _POOL_STATUS_CACHE["ts"] = now
    _POOL_STATUS_CACHE["pools"] = pools
    return pools


def resolve_recommended_model(skill_name: str, desc: str = "", fm_override: str = "") -> dict[str, Any]:
    """Return the recommended subscription model profile (with live availability & fallback) for a skill."""
    pools = get_subscription_pools_status()
    sname = skill_name.lower().strip()

    if sname in MOTION_SKETCH_OPUS_SKILLS or " анимац" in desc.lower() or "скетч" in desc.lower() or "remotion" in desc.lower():
        p = pools["claude_max_pool"]
        return _attach_decision_recommendation(sname, {
            "cluster": "motion_sketch_canvas",
            "primary_model": fm_override or "claude-opus-5-5 (effort=max)",
            "pool_key": "claude_max_pool",
            "available": p["available"],
            "status_badge": p["status_badge"],
            "dispatch": p["dispatch"],
            "companion_model": "claude-opus-5-5 (глазами по PNG) + gemini-4-argon (просмотр готового MP4 со звуком) + jev-1.14 (box координаты)",
            "why": "Лидер бенчмарка процедурной анимации, карандашного скетча на двойках и моушн-дизайна кодом (skillry 475 роликов + prompt-motion 233)",
        })

    if sname in UI_DESIGN_HYBRID_SKILLS:
        p = pools["claude_max_pool"]
        return _attach_decision_recommendation(sname, {
            "cluster": "ui_design_frontend",
            "primary_model": fm_override or "claude-opus-5-5 (effort=max) + gemini-4-argon / gemini-3.8-flash",
            "pool_key": "claude_max_pool",
            "available": p["available"],
            "status_badge": p["status_badge"],
            "dispatch": f"{p['dispatch']} + зрение Opus 5.5 / Gemini 4 Argon + jev-1.14 box",
            "companion_model": "gemini-4-argon / gemini-3.8-flash + jev-1.14 (box)",
            "why": "Opus 5.5 и Gemini 4 Argon / 3.8 Flash снимают точную вёрстку и сетку со скриншота, jev-1.14 box даёт пиксельные координаты [x1,y1,x2,y2] за 0.5 с",
        })

    if sname in AUDIT_ASTRA_SKILLS:
        p = pools["codex_cli_pool"]
        fb = pools["claude_max_pool"]
        active_p = p if p["available"] else fb
        return _attach_decision_recommendation(sname, {
            "cluster": "audit_security_verification",
            "primary_model": fm_override or (f"{CODEX_AUDIT_MODEL} (effort=ultra) + claude-opus-5-5" if p["available"] else "claude-opus-5-5 (effort=max)"),
            "pool_key": "codex_cli_pool" if p["available"] else "claude_max_pool",
            "available": active_p["available"],
            "status_badge": active_p["status_badge"],
            "dispatch": active_p["dispatch"],
            "companion_model": "claude-opus-5-5 (исправление найденных дефектов)",
            "why": f"{CODEX_AUDIT_MODEL} (ultra) по подписке Codex CLI — сильнейший независимый оракул для поиска краевых багов, полноты списков и фактчека",
        })

    if sname in MULTIMODAL_GEMINI_VIDEO_SKILLS:
        p = pools["gemini_native"]
        return _attach_decision_recommendation(sname, {
            "cluster": "multimodal_video_audio_qa",
            "primary_model": fm_override or "gemini-4-argon (до 45 мин) / gemini-3.1-pro-preview + claude-opus-5-5",
            "pool_key": "gemini_native",
            "available": True,
            "status_badge": p["status_badge"],
            "dispatch": "gemini-4-argon (<=45 мин целиком; >45 мин нарезка ffmpeg -c copy по 40 мин) + @bridge opus (монтажный код)",
            "companion_model": "claude-opus-5-5 (effort=max)",
            "why": "Gemini 4 Argon точнее видит покадровую динамику, UI и таймкоды в .mp4 со звуком (на длинных видео >45 мин режем без перекодирования на чанки по 40 мин)",
        })

    if sname in WEB_OSINT_PPLX_GROK_SKILLS:
        p = pools["perplexity_pro_pool"]
        g = pools["grok_x_pool"]
        return _attach_decision_recommendation(sname, {
            "cluster": "web_osint_social_intel",
            "primary_model": fm_override or "perplexity-pro-pool (copilot=inf) + grok-4.7 (--x-search) + claude-opus-5-5",
            "pool_key": "perplexity_pro_pool",
            "available": p["available"] or g["available"],
            "status_badge": f"{p['status_badge']} | Grok X: {'✓' if g['available'] else '✗'}",
            "dispatch": '@bridge pplx "<запрос>" -m pro --json и @bridge grok --x-search "<запрос>" --json',
            "companion_model": "claude-opus-5-5 (синтез досье/карточки)",
            "why": "Perplexity Pro даёт верифицированные веб-источники, Grok — индекс X/Twitter, Opus — структурированную сборку досье",
        })

    if sname in COPY_STRATEGY_OPUS_SKILLS:
        p = pools["claude_max_pool"]
        return _attach_decision_recommendation(sname, {
            "cluster": "ru_copywriting_strategy_cpo",
            "primary_model": fm_override or "claude-opus-5-5 (effort=max)",
            "pool_key": "claude_max_pool",
            "available": p["available"],
            "status_badge": p["status_badge"],
            "dispatch": p["dispatch"],
            "companion_model": f"{CODEX_AUDIT_MODEL} (фактчек цифр в книгах/статьях)",
            "why": "Эталон живого русского слога без ИИ-штампов, HBR-драматургии и B2B-офферов",
        })

    if sname in DECISION_SCORING_SKILLS:
        p = pools["decision_head"]
        eff_fm = fm_override
        if eff_fm and "liquid/d1-ultra" in eff_fm:
            eff_fm = eff_fm.replace("liquid/d1-ultra (jev_client.py)", "gemini-decision-1 (jev_client.py --route gemini)")
        return _attach_decision_recommendation(sname, {
            "cluster": "decision_scoring_gate",
            "primary_model": eff_fm or "gemini-decision-1 (jev_client.py --route gemini) + claude-opus-5-5",
            "pool_key": "decision_head",
            "available": True,
            "status_badge": p["status_badge"],
            "dispatch": p["dispatch"],
            "companion_model": "claude-opus-5-5 (глубокий разбор топ-кандидатов)",
            "why": "System One (gemini-decision-1, фолбэк jev-1.14) считает калиброванные вероятности Noul/Choice/Score для пакетного скоринга",
        })

    if sname in MEDIA_GEN_SKILLS:
        p = pools["heygen_pool"]
        return _attach_decision_recommendation(sname, {
            "cluster": "media_generation",
            "primary_model": fm_override or p["model_id"],
            "pool_key": "heygen_pool",
            "available": True,
            "status_badge": p["status_badge"],
            "dispatch": p["dispatch"],
            "companion_model": "claude-opus-5-5 (промпт-инжиниринг и раскадровка)",
            "why": "Лестница картинок (NB2 Flash -> NB Pro -> GPT Image 2.5 Sunburst), видео (Seedance 2.5 / Veo 3.1) и пул HeyGen (7 200 кредитов)",
        })

    p = pools["claude_max_pool"]
    base_res = {
        "cluster": "engineering_and_ops",
        "primary_model": fm_override or "claude-opus-5-5 (effort=max)",
        "pool_key": "claude_max_pool",
        "available": p["available"],
        "status_badge": p["status_badge"],
        "dispatch": p["dispatch"],
        "companion_model": f"{CODEX_AUDIT_MODEL} (при сложной архитектуре БД/алгоритмов)",
        "why": "Дефолт рабочего кода, интеграций и оркестрации по пулу подписок Claude Max 20x ($0)",
    }
    return _attach_decision_recommendation(sname, base_res)


DECISION_HELPER_BY_SKILL: dict[str, tuple[str, str]] = {
    # 1. Text style & Voice DNA gate (verified 0.98 separation on RU AI-slop vs clean)
    "tg-post": ("text-gate", "Гейт перед показом черновика (ИИ-штампы, самобичевание, утечки, плотность цифр): `python skill_decision_helper.py text-gate --file draft.md`"),
    "habr-post": ("text-gate", "Гейт перед показом статьи (ИИ-штампы, канцелярит, плотность фактов): `python skill_decision_helper.py text-gate --file draft.md`"),
    "vc-post": ("text-gate", "Гейт перед показом статьи (ИИ-штампы, самобичевание, плотность цифр): `python skill_decision_helper.py text-gate --file draft.md`"),
    
    "book-post": ("text-gate", "Гейт главы книги на отсутствие воды и ИИ-оборотов: `python skill_decision_helper.py text-gate --file chapter.md`"),
    "book-polish-pipeline": ("text-gate", "Гейт абзацев книги на отсутствие ИИ-клише: `python skill_decision_helper.py text-gate --file chapter.md`"),
    "de-ai-ify": ("text-gate", "Замер вероятности ИИ-клише до и после чистки (0.98 -> 0.09): `python skill_decision_helper.py text-gate \"<текст>\"`"),
    "draft-outreach": ("text-gate", "Гейт холодного письма на отсутствие ИИ-штампов и воды: `python skill_decision_helper.py text-gate \"<текст письма>\"`"),
    # 2. Viral hook scorer (verified 0.99 separation on good vs weak 0-3s hooks)
    "viral-shorts-playbook": ("hook-score", "Скоринг вариантов первых 3 секунд до рендера (архетип H1..H5 + сила удержания): `python skill_decision_helper.py hook-score \"<текст хука>\"`"),
    "video-montage": ("hook-score", "Скоринг хука первых 3 секунд перед сборкой рилса: `python skill_decision_helper.py hook-score \"<текст хука>\"`"),
    "trend-engine": ("hook-score", "Скоринг хуков и тем по шкале удержания: `python skill_decision_helper.py hook-score \"<тема/хук>\"`"),
    # 3. B2B Lead ICP & Tender pre-filter (verified 0.99 on enterprise ICP)
    "lead-research": ("lead-icp", "Быстрый отсев нецелевых компаний до глубокого OSINT (ICP 0..3 + выбор ЛПР): `python skill_decision_helper.py lead-icp \"<описание компании>\"`"),
    "lead-enrichment": ("lead-icp", "Приоритизация списка лидов по B2B ICP и типу ЛПР: `python skill_decision_helper.py lead-icp \"<компания>\"`"),
    "tender-search-ru": ("lead-icp", "Фильтр тендеров по ICP и стоп-факторам: `python skill_decision_helper.py lead-icp \"<предмет тендера>\"`"),
    # 4. Inbox & Promise Triage (verified 0.96-0.97 on promise debt & urgency)
    "promise-tracker": ("inbox-triage", "Триаж сообщений на коммуникационный долг и срочность (0..3): `python skill_decision_helper.py inbox-triage \"<сообщение>\"`"),
    "daily-briefing": ("inbox-triage", "Отсев инфошума и выделение блокеров дня перед сборкой брифинга: `python skill_decision_helper.py inbox-triage \"<сообщение>\"`"),
    "brain-briefing": ("inbox-triage", "Классификация входящих по контурам проектов и срочности: `python skill_decision_helper.py inbox-triage \"<сообщение>\"`"),
    # 5. Sales call & candidate rubric scoring
    "sales-manager-audit": ("call-audit", "Оценка звонка по 3 фиксированным шкалам (боль, ЛПР/бюджет, след. шаг с датой): `python skill_decision_helper.py call-audit --file transcript.txt`"),
    "headhunter": ("call-audit", "Пакетный скоринг кандидатов по рубрике (`jev_patterns.py rank` / `skill_decision_helper.py`)"),
    # 6. Image tier router (verified 0.99 on Cyrillic/diagram -> Sunburst vs background -> NB2 Lite)
    "image-generation": ("image-tier", "Авто-выбор ступени по цене ошибки (NB2 Lite/Flash/Pro vs GPT Image 2.5 Sunburst при наличии текста/кириллицы): `python skill_decision_helper.py image-tier \"<промпт>\"`"),
    "nano-banana-pro": ("image-tier", "Проверка, достаточно ли NB Pro или нужен Sunburst под кириллицу/референс: `python skill_decision_helper.py image-tier \"<промпт>\"`"),
    # 7. Coarse bounding box ONLY (never for visual style or Cyrillic typos!)
    "manus-slides": ("image-box", "ТОЛЬКО для быстрого поиска координат крупного блока (`image-box`); визуальный стиль и кириллицу проверяй глазами Opus 5.5 / Gemini 4 Argon!"),
    "kp-deck-factory": ("image-box", "ТОЛЬКО для координат крупного блока (`image-box`); визуальный стиль и кириллицу проверяй глазами Opus 5.5 / Gemini 4 Argon!"),
}


def _attach_decision_recommendation(sname: str, res: dict[str, Any]) -> dict[str, Any]:
    if sname in DECISION_HELPER_BY_SKILL:
        preset, desc = DECISION_HELPER_BY_SKILL[sname]
        res["decision_recommendation"] = {
            "preset": preset,
            "available": True,
            "instruction": f"Если доступна Decision-модель (`status` -> available), вызови как быстрый оракул (~0.35 с) и ПРОВЕРЬ её результат: {desc}",
        }
    return res


# v6.5: bump when extraction changes so cached index is rebuilt (reads GUIDE.md & full_description too)
SKILL_EXTRACT_VERSION = "v7.6-business"


def _read_skill_md(path: Path) -> dict[str, Any] | None:
    """Parse one SKILL.md / GUIDE.md copy -> {disabled, desc, when_fm, rec_model, when_body, mtime}."""
    try:
        raw = path.read_text(encoding="utf-8", errors="replace").lstrip("\ufeff")
        mtime = path.stat().st_mtime
    except Exception:
        return None
    m = FM_RE.match(raw)
    fm, body = (m.group(1), m.group(2)) if m else ("", raw)
    desc = ""
    full_desc_fm = ""
    when_fm = ""
    rec_model_fm = ""
    for line in fm.splitlines():
        dm = re.match(r"^description\s*:\s*(.+)$", line)
        if dm:
            desc = dm.group(1).strip().strip("\"'|>").strip()
        fdm = re.match(r"^full_description\s*:\s*(.+)$", line)
        if fdm:
            full_desc_fm = fdm.group(1).strip().strip("\"'|>").strip()
        wm = re.match(r"^(?:when_to_use|whenToUse)\s*:\s*(.+)$", line)
        if wm:
            when_fm = wm.group(1).strip().strip("\"'|>").strip()
        rm = re.match(r"^(?:recommended_model|recommendedModel|model)\s*:\s*(.+)$", line)
        if rm:
            rec_model_fm = rm.group(1).strip().strip("\"'|>").strip()
    summary = desc
    if len(full_desc_fm) > len(desc):
        desc = full_desc_fm
    if not desc:
        for line in body.splitlines():
            s = line.strip().lstrip("#").strip()
            if s and not s.startswith("---"):
                desc = s[:240]
                break
    when_m = WHEN_RE.search(body)
    return {
        "disabled": bool(re.search(r"^\s*disable-model-invocation\s*:\s*true\b", fm, re.M | re.I)),
        "desc": desc,
        "summary": summary,
        "when_fm": when_fm,
        "rec_model": rec_model_fm,
        "when_body": when_m.group(1).strip()[:1200] if when_m else "",
        "mtime": mtime,
    }


def _extract_skill_entry(skill_dir: Path, extra_trigs: dict[str, list[str]]) -> dict[str, Any] | None:
    name = skill_dir.name
    if name.startswith(".") or name.startswith("_") or name in {".trash", "synced"}:
        return None
    src_md = skill_dir / "SKILL.md"
    # v6.6: a skill that ships only GUIDE.md (Tier-2 / native, in ANY of the three roots) must never drop out of the index
    src_guide_md = skill_dir / "GUIDE.md"
    agy_override_md = AGY_SKILLS_DIR / name / "SKILL.md"
    agy_guide_md = AGY_SKILLS_DIR / name / "GUIDE.md"
    bridge_md = BRIDGE_SKILLS_DIR / name / "SKILL.md"
    bridge_guide_md = BRIDGE_SKILLS_DIR / name / "GUIDE.md"
    copies: list[dict[str, Any]] = []
    for p in dict.fromkeys([src_md, src_guide_md, agy_override_md, agy_guide_md, bridge_md, bridge_guide_md]):
        if p.is_file():
            parsed = _read_skill_md(p)
            if parsed:
                copies.append(parsed)
    if not copies:
        return None
    # The NEWER copy decides enable/disable + recommended model (the pre-v6.4 override rule) ...
    newest = max(copies, key=lambda c: c["mtime"])
    if newest["disabled"]:
        return None
    # ... but routing text takes the RICHEST copy: the 2026-11-10 17:43 sync rewrote 94 Antigravity copies with
    # descriptions cut to ~120 chars (manus-slides lost "скетчевая преза, ноутсы"), and FRIDA's fit for "сделай презу
    # со скетчами ... с ноутсами" fell from 0.95 to 0.15 — the v6 bundle was trained on the full canonical text.
    desc = max((c["desc"] for c in copies), key=len)
    # UltraCode has a separately versioned bridge master. Its long operational
    # summary is shared by the mirrors; the Claude source owns the router summary.
    if name == "ultracode" and skill_dir.parent == CLAUDE_SKILLS_DIR and copies[0]["summary"]:
        desc = copies[0]["summary"]
    when_fm = max((c["when_fm"] for c in copies), key=len)
    rec_model_fm = newest["rec_model"] or next((c["rec_model"] for c in copies if c["rec_model"]), "")
    when_body = max((c["when_body"] for c in copies), key=len)

    full_desc = f"{desc} - {when_fm}".strip(" -") if when_fm else desc

    # Parse triggers from quotes in EVERY copy's description / when_body (union), and routing tables
    triggers: list[str] = []
    for c in sorted(copies, key=lambda c_: -len(c_["desc"])):
        c_full = f"{c['desc']} - {c['when_fm']}".strip(" -") if c["when_fm"] else c["desc"]
        for q in TRIGGER_QUOTES_RE.findall(c_full) + TRIGGER_QUOTES_RE.findall(c["when_body"]):
            qc = q.strip()
            if 2 <= len(qc) <= 70 and qc not in triggers:
                triggers.append(qc)
    for rt in extra_trigs.get(name, []):
        if rt not in triggers:
            triggers.append(rt)

    # Parse negative disambiguation rules: `НЕ X -> Y` and chained `НЕ: A→x; B→y`
    negatives: list[dict[str, str]] = []
    seen_neg: set[tuple[str, str]] = set()
    neg_src = full_desc + "\n" + when_body
    for bm in NEG_BLOCK_RE.finditer(neg_src):
        block = bm.group(1)
        for clause in block.split(";"):
            cm = NEG_CLAUSE_RE.search(clause)
            if not cm:
                continue
            cond = re.sub(r"^\s*НЕ\s*:?\s*", "", cm.group(1)).strip(" ,.;:()«»\"'-")
            target = cm.group(2).strip().lower()
            if len(cond) >= 2 and target and target != name and (cond, target) not in seen_neg:
                seen_neg.add((cond, target))
                negatives.append({"cond": cond[:65], "target": target})

    # Strip trailing `НЕ ...` disambiguation clause (preserving positive phrases like "Что НЕ воспроизводить...")
    pos_desc = POS_DESC_NEG_TAIL_RE.sub("", full_desc).strip() or full_desc

    # Resolve Antigravity file path (Tier-1 SKILL.md vs Tier-2 GUIDE.md)
    agy_dir = AGY_SKILLS_DIR / name
    if (agy_dir / "SKILL.md").is_file():
        tier = 1
        read_path = (agy_dir / "SKILL.md").as_posix()
    elif (agy_dir / "GUIDE.md").is_file():
        tier = 2
        read_path = (agy_dir / "GUIDE.md").as_posix()
    elif (BRIDGE_SKILLS_DIR / name / "SKILL.md").is_file():
        tier = 2
        read_path = (BRIDGE_SKILLS_DIR / name / "SKILL.md").as_posix()
    elif bridge_guide_md.is_file():
        tier = 2
        read_path = bridge_guide_md.as_posix()
    elif not src_md.is_file() and src_guide_md.is_file():
        tier = 2
        read_path = src_guide_md.as_posix()
    else:
        tier = 2
        read_path = src_md.as_posix()

    has_scripts = (agy_dir / "scripts").is_dir() or (skill_dir / "scripts").is_dir()
    scripts_dir = (agy_dir / "scripts").as_posix() if (agy_dir / "scripts").is_dir() else ""

    return {
        "name": name,
        "tier": tier,
        "path": read_path,
        "scripts_dir": scripts_dir,
        "has_scripts": has_scripts,
        "desc": full_desc[:300],
        "pos_desc": pos_desc[:260],
        "when": when_body[:800],
        "triggers": triggers[:35],
        "negatives": negatives[:8],
        "frontmatter_model": rec_model_fm,
        "recommended_model": resolve_recommended_model(name, full_desc, rec_model_fm),
    }


def _compute_catalog_sig() -> str:
    h = hashlib.sha256()
    h.update(f"extract:{SKILL_EXTRACT_VERSION}\n".encode())
    for root_dir in (CLAUDE_SKILLS_DIR, AGY_SKILLS_DIR, BRIDGE_SKILLS_DIR):
        if root_dir.is_dir():
            for d in sorted(root_dir.iterdir()):
                if not d.is_dir():
                    continue
                sk = d / "SKILL.md"
                if not sk.is_file():
                    sk = d / "GUIDE.md"
                if sk.is_file():
                    try:
                        st = sk.stat()
                        h.update(f"{root_dir.name}/{d.name}/{sk.name}:{int(st.st_mtime)}:{st.st_size}\n".encode())
                    except OSError:
                        pass
    return h.hexdigest()[:24]


def _npz_sig(path: Path) -> str:
    """Catalog sig stored inside skills_router_vectors.npz ("" when unreadable). Reads only the tiny `sig` member."""
    try:
        import zipfile

        with zipfile.ZipFile(path) as zf:
            with zf.open("sig.npy") as fh:
                raw = fh.read()
        # .npy: magic(6) + version(2) + header_len + header; the 0-d unicode payload is UTF-32-LE at the tail
        if raw[:6] != b"\x93NUMPY":
            return ""
        hlen = int.from_bytes(raw[8:10], "little") if raw[6] == 1 else int.from_bytes(raw[8:12], "little")
        off = (10 if raw[6] == 1 else 12) + hlen
        return raw[off:].decode("utf-32-le", errors="ignore").rstrip("\x00")
    except Exception:
        return ""


def build_or_load_index(force_rebuild: bool = False, build_vectors: bool = True, *, persist: bool = True) -> dict[str, Any]:
    """Load or build the complete skill index (Claude + Antigravity native skills) + multi-prototype ONNX embeddings."""
    if persist:
        TMP_DIR.mkdir(parents=True, exist_ok=True)
    sig = _compute_catalog_sig()

    if not force_rebuild and ROUTER_INDEX_JSON.is_file():
        try:
            cached = json.loads(ROUTER_INDEX_JSON.read_text(encoding="utf-8"))
            if cached.get("sig") == sig and cached.get("skills"):
                if not build_vectors:
                    return cached
                if ROUTER_VECS_NPZ.is_file() and _npz_sig(ROUTER_VECS_NPZ) == sig:
                    return cached
                # v6.4: index is current but the prototype vectors were built for an older catalog (e.g. the index
                # was refreshed by a vector-less in-process fallback) -> rebuild vectors only, never misalign rows.
                if (ONNX_DIR / "model_quantized.onnx").is_file() and _build_onnx_prototypes(cached["skills"], sig):
                    return cached
        except Exception:
            pass

    routing_rows, extra_trigs = _parse_routing_tables()
    skills: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    # Scan CLAUDE_SKILLS_DIR first (full descriptions for 376 skills), then AGY_SKILLS_DIR and BRIDGE_SKILLS_DIR (Tier-1/Tier-2 native skills)
    for root_dir in (CLAUDE_SKILLS_DIR, AGY_SKILLS_DIR, BRIDGE_SKILLS_DIR):
        if not root_dir.is_dir():
            continue
        for d in sorted(root_dir.iterdir()):
            if d.is_dir() and d.name not in seen_names:
                entry = _extract_skill_entry(d, extra_trigs)
                if entry:
                    seen_names.add(d.name)
                    skills.append(entry)
    skills.sort(key=lambda x: x["name"])

    # Pre-compute IDF table over all skills
    n_docs = max(1, len(skills))
    df_counts: dict[str, int] = {}
    for s in skills:
        blob = _norm(f"{s['name']} {' '.join(s['triggers'])} {s['pos_desc']} {s['when']}")
        stems_in_doc = {_stem(w) for w in WORD_RE.findall(blob) if len(w) >= 2}
        for st in stems_in_doc:
            df_counts[st] = df_counts.get(st, 0) + 1

    idf_map = {
        st: round(math.log((n_docs + 1.0) / (df + 1.0)) + 0.15, 4)
        for st, df in df_counts.items()
    }

    data = {
        "sig": sig,
        "built_at": time.time(),
        "skill_count": len(skills),
        "skills": skills,
        "routing_rows": routing_rows,
        "idf": idf_map,
    }
    if persist:
        ROUTER_INDEX_JSON.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    if persist and build_vectors and (ONNX_DIR / "model_quantized.onnx").is_file():
        _build_onnx_prototypes(skills, sig)

    return data


LEARNING_POS_PROTOTYPES: list[tuple[str, str]] = [
    ("owner_correction", "не делай так больше, запомни правило, всегда используй другой формат и стиль"),
    ("owner_correction", "я же просил не так, поправь стиль, никогда так не пиши и не отправляй без спроса"),
    ("owner_correction", "запомни на будущее: наружу отдаём только PDF, никаких сырых файлов или PPTX"),
    ("owner_correction", "нет, не эта модель и не этот инструмент, по умолчанию вызывай канонический скилл"),
    ("owner_correction", "больше никогда не используй это, зафиксируй моё предпочтение и ограничение"),
    ("state_or_decision", "утвердили новую архитектуру, переключили дефолтную модель и обновили конфиг"),
    ("state_or_decision", "аккаунт ушёл в лимит или кулдаун, проверили и обновили статус пула подписок и ключей"),
    ("state_or_decision", "согласовали цены, оффер, условия договора с клиентом и статус проекта"),
    ("state_or_decision", "перенесли сервис на новый порт, сервер или папку на диске D"),
    ("debugging_trajectory", "нашли корневую причину тихого бага после проверки гипотез и починили сбой"),
    ("debugging_trajectory", "падало с ошибкой из-за несовпадения ключей или заголовков, нашли обход и исправили"),
    ("skill_evolution", "дообогатили скилл новыми скриптами, обновили SKILL.md и записали обход граблей"),
]

LEARNING_NEG_PROTOTYPES: list[str] = [
    "покажи статус, выведи список файлов, прочитай лог или проверь таблицу",
    "да, делай, продолжай, ок, спасибо, хорошо, запускай",
    "объясни как это устроено, расскажи разницу между вариантами и ответь на вопрос",
    "найди информацию в чатах или в вебе и сделай краткую сводку",
]


class LocalOnnxEngine:
    """Warm singleton holding the quantized 384d multilingual ONNX encoder + skill/memory/learning matrices."""

    def __init__(self) -> None:
        self.ready = False
        self.tok: Any = None
        self.sess: Any = None
        self.input_names: set[str] = set()
        self.np: Any = None
        self.proto_vecs: Any = None
        self.proto_skill_idx: list[int] = []
        self.proto_sig: str = ""  # v6.4: catalog sig the prototype rows were built for (alignment guard)
        self.learned_proto_count: int = 0
        self.neg_vecs: Any = None
        self.neg_meta: list[dict[str, Any]] = []
        self.notes_vecs: Any = None
        self.notes_files: list[str] = []
        self.notes_file_to_idx: dict[str, int] = {}
        self.notes_raw_index: dict[str, Any] = {}
        self.notes_meta: dict[str, dict[str, Any]] = {}
        self.notes_stem_to_file: dict[str, str] = {}
        self.notes_inv: dict[str, list[tuple[str, float]]] = {}
        self.mem_md_lines: list[tuple[str, str, str]] = []
        self.learn_pos_vecs: Any = None
        self.learn_pos_types: list[str] = []
        self.learn_neg_vecs: Any = None
        self.last_error: str = ""
        self._memory_lock = threading.RLock()
        self._memory_reload_lock = threading.Lock()
        self._memory_stamp: Any = None

    @staticmethod
    def _memory_fingerprint() -> tuple[Any, ...]:
        paths = (
            UNIFIED_INDEX_JSON, UNIFIED_VECS_NPZ,
            AGY_BRIDGE_DIR / "memory" / "MEMORY_AGY.md",
            AGY_BRIDGE_DIR / "memory" / "TOP_INSTINCTS.md", SUPERSEDE_OVERLAY_JSON,
            AGY_BRIDGE_DIR / "memory" / "MEMORY.md",
            NOTES_INDEX_JSON, NOTES_VECS_NPZ, NOTES_VECS_META,
        )
        stamps = []
        for path in paths:
            try:
                stamp = path.stat().st_mtime_ns
            except FileNotFoundError:
                stamp = None
            stamps.append((str(path), stamp))
        return tuple(stamps)

    def ensure_memory_fresh(self, force: bool = False) -> bool:
        """Reload memory only on nanosecond mtime changes, including in lexical-only mode.

        v7.6: Build the complete snapshot OUTSIDE `self._memory_lock` and acquire `_memory_lock` ONLY for the
        <0.1ms atomic reference swap. Non-forced concurrent callers skip cleanly if a reload is already in flight,
        preventing 10s-179s lock-contention stalls on the request path.
        """
        if not force:
            try:
                if self._memory_fingerprint() == self._memory_stamp:
                    return False
            except Exception:
                return False
        if not self._memory_reload_lock.acquire(blocking=bool(force)):
            return False
        try:
            try:
                stamp = self._memory_fingerprint()
                if not force and stamp == self._memory_stamp:
                    return False
                index_path = UNIFIED_INDEX_JSON if UNIFIED_INDEX_JSON.is_file() else NOTES_INDEX_JSON
                raw = json.loads(index_path.read_text(encoding="utf-8")) if index_path.is_file() else {}
                notes = raw.get("notes", [])
                meta = {n["file"]: n for n in notes if n.get("file")}
                stems: dict[str, str] = {}
                inv: dict[str, list[tuple[str, float]]] = {}
                for n in notes:
                    if n.get("file"):
                        stems[Path(n["file"]).stem] = n["file"]
                        if n.get("name"):
                            stems[str(n["name"])] = n["file"]
                        self._index_note_into_inv(inv, n)
                vecs, files = None, []
                if self.np is not None:
                    if index_path == UNIFIED_INDEX_JSON and UNIFIED_VECS_NPZ.is_file():
                        with self.np.load(UNIFIED_VECS_NPZ, allow_pickle=False) as z:
                            vecs = z["vecs"]
                        files = [str(n["file"]) for n in notes]
                    elif NOTES_VECS_NPZ.is_file() and NOTES_VECS_META.is_file():
                        with self.np.load(NOTES_VECS_NPZ, allow_pickle=False) as z:
                            vecs = z["vecs"]
                        vm = json.loads(NOTES_VECS_META.read_text(encoding="utf-8")).get("meta", [])
                        files = [str(n.get("file", "")) for n in vm]
                    if vecs is not None and len(files) != vecs.shape[0]:
                        raise ValueError("memory index/vector row count mismatch")
                file_to_idx = {fn_i: idx_i for idx_i, fn_i in enumerate(files)}
                md_lines = []
                for tag, path in (
                    ("MEMORY.md", AGY_BRIDGE_DIR / "memory" / "MEMORY.md"),
                    ("MEMORY_AGY.md", AGY_BRIDGE_DIR / "memory" / "MEMORY_AGY.md"),
                    ("TOP_INSTINCTS", AGY_BRIDGE_DIR / "memory" / "TOP_INSTINCTS.md"),
                ):
                    if path.is_file():
                        for line in path.read_text(encoding="utf-8").splitlines():
                            s = line.strip()
                            if s and not s.startswith(("#", ">", "<!--")):
                                md_lines.append((tag, s, _norm(s)))
                if stamp != self._memory_fingerprint():
                    return False  # files changed during the read; retry next call
                _load_supersede_overlay(force=True)
                with self._memory_lock:
                    self.notes_raw_index, self.notes_meta = raw, meta
                    self.notes_stem_to_file, self.notes_inv = stems, inv
                    self.notes_vecs, self.notes_files, self.notes_file_to_idx = vecs, files, file_to_idx
                    self.mem_md_lines = md_lines
                    self._memory_stamp = stamp
                    self.last_error = ""
                return True
            except Exception as exc:
                self.last_error = f"reload_memory: {exc}"
                return False
        finally:
            self._memory_reload_lock.release()

    def ensure_loaded(self) -> bool:
        if self.ready:
            return True
        if not (ONNX_DIR / "model_quantized.onnx").is_file():
            return False
        try:
            if sys.flags.no_site or "-S" in getattr(sys, "orig_argv", []):
                import site
                site.main()
            import numpy as np
            import onnxruntime as ort
            from tokenizers import Tokenizer

            self.np = np
            tok = Tokenizer.from_file(str(ONNX_DIR / "tokenizer.json"))
            tok.enable_truncation(max_length=128)
            tok.enable_padding(pad_id=0, pad_token="<pad>")
            self.tok = tok
            so = ort.SessionOptions()
            so.log_severity_level = 3
            so.intra_op_num_threads = 2
            so.inter_op_num_threads = 1
            so.enable_cpu_mem_arena = False
            so.enable_mem_pattern = False
            self.sess = ort.InferenceSession(
                str(ONNX_DIR / "model_quantized.onnx"),
                so,
                providers=["CPUExecutionProvider"],
            )
            self.input_names = {i.name for i in self.sess.get_inputs()}
            self.ready = True
            self.reload_matrices()
            return True
        except Exception as exc:
            self.last_error = f"ensure_loaded: {exc}"
            return False

    def _index_note_into_inv(self, inv: dict[str, list[tuple[str, float]]], n: dict[str, Any]) -> None:
        fn = n.get("file", "")
        if not fn or fn.startswith(("MEMORY", "TOP_INSTINCTS", "_")):
            return
        sup_mult = 0.65 if n.get("status") == "superseded" else 1.0
        head_stems = set(n.get("ns", [])) | set(n.get("ds", []))
        for st in head_stems:
            inv.setdefault(st, []).append((fn, 4.5 * sup_mult))
        for st, cnt in (n.get("bs") or {}).items():
            if st not in head_stems:
                inv.setdefault(st, []).append((fn, (1.0 + min(int(cnt), 5) * 0.25) * sup_mult))

    def reload_matrices(self, skills: list[dict[str, Any]] | None = None) -> None:
        np = self.np
        if np is None:
            return

        # 1. Skill Router Prototypes + Auto-Learned User Phrasing Prototypes
        if ROUTER_VECS_NPZ.is_file():
            try:
                z = np.load(ROUTER_VECS_NPZ, allow_pickle=False)
                base_vecs = z["proto_vecs"]
                base_idx = [int(x) for x in z["proto_skill_idx"].tolist()]
                self.proto_sig = str(z["sig"]) if "sig" in z.files else ""
                self.neg_vecs = z["neg_vecs"] if "neg_vecs" in z else None
                self.neg_meta = json.loads(str(z["neg_meta_json"])) if "neg_meta_json" in z else []

                learned_vecs_list = []
                learned_idx_list: list[int] = []
                if LEARNED_PROTOS_JSONL.is_file():
                    if skills is None and ROUTER_INDEX_JSON.is_file():
                        skills = json.loads(ROUTER_INDEX_JSON.read_text(encoding="utf-8", errors="ignore")).get("skills", [])
                    sname_map = {s["name"]: idx for idx, s in enumerate(skills or [])}
                    l_texts: list[str] = []
                    for ln in LEARNED_PROTOS_JSONL.read_text(encoding="utf-8", errors="ignore").splitlines():
                        if not ln.strip():
                            continue
                        try:
                            row = json.loads(ln)
                            src_p = str(row.get("source", "")).strip().lower()
                            if src_p not in VERIFIED_PROTO_SOURCES:
                                continue
                            sk = str(row.get("skill", "")).strip()
                            qt = str(row.get("query", "")).strip()
                            # v5.0: embed only the Stage-0 intent (never forwarded posts / dumps / code payloads)
                            try:
                                st0_l = extract_stage0_intent(qt)
                                if st0_l.get("oos_candidate"):
                                    continue
                                qt = st0_l.get("positive_intent_text") or qt
                            except Exception:
                                pass
                            if sk in sname_map and len(qt) >= 8:
                                l_texts.append(f"{sk}: {qt[:240]}")
                                learned_idx_list.append(sname_map[sk])
                        except Exception:
                            continue
                    if l_texts and self.ready:
                        learned_vecs_list = [self.encode(l_texts)]

                if learned_vecs_list:
                    self.proto_vecs = np.vstack([base_vecs, *learned_vecs_list])
                    self.proto_skill_idx = base_idx + learned_idx_list
                    self.learned_proto_count = len(learned_idx_list)
                else:
                    self.proto_vecs = base_vecs
                    self.proto_skill_idx = base_idx
                    self.learned_proto_count = 0
            except Exception as exc:
                self.last_error = f"router_vecs: {exc}"

        # Memory has its own hot-reload path; skill matrices stay warm.
        self.ensure_memory_fresh(force=True)

        # 4. Pre-encode Learning Signal Prototypes for Stop-Gate Decision Head (~6 ms once)
        if self.ready and self.learn_pos_vecs is None:
            try:
                self.learn_pos_types = [p[0] for p in LEARNING_POS_PROTOTYPES]
                self.learn_pos_vecs = self.encode([p[1] for p in LEARNING_POS_PROTOTYPES])
                self.learn_neg_vecs = self.encode(LEARNING_NEG_PROTOTYPES)
            except Exception as exc:
                self.last_error = f"learn_protos: {exc}"

    def encode(self, texts: list[str]) -> Any:
        np = self.np
        all_vecs = []
        for start in range(0, len(texts), 64):
            batch = [t if t.strip() else "_" for t in texts[start : start + 64]]
            enc = self.tok.encode_batch(batch)
            ids = np.array([e.ids for e in enc], dtype=np.int64)
            mask = np.array([e.attention_mask for e in enc], dtype=np.int64)
            feed = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in self.input_names:
                feed["token_type_ids"] = np.zeros_like(ids)
            out = self.sess.run(None, feed)[0]
            m = mask[..., None].astype(np.float32)
            pooled = (out * m).sum(axis=1) / np.clip(m.sum(axis=1), 1e-9, None)
            norms = np.linalg.norm(pooled, axis=1, keepdims=True)
            all_vecs.append((pooled / np.clip(norms, 1e-9, None)).astype(np.float32))
        return np.vstack(all_vecs) if all_vecs else np.zeros((0, 384), dtype=np.float32)


_ONNX = LocalOnnxEngine()


def _build_onnx_prototypes(skills: list[dict[str, Any]], sig: str) -> bool:
    if not _ONNX.ensure_loaded():
        return False
    np = _ONNX.np
    proto_texts: list[str] = []
    proto_skill_idx: list[int] = []
    neg_texts: list[str] = []
    neg_meta: list[dict[str, Any]] = []

    skill_name_to_idx = {s["name"]: idx for idx, s in enumerate(skills)}

    for idx, s in enumerate(skills):
        # Prototype 1: Name + Positive Description
        proto_texts.append(f"{s['name']}: {s['pos_desc']}")
        proto_skill_idx.append(idx)

        # Prototype 2: Trigger phrases
        if s["triggers"]:
            proto_texts.append(f"{s['name']} — {', '.join(s['triggers'][:20])}")
            proto_skill_idx.append(idx)

        # Prototype 3: When to use body
        if s["when"] and len(s["when"]) > 25:
            proto_texts.append(f"{s['name']}: {s['when'][:320]}")
            proto_skill_idx.append(idx)

        # Negative disambiguation prototypes (`НЕ cond -> target`)
        for neg in s.get("negatives", []):
            cond = neg.get("cond", "").strip()
            target = neg.get("target", "").strip()
            if cond and target in skill_name_to_idx:
                neg_texts.append(cond)
                neg_meta.append(
                    {
                        "from_idx": idx,
                        "to_idx": skill_name_to_idx[target],
                        "cond": cond,
                        "from_skill": s["name"],
                        "to_skill": target,
                    }
                )

    proto_vecs = _ONNX.encode(proto_texts)
    neg_vecs = _ONNX.encode(neg_texts) if neg_texts else np.zeros((0, 384), dtype=np.float32)

    np.savez_compressed(
        ROUTER_VECS_NPZ,
        sig=np.array(sig),
        proto_vecs=proto_vecs,
        proto_skill_idx=np.array(proto_skill_idx, dtype=np.int32),
        neg_vecs=neg_vecs,
        neg_meta_json=np.array(json.dumps(neg_meta, ensure_ascii=False)),
    )
    _ONNX.reload_matrices(skills=skills)
    return True


# ---------------------------------------------------------------------------
# v5.0 Stage 0 — Input Sanitizer (intent vs payload) + Scoped RU/EN Negation Parser
# ---------------------------------------------------------------------------

ROUTER_VERSION = "7.5"
MAX_FINAL_SKILLS = 3
INTENT_MAX_CHARS = 900
NEGATION_PENALTY = 35.0
STAGE0_MAX_INPUT = 60000

SKILL_ALIASES_JSON = AGY_BRIDGE_DIR / "config" / "skill_aliases.json"
AGY_HEADS_CURRENT_JSON = Path(os.environ.get("AGY_HEADS_DIR") or str(Path.home() / ".gemini" / "antigravity-bridge" / "heads")) / "current.json"
ROUTER_V6_FALLBACK_DIR = Path(os.environ.get("AGY_MODELS_DIR") or str(Path.home() / ".gemini" / "antigravity-bridge" / "models")) / "router-v6"
_ALIASES_CACHE: dict[str, Any] = {"mtime": -1.0, "map": {}}
_CALIB_HEAD_CACHE: dict[str, Any] = {"mtime": -1.0, "loaded": False, "W": None, "b": None, "calib": {}}
_RV6_CACHE: dict[str, Any] = {"mtime": -1.0, "router": None, "version": "", "bundle_dir": "", "error": ""}


def _load_skill_aliases() -> dict[str, str]:
    if not SKILL_ALIASES_JSON.is_file():
        return {}
    try:
        st = SKILL_ALIASES_JSON.stat()
        if st.st_mtime != _ALIASES_CACHE["mtime"]:
            raw = json.loads(SKILL_ALIASES_JSON.read_text(encoding="utf-8", errors="ignore"))
            amap = raw.get("aliases", raw) if isinstance(raw, dict) else {}
            _ALIASES_CACHE["map"] = {
                str(k).strip().lower(): str(v).strip().lower() for k, v in amap.items() if k and isinstance(v, str) and v
            }
            fb = raw.get("fallbacks", {}) if isinstance(raw, dict) else {}
            _ALIASES_CACHE["fallbacks"] = {
                str(k).strip().lower(): str(v).strip().lower()
                for k, v in (fb.items() if isinstance(fb, dict) else [])
                if k and isinstance(v, str) and v and not str(k).startswith("_")
            }
            _ALIASES_CACHE["mtime"] = st.st_mtime
    except Exception:
        return {}
    return _ALIASES_CACHE["map"]


def _load_skill_fallbacks() -> dict[str, str]:
    """v6.4: `fallbacks` in skill_aliases.json — a rule target that is NOT installed yet (e.g. `video-remake` while it is
    being built) routes to its parent skill (`video-generation`) instead of silently scoring nothing."""
    _load_skill_aliases()
    # v6.9: in-code defaults for rule targets a sibling track is still installing; the JSON file wins on conflicts
    return {**_V69_DEFAULT_FALLBACKS, **(_ALIASES_CACHE.get("fallbacks") or {})}


def _resolve_skill_idx(name: str, skill_name_to_idx: dict[str, int]) -> int | None:
    """Installed skill -> its index; otherwise follow alias / fallback (one hop each, max 3 hops)."""
    nm = (name or "").strip().lower()
    for _hop in range(3):
        idx = skill_name_to_idx.get(nm)
        if idx is not None:
            return idx
        nxt = _load_skill_fallbacks().get(nm) or _load_skill_aliases().get(nm)
        if not nxt or nxt == nm:
            return None
        nm = nxt
    return skill_name_to_idx.get(nm)


def _get_router_v6(force_reload: bool = False) -> Any:
    r"""Load or hot-reload RouterV6 Stage-1 Clause-MIL ASL head from the heads directory/current.json."""
    if os.environ.get("AGY_ROUTER_V6", "1") == "0":
        return None
    try:
        cur_mtime = AGY_HEADS_CURRENT_JSON.stat().st_mtime if AGY_HEADS_CURRENT_JSON.is_file() else -1.0
        if not force_reload and _RV6_CACHE["router"] is not None and cur_mtime == _RV6_CACHE["mtime"]:
            return _RV6_CACHE["router"]
        bundle_dir = ROUTER_V6_FALLBACK_DIR
        version = "v6_1"
        if AGY_HEADS_CURRENT_JSON.is_file():
            cur = json.loads(AGY_HEADS_CURRENT_JSON.read_text(encoding="utf-8", errors="ignore"))
            if cur.get("bundle_dir"):
                bundle_dir = Path(str(cur["bundle_dir"]))
            version = str(cur.get("version") or "v6_1")
        if not (bundle_dir / "head.npz").is_file() and (ROUTER_V6_FALLBACK_DIR / "head.npz").is_file():
            bundle_dir = ROUTER_V6_FALLBACK_DIR
        if not (bundle_dir / "head.npz").is_file():
            return None
        for p_dir in (str(bundle_dir), str(ROUTER_V6_FALLBACK_DIR)):
            if p_dir not in sys.path:
                sys.path.insert(0, p_dir)
        import importlib
        import router_v6_infer  # type: ignore

        if force_reload:
            importlib.reload(router_v6_infer)
        rv6 = router_v6_infer.RouterV6(bundle_dir)
        _RV6_CACHE["router"] = rv6
        _RV6_CACHE["mtime"] = cur_mtime
        _RV6_CACHE["version"] = version
        _RV6_CACHE["bundle_dir"] = str(bundle_dir)
        _RV6_CACHE["error"] = ""
        return rv6
    except Exception as exc:
        _RV6_CACHE["error"] = str(exc)[:200]
        return _RV6_CACHE.get("router")


def _load_calibrated_head() -> dict[str, Any]:
    rv6 = _get_router_v6()
    if rv6 is not None:
        return {"loaded": True, "router": rv6, "version": _RV6_CACHE.get("version", "v6_1")}
    return {}


_CLAUSE_SPLIT_RE = re.compile(
    r"(?:\s*;\s*|\n\s*[-*•]\s+|\n\s*\d+[.)]\s+|"
    r"\s*,?\s+(?:и\s+ещ[её]|а\s+также|заодно|а\s+потом|после\s+этого|затем|плюс\s+к\s+этому)\s+|"
    # v6.4: "... используй и кстати, проведи ревью ..." / "... а ещё сделай ..." start a new intent
    r"\s*,?\s+(?:и\s+кстати|а\s+ещ[её]|и\s+заодно)[\s,:]+|(?<=[.!?])\s+(?:кстати|а\s+ещ[её])[\s,:]+|"
    r"\s+и\s+(?=(?:провер|пройд|выкач|зале|заки|сохран|собер|прогон|отрендер|сдел|расшифр|протестир|добав|посчит|напиш|сгенер|выреж|вытащ|устро|поменя|скача|убер|пробе|отправ|созда|перевед|запуст|изуч|провед|обнов|проапдейт|доработ|спроектир)[а-яё]*\b))",
    re.I,
)


def _split_intent_clauses(text: str) -> list[str]:
    """Split multi-intent requests into actionable clauses (never on ordinary commas!)."""
    if not text or len(text.strip()) < 10:
        return [text.strip()] if text and text.strip() else []
    raw_parts = [p.strip(" ,.;:-") for p in _CLAUSE_SPLIT_RE.split(text) if p and len(p.strip(" ,.;:-")) >= 6]
    if len(raw_parts) < 2:
        return [text.strip()]
    merged: list[str] = []
    pending = ""
    for p in raw_parts:
        cand = f"{pending} {p}".strip() if pending else p
        toks = _content_tokens(_norm(cand))
        if len(toks) >= 2 and (_is_instruction_sentence(cand) or len(toks) >= 3):
            merged.append(cand)
            pending = ""
        else:
            pending = cand
    if pending:
        if merged:
            merged[-1] = f"{merged[-1]} {pending}".strip()
        else:
            merged.append(pending)
    return merged[:5] if len(merged) >= 2 else [text.strip()]

FRIDA_PORT = int(os.environ.get("AGY_FRIDA_PORT", "8216"))
FRIDA_URL = f"http://127.0.0.1:{FRIDA_PORT}"
CONDITIONS_JSON = AGY_BRIDGE_DIR / "config" / "conditions.json"

NEGATION_TOKENS = {"не", "ни", "без", "кроме", "not", "no", "without", "dont", "don't"}

_S0_SYS_BLOCKS_RE = re.compile(r"<(ADDITIONAL_METADATA|CONTEXT_SUMMARY|SYSTEM_MESSAGE)>.*?(?:</\1>|\Z)", re.S)
_S0_USER_REQ_RE = re.compile(r"</?USER_REQUEST>")
# v6.4-w2: Antigravity turn wrappers. Same state machine as the hooks / transcript_forensics `clean_*` copies:
# `<USER_REQUEST>` text is kept (so is an artifact-comment preface before it); known wrappers are dropped whether closed,
# unclosed (closer lost to middle truncation) or orphaned (opener lost: the text between the `<truncated N bytes>`
# marker and the orphan closer is wrapper text); an unknown future `<UPPER_SNAKE>` wrapper is dropped only as a closed
# block whose tags sit on their own lines (a `<API_KEY>` placeholder inside a request is never touched).
_AGY_SYS_TAIL_RE = re.compile(
    r"(?:\s*\b(?:Send it again if you still want me to carry it out|Your request was not processed)\.)+\s*$", re.I
)
_AGY_SYS_PREFIX_RE = re.compile(r"The following is a <SYSTEM_MESSAGE> not actually sent by the user\.[^\n]*")
_AGY_GENERIC_BLOCK_RE = re.compile(
    r"(?m)^[ \t]*<((?!USER_REQUEST>)[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)>[ \t]*\n.*?\n[ \t]*</\1>[ \t]*$", re.S
)
_AGY_TOKEN_RE = re.compile(
    r"<(/?)(USER_REQUEST|ADDITIONAL_METADATA|USER_SETTINGS_CHANGE|SYSTEM_MESSAGE|CONTEXT_SUMMARY|EPHEMERAL_MESSAGE)>"
    r"|\n?<truncated \d+ bytes>\n?"
)
_AGY_REQUEST_SPLIT_RE = re.compile(r"(<USER_REQUEST>.*?</USER_REQUEST>)", re.S)


def _strip_agy_wrappers(raw: str) -> str:
    """The user's own words from an Antigravity USER_INPUT (metadata / settings-change / summary never leak).

    Text the hook already cleaned arrives here too: a wrapper tag the owner merely MENTIONS ("вырезай
    `<USER_SETTINGS_CHANGE>` в хуке") has nothing after it that could end it, so it stays literal text.
    """
    s = _AGY_SYS_TAIL_RE.sub("", _AGY_SYS_PREFIX_RE.sub("", raw or ""))
    if "<" not in s:
        return s.strip()
    if "_" in s:
        s = "".join(p if p.startswith("<USER_REQUEST>") else _AGY_GENERIC_BLOCK_RE.sub("", p) for p in _AGY_REQUEST_SPLIT_RE.split(s))
    toks = list(_AGY_TOKEN_RE.finditer(s))
    out: list[str] = []
    wrap, lost, in_req, pos = "", False, False, 0
    for i, m in enumerate(toks):
        name, closing = m.group(2), bool(m.group(1))
        if in_req and name is not None and name != "USER_REQUEST":
            continue  # typed by the owner inside the request: stays in the next slice as text
        dropping = bool(wrap) or lost
        if not dropping:
            out.append(s[pos : m.start()])
        pos = m.end()
        ahead = toks[i + 1 :]
        if name is None:  # `<truncated N bytes>`: what does the tail after it belong to?
            tags_ahead = [t for t in ahead if t.group(2)]
            if in_req:
                if any(t.group(1) and t.group(2) == "USER_REQUEST" for t in tags_ahead):
                    out.append(" … ")
                    continue
                in_req = False  # the request's closer went into the cut
            elif wrap and any(t.group(1) and t.group(2) == wrap for t in tags_ahead):
                continue  # still inside the wrapper, its closer is in the tail
            wrap, lost = "", False
            nxt = tags_ahead[0] if tags_ahead else None
            if nxt is not None and nxt.group(1) and nxt.group(2) != "USER_REQUEST":
                lost = True  # the tail starts inside a wrapper whose opener was cut away
            elif not dropping:
                out.append(" … ")
            continue
        if name == "USER_REQUEST":
            if closing:
                in_req = False
                continue
            if wrap and not any(t.group(1) and t.group(2) == wrap for t in ahead):
                wrap = ""  # an unclosed wrapper never swallows the request that follows it
            in_req = not (wrap or lost)
            continue
        if closing:
            if name == wrap or (lost and not wrap):
                wrap, lost = "", False
            elif not dropping:
                out.append(m.group(0))  # orphan closer with no cut before it: literal text
            continue
        if dropping:
            continue
        own_line = (m.start() == 0 or s[m.start() - 1] == "\n") and s[m.end() : m.end() + 1] in ("\n", "\r", "")
        if own_line or any(
            t.group(2) is None or (t.group(2) == name and t.group(1)) or (t.group(2) == "USER_REQUEST" and not t.group(1))
            for t in ahead
        ):
            wrap = name  # a real wrapper: its tag sits on its own line, or something after it can end it
        else:
            out.append(m.group(0))  # an inline mention ("вырезай <USER_SETTINGS_CHANGE> в хуке"): literal text
    if not (wrap or lost):
        out.append(s[pos:])
    return _AGY_SYS_TAIL_RE.sub("", "".join(out)).strip()


# ---------------------------------------------------------------------------
# v6.9 (R1): Antigravity artifact comments. A comment on an artifact arrives BEFORE the (often empty) <USER_REQUEST> as
#   Comments on artifact URI: file:///c%3A/.../<name>.md \n\n Selection:\n><artifact text>\n\n Comment: "<owner words>" ...
# The wrapper words ("Comments", "artifact", "URI", "Selection", "Comment") routed to linkedin-comment-drafter /
# comment-injector / web-artifacts-builder, the selected artifact text is the artifact's own words, and a comment of
# >= 60 chars was erased by the long-quote rule. Only the comments are the owner's request; the decoded artifact file
# basename survives as OPTIONAL topic context (weak lexical evidence, never a deterministic anchor). The hook
# (`pre-invocation-router-hook.py::_clean_user_content`) emits the same shape: comments + `[артефакт: <basename>]`.
# ---------------------------------------------------------------------------
_S0_ARTIFACT_URI_RE = re.compile(r"Comments\s+on\s+artifact\s+URI:[ \t]*([^\s<>\"]*)", re.I)
_S0_ARTIFACT_MARK_LINE_RE = re.compile(r"(?mi)^[ \t]*(Selection|Comment)[ \t]*:[ \t]*")
_S0_ARTIFACT_REGION_END_RE = re.compile(
    r"<(?:USER_REQUEST|ADDITIONAL_METADATA|USER_SETTINGS_CHANGE|SYSTEM_MESSAGE|CONTEXT_SUMMARY|EPHEMERAL_MESSAGE)>"
)
_S0_ARTIFACT_TOPIC_MARK_RE = re.compile(r"[ \t]*\[артефакт:\s*([^\]\n]{1,200}?)\s*\][ \t]*\n?", re.I)
_S0_TRUNC_INLINE_RE = re.compile(r"\n?<truncated \d+ bytes>\n?")
_S0_ARTIFACT_QUOTES = {'"': '"', "«": "»", "“": "”", "„": "“"}
_S0_ARTIFACT_NOISE_TOKEN_RE = re.compile(r"^(?:[0-9a-f]{6,}|\d+|md|txt|json|html?|v\d+)$", re.I)


def _artifact_basename(uri: str) -> str:
    """`file:///c%3A/Users/.../tg_horizon_post_and_cards.md` -> `tg_horizon_post_and_cards.md` (percent-decoded)."""
    u = urllib.parse.unquote(str(uri or "").strip().strip("<>\"'"))
    u = u.split("?", 1)[0].split("#", 1)[0].rstrip("/\\")
    return re.split(r"[\\/]", u)[-1][:160] if u else ""


def _artifact_topic_words(basename: str) -> str:
    """`tg_horizon_post_and_cards.md` -> `tg horizon post and cards` (extension, hashes and bare numbers dropped)."""
    stem = re.sub(r"\.[A-Za-z0-9]{1,5}$", "", str(basename or ""))
    words = [w for w in re.split(r"[\s_.\-]+", stem) if w and not _S0_ARTIFACT_NOISE_TOKEN_RE.match(w)]
    return " ".join(words)[:120]


def _unquote_artifact_comment(seg: str) -> tuple[str, str]:
    """(comment text, trailing owner text) of one `Comment:` segment. The closing quote is the last one that ends a
    line; whatever follows it (an unwrapped USER_REQUEST) is the owner's own words too."""
    body = (seg or "").strip()
    if not body:
        return "", ""
    close = _S0_ARTIFACT_QUOTES.get(body[0])
    if not close:
        return body, ""
    inner = body[1:]
    end = -1
    for m in re.finditer(re.escape(close) + r"[ \t]*(?=\r?\n|$)", inner):
        end = m.start()
    if end < 0:
        return inner.strip(), ""  # the closing quote went into a `<truncated N bytes>` cut
    return inner[:end].strip(), inner[end + 1 :].strip()


def _condense_artifact_comments(text: str) -> tuple[str, list[str]]:
    """Replace every `Comments on artifact URI:` block with the owner's comments only.

    Returns (text, artifact basenames). `Selection:` segments (the artifact's own text) and the wrapper words are
    dropped; text before the first block and after a block (the USER_REQUEST) is kept untouched.
    """
    s = text or ""
    if "artifact" not in s or "URI" not in s.upper():
        return s, []
    blocks = list(_S0_ARTIFACT_URI_RE.finditer(s))
    if not blocks:
        return s, []
    out: list[str] = [s[: blocks[0].start()]]
    names: list[str] = []
    for k, m in enumerate(blocks):
        region_end = blocks[k + 1].start() if k + 1 < len(blocks) else len(s)
        tag = _S0_ARTIFACT_REGION_END_RE.search(s, m.end(), region_end)
        stop = tag.start() if tag else region_end
        nm = _artifact_basename(m.group(1))
        if nm and nm not in names:
            names.append(nm)
        region = s[m.end() : stop]
        marks = list(_S0_ARTIFACT_MARK_LINE_RE.finditer(region))
        owner_parts: list[str] = []
        lead = region[: marks[0].start()] if marks else region
        if lead.strip():
            owner_parts.append(lead.strip())
        for j, mk in enumerate(marks):
            if mk.group(1).lower() == "selection":
                continue  # the highlighted artifact text is the artifact's words, not the owner's
            seg_end = marks[j + 1].start() if j + 1 < len(marks) else len(region)
            comment, trailing = _unquote_artifact_comment(_S0_TRUNC_INLINE_RE.sub(" … ", region[mk.end() : seg_end]))
            if comment and comment not in ("…", "«…»"):
                owner_parts.append(comment)
            if trailing:
                owner_parts.append(trailing)
        if owner_parts:
            out.append("\n" + "\n".join(owner_parts) + "\n")
        out.append(s[stop:region_end])
    return "".join(out), names


def _pop_artifact_topic_marks(text: str) -> tuple[str, list[str]]:
    """Hook-condensed form: `[артефакт: <basename>]` lines -> (text without them, basenames)."""
    s = text or ""
    if "[артефакт:" not in s.lower():
        return s, []
    names = [m.group(1).strip() for m in _S0_ARTIFACT_TOPIC_MARK_RE.finditer(s) if m.group(1).strip()]
    return _S0_ARTIFACT_TOPIC_MARK_RE.sub("\n", s), list(dict.fromkeys(names))


# v6.4-w3: Antigravity 2.0 workflow slash modes typed at the very start of the owner's request. Only these tokens are
# harness switches; `/watch`, `/health`, `/btw`, `/compact`, `/plan-my-day`, `/claude-...` stay untouched.
# v6.8: `/ultracode` and its short alias `/uc` switch on the UltraCode adaptive spawn orchestrator (mode `ultracode`).
_WF_SLASH_LEAD_RE = re.compile(r"^(?:\s*/(?:goal|boost|teamwork|swarm|grill[-_]me|plan|schedule|ultracode|uc)(?=\s|$))+", re.I)
_WF_SLASH_TOKEN_RE = re.compile(r"/(goal|boost|teamwork|swarm|grill[-_]me|plan|schedule|ultracode|uc)(?=\s|$)", re.I)
_WF_MODE_WORD_RE = re.compile(r"(?<![a-z])(?:goal|boost|teamwork|swarm|grill[-_]?me|plan|schedule|ultracode|uc)(?![a-z])", re.I)
_WF_SLASH_TRAIL_RE = re.compile(r"(?<!\S)(?:/(?:goal|boost|teamwork|swarm|grill[-_]me|plan|schedule|ultracode|uc)(?=\s|$)\s*)+\Z", re.I)
_WF_TRAIL_MENTION_RE = re.compile(r"(?:\b(?:и|или|про|о|навык|скилл|команда|and|or)\b|[, +&])[ :]*$", re.I)
_WF_SLASH_ALIASES: dict[str, str] = {"uc": "ultracode"}
# A slash token MENTIONED in a list or a pasted table row is not an invocation. The only leading workflow slash in
# 712 real conversations (2026-11-10) was exactly that: "/boost и /teamwork<TAB>Спавнят рой субагентов ...".
_WF_SLASH_MENTION_RE = re.compile(r"^[ \t]*(?:и|или|and|or|,|\+|&)\s*/[a-z]", re.I)


def _extract_workflow_slash_modes(text: str) -> tuple[list[str], str]:
    """Leading/trailing workflow slash tokens -> (modes, text without them).

    `/goal доведи тесты до зелёного` -> (["goal"], "доведи тесты до зелёного"); `/goal /boost X` -> (["goal", "boost"],
    "X"); a bare `/schedule` keeps the word (["schedule"], "schedule") so Stage 0 never turns empty. `grill-me` is
    normalized to `grill_me`; v6.8: `/uc` is the short alias of `/ultracode` (-> ["ultracode"]).
    """
    s = text or ""
    m = _WF_SLASH_LEAD_RE.match(s)
    if m and ("\t" in s.split("\n", 1)[0] or _WF_SLASH_MENTION_RE.match(s[m.end():])):
        return [], s
    rest = s[m.end():] if m else s
    tokens = _WF_SLASH_TOKEN_RE.findall(m.group(0)) if m else []
    trailing = _WF_SLASH_TRAIL_RE.search(rest)
    if trailing:
        prefix = rest[:trailing.start()]
        same_line = prefix.rsplit("\n", 1)[-1]
        tail_lines = rest[trailing.start():]
        if "\t" not in same_line + tail_lines and not _WF_TRAIL_MENTION_RE.search(same_line.rstrip()):
            tokens.extend(_WF_SLASH_TOKEN_RE.findall(trailing.group(0)))
            rest = prefix
    modes: list[str] = []
    for tok in tokens:
        low = str(tok).lower().replace("-", "_")
        mode = _WF_SLASH_ALIASES.get(low) or low
        if mode not in modes:
            modes.append(mode)
    rest = rest.strip()
    return modes, (rest if rest else " ".join(tokens))


_S0_FENCE_RE = re.compile(r"(```|~~~)[^\n]*\n.*?(?:\n[ \t]*\1[^\n]*|\Z)", re.S)
_S0_INLINE_FENCE_RE = re.compile(r"```[^`\n]{1,4000}```")
_S0_TRACEBACK_RE = re.compile(
    r"Traceback \(most recent call last\):.*?(?:\n(?=\S)[^\n]*(?:Error|Exception|Interrupt|Exit)\b[^\n]*|\Z)", re.S
)
_S0_STACK_LINE_RE = re.compile(r"^[ \t]*(?:at\s+[\w$.<>\[\]]+\s*\(.*?:\d+:\d+\)|File\s+\".*?\",\s+line\s+\d+.*)$", re.M)
_S0_HTML_BLOCK_RE = re.compile(r"<([a-zA-Z][\w:-]{0,30})(?:\s[^<>]{0,500})?>.*?</\1\s*>", re.S)
_S0_TAG_LINE_RE = re.compile(r"^[ \t]*</?[a-zA-Z][\w:-]*(?:\s[^<>\n]*)?/?>[ \t]*$", re.M)
_S0_BLOCKQUOTE_RE = re.compile(r"^[ \t]*>.*$", re.M)
_S0_FWD_RE = re.compile(
    r"\[\d{1,2}\.\d{1,2}\.\d{2,4}[^\]\n]{0,40}\]|(?:Переслано от|Пересланное сообщение|Forwarded from|Forwarded message)",
    re.I,
)
_S0_DUMP_RE = re.compile(
    r"\bSLIDE\s+\d{1,3}\s*/\s*\d{1,3}\b|={2,}\s*FULL\s+EXTRACTED|\bPAGE\s+\d{1,4}\s*/\s*\d{1,4}\b|\[\s*(?:страница|page)\s+\d+\s*\]",
    re.I,
)
_S0_LONG_QUOTE_RE = re.compile(r"«[^«»]{60,}»|\"[^\"\n]{60,}\"|“[^“”]{60,}”|„[^„“”]{60,}[“”]")
_S0_FILE_EXTS = r"pdf|docx?|pptx?|xlsx?|csv|tsv|mp4|mov|mkv|webm|avi|mp3|wav|m4a|ogg|flac|png|jpe?g|webp|gif|heic|svg|epub|txt|md|json|zip|rar|7z|html?"
_S0_WIN_FILE_RE = re.compile(
    r"(?:file:///)?(?<![A-Za-z0-9])[A-Za-z]:[\\/](?:[^\\/:*?\"<>|\r\n]{1,80}[\\/])*[^\\/:*?\"<>|\r\n]*?\.(" + _S0_FILE_EXTS + r")(?![a-z0-9])",
    re.I,
)
_S0_UNIX_FILE_RE = re.compile(r"(?<![\w:/.])(?:~|\.{1,2})?/(?:[\w.\-]{1,80}/)+[\w.\-]*?\.(" + _S0_FILE_EXTS + r")\b", re.I)
_S0_WIN_DIR_RE = re.compile(r"(?:file:///)?(?<![A-Za-z0-9])[A-Za-z]:[\\/](?:[^\\/:*?\"<>|\r\n]{1,60}[\\/])*[^\s\\/:*?\"<>|\r\n]*")
_S0_URL_RE = re.compile(r"https?://[^\s<>\"')]+|\b[a-z0-9][a-z0-9.-]{1,50}\.(?:ru|com|online|ai|org|net|io|dev|me|br)(?:/[^\s<>\"')]*)?", re.I)
_S0_URL_DOMAIN_WORDS: tuple[tuple[Any, str], ...] = (
    (re.compile(r"(?:^|[/.@])(?:t\.me|telegram\.me|telegram\.org)(?:[/?#]|$)", re.I), "телеграм"),
    (re.compile(r"docs\.google\.com/spreadsheets", re.I), "гугл таблица"),
    (re.compile(r"docs\.google\.com", re.I), "гугл докс"),
    (re.compile(r"drive\.google\.com", re.I), "гугл диск"),
    (re.compile(r"disk\.yandex\.|yadi\.sk", re.I), "яндекс диск"),
)
_S0_INTRO_DISCOURSE_RE = re.compile(r"^\s*(?:смотри|смотрите|слушай|слушайте|короче|кстати|вообще)\s*,\s*", re.I)
_S0_FILE_TOKEN_RE = re.compile(r"__file_ext_([a-z0-9]+)__|__path__|__url__")
_STATUS_ACK_RE = re.compile(
    r"(?:\bдиск[аеу]?\s+[cdefцд]\b.*\b(?:почист\w*|очист\w*|освобод\w*|нет\s+проблем))"
    r"|(?:\b(?:тут|здесь)\s+нет\s+проблем\b)"
    r"|(?:^\s*(?:мы|я)\s+(?:сейчас\s+|уже\s+|кстати\s+|сами\s+)*(?:почист\w*|очист\w*|перезапуст\w*|опубликовал\w*|отправил\w*|подписал\w*|сделал\w*)\b)",
    re.I,
)
_MAX_PLAN_RE = re.compile(
    r"\b(?:claude|клод\w*|клауд\w*|opus|опус\w*|effort|эффорт\w*)[\s=-]*max\b|(?<![a-z0-9_.])-e\s+max\b|\bmax\s*(?:20x|5x|plan|план\w*|подписк\w*|effort)\b",
    re.I,
)

_IMPERATIVE_WORDS = (
    r"(?:сделай|сделайте|делай|найди|найдите|напиши|пиши|допиши|перепиши|посмотри|посмотрите|глянь|проверь|проверьте|"
    r"покажи|собери|запусти|запускай|открой|прочитай|прочти|переведи|разбери|дожми|нарисуй|вырежи|запиши|сверь|"
    r"убери|прожарь|подбери|оживи|сконвертируй|конвертируй|вытащи|достань|извлеки|упакуй|посчитай|рассчитай|"
    r"объясни|расскажи|сравни|переименуй|подними|дообогати|обогати|почини|исправь|поправь|скинь|пришли|отправь|"
    r"опубликуй|выложи|сгенерируй|сгенерь|создай|подготовь|составь|оформи|сократи|перескажи|суммаризируй|"
    r"проанализируй|оцени|выбери|ранжируй|отранжируй|классифицируй|добавь|удали|замени|обнови|настрой|установи|"
    r"скачай|загрузи|выгрузи|сохрани|запомни|поищи|ищи|пробей|узнай|отредактируй|отредачь|подредачь|вычитай|"
    r"почисти|очисти|склей|смонтируй|озвучь|транскрибируй|расшифруй|переделай|доделай|реализуй|внедри|встрой|"
    r"интегрируй|помоги|подскажи|скажи|ответь|напомни|запланируй|поставь|распиши|опиши|придумай|предложи|"
    r"оптимизируй|ускорь|отладь|задеплой|разверни|перезапусти|останови|включи|выключи|прогони|сверстай|нарежь|"
    r"обрежь|залей|верни|вспомни|прикинь|распознай|заполни|адаптируй|сгруппируй|отсортируй|"
    # v6.4: owner imperatives that were missing and demoted real commands to context ("изучи", "разработай", "проведи")
    r"изучи|исследуй|разработай|проведи|используй|юзай|проапдейти|апдейтни|доработай|допили|запили|прикрути|"
    r"разберись|вникни|продумай|спроектируй|протестируй|перенеси|подключи|учти|"
    # v6.4-w2: "спроси карбон ...", "перепроверь карбоном ..." are orders too
    r"спроси|спросите|перепроверь|"
    r"make|create|write|find|search|show|check|look|open|read|translate|summari[sz]e|analy[sz]e|build|run|fix|"
    r"generate|draft|review|compare|explain|convert|extract|send|post|publish|deploy|list|add|remove|update|rename)"
)
_IMPERATIVE_RE = re.compile(r"(?<![а-яёa-z0-9_-])" + _IMPERATIVE_WORDS + r"(?![а-яёa-z0-9_-])", re.I)
_REQUEST_CUE_RE = re.compile(
    r"\?|(?<![а-яё])(?:можно ли|можешь|сможешь|нужно|надо|хочу|давай|пожалуйста|please|can you|could you)(?![а-яё])",
    re.I,
)
_TRANSFORM_VERB_RE = re.compile(
    r"(?<![а-яё])(?:переведи|перевести|translate|перескажи|суммаризируй|summari[sz]e|сократи|сожми|проанализируй|"
    r"analy[sz]e|вычитай|отредактируй|отредачь|подредачь|почисти|очисти|исправь ошибки|проверь факты|фактчек\w*|"
    r"fact-?check|proofread|clean up|прокомментируй|объясни)(?![а-яё])",
    re.I,
)
_PAST_NARRATIVE_RE = re.compile(
    r"(?<![а-яё])(?:вчера|позавчера|раньше|ранее|на прошлой неделе|в прошлый раз|давно|утром делал\w*)(?![а-яё])|"
    r"(?<![а-яё])(?:делал|делала|делали|сделал|сделала|сделали|был|была|было|были|писал|написал|собрал|собирал|отправил)"
    r"(?![а-яё]).*(?:всё ок|все ок|готово|сделано|норм|получилось|вышло)",
    re.I,
)

_NEG_VERBS = (
    r"(?:дела\w*|сдела\w*|созда\w*|пиш\w*|писа\w*|напиш\w*|использ\w*|юза\w*|трога\w*|запуска\w*|запуст\w*|шл\w*|"
    r"отправ\w*|присыла\w*|публику\w*|опублику\w*|генер\w*|рису\w*|вызыва\w*|открыва\w*|предлага\w*|добавля\w*|"
    r"включа\w*|тащ\w*|трат\w*|ищи|иска\w*)"
)
_NEG_CLAUSE_RE = re.compile(
    r"(?:(?<![а-яё])не\s+(?:надо\s+|нужно\s+|стоит\s+|будем\s+|хочу\s+)?" + _NEG_VERBS + r"\s+"
    r"|(?<![а-яё])не\s+(?:надо|нужно|нужен|нужна|нужны|стоит)\s+"
    r"|(?<![а-яё])не\s+через\s+"
    r"|(?<![а-яё])без\s+"
    r"|(?<![а-яё])кроме\s+"
    r"|\b(?:don'?t|do\s+not|never)\s+(?:make|create|write|use|run|send|post|build|generate|touch|call)?\s*"
    r"|\bwithout\s+|\bexcept\s+"
    r"|\bnot\s+(?=(?:a|an|the|any|via|through|with|in|on)\s))"
    r"([^,.;!?\n—–]{2,55})",
    re.I,
)
_NEG_STOP_SPLIT_RE = re.compile(
    r"\s+(?:и\s+не|а|но|однако|зато|вместо|instead|but|and\s+not|затем|потом|сначала|лучше)(?![а-яёa-z])"
    r"|\s+и\s+(?=" + _IMPERATIVE_WORDS + r"(?![а-яёa-z]))",
    re.I,
)
_NEG_POSTFIX_RE = re.compile(
    r"(?<![а-яёa-z0-9_-])([а-яёa-z][а-яёa-z0-9-]{2,30})\s+не\s+(?:трогай|трогаем|меняй|меняем|используй|нужн\w*|надо)(?![а-яё])",
    re.I,
)

# OOS detectors (applied on the sanitized positive intent; overridden by concrete domain anchors)
_META_STEMS = (
    "субагент", "сабагент", "агентами", "оркестр", "опус", "opus", "фейбл", "fable", "сонет", "sonnet", "haiku",
    "астр", "astra", "кодекс", "codex", "гемини", "джемини", "gemini", "карбон", "carbon", "аргон", "argon",
    "подписк", "ультр", "ultra", "выжиг", "выжим", "выжечь", "параллел", "распараллел", "рой", "роя", "рою", "роем", "роями", "рои",
    "swarm", "сварм", "воркер", "worker", "слот", "effort", "эффорт", "лимит", "базе", "работай", "работаем", "делаем",
    "делай", "запускай", "погнали", "продолжай", "давай", "сразу", "причем", "тоже", "полностью", "целиком",
    "максимум", "максимальн", "реализуй", "доделай", "дорабатывай", "доработай", "харнес", "harness", "моделями",
    "моделью", "ультре", "оркестрируй", "всем", "везде",
)
_PLAN_STATUS_RE = re.compile(
    r"(?<![а-яё])(?:в\s+план[еау]?|в\s+списке|в\s+тз|в\s+роадмап\w*|учт[её]н\w*|учл[иа]?|уже\s+есть|тоже\s+есть|"
    r"уже\s+(?:сделан\w*|готов\w*|добавлен\w*|внесен\w*|внесён\w*))(?![а-яё])",
    re.I,
)
_AGENT_META_RE = re.compile(
    r"(?<![а-яё])(?:почему|зачем)\s+ты(?![а-яё])"
    r"|(?<![а-яё])ты\s+(?:же\s+)?(?:не\s+)?(?:все\s+|всё\s+|точно\s+|уже\s+|правильно\s+|сам\s+)?(?:[а-яё]+\s+){0,2}?"
    r"(?:наш[её]л|нашла|сделал|использовал|уч[её]л|решил|проверил|посмотрел|видел|забыл|пропустил|понял|запустил|прочитал|учитывал)(?![а-яё])"
    r"|(?<![а-яё])(?:кажется|по-моему|похоже|видимо)\s*,?\s+ты(?![а-яё])",
    re.I,
)
_TEXTBOOK_FORM_RE = re.compile(
    r"(?<![а-яё])(?:объясни|расскажи|в\s+ч[её]м\s+разница|чем\s+отлича\w+|разниц\w+\s+между|сравни|почему|зачем|"
    r"что\s+такое|как\s+работает|как\s+устроен\w*|какая|какой|какое|какие|сколько|напиши|посчитай|переименуй|"
    r"исправь\s+опечатк\w*|выравнивание\s+отступов|настройки\s+логирования|поменяй\s+таймаут|разверни\s+этот\s+однострочник|"
    r"покажи|сделай\s+git|разбери\s+архитектуру|есть\s+ли\s+(?:тут|здесь)\s+баг|explain|what\s+is|how\s+does|write\s+a)(?![а-яё])",
    re.I,
)
_CS_TOPIC_RE = re.compile(
    r"(?<![а-яёa-z0-9_])(?:tcp|udp|http|dns|deadlock\w*|дедлок\w*|mutex\w*|мьютекс\w*|race\s+condition|python|питон\w*|"
    r"javascript|typescript|golang|rust|sql|regex\w*|регулярк\w*|регулярн\w+\s+выражен\w*|алгоритм\w*|"
    r"бинарн\w+\s+поиск\w*|сортировк\w*|рекурси\w*|факториал\w*|массив\w*|цикл\w*|функци\w*|переменн\w*|"
    r"опечатк\w*|отступ\w*|логирован\w*|таймаут\w*|однострочник\w*|словар\w*|"
    r"indexerror|keyerror|typeerror|valueerror|exception|float|int|указател\w*|квантован\w*|bf16|fp8|fp16|q8_0|q4_k\w*|"
    r"gguf|вес(?:ов|а)|лицензи\w*|apache[\w.-]*|mit|gpl\w*|git|коммит\w*|ветк\w*|rebase|merge|диск[аеу]?|"
    r"свободн\w+\s+мест\w*|rtx|gpu|cpu|vram|пропускн\w+\s+способн\w*|сложност\w*|кэш\w*|cache|баг\w*|кода?)(?![а-яёa-z0-9_])",
    re.I,
)
_DOMAIN_NOUN_RE = re.compile(
    r"(?<![а-яё])(?:пост\w*|стать[яиюе]\w*|письм\w*|текст\w*|през\w*|слайд\w*|ролик\w*|видео\w*|картинк\w*|"
    r"изображен\w*|оффер\w*|курс\w*|урок\w*|лид\w*|клиент\w*|сделк\w*|канал\w*|чат\w*|бот\w*|сайт\w*|лендинг\w*|"
    r"скилл?\w*|навык\w*)(?![а-яё])",
    re.I,
)
_SKILL_QUESTION_RE = re.compile(r"(?<![а-яё])(?:какой|какие|есть\s+ли)\s+(?:у\s+нас\s+)?(?:скилл?\w*|навык\w*)", re.I)
_READ_VERB_RE = re.compile(
    r"(?<![а-яё])(?:прочитай|прочти|открой|вытащи|извлеки|распознай|сконвертируй|конвертируй|заполни|read|open|extract|parse)(?![а-яё])",
    re.I,
)
_EXT_TO_SKILL = {
    "pdf": "pdf", "docx": "docx", "doc": "docx", "pptx": "pptx", "ppt": "pptx", "xlsx": "xlsx", "xls": "xlsx", "csv": "xlsx",
}


def _ws(text: str) -> str:
    return " ".join((text or "").split())


def _match_bracket(text: str, start: int, limit: int = 20000) -> int:
    """Return index of the bracket closing text[start] (JSON-aware strings), or -1."""
    pairs = {"{": "}", "[": "]"}
    stack = [pairs[text[start]]]
    i = start + 1
    end = min(len(text), start + limit)
    in_str = False
    while i < end:
        ch = text[i]
        if in_str:
            if ch == "\\":
                i += 2
                continue
            if ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch in pairs:
            stack.append(pairs[ch])
        elif ch in "}]":
            if not stack or ch != stack[-1]:
                return -1
            stack.pop()
            if not stack:
                return i
        i += 1
    return -1


def _strip_json_blobs(text: str) -> tuple[str, int]:
    out: list[str] = []
    i = 0
    n = 0
    L = len(text)
    while i < L:
        ch = text[i]
        if ch in "{[" and re.match(r"[\{\[]\s*[\"\{\[]", text[i : i + 8]):
            j = _match_bracket(text, i)
            if j > 0:
                blob = text[i : j + 1]
                if len(blob) > 40 and re.search(r"\"[^\"\n]{1,60}\"\s*:", blob):
                    out.append(" ")
                    n += 1
                    i = j + 1
                    continue
        out.append(ch)
        i += 1
    return "".join(out), n


def _is_instruction_sentence(s: str) -> bool:
    return bool(_IMPERATIVE_RE.search(s) or _REQUEST_CUE_RE.search(s))


def _split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?…])\s+|\n+", text)
    return [p.strip() for p in parts if p and p.strip()]


def _parse_scoped_negations(text: str) -> tuple[str, list[str]]:
    """Return (positive_text, negated_clauses) for RU/EN scoped negations ("не делай X", "без X", "кроме X", "don't X")."""
    if not text:
        return "", []
    spans: list[tuple[int, int, str]] = []
    pos = 0
    guard = 0
    while guard < 12:
        guard += 1
        m = _NEG_CLAUSE_RE.search(text, pos)
        if not m:
            break
        raw_clause = m.group(1)
        sm = _NEG_STOP_SPLIT_RE.search(raw_clause)
        if sm:
            raw_clause = raw_clause[: sm.start()]
        end = m.start(1) + len(raw_clause)
        clause = raw_clause.strip(" -:\"'«»()")
        if len(clause) >= 2:
            spans.append((m.start(), end, clause))
        pos = max(end, m.start() + 1)
    for m in _NEG_POSTFIX_RE.finditer(text):
        if not any(a <= m.start() < b for a, b, _ in spans):
            spans.append((m.start(), m.end(), m.group(1)))
    if not spans:
        return text, []
    spans.sort()
    out: list[str] = []
    last = 0
    for a, b, _ in spans:
        if a < last:
            continue
        out.append(text[last:a])
        out.append(" ")
        last = b
    out.append(text[last:])
    return _ws("".join(out)), [c for _, _, c in spans]


def _content_tokens(text_norm: str) -> list[str]:
    toks = []
    for w in WORD_RE.findall(text_norm):
        if w.isdigit() or re.fullmatch(r"[\d.,]+", w):
            continue
        if w in STOP_WORDS or w in CONVERSATIONAL_ONLY_WORDS or w in NEGATION_TOKENS:
            continue
        if len(w) < 3 and w not in KEEP_SHORT_TOKENS:
            continue
        toks.append(w)
    return toks


def _detect_oos_reason(pos_norm: str, has_imperative: bool) -> str:
    """Candidate OOS reason (confirmed later against domain anchors). Empty string = not OOS."""
    if not pos_norm.strip():
        return "empty_intent_after_sanitize"
    if is_conversational_only(pos_norm):
        return "conversational_or_continuation_turn"
    content = _content_tokens(pos_norm)
    if not content:
        return "conversational_or_continuation_turn"
    if not has_imperative and "?" not in pos_norm and _STATUS_ACK_RE.search(pos_norm):
        return "conversational_or_continuation_turn"
    meta_n = sum(1 for t in content if any(t.startswith(ms) for ms in _META_STEMS))
    if meta_n >= 1 and meta_n / max(1, len(content)) >= 0.7:
        return "meta_orchestration_directive"
    if _PLAN_STATUS_RE.search(pos_norm) and "?" in pos_norm and not has_imperative:
        return "plan_status_question"
    if _AGENT_META_RE.search(pos_norm) and not has_imperative:
        return "agent_meta_question"
    if (
        _TEXTBOOK_FORM_RE.search(pos_norm)
        and _CS_TOPIC_RE.search(pos_norm)
        and not _DOMAIN_NOUN_RE.search(pos_norm)
        and not _SKILL_QUESTION_RE.search(pos_norm)
    ):
        return "textbook_cs_or_generic_coding"
    return ""


# ---------------------------------------------------------------------------
# v6.4 Stage 0: forwarded / pasted post -> owner tail (the instruction) + post body (the TOPIC of the instruction)
# ---------------------------------------------------------------------------
_S0_FWD_HEADER_RE = re.compile(r"\[\d{1,2}\.\d{1,2}\.\d{2,4}[^\]\n]{0,40}\]\s*[^:\n]{0,80}:[ \t]*")
_S0_FWD_FROM_LINE_RE = re.compile(
    r"(?:Переслано от|Пересланное сообщение|Forwarded from|Forwarded message)[^\n:]{0,80}:?[ \t]*", re.I
)
_S0_MEDIA_TAG_RE = re.compile(
    r"\[\s*\d+\s*(?:фото|видео|аудио|голосов\w*|файл\w*|документ\w*|photos?|videos?|files?)\s*\]", re.I
)
_S0_SENT_SPLIT_RE = re.compile(r"(?<=[.!?…])\s+")
_S0_MD_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+\S|handoff|^\s*(?:##|\*\*)\s*(?:задача|контекст|цель)", re.I | re.M)
_OWNER_LEAD_FILLER = (
    r"(?:(?:и|а|ну|так|вот|плюс|ещ[её]|также|кстати|короче|слушай|смотри|важно|только|заодно|теперь|потом|ок|окей|"
    r"давай)[\s,:;—–-]+){0,3}"
)
_OWNER_IMPER = (
    r"(?:изучи|исследуй|разработай|проведи|используй|юзай|проапдейти|апдейтни|обнови|доработай|допили|запили|прикрути|"
    r"встрой|внедри|интегрируй|сделай|создай|напиши|добавь|собери|проверь|глянь|посмотри|разбери|разберись|вникни|"
    r"проанализируй|оцени|сравни|продумай|спроектируй|реализуй|протестируй|запусти|прогони|найди|поищи|перенеси|"
    r"подключи|адаптируй|переделай|перепиши|улучши|прокачай|объясни|скажи|ответь|переведи|сохрани|запомни|учти|помоги|"
    r"подскажи|почини|исправь|поправь|настрой|установи|подготовь|оформи|опиши|придумай|предложи|вытащи|достань|"
    r"посчитай|покажи|сгенерируй|сгенерь|нарисуй|смонтируй|озвучь|выложи|опубликуй|отправь|пришли|скинь)"
)
_OWNER_MODAL = r"(?:надо|нужно|хочу|можешь|сможешь|можно\s+ли|а\s+можно|можно|есть\s+ли|есть\s+же|давай)"
_FWD_OWNER_LEAD_RE = re.compile(
    r"^\s*" + _OWNER_LEAD_FILLER + r"(?:(?P<imp>" + _OWNER_IMPER + r")|(?P<modal>" + _OWNER_MODAL + r"))(?![а-яёa-z])",
    re.I,
)
_OWNER_IMPER_ANY_RE = re.compile(r"(?<![а-яёa-z])" + _OWNER_IMPER + r"(?![а-яёa-z])", re.I)
_FWD_OWNER_META_RE = re.compile(
    r"(?<![а-яёa-z])(?:скилл?\w*|навык\w*|skill\w*|фейбл\w*|fable|клод\w*|claude|опус\w*|opus|астр[аеуоы]\w*|astra|"
    r"ро[йеяю]\w*|субагент\w*|сабагент\w*|конфиг\w*|роутер\w*|харнес\w*|harness|подписк\w*|кодекс\w*|codex|"
    r"у\s+нас|у\s+меня|мне|мой|моей|мою|мои|моих|моего|нам|наш\w*|тебе|ты|туда|сюда|такой\s+же|такую\s+же|так\s+же|"
    r"как\s+(?:он|она|оно|это)\s+сделан\w*)(?![а-яёa-z])",
    re.I,
)
_INFO_QUESTION_RE = re.compile(
    r"(?<![а-яё])(?:просто\s+)?(?:скажи|ответь|подскажи|объясни|расскажи|напомни)(?![а-яё])|"
    r"(?<![а-яё])(?:сколько|какой|какая|какие|какое|что\s+такое|как\s+(?:лучше|обычно|правильно)|почему|зачем)(?![а-яё])",
    re.I,
)
_OWNER_PERSONAL_RE = re.compile(
    r"(?<![а-яёa-z])(?:у\s+нас|у\s+меня|мне|мой|моей|мою|мои|моих|моего|нам|наш\w*|ты|тебе|сам|сами)(?![а-яёa-z])", re.I
)
# The owner instruction refers to the forwarded/pasted post ("изучи как он сделан", "такой же", "встроить туда это")
_TOPIC_REF_RE = re.compile(
    r"(?<![а-яёa-z])(?:изуч\w*|исследу\w*|разбер\w*|вникни|глянь|посмотри|прочитай|почитай|такой\s+же|такую\s+же|"
    r"такое\s+же|такие\s+же|так\s+же|аналог\w*|как\s+(?:он|она|оно|они|это|тут|здесь|там)\s+(?:сделан\w*|устроен\w*|работает)|"
    r"(?:туда|сюда|в\s+него|в\s+не[её])\s+это|встро\w*|внедр\w*|интегрир\w*|проапдейт\w*|обнов\w*|доработ\w*|"
    r"по\s+(?:этому\s+)?(?:гайду|посту|статье|материалу|описанию)|из\s+(?:него|поста|статьи|этого)|отсюда|"
    r"это|этот|эту|этого|этой|этим|такое|такой)(?![а-яёa-z])",
    re.I,
)


def _first_alpha_is_lower(s: str) -> bool:
    m = re.search(r"[A-Za-zА-Яа-яЁё]", s)
    return bool(m and m.group(0).islower())


def _is_owner_directive(unit: str) -> bool:
    """Owner instruction addressed to the assistant: leads with an informal imperative, or a modal cue + owner/meta
    vocabulary, or a short personal question ("а у нас такое есть?")."""
    u = (unit or "").strip()
    if not u:
        return False
    # Short infinitive orders are common beneath pasted posts ("интегрировать к нам").
    if len(u) <= 220 and re.match(r"^(?:интегрировать|встроить|подключить|установить)\b", u, re.I) and _v69_integrate_order(_norm(u)):
        return True
    m = _FWD_OWNER_LEAD_RE.match(u)
    if m and m.group("imp"):
        return True
    if m and m.group("modal") and (_FWD_OWNER_META_RE.search(u) or u.rstrip().endswith("?")):
        return True
    return len(u) <= 160 and u.rstrip().endswith("?") and bool(_OWNER_PERSONAL_RE.search(u))


def _is_owner_continuation(unit: str) -> bool:
    """Non-directive owner line that elaborates an instruction ("важно именно фейбл 5.2 используй",
    "конфиг это всё, от роутера ... до памяти")."""
    u = (unit or "").strip()
    if not u or len(u) > 400:
        return False
    if _first_alpha_is_lower(u) and _FWD_OWNER_META_RE.search(u):
        return True
    if len(u) <= 220 and _OWNER_PERSONAL_RE.search(u) and _FWD_OWNER_META_RE.search(u):
        return True
    return len(u) <= 220 and bool(_OWNER_IMPER_ANY_RE.search(u) and _FWD_OWNER_META_RE.search(u))


def _split_owner_tail(body: str) -> tuple[str, str]:
    """Split a forwarded/pasted region into (post_text, owner_tail).

    The owner's instruction comes AFTER the post: find the bottom-most owner directive in the last units (sentences),
    keep everything below it (short trailing lines are the owner's elaboration), then climb up through directive /
    continuation units. The tail must start with a directive. Returns (body, "") when no owner tail is found.
    """
    units: list[str | None] = []
    for ln in (body or "").splitlines():
        st = ln.strip()
        if not st:
            units.append(None)
            continue
        parts = [x.strip() for x in _S0_SENT_SPLIT_RE.split(st) if x.strip()]
        units.extend(parts or [st])
    real = [i for i, u in enumerate(units) if u]
    if not real:
        return body, ""
    d = -1
    below_chars = 0
    for pos in range(len(real) - 1, max(-1, len(real) - 9), -1):
        u = units[real[pos]] or ""
        if _is_owner_directive(u):
            d = pos
            break
        below_chars += len(u)
        if below_chars > 600 or len(u) > 320:
            break
    if d < 0:
        return body, ""
    top = d
    while top - 1 >= 0:
        u = units[real[top - 1]] or ""
        if _is_owner_directive(u) or _is_owner_continuation(u):
            top -= 1
            continue
        break
    while top <= d and not _is_owner_directive(units[real[top]] or ""):
        top += 1
    tail_units = [units[i] or "" for i in real[top:]]
    post_units = [units[i] or "" for i in real[:top]]
    return "\n".join(post_units), "\n".join(tail_units)


def _text_units(text: str) -> list[str]:
    out: list[str] = []
    for ln in (text or "").splitlines():
        st = ln.strip()
        if st:
            out.extend(x.strip() for x in _S0_SENT_SPLIT_RE.split(st) if x.strip())
    return out


# v6.9 (R2): a connector the owner types between a lead directive and the pasted post ("и это", "вот это:", a bare link)
_S0_HEAD_CONNECTOR_RE = re.compile(
    r"^(?:(?:и|а|вот|ещ[её]|также|плюс|и\s+ещ[её])\s+)?(?:это|этот|эту|эти|вот|ещ[её]|так\w*)?[\s:.,!?…—–-]*$"
    r"|^(?:__url__(?:\s+[\wа-яё.-]+){0,3}\s*)+[\s:.,!?…—–-]*$",
    re.I,
)


def _split_owner_head(post_text: str) -> tuple[str, str]:
    """v6.9 (R2): (owner_head, post_body) of a header-less pasted region.

    The owner often writes the order ABOVE the paste ("можешь это к нам интегрировать? <link>\\nи это\\n<post>") and
    a second remark below it. `_split_owner_tail` keeps only the bottom remark, so the lead order used to vanish into the
    topic. A head is taken only when the very first unit is an owner directive; it absorbs further short directives
    and connectors ("и это", a bare link) and stops at the first unit of the post itself.
    """
    units = _text_units(post_text)
    if len(units) < 2 or len(units[0]) > 220 or not _is_owner_directive(units[0]):
        return "", post_text
    head = [units[0]]
    for u in units[1:5]:
        if (_is_owner_directive(u) and len(u) <= 220) or _S0_HEAD_CONNECTOR_RE.match(u):
            head.append(u)
            continue
        break
    body = units[len(head) :]
    if not body or sum(len(x) for x in body) < 120:
        return "", post_text
    return "\n".join(head), "\n".join(body)


def _topic_digest(topic: str, budget: int = 360) -> str:
    """Compact topic for the ONNX / RouterV6 / FRIDA windows: the post lead + its domain anchors (HOT_TRIGGER keywords
    found anywhere in the post, e.g. `veoseebot`, `genjutsu`, `cinecode`)."""
    t = _ws(topic)
    if not t:
        return ""
    tn = _norm(t)
    anchors: list[str] = []
    for h_idx, (kws, _sk, _h) in enumerate(HOT_TRIGGERS):
        if h_idx in _HOT_CONTEXT_ONLY_IDX:
            continue
        got = 0
        for kw in kws:
            k = _norm(kw).strip()
            if len(k) >= 4 and _has_word_prefix(tn, k):
                anchors.append(k)
                got += 1
                if got >= 3:
                    break
    anchor_str = ", ".join(list(dict.fromkeys(anchors))[:8])
    lead_budget = max(140, budget - len(anchor_str) - 12)
    lead = t[:lead_budget]
    if len(t) > lead_budget:
        cut = lead.rfind(" ")
        lead = lead[: cut if cut > 80 else lead_budget] + "…"
    return _ws(f"{lead} [тема: {anchor_str}]" if anchor_str else lead)


def _unwrap_forwarded(region: str) -> str:
    out = _S0_FWD_HEADER_RE.sub("\n", region or "")
    out = _S0_FWD_FROM_LINE_RE.sub("\n", out)
    return _S0_MEDIA_TAG_RE.sub(" ", out)


def _clean_topic_text(topic: str) -> str:
    """Positive topic text: drop the post author's own negations ("без долгих промптов") without turning them into the
    owner's scoped negations; normalize whitespace."""
    t = _ws(_S0_MEDIA_TAG_RE.sub(" ", topic or ""))
    if not t:
        return ""
    pos_t, _author_negations = _parse_scoped_negations(t)
    return _ws(pos_t)


def extract_stage0_intent(raw_query: str) -> dict[str, Any]:
    """Stage 0: separate the user's imperative `intent_text` from pasted payload + parse scoped negations.

    Strips system/metadata blocks, fenced code, inline JSON, HTML/XML, stack traces, blockquotes, forwarded chat
    headers, slide/PDF dumps and long quotes; replaces file paths with `__file_ext_<ext>__`; keeps the first & last
    instruction lines (<= ~450 chars). Lexical triggers + ONNX run ONLY on the (positive) intent text.
    """
    raw = raw_query or ""
    s = _S0_QUOTE_TOKEN_RE.sub("", raw[:STAGE0_MAX_INPUT])
    kinds: list[str] = []

    # v6.9 (R1): an artifact comment -> the owner's comments only; the artifact basename is optional topic context.
    # Runs BEFORE the wrapper strip so the `<USER_REQUEST>` tag still bounds the last comment.
    s2, artifact_names = _condense_artifact_comments(s)
    s2, artifact_marked = _pop_artifact_topic_marks(s2)
    artifact_names = list(dict.fromkeys(artifact_names + artifact_marked))[:4]
    if artifact_names or s2 != s:
        kinds.append("artifact_comment")
    s = s2

    s2 = _strip_agy_wrappers(s)  # v6.4-w2: also USER_SETTINGS_CHANGE / truncated / orphaned wrappers
    if s2 != s.strip():
        kinds.append("system_blocks")
    s = s2
    # v6.4-w3: leading `/goal` `/boost` `/teamwork` `/grill-me` `/plan` `/schedule` are harness switches, not intent words
    explicit_slash_modes, s2 = _extract_workflow_slash_modes(s)
    if explicit_slash_modes:
        kinds.append("workflow_slash")
        s = s2

    file_exts: list[str] = []

    def _file_sub(m: re.Match) -> str:
        ext = m.group(1).lower()
        ext = {"jpeg": "jpg", "htm": "html"}.get(ext, ext)
        file_exts.append(ext)
        return f" __file_ext_{ext}__ "

    s2 = _S0_WIN_FILE_RE.sub(_file_sub, s)
    s2 = _S0_UNIX_FILE_RE.sub(_file_sub, s2)
    s2 = _S0_WIN_DIR_RE.sub(" __path__ ", s2)
    if s2 != s:
        kinds.append("file_paths")
    s = s2
    def _url_sub(m: re.Match) -> str:
        u = m.group(0)
        mg = re.search(r"(?:github|gitlab)\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)", u, re.I)
        if mg:
            return f" __url__ {mg.group(1)} {mg.group(2)} "
        # v6.6 (E2): keep the informative part of a link's domain as words before the URL is erased
        # (t.me -> "телеграм", Google Drive / Docs -> "гугл диск" / "гугл докс", Yandex Disk -> "яндекс диск").
        for dom_rx, dom_words in _S0_URL_DOMAIN_WORDS:
            if dom_rx.search(u):
                return f" __url__ {dom_words} "
        return " __url__ "

    s2 = _S0_URL_RE.sub(_url_sub, s)
    if s2 != s:
        kinds.append("urls")
    s = _S0_INTRO_DISCOURSE_RE.sub("", s2)

    for rx, kind in (
        (_S0_FENCE_RE, "code_fence"),
        (_S0_INLINE_FENCE_RE, "code_fence"),
        (_S0_TRACEBACK_RE, "stack_trace"),
        (_S0_STACK_LINE_RE, "stack_trace"),
    ):
        s2 = rx.sub("\n", s)
        if s2 != s and kind not in kinds:
            kinds.append(kind)
        s = s2

    s2, n_json = _strip_json_blobs(s)
    if n_json:
        kinds.append("json")
    s = s2

    s2 = _S0_HTML_BLOCK_RE.sub(lambda m: " " if len(m.group(0)) > 40 else m.group(0), s)
    s2 = _S0_TAG_LINE_RE.sub(" ", s2)
    if s2 != s:
        kinds.append("html_xml")
    s = s2

    # Dump regions (forwarded chats, slide/PDF dumps) run to the end; rescue a trailing short instruction paragraph.
    # However, if the user pasted a forwarded Telegram message at the very beginning (`len(head.strip()) < 25`) without
    # a slide/PDF dump marker, strip ONLY the `[DD.MM.YYYY HH:MM] Sender:` prefix and `[ N фото ]` tags so the actual
    # task inside the forwarded message (e.g. "[02.11.2026 14:54] Colleague: icons on the landing page shifted...") is preserved!
    # v6.4: a forwarded/pasted post is the TOPIC of the owner's command, never the command itself. The owner's own
    # lines (after the post, or before it) are the instruction; the post body goes to `topic_text` (positive only:
    # the post author's "без X" / "не нужно Y" are NOT the owner's scoped negations).
    topic_raw = ""
    dump_pos = []
    has_slide_dump = bool(_S0_DUMP_RE.search(s))
    fwd_m = _S0_FWD_RE.search(s)
    for rx in (_S0_DUMP_RE, _S0_FWD_RE):
        m = rx.search(s)
        if m:
            dump_pos.append(m.start())
    if dump_pos:
        p = min(dump_pos)
        head, tail = s[:p], s[p:]
        if fwd_m is not None and not has_slide_dump:
            body = _unwrap_forwarded(tail)
            post_text, owner_tail = _split_owner_tail(body)
            head_s = head.strip()
            leading_owner_imp = bool(head_s and (_is_owner_directive(head_s) or _IMPERATIVE_RE.search(head_s)))
            if owner_tail and post_text.strip():
                topic_raw = post_text
                s = (head.rstrip() + "\n" + owner_tail) if head_s else owner_tail
                kinds.append("forwarded_topic")
            elif owner_tail or len(head_s) < 25 or (leading_owner_imp and len(body.strip()) <= 500):
                # The forwarded message itself is the task (or a short colleague/family request beneath an owner lead imperative).
                s = head + " " + body
                kinds.append("forwarded_unwrapped")
            else:
                # The owner wrote the instruction BEFORE the forward: head = instruction, post = topic.
                topic_raw = body
                s = head
                kinds.append("forwarded_topic")
        else:
            rescued = ""
            paras = [x.strip() for x in re.split(r"\n\s*\n", tail) if x.strip()]
            if len(paras) >= 2:
                last_para = paras[-1]
                if (
                    len(last_para) <= 300
                    and not _S0_DUMP_RE.search(last_para)
                    and not _S0_FWD_RE.search(last_para)
                    and _is_instruction_sentence(last_para)
                ):
                    rescued = last_para
            s = head + "\n" + rescued
            kinds.append("forwarded_or_dump")

    # v6.4: header-less pasted post + the owner's trailing instruction that refers to it ("...\nсделай такой же скилл").
    # Conservative: long narrative (no Markdown sections / handoffs), short owner tail with a topic reference or a
    # skill build/update cue, and the pasted part itself is not the owner's own multi-command spec.
    if (
        not topic_raw
        and "forwarded_or_dump" not in kinds
        and "artifact_comment" not in kinds  # v6.9: artifact comments are all the owner's own words
        and len(s) >= 450
        and not _S0_MD_HEADING_RE.search(s)
    ):
        post_text, owner_tail = _split_owner_tail(s)
        post_units = _text_units(post_text) if owner_tail else []
        if (
            owner_tail
            and len(post_text) >= max(300, 2 * len(owner_tail))
            and (_TOPIC_REF_RE.search(owner_tail) or _SKILL_BUILD_RE.search(_norm(owner_tail)))
            and sum(1 for u in post_units if _is_owner_directive(u)) <= 1
            # the owner's own long message talks to the assistant in 1st/2nd person ("мне нужно", "ты", "у нас")
            and sum(1 for u in post_units if _OWNER_PERSONAL_RE.search(re.sub(r"(?i)(?<![а-яё])сами?(?![а-яё])", " ", u))) <= 1
        ):
            # v6.9 (R2): the owner's order ABOVE the paste ("можешь это к нам интегрировать? <link> и это") is the
            # owner's instruction too, not the first lines of the post
            owner_head, post_body = _split_owner_head(post_text)
            topic_raw = post_body if owner_head else post_text
            s = f"{owner_head}\n{owner_tail}" if owner_head else owner_tail
            kinds.append("pasted_topic")
            if owner_head:
                kinds.append("owner_head")

    s2 = _S0_BLOCKQUOTE_RE.sub(" ", s)
    if s2 != s:
        kinds.append("blockquote")
    s = s2
    s2 = _S0_LONG_QUOTE_RE.sub(" «…» ", s)
    if s2 != s:
        kinds.append("long_quote")
    s = s2

    # Instruction + ':' + payload (translate/summarize/fact-check/clean ...), or any ':' followed by a long dump
    # (excluding Markdown section headings like `### HANDOFF:` or `## Задача:` so multi-section handoffs keep their body).
    lines = [ln.strip() for ln in s.splitlines()]
    lines = [ln for ln in lines if ln]
    kept: list[str] = []
    i = 0
    while i < len(lines):
        ln = lines[i]
        if ":" in ln and not ln.lstrip().startswith("#") and "handoff" not in ln.lower():
            head_part, _, after = ln.partition(":")
            rest_after = after.strip() + " " + " ".join(lines[i + 1 :])
            if _TRANSFORM_VERB_RE.search(head_part) and len(rest_after.strip()) >= 20:
                kept.append(head_part.strip() + ":")
                tail_lines = lines[i + 1 :]
                if tail_lines and len(tail_lines[-1]) <= 300 and _is_instruction_sentence(tail_lines[-1]) and len(tail_lines) >= 2:
                    kept.append(tail_lines[-1])
                kinds.append("instruction_payload")
                i = len(lines)
                break
            if len(rest_after.strip()) >= 600 and _is_instruction_sentence(head_part) and i == 0:
                if not topic_raw and _TOPIC_REF_RE.search(head_part):
                    # v6.4: "изучи этот гайд и обнови скилл: <payload>" -> the payload is the topic, not noise
                    topic_raw = rest_after
                kept.append(head_part.strip() + ":")
                tail_lines = lines[i + 1 :]
                if tail_lines and len(tail_lines[-1]) <= 300 and _is_instruction_sentence(tail_lines[-1]) and len(tail_lines) >= 2:
                    kept.append(tail_lines[-1])
                kinds.append("instruction_payload")
                i = len(lines)
                break
        kept.append(ln)
        i += 1
    lines = kept

    text = _ws(" ".join(lines))
    if len(text) > INTENT_MAX_CHARS:
        instr_lines = [ln for ln in lines if _is_instruction_sentence(ln)]
        first = ""
        last = ""
        if instr_lines:
            first = instr_lines[0][:300]
            if len(instr_lines) >= 2:
                last = instr_lines[-1][:150]
        else:
            first = text[:300]
            last = text[-150:]
        text = _ws(f"{first} {last}" if last and last != first else first)[:INTENT_MAX_CHARS]
        kinds.append("long_text")

    # Sentence roles: drop past-tense narrative, demote non-instruction context when an instruction exists.
    sentences = _split_sentences(text)
    has_instr = any(_is_instruction_sentence(x) for x in sentences)
    instr_parts: list[str] = []
    ctx_parts: list[str] = []
    dropped: list[str] = []
    for sent in sentences:
        if not has_instr or _is_instruction_sentence(sent) or len(sentences) == 1:
            instr_parts.append(sent)
        elif _PAST_NARRATIVE_RE.search(sent):
            dropped.append(sent)
        else:
            ctx_parts.append(sent)
    if dropped:
        kinds.append("past_narrative")

    instruction_text = _ws(" ".join(instr_parts))
    context_text = _ws(" ".join(ctx_parts))
    intent_text = _ws(f"{instruction_text} {context_text}")

    pos_instr, neg_a = _parse_scoped_negations(instruction_text)
    pos_ctx, neg_b = _parse_scoped_negations(context_text)
    negated = neg_a + neg_b
    positive_intent_text = _ws(f"{pos_instr} {pos_ctx}")

    negated_stems: list[str] = []
    for cl in negated:
        for t in tokenize_query(cl, max_tokens=8):
            if t in NEGATION_TOKENS:
                continue
            st = _stem(t)
            if st not in negated_stems:
                negated_stems.append(st)

    pos_norm = _norm(_S0_FILE_TOKEN_RE.sub(" ", positive_intent_text))
    has_imperative = bool(_IMPERATIVE_RE.search(pos_norm))
    oos_candidate = _detect_oos_reason(pos_norm, has_imperative)
    if not oos_candidate and negated and not has_imperative and len(_content_tokens(pos_norm)) <= 1:
        oos_candidate = "conversational_or_continuation_turn"
    if (
        not oos_candidate
        and negated
        and _INFO_QUESTION_RE.search(pos_norm)
        and not _BUILD_ACTION_RE.search(pos_norm)
        and not _SKILL_BUILD_RE.search(pos_norm)
    ):
        # v6.4: "не делай презентацию, просто скажи сколько слайдов обычно в питче" — the action is forbidden and
        # what remains is a knowledge question. FRIDA cannot see this (it accepts manus-slides at fit 0.84).
        oos_candidate = "negated_action_info_question"
    if explicit_slash_modes and oos_candidate in ("conversational_or_continuation_turn", "empty_intent_after_sanitize"):
        # v6.4-w3: `/goal продолжай` is an order to the harness, never small talk to drop
        oos_candidate = ""

    # v6.4: the forwarded/pasted post is the topic. ONNX / RouterV6 / FRIDA see the owner's words FIRST, then a compact
    # topic digest; lexical scoring reads the full (positive) topic separately in decide_skills.
    owner_positive_text = positive_intent_text
    # v6.4-w3: the owner's own words WITH their scoped negations ("без моего ок не правь", "без вопросов") — workflow
    # cues that are themselves negations are invisible in the positive text. Never contains the forwarded post.
    owner_raw_text = intent_text
    topic_text = _clean_topic_text(topic_raw) if topic_raw else ""
    topic_digest = _topic_digest(topic_text) if topic_text else ""
    topic_ref = bool(topic_text and _TOPIC_REF_RE.search(_ws(f"{pos_instr} {pos_ctx}")))
    if topic_digest:
        positive_intent_text = _ws(f"{positive_intent_text} {topic_digest}")
        intent_text = _ws(f"{intent_text} {topic_digest}")
    # v6.9 (R1): the decoded artifact basename is OPTIONAL topic context — an unreferenced topic (weak lexical weight,
    # never a topic winner / deterministic anchor), plus a short `[артефакт: ...]` digest for ONNX / FRIDA
    artifact_topic = _ws(" ".join(_artifact_topic_words(nm) for nm in artifact_names))
    topic_is_artifact = False
    if artifact_topic:
        art_digest = f"[артефакт: {artifact_topic}]"
        if not topic_text:
            topic_text = artifact_topic
            topic_is_artifact = True
        topic_digest = _ws(f"{topic_digest} {art_digest}")
        positive_intent_text = _ws(f"{positive_intent_text} {art_digest}")
        intent_text = _ws(f"{intent_text} {art_digest}")

    return {
        "raw_len": len(raw),
        "intent_text": intent_text,
        "instruction_text": pos_instr,
        "context_text": pos_ctx,
        "positive_intent_text": positive_intent_text,
        "owner_positive_text": owner_positive_text,
        "owner_raw_text": owner_raw_text,
        "explicit_slash_modes": explicit_slash_modes,
        "topic_text": topic_text,
        "topic_digest": topic_digest,
        "topic_ref": topic_ref,
        "topic_is_artifact": topic_is_artifact,
        "artifact_names": artifact_names,
        "artifact_topic": artifact_topic,
        "payload_stripped": bool(kinds),
        "payload_kinds": list(dict.fromkeys(kinds)),
        "file_exts": list(dict.fromkeys(file_exts)),
        "negated_clauses": negated,
        "negated_text": " ; ".join(negated),
        "negated_stems": negated_stems,
        "dropped_narrative": dropped,
        "has_imperative": has_imperative,
        "oos_candidate": oos_candidate,
    }


# ---------------------------------------------------------------------------
# v5.0 Stage 1 helpers — lexical scorer on intent text only (with fixed word boundaries)
# ---------------------------------------------------------------------------

_HOT_CONTEXT_ONLY_IDX: set[int] = set(range(_HOT_CONTEXT_ONLY_START, len(HOT_TRIGGERS)))
# v6.6: keys that collapse to one `_norm` form ("на чем" / "на чём") must not boost twice -> dedup in place, keep order
for _kws_d, _sk_d, _hint_d in HOT_TRIGGERS:
    _seen_d: set[str] = set()
    _uniq_d: list[str] = []
    for _kw_d in _kws_d:
        _k_d = _norm(_kw_d).strip()
        if _k_d and _k_d not in _seen_d:
            _seen_d.add(_k_d)
            _uniq_d.append(_kw_d)
    _kws_d[:] = _uniq_d
_SKILL_TEXT_CACHE: dict[int, list[tuple[str, str, str, str, str, str]]] = {}
_HOT_HINT_BY_SKILL: dict[str, str] = {}
for _kws_h, _sk_h, _hint_h in HOT_TRIGGERS:
    _HOT_HINT_BY_SKILL.setdefault(_sk_h, _hint_h)
# v6.4: bare generic words that some routing-table rows list as a skill trigger ("ревью" -> elephant-goldfish) and that
# the owner uses for ANY review/audit ("проведи ревью всей моей конфигурации") -> weak evidence only
_GENERIC_SINGLE_TRIGGERS = {
    "ревью", "review", "аудит", "audit", "анализ", "отчет", "проверка", "проверь",
    "кстати", "трек", "почта", "письмо", "встреча", "созвон",
}

# ---------------------------------------------------------------------------
# v6.4 context-dependent rules (word order / co-occurrence), applied inside `_score_lexical`
# ---------------------------------------------------------------------------
_V64_SKILL_NOUN = r"(?:скилл?\w*|skills?)"
_V64_SKILL_BUILD_VERB = (
    r"(?:разработ\w*|созда\w*|сдела\w*|напиш\w*|написа\w*|обнов\w*|проапдейт\w*|апдейт\w*|доработ\w*|дорабат\w*|"
    r"переработ\w*|пересобер\w*|пересобр\w*|встро\w*|встраива\w*|добав\w*|улучш\w*|прокача\w*|допил\w*|запил\w*|"
    r"апгрейд\w*|расшир\w*)"
)
# "разработай такой же скилл", "надо скилл обновить", "какой то скилл проапдейтить и встроить туда это"
_SKILL_BUILD_RE = re.compile(
    r"(?<![а-яёa-z0-9_-])" + _V64_SKILL_BUILD_VERB + r"(?:\s+(?!котор)[а-яёa-z0-9.-]+){0,4}?\s+" + _V64_SKILL_NOUN
    + r"(?![а-яёa-z0-9_-])|(?<![а-яёa-z0-9_-])" + _V64_SKILL_NOUN + r"(?:\s+(?!котор)[а-яёa-z0-9.-]+){0,3}?\s+"
    + _V64_SKILL_BUILD_VERB,
    re.I,
)
# "роем фейблов 5.2 по подпискам", "по пулу подписок Max 20x", "на ультра режиме с горячим кешем"
_POOL_SUBS_RE = re.compile(
    r"(?<![а-яёa-z])(?:по\s+подписк\w*|по\s+пулу\w*|пул\w*\s+подпис\w*|подписк\w*\s+(?:max|макс\w*|клод\w*|claude|ультр\w*)|"
    r"max\s*20x|max\s*5x|ультр\w*\s+режим\w*|на\s+ультр\w*|горяч\w+\s+к[еэ]ш\w*)",
    re.I,
)
_POOL_MODEL_RE = re.compile(
    r"(?<![а-яёa-z])(?:ро[йеяю]\w*|фейбл\w*|fable|опус\w*|opus|астр[аеуоы]\w*|astra|субагент\w*|сабагент\w*|клод\w*|"
    r"claude|кодекс\w*|codex|воркер\w*)(?![а-яёa-z])",
    re.I,
)
_POOL_SWARM_RE = re.compile(r"(?<![а-яёa-z])(?:ро[йеяю]\w*|swarm|сварм\w*|субагент\w*|сабагент\w*|воркер\w*|консилиум\w*)", re.I)
# Real headless-server OAuth trouble keeps `claude-server-auth` alive
_SERVER_AUTH_CUE_RE = re.compile(
    r"(?<![а-яёa-z0-9])(?:401|403|ssh|не\s+логин\w*|не\s+залогин\w*|разлогин\w*|залогин\w*|"
    r"слетел\w*\s+(?:токен|авториз|логин)\w*|токен\w*\s+слетел\w*|слетела?\s+авториз\w*|headless|setup-token|"
    r"сервер\w*|server|oauth|tmux|авториз\w*|login|логин\w*)(?![а-яёa-z0-9])",
    re.I,
)
_CLAUDE_POOL_CTX_RE = re.compile(
    r"(?<![а-яёa-z])(?:клод\w*|claude|фейбл\w*|fable|опус\w*|opus|субагент\w*|сабагент\w*|подписк\w*|слот\w*|sticky|"
    r"task-id|--resume|fable-subagent|opus-subagent)(?![а-яёa-z])",
    re.I,
)
_TG_OUTREACH_CUE_RE = re.compile(
    r"(?<![а-яёa-z])(?:тг|tg|telegram|телеграм\w*|телег\w*|telethon|рассылк\w*|разосл\w*|карусел\w*|аутрич\w*|"
    r"холодн\w+\s+(?:сообщен|письм)\w*)(?![а-яёa-z])",
    re.I,
)

# ---------------------------------------------------------------------------
# v6.4-w2 (2026-11-10, Wave 2): owner-order rules that FRIDA cannot judge on its own
# ---------------------------------------------------------------------------
_W2_B = r"(?<![а-яёa-z0-9_])"
_W2_E = r"(?![а-яёa-z0-9_])"
# Regression B: accounts / limits / slots / cooldowns of the Claude subscription pool -> claude-api, never config-health
# ("на каких аккаунтах клода лимиты" got config-health from Stage 2 while claude-api had score 72 / ONNX 0.98).
_POOL_LIMIT_CUE_RE = re.compile(
    _W2_B + r"(?:аккаунт\w*|акк(?:и|ов|ах|ам)?|слот\w*|лимит\w*|квот\w*|кулдаун\w*|cooldown\w*|util_?7d\w*|ротаци\w*|"
    r"rate[\s_-]?limit\w*|рейт[\s_-]?лимит\w*|pool[\s_-]?status|пул[\s_-]?статус\w*)" + _W2_E,
    re.I,
)
_CLAUDE_MODEL_CUE_RE = re.compile(
    _W2_B + r"(?:клод\w*|claude\w*|фейбл\w*|fable\w*|опус\w*|opus|sonnet|сонет\w*|max\s*20x|макс\s*20x?)" + _W2_E, re.I
)
_POOL_WORD_RE = re.compile(_W2_B + r"(?:пул\w*|pool)" + _W2_E, re.I)
_OTHER_POOL_CUE_RE = re.compile(
    _W2_B + r"(?:перплексит\w*|perplexity|pplx|кодекс\w*|codex|астр[аеуоы]\w*|astra|gpt\S*|гпт\w*|gemini\S*|гемини\w*|"
    r"джемини\w*|карбон\w*|carbon|аргон\w*|argon|грок\w*|grok|кими|kimi|дипсик\w*|deepseek)" + _W2_E,
    re.I,
)
_CONFIG_HEALTH_CUE_RE = re.compile(
    _W2_B + r"(?:конфиг\w*|конфигурац\w*|config-health|здоровь\w*|битые\s+ссылк\w*|битых\s+ссылок|вес\w*\s+промпт\w*|"
    r"mcp|settings\.json|харнес\w*|harness)" + _W2_E,
    re.I,
)
_PPLX_CUE_RE = re.compile(
    _W2_B + r"(?:перплексит\w*|perplexity|pplx|поищ\w*|источник\w*|веб[\s-]?поиск\w*|грок\w*|grok)" + _W2_E, re.I
)
_CALENDAR_CUE_RE = re.compile(
    _W2_B + r"(?:календар\w*|встреч\w*|созвон\w*|расписани\w*|митинг\w*|meet|zoom|зум\w*|gmail|почт\w*|письм\w*|"
    r"outlook|аутлук\w*|google|гугл\w*)" + _W2_E,
    re.I,
)
# Regression A: the owner asking about THEIR OWN memory system ("как работает мой мемори граф", "как устроена наша
# память") -> graph-memory (FRIDA reads it as a generic knowledge question). Not RAM / VRAM, not a memory WRITE.
_OWN_MEMORY_RE = re.compile(
    _W2_B + r"(?:мо[йяюеи]\w*|наш\w*)\s+(?:[а-яёa-z0-9-]+\s+){0,2}?(?:памят\w*|мемори\w*|memory\w*)" + _W2_E
    + r"|" + _W2_B + r"(?:памят\w*|мемори\w*|memory)\s+(?:граф\w*\s+)?(?:у\s+(?:меня|нас)|мо[йяюеи]\w*|наш\w*)" + _W2_E,
    re.I,
)
_MEMORY_HW_RE = re.compile(
    _W2_B + r"(?:видеокарт\w*|vram|gpu|cuda|озу|ram|оперативн\w*|диск\w*|ноут\w*|компьютер\w*|пк|swap|утечк\w*|"
    r"\d+\s*(?:гб|gb|мб|mb|тб|tb)|не\s+хватает|кончил\w*|забил\w*|переполн\w*)" + _W2_E,
    re.I,
)
_MEMORY_WRITE_RE = re.compile(_W2_B + r"(?:запомни\w*|сохрани\w*|запиши\w*|занеси\w*|положи\w*|добавь\w*)" + _W2_E, re.I)
# Gemini 4 Carbon / Argon + other model families (cross-model councils, "прогони фейблами и карбоном")
_MODEL_FAMILY_RE = re.compile(
    r"(?<![а-яёa-z0-9_])(?:"
    r"(?P<carbon>gemini[\s_-]*4[\s_-]*(?:carbon|карбон\w*)|карбон(?:а|у|ом|е|ы|ов|ам|ами|ах)?|carbon)|"
    r"(?P<argon>gemini[\s_-]*4[\s_-]*(?:argon|аргон\w*)|аргон(?:а|у|ом|е|ы|ов|ам|ами|ах)?|argon)|"
    r"(?P<fable>фейбл\w*|fable(?:-subagent)?)|(?P<opus>опус\w*|opus(?:-subagent)?)|(?P<sonnet>сонет\w*|sonnet)|"
    r"(?P<astra>астр[аеуоы]\w*|astra|gpt[\s_-]*6\w*|гпт\w*|кодекс\w*|codex(?:-subagent)?)|"
    r"(?P<gemini>гемини\w*|джемини\w*|gemini)|(?P<kimi>кими|kimi)|(?P<deepseek>дипсик\w*|deepseek)|(?P<grok>грок\w*|grok)"
    r")(?![а-яёa-z0-9_])",
    re.I,
)
# Any explicit USE of a named external model ("спроси карбон", "проверь карбоном", "через аргон", "консилиум с ...")
_EXT_MODEL_USE_CUE_RE = re.compile(
    _W2_B + r"(?:карбоном|аргоном|карбону|аргону|спрос\w*|узнай|втор\w+\s+мнени\w*|провер\w*|перепровер\w*|свер\w*|"
    r"прогон\w*|прогнать|запуст\w*|сравни\w*|консилиум\w*|ро[йяюеи]\w*|дебат\w*|кросс[\s-]?\w+|ревью|аудит\w*|"
    r"через\s+(?:gemini[\s_-]*4[\s_-]*)?(?:карбон|аргон|carbon|argon)\w*|с\s+помощью\s+(?:карбон|аргон)\w*|"
    r"используй|юзай|ask|review|compare|cross[\s-]?check|bridge\s+carbon)" + _W2_E,
    re.I,
)
# >= 2 model families + one of these = a swarm / council across models (agent-swarm)
_SWARM_RUN_CUE_RE = re.compile(
    _W2_B + r"(?:прогон\w*|прогнать|запуст\w*|консилиум\w*|ро[йяюеи]\w*|дебат\w*|совет\w*\s+модел\w*|"
    r"несколькими\s+моделями|(?:рас)?параллел\w*|кросс[\s-]?(?:ревью|провер\w*|верифик\w*|модел\w*)|сравни\w*|спрос\w*|"
    r"добав\w*\s+к\s+(?:текущему\s+)?ро[йяюеи]\w*|swarm|council)" + _W2_E,
    re.I,
)
_CROSS_REVIEW_CUE_RE = re.compile(
    _W2_B + r"(?:ревью|аудит\w*|консилиум\w*|кросс[\s-]?\w+|верифиц\w*|перепровер\w*|ро[йяюеи]\w*|дебат\w*)" + _W2_E,
    re.I,
)
# v6.4-w4: the cloud System One model named explicitly -> jev. FRIDA-Decisions predates Google `gemini-decision-1`
# ("проверь gemini decision на классификации писем": Stage 1 jev 70 vs gemini-3-pro 58, Stage 2 abstain), so its verdict
# is not evidence against the order. The bare abbreviation `gd1` stays a Stage-1 HOT trigger only.
_SYSTEM_ONE_MODEL_RE = re.compile(_W2_B + r"(?:gemini[\s_-]*decisions?(?:[\s_-]*(?:1|one|api))?|decisions[\s_-]*api)" + _W2_E, re.I)
CLAUDE_POOL_HINT = (
    "Лимиты, слоты и кулдауны пула Claude Max: живой статус — `@bridge pool-status` (слоты, util_7d, кулдауны, "
    "активный аккаунт); ротация аккаунтов, sticky `--account` + `--task-id` + `--resume` и вызов Opus 5.5 / Fable 5.2 — "
    "[claude-api](~/.gemini/config/skills/claude-api/SKILL.md)."
)


def _model_families(text_norm: str) -> set[str]:
    return {str(m.lastgroup) for m in _MODEL_FAMILY_RE.finditer(text_norm or "") if m.lastgroup}


def _claude_pool_limits(text_norm: str) -> bool:
    """Accounts / limits / slots / cooldowns of the Claude subscription pool (not Perplexity / Codex / TG accounts,
    not headless-server OAuth trouble)."""
    t = text_norm or ""
    if not _POOL_LIMIT_CUE_RE.search(t):
        return False
    claude = bool(_CLAUDE_MODEL_CUE_RE.search(t)) or bool(_POOL_WORD_RE.search(t) and not _OTHER_POOL_CUE_RE.search(t))
    return claude and not _SERVER_AUTH_CUE_RE.search(t) and not _TG_OUTREACH_CUE_RE.search(t)


def _own_memory_question(text_norm: str) -> bool:
    t = text_norm or ""
    return bool(_OWN_MEMORY_RE.search(t) and not _MEMORY_HW_RE.search(t) and not _MEMORY_WRITE_RE.search(t))


def _model_order_skills(text_norm: str) -> list[str]:
    """Skills an explicit order to run / ask named models calls for, most specific first:
    >= 2 model families + a run / council cue -> agent-swarm; Carbon / Argon actually USED -> multi-model-gateway."""
    t = text_norm or ""
    fam = _model_families(t)
    if not fam:
        return []
    out: list[str] = []
    if len(fam) >= 2 and _SWARM_RUN_CUE_RE.search(t):
        out.append("agent-swarm")
    if fam & {"carbon", "argon"} and _EXT_MODEL_USE_CUE_RE.search(t):
        out.append("multi-model-gateway")
    elif out:
        out.append("multi-model-gateway")
    return out


def _owner_order_skills(owner_norm: str) -> list[tuple[str, float]]:
    """(skill, keep-probability) for deterministic owner orders that survive any Stage-2 verdict (v6.4-w2)."""
    out: list[tuple[str, float]] = []
    if _own_memory_question(owner_norm):
        out.append(("graph-memory", 0.72))
    if _claude_pool_limits(owner_norm):
        out.append(("claude-api", 0.72))
    if _SYSTEM_ONE_MODEL_RE.search(owner_norm or ""):
        out.append(("jev", 0.66))
    for rank, nm in enumerate(_model_order_skills(owner_norm)):
        out.append((nm, 0.66 if rank == 0 else 0.5))
    # v6.9 (R2/R3): integrate external repos into our skills, routing / memory-update complaints, "в отложку"
    have = {nm for nm, _p in out}
    for nm, _pts, _tag, _strong, p_o in _v69_rule_orders(owner_norm):
        if p_o > 0 and nm not in have:
            out.append((nm, p_o))
            have.add(nm)
    return out


def _apply_v64_rule_credits(
    text_norm: str,
    scores: list[float],
    reasons: list[list[str]],
    hot: dict[str, str],
    strong: set[int],
    skill_name_to_idx: dict[str, int],
    skills: list[dict[str, Any]],
) -> None:
    """Positive v6.4 co-occurrence rules (run right after HOT_TRIGGERS)."""

    def _credit(name: str, pts: float, tag: str, mark_strong: bool) -> None:
        i_c = _resolve_skill_idx(name, skill_name_to_idx)
        if i_c is None:
            return
        eff = skills[i_c]["name"]
        scores[i_c] += pts
        reasons[i_c].append(tag)
        if mark_strong:
            strong.add(i_c)
            hint_c = _HOT_HINT_BY_SKILL.get(eff) or _HOT_HINT_BY_SKILL.get(name)
            if hint_c:
                hot.setdefault(eff, hint_c)

    if _SKILL_BUILD_RE.search(text_norm):
        _credit("skill-creator", 20.0, "rule:skill_build_or_update", True)
    if _POOL_SUBS_RE.search(text_norm) and _POOL_MODEL_RE.search(text_norm) and not _SERVER_AUTH_CUE_RE.search(text_norm):
        _credit("claude-api", 12.0, "rule:subscription_pool", False)
        if _POOL_SWARM_RE.search(text_norm):
            _credit("agent-swarm", 12.0, "rule:subscription_pool_swarm", False)
    # v6.4-w2 owner-order rules (any word order): pool limits, own memory system, named-model runs / councils
    if _claude_pool_limits(text_norm):
        _credit("claude-api", 20.0, "rule:claude_pool_limits", True)
        i_api = _resolve_skill_idx("claude-api", skill_name_to_idx)
        if i_api is not None:
            hot[skills[i_api]["name"]] = CLAUDE_POOL_HINT  # pool-status first, not the prompting guide
    if _own_memory_question(text_norm):
        _credit("graph-memory", 20.0, "rule:own_memory_system", True)
    for rank, nm in enumerate(_model_order_skills(text_norm)):
        _credit(nm, 20.0 if rank == 0 else 12.0, f"rule:model_order:{rank + 1}", True)


# ---------------------------------------------------------------------------
# v6.9 (2026-11-18): owner-order rules from the real-world decisions.jsonl forensics (R2 / R3). All run on `_norm` text.
# ---------------------------------------------------------------------------
_V69_INTEGRATE_VERB = (
    r"(?:интегрир\w*|интегрируй|встро\w*|встраива\w*|подключ\w*|добав\w*|установ\w*|затащ\w*|прикрут\w*|внедр\w*|"
    r"перенес\w*|утащ\w*|забер\w*|забира\w*)"
)
# "можешь это к нам интегрировать?", "интегрируй к нам", "к нам подключи", "добавь их к нам"
_V69_INTEGRATE_TO_US_RE = re.compile(
    _W2_B + _V69_INTEGRATE_VERB + r"(?:\s+[а-яёa-z0-9._-]+){0,3}?\s+к\s+нам" + _W2_E
    + r"|" + _W2_B + r"к\s+нам(?:\s+[а-яёa-z0-9._-]+){0,2}?\s+" + _V69_INTEGRATE_VERB + _W2_E,
    re.I,
)
# "установи эти репозитории", "подключи репозиторий", "интегрируй эти репо", "затащи с гитхаба"
_V69_INSTALL_REPOS_RE = re.compile(
    _W2_B + r"(?:установ\w*|постав\w*|подключ\w*|интегрир\w*|интегрируй|затащ\w*|добав\w*|склонир\w*|встро\w*)"
    r"(?:\s+[а-яёa-z0-9._-]+){0,2}?\s+(?:с\s+)?(?:репо(?:зитор\w*)?|github\w*|гитхаб\w*)" + _W2_E,
    re.I,
)
# what may be integrated: repos / tools / skills / MCP / plugins, or a pasted post / link referred to as "это / эти / их"
_V69_EXT_OBJECT_RE = re.compile(
    _W2_B + r"(?:репо(?:зитор\w*)?|github\w*|гитхаб\w*|скилл?\w*|навык\w*|skills?|инструмент\w*|тулз\w*|тул(?:ы|ов)?|"
    r"mcp|плагин\w*|библиотек\w*|фреймворк\w*|опенсорс\w*|open[\s-]?source|это|эти|этот|эту|их|такое|такие)" + _W2_E,
    re.I,
)
# ... but never a calendar entry, a contact, a CRM record or a chat member ("добавь это к нам в календарь")
_V69_INTEGRATE_NOT_RE = re.compile(
    _W2_B + r"(?:календар\w*|встреч\w*|созвон\w*|чат\w*|групп\w*|канал\w*|контакт\w*|клиент\w*|сделк\w*|срм|crm|"
    r"таблиц\w*|базу|базе|воронк\w*|офис\w*|команд\w*)" + _W2_E,
    re.I,
)
# "ты очень плохо роутишь скиллы", "криво роутит", "скиллы плохо подтягиваются"
_V69_ROUTING_COMPLAINT_RE = re.compile(
    _W2_B + r"(?:плохо|криво|неправильно|неверно|хреново|странно|ужасно|не\s+так)\s+(?:[а-яё]+\s+)?роут\w*" + _W2_E
    + r"|" + _W2_B + r"роут(?:ишь|ит|ят|ите|ил\w*)\s+(?:[а-яё]+\s+){0,2}?(?:скилл?\w*|навык\w*|skills?)" + _W2_E
    + r"|" + _W2_B + r"(?:скилл?\w*|навык\w*)\s+(?:[а-яё]+\s+){0,2}?(?:плохо|криво|неправильно|не\s+те)\s+"
    r"(?:роут\w*|подтягива\w*|подбира\w*|вызыва\w*)" + _W2_E,
    re.I,
)
# "кажется память тоже не апдейтится", "не обновляется память", "обновление памяти" (the mechanism, not "запомни X")
_V69_MEMORY_STALE_RE = re.compile(
    _W2_B + r"памят\w*\s+(?:[а-яё]+\s+){0,3}?не\s+(?:апдейт\w*|обновл\w*|пополня\w*|сохраня\w*|запомина\w*|"
    r"записыва\w*|подтягива\w*)" + _W2_E
    + r"|" + _W2_B + r"не\s+(?:апдейт\w*|обновля\w*|пополня\w*)\s+(?:[а-яё]+\s+)?памят\w*" + _W2_E
    + r"|" + _W2_B + r"(?:обновлени\w*|апдейт(?:ы|а|ов)?|апдейтит\w*|обновляет\w*|обновляют\w*)\s+(?:[а-яё]+\s+)?"
    r"памят\w*" + _W2_E,
    re.I,
)
# reverse a reference video into an HTML/GSAP re-creation checked by SSIM ("повтори видео в html", "reverse-any-video")
_V69_VIDEO_REVERSE_RE = re.compile(
    _W2_B + r"(?:reverse[\s_-]*any[\s_-]*video|ssim)" + _W2_E
    + r"|" + _W2_B + r"(?:повтори|воссозда\w*|пересобер\w*|пересобра\w*|сверста\w*|переведи|перенеси)\s+"
    r"(?:[а-яё]+\s+)?(?:видео|ролик\w*|рилс\w*|клип\w*|заставк\w*)\s+(?:[а-яё]+\s+)?в\s+(?:html|гсап|gsap|код)" + _W2_E,
    re.I,
)
# the TG channel's own word for a scheduled post ("в отложку", "отложка на завтра") vs generic scheduled publishing
_V69_OTLOZHKA_RE = re.compile(_W2_B + r"отложк\w*" + _W2_E, re.I)
_V69_SCHEDULED_POST_RE = re.compile(
    _W2_B + r"отложенн\w+\s+(?:[а-яё]+\s+)?(?:пост\w*|публикац\w*|сообщени\w*)" + _W2_E
    + r"|" + _W2_B + r"(?:отлож(?:и|ить)|запланиру\w*)\s+(?:[а-яё]+\s+)?(?:пост\w*|публикац\w*)" + _W2_E,
    re.I,
)
# Existing scanned letters / diplomas arranged on slides ("на отдельном слайде благодарности россыпью ... коллажом")
# is deck layout (manus-slides), never certificate issuance (cert-badge-factory).
_V69_CERT_WORD_RE = re.compile(
    _W2_B + r"(?:сертификат\w*|диплом\w*|благодарност\w*|благодарствен\w*|грамот\w*)" + _W2_E, re.I
)
_V69_DECK_CUE_RE = re.compile(
    _W2_B + r"(?:слайд\w*|през(?:а|у|е|ой|ы|ентаци\w*)|дек(?:а|у|е|ой)|коллаж\w*|россыпь\w*|россыпью|"
    r"в\s+полный\s+экран|полноэкран\w*)" + _W2_E,
    re.I,
)
_V69_LAYOUT_CUE_RE = re.compile(
    _W2_B + r"(?:упаков\w*|раскладк\w*|разлож\w*|вытащ\w*|скан\w*|отсканир\w*|по\s+2|по\s+два|вместе)" + _W2_E, re.I
)
_V69_CERT_ISSUE_RE = re.compile(
    _W2_B + r"(?:выпускник\w*|именн\w+|выда(?:й|ть|ч\w*|вать)|сгенерир\w*|accredible|open\s+badges|бейдж\w*|"
    r"участник\w*\s+(?:курс|обучен|воркшоп|вебинар)\w*|группе|по\s+списку|(?:сделай|создай|нарисуй|сверстай)\s+"
    r"(?:[а-яё]+\s+)?сертификат\w*)" + _W2_E,
    re.I,
)
# v7.6 (2026-11-27 forensics): live misroute & false-abstain rules
_V76_GPT_IMAGE_RE = re.compile(
    _W2_B + r"(?:(?:джпт|гпт|gpt)[\s_-]*(?:имейдж|имэйдж|image)\w*|gpt-image-2\.[56]|sunburst|перерису\w*\s+фото)" + _W2_E,
    re.I,
)
_V76_CODE_HOOK_RE = re.compile(
    _W2_B + r"(?:хук\w*\s+(?:защит\w*|претул\w*|роутер\w*|гард\w*|агент\w*|безопасност\w*)|"
    r"(?:исправ\w*|почин\w*|отключ\w*|настро\w*)\s+хук\w*|pretooluse|posttooluse|readonly-guard)" + _W2_E,
    re.I,
)
_V76_VIDEO_MKT_HOOK_RE = re.compile(
    _W2_B + r"(?:шортс\w*|shorts|рилс\w*|reels|реклам\w*|креатив\w*|виральн\w*)" + _W2_E,
    re.I,
)
_V76_GEO_LLM_RE = re.compile(
    _W2_B + r"(?:ллмк\w*|выдач\w+\s+(?:ии|нейросет\w*|llm|гпт|gpt|chatgpt)|"
    r"находят\s+продукт\w*\s+в\s+выдач\w*|поиск\w*\s+в\s+llm|ai\s+search|geo[\s-]*оптимизац\w*)" + _W2_E,
    re.I,
)
_V76_WRITE_POST_RE = re.compile(
    _W2_B + r"(?:напиш(?:и|ем|ите)|сочин(?:и|им)|наброса(?:й|ем)|сдела(?:й|ем)|подготов(?:ь|им))\s+(?:[а-яё]+\s+){0,2}?пост\w*" + _W2_E,
    re.I,
)
_V76_OTHER_PLATFORM_POST_RE = re.compile(
    _W2_B + r"(?:linkedin\w*|линкедин\w*|хабр\w*|habr|vc\.?ru|вц\.?ру|рбк|rbc|инст\w*|instagram|threads|тредс|bluesky|блюскай|твиттер\w*|twitter|vk|вк)" + _W2_E,
    re.I,
)
_V76_SERVER_CHECK_RE = re.compile(
    _W2_B + r"(?:заглян\w*\s+на\s+сервер\w*)" + _W2_E,
    re.I,
)
_V76_SLOP_RE = re.compile(_W2_B + r"(?:нейрослоп\w*|слопов\w*)" + _W2_E, re.I)
_V76_VISUAL_NOISE_RE = re.compile(
    _W2_B + r"(?:визуальн\w+\s+шум\w*|шум\w*\s+визуальн\w*|разны\w+\s+шрифт\w*|куч\w*\s+кнопок|перегруженн\w+\s+интерфейс\w*)" + _W2_E,
    re.I,
)
_V76_CHECK_MAIL_RE = re.compile(
    _W2_B + r"(?:(?:провер\w*|посмотр\w*|глян\w*)\s+(?:[а-яё]+\s+){0,2}?(?:письм\w*|почт\w*)|(?:пришл\w*|новы\w*)\s+письм\w*)" + _W2_E,
    re.I,
)
_V76_OTLOZHKA_CHANNEL_RE = re.compile(
    _W2_B + r"(?:отложк\w*|отложенн\w*\s+пост\w*|в\s+канал\w*|в\s+тг)" + _W2_E,
    re.I,
)
_V76_MAIL_CAL_CUE_RE = re.compile(
    _W2_B + r"(?:письм\w*|почт\w*|аутлук\w*|outlook\w*|календар\w*|встреч\w*)" + _W2_E,
    re.I,
)


# v6.9 (R2): keep-probability ceiling of a pasted topic's winner under an integration order — a Tier-B context line
# that sorts BELOW the owner's own 0.5 orders (skill-creator / harness-creator) and above the 0.45 Tier-B floor
_V69_TOPIC_DEMOTED_P = 0.48


def _v69_integrate_order(text_norm: str, has_url: bool = False) -> bool:
    """An order to integrate external repos / tools / a pasted post into OUR skills / harness (-> skill-manager)."""
    t = text_norm or ""
    if not t.strip():
        return False
    if re.fullmatch(r"(?:интегрировать|интегрируй|встроить|встрой|подключить|подключи)\s+к\s+нам[\s?!.,]*", t):
        return True  # the object is the preceding paste, not necessarily repeated as "это"
    if _V69_INSTALL_REPOS_RE.search(t):
        return True
    for m in _V69_INTEGRATE_TO_US_RE.finditer(t):
        if _V69_INTEGRATE_NOT_RE.search(t[m.start() : m.end() + 40]):
            continue
        if has_url or "__url__" in t or _V69_EXT_OBJECT_RE.search(t[max(0, m.start() - 60) : m.end() + 60]):
            return True
    return False


def _v69_certificates_on_slides(text_norm: str) -> bool:
    """Arranging EXISTING certificates / diplomas / thank-you letters on slides (never issuing new ones)."""
    t = text_norm or ""
    return bool(
        _V69_CERT_WORD_RE.search(t)
        and (_V69_DECK_CUE_RE.search(t) or _V69_LAYOUT_CUE_RE.search(t))
        and not _V69_CERT_ISSUE_RE.search(t)
    )


def _subscription_swarm_order(text: str) -> bool:
    return bool(_POOL_SUBS_RE.search(text) and _MODEL_FAMILY_RE.search(text)
                and (_POOL_SWARM_RE.search(text)
                     or re.search(r"\b(?:(?:рас)?параллел\w*|опусами|фейблами|parallel\w*)\b", text)))


def _v69_rule_orders(text_norm: str, has_url: bool = False) -> list[tuple[str, float, str, bool, float]]:
    """(skill, lexical credit, reason tag, strong, owner-order keep-probability) for the v6.9 rules; one row per skill
    (max credit / max probability win). A keep-probability of 0 means "lexical credit only, not an owner order"."""
    t = text_norm or ""
    if not t.strip():
        return []
    rows: list[tuple[str, float, str, bool, float]] = []
    if _subscription_swarm_order(t):
        rows.append(("ultracode", 18.0, "rule:subscription_swarm", True, 0.5))
    if _v69_integrate_order(t, has_url):
        rows += [
            ("skill-manager", 20.0, "rule:v69_integrate_external", True, 0.66),
            ("skill-creator", 14.0, "rule:v69_integrate_external", True, 0.5),
        ]
    # credits >= 18 (one rule's worth): the owner-order preservation pass keeps an order only with lex >= 18
    if _V69_ROUTING_COMPLAINT_RE.search(t):
        rows += [
            ("config-health", 20.0, "rule:v69_routing_complaint", True, 0.66),
            ("harness-creator", 18.0, "rule:v69_routing_complaint", True, 0.5),
            ("skill-creator", 18.0, "rule:v69_routing_complaint", True, 0.5),
        ]
    if _V69_MEMORY_STALE_RE.search(t):
        rows += [
            ("config-health", 20.0, "rule:v69_memory_stale", True, 0.66),
            ("harness-creator", 18.0, "rule:v69_memory_stale", True, 0.5),
            ("skill-creator", 18.0, "rule:v69_memory_stale", True, 0.45),
        ]
    if _V69_VIDEO_REVERSE_RE.search(t):
        rows += [
            ("hyperframes", 18.0, "rule:v69_video_reverse_html", True, 0.55),
            ("rea-video", 18.0, "rule:v69_video_reverse_html", True, 0.5),
        ]
    if _V69_OTLOZHKA_RE.search(t):
        rows += [
            ("tg-bot-publish", 22.0, "rule:v69_otlozhka", True, 0.66),
            ("postiz", 12.0, "rule:v69_otlozhka", False, 0.0),
        ]
    if _V69_SCHEDULED_POST_RE.search(t):
        rows += [
            ("tg-bot-publish", 22.0, "rule:v69_scheduled_post", True, 0.62),
            ("postiz", 16.0, "rule:v69_scheduled_post", True, 0.52),
        ]
    if _v69_certificates_on_slides(t) and _V69_DECK_CUE_RE.search(t):
        rows.append(("manus-slides", 18.0, "rule:v69_certificates_on_slides", True, 0.5))
    # v7.6 live forensics rules
    if _V76_GPT_IMAGE_RE.search(t):
        rows.append(("image-generation", 24.0, "rule:v76_gpt_image", True, 0.68))
    if _V76_CODE_HOOK_RE.search(t) and not _V76_VIDEO_MKT_HOOK_RE.search(t):
        rows += [
            ("harness-creator", 22.0, "rule:v76_code_hook", True, 0.66),
            ("config-health", 20.0, "rule:v76_code_hook", True, 0.60),
        ]
    if _V76_GEO_LLM_RE.search(t):
        rows.append(("geo-aeo-ru", 24.0, "rule:v76_geo_llm_search", True, 0.66))
    if _V76_WRITE_POST_RE.search(t) and not _V76_OTHER_PLATFORM_POST_RE.search(t):
        rows.append(("tg-post", 22.0, "rule:v76_tg_post_default", True, 0.62))
    if _V76_SERVER_CHECK_RE.search(t):
        rows += [
            ("server-health", 24.0, "rule:v76_server_check", True, 0.66),
            ("runbook", 18.0, "rule:v76_server_check", True, 0.52),
        ]
    if _V76_SLOP_RE.search(t):
        rows.append(("de-ai-ify", 56.0, "rule:v76_slop_tier_a", True, 0.70))
    if _V76_VISUAL_NOISE_RE.search(t):
        rows += [
            ("design-taste", 24.0, "rule:v76_visual_noise", True, 0.66),
            ("design-orchestrator", 20.0, "rule:v76_visual_noise", True, 0.56),
        ]
    if _V76_CHECK_MAIL_RE.search(t) and not _V66_OUTLOOK_CTX_RE.search(t) and not _V66_GMAIL_CTX_RE.search(t):
        rows += [
            ("use-spark", 20.0, "rule:v76_check_mail", True, 0.62),
            ("email-imap", 12.0, "rule:v76_check_mail", False, 0.0),
        ]
    best: dict[str, tuple[str, float, str, bool, float]] = {}
    for row in rows:
        prev = best.get(row[0])
        if prev is None:
            best[row[0]] = row
        else:
            best[row[0]] = (row[0], max(prev[1], row[1]), prev[2] if prev[1] >= row[1] else row[2], prev[3] or row[3],
                            max(prev[4], row[4]))
    return list(best.values())


def _apply_v69_rule_credits(
    text_norm: str,
    has_url: bool,
    scores: list[float],
    reasons: list[list[str]],
    hot: dict[str, str],
    strong: set[int],
    skill_name_to_idx: dict[str, int],
    skills: list[dict[str, Any]],
) -> None:
    """Positive v6.9 rules (run right after the v6.4 rules); a `strong` credit is a deterministic anchor (`rule:`)."""
    for name, pts, tag, mark_strong, _p in _v69_rule_orders(text_norm, has_url):
        i_c = _resolve_skill_idx(name, skill_name_to_idx)
        if i_c is None:
            continue
        eff = skills[i_c]["name"]
        scores[i_c] += pts
        reasons[i_c].append(tag)
        if mark_strong:
            strong.add(i_c)
            hint_c = _HOT_HINT_BY_SKILL.get(eff) or _HOT_HINT_BY_SKILL.get(name)
            if hint_c:
                hot.setdefault(eff, hint_c)


_MUSIC_CUE_RE = re.compile(
    _W2_B + r"(?:музык\w*|песн\w*|suno|суно|ace[\s-]?step|саундтрек\w*|мелоди\w*|вокал\w*|аудио[\s-]?трек\w*|сгенерир\w*\s+трек\w*|фонов\w+\s+музык\w*)" + _W2_E,
    re.I,
)
_DARK_MODE_APP_CUE_RE = re.compile(
    _W2_B + r"(?:dark[\s-]?mode|переключател\w*\s+тем\w*|т[её]мн\w+\s+(?:тем|режим)\w*|light\s*/\s*dark)" + _W2_E,
    re.I,
)
_SLACK_GIF_CUE_RE = re.compile(_W2_B + r"(?:slack|слак\w*|гиф\w*|gifs?|эмодзи\s+для\s+slack)" + _W2_E, re.I)
_CLAUDE_IN_HTML_CUE_RE = re.compile(_W2_B + r"(?:html|артефакт\w*|прототип\w*)" + _W2_E, re.I)
_LEGAL_TAX_CUE_RE = re.compile(_W2_B + r"(?:договор\w*|оферт\w*|152[\s-]?фз|гарант\w*|главбух\w*|претензи\w*|налог\w*|бухгалтер\w*)" + _W2_E, re.I)
_ADS_DESIGN_CUE_RE = re.compile(_W2_B + r"(?:cpc|cpm|ctr|cpa|рекламн\w+\s+кампани\w*|бенчмарк\w*\s+реклам\w*|верстк\w+\s+компонент\w*)" + _W2_E, re.I)
# ---------------------------------------------------------------------------
# v6.6 (2026-11-15): required anchors + conditional vetoes (30d audit, section 6b). All regexes run on `_norm` text.
# ---------------------------------------------------------------------------
# A narrow leaf skill without its own anchor in the owner's words is vetoed (one shared word of a foreign trigger
# phrase used to be enough: "стоит" -> ad-benchmarks-ru, "лимита" -> slack-gif-creator, "документы" -> invoice-organizer).
_V66_REQUIRED_ANCHORS = (
    ("dark-mode-add", _DARK_MODE_APP_CUE_RE),
    ("slack-gif-creator", _SLACK_GIF_CUE_RE),
    ("claude-in-html", _CLAUDE_IN_HTML_CUE_RE),
    ("ad-benchmarks-ru", re.compile(
        _W2_B + r"(?:cpc|cpm|ctr|cpl|cpa|бенчмарк\w*|накрут\w*|ботовод\w*|лид(?:а|у|ом|е|ы|ов|ам|ами|ах)?|"
        r"рекламн\w+\s+кампани\w*)" + _W2_E, re.I)),
    ("a11y-audit", re.compile(_W2_B + r"(?:a11y|wcag|accessib\w*|контраст\w*|доступност\w*|axe(?:-core)?)" + _W2_E, re.I)),
    ("invoice-organizer", re.compile(_W2_B + r"(?:инвойс\w*|invoices?|сч[её]т\w*|чек\w*|квитанц\w*)" + _W2_E, re.I)),
    ("article-pipeline", re.compile(_W2_B + r"(?:стат(?:ь\w*|ей|ейк\w*)|лонгрид\w*|articles?)" + _W2_E, re.I)),
    ("ai-news-bot", re.compile(_W2_B + r"(?:новост\w*|rss|news\w*|сборщик\w*)" + _W2_E, re.I)),
    ("serpapi", re.compile(_W2_B + r"(?:выдач\w*|serp\w*)" + _W2_E, re.I)),
    ("screencast-agent", re.compile(
        _W2_B + r"(?:скринкаст\w*|screencast\w*|screen\s+studio|зум\w*\s+к\s+клик\w*|запи\w+\s+(?:демо|экран)\w*|"
        r"демо[\s-]?ролик\w*|покажи\s+фичу\s+ролик\w*)" + _W2_E, re.I)),
    ("linkedin-comment-drafter", re.compile(
        _W2_B + r"(?:linkedin\w*|линкедин\w*|линкид\w*|коммент\w*\s+(?:под\s+|к\s+)?пост\w*)" + _W2_E, re.I)),
)
_V66_AWAY_CUE_RE = re.compile(
    _W2_B + r"(?:recap|где\s.{0,8}остановил\w*|пока\s+(?:меня|тебя)\s+не\s+было|while\s+you\s+were\s+away)", re.I
)
# Legal / tax wording -> marketing & design noise is never the answer (unless the owner names ads / design explicitly)
_V66_LEGAL_CTX_RE = re.compile(
    _W2_B + r"(?:нк\s+рф|гк\s+рф|ндс|усн|нпд|доверенност\w*|налог\w*|ст\.\s*\d+)" + _W2_E, re.I
)
_V66_LEGAL_NOISE_SKILLS = (
    "ad-benchmarks-ru", "frontend-design", "canvas-design", "github-import", "a11y-audit", "slack-gif-creator",
    "dark-mode-add", "claude-in-html", "citp-research-ru", "competitive-intelligence", "marketing-decisions-ru",
    "ai-marketing-stack-ru",
)
_V66_DESIGN_MKT_CUE_RE = re.compile(
    _W2_B + r"(?:дизайн\w*|макет\w*|верстк\w*|лендинг\w*|постер\w*|маркет\w*|реклам\w*|воронк\w*|конкурент\w*)" + _W2_E, re.I
)
_V66_CONFIG_WORD_RE = re.compile(_W2_B + r"(?:конфиг\w*|config\w*)" + _W2_E, re.I)
_V66_MARKETING_CUE_RE = re.compile(
    _W2_B + r"(?:маркет\w*|воронк\w*|конкурент\w*|кастдев\w*|custdev\w*|citp|глубинк\w*|глубинн\w+\s+интервью\w*|"
    r"battle[\s-]?cards?|батл[\s-]?карт\w*)" + _W2_E,
    re.I,
)
_V66_MARKETING_ONLY_SKILLS = ("citp-research-ru", "competitive-intelligence", "marketing-decisions-ru", "ai-marketing-stack-ru")
# Work mail (Outlook / "reply in thread") vs personal mail (Gmail)
_V66_OUTLOOK_CTX_RE = re.compile(_W2_B + r"(?:аутлук\w*|outlook\w*|рабоч\w+\s+почт\w*|в\s+ветке)" + _W2_E, re.I)
_V66_GMAIL_CTX_RE = re.compile(_W2_B + r"(?:gmail|гмейл\w*|личн\w+\s+почт\w*)" + _W2_E, re.I)
_V66_GOOGLE_OWN_RE = re.compile(_W2_B + r"(?:gmail|гмейл\w*|гугл\w*|google\w*|личн\w+\s+почт\w*)" + _W2_E, re.I)
_V66_IMAP_OWN_RE = re.compile(_W2_B + r"(?:imap|smtp|яндекс[\s.]?почт\w*|mail\.ru)" + _W2_E, re.I)
_V66_SPARK_OWN_RE = re.compile(_W2_B + r"(?:spark|спарк\w*)" + _W2_E, re.I)
# Emotional lead-in ("капец ...", "ты что ...", "а почему ты ...", "почему ты не ..."): the caller drops every candidate
# that has no deterministic support (applied in `decide_skills`, not here).
_V66_EMOTIONAL_LEAD_RE = re.compile(r"^\W*(?:капец|ты\s+что|а\s+почему\s+ты|почему\s+ты\s+не)" + _W2_E, re.I)


def _v66_named_in_text(skill_name: str, text_norm: str) -> bool:
    """True when the owner named the skill explicitly: its name, or the name with spaces / underscores for hyphens."""
    nm = _norm(skill_name).strip()
    if len(nm) < 3 or nm.split("-")[0] not in text_norm:
        return False
    for form in dict.fromkeys((nm, nm.replace("-", " "), nm.replace("-", "_"))):
        if re.search(r"(?<![а-яёa-z0-9_-])" + re.escape(form) + r"(?![а-яёa-z0-9_-])", text_norm):
            return True
    return False


def _v64_veto_skills(text_norm: str) -> set[str]:
    """False-friend vetoes across Claude pool, polysemous Russian words ('трек', 'кстати', 'слоты'), and narrow leaf skills."""
    veto: set[str] = set()
    if not text_norm.strip():
        return veto
    if re.search(r"\b(?:certum|сертум|signtool|ssl|подпиши\s+exe)\b", text_norm):
        veto.add("cert-badge-factory")
    pool = bool(_POOL_SUBS_RE.search(text_norm) and _POOL_MODEL_RE.search(text_norm))
    claude_ctx = bool(_CLAUDE_POOL_CTX_RE.search(text_norm))
    if (pool or claude_ctx) and not _SERVER_AUTH_CUE_RE.search(text_norm):
        veto.add("claude-server-auth")
    if not _TG_OUTREACH_CUE_RE.search(text_norm):
        veto.add("tg-carousel-outreach")  # v6.6: required anchor always, not only in the Claude context
    any_pool_limits = bool(
        _POOL_LIMIT_CUE_RE.search(text_norm)
        and (_CLAUDE_MODEL_CUE_RE.search(text_norm) or _POOL_WORD_RE.search(text_norm) or _OTHER_POOL_CUE_RE.search(text_norm))
    )
    if any_pool_limits and not _CONFIG_HEALTH_CUE_RE.search(text_norm):
        veto.add("config-health")
    if _claude_pool_limits(text_norm):
        if not _PPLX_CUE_RE.search(text_norm):
            veto.add("perplexity")
        if not _CALENDAR_CUE_RE.search(text_norm):
            veto.update(("google-workspace", "outlook-desktop"))
    # v6.5 30d empirical false-friend vetoes:
    if re.search(_W2_B + r"трек\w*" + _W2_E, text_norm) and not _MUSIC_CUE_RE.search(text_norm):
        veto.update(("ace-step", "suno"))
    if "/btw" not in text_norm and "btw" not in text_norm.split() and "side question" not in text_norm:
        veto.add("btw")
    if "/away" not in text_norm and "away-summary" not in text_norm and not _V66_AWAY_CUE_RE.search(text_norm):
        veto.add("away-summary")
    # v6.6 required anchors (dark-mode-add / slack-gif-creator / claude-in-html moved into the table)
    for v66_name, v66_anchor_re in _V66_REQUIRED_ANCHORS:
        if not v66_anchor_re.search(text_norm):
            veto.add(v66_name)
    if re.search(_W2_B + r"(?:инвойс\w*|квитанц\w*|чек\w*)" + _W2_E, text_norm) and "invoice-organizer" not in text_norm:
        veto.add("invoice-organizer")
    if _LEGAL_TAX_CUE_RE.search(text_norm) and not _ADS_DESIGN_CUE_RE.search(text_norm):
        veto.update(("ad-benchmarks-ru", "frontend-design"))
    # v6.6 conditional vetoes
    if _V66_LEGAL_CTX_RE.search(text_norm):
        if not _ADS_DESIGN_CUE_RE.search(text_norm) and not _V66_DESIGN_MKT_CUE_RE.search(text_norm):
            veto.update(_V66_LEGAL_NOISE_SKILLS)
        if not _V66_CONFIG_WORD_RE.search(text_norm):
            veto.add("config-health")
    if not _V66_MARKETING_CUE_RE.search(text_norm):
        veto.update(_V66_MARKETING_ONLY_SKILLS)
    outlook_ctx = bool(_V66_OUTLOOK_CTX_RE.search(text_norm))
    gmail_ctx = bool(_V66_GMAIL_CTX_RE.search(text_norm))
    if outlook_ctx and not gmail_ctx:
        if not _V66_GOOGLE_OWN_RE.search(text_norm):
            veto.add("google-workspace")
        if not _V66_IMAP_OWN_RE.search(text_norm):
            veto.add("email-imap")
        if not _V66_SPARK_OWN_RE.search(text_norm):
            veto.add("use-spark")
    if gmail_ctx and not outlook_ctx:
        veto.add("outlook-desktop")
    # v6.9 (R3): existing scanned certificates / diplomas / thank-you letters arranged on slides ("на отдельном слайде
    # благодарности россыпью ... можно коллажом") is deck layout, never certificate issuance
    if _v69_certificates_on_slides(text_norm):
        veto.add("cert-badge-factory")
    # v7.6 live forensics false-friend vetoes:
    if _V76_CODE_HOOK_RE.search(text_norm) and not _V76_VIDEO_MKT_HOOK_RE.search(text_norm):
        veto.update(("viral-shorts-playbook", "ai-creative-factory-ru"))
    if _V76_OTLOZHKA_CHANNEL_RE.search(text_norm) and not _V76_MAIL_CAL_CUE_RE.search(text_norm):
        veto.add("outlook-desktop")
    if _V76_WRITE_POST_RE.search(text_norm) and not _V76_OTHER_PLATFORM_POST_RE.search(text_norm):
        veto.add("content-creation")
    if _V76_SERVER_CHECK_RE.search(text_norm) and not re.search(
        _W2_B + r"(?:web-to-cli|оберн\w*\s+сайт|клиент\s+для\s+сайта|api\s+сайта)" + _W2_E, text_norm
    ):
        veto.add("web-to-cli")
    # v6.6 guard: a skill the owner named explicitly is never vetoed
    return {nm for nm in veto if not _v66_named_in_text(nm, text_norm)}


def _skill_texts(skills: list[dict[str, Any]]) -> list[tuple[str, str, str, str, str, str]]:
    key = id(skills)
    cached = _SKILL_TEXT_CACHE.get(key)
    if cached is not None and len(cached) == len(skills):
        return cached
    out = []
    for s in skills:
        nm = _norm(s["name"])
        out.append(
            (
                nm,
                nm.replace("-", " ").replace("_", " "),
                _norm(" | ".join(s.get("triggers", []))),
                _norm(s.get("pos_desc", "")),
                _norm(s.get("when", "")),
                _norm(" | ".join(s.get("triggers", [])[:6])),
            )
        )
    if len(_SKILL_TEXT_CACHE) > 4:
        _SKILL_TEXT_CACHE.clear()
    _SKILL_TEXT_CACHE[key] = out
    return out


# v6.6 (E2): upper bound of a single query stem's contribution to a skill's lexical score
_STEM_CONTRIB_CAP = 12.0
# v6.6-r2 (E1): a deterministic anchor with at least one rule's worth of honest lexical evidence survives a FRIDA abstain
# as Tier-B (one HOT rule = 18; the OOB-preservation pass uses the same 18).
ABSTAIN_DET_TIER_B_MIN_LEX = 18.0
# v6.6-r2: the Stage-2 branch thresholds of v6.5 re-expressed on the E2 lexical scale. Quantile mapping over 1485
# (query, skill) shortlist pairs of a 400-intent replay of decisions.jsonl (2026-11-15): "v6.5 lex >= T" selects the same
# share of pairs as "v6.6 lex_real >= T'". Without it the gray-zone (`review`) branch lost named / anchored skills whose
# capped lex fell just under the old numbers (installer-builder 45.96 < 48, max-messenger 54.98 < 55, manus 34 < 48).
S2_LEX_V65_40 = 24.0  # v6.5: 40 (26 % of pairs)
S2_LEX_V65_48 = 28.0  # v6.5: 48 (17 %)
S2_LEX_V65_50 = 31.0  # v6.5: 50 (15 %)
S2_LEX_V65_55 = 35.0  # v6.5: 55 (13 %)
S2_LEX_V65_70 = 45.0  # v6.5: 70 (7 %)
# v6.6 (E1): reason tags that mark a deterministic anchor on the owner's own words
_DET_REASON_PREFIXES = ("hot_trigger:", "name:", "trig_mw:")
_V66_EMO_LEAD_DEFAULT_RE = re.compile(r"^\s*(?:капец|ты\s+что|а\s+почему\s+ты|почему\s+ты\s+не)(?![а-яёa-z])", re.I)


def _det_anchor_indices(reasons: list[list[str]], strong: set[int]) -> set[int]:
    """v6.6 (E1) deterministic anchors: non-context HOT rule, exact skill name, exact trigger phrase of >= 2 words,
    or a curated co-occurrence rule that marks the skill `strong` (`rule:*`). Bag-of-words overlap, a bare generic
    word and a single-word trigger are NOT anchors; `ctx:` / `topic:` prefixed reasons are other people's words."""
    det: set[int] = set()
    for i, rs in enumerate(reasons):
        for r in rs:
            if r.startswith(_DET_REASON_PREFIXES) or (r.startswith("rule:") and i in strong):
                det.add(i)
                break
    return det


def _stems_with_open_flags(tokens: list[str]) -> list[tuple[str, bool]]:
    out: dict[str, bool] = {}
    for t in tokens:
        st = _stem(t)
        out[st] = out.get(st, False) or (st != t)
    return list(out.items())


def _expand_synonyms_v5(tokens: list[str], text_norm: str) -> tuple[list[tuple[str, bool]], list[tuple[str, bool]]]:
    base = _stems_with_open_flags(tokens)
    base_set = {st for st, _ in base}
    syn: dict[str, bool] = {}
    for cluster in SYNONYM_CLUSTERS:
        matched = False
        for phrase in cluster:
            p_norm = _norm(phrase).strip()
            if not p_norm:
                continue
            if " " in p_norm:
                if _has_word_prefix(text_norm, p_norm):
                    matched = True
                    break
            else:
                st = _stem(p_norm)
                if p_norm in tokens or st in base_set or _has_word_prefix(text_norm, p_norm):
                    matched = True
                    break
        if matched:
            for phrase in cluster:
                for w in WORD_RE.findall(_norm(phrase)):
                    if len(w) >= 2 and w not in STOP_WORDS:
                        st = _stem(w)
                        if st not in base_set:
                            syn[st] = syn.get(st, False) or (st != w)
    return base, list(syn.items())[:24]


def _score_lexical(
    text_norm: str,
    skills: list[dict[str, Any]],
    idf_map: dict[str, float],
    skill_name_to_idx: dict[str, int],
) -> tuple[list[float], list[list[str]], dict[str, str], set[int]]:
    n = len(skills)
    scores = [0.0] * n
    reasons: list[list[str]] = [[] for _ in range(n)]
    hot: dict[str, str] = {}
    strong: set[int] = set()
    if not text_norm.strip():
        return scores, reasons, hot, strong
    text_norm = _MAX_PLAN_RE.sub(lambda m: m.group(0).lower().replace("max", "maxplan"), text_norm)
    has_url = "__url__" in text_norm  # v6.9: "интегрируй к нам <link>" — the link is gone after the next line
    text_norm = _S0_FILE_TOKEN_RE.sub(" ", text_norm)
    text_norm_sp = re.sub(r"(?<=[a-zа-я0-9])_(?=[a-zа-я0-9])", " ", text_norm) if "_" in text_norm else text_norm
    toks = [t for t in tokenize_query(text_norm, max_tokens=18) if t not in NEGATION_TOKENS]
    base, syn = _expand_synonyms_v5(toks, text_norm_sp)
    texts = _skill_texts(skills)

    # Contour 1A: deterministic HOT_TRIGGERS (v6.4: a not-yet-installed target routes to its `fallbacks` parent)
    for h_idx, (keywords, skill_name, hint) in enumerate(HOT_TRIGGERS):
        # v6.6 (E2): matching keys are counted once per `_norm` form ("на чем" / "на чём" used to give 26 instead of 18)
        hits_kw = len({
            kn for kn in (_norm(kw).strip() for kw in keywords)
            if kn and (_has_word_prefix(text_norm, kn) or (text_norm_sp != text_norm and _has_word_prefix(text_norm_sp, kn)))
        })
        if hits_kw > 0:
            s_idx = _resolve_skill_idx(skill_name, skill_name_to_idx)
            if s_idx is not None:
                if h_idx in _HOT_CONTEXT_ONLY_IDX:
                    # v6.6: context-only keys (bare "почта" / "письмо" / "календар" / client names) are a soft +6 nudge:
                    # no HOT hint, no `strong` flag, never a deterministic Tier-A anchor on their own.
                    scores[s_idx] += 6.0
                    reasons[s_idx].append(f"hot_context:{hits_kw}")
                    continue
                eff_name = skills[s_idx]["name"]
                scores[s_idx] += 18.0 + 8.0 * (hits_kw - 1)
                if eff_name == skill_name:
                    hot.setdefault(eff_name, hint)
                else:
                    hot.setdefault(
                        eff_name,
                        f"Скилл `{skill_name}` ещё не установлен в каталоге — используй [{eff_name}](file:///{skills[s_idx]['path']}). "
                        + (_HOT_HINT_BY_SKILL.get(eff_name) or ""),
                    )
                    reasons[s_idx].append(f"fallback_of:{skill_name}")
                reasons[s_idx].append(f"hot_trigger:{hits_kw}")
                strong.add(s_idx)

    # Contour 1A' (v6.4): co-occurrence / word-order rules (skill build-or-update, subscription pool)
    _apply_v64_rule_credits(text_norm, scores, reasons, hot, strong, skill_name_to_idx, skills)
    # Contour 1A'' (v6.9): integrate-external-repos, routing / memory complaints, "в отложку", certificates on slides
    _apply_v69_rule_credits(text_norm, has_url, scores, reasons, hot, strong, skill_name_to_idx, skills)

    # Contour 1B: name / trigger phrase / IDF stems / synonym stems
    for i, s in enumerate(skills):
        s_name, s_name_sp, s_trigs, s_desc, s_when, _prim = texts[i]
        sc = 0.0
        if len(s_name) >= 3 and (
            _has_word_prefix(text_norm, s_name)
            or (text_norm_sp != text_norm and (" " in s_name_sp or len(s_name_sp) >= 4) and _has_word_prefix(text_norm_sp, s_name_sp))
        ):
            sc += 22.0
            reasons[i].append(f"name:{s_name}")
            strong.add(i)
        trig_scored = False
        for trig in s.get("triggers", []):
            tn = _norm(trig).strip()
            if len(tn) >= 4 and _has_word_prefix(text_norm, tn):
                if tn in _GENERIC_SINGLE_TRIGGERS:
                    # v6.4: a bare generic word ("ревью", "аудит") from a routing table is weak evidence, never strong
                    if not trig_scored:
                        sc += 4.0
                        reasons[i].append(f"trig_generic:{tn[:24]}")
                    continue
                # v6.6 (E1): only an exact trigger phrase of >= 2 words is a deterministic anchor (`trig_mw:`);
                # a single-word trigger keeps its +14 / `strong` but is tagged `trig:` (not Tier-A evidence alone).
                multi_word = " " in tn
                if not trig_scored:
                    sc += 14.0
                    reasons[i].append(f"{'trig_mw' if multi_word else 'trig'}:{tn[:24]}")
                    strong.add(i)
                    trig_scored = True
                    if multi_word:
                        break
                elif multi_word:
                    reasons[i].append(f"trig_mw:{tn[:24]}")
                    break
        for st, op in base:
            # v6.6 (E2): a query stem absent from the IDF map only prefix-matches someone else's word -> 0.8 (was 2.5,
            # i.e. heavier than most real stems); one stem never contributes more than 12 points.
            w_idf = idf_map.get(st, 0.8)
            hit_w = (
                4.5 * _has_word_prefix(s_name_sp, st, op)
                + 3.8 * _has_word_prefix(s_trigs, st, op)
                + 2.2 * _has_word_prefix(s_desc, st, op)
                + 1.0 * _has_word_prefix(s_when, st, op)
            )
            if hit_w > 0:
                sc += min(_STEM_CONTRIB_CAP, w_idf * hit_w)
        for st, op in syn:
            w_idf = idf_map.get(st, 2.0) * 0.45
            hit_w = (
                1.5 * _has_word_prefix(s_name_sp, st, op)
                + 2.4 * _has_word_prefix(s_trigs, st, op)
                + 1.2 * _has_word_prefix(s_desc, st, op)
            )
            if hit_w > 0:
                sc += w_idf * hit_w
        # Disambiguate camera zoom ("с зумом к кликам") from Zoom meetings
        if s_name == "zoom" and re.search(r"\b(?:с\s+зумом|зум\w*\s+к\s+клик|авто-?зум|скринкаст)", text_norm):
            sc = 0.0
            strong.discard(i)
        # Disambiguate local Windows drive ("диск ц / диск c / место на диске") from Google/Yandex Cloud Drive
        if s_name in ("google-workspace", "yandex") and re.search(r"\bдиск[аеу]?\s+[cdefцд]\b|\bместо\s+на\s+диске\b", text_norm):
            if not re.search(r"\b(?:гугл|google|яндекс|yandex|yadi|gdrive|облак)", text_norm):
                sc = 0.0
                strong.discard(i)
        scores[i] += sc

    # Contour 1C: explicit negative disambiguation arithmetic (`НЕ X -> Y` from SKILL.md descriptions)
    generic_neg_words = {
        "скилл", "скиллы", "скиллов", "навык", "навыки", "навыков", "файл", "файлы",
        "код", "проект", "видео", "ролик", "текст", "чат", "бот", "скрипт", "данные",
        "сайт", "сервер", "база", "таблица", "документ", "отчет", "отчёт", "письмо", "пост",
        "ип", "ооо", "рф",
    }
    generic_neg_stems = {_stem(w) for w in generic_neg_words}
    for i, s in enumerate(skills):
        if scores[i] <= 2.0 or s["name"] in hot:
            continue
        for neg in s.get("negatives", []):
            cond = _norm(neg.get("cond", "")).strip()
            t_idx = skill_name_to_idx.get(neg.get("target", ""))
            if not cond or t_idx is None:
                continue
            cond_words = [w for w in WORD_RE.findall(cond) if len(w) >= 2 and w not in STOP_WORDS]
            if not cond_words:
                continue
            spec_words = [w for w in cond_words if w not in generic_neg_words and _stem(w) not in generic_neg_stems]
            matched_neg = False
            if len(cond) >= 6 and _has_word_prefix(text_norm, cond, False):
                matched_neg = True
            elif spec_words:
                hits_spec = sum(1 for w in spec_words if _has_word_prefix(text_norm, _stem(w), _stem(w) != w))
                req_spec = len(spec_words) if len(spec_words) <= 2 else max(2, len(spec_words) - 1)
                if hits_spec >= req_spec:
                    matched_neg = True
            if matched_neg:
                transfer = min(scores[i] * 0.55, 14.0)
                scores[i] = max(0.0, scores[i] - transfer)
                scores[t_idx] += transfer + 8.0
                reasons[t_idx].append(f"redirect_from:{s['name']}")

    # Contour 1D (v6.4): false-friend vetoes (subscription pool != headless OAuth, Claude pool != TG carousel)
    for v_name in _v64_veto_skills(text_norm):
        v_idx = skill_name_to_idx.get(v_name)
        if v_idx is not None and (scores[v_idx] > 0 or v_idx in strong):
            scores[v_idx] = min(scores[v_idx], 1.0)
            strong.discard(v_idx)
            hot.pop(v_name, None)
            reasons[v_idx].append("veto:v64_false_friend")
    return scores, reasons, hot, strong


def _domain_anchor_skills(text_norm: str, skills: list[dict[str, Any]]) -> list[str]:
    """Concrete domain anchors that override OOS candidates: HOT_TRIGGER hits, exact skill names, multi-word triggers."""
    if not text_norm.strip():
        return []
    text_norm = _MAX_PLAN_RE.sub(lambda m: m.group(0).lower().replace("max", "maxplan"), text_norm)
    anchors: list[str] = []
    for h_idx, (keywords, skill_name, _hint) in enumerate(HOT_TRIGGERS):
        if h_idx in _HOT_CONTEXT_ONLY_IDX:
            continue
        if any(_has_word_prefix(text_norm, _norm(kw).strip()) for kw in keywords):
            anchors.append(skill_name)
    for s in skills:
        nm = _norm(s["name"])
        if len(nm) >= 3 and _has_word_prefix(text_norm, nm):
            anchors.append(s["name"])
            continue
        for trig in s.get("triggers", []):
            tn = _norm(trig).strip()
            if " " in tn and len(tn) >= 8 and _has_word_prefix(text_norm, tn):
                anchors.append(s["name"])
                break
    for cluster in SYNONYM_CLUSTERS:
        for phrase in cluster:
            p_norm = _norm(phrase).strip()
            if " " in p_norm and len(p_norm) >= 8 and _has_word_prefix(text_norm, p_norm):
                anchors.append(f"cluster:{cluster[0]}")
                break
    if _SKILL_BUILD_RE.search(text_norm):
        anchors.append("skill-creator")  # v6.4: "проапдейти скилл фейблами" is a build request, not meta-orchestration
    # v6.4-w2: deterministic owner orders ("почему лимиты на аккаунтах клода ...", "консилиум с карбоном и опусом")
    anchors.extend(nm for nm, _p in _owner_order_skills(text_norm))
    return list(dict.fromkeys(anchors))


# ---------------------------------------------------------------------------
# v5.0 Stage 2 (127.0.0.1:8216 FRIDA-Decisions) + Stage 3 (cloud System One: gemini-decision-1 -> jev-1.14,
# HMAC SQLite cache; v6.4-w4) + audit log
# ---------------------------------------------------------------------------

_S2_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_FRIDA_STATE: dict[str, float] = {"down_until": 0.0, "last_spawn_attempt": 0.0, "spawn_count": 0.0, "last_spawn_ok": 0.0}
_STATE_DIR_CACHE: dict[str, Path] = {}
_DECISIONS_LOCK = __import__("threading").Lock()

# v6.4 Stage-2 auto-heal: `:8215` (router) restarts `:8216` (FRIDA) when it is down — at daemon startup and whenever
# a Stage-2 call cannot connect — with a 120 s cooldown kept both in memory and in a cross-process stamp file, so
# short-lived hook processes and the warm daemon never spawn a burst of 823M-parameter GPU loaders.
FRIDA_SPAWN_COOLDOWN_S = float(os.environ.get("AGY_FRIDA_SPAWN_COOLDOWN", "120"))
FRIDA_DAEMON_SCRIPT = Path(__file__).resolve().parent / "frida_decision_daemon.py"
FRIDA_MODEL_DIR = Path(os.environ.get("AGY_FRIDA_MODEL_DIR", Path(os.environ.get("AGY_MODELS_DIR") or str(Path.home() / ".gemini" / "antigravity-bridge" / "models")) / "frida-decisions"))
_FRIDA_SPAWN_LOCK = __import__("threading").Lock()
_IS_ROUTER_DAEMON: dict[str, bool] = {"on": False}
_FRIDA_AUTOHEAL_LOG: list[dict[str, Any]] = []


def _frida_port_open(timeout: float = 0.08) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", FRIDA_PORT), timeout=timeout):
            return True
    except OSError:
        return False


def _frida_spawn_stamp_path() -> Path:
    return agy_state_dir() / "frida_autostart.json"


def _python_gui_exe() -> str:
    """Windowless interpreter for detached daemons (same resolution as `ensure_daemon_started`)."""
    for cand in (str(Path(sys.executable).with_name("pythonw.exe")), sys.executable):
        if cand and os.path.isfile(cand):
            return cand
    return sys.executable


def _spawn_detached_process(argv: list[str], cwd: str, allow_slow_paths: bool, env: dict[str, str] | None = None) -> str:
    """Detached, windowless, no inherited pipes. Returns the method used ("" on failure)."""
    popen_kw: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
        "cwd": cwd,
    }
    if env is not None:
        popen_kw["env"] = env
    if os.name != "nt":
        try:
            subprocess.Popen(argv, start_new_session=True, **popen_kw)
            return "popen"
        except OSError:
            return ""
    detached = (
        getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
        | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
        | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    )
    try:
        subprocess.Popen(argv, creationflags=detached | getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0x01000000), **popen_kw)
        return "popen_breakaway"
    except OSError:
        pass
    if not allow_slow_paths:
        return ""  # short-lived hook process inside a non-breakaway Job: leave it to the warm router daemon
    cmd_line = subprocess.list2cmdline(argv).replace("'", "''")
    cwd_esc = cwd.replace("'", "''")
    wmi_ps = (
        f"$si = New-CimInstance -ClassName Win32_ProcessStartup -Property @{{ShowWindow=[uint16]0}} -ClientOnly; "
        f"$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create "
        f"-Arguments @{{CommandLine='{cmd_line}'; CurrentDirectory='{cwd_esc}'; ProcessStartupInformation=$si}}; "
        f"if ($r.ReturnValue -eq 0) {{ exit 0 }} else {{ exit 1 }}"
    )
    for sh_exe in ("pwsh.exe", "powershell.exe"):
        try:
            rc = subprocess.run(
                [sh_exe, "-NoProfile", "-NonInteractive", "-Command", wmi_ps],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                timeout=15.0,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
            )
            if rc.returncode == 0:
                return "wmi"
        except Exception:
            continue
    try:
        subprocess.Popen(argv, creationflags=detached, **popen_kw)
        return "popen_detached"
    except OSError:
        return ""


def ensure_frida_daemon_started(force: bool = False, allow_slow_paths: bool | None = None) -> bool:
    """Start the Stage-2 FRIDA daemon (:8216) detached when it is not reachable.

    Never spams processes: at most one spawn attempt per `FRIDA_SPAWN_COOLDOWN_S` (120 s) — tracked in
    `_FRIDA_STATE["last_spawn_attempt"]` AND in `<agy-state>/frida_autostart.json`, shared by every process (warm
    daemon + cold hook fallbacks). The FRIDA daemon itself binds its port exclusively before loading the model, so a
    racing duplicate exits in milliseconds without touching the GPU. Returns True if :8216 is up or a spawn was issued.
    Kill switches: AGY_FRIDA_AUTOSTART=0, AGY_STAGE2=0.
    """
    if os.environ.get("AGY_FRIDA_AUTOSTART", "1") == "0" or os.environ.get("AGY_STAGE2", "1") == "0":
        return False
    if _frida_port_open():
        return True
    if allow_slow_paths is None:
        allow_slow_paths = _IS_ROUTER_DAEMON["on"]
    now = time.time()
    with _FRIDA_SPAWN_LOCK:
        if not force and now - float(_FRIDA_STATE.get("last_spawn_attempt", 0.0)) <= FRIDA_SPAWN_COOLDOWN_S:
            return False
        stamp = _frida_spawn_stamp_path()
        if not force:
            try:
                prev_ts = float(json.loads(stamp.read_text(encoding="utf-8")).get("ts", 0.0))
            except Exception:
                prev_ts = 0.0
            if now - prev_ts <= FRIDA_SPAWN_COOLDOWN_S:
                _FRIDA_STATE["last_spawn_attempt"] = prev_ts
                return False
        _FRIDA_STATE["last_spawn_attempt"] = now
        rec: dict[str, Any] = {"ts": now, "pid": os.getpid(), "router_daemon": _IS_ROUTER_DAEMON["on"], "method": "", "error": ""}
        if not FRIDA_DAEMON_SCRIPT.is_file():
            rec["error"] = f"missing {FRIDA_DAEMON_SCRIPT}"
        elif not FRIDA_MODEL_DIR.is_dir():
            rec["error"] = f"missing model dir {FRIDA_MODEL_DIR}"
        else:
            env = dict(os.environ)
            env["AGY_FRIDA_PORT"] = str(FRIDA_PORT)
            rec["method"] = _spawn_detached_process(
                # port + state dir as CLI args: the WMI path (Win32_Process.Create) does not inherit this environment
                [
                    _python_gui_exe(), "-B", str(FRIDA_DAEMON_SCRIPT), "serve",
                    "--port", str(FRIDA_PORT), "--state-dir", str(agy_state_dir()),
                ],
                str(FRIDA_DAEMON_SCRIPT.parent),
                bool(allow_slow_paths),
                env,
            )
            if not rec["method"] and not _IS_ROUTER_DAEMON["on"] and _ask_router_daemon_to_heal_frida():
                # A hook process inside a non-breakaway Job Object cannot launch a survivor itself: the warm router
                # daemon (outside any Job) spawns :8216 on its behalf.
                rec["method"] = "router_daemon"
            if not rec["method"]:
                rec["error"] = "spawn_failed"
        if rec["method"]:
            # Cross-process stamp ONLY for an issued spawn: a failed attempt from a restricted hook process must never
            # block the capable router daemon for 120 s.
            try:
                tmp = stamp.with_suffix(f".{os.getpid()}.tmp")
                tmp.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
                os.replace(tmp, stamp)
            except OSError:
                pass
        _FRIDA_STATE["spawn_count"] = float(_FRIDA_STATE.get("spawn_count", 0.0)) + 1.0
        _FRIDA_STATE["last_spawn_ok"] = 1.0 if rec["method"] else 0.0
        _FRIDA_AUTOHEAL_LOG.append(rec)
        del _FRIDA_AUTOHEAL_LOG[:-10]
        return bool(rec["method"])


def _ask_router_daemon_to_heal_frida(timeout: float = 0.6) -> bool:
    """POST /ensure_frida to the warm :8215 daemon (it runs outside the hook's Job Object)."""
    try:
        with socket.create_connection((DAEMON_HOST, DAEMON_PORT), timeout=0.1):
            pass
    except OSError:
        return False
    try:
        req = urllib.request.Request(
            f"{DAEMON_URL}/ensure_frida",
            data=b"{}",
            method="POST",
            headers={"Content-Type": "application/json", "Connection": "close"},
        )
        with _S2_OPENER.open(req, timeout=timeout) as resp:
            out = json.loads(resp.read().decode("utf-8", errors="replace"))
        return bool(out.get("ok"))
    except Exception:
        return False


def _maybe_autoheal_frida(now: float | None = None) -> None:
    """Async auto-heal trigger from the Stage-2 call path (cheap: one timestamp check, then a background thread)."""
    now = time.time() if now is None else now
    if os.environ.get("AGY_FRIDA_AUTOSTART", "1") == "0":
        return
    if now - float(_FRIDA_STATE.get("last_spawn_attempt", 0.0)) <= FRIDA_SPAWN_COOLDOWN_S:
        return
    __import__("threading").Thread(
        target=ensure_frida_daemon_started,
        kwargs={"allow_slow_paths": _IS_ROUTER_DAEMON["on"]},
        daemon=True,
        name="frida-autoheal",
    ).start()


def agy_state_dir() -> Path:
    if "dir" in _STATE_DIR_CACHE:
        return _STATE_DIR_CACHE["dir"]
    p = Path(os.environ.get("AGY_STATE_DIR") or str(Path.home() / ".gemini" / "antigravity-bridge" / "state"))
    try:
        p.mkdir(parents=True, exist_ok=True)
    except OSError:
        p = TMP_DIR / "agy-state"
        p.mkdir(parents=True, exist_ok=True)
    _STATE_DIR_CACHE["dir"] = p
    return p


def _stage2_frida_decide(intent_text: str, cands: list[dict[str, str]], top_k: int = 2, timeout: float = 0.55) -> dict[str, Any] | None:
    """POST /v1/decide_skills on the warm FRIDA-Decisions daemon. None = unreachable / warming up / disabled."""
    if os.environ.get("AGY_STAGE2", "1") == "0" or not cands:
        return None
    now = time.time()
    if now < _FRIDA_STATE["down_until"]:
        return None
    try:
        with socket.create_connection(("127.0.0.1", FRIDA_PORT), timeout=0.06):
            pass
    except OSError:
        _FRIDA_STATE["down_until"] = now + 25.0
        _maybe_autoheal_frida(now)  # v6.4: async restart of :8216 (120 s cooldown, cross-process)
        return None
    body = json.dumps({"intent_text": intent_text[:1500], "candidates": cands, "top_k": top_k}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        f"{FRIDA_URL}/v1/decide_skills",
        data=body,
        method="POST",
        headers={"Content-Type": "application/json", "Connection": "close"},
    )
    try:
        with _S2_OPENER.open(req, timeout=timeout) as resp:
            out = json.loads(resp.read().decode("utf-8", errors="replace"))
        if isinstance(out, dict) and out.get("ok") and out.get("status") in ("accept", "abstain", "review"):
            return out
    except Exception:
        _FRIDA_STATE["down_until"] = now + 12.0
    return None


def _stage2_frida_decide_multi(
    intents: list[str], cands: list[dict[str, str]], top_k: int = 2, timeout: float = 0.9
) -> dict[str, Any] | None:
    """v6.4 multi-intent Stage 2: the whole message + every owner clause scored in ONE batched GPU forward
    (`/v1/decide_batch`), fused: a skill fits the message if it fits ANY of its intents (max fit / choice / combined),
    `p_none` = min over intents, `selected` = union of the per-intent selections. Falls back to the single request."""
    intents = [t for t in dict.fromkeys(_ws(x) for x in intents) if t][:5]
    if len(intents) <= 1:
        return _stage2_frida_decide(intents[0] if intents else "", cands, top_k=top_k)
    if os.environ.get("AGY_STAGE2", "1") == "0" or not cands:
        return None
    now = time.time()
    if now < _FRIDA_STATE["down_until"]:
        return None
    try:
        with socket.create_connection(("127.0.0.1", FRIDA_PORT), timeout=0.06):
            pass
    except OSError:
        _FRIDA_STATE["down_until"] = now + 25.0
        _maybe_autoheal_frida(now)
        return None
    body = json.dumps(
        {"requests": [{"intent_text": t[:1500], "candidates": cands, "top_k": top_k} for t in intents]},
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(
        f"{FRIDA_URL}/v1/decide_batch",
        data=body,
        method="POST",
        headers={"Content-Type": "application/json", "Connection": "close"},
    )
    try:
        with _S2_OPENER.open(req, timeout=timeout) as resp:
            out = json.loads(resp.read().decode("utf-8", errors="replace"))
        results = [r for r in (out.get("results") or []) if isinstance(r, dict) and r.get("ok")]
    except Exception:
        results = []
    if len(results) != len(intents):
        return _stage2_frida_decide(intents[0], cands, top_k=top_k)

    def _p_none_of(r: dict[str, Any]) -> float:
        try:
            return float(r.get("p_none"))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return 1.0

    # Fusion is ACCEPT-ONLY for clauses: a clause can add an intent FRIDA is sure about (its own `accept`), but a weak
    # clause-level `review` ("задачи на сегодня, фиксируем") never upgrades an abstaining whole message.
    whole = results[0]
    acc_clauses = [r for r in results[1:] if str(r.get("status")) == "accept"]
    used = [whole, *acc_clauses]
    fused: dict[str, dict[str, float]] = {}
    for r in used:
        for nm, sc in (r.get("all_scores") or {}).items():
            if not isinstance(sc, dict):
                continue
            cur = fused.setdefault(nm, {"choice_prob": 0.0, "fit_prob": 0.0, "combined": 0.0})
            for key in ("choice_prob", "fit_prob", "combined"):
                try:
                    cur[key] = max(cur[key], float(sc.get(key, 0.0) or 0.0))
                except (TypeError, ValueError):
                    pass
    status = "accept" if (str(whole.get("status")) == "accept" or acc_clauses) else str(whole.get("status"))
    sel_names: list[str] = []
    for r in used:
        if str(r.get("status")) in ("accept", "review"):
            for nm in _s2_names(r.get("selected")):
                if nm not in sel_names:
                    sel_names.append(nm)
    sel_names.sort(key=lambda nm: -(fused.get(nm) or {}).get("combined", 0.0))
    p_none = min(_p_none_of(r) for r in used)
    acc = [r for r in used if str(r.get("status")) == "accept"] or [whole]
    winner = min(acc, key=_p_none_of).get("winner")
    return {
        "ok": True,
        "status": status,
        "winner": winner,
        "p_none": round(p_none, 4),
        "selected": [{"name": nm, **fused.get(nm, {})} for nm in sel_names],
        "all_scores": fused,
        "per_intent": [
            {"intent": t[:120], "status": r.get("status"), "winner": r.get("winner"), "p_none": r.get("p_none")}
            for t, r in zip(intents, results)
        ],
        "model": results[0].get("model", ""),
    }


def _stage2_condensed_intent(clauses: list[str], topic_digest: str, budget: int = 220) -> str:
    """FRIDA pairs read only `intent[:220]`: give every owner clause a fair share + the forwarded-post topic anchors,
    so a 3-intent message (build a skill / review the config / use the Fable pool) is judged on all of its intents."""
    cl = [_ws(c) for c in clauses if c and c.strip()][:4] or [""]
    anchors = ""
    if topic_digest:
        m = re.search(r"\[тема:\s*([^\]]+)\]", topic_digest)
        anchors = (m.group(1) if m else topic_digest)[:70].strip()
    reserve = len(anchors) + 9 if anchors else 0
    per = max(40, (budget - reserve) // len(cl) - 3)
    parts: list[str] = []
    for c in cl:
        if len(c) > per:
            cut = c[:per].rfind(" ")
            c = c[: cut if cut > 25 else per]
        parts.append(c.strip(" ,.;:"))
    out = " | ".join(p for p in parts if p)
    if anchors:
        out = f"{out} (тема: {anchors})"
    return out[:budget]


_TRAINED_NAMES_CACHE: dict[str, Any] = {"path": "", "mtime": -1.0, "names": frozenset()}


def _trained_skill_names() -> frozenset[str]:
    """Skill names the active v6 bundle (Stage-1 head + Stage-2 FRIDA LoRA) was trained on (cached by mtime)."""
    rv6 = _RV6_CACHE.get("router")
    if rv6 is not None:
        try:
            return frozenset(str(x) for x in rv6.skill_names)
        except Exception:
            pass
    try:
        bundle = ROUTER_V6_FALLBACK_DIR
        if AGY_HEADS_CURRENT_JSON.is_file():
            cur = json.loads(AGY_HEADS_CURRENT_JSON.read_text(encoding="utf-8", errors="ignore"))
            if cur.get("bundle_dir"):
                bundle = Path(str(cur["bundle_dir"]))
        snap = bundle / "skills_snapshot.json"
        if not snap.is_file():
            snap = bundle / "skills_index.json"
        if not snap.is_file():
            return frozenset()
        mt = snap.stat().st_mtime
        if _TRAINED_NAMES_CACHE["path"] == str(snap) and _TRAINED_NAMES_CACHE["mtime"] == mt:
            return _TRAINED_NAMES_CACHE["names"]
        data = json.loads(snap.read_text(encoding="utf-8", errors="ignore"))
        names = frozenset(
            str(s.get("name")) for s in (data.get("skills") or []) if isinstance(s, dict) and s.get("name")
        )
        _TRAINED_NAMES_CACHE.update(path=str(snap), mtime=mt, names=names)
        return names
    except Exception:
        return frozenset()


def _s2_names(sel: Any) -> list[str]:
    out: list[str] = []
    for x in sel or []:
        if isinstance(x, str):
            out.append(x)
        elif isinstance(x, dict) and x.get("name"):
            out.append(str(x["name"]))
        elif isinstance(x, (list, tuple)) and x:
            out.append(str(x[0]))
    return out


def _s2_metric(all_scores: Any, name: str, key: str) -> float:
    if not isinstance(all_scores, dict):
        return 0.0
    v = all_scores.get(name)
    if isinstance(v, dict):
        for k in (key, key.replace("_prob", ""), "combined"):
            if k in v:
                try:
                    return float(v[k])
                except (TypeError, ValueError):
                    return 0.0
        return 0.0
    try:
        return float(v) if v is not None else 0.0
    except (TypeError, ValueError):
        return 0.0


def _stage3_key(intent_text: str, candidates: list[dict[str, str]], scope: str = "") -> str:
    """HMAC cache key. `scope` (a route pinned via AGY_STAGE3_ROUTE) gets its own key space; "" = the default chain."""
    import hmac

    key_file = agy_state_dir() / "stage3_cache.key"
    try:
        secret = key_file.read_bytes()
        if len(secret) < 16:
            raise OSError
    except OSError:
        secret = os.urandom(32)
        try:
            key_file.write_bytes(secret)
        except OSError:
            pass
    parts = ["v75-choice-fit-v1", intent_text]
    for candidate in candidates[:6]:
        description = (candidate.get("description") or "")[:300]
        parts.extend((candidate["name"], hashlib.sha256(description.encode("utf-8")).hexdigest()))
    if scope:
        parts.append("route=" + scope)
    msg = json.dumps(parts, ensure_ascii=False).encode("utf-8")
    return hmac.new(secret, msg, hashlib.sha256).hexdigest()


# v6.4-w4 (2026-11-12): Stage 3 = Google Gemini Decision 1 (`models/gemini-decision-1`, jev_client route `gemini`,
# GOOGLE_API_KEY) first, then TypeSafe `jev-1.14` (TYPESAFE_API_KEY). `AGY_STAGE3_ROUTE=<route>` pins a single route.
STAGE3_ROUTES: tuple[str, ...] = ("gemini", "jev-1.14")
STAGE3_ATTEMPT_TIMEOUT_S = 1.8
# The whole chain stays inside the 4.2 s socket timeout of `pre-invocation-router-hook.py`.
STAGE3_TOTAL_BUDGET_S = 2.2
STAGE3_MIN_ATTEMPT_S = 0.2
STAGE3_CACHE_TTL_S = 14 * 86400
STAGE3_RAM_LRU_MAX = 512
_STAGE3_RETRY_AFTER: dict[str, float] = {}
_STAGE3_RAM_CACHE: dict[tuple[str, str], tuple[float, dict[str, Any]]] = {}
_STAGE3_RAM_LOCK = threading.Lock()


def _valid_stage3_result(result: Any, names: list[str]) -> bool:
    if not isinstance(result, dict):
        return False
    labels = {*names, "__none__"}
    if not isinstance(result.get("choice"), str) or result["choice"] not in labels:
        return False
    for field, expected in (("probabilities", labels), ("fit_probs", set(names))):
        values = result.get(field)
        if not isinstance(values, dict) or set(values) != expected:
            return False
        if any(type(p) not in (float, int) or not 0 <= p <= 1 for p in values.values()):
            return False
    return True


def _stage3_ram_put(db_path: Path, ckey: str, res: dict[str, Any], ts: float | None = None) -> None:
    ram_key = (str(db_path), ckey)
    now_ts = time.time() if ts is None else float(ts)
    snap = dict(res)
    with _STAGE3_RAM_LOCK:
        _STAGE3_RAM_CACHE.pop(ram_key, None)
        _STAGE3_RAM_CACHE[ram_key] = (now_ts, snap)
        while len(_STAGE3_RAM_CACHE) > STAGE3_RAM_LRU_MAX:
            _STAGE3_RAM_CACHE.pop(next(iter(_STAGE3_RAM_CACHE)))


def _stage3_cache_get(db_path: Path, ckey: str, names: list[str]) -> dict[str, Any] | None:
    ram_key = (str(db_path), ckey)
    with _STAGE3_RAM_LOCK:
        hit = _STAGE3_RAM_CACHE.get(ram_key)
        if hit is not None:
            hit_ts, hit_res = hit
            if (time.time() - hit_ts) < STAGE3_CACHE_TTL_S and _valid_stage3_result(hit_res, names):
                _STAGE3_RAM_CACHE.pop(ram_key, None)
                _STAGE3_RAM_CACHE[ram_key] = (hit_ts, hit_res)
                out = dict(hit_res)
                out["cached"] = True
                return out
            _STAGE3_RAM_CACHE.pop(ram_key, None)
    try:
        con = sqlite3.connect(str(db_path), timeout=0.5)
        try:
            con.execute("CREATE TABLE IF NOT EXISTS cache (k TEXT PRIMARY KEY, v TEXT NOT NULL, ts REAL NOT NULL)")
            row = con.execute("SELECT v, ts FROM cache WHERE k = ?", (ckey,)).fetchone()
        finally:
            con.close()
        if row is not None and (time.time() - float(row[1])) < STAGE3_CACHE_TTL_S:
            res = json.loads(row[0])
            if _valid_stage3_result(res, names):
                _stage3_ram_put(db_path, ckey, res, ts=float(row[1]))
                res["cached"] = True
                return res
    except Exception:
        pass
    return None


def _stage3_cache_put(db_path: Path, ckey: str, res: dict[str, Any]) -> None:
    now_ts = time.time()
    _stage3_ram_put(db_path, ckey, res, ts=now_ts)
    try:
        con = sqlite3.connect(str(db_path), timeout=0.5)
        try:
            con.execute("CREATE TABLE IF NOT EXISTS cache (k TEXT PRIMARY KEY, v TEXT NOT NULL, ts REAL NOT NULL)")
            con.execute("INSERT OR REPLACE INTO cache (k, v, ts) VALUES (?, ?, ?)", (ckey, json.dumps(res, ensure_ascii=False), now_ts))
            con.commit()
        finally:
            con.close()
    except Exception:
        pass


def _stage3_cloud_decide(
    intent_text: str,
    cands: list[dict[str, str]],
    catalog_sig: str = "",  # accepted for compatibility with older callers
    timeout: float = STAGE3_ATTEMPT_TIMEOUT_S,
    budget: float = STAGE3_TOTAL_BUDGET_S,
) -> dict[str, Any] | None:
    """Stage 3: one Choice + up to six independent Noul questions, HMAC-keyed SQLite cache (14 days).

    Routes are tried in order and the first valid answer wins (v6.4-w4):
      1. `gemini`   — Google `gemini-decision-1` (Gemini Decisions API, GOOGLE_API_KEY);
      2. `jev-1.14` — TypeSafe Jev 1.14 (TYPESAFE_API_KEY).
    `AGY_STAGE3_ROUTE=<route>` (if set) pins that single route, with its own cache scope so a pinned A/B run never reads
    answers of another route. Each attempt gets `timeout` s, the chain at most 2.2 s. A valid answer
    (choice is one of the offered labels) is cached and returned with `route` = the route that answered; when every
    route fails the result is `{"error": <last error>[:160], "route_errors": {route: error}}` and nothing is cached.
    """
    if not cands:
        return None
    cands = cands[:6]
    names = [c["name"] for c in cands]
    forced = os.environ.get("AGY_STAGE3_ROUTE", "").strip()
    routes = [forced] if forced else list(STAGE3_ROUTES)
    budget = min(budget, STAGE3_TOTAL_BUDGET_S)
    deadline = time.perf_counter() + budget
    ckey = _stage3_key(intent_text, cands, scope=forced.lower())
    db_path = agy_state_dir() / "stage3_cache.sqlite"
    cached = _stage3_cache_get(db_path, ckey, names)
    if cached is not None:
        return cached
    try:
        import importlib.util

        client_path = Path(__file__).resolve().parent / "jev_client.py"
        spec = importlib.util.spec_from_file_location("jev_client", client_path)
        if spec is None or spec.loader is None:
            raise ImportError(str(client_path))
        jev_client = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(jev_client)

        opts = {"__none__": "Ни один специализированный навык не нужен: обычный диалог, общий вопрос, навык упомянут случайно или с отрицанием."}
        import unicodedata

        label_names = {"__none__": "__none__"}
        for idx, c in enumerate(cands):
            name = c["name"]
            valid = (bool(name) and name == name.strip() and len(name) <= 128
                     and all(ch == " " or unicodedata.category(ch) not in {"Cc", "Cf", "Zs", "Zl", "Zp", "Cs"} for ch in name))
            label = name if valid and name != "__none__" else f"candidate_{idx}"
            while label in label_names or (label != name and label in names):
                label = "_" + label
            label_names[label] = name
            opts[label] = (c.get("description") or "")[:300] or name
        questions = {"pick": jev_client.choice(
            "Какой главный специализированный навык явно необходим для выполнения поручения владельца? Выбери __none__, если ни один не нужен.",
            opts,
        )}
        for idx, c in enumerate(cands):
            questions[f"fit_{idx}"] = jev_client.noul(
                f"Явно ли необходим навык '{c['name']}' ({(c.get('description') or '')[:220]}) для выполнения хотя бы одной части поручения владельца?"
            )
    except Exception as exc:
        return {"error": f"jev_client: {exc}"[:160], "route_errors": {}}
    route_errors: dict[str, str] = {}
    last_err = "no stage3 route attempted"
    for route in routes:
        now = time.perf_counter()
        if not forced and now < _STAGE3_RETRY_AFTER.get(route, 0.0):
            last_err = f"{route}: temporary provider cooldown"
            route_errors[route] = last_err
            continue
        left = deadline - now
        if left < STAGE3_MIN_ATTEMPT_S:
            last_err = f"{route}: skipped, stage3 budget {budget:.1f}s exhausted"
            route_errors[route] = last_err
            break
        try:
            out = jev_client.system_one(
                {"request": intent_text[:6000]}, questions, timeout=min(timeout, left), retries=0, route=route
            )
        except Exception as exc:
            if not forced:
                _STAGE3_RETRY_AFTER[route] = time.perf_counter() + 60.0
            last_err = f"{route}: {type(exc).__name__}: {exc}"
            route_errors[route] = last_err[:160]
            continue
        try:
            ans = out["answers"]["pick"]
            choice_name = str(ans.get("choice") or "")
            probs = ans.get("probabilities")
            if choice_name not in opts or not isinstance(probs, dict):
                raise ValueError(f"invalid answer: choice={choice_name[:40]!r}")
            fit_probs = {}
            for idx, c in enumerate(cands):
                fit = out["answers"][f"fit_{idx}"]
                fit = fit.get("noul") if isinstance(fit, dict) else fit
                if type(fit) not in (int, float) or not math.isfinite(fit) or not 0 <= fit <= 1:
                    raise ValueError(f"invalid fit_{idx} probability")
                fit_probs[c["name"]] = float(fit)
        except Exception as exc:
            last_err = f"{route}: {type(exc).__name__}: {exc}"
            route_errors[route] = last_err[:160]
            continue
        res: dict[str, Any] = {
            "choice": label_names[choice_name],
            "probabilities": {label_names[k]: v for k, v in probs.items() if k in label_names},
            "fit_probs": fit_probs,
            "cached": False,
            "route": str(out.get("_route") or route),
            "model": out.get("model") or getattr(jev_client, "ROUTES", {}).get(route, (None, None, None))[2],
            "seconds": out.get("_seconds"),
            "cost_usd": out.get("_cost_usd"),
            "usage": out.get("usage") or {},
        }
        if not _valid_stage3_result(res, names):
            last_err = f"{route}: invalid candidate probabilities"
            route_errors[route] = last_err
            continue
        if route_errors:
            res["fallback_from"] = route_errors
        _stage3_cache_put(db_path, ckey, res)
        return res
    return {"error": last_err[:160], "route_errors": route_errors}


def _append_decision_log(row: dict[str, Any]) -> None:
    if os.environ.get("AGY_DECISIONS_LOG", "1") == "0":
        return
    if str(row.get("conv_id", "")).startswith("__"):
        return
    try:
        path = agy_state_dir() / "decisions.jsonl"
        line = json.dumps(row, ensure_ascii=False) + "\n"
        with _DECISIONS_LOCK:
            try:
                # v6.6 (E4): strictly append-only. An oversized journal is rotated to a NEW timestamped name; the old
                # `path.replace(".jsonl.1")` silently overwrote the previous archive.
                if path.is_file() and path.stat().st_size > 64 * 1024 * 1024:
                    rotated = path.with_name(f"decisions.{time.strftime('%Y%m%d-%H%M%S')}.jsonl")
                    if not rotated.exists():
                        path.rename(rotated)
            except OSError:
                pass
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(line)
    except Exception:
        pass


_CONDITIONS_CACHE: dict[str, Any] = {"mtime": -1.0, "items": []}


def match_domain_conditions(intent_text: str, max_rules: int = 3) -> list[str]:
    """Conditional domain rules from `config/conditions.json` matched against the (positive) intent text."""
    try:
        st = CONDITIONS_JSON.stat()
    except OSError:
        return []
    if st.st_mtime != _CONDITIONS_CACHE["mtime"]:
        try:
            data = json.loads(CONDITIONS_JSON.read_text(encoding="utf-8-sig", errors="ignore"))
            items = data.get("conditions", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
            parsed = []
            for it in items:
                if not isinstance(it, dict) or not it.get("rule"):
                    continue
                rx = None
                if it.get("regex"):
                    try:
                        rx = re.compile(str(it["regex"]), re.I)
                    except re.error:
                        rx = None
                kws = [_norm(str(k)) for k in (it.get("keywords") or []) if str(k).strip()]
                parsed.append((float(it.get("priority") or 0), kws, rx, str(it["rule"]).strip()))
            _CONDITIONS_CACHE["items"] = parsed
            _CONDITIONS_CACHE["mtime"] = st.st_mtime
        except Exception:
            _CONDITIONS_CACHE["items"] = []
            _CONDITIONS_CACHE["mtime"] = st.st_mtime
    low = _norm(intent_text) + " "
    if not low.strip():
        return []
    ranked = []
    for priority, kws, rx, rule in _CONDITIONS_CACHE["items"]:
        matches = sum(k in low for k in set(kws) if k) + bool(rx and rx.search(intent_text))
        if matches:
            ranked.append((priority, matches, rule))
    ranked.sort(key=lambda row: (row[0], row[1]), reverse=True)
    return list(dict.fromkeys(rule for _, _, rule in ranked))[:max(0, max_rules)]


_HINT_LINK_RE = re.compile(r"\[([^\]\n]{1,80})\]\(file:///([A-Za-z]:/[^)\s]+?\.md)\)")


def _resolve_skill_doc(path_str: str) -> str:
    """Existing doc for a hint link: the AGY copy, its `GUIDE.md` twin (the AGY sync renames some SKILL.md), or the
    canonical `~/.claude/skills/<name>/SKILL.md`. 12 of 107 HOT-hint links pointed at a missing AGY SKILL.md (v6.4-w2)."""
    p = Path(path_str)
    try:
        if p.is_file():
            return path_str
        if p.name == "SKILL.md" and p.with_name("GUIDE.md").is_file():
            return p.with_name("GUIDE.md").as_posix()
        if p.parent.parent.name == "skills":
            for cand in (CLAUDE_SKILLS_DIR / p.parent.name / "SKILL.md", CLAUDE_SKILLS_DIR / p.parent.name / p.name):
                if cand.is_file():
                    return cand.as_posix()
    except OSError:
        pass
    return path_str


def _resolve_hint_links(hint: str) -> str:
    """Rewrite `[SKILL.md](file:///.../SKILL.md)` links of a hint to files that exist (label follows the file name)."""
    if not hint or "file:///" not in hint:
        return hint

    def _sub(m: re.Match) -> str:
        label, old = m.group(1), m.group(2)
        new = _resolve_skill_doc(old)
        if new == old:
            if Path(old).exists():
                return m.group(0)
            return f"`{label}`"  # no such doc anywhere (e.g. `decision-models`): never hand the agent a dead link
        if label == Path(old).name:
            label = Path(new).name
        return f"[{label}](file:///{new})"

    return _HINT_LINK_RE.sub(_sub, hint)


def decide_skills(
    query: str,
    *,
    top_k: int = 2,
    use_onnx: bool = True,
    use_jev: bool = False,
    index_data: dict[str, Any] | None = None,
    exclude_skills: list[str] | None = None,
    conv_id: str = "",
    use_stage2: bool = True,
    st0: dict[str, Any] | None = None,
    decision_row: dict[str, Any] | None = None,
    src: str = "",
) -> dict[str, Any]:
    """v6.4 Skill Decision Head: Stage 0 sanitizer (owner instruction vs forwarded topic) -> Stage 1 (rules+IDF+ONNX+v6)
    -> Stage 2 (:8216 FRIDA, auto-healed) -> OOB preservation -> Stage 3 (gemini-decision-1 -> jev-1.14)."""
    t0 = time.perf_counter()
    st0 = st0 if st0 is not None else extract_stage0_intent(query)
    stage3_enabled = bool(use_jev or os.environ.get("AGY_STAGE3_CLOUD", "1") == "1")
    if os.environ.get("PYTEST_CURRENT_TEST") and not use_jev and os.environ.get("AGY_STAGE3_CLOUD") != "1":
        stage3_enabled = False
    if "bench" in sys.argv and "--local" in sys.argv:
        stage3_enabled = False
    owner_text = st0.get("owner_positive_text") or st0["positive_intent_text"]
    # Clauses come from the OWNER's words only (a forwarded post is the topic, not extra intents)
    clauses = _split_intent_clauses(owner_text or st0["instruction_text"] or query)
    if len(clauses) >= 2:
        k_final = min(max(int(top_k or MAX_FINAL_SKILLS), len(clauses), MAX_FINAL_SKILLS), 4)
    else:
        k_final = max(1, min(int(top_k or MAX_FINAL_SKILLS), MAX_FINAL_SKILLS))
    intent_text = st0["intent_text"]
    pos_text = st0["positive_intent_text"]
    instr_norm = _norm(st0["instruction_text"])
    ctx_norm = _norm(st0["context_text"])
    pos_norm = _norm(pos_text)
    owner_norm = _norm(owner_text)
    topic_text = str(st0.get("topic_text") or "")
    topic_ref = bool(st0.get("topic_ref"))
    excl = {str(x).strip().lower() for x in (exclude_skills or []) if str(x).strip()}

    base_out: dict[str, Any] = {
        "ok": True,
        "version": ROUTER_VERSION,
        "query": query[:600],
        "intent_text": intent_text,
        "positive_intent_text": pos_text,
        "owner_intent_text": owner_text,
        "owner_raw_text": st0.get("owner_raw_text", ""),
        "explicit_slash_modes": list(st0.get("explicit_slash_modes") or []),
        "topic_digest": st0.get("topic_digest", ""),
        "topic_ref": topic_ref,
        "clauses": clauses[:5],
        "negated": st0["negated_clauses"],
        "negated_skills": [],
        "payload_kinds": st0["payload_kinds"],
        "file_exts": st0["file_exts"],
        "stage2_status": "skipped",
        "stage3_used": False,
        "onnx_used": False,
        "jev_used": False,
        "routing_rows": [],
        "stage1_top6": [],
    }

    def _finish(out: dict[str, Any], stage2_p_none: Any = None) -> dict[str, Any]:
        # v6.4-w3: every /route, /decide and /route_and_recall answer carries the L0..L3 verdict and the workflow modes
        deleg = classify_delegation_level(out)
        out["delegation"] = deleg
        out["workflow_modes"] = classify_workflow_modes(out, deleg)
        out["latency_ms"] = round((time.perf_counter() - t0) * 1000, 2)
        if conv_id != "__bridge_hint__":
            row = {
                "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "v": ROUTER_VERSION,
                "conv_id": conv_id,
                "intent_text": intent_text[:300],
                "negated": st0["negated_clauses"][:6],
                "payload_kinds": st0["payload_kinds"],
                "oos_reason": out.get("reason", ""),
                "stage1_top6": out.get("stage1_top6", []),
                "stage2_status": out.get("stage2_status", "skipped"),
                "stage2_p_none": stage2_p_none,
                "stage3_used": bool(out.get("stage3_used")),
                "stage3_route": out.get("stage3_route", ""),
                "final_skills": [c["name"] for c in out.get("choices", [])],
                "final_choices": [
                    {
                        "name": c["name"],
                        "prob": c.get("prob"),
                        "routing_tier": c.get("routing_tier"),
                        "reasons": (c.get("reasons") or [])[:3],
                        "det": c.get("det"),
                        "lex_real": c.get("lex_real"),
                        "evidence": c.get("evidence"),
                        "excluded": bool(c.get("already_read")),
                    }
                    for c in out.get("choices", [])
                ],
                # v6.6 (E4): what was excluded this turn (already-open skills), which of them the owner actually
                # asked for, and which neighbours the exclusion-vacuum guard refused to promote
                "excluded": sorted(excl)[:40],
                "excluded_matched": list(out.get("excluded_matched") or [])[:12],
                "excluded_strong_det": list(out.get("excluded_strong_det") or [])[:6],
                "vacuum_suppressed": list(out.get("vacuum_suppressed") or [])[:6],
                "excluded_count": len(excl),
                "deleg_level": deleg.get("level", 0),
                "wf_modes": out["workflow_modes"].get("modes", []),
                "src": src or ("cli" if not conv_id or conv_id.startswith("cli:") else "bench" if conv_id == "__bench__" else "session"),
                "stage3_cached": bool(out.get("stage3_cached")),
                "stage3_seconds": out.get("stage3_seconds", 0.0),
                "stage3_error": out.get("stage3_error", ""),
                "stage3_choice": out.get("stage3_choice"),
                "latency_ms": out["latency_ms"],
                "total_ms": out["latency_ms"],
                "hint_chars": 0,
            }
            if decision_row is None:
                _append_decision_log(row)
            else:
                decision_row.update(row)
        return out

    idx = index_data or build_or_load_index(build_vectors=use_onnx)
    skills: list[dict[str, Any]] = idx.get("skills", [])
    idf_map: dict[str, float] = idx.get("idf", {})
    routing_rows: list[str] = idx.get("routing_rows", [])
    if not skills:
        return _finish({**base_out, "ok": False, "needs_skill": False, "noul_prob": 0.0, "choices": []})
    if st0.get("explicit_slash_modes") and is_conversational_only(_WF_MODE_WORD_RE.sub(" ", owner_text or "")):
        # v6.4-w3: "/goal", "/plan", "/goal продолжай": the switch IS the message. No skill / memory routing on the
        # leftover word, yet the turn is not dropped: `_finish` attaches its workflow modes (and the L2 of /boost).
        return _finish({**base_out, "needs_skill": False, "noul_prob": 0.02, "reason": "workflow_slash_only", "choices": []})

    # Stage 0 OOS gate (conversational / meta-orchestration / plan-status / agent-meta / textbook CS)
    oos = st0["oos_candidate"]
    if oos:
        anchors = ([] if oos in ("conversational_or_continuation_turn", "empty_intent_after_sanitize", "negated_action_info_question") else ([a for a in _domain_anchor_skills(pos_norm, skills) if a in ("skill-creator", "skill-manager")] if (oos == "plan_status_question" and len(pos_norm.split()) >= 12) else ([] if oos == "plan_status_question" else _domain_anchor_skills(pos_norm, skills))))
        if not anchors:
            return _finish({**base_out, "needs_skill": False, "noul_prob": 0.02, "reason": oos, "choices": []})
        base_out["oos_overridden_by"] = anchors[:4]

    n_skills = len(skills)
    skill_name_to_idx = {s["name"]: i for i, s in enumerate(skills)}

    # Stage 1A: lexical scoring on instruction text (x1.0) + demoted context sentences (x0.5) + multi-clause winners
    lex, reasons, hot_hints, strong = _score_lexical(instr_norm, skills, idf_map, skill_name_to_idx)
    if ctx_norm:
        lex_c, reasons_c, hot_c, _strong_c = _score_lexical(ctx_norm, skills, idf_map, skill_name_to_idx)
        for i in range(n_skills):
            if lex_c[i] > 0:
                lex[i] += 0.5 * lex_c[i]
                reasons[i].extend(f"ctx:{r}" for r in reasons_c[i][:2])
        for k_s, v_s in hot_c.items():
            hot_hints.setdefault(k_s, v_s)
    # v6.6 (E1): deterministic anchors found in the owner's instruction (context sentences never count)
    det_idx: set[int] = _det_anchor_indices(reasons, strong)

    # Stage 1A-topic (v6.4): the forwarded/pasted post is the SUBJECT of the owner's command. Exact evidence from it
    # (HOT_TRIGGER, skill name, exact trigger) counts x0.85 when the owner refers to it ("изучи как он сделан",
    # "разработай такой же скилл", "встроить туда это"), x0.40 otherwise; its bag-of-words noise only x0.25 / x0.15.
    topic_winners: set[int] = set()
    # v6.9 (R2): what the pasted topic alone added to each skill's lexical score -> `owner_lex` = honest lex minus it
    topic_add = [0.0] * n_skills
    # v6.9 (R2): "можешь это к нам интегрировать? <14 repos>" — the pasted repos are the SUBJECT of an integration
    # order (skill-manager / skill-creator), not the skill to run; their topic winners lose det / Tier-A status
    integrate_order = _v69_integrate_order(owner_norm)
    topic_demoted: set[int] = set()
    if topic_text:
        topic_norm = _norm(topic_text)
        lex_t, reasons_t, hot_t, strong_t = _score_lexical(topic_norm, skills, idf_map, skill_name_to_idx)
        w_exact = 0.85 if topic_ref else 0.40
        w_bag = 0.25 if topic_ref else 0.15
        if st0.get("topic_is_artifact"):
            w_exact, w_bag = 0.30, 0.10  # v6.9 (R1): an artifact FILE NAME is optional context, weaker than a post
        for i in range(n_skills):
            if lex_t[i] <= 0:
                continue
            w_i = w_exact if (i in strong_t or skills[i]["name"] in hot_t) else w_bag
            lex[i] += w_i * lex_t[i]
            topic_add[i] += w_i * lex_t[i]
            reasons[i].extend(f"topic:{r}" for r in reasons_t[i][:2])
        if topic_ref:
            for k_s, v_s in hot_t.items():
                hot_hints.setdefault(k_s, v_s)
            for i in sorted(range(n_skills), key=lambda ii: -lex_t[ii])[:2]:
                if lex_t[i] * w_exact >= 15.0 and (skills[i]["name"] in hot_t or i in strong_t):
                    topic_winners.add(i)
                    reasons[i].append(f"topic_winner:{round(lex_t[i] * w_exact, 1)}")
        if integrate_order and topic_winners:
            topic_demoted = set(topic_winners)
            for i in topic_demoted:
                reasons[i].append("topic_demoted:v69_integrate_subject")
            base_out["topic_demoted"] = sorted(skills[i]["name"] for i in topic_demoted)

    # v6.9 (R2): deterministic anchors on the OWNER's own words only (instruction + owner clauses + owner orders);
    # `det_idx` additionally holds the referenced topic's winners
    det_owner_idx: set[int] = set(det_idx)
    det_idx |= topic_winners - topic_demoted  # a referenced forwarded post's exact winner is the owner's explicit subject
    clause_winners: set[int] = set(topic_winners - topic_demoted)
    clause_best: set[int] = set()  # v6.4: a clause's OWN winner (not a co-hot skill) — used for OOB centrality
    clause_hot_orders: set[int] = set()  # v6.4: clause winner by a HOT rule inside an imperative clause
    if len(clauses) >= 2:
        for cl_idx, cl_txt in enumerate(clauses):
            cl_norm = _norm(cl_txt)
            if not cl_norm or len(_content_tokens(cl_norm)) < 2:
                continue
            cl_sc, cl_rs, cl_hot, cl_str = _score_lexical(cl_norm, skills, idf_map, skill_name_to_idx)
            for k_s, v_s in cl_hot.items():
                hot_hints.setdefault(k_s, v_s)
            strong.update(cl_str)
            cl_det = _det_anchor_indices(cl_rs, cl_str)
            det_idx |= cl_det
            det_owner_idx |= cl_det  # owner clauses are the owner's own words
            best_i = max(range(n_skills), key=lambda ii: cl_sc[ii])
            if cl_sc[best_i] >= 22.0 or (skills[best_i]["name"] in cl_hot and cl_sc[best_i] >= 18.0):
                clause_winners.add(best_i)
                clause_best.add(best_i)
                if skills[best_i]["name"] in cl_hot and (_IMPERATIVE_RE.search(cl_norm) or _FWD_OWNER_LEAD_RE.match(cl_txt)):
                    clause_hot_orders.add(best_i)
                boost_cl = max(lex[best_i], cl_sc[best_i]) + min(6.0, 0.2 * cl_sc[best_i])
                if boost_cl > lex[best_i]:
                    lex[best_i] = boost_cl
                reasons[best_i].append(f"clause_{cl_idx + 1}_win:{round(cl_sc[best_i], 1)}")
            for hh_name in cl_hot:
                hh_idx = skill_name_to_idx.get(hh_name)
                if hh_idx is not None and cl_sc[hh_idx] >= 18.0:
                    clause_winners.add(hh_idx)
                    # v6.4: a curated HOT intent inside its own clause keeps its clause-level score even when it lives
                    # in a demoted context sentence ("конфиг это всё, от роутера и десижн модели..." -> harness-creator)
                    if hh_idx != best_i and cl_sc[hh_idx] > lex[hh_idx]:
                        lex[hh_idx] = cl_sc[hh_idx]
                        reasons[hh_idx].append(f"clause_{cl_idx + 1}_hot:{round(cl_sc[hh_idx], 1)}")
    if len(hot_hints) >= 2:
        for hh_name in hot_hints:
            hh_idx = skill_name_to_idx.get(hh_name)
            if hh_idx is not None and lex[hh_idx] >= 18.0:
                clause_winners.add(hh_idx)
    if len(clause_winners) >= 2:
        # v6.4: never SHRINK k_final here (the old `min(..., 3)` cut 4-intent requests down to 3)
        k_final = min(max(k_final, len(clause_winners)), 4)
    # v6.9: the v6.9 rules are OWNER-level orders — read on the whole owner text once, at full weight. Per-sentence scoring
    # halves a rule that lands in a demoted context sentence ("я думал коллаж можно ... упаковать. ... не в полный
    # экран" gave manus-slides 13.6 < the 18 every rescue / preservation pass requires).
    for nm_r, pts_r, tag_r, strong_r, _p_r in _v69_rule_orders(owner_norm):
        i_r = _resolve_skill_idx(nm_r, skill_name_to_idx)
        if i_r is None:
            continue
        if lex[i_r] < pts_r:
            lex[i_r] = pts_r
            reasons[i_r].append(f"{tag_r}:owner_floor")
        if strong_r:
            strong.add(i_r)
            det_idx.add(i_r)
            det_owner_idx.add(i_r)
            eff_r = skills[i_r]["name"]
            hint_r = _HOT_HINT_BY_SKILL.get(eff_r) or _HOT_HINT_BY_SKILL.get(nm_r)
            if hint_r:
                hot_hints.setdefault(eff_r, hint_r)

    # Gentle file-type hint (`__file_ext_pdf__` + read/open verb)
    if st0["file_exts"] and _READ_VERB_RE.search(pos_norm):
        for ext in st0["file_exts"]:
            sk_ext = _EXT_TO_SKILL.get(ext)
            if sk_ext and sk_ext in skill_name_to_idx:
                lex[skill_name_to_idx[sk_ext]] += 5.0
                reasons[skill_name_to_idx[sk_ext]].append(f"file_ext:{ext}")

    # Scoped negation penalty (-35) for skills matched by negated clauses
    # (match tier: 0 = HOT_TRIGGER / name, 1 = primary trigger, 2 = stem; -pre-penalty score; name) -> most relevant first
    negated_skills: list[tuple[int, float, str]] = []
    if st0["negated_clauses"]:
        neg_norm = _norm(" ; ".join(st0["negated_clauses"]))
        neg_stems = [(st, True) for st in st0["negated_stems"]]
        neg_hot = set()
        for keywords, skill_name, _h in HOT_TRIGGERS:
            if any(_has_word_prefix(neg_norm, _norm(kw).strip()) for kw in keywords):
                neg_hot.add(skill_name)
        texts = _skill_texts(skills)
        for i, s in enumerate(skills):
            s_name, s_name_sp, _tr, _de, _wh, prim = texts[i]
            hit = s["name"] in neg_hot or (len(s_name) >= 3 and _has_word_prefix(neg_norm, s_name))
            tier = 0
            if not hit:
                tier = 1
                for trig in s.get("triggers", [])[:6]:
                    tn = _norm(trig).strip()
                    if len(tn) >= 3 and _has_word_prefix(neg_norm, tn):
                        hit = True
                        break
            if not hit:
                tier = 2
                hit = any(len(st) >= 2 and (_has_word_prefix(s_name_sp, st, op) or _has_word_prefix(prim, st, op)) for st, op in neg_stems)
            if hit:
                pen = 8.0 if i in strong else NEGATION_PENALTY
                lex[i] -= pen
                reasons[i].append(f"negated:-{pen:g}")
                negated_skills.append((tier, -(lex[i] + pen), s["name"]))
    base_out["negated_skills"] = [nm for _t, _sc, nm in sorted(negated_skills)][:8]
    # v6.6 (E1): explicit owner orders are deterministic anchors; a negated skill ("без X", "не используй X") is not
    for nm_o, _p_o in _owner_order_skills(owner_norm):
        i_o_det = _resolve_skill_idx(nm_o, skill_name_to_idx)
        if i_o_det is not None:
            det_idx.add(i_o_det)
            det_owner_idx.add(i_o_det)
    for _t_n, _sc_n, nm_n in negated_skills:
        det_idx.discard(skill_name_to_idx.get(nm_n, -1))
        det_owner_idx.discard(skill_name_to_idx.get(nm_n, -1))

    # v6.6 (E1): `orig_lex_arr` is the honest lexical score (`lex_real`): it is frozen BEFORE the ONNX / v6-head boosts
    # and is what the shortlist gate and the Tier-A evidence floor read.
    orig_lex_arr = list(lex)
    raw_scores = list(lex)
    onnx_sim = [0.0] * n_skills

    # Stage 1B: multi-prototype ONNX on the POSITIVE intent text only
    onnx_used = False
    onnx_text = _ws(_S0_FILE_TOKEN_RE.sub(" ", pos_text))
    if use_onnx and onnx_text and _ONNX.ensure_loaded() and _ONNX.proto_vecs is not None and len(_ONNX.proto_skill_idx) > 0:
        try:
            np = _ONNX.np
            # v6.4: snapshot + alignment guard. Prototype rows index the skill list they were built for; a catalog
            # change (new skill inserted alphabetically) shifts every later index, so stale vectors must be skipped.
            pv_snap = _ONNX.proto_vecs
            pidx_snap = _ONNX.proto_skill_idx
            proto_sig = getattr(_ONNX, "proto_sig", "")
            if (
                pv_snap.shape[0] != len(pidx_snap)
                or (pidx_snap and max(pidx_snap) >= n_skills)
                or (proto_sig and idx.get("sig") and proto_sig != idx.get("sig"))
            ):
                raise ValueError("onnx_prototypes_misaligned_with_index")
            q_vec = _ONNX.encode([onnx_text])[0]
            sims = pv_snap @ q_vec
            max_sim_per_skill = np.full(n_skills, -1.0, dtype=np.float32)
            np.maximum.at(max_sim_per_skill, pidx_snap, sims)
            for i in range(n_skills):
                sim_val = float(max_sim_per_skill[i])
                onnx_sim[i] = sim_val
                floor = 0.48 if lex[i] <= 0.0 else 0.32
                if sim_val > floor:
                    vec_boost = (sim_val - floor) * 38.0
                    if sim_val >= 0.58:
                        vec_boost += (sim_val - 0.58) * 25.0
                    raw_scores[i] += vec_boost
                    if sim_val >= 0.48:
                        reasons[i].append(f"onnx:{sim_val:.2f}")
            if _ONNX.neg_vecs is not None and len(_ONNX.neg_meta) > 0 and _ONNX.neg_vecs.shape[0] == len(_ONNX.neg_meta):
                neg_sims = _ONNX.neg_vecs @ q_vec
                for n_idx, n_sim in enumerate(neg_sims.tolist()):
                    if n_sim >= 0.64:
                        meta = _ONNX.neg_meta[n_idx]
                        f_i = int(meta["from_idx"])
                        t_i = int(meta["to_idx"])
                        if raw_scores[f_i] > 4.0:
                            pen = (n_sim - 0.60) * 22.0
                            raw_scores[f_i] = max(0.0, raw_scores[f_i] - pen)
                            raw_scores[t_i] += pen + 5.0
                            reasons[t_i].append(f"onnx_redirect:{meta['from_skill']}")
            onnx_used = True
        except Exception:
            pass
    # Stage 1C: Router v6.1 Clause-MIL ASL Calibrated Head (`the heads directory/current.json`) + exclude_skills handling
    excluded_matched_names: set[str] = set()
    # v6.6 (E3) exclusion vacuum: the skill the owner actually named is already open in this epoch (`exclude_skills`).
    # Its weak neighbours must not float up into a false Tier-A just because the real target left the ranking.
    excluded_strong_det: list[str] = []
    if excl:
        for i_ex, s_ex in enumerate(skills):
            nm_ex = s_ex["name"].lower()
            if nm_ex in excl:
                if lex[i_ex] >= 10.0 or raw_scores[i_ex] >= 14.0 or s_ex["name"] in hot_hints or i_ex in clause_winners:
                    excluded_matched_names.add(s_ex["name"])
                if i_ex in det_idx and orig_lex_arr[i_ex] >= 40.0:
                    excluded_strong_det.append(s_ex["name"])
                det_idx.discard(i_ex)
                det_owner_idx.discard(i_ex)
                orig_lex_arr[i_ex] = 0.0
                lex[i_ex] = 0.0
                raw_scores[i_ex] = 0.0
                onnx_sim[i_ex] = 0.0
                clause_winners.discard(i_ex)
                hot_hints.pop(s_ex["name"], None)
        if excluded_strong_det:
            base_out["excluded_strong_det"] = sorted(excluded_strong_det)

    proto_onnx_sim = list(onnx_sim)
    v6_used = False
    v6_selected_idxs: list[int] = []
    rv6_known_names: set[str] = set()
    rv6 = _get_router_v6() if use_onnx else None
    if rv6 is not None and onnx_text:
        try:
            sc_v6 = rv6.scores(pos_text or intent_text or query)
            sel_unfiltered, _abst_unfiltered = rv6.decide(sc_v6, top_k=max(k_final, 4), exclude_skills=None)
            sel_filtered, abst_filtered = rv6.decide(sc_v6, top_k=max(k_final, 4), exclude_skills=excl if excl else None)
            v6_used = True
            onnx_used = True
            base_out["v6_used"] = True
            base_out["v6_bundle"] = _RV6_CACHE.get("version", "v6_1")
            base_out["v6_p_no_skill"] = round(float(sc_v6["p_no_skill"]), 4)
            for idx_u in sel_unfiltered:
                nm_u = rv6.skill_names[int(idx_u)]
                if nm_u.lower() in excl:
                    excluded_matched_names.add(nm_u)
            if excl and excluded_matched_names and abst_filtered and not hot_hints:
                return _finish(
                    {
                        **base_out,
                        "onnx_used": True,
                        "needs_skill": False,
                        "noul_prob": 0.04,
                        "reason": "all_matched_skills_excluded",
                        "excluded_matched": sorted(excluded_matched_names),
                        "choices": [],
                    }
                )
            p_arr = sc_v6["p"]
            p_no_v6 = float(sc_v6["p_no_skill"])
            for rank_v6, idx_f in enumerate(sel_filtered):
                nm_f = rv6.skill_names[int(idx_f)]
                if nm_f.lower() in excl:
                    continue
                s_idx = skill_name_to_idx.get(nm_f)
                if s_idx is None:
                    continue
                p_val = float(p_arr[int(idx_f)])
                tau_val = float(rv6.tau[int(idx_f)])
                orig_lex = lex[s_idx]
                in_hot = nm_f in hot_hints
                if (orig_lex < 6.0 and not in_hot and p_no_v6 >= 0.66 and p_val < 0.92) or (
                    p_no_v6 >= 0.78 and orig_lex < 26.0 and not in_hot
                ):
                    continue
                v6_selected_idxs.append(s_idx)
                if in_hot or (orig_lex >= 26.0 and p_no_v6 < 0.74) or (orig_lex >= 14.0 and p_no_v6 < 0.68) or (p_no_v6 < 0.58 and p_val >= 0.84):
                    boost_v6 = (58.0 if rank_v6 == 0 else 48.0) + 25.0 * p_val
                else:
                    boost_v6 = (34.0 if rank_v6 == 0 else 28.0) + 16.0 * p_val
                if boost_v6 > raw_scores[s_idx]:
                    raw_scores[s_idx] = boost_v6
                # v6.6 (E1): the v6 head no longer lifts `lex` to 8.0 — a candidate without a single shared word must
                # not pass the lexical half of the shortlist gate ("письмо без меня не отправлять" -> python-fullstack-dev)
                onnx_sim[s_idx] = max(onnx_sim[s_idx], p_val)
                reasons[s_idx].append(f"v6_asl:{p_val:.2f}>={tau_val:.2f}")
                if len(sel_filtered) >= 2 and (orig_lex >= 12.0 or in_hot or p_no_v6 < 0.62):
                    clause_winners.add(s_idx)
            if len(sel_filtered) >= 2:
                k_final = min(max(k_final, len(sel_filtered)), 4)
            order_v6 = sc_v6["p"].argsort()[::-1][:8]
            for idx_top in order_v6:
                nm_t = rv6.skill_names[int(idx_top)]
                if nm_t.lower() in excl:
                    continue
                s_idx = skill_name_to_idx.get(nm_t)
                if s_idx is not None and s_idx not in v6_selected_idxs:
                    p_val = float(p_arr[int(idx_top)])
                    onnx_sim[s_idx] = max(onnx_sim[s_idx], p_val)
                    if p_val >= 0.45:
                        raw_scores[s_idx] += (p_val - 0.40) * 22.0
                        reasons[s_idx].append(f"v6_cand:{p_val:.2f}")
            # Out-of-V6-Bundle Parity Calibration: ensure skills added after v6 training (not in rv6.skill_names)
            # compete on an equal footing with v6_asl boosted skills when lexical/trigger/ONNX evidence is strong.
            rv6_known = {str(x) for x in rv6.skill_names}
            rv6_known_names.update(rv6_known)
            for s_idx, s_obj in enumerate(skills):
                nm_oob = s_obj["name"]
                if nm_oob in rv6_known or nm_oob.lower() in excl:
                    continue
                in_hot_oob = nm_oob in hot_hints
                if in_hot_oob or lex[s_idx] >= 16.0 or (lex[s_idx] >= 10.0 and onnx_sim[s_idx] >= 0.54):
                    oob_p = min(0.96, max(onnx_sim[s_idx], min(1.0, lex[s_idx] / 32.0)))
                    boost_oob = (58.0 if in_hot_oob or lex[s_idx] >= 22.0 else 48.0) + 25.0 * oob_p
                    if boost_oob > raw_scores[s_idx]:
                        raw_scores[s_idx] = boost_oob
                    onnx_sim[s_idx] = max(onnx_sim[s_idx], oob_p)
                    reasons[s_idx].append(f"oob_parity:{oob_p:.2f}")
                    v6_selected_idxs.append(s_idx)
        except Exception:
            pass

    # v6.4: false-friend vetoes decided on the OWNER's words survive every later boost (ONNX / v6 / OOB parity)
    vetoed = _v64_veto_skills(owner_norm)
    for v_name in vetoed:
        v_idx = skill_name_to_idx.get(v_name)
        if v_idx is None:
            continue
        if raw_scores[v_idx] > 4.0 or lex[v_idx] > 1.0:
            reasons[v_idx].append("veto:v64_false_friend")
        raw_scores[v_idx] = min(raw_scores[v_idx], 4.0)
        lex[v_idx] = min(lex[v_idx], 1.0)
        orig_lex_arr[v_idx] = min(orig_lex_arr[v_idx], 1.0)
        onnx_sim[v_idx] = min(onnx_sim[v_idx], 0.30)
        clause_winners.discard(v_idx)
        strong.discard(v_idx)
        det_idx.discard(v_idx)
        det_owner_idx.discard(v_idx)
        hot_hints.pop(v_name, None)
        v6_selected_idxs = [x for x in v6_selected_idxs if x != v_idx]
    if vetoed:
        base_out["vetoed_skills"] = sorted(vetoed)
    # v6.6: an emotional remark to the agent ("капец ...", "ты что ...", "почему ты не ...") is not a task. Only a
    # deterministic anchor survives it; every bag-of-words / embedding-only candidate is capped below the shortlist gate.
    _emo_re = globals().get("_V66_EMOTIONAL_LEAD_RE") or _V66_EMO_LEAD_DEFAULT_RE
    emotional_lead = bool(_emo_re.search(owner_norm))
    if emotional_lead:
        base_out["emotional_lead"] = True
        for e_idx in range(n_skills):
            if e_idx in det_idx:
                continue
            if raw_scores[e_idx] > 4.0 or lex[e_idx] > 1.0:
                reasons[e_idx].append("veto:v66_emotional_lead_no_anchor")
            raw_scores[e_idx] = min(raw_scores[e_idx], 4.0)
            lex[e_idx] = min(lex[e_idx], 1.0)
            orig_lex_arr[e_idx] = min(orig_lex_arr[e_idx], 1.0)
            onnx_sim[e_idx] = min(onnx_sim[e_idx], 0.30)
            clause_winners.discard(e_idx)
        v6_selected_idxs = [x for x in v6_selected_idxs if x in det_idx]

    if excl and excluded_matched_names and not v6_selected_idxs and not hot_hints and max(lex, default=0.0) < 18.0:
        return _finish(
            {
                **base_out,
                "onnx_used": onnx_used,
                "needs_skill": False,
                "noul_prob": 0.04,
                "reason": "all_matched_skills_excluded",
                "excluded_matched": sorted(excluded_matched_names),
                "choices": [],
            }
        )

    base_out["onnx_used"] = onnx_used
    base_out["excluded_matched"] = sorted(excluded_matched_names)
    if excluded_strong_det:
        base_out["excluded_strong_det"] = sorted(excluded_strong_det)

    # Stage 1 gate (v6.6): HONEST lexical `lex_real` >= 4.0 OR onnx >= 0.68, then shortlist Top-6 with score >= 6.5
    ranked = sorted(range(n_skills), key=lambda i_: (-raw_scores[i_], skills[i_]["name"]))
    shortlist = [
        i for i in ranked[:60]
        if skills[i]["name"].lower() not in excl and raw_scores[i] >= 6.5 and (orig_lex_arr[i] >= 4.0 or onnx_sim[i] >= 0.68)
    ][:6]
    base_out["stage1_top6"] = [
        {
            "name": skills[i]["name"],
            "score": round(raw_scores[i], 2),
            "lex": round(lex[i], 2),
            "lex_real": round(orig_lex_arr[i], 2),
            "onnx": round(onnx_sim[i], 3),
            "det": i in det_idx,
        }
        for i in shortlist
    ]
    if not shortlist:
        return _finish({**base_out, "needs_skill": False, "noul_prob": 0.08, "reason": "stage1_empty_shortlist", "choices": []})

    top1_score = raw_scores[shortlist[0]]
    noul_prob = round(1.0 / (1.0 + math.exp(-(top1_score - 9.5) / 4.2)), 3)
    temp = 6.5
    exps = [math.exp((raw_scores[i] - top1_score) / temp) for i in shortlist]
    sum_exps = sum(exps) or 1.0
    s1_prob = {i: e / sum_exps for i, e in zip(shortlist, exps)}

    # v6.9 (R2): does the candidate's lexical / deterministic evidence come from the OWNER's own words? Without a
    # separated topic everything is the owner's; with one, a topic-only anchor ("[REA-Video] ... [HyperFrames]" inside a
    # pasted post) can no longer override a FRIDA abstain on its own.
    def _owner_lex(i_: int) -> float:
        return max(0.0, orig_lex_arr[i_] - topic_add[i_])

    def _owner_supported(i_: int) -> bool:
        if i_ in topic_demoted:
            return False
        if not topic_text:
            return True
        return i_ in det_owner_idx or _owner_lex(i_) >= ABSTAIN_DET_TIER_B_MIN_LEX

    # Stage 2: FRIDA-Decisions on :8216 (fast-lock unambiguous Stage-1 hits; GPU rerank gray-zone / close-margin / OOS)
    final: list[tuple[int, float]] = []
    s2 = None
    s2_p_none = None
    stage2_status = "unreachable"

    def _s2_cand_desc(s_obj: dict[str, Any]) -> str:
        nm_ = s_obj["name"]
        parts_ = [str(s_obj.get("desc", ""))[:220]]
        trs_ = s_obj.get("triggers") or []
        if trs_:
            parts_.append("Триггеры: " + ", ".join(str(t) for t in trs_[:8]))
        hh_ = hot_hints.get(nm_, "")
        if hh_:
            parts_.append(str(hh_)[:160])
        return " | ".join(p for p in parts_ if p)[:420]

    cands = [{"name": skills[i]["name"], "description": _s2_cand_desc(skills[i])} for i in shortlist]
    # v6.4: FRIDA pairs see only intent[:220] — give every owner clause (and the forwarded-post topic) a share of it
    s2_intent = pos_text or intent_text
    # Whole-message request stays v6.3-identical; only a forwarded-topic request is condensed so the topic anchors fit
    # into the 220-char window (per-clause requests below add multi-intent recall).
    if topic_text and len(s2_intent) > 220:
        s2_intent = _stage2_condensed_intent(clauses, str(st0.get("topic_digest") or ""))
        base_out["stage2_intent"] = s2_intent
    if not use_stage2:
        stage2_status = "disabled"
    elif len(clauses) >= 2:
        # v6.4: multi-intent -> whole message + each owner clause in ONE batched FRIDA forward, fused per skill
        s2 = _stage2_frida_decide_multi([s2_intent, *clauses[:4]], cands, top_k=k_final)
        if s2 is not None and s2.get("per_intent"):
            base_out["stage2_per_intent"] = s2["per_intent"]
    else:
        # v6.3: Always consult live GPU Stage 2 FRIDA (:8216, ~40ms) when reachable — no fast_stage1_lock bypass!
        s2 = _stage2_frida_decide(s2_intent, cands, top_k=k_final)

    by_name = {skills[i]["name"]: i for i in shortlist}
    i0 = shortlist[0]
    nm0 = skills[i0]["name"]
    owner_ok0 = _owner_supported(i0)

    def _apply_stage3() -> bool:
        """Stage 3 cloud System One on the shortlist. True = a usable verdict (a choice or an explicit none)."""
        started = time.perf_counter()
        s3 = _stage3_cloud_decide(pos_text or intent_text, cands)
        base_out["stage3_seconds"] = round(time.perf_counter() - started, 4)
        if s3 and not s3.get("error"):
            base_out["stage3_used"] = True
            base_out["jev_used"] = True
            base_out["stage3_route"] = s3.get("route", "gemini")
            base_out["stage3_cached"] = bool(s3.get("cached"))
            base_out["stage3_cost_usd"] = 0.0 if s3.get("cached") else s3.get("cost_usd")
            base_out["stage3_choice"] = s3.get("choice")
            if s3.get("fallback_from"):
                base_out["stage3_fallback_from"] = s3["fallback_from"]
            probs3 = s3.get("probabilities") or {}
            fit_probs = s3.get("fit_probs") or {}
            ch3 = s3.get("choice", "")
            none_prob = float(probs3.get("__none__", 0.0) or 0.0)
            base_out["stage3_none_prob"] = round(none_prob, 4)
            blocked = vetoed | {nm for _t, _sc, nm in negated_skills}
            picks = []
            for nm3, i3 in by_name.items():
                if nm3 in blocked or nm3.lower() in excl:
                    continue
                fit = float(fit_probs.get(nm3, 0.0) or 0.0)
                ch_p = float(probs3.get(nm3, 0.0) or 0.0)
                is_owner_det = (
                    i3 in det_idx
                    and _owner_supported(i3)
                    and orig_lex_arr[i3] >= ABSTAIN_DET_TIER_B_MIN_LEX
                    and fit >= 0.15
                    and none_prob < 0.78
                )
                if (
                    (nm3 == ch3 and ch3 != "__none__" and none_prob < 0.55)
                    or (fit >= 0.50 and none_prob < 0.75)
                    or is_owner_det
                ):
                    det_floor = 0.56 if (is_owner_det and orig_lex_arr[i3] >= 55.0) else (0.48 if is_owner_det else 0.0)
                    picks.append((i3, max(ch_p, fit, det_floor)))
            picks.sort(key=lambda kv: -kv[1])
            final[:] = picks[:min(k_final, 3)]
            base_out["stage3_selected"] = [skills[i]["name"] for i, _p in final]
            base_out["stage3_fit_probs"] = fit_probs
            return True
        s3_fail = s3 or {}
        base_out["stage3_error"] = s3_fail.get("error", "no_result")
        if s3_fail.get("route_errors"):
            base_out["stage3_route_errors"] = s3_fail["route_errors"]
        return False

    if s2 is not None:
        stage2_status = str(s2.get("status"))
        try:
            s2_p_none = round(float(s2.get("p_none", 0.0)), 4)
        except (TypeError, ValueError):
            s2_p_none = None
        all_sc = s2.get("all_scores") or {}
        selected = _s2_names(s2.get("selected"))

        is_overwhelming_s1 = owner_ok0 and (
            (
                top1_score >= 80.0
                and orig_lex_arr[i0] >= S2_LEX_V65_70
                and onnx_sim[i0] >= 0.70
                and (nm0 in hot_hints or i0 in strong)
            )
            or (
                top1_score >= 80.0
                and orig_lex_arr[i0] >= 25.0
                and onnx_sim[i0] >= 0.90
                and (s2_p_none is None or s2_p_none < 0.98)
            )
            or (
                nm0 in hot_hints
                and orig_lex_arr[i0] >= S2_LEX_V65_50
                and top1_score >= 60.0
                and (s2_p_none is None or s2_p_none < 0.90)
            )
        )
        p_none_ok = s2_p_none is None or s2_p_none < 0.90
        det_rescue_a0 = owner_ok0 and i0 in det_idx and orig_lex_arr[i0] >= 55.0 and p_none_ok
        local_anchor = len(clauses) <= 1 and (is_overwhelming_s1 or det_rescue_a0)

        if stage2_status == "accept":
            scored_accept: list[tuple[int, float]] = []
            for rank_s, i in enumerate(shortlist):
                nm = skills[i]["name"]
                comb = _s2_metric(all_sc, nm, "combined") or _s2_metric(all_sc, nm, "fit_prob")
                fp_val = _s2_metric(all_sc, nm, "fit_prob")
                ch_val = _s2_metric(all_sc, nm, "choice_prob")
                s1_norm = min(1.0, raw_scores[i] / 120.0) + (0.12 if nm in hot_hints else 0.0) + (0.06 if skills[i].get("tier") == 1 else 0.0)
                # v6.4: FRIDA accepted a DIFFERENT skill, but the Stage-1 top-1 has overwhelming deterministic evidence
                # (HOT rule + strong lexical + v6/ONNX pick): keep both — "посмотри в плауде встречу ... сформулируй
                # задачи" = plaud + meeting-analyzer; "надо скилл обновить вызова клода" = claude-api + skill-creator.
                overwhelming_top1 = (
                    rank_s == 0
                    and nm in hot_hints
                    and raw_scores[i] >= 66.0
                    and lex[i] >= S2_LEX_V65_40
                    and (i in v6_selected_idxs or onnx_sim[i] >= 0.70)
                    and (s2_p_none is None or s2_p_none < 0.70)
                )
                if nm in selected or (rank_s == 0 and nm in hot_hints and fp_val >= 0.48) or overwhelming_top1:
                    cal_p = min(0.99, 0.45 * comb + 0.55 * s1_norm)
                    if cal_p >= 0.35:
                        scored_accept.append((i, cal_p))
                else:
                    # Secondary candidate: require either strong Stage 2 fit, multi-clause winner, or co-anchored v6 pair
                    is_multi_clause_win = (len(clauses) >= 2 or i in topic_winners) and i in clause_winners and fp_val >= 0.32
                    is_co_anchor = (
                        i in v6_selected_idxs
                        and lex[i] >= 18.0
                        and (nm in hot_hints or i in strong)
                        and fp_val >= 0.24
                        and (s2_p_none is None or s2_p_none < 0.45)
                    )
                    if (fp_val >= 0.48 and ch_val >= 0.16) or is_multi_clause_win or is_co_anchor:
                        cal_p = 0.52 * comb + 0.48 * min(0.85, s1_norm)
                        if is_co_anchor and cal_p < 0.42:
                            cal_p = 0.44
                        if cal_p >= 0.35:
                            scored_accept.append((i, cal_p))
            scored_accept.sort(key=lambda kv: -kv[1])
            if not scored_accept and owner_ok0 and raw_scores[i0] >= 55.0 and onnx_sim[i0] >= 0.70:
                if stage3_enabled and _apply_stage3():
                    stage2_status = "accept_rescued_stage3" if final else "stage3_abstain"
                else:
                    scored_accept.append((i0, round(max(0.55, min(0.75, raw_scores[i0] / 120.0)), 3)))
                    reasons[i0].append("v76_accept_empty_rescue")
            if not base_out["stage3_used"]:
                final.extend(scored_accept[:k_final])
        elif stage2_status == "abstain":
            # Only rescue if Stage 1 has an overwhelming multi-signal anchor (score>=80, lex>=70, onnx>=0.70)
            # OR Stage 2 p_none is moderate (<0.76) with an exact multi-word trigger + v6 match
            fp0 = _s2_metric(all_sc, nm0, "fit_prob")
            comb0 = _s2_metric(all_sc, nm0, "combined") or fp0
            # v6.9 (R2): every override below must stand on the OWNER's words — an anchor found only in a separated
            # pasted post (topic) does not outvote FRIDA ("можешь это к нам интегрировать? <14 repos>" -> video-editor)
            # v6.6 (E1): a strong deterministic anchor outvotes a FRIDA abstain ("manus-slides" with lex 95 was dropped at
            # p_none 0.766): det + lex_real >= 55 + p_none < 0.90 -> Tier-A floor 0.62; a weaker det -> Tier-B 0.50.
            # v6.6-r2: the anchor is looked up in the WHOLE shortlist, not only at rank 0 — a semantic look-alike without an
            # anchor may outrank it ("звучит как нейрослоп": ru-text 81.7 [onnx 0.95, lex 12] > de-ai-ify 71.1 [HOT, lex 30]),
            # and the Tier-B floor follows the E2 scale: one anchor = 18, the same floor that OOB preservation below uses
            # (v6.5's 40 needed ~2 capped stems on top of the rule: "добавь к текущему рою фейблы 5.2" -> agent-swarm with
            # lex_real 26 was dropped at p_none 0.79). Vetoed / excluded / negated skills are never in `det_idx`.
            # -1: no owner-anchored candidate in the shortlist (v6.9: topic-only anchors do not count here)
            i_det = next((i for i in shortlist if i in det_idx and _owner_supported(i)), -1)
            det_lex = orig_lex_arr[i_det] if i_det >= 0 else 0.0
            det_rescue_a = i_det >= 0 and det_lex >= 55.0 and p_none_ok
            det_rescue_b = i_det >= 0 and det_lex >= ABSTAIN_DET_TIER_B_MIN_LEX and p_none_ok
            s3_done = bool(
                stage3_enabled and not local_anchor and s2_p_none is not None and s2_p_none < 0.88 and owner_ok0
                and (top1_score >= 32.0 or onnx_sim[i0] >= 0.58 or len(clauses) >= 2)
                and _apply_stage3()
            )
            if s3_done:
                stage2_status = "abstain_colloquial_stage3" if final else "stage3_abstain"
            elif is_overwhelming_s1 or det_rescue_a0 or (
                owner_ok0
                and top1_score >= 66.0
                and lex[i0] >= 22.0
                and (nm0 in hot_hints or i0 in strong)
                and (i0 in v6_selected_idxs or fp0 >= 0.35)
                and (s2_p_none is None or s2_p_none < 0.76)
            ):
                cal_p0 = max(
                    0.62 if det_rescue_a0 else (0.55 if is_overwhelming_s1 else 0.45),
                    0.50 * comb0 + 0.50 * min(0.92, raw_scores[i0] / 72.0),
                )
                final.append((i0, cal_p0))
                stage2_status = "abstain_overridden_by_det_anchor" if det_rescue_a0 else "abstain_overridden_by_exact_stage1"
                # Check if a co-anchored pair (e.g. skill-creator + skill-manager) also has strong exact lexical match
                for i_next in shortlist[1:k_final]:
                    nm_n = skills[i_next]["name"]
                    fp_n = _s2_metric(all_sc, nm_n, "fit_prob")
                    if (
                        i_next in v6_selected_idxs
                        and lex[i_next] >= 20.0
                        and (nm_n in hot_hints or i_next in strong)
                        and fp_n >= 0.18
                        and _owner_supported(i_next)
                    ):
                        final.append((i_next, max(0.38, 0.50 * fp_n + 0.40)))
            elif det_rescue_a:  # the anchored candidate sits below a non-anchored top-1
                nm_d = skills[i_det]["name"]
                comb_d = _s2_metric(all_sc, nm_d, "combined") or _s2_metric(all_sc, nm_d, "fit_prob")
                final.append((i_det, max(0.62, 0.50 * comb_d + 0.50 * min(0.92, raw_scores[i_det] / 72.0))))
                stage2_status = "abstain_overridden_by_det_anchor"
            elif det_rescue_b:
                final.append((i_det, 0.50))
                stage2_status = "abstain_det_anchor_tier_b"
            elif (
                # v6.9 (R3): FRIDA abstains on colloquial phrasing (51 % of 30d turns) although Stage 1 holds a strong
                # owner-intent semantic + lexical match -> Stage 3 (when enabled) or a Tier-B 0.46 instead of `[]`.
                # Vetoed (e.g. cert-badge-factory on "дипломы коллажом на слайде"), excluded, negated -> never.
                s2_p_none is not None
                and s2_p_none < 0.92
                and onnx_sim[i0] >= 0.86
                and _owner_lex(i0) >= 22.0
                and owner_ok0
                and nm0 not in vetoed
                and nm0.lower() not in excl
                and nm0 not in {nm_ng for _t_ng, _sc_ng, nm_ng in negated_skills}
            ):
                final.append((i0, 0.46))
                reasons[i0].append("v69_colloquial_rescue_tier_b")
                stage2_status = "abstain_colloquial_rescue_tier_b"
        else:  # review (gray zone)
            if local_anchor:
                final.append((i0, 0.62))
            elif stage3_enabled:
                _apply_stage3()
            if not base_out["stage3_used"]:
                for rank_r, i in enumerate(shortlist):
                    if local_anchor and i == i0:
                        continue
                    nm_r = skills[i]["name"]
                    fp_r = _s2_metric(all_sc, nm_r, "fit_prob")
                    comb_r = _s2_metric(all_sc, nm_r, "combined") or fp_r
                    is_strong_s1_review = (
                        (raw_scores[i] >= 80.0 and lex[i] >= S2_LEX_V65_70 and onnx_sim[i] >= 0.70)
                        or (
                            raw_scores[i] >= 58.0
                            and lex[i] >= S2_LEX_V65_48
                            and (nm_r in hot_hints or i in strong)
                            # v6.6-r2: in the gray zone an anchored candidate keeps its place at any rank ("манус ...
                            # manus mcp seedance": the named `manus` sat at rank 1 behind video-generation and was lost)
                            and (
                                rank_r == 0
                                or (i in v6_selected_idxs and lex[i] >= S2_LEX_V65_55)
                                or (i in det_idx and orig_lex_arr[i] >= S2_LEX_V65_48)
                            )
                        )
                    )
                    if (raw_scores[i] >= 18.0 and fp_r >= 0.32 or is_strong_s1_review) and len(final) < k_final:
                        cal_pr = max(comb_r, 0.50 * comb_r + 0.50 * min(0.92, raw_scores[i] / 72.0))
                        if is_strong_s1_review and cal_pr < 0.52:
                            cal_pr = round(0.45 + min(0.45, raw_scores[i] / 220.0), 3)
                        if cal_pr >= 0.35:
                            final.append((i, cal_pr))
        # v6.6-r3 monotonic Stage-2 anchor guarantee: an `accept` or `review` verdict on a weak neighbour (e.g.
        # `meeting-analyzer` at cal_p < 0.45 on "посмотри запись нашей сегодняшней встречи с катей") must never drop a
        # deterministic anchor `det_idx` that `abstain` at p_none < 0.90 would have kept.
        if not base_out["stage3_used"] and (s2_p_none is None or s2_p_none < 0.90):
            # v6.9 (R2) + v7.0: preserve owner-supported deterministic anchors across multi-intent clauses
            i_det_m = next((i for i in shortlist if i in det_idx and _owner_supported(i)), -1)
            if i_det_m >= 0:
                det_lex_m = orig_lex_arr[i_det_m]
                if det_lex_m >= 55.0 and not any(fi == i_det_m and fp >= 0.62 for fi, fp in final):
                    nm_dm = skills[i_det_m]["name"]
                    comb_dm = _s2_metric(all_sc, nm_dm, "combined") or _s2_metric(all_sc, nm_dm, "fit_prob")
                    p_dm = max(0.62, 0.50 * comb_dm + 0.50 * min(0.92, raw_scores[i_det_m] / 72.0))
                    final = [(fi, max(fp, p_dm) if fi == i_det_m else fp) for fi, fp in final]
                    if not any(fi == i_det_m for fi, _ in final):
                        final.append((i_det_m, p_dm))
                    final.sort(key=lambda kv: -kv[1])
                elif det_lex_m >= ABSTAIN_DET_TIER_B_MIN_LEX and not any(fp >= 0.45 for _fi, fp in final):
                    final = [(fi, max(fp, 0.50) if fi == i_det_m else fp) for fi, fp in final]
                    if not any(fi == i_det_m for fi, _ in final):
                        final.append((i_det_m, 0.50))
                    final.sort(key=lambda kv: -kv[1])
            # v7.0 multi-intent clause anchor preservation: if there are >=2 owner clauses, keep additional
            # owner-supported deterministic HOT anchors (lex>=42) or clause winners (lex>=55) up to k_final
            if len(clauses) >= 2 and (s2_p_none is None or s2_p_none < 0.78):
                for i_mc in shortlist:
                    if len(final) >= k_final or any(fi == i_mc for fi, _ in final):
                        continue
                    if not _owner_supported(i_mc):
                        continue
                    if (i_mc in det_idx and orig_lex_arr[i_mc] >= 42.0) or (
                        i_mc in clause_winners and orig_lex_arr[i_mc] >= 55.0 and onnx_sim[i_mc] >= 0.45
                    ):
                        final.append((i_mc, round(max(0.48, min(0.60, raw_scores[i_mc] / 110.0)), 3)))
                final.sort(key=lambda kv: -kv[1])
    else:
        # v7.6: when :8216 is unreachable (e.g. cold 60-85s FRIDA warmup) and Stage 1 has top1_score >= 30,
        # consult Stage 3 cloud System One before falling back to local sigmoid calibration.
        s3_unreach_done = bool(
            stage2_status == "unreachable"
            and stage3_enabled
            and owner_ok0
            and top1_score >= 30.0
            and _apply_stage3()
        )
        if s3_unreach_done:
            stage2_status = "unreachable_stage3" if final else "unreachable_stage3_abstain"
        else:
            # Degraded fallback (only when :8216 is unreachable or disabled): strict multi-label calibration with >=0.35 floor
            for rank_fb, i in enumerate(shortlist):
                sc = raw_scores[i]
                if not (sc >= 22.0 or (lex[i] >= 14.0 and sc >= 18.0)):
                    continue
                # v6.4: without Stage 2 a bag-of-words-only candidate (no HOT/name/trigger hit, no v6 pick, no clause/topic
                # win, weak ONNX) is noise: "проверь фейбл 5.2 вышел?" -> an unrelated skill while :8216 was down.
                if not (
                    i in strong
                    or i in v6_selected_idxs
                    or i in clause_winners
                    or i in topic_winners
                    or onnx_sim[i] >= 0.55
                    or sc >= 40.0
                ):
                    continue
                cal_p_fb = round(1.0 / (1.0 + math.exp(-(sc - 28.0) / 8.5)), 3)
                is_det_hot_fb = (
                    i in det_idx
                    and _owner_supported(i)
                    and lex[i] >= 18.0
                    and (skills[i]["name"] in hot_hints or i in strong)
                )
                if is_det_hot_fb:
                    # Parity with v6.4 oob_preserved: a trained skill with an explicit owner HOT/det anchor
                    # must not lose degraded-mode recall compared to when it was out-of-bundle.
                    cal_p_fb = max(cal_p_fb, round(min(0.90, 0.48 + min(0.40, lex[i] / 140.0)), 3))
                if i not in det_idx:
                    # v6.6 (E1): without Stage 2 a candidate with no deterministic anchor can never be mandatory
                    cal_p_fb = min(cal_p_fb, 0.61)
                if cal_p_fb < 0.35:
                    continue
                if rank_fb >= 1 and not is_det_hot_fb and i not in clause_winners and i not in v6_selected_idxs and sc < 48.0:
                    continue
                final.append((i, cal_p_fb))
                if len(final) >= k_final:
                    break

    # v6.4 OOB preservation: a skill added AFTER the v6 bundle was trained (absent from the 392-class Stage-1 head and
    # from the Stage-2 FRIDA LoRA training set, e.g. `video-remake`, `harness-creator`, `cinecode`) cannot be judged by
    # Stage 2. Deterministic Stage-1 evidence (HOT_TRIGGER / exact name / exact trigger on the owner's words or on a
    # referenced forwarded topic, lex >= 18 after negation) is never suppressed by an abstain/review/accept elsewhere.
    # The same holds for the TOPIC winner of a referenced forwarded post: FRIDA reads `intent[:220]` of the owner's
    # words and never sees the post ("разработай такой же скилл" + a forwarded video demo -> video-remake).
    negated_name_set = {nm for _t, _sc, nm in negated_skills}
    oob_kept: list[str] = []
    topic_kept: list[str] = []
    order_bumped: list[str] = []
    lex_top = max((lex[i] for i in shortlist), default=0.0)
    if shortlist and not base_out["stage3_used"]:
        trained = frozenset(rv6_known_names) if rv6_known_names else _trained_skill_names()
        have = {fi for fi, _ in final}
        for i in shortlist:
            nm = skills[i]["name"]
            if i in have or nm.lower() in excl or nm in vetoed or nm in negated_name_set:
                continue
            is_oob = bool(trained) and nm not in trained
            is_topic = i in topic_winners
            if not (is_oob or is_topic):
                continue
            if not ((nm in hot_hints or i in strong or is_topic) and lex[i] >= 18.0):
                continue
            # v6.9 (R2): an OOB skill that only a separated pasted post names ("PixelFX", "Impeccable" in a list of 14
            # repos) is not the owner's request; a referenced topic's own winner (`is_topic`) still is
            if is_oob and not is_topic and not _owner_supported(i):
                continue
            # Centrality: the OOB skill must BE the request (top lexical intent, a clause's own winner, or the topic),
            # not an incidental word ("слайд: модель — двигатель, харнес — машина" must not outrank manus-slides).
            if is_oob and not is_topic and not (i in clause_best or lex[i] >= 0.5 * lex_top):
                continue
            p_keep = round(min(0.9, 0.48 + min(0.4, lex[i] / 140.0)), 3)
            if i in topic_demoted:
                # v6.9 (R2): the subject of an integration order is optional context only — below every owner order
                p_keep = min(p_keep, _V69_TOPIC_DEMOTED_P)
            final.append((i, p_keep))
            have.add(i)
            if is_oob:
                oob_kept.append(nm)
                reasons[i].append(f"oob_preserved:{p_keep}")
            else:
                topic_kept.append(nm)
                reasons[i].append(f"topic_preserved:{p_keep}")
        # Multi-intent: a clause's own HOT winner inside an imperative clause is an explicit owner order even when FRIDA's
        # clause verdict abstains ("И кстати, проведи ревью всей моей текущей конфигурации роем фейблов по подпискам"
        # reads as a meta directive to FRIDA -> config-health was lost). Only while the message as a whole needs a skill.
        if len(clauses) >= 2 and (s2_p_none is None or s2_p_none < 0.8):
            for cl_i in sorted(clause_hot_orders, key=lambda ii: -lex[ii]):
                nm = skills[cl_i]["name"]
                if cl_i in have or nm.lower() in excl or nm in vetoed or nm in negated_name_set or lex[cl_i] < S2_LEX_V65_40:
                    continue
                final.append((cl_i, 0.5))
                have.add(cl_i)
                topic_kept.append(nm)
                reasons[cl_i].append("clause_order_preserved")
        # v6.4-w2 owner orders: the owner asking about THEIR OWN memory system, the Claude pool's accounts / limits,
        # or an explicit order to run / ask named models (Gemini 4 Carbon, "фейблами и карбоном", "консилиум с ...").
        # FRIDA reads the first two as generic knowledge questions and has never seen "Carbon" -> its abstain / review
        # / accept-elsewhere verdict is not evidence against these deterministic orders.
        for nm_o, p_o in _owner_order_skills(owner_norm):
            i_o = _resolve_skill_idx(nm_o, skill_name_to_idx)
            if i_o is None:
                continue
            nm_eff = skills[i_o]["name"]
            if nm_eff.lower() in excl or nm_eff in vetoed or nm_eff in negated_name_set or lex[i_o] < 18.0:
                continue
            if i_o in have:
                # already chosen by Stage 2 / OOB: make sure a weak Tier-B probability does not demote the order
                if any(fi == i_o and fp < p_o for fi, fp in final):
                    final[:] = [(fi, max(fp, p_o) if fi == i_o else fp) for fi, fp in final]
                    order_bumped.append(nm_eff)
                continue
            final.append((i_o, p_o))
            have.add(i_o)
            topic_kept.append(nm_eff)
            reasons[i_o].append(f"owner_order_preserved:{p_o}")
        # Companion: an explicit owner order to build / update a skill ("разработай такой же скилл", "надо скилл
        # обновить вызова клода") keeps skill-creator (the build procedure) next to the domain skill.
        sc_i = skill_name_to_idx.get("skill-creator")
        if (
            sc_i is not None
            and sc_i not in have
            and _SKILL_BUILD_RE.search(owner_norm)
            and "skill-creator" not in excl
            and "skill-creator" not in negated_name_set
            and lex[sc_i] >= 18.0
        ):
            final.append((sc_i, 0.5))
            have.add(sc_i)
            topic_kept.append("skill-creator")
            reasons[sc_i].append("companion:skill_build_or_update")
    owner_orders = [nm for nm, _p in _owner_order_skills(owner_norm)]
    if owner_orders:
        base_out["owner_orders"] = owner_orders
    if oob_kept or topic_kept or order_bumped:
        k_final = min(4, max(k_final, len(final)))
        final.sort(key=lambda kv: -kv[1])
    if oob_kept:
        base_out["oob_preserved"] = oob_kept
    if topic_kept:
        base_out["topic_preserved"] = topic_kept
    base_out["stage2_status"] = stage2_status
    if s2 is not None:
        base_out["stage2_p_none"] = s2_p_none
        base_out["stage2_winner"] = s2.get("winner")

    if topic_demoted:
        # Apply the cap BEFORE ranking/truncation; otherwise an optional pasted topic
        # stays above the owner's integration order despite its lower displayed score.
        final = [(i, min(p, _V69_TOPIC_DEMOTED_P) if i in topic_demoted else p) for i, p in final]
        final.sort(key=lambda kv: -kv[1])

    if len(clauses) <= 1 and _subscription_swarm_order(owner_norm) and not _claude_pool_limits(owner_norm):
        # Subscription/account and generic swarm skills can accompany an explicit
        # UltraCode order. Keep that order first when these are its only competitors.
        uc = skill_name_to_idx.get("ultracode")
        if uc in shortlist and uc in det_owner_idx and (
            not final or skills[final[0][0]]["name"] in {"claude-api", "agent-swarm", "ultracode"}
        ):
            prob_uc = max((p for i, p in final if i == uc), default=0.5)
            final = [(uc, prob_uc)] + [(i, p) for i, p in final if i != uc]
            reasons[uc].append("owner_order:subscription_swarm")

    alias_map = _load_skill_aliases()
    seen_canonical: set[str] = set()
    choices: list[dict[str, Any]] = []
    tier_a_count = 0
    top1_prob_final = final[0][1] if final else 0.0
    s2_selected_set = set(_s2_names(s2.get("selected"))) if (s2 is not None and stage2_status == "accept") else set()
    s3_selected_set = set(base_out.get("stage3_selected") or [])
    # v6.6 (E1): content stems of the owner's own words, for the joint lexical-semantic support test
    _texts_ev = _skill_texts(skills)
    _ev_tokens = [
        t for t in tokenize_query(_S0_FILE_TOKEN_RE.sub(" ", owner_norm or instr_norm), max_tokens=18)
        if t not in NEGATION_TOKENS and t not in CONVERSATIONAL_ONLY_WORDS
    ]
    _ev_stems = [(st, op) for st, op in _stems_with_open_flags(_ev_tokens) if len(st) >= 3]

    def _content_stem_hits(s_i: int) -> int:
        _nm_e, nm_sp_e, trigs_e, desc_e, when_e, _prim_e = _texts_ev[s_i]
        return sum(
            1
            for st, op in _ev_stems
            if _has_word_prefix(nm_sp_e, st, op)
            or _has_word_prefix(trigs_e, st, op)
            or _has_word_prefix(desc_e, st, op)
            or _has_word_prefix(when_e, st, op)
        )

    vacuum_suppressed: list[str] = []
    for rank_f, (s_idx, prob) in enumerate(final[:k_final]):
        if prob < 0.35:
            continue
        s = skills[s_idx]
        # v6.3 Invariant: NEVER overwrite a live installed skill with alias_map!
        sname = s["name"] if s["name"] in skill_name_to_idx else alias_map.get(s["name"].lower(), s["name"])
        if sname in skill_name_to_idx:
            s = skills[skill_name_to_idx[sname]]
        if sname in seen_canonical:
            continue
        # v6.5 Stage-1C evidence floor: pure v6_asl hallucination with 0 lexical overlap and no Stage-2 accept is suppressed
        has_anchor_evidence = bool(
            s_idx in strong
            or sname in hot_hints
            or orig_lex_arr[s_idx] >= 18.0
            or proto_onnx_sim[s_idx] >= 0.72
            or s_idx in topic_winners
            or sname in s2_selected_set
            or sname in s3_selected_set
        )
        if orig_lex_arr[s_idx] < 4.0 and not has_anchor_evidence:
            continue
        # v6.6 (E1) Tier-A evidence floor E(i): a deterministic anchor `det(i)` on the owner's words (non-context HOT
        # rule, skill name, exact trigger phrase of >= 2 words, explicit owner order) OR strong joint lexical-semantic
        # support (honest lex_real >= 22 AND prototype cosine >= 0.60 AND >= 2 distinct content stems).
        lex_real_i = orig_lex_arr[s_idx]
        is_det = s_idx in det_idx
        joint_support = bool(lex_real_i >= 22.0 and proto_onnx_sim[s_idx] >= 0.60 and _content_stem_hits(s_idx) >= 2)
        has_evidence = is_det or joint_support
        if excluded_strong_det and not has_evidence and sname not in s3_selected_set:
            # v6.6 (E3): the real target is already open -> a neighbour with no evidence of its own is not shown at all
            vacuum_suppressed.append(sname)
            continue
        if s_idx in topic_demoted:
            prob = min(prob, _V69_TOPIC_DEMOTED_P)  # v6.9 (R2): repos pasted under "интегрируй к нам" -> Tier-B only
        if is_det and prob < 0.45:
            prob = 0.45  # a deterministic anchor is never lost to the raised Tier-B floor
        if prob < 0.45:
            continue  # v6.6: Tier-B floor 0.35 -> 0.45 (less optional noise)
        seen_canonical.add(sname)
        # Tier A (mandatory read): prob >= 0.62 AND E(i), max 2 skills; in an exclusion vacuum only `det` qualifies;
        # if #1 >= 0.85 on a single clause, #2 requires prob >= 0.72.
        is_tier_a = bool(
            prob >= 0.62
            and has_evidence
            and (is_det or not excluded_strong_det)
            and tier_a_count < 2
            and (rank_f == 0 or len(clauses) >= 2 or top1_prob_final < 0.85 or prob >= 0.72)
        )
        if is_tier_a:
            tier_a_count += 1
        routing_tier = "A" if is_tier_a else "B"
        hint = (
            hot_hints.get(sname)
            if is_tier_a and hot_hints.get(sname)
            else (
                f"СНАЧАЛА прочитай [{Path(s['path']).name}](file:///{s['path']})! {s['desc']}"
                if is_tier_a
                else f"Опциональный сопутствующий навык (открывай только если нужен по ходу задачи): [{Path(s['path']).name}](file:///{s['path']}) — {s['desc'][:140]}"
            )
        )
        hint = _resolve_hint_links(str(hint or ""))
        rec_model = resolve_recommended_model(sname, s.get("desc", ""), s.get("frontmatter_model", ""))
        choices.append(
            {
                "name": sname,
                "tier": s["tier"],
                "routing_tier": routing_tier,
                "score": round(raw_scores[s_idx], 2),
                "lex": round(lex[s_idx], 2),
                "lex_real": round(lex_real_i, 2),
                "det": is_det,
                "evidence": "det" if is_det else ("joint" if joint_support else "weak"),
                "onnx": round(onnx_sim[s_idx], 3),
                "prob": round(prob, 3),
                "path": s["path"],
                "scripts_dir": s.get("scripts_dir", ""),
                "desc": s["desc"],
                "reasons": reasons[s_idx][:5],
                "hint": hint,
                "already_read": sname.lower() in excl,
                "recommended_model": rec_model,
            }
        )

    # Routing-table rows only when they mention a chosen skill
    top_rows: list[str] = []
    if choices:
        chosen = [c["name"] for c in choices]
        for rline in routing_rows:
            if any(f"`{nm}`" in rline for nm in chosen):
                top_rows.append(rline)
            if len(top_rows) >= 2:
                break

    out = {
        **base_out,
        "needs_skill": bool(choices),
        "noul_prob": noul_prob,
        "choices": choices,
        "excluded_matched": sorted(excluded_matched_names),
        "routing_rows": top_rows,
        "reason": "" if choices else f"no_final_skill_after_{stage2_status}",
    }
    if vacuum_suppressed:
        out["vacuum_suppressed"] = vacuum_suppressed
        if not choices:
            out["reason"] = "exclusion_vacuum_no_own_evidence"
    return _finish(out, s2_p_none)


DEBUG_QUERY_RE = re.compile(
    r"\b(?:баг\w*|ошибк\w*|пада\w*|упал\w*|висит|завис\w*|таймаут\w*|сбо[йя]\w*|не\s+работа\w*|"
    r"почин\w*|отлад\w*|сломал\w*|401|403|404|429|500|502|503|error|exception|traceback|crash\w*|fail\w*|bug\w*)\b",
    re.I,
)
CHAT_RECALL_CUE_RE = re.compile(
    r"\b(?:обсуждал\w*|говорил\w*|договорил\w*|прошл\w*|вчера|позавчера|помнишь|чат\w*|сесси\w*|остановил\w*|где\s+мы)\b",
    re.I,
)
OWNER_CORRECTION_CUE_RE = re.compile(
    r"(?:не\s+делай\s+так|больше\s+не\s+|никогда\s+не\s+|запомни(?:\s+правило|\s+на\s+будущее|:|\s+что)?|"
    r"всегда\s+(?:делай|используй|пиши|отправляй|проверяй|вызывай)|по\s+умолчанию\s+(?:делай|используй|ставь)|"
    r"я\s+же\s+(?:просил|говорил|сказал)|хватит\s+|перестань\s+|не\s+тащи\s+|не\s+используй\s+|"
    r"\b(?:ты\s+опять|я\s+не\s+просил|не\s+так(?=[.!?,\s]*$)|ты\s+должен|без\s+моего\s+апрува|ты\s+потерял)\b)",
    re.I,
)


_NOTE_RU_ENDINGS = (
    "ившись", "ывшись", "ующий", "ившие", "ившим", "ается", "аются", "ением",
    "иями", "ями", "ами", "ому", "ему", "ого", "его", "ыми", "ими", "ая", "яя",
    "ое", "ее", "ую", "юю", "ый", "ий", "ой", "ей", "ем", "ом", "ам", "ям",
    "ах", "ях", "ов", "ев", "ии", "ие", "ия", "ью", "ся", "сь",
    "ить", "ать", "ять", "еть", "ыть", "ила", "или", "ило", "ели", "ела",
    "ил", "ел", "ал", "ял", "ла", "ли", "ло", "ны", "на", "но",
    "а", "я", "о", "е", "у", "ю", "ы", "и", "ь", "й",
)

_GENERIC_GRAPH_SKIP = {
    "проверь", "проверить", "проверим", "провери", "посмотри", "покажи", "сделай", "найди", "расскажи",
    "живы", "живой", "работает", "работают", "статус", "список", "какие", "какой",
    "сейчас", "сегодня", "вчера", "нужно", "можно", "давай", "запусти", "открой",
    "закрой", "скажи", "хочу", "напиши", "исправь", "почини", "проблема", "ошибка",
    "коде", "этом", "этот", "этой", "все", "всё", "тут", "там", "ещё", "еще", "решим", "реши",
}

_GENERIC_STOP_STEMS = {
    "провер", "работ", "смотр", "посмотр", "сдел", "запуст", "функц", "скрипт",
    "код", "тест", "вариант", "настро", "откр", "закр", "покаж", "скаж",
    "хоч", "нужн", "можн", "дава", "сейчас", "сегодн", "вчер", "найт", "найд",
    "расскаж", "жив", "статус", "список", "каки", "како", "ошиб", "проблем",
    "помог", "напиш", "исправ", "почин", "задач", "вопрос", "ответ", "фаил",
    "файл", "папк", "строк", "таблиц", "данн", "результат", "использ", "вызов",
    "вызва", "получ", "верну", "возвращ", "добав", "удал", "измен", "обнов",
    "агент", "модел", "систем", "сервер", "конфиг", "норм", "красив", "выравн",
    "отступ", "логир", "логиров", "настройк", "вывод", "раз", "почем", "цикл",
    "медлен", "больш", "массив", "сначал", "реш", "потом", "питон", "python",
    "быстр", "поиск", "элемент", "dict", "list", "опечат", "имен", "перемен",
    "user", "cnt", "count", "скольк", "буд", "умнож", "объясн", "разниц", "межд",
    "двух", "предлож", "tcp", "udp", "помен", "таймаут", "секунд", "отличн",
    "выгляд", "ничег", "трог", "однострочн", "разверн", "словар", "ключ",
    "добр", "утр", "мест", "спасиб", "пон", "дальш", "обсужд", "отправ",
    "материал", "локальн", "диск", "леж", "старту", "постав", "пауз", "вед",
    "настоящ", "коде", "этом", "этот", "этой", "все", "всё", "тут", "там", "ещё", "еще",
    "провери", "проверим", "реши", "решим", "крив", "почист", "чист", "инструмент",
    "случа", "недел", "выбира", "переда", "консилиум", "вывод", "предыдущ", "работал",
    # v7.6: high-collision Russian stems that drove Layer 2/3 zero-overlap auto-memory hijacks
    "дорож", "присл", "присла", "отлича", "точн", "завтр", "младш", "ссылк",
    "доступ", "огранич", "хорош", "лучш", "дешев", "перепрограмм", "реверс", "зареверс", "пришл",
}


_NOTE_STEM_LEMMA_MAP = {
    "роя": "рой", "рою": "рой", "роем": "рой", "роями": "рой", "рои": "рой", "роях": "рой", "роям": "рой",
    "роев": "рой", "рое": "рой",
    "астра": "астр", "астру": "астр", "астры": "астр", "астре": "астр", "астрой": "астр", "астрою": "астр",
    "опусы": "опус", "опуса": "опус", "опусу": "опус", "опусе": "опус", "опусом": "опус", "опусов": "опус",
    "опусам": "опус", "опусами": "опус", "опусах": "опус",
    "фейблы": "фейбл", "фейбла": "фейбл", "фейблу": "фейбл", "фейбле": "фейбл", "фейблом": "фейбл",
    "фейблов": "фейбл", "фейблам": "фейбл", "фейблами": "фейбл", "фейблах": "фейбл",
    "кодексы": "кодекс", "кодекса": "кодекс", "кодексу": "кодекс", "кодексе": "кодекс", "кодексом": "кодекс",
    "кодексов": "кодекс", "кодексам": "кодекс", "кодексами": "кодекс",
    
}

_BILINGUAL_STEM_ALIASES: dict[str, tuple[str, ...]] = {
    "рой": ("рой", "swarm", "сварм", "рои", "роя", "рою", "роем", "роев", "роями"),
    "swarm": ("swarm", "рой", "сварм", "рои", "роя", "рою", "роем", "роев", "роями"),
    "сварм": ("сварм", "рой", "swarm", "рои", "роя", "рою", "роем", "роев", "роями"),
    "опус": ("опус", "opus", "opus55"),
    "opus": ("opus", "опус", "opus55"),
    "фейбл": ("фейбл", "fable", "fable52"),
    "fable": ("fable", "фейбл", "fable52"),
    "астр": ("астр", "astra", "астра"),
    "astra": ("astra", "астр", "астра"),
    "кодекс": ("кодекс", "codex"),
    "codex": ("codex", "кодекс"),
    "клод": ("клод", "клауд", "claude"),
    "клауд": ("клауд", "клод", "claude"),
    "claude": ("claude", "клод", "клауд"),
    "карбон": ("карбон", "carbon"),
    "carbon": ("carbon", "карбон"),
    "аргон": ("аргон", "argon"),
    "argon": ("argon", "аргон"),
    "джемин": ("джемин", "гемин", "gemini"),
    "гемин": ("гемин", "джемин", "gemini"),
    "gemini": ("gemini", "джемин", "гемин"),
    "скилл": ("скилл", "скил", "skill", "навык"),
    "skill": ("skill", "скилл", "навык"),
    "компакт": ("компакт", "compact", "compaction", "сжат"),
    "compact": ("compact", "компакт", "compaction"),
}

_META_ORCH_STEM_SET = {
    "рой", "swarm", "сварм", "субагент", "сабагент", "воркер", "worker",
    "опус", "opus", "фейбл", "fable", "астр", "astra", "кодекс", "codex",
    "карбон", "carbon", "аргон", "argon", "подписк", "пул", "параллельн", "консилиум",
    "sonnet", "соннет", "сонет", "haiku", "хайку", "хайк", "subagent",
}

_META_ORCH_VERB_RE = re.compile(
    r"\b(?:добав\w*|подключ\w*|спавн\w*|заспавн\w*|запуст\w*|запуска\w*|подними\w*|собери\w*|"
    r"оркестр\w*|распаралл\w*|раскида\w*|spawn\w*|orchestrat\w*)\b",
    re.I,
)
_OWNER_RULE_NOTE_TYPES = ("feedback", "user", "instinct")
_META_ORCH_NOTE_TYPES = ("feedback", "user", "instinct", "reference")

_ROUTER_SNIPPET_NOISE_RE = re.compile(
    # v6.6-r2: the calm banners carry no emoji (`[AUTO-ROUTER v6.6 ...]`, `[AUTO-MEMORY ...]`) — strip those too
    r"\[(?:⚡|🚨|⚠️|📌|🧭|🛡️|🔄|AUTO-(?:ROUTER|MEMORY|RECALL)\b)[^\]]*\].*?(?=\n\n|\Z)",
    re.S,
)


def _note_stem(word: str) -> str:
    """Exact morphological stemmer aligned with `unified_memory_engine.stem_word` + irregular Russian lemmas."""
    w = _norm(word)
    if w in _NOTE_STEM_LEMMA_MAP:
        return _NOTE_STEM_LEMMA_MAP[w]
    if len(w) <= 4:
        for sfx in ("ью", "ей", "ом", "ем", "ой", "ам", "ям", "ах", "ях", "у", "ю", "е", "ы", "и", "а", "я"):
            if w.endswith(sfx) and len(w) - len(sfx) == 3:
                cand = w[:3]
                if cand in ("ро",):
                    break
        return _NOTE_STEM_LEMMA_MAP.get(w, w)
    for e in _NOTE_RU_ENDINGS:
        if w.endswith(e) and len(w) - len(e) >= 4:
            st = w[: len(w) - len(e)]
            return _NOTE_STEM_LEMMA_MAP.get(st, st)
    for e in ("ей", "ом", "ем", "ой", "ам", "ям", "ах", "ях", "у", "ю", "е", "и", "а", "я"):
        if w.endswith(e) and len(w) - len(e) >= 3:
            st = w[: len(w) - len(e)]
            return _NOTE_STEM_LEMMA_MAP.get(st, st)
    return w


# Keep both raw phonetic forms and the exact stems used by recall, in both directions.
for _tech_group in _TECH_STEM_CLUSTERS:
    _tech_aliases = tuple(dict.fromkeys([*_tech_group, *(_note_stem(w) for w in _tech_group)]))
    for _tech_word in _tech_aliases:
        _BILINGUAL_STEM_ALIASES[_tech_word] = _tech_aliases


import threading as _recall_threading

SUPERSEDE_OVERLAY_JSON = UNIFIED_MEM_DIR / "supersede_overlay.json"
_SUPERSEDE_OVERLAY_CACHE: dict[str, Any] = {"gen": 0}
_SUP_STEM_CACHE: dict[str, Any] = {"key": None, "map": {}}
_NOTE_REF_TOKEN_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{10,}")
_NOTE_DATE_SUFFIX_RE = re.compile(r"-\d{4}-\d{2}-\d{2}$")


def _overlay_key(name: Any) -> str:
    """Normalize a note reference (stem or file name, with or without `.md`, any path) to a lowercase stem."""
    k = str(name or "").strip().replace("\\", "/").rsplit("/", 1)[-1].lower()
    return k[:-3] if k.endswith(".md") else k


def _load_supersede_overlay(today: Any = None, force: bool = False) -> dict[str, dict[str, Any]]:
    """Shared supersede overlay (`memory-index/supersede_overlay.json`), cached by (mtime, size).

    Returns {lowercase note stem -> entry} for entries in force today (`invalid_at` missing or <= today).
    Missing file / broken JSON / wrong shape -> empty overlay; never raises.
    """
    cache = _SUPERSEDE_OVERLAY_CACHE
    path = SUPERSEDE_OVERLAY_JSON
    day = str(today)[:10] if today else time.strftime("%Y-%m-%d")
    now = time.monotonic()
    same_target = cache.get("path") == str(path) and cache.get("day") == day and "data" in cache
    if same_target and not force and now - float(cache.get("checked", 0.0)) < 0.5:
        return cache["data"]
    try:
        st = path.stat()
        sig: Any = (st.st_mtime_ns, st.st_size)
    except OSError:
        sig = None
    if same_target and cache.get("sig") == sig:
        cache["checked"] = now
        return cache["data"]
    data: dict[str, dict[str, Any]] = {}
    if sig is not None:
        try:
            raw = json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))
            if isinstance(raw, dict):
                for key, ent in raw.items():
                    if not isinstance(ent, dict):
                        continue
                    if str(ent.get("status") or "superseded").lower() != "superseded":
                        continue
                    inv = str(ent.get("invalid_at") or "").strip()[:10]
                    if inv and inv > day:
                        continue
                    k = _overlay_key(key)
                    if k:
                        data[k] = ent
        except Exception:
            data = {}
    cache.update({"path": str(path), "day": day, "sig": sig, "data": data, "checked": now,
                  "gen": int(cache.get("gen", 0)) + 1})
    return data


def _overlay_entry(fname: Any) -> dict[str, Any] | None:
    ov = _load_supersede_overlay()
    return ov.get(_overlay_key(fname)) if ov else None


def _overlay_successors(ent: dict[str, Any]) -> list[str]:
    raw = ent.get("superseded_by")
    if isinstance(raw, str):
        raw = [raw]
    out: list[str] = []
    for item in raw or []:
        s = str(item).strip().replace("\\", "/").rsplit("/", 1)[-1]
        if s.lower().endswith(".md"):
            s = s[:-3]
        if s:
            out.append(s)
    return out


def _note_meta_eff(fname: str) -> dict[str, Any]:
    """Index meta merged with the supersede overlay (overlay wins: status=superseded + its successors)."""
    meta = _ONNX.notes_meta.get(fname) or {}
    ent = _overlay_entry(fname)
    if not ent:
        return meta
    merged = dict(meta)
    merged["status"] = "superseded"
    merged["superseded_by"] = list(meta.get("superseded_by") or []) + _overlay_successors(ent)
    return merged


def _superseded_stem_map(overlay: dict[str, dict[str, Any]]) -> dict[str, str]:
    """lowercase stem (+ dateless alias) -> note file for every superseded note (index status + overlay)."""
    key = (id(_ONNX.notes_meta), len(_ONNX.notes_meta), _SUPERSEDE_OVERLAY_CACHE.get("gen", 0), len(overlay))
    if _SUP_STEM_CACHE.get("key") == key:
        return _SUP_STEM_CACHE["map"]
    stem_of = {fn: _overlay_key(fn) for fn in _ONNX.notes_meta}
    superseded: dict[str, str] = {}
    for fn, meta in _ONNX.notes_meta.items():
        if meta.get("status") == "superseded" or stem_of[fn] in overlay:
            superseded[stem_of[fn]] = fn
    for k in overlay:
        superseded.setdefault(k, f"{k}.md")
    live = {st for st in stem_of.values() if st not in superseded}
    out = dict(superseded)
    for st, fn in superseded.items():
        m = _NOTE_DATE_SUFFIX_RE.search(st)
        if m:
            base = st[: m.start()]
            if len(base) >= 12 and "-" in base and base not in live:
                out.setdefault(base, fn)
    _SUP_STEM_CACHE["key"] = key
    _SUP_STEM_CACHE["map"] = out
    return out


def _line_superseded_ref(line: str, sup_stems: dict[str, str]) -> str:
    """File name of a superseded note mentioned in `line` (with or without `.md`), else ''."""
    if not sup_stems:
        return ""
    for tok in _NOTE_REF_TOKEN_RE.findall(line):
        t = tok.lower().rstrip(".-")
        if t.endswith(".md"):
            t = t[:-3]
        fn = sup_stems.get(t)
        if fn:
            return fn
    return ""


def _resolve_active_note(fname: str) -> tuple[str, dict[str, Any], str]:
    """Follow `superseded_by` DAG (index + supersede overlay) via BFS, choosing the newest terminal active successor.

    A superseded note with no live successor in the index comes back with `status == "superseded"` (callers drop it).
    """
    meta = _note_meta_eff(fname)
    if not meta:
        return fname, {}, ""
    if meta.get("status") != "superseded" and not (meta.get("superseded_by") or []):
        return fname, meta, ""
    visited = {fname}
    frontier = [fname]
    terminal_active: list[str] = []
    deepest_seen: list[str] = []
    for _ in range(8):
        next_frontier: list[str] = []
        for cur_fn in frontier:
            cur_meta = _note_meta_eff(cur_fn)
            sby = cur_meta.get("superseded_by") or []
            valid_children: list[str] = []
            for raw_s in sby:
                st_clean = str(raw_s).strip()
                if st_clean.lower().endswith(".md"):
                    st_clean = st_clean[:-3]
                fn_c = _ONNX.notes_stem_to_file.get(st_clean) or (
                    f"{st_clean}.md" if f"{st_clean}.md" in _ONNX.notes_meta else ""
                )
                if fn_c and fn_c in _ONNX.notes_meta:
                    valid_children.append(fn_c)
            if not valid_children and cur_meta.get("status") != "superseded":
                if cur_fn != fname:
                    terminal_active.append(cur_fn)
            for fn_c in valid_children:
                if fn_c not in visited:
                    visited.add(fn_c)
                    deepest_seen.append(fn_c)
                    next_frontier.append(fn_c)
        if not next_frontier:
            break
        frontier = next_frontier
    pool = terminal_active or [
        fn_k for fn_k in deepest_seen if _note_meta_eff(fn_k).get("status") != "superseded"
    ] or deepest_seen
    if not pool:
        return fname, meta, ""
    best_fn = max(
        pool,
        key=lambda fn_k: (
            0 if _note_meta_eff(fn_k).get("status") == "superseded" else 1,
            str((_ONNX.notes_meta.get(fn_k) or {}).get("date", "")),
            float((_ONNX.notes_meta.get(fn_k) or {}).get("mtime", 0.0)),
            fn_k,
        ),
    )
    origin = fname if best_fn != fname else ""
    return best_fn, _note_meta_eff(best_fn), origin


_NOTE_TYPE_WEIGHT = {
    "feedback": 1.3, "user": 1.3, "instinct": 1.3, "reference": 1.0, "project": 0.85, "trajectory": 1.0,
}
_NOTE_TYPE_WEIGHT_DEFAULT = 0.8  # `memory` and every other type
# type -> (half-life in days, floor). v6.9 (M4): `memory`, `trajectory` and `reference` really decay now (fresh Nov 2026
# notes were outranked by stale Aug / Sep ones); a trajectory keeps >= 55 % forever, so a ruled-out hypothesis is never
# lost — it just stops beating this month's notes.
_NOTE_DECAY = {
    "feedback": (720.0, 0.85), "user": (720.0, 0.85), "instinct": (720.0, 0.85),
    "reference": (180.0, 0.65), "project": (45.0, 0.25), "trajectory": (120.0, 0.55), "memory": (90.0, 0.45),
}
_NOTE_DECAY_DEFAULT = (90.0, 0.4)
# v6.9 (M4): a note confirmed / written within the last 14 days gets x1.18 on top of T * D
_NOTE_FRESH_DAYS = 14.0
_NOTE_FRESH_MULT = 1.18


def _recall_today_ts(today: Any = None) -> float:
    if today is None:
        return time.time()
    if isinstance(today, (int, float)):
        return float(today)
    try:
        return time.mktime(time.strptime(str(today)[:10], "%Y-%m-%d"))
    except Exception:
        return time.time()


def _note_age_days(meta: dict[str, Any], today: Any = None) -> float | None:
    """Age from `last_confirmed`, else `valid_at`, else `date`, else index `mtime`; None when unknown."""
    today_ts = _recall_today_ts(today)
    for key in ("last_confirmed", "valid_at", "date"):
        d_str = str(meta.get(key) or "").strip()[:10]
        if len(d_str) == 10:
            try:
                return max(0.0, (today_ts - time.mktime(time.strptime(d_str, "%Y-%m-%d"))) / 86400.0)
            except Exception:
                continue
    try:
        mt = float(meta.get("mtime") or 0.0)
    except (TypeError, ValueError):
        mt = 0.0
    return max(0.0, (today_ts - mt) / 86400.0) if mt > 0 else None


def _note_type_decay_mult(meta: dict[str, Any], today: Any = None) -> float:
    """mult = T[type] * D(type, age) * F(age): D = max(floor, 0.5 ** (age_days / half_life)) (AUTO-MEMORY v5.3),
    F = 1.18 for a note <= 14 days old, else 1.0 (v6.9 M4). Unknown age -> T[type] only."""
    ntype = str(meta.get("type") or "memory").lower()
    t_w = _NOTE_TYPE_WEIGHT.get(ntype, _NOTE_TYPE_WEIGHT_DEFAULT)
    age = _note_age_days(meta, today)
    if age is None:
        return t_w
    half, floor = _NOTE_DECAY.get(ntype, _NOTE_DECAY_DEFAULT)
    mult = t_w * max(floor, 0.5 ** (age / half))
    if age <= _NOTE_FRESH_DAYS:
        mult *= _NOTE_FRESH_MULT
    return mult


def _note_recency_type_mult(meta: dict[str, Any]) -> float:
    """Back-compat alias of the v5.3 smooth `T * D` multiplier."""
    return _note_type_decay_mult(meta)


def _is_meta_orch_loose(meta_n: int, content_n: int, query: str) -> bool:
    """Swarm/model/subscription directive mixed with a few plain words (never on debug queries)."""
    if meta_n < 2 or content_n <= 0 or DEBUG_QUERY_RE.search(query):
        return False
    ratio = meta_n / content_n
    if meta_n >= 3 and ratio >= 0.4:
        return True
    return ratio >= 0.3 and bool(_META_ORCH_VERB_RE.search(query))


def _trajectory_symptom_ok(overlap: int, cos: float) -> bool:
    """Layer 4 gate: >= 2 matched symptom stems, or a strong semantic match."""
    return overlap >= 2 or cos >= 0.66


_GRAPH_NODES_CACHE: dict[str, Any] = {"key": None, "rows": [], "path": "", "checked": 0.0}


def _graph_row(name: Any, gtype: Any = None, title: Any = None, status: Any = None, mtime: Any = 0.0) -> tuple[Any, ...]:
    """Graph node row with normalized name/title haystacks (name slug separators become spaces)."""
    name_s = str(name or "")
    name_hay = _norm(name_s.replace(":", " ").replace("-", " ").replace("_", " "))
    title_hay = _norm(str(title or ""))
    return (name_s, gtype, title, status, float(mtime or 0.0), name_hay, title_hay, f"{name_hay}\n{title_hay}")


def _graph_nodes_cached(conn: Any, graph_db: Path) -> list[tuple[Any, ...]]:
    """All graph nodes as `_graph_row` tuples, cached by (path, mtime); the mtime probe is throttled to 2 s."""
    cache = _GRAPH_NODES_CACHE
    now = time.monotonic()
    if cache.get("path") == str(graph_db) and cache.get("key") and now - float(cache.get("checked", 0.0)) < 2.0:
        return cache["rows"]
    try:
        key: Any = (str(graph_db), graph_db.stat().st_mtime_ns)
    except OSError:
        key = (str(graph_db), 0)
    if cache.get("key") != key:
        cache["rows"] = [
            _graph_row(*row) for row in conn.execute("SELECT name, type, title, status, mtime FROM nodes")
        ]
        cache["key"] = key
    cache["path"] = str(graph_db)
    cache["checked"] = now
    return cache["rows"]


def _graph_match_nodes(rows: list[tuple[Any, ...]], tok: str, limit: int = 8) -> list[tuple[Any, ...]]:
    """Whole-word/stem match applied BEFORE the limit; node-name hits outrank title-only hits, then recency.

    Stems shorter than 5 chars never query the graph, and a stem never matches inside a word
    (`астр` vs `Acme Industries`).
    """
    stem = _norm(tok)
    if len(stem) < 5:
        return []
    ranked: list[tuple[int, float, Any, Any, Any, Any]] = []
    for row in rows:
        if stem not in row[7]:
            continue
        name, gtype, title, status, mtime, name_hay, title_hay = row[:7]
        if any(stem.startswith(s) or s.startswith(stem) for s in ("репозитор", "проект", "код", "бот", "сайт", "чат")):
            # Generic nouns in entity glosses describe context, not the entity itself.
            # Strip nested parentheses before normalization (which discards punctuation).
            def without_gloss(text: Any) -> str:
                text = str(text or "")
                while re.search(r"\([^()]*\)", text):
                    text = re.sub(r"\([^()]*\)", " ", text)
                return _norm(text.replace(":", " ").replace("-", " ").replace("_", " "))
            name_hay, title_hay = without_gloss(name), without_gloss(title)
        in_name = stem in name_hay and _has_word_prefix(name_hay, stem)
        in_title = (not in_name) and stem in title_hay and _has_word_prefix(title_hay, stem)
        if in_name or in_title:
            ranked.append((2 if in_name else 1, mtime, name, gtype, title, status))
    ranked.sort(key=lambda r: (-r[0], -r[1]))
    return [(r[2], r[3], r[4], r[5]) for r in ranked[:limit]]


# ---- in-conversation repeat suppression: F = 1 / (1 + k) ** 2
_MEM_INJECT_WINDOW = 20      # last N recall calls of a conversation
_MEM_INJECT_MAX_CONVS = 48
_MEM_INJECT_MAX_KEYS = 8
_MEM_REPEAT_HARD_CAP = 3     # one note is never injected more than 3 times per conversation window
_MEM_REPEAT_SCORE_FLOOR = 12.0  # suppressed fused score must stay >= floor (2nd show needs raw >= 48)
_MEM_INJECT_CACHE: dict[str, Any] = {"loaded_from": None, "convs": {}}
_MEM_INJECT_LOCK = _recall_threading.Lock()
_RECALL_LAST_DEBUG: dict[str, Any] = {}


def _repeat_suppress_factor(k: int) -> float:
    return 1.0 / float((1 + max(0, int(k))) ** 2)


def _mem_inject_cache_path() -> Path:
    return agy_state_dir() / "memory_inject_cache.json"


def _mem_inject_tracked(conv_id: Any) -> bool:
    cid = str(conv_id or "").strip()
    return bool(cid) and not cid.startswith("__")


def _mem_inject_load() -> dict[str, list[list[str]]]:
    cache = _MEM_INJECT_CACHE
    try:
        path = _mem_inject_cache_path()
    except Exception:
        return cache["convs"]
    if cache.get("loaded_from") != str(path):
        convs: dict[str, list[list[str]]] = {}
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            src = raw.get("convs") if isinstance(raw, dict) else None
            if isinstance(src, dict):
                for cid, turns in src.items():
                    if isinstance(turns, list):
                        convs[str(cid)] = [
                            [str(x) for x in t][:_MEM_INJECT_MAX_KEYS] for t in turns if isinstance(t, list)
                        ][-_MEM_INJECT_WINDOW:]
        except Exception:
            convs = {}
        cache["convs"] = convs
        cache["loaded_from"] = str(path)
    return cache["convs"]


def _mem_inject_counts(conv_id: Any) -> dict[str, int]:
    """How many of the last `_MEM_INJECT_WINDOW` recall calls of this conversation injected each note."""
    if not _mem_inject_tracked(conv_id):
        return {}
    with _MEM_INJECT_LOCK:
        turns = list(_mem_inject_load().get(str(conv_id).strip()) or [])
    counts: dict[str, int] = {}
    for turn in turns[-_MEM_INJECT_WINDOW:]:
        for key in set(turn):
            counts[key] = counts.get(key, 0) + 1
    return counts


def _mem_inject_record(conv_id: Any, keys: list[str]) -> None:
    """Append one recall turn (possibly empty) for the conversation; bounded LRU + atomic JSON write."""
    if not _mem_inject_tracked(conv_id):
        return
    cid = str(conv_id).strip()
    with _MEM_INJECT_LOCK:
        convs = _mem_inject_load()
        turns = convs.pop(cid, [])
        turns.append(sorted(set(str(k) for k in keys))[:_MEM_INJECT_MAX_KEYS])
        convs[cid] = turns[-_MEM_INJECT_WINDOW:]
        while len(convs) > _MEM_INJECT_MAX_CONVS:
            convs.pop(next(iter(convs)))
        tmp: Path | None = None
        try:
            path = _mem_inject_cache_path()
            tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
            tmp.write_text(json.dumps({"v": 1, "convs": convs}, ensure_ascii=False), encoding="utf-8")
            for attempt in range(6):
                try:
                    os.replace(tmp, path)
                    break
                except PermissionError:
                    if attempt == 5:
                        raise
                    time.sleep(0.005 * (attempt + 1))
        except Exception:
            pass
        finally:
            if tmp is not None:
                try:
                    if tmp.exists():
                        tmp.unlink()
                except OSError:
                    pass


_RECALL_SECTION_TITLES = (
    ("rule", "  Правила владельца — применять:"),
    ("ref", "  Справочно (проверь дату):"),
    ("traj", "  Исключённые гипотезы:"),
)


def _assemble_recall_sections(bullets: list[str], line_kind: dict[str, str]) -> list[str]:
    """Group recall bullets under three calm sub-headings (headings are not counted against `max_items`)."""
    out: list[str] = []
    for kind, title in _RECALL_SECTION_TITLES:
        chunk = [ln for ln in bullets if line_kind.get(ln, "ref") == kind]
        if chunk:
            out.append(title)
            out.extend(chunk)
    return out


def _recall_base_slug(key: str) -> str:
    stem = _overlay_key(key)
    return re.sub(r"(?:^|[-_])\d{4}[-_]\d{2}[-_]\d{2}(?=$|[-_])", "", stem).strip("-_")


def _prioritize_recall(lines: list[str], kinds: dict[str, str], keys: dict[str, str], limit: int) -> list[str]:
    selected: list[str] = []
    seen: set[str] = set()
    clusters: dict[str, int] = {}
    # Reserve a slot for a ruled-out hypothesis even in a short debug response.
    for kind, quota in (("traj", 2), ("rule", 2), ("ref", limit)):
        count = 0
        if kind == "traj" and limit > 1 and "rule" in kinds.values():
            quota = min(quota, limit - 1)
        for line in lines:
            if count >= quota or len(selected) >= limit:
                break
            if kinds.get(line, "ref") != kind or line in selected:
                continue
            key = _overlay_key(keys.get(line))
            base = _recall_base_slug(key)
            if key and (key in seen or clusters.get(base, 0) >= 2):
                continue
            selected.append(line)
            count += 1
            if key:
                seen.add(key)
                clusters[base] = clusters.get(base, 0) + 1
    return selected


def recall_memory_hybrid(query: str, max_items: int = 7, conv_id: str = "", *,
                         st0: dict[str, Any] | None = None) -> list[str]:
    """Fast 5-Layer Unified Hybrid Memory Recall (<12 ms warm, AUTO-MEMORY v5.4):
    - v5.3: supersede overlay in every layer, smooth `T[type] * D(type, age)`, in-conversation repeat
      suppression `F = 1 / (1 + k) ** 2` (only with `conv_id`), three calm sub-headings in the result
    - Bilingual concept-group matching (`>=2` distinct stem groups or strong header/ONNX anchor)
    - Chronological `supersedes` resolution with 0% stale `superseded` leakage
    - Meta-orchestration isolation (swarm/model prompts recall owner `feedback` rules, never unrelated project handoffs or graph substring noise)
    - Whole-word boundary check on Layer 3 Graph + substantive 2-stem floor on Layer 4 Trajectory + rare-token AND on Layer 5 Chats.
    """
    query = _S0_QUOTE_TOKEN_RE.sub("", query or "").strip()
    if is_conversational_only(query):
        return []
    st0_mem = st0 if st0 is not None else extract_stage0_intent(query)
    oos_cand = st0_mem.get("oos_candidate")
    if oos_cand in (
        "conversational_or_continuation_turn",
        "empty_intent_after_sanitize",
        "plan_status_question",
        "textbook_cs_or_math",
        "textbook_cs_or_generic_coding",
        "local_code_micro_edit",
        "agent_meta_instruction",
        "agent_meta_question",
    ):
        return []
    q_tokens = tokenize_query(query, max_tokens=None)
    if not q_tokens:
        return []
    _ONNX.ensure_memory_fresh()

    out_lines: list[str] = []
    line_kind: dict[str, str] = {}
    line_key: dict[str, str] = {}
    l1_replaced: dict[str, str] = {}
    overlay = _load_supersede_overlay(force=True)
    inj_counts = _mem_inject_counts(conv_id)
    dbg: dict[str, Any] = {"conv_id": str(conv_id or ""), "notes": {}}
    default_mem_dir = AGY_BRIDGE_DIR / "memory"

    # Ensure lexical/meta cache is populated even in cold non-ONNX fallback mode
    if not _ONNX.notes_inv and UNIFIED_INDEX_JSON.is_file():
        try:
            idx_raw = json.loads(UNIFIED_INDEX_JSON.read_text(encoding="utf-8", errors="ignore"))
            notes_list = idx_raw.get("notes", [])
            _ONNX.notes_meta = {n["file"]: n for n in notes_list if "file" in n}
            _ONNX.notes_stem_to_file = {Path(n["file"]).stem: n["file"] for n in notes_list if "file" in n}
            inv: dict[str, list[tuple[str, float]]] = {}
            for n in notes_list:
                _ONNX._index_note_into_inv(inv, n)
            _ONNX.notes_inv = inv
        except Exception:
            pass

    # 1. Layer 1: MEMORY.md + MEMORY_AGY.md + TOP_INSTINCTS.md
    md_source = _ONNX.mem_md_lines
    if not md_source:
        tmp_md: list[tuple[str, str, str]] = []
        for tag, p_md in (
            ("MEMORY.md", default_mem_dir / "MEMORY.md"),
            ("MEMORY_AGY.md", AGY_BRIDGE_DIR / "memory" / "MEMORY_AGY.md"),
            ("TOP_INSTINCTS", AGY_BRIDGE_DIR / "memory" / "TOP_INSTINCTS.md"),
        ):
            if p_md.is_file():
                try:
                    for ln in p_md.read_text(encoding="utf-8", errors="ignore").splitlines():
                        s = ln.strip()
                        if s and not s.startswith(("#", ">", "<!--")):
                            tmp_md.append((tag, s, _norm(s)))
                except Exception:
                    pass
        md_source = tmp_md
        _ONNX.mem_md_lines = md_source

    substantive_tokens = [
        t for t in q_tokens
        if t not in _GENERIC_GRAPH_SKIP
        and _note_stem(t) not in _GENERIC_STOP_STEMS
        and not any(_note_stem(t).startswith(gs) for gs in _GENERIC_STOP_STEMS if len(gs) >= 5)
    ]
    def posting_frequency(token: str) -> int:
        stem = _note_stem(token)
        aliases = _BILINGUAL_STEM_ALIASES.get(stem, (stem,))
        return min((len(_ONNX.notes_inv[a]) for a in aliases if _ONNX.notes_inv.get(a)), default=sys.maxsize)

    substantive_tokens = sorted(substantive_tokens, key=posting_frequency)[:14]
    base_note_stems = list(dict.fromkeys(_note_stem(t) for t in substantive_tokens if len(_note_stem(t)) >= 3))
    if not base_note_stems:
        return []

    # Detect pure multi-model / swarm orchestration directives so episodic project handoffs & graph substrings don't leak
    meta_stems_hit = [st for st in base_note_stems if st in _META_ORCH_STEM_SET]
    non_meta_stems = [
        st for st in base_note_stems
        if st not in _META_ORCH_STEM_SET
        and st not in ("текущ", "шир", "взгляну", "найд", "еще", "добав", "вмест", "сдела", "запуст", "прогон")
    ]
    is_meta_orch = bool(
        oos_cand == "meta_orchestration_directive"
        or (len(meta_stems_hit) >= 2 and len(non_meta_stems) == 0)
        or _is_meta_orch_loose(len(meta_stems_hit), len(base_note_stems), query)
    )
    sup_stems = _superseded_stem_map(overlay)

    # Build distinct concept groups (each query stem + its bilingual equivalents share one group ID)
    stem_groups: list[tuple[str, ...]] = []
    seen_canonical_group: set[str] = set()
    for st in base_note_stems:
        grp = _BILINGUAL_STEM_ALIASES.get(st, (st,))
        g_key = grp[0]
        if g_key not in seen_canonical_group:
            seen_canonical_group.add(g_key)
            stem_groups.append(grp)

    # Precompute ONNX vector similarities ONCE so Layers 1, 2 and 3 can perform O(1) semantic verification
    fused_scores: dict[str, float] = {}
    vec_sim_map: dict[str, float] = {}
    lex_sc_map: dict[str, float] = {}
    matched_groups_map: dict[str, set[int]] = {}
    header_hit_map: dict[str, bool] = {}
    min_matched_df_map: dict[str, int] = {}
    sims_all: Any = None
    file_to_idx: dict[str, int] = {}

    if _ONNX.ready and _ONNX.notes_vecs is not None and len(_ONNX.notes_files) > 0:
        try:
            np = _ONNX.np
            qv = _ONNX.encode([query])[0]
            sims_all = _ONNX.notes_vecs @ qv
            file_to_idx = _ONNX.notes_file_to_idx if len(_ONNX.notes_file_to_idx) == len(_ONNX.notes_files) else {
                fn_i: idx_i for idx_i, fn_i in enumerate(_ONNX.notes_files)
            }
            top_v = np.argsort(-sims_all)[:12]
            for idx_n in top_v.tolist():
                sim_val = float(sims_all[idx_n])
                if sim_val < 0.58:
                    continue
                fn = _ONNX.notes_files[idx_n]
                vec_sim_map[fn] = sim_val
                fused_scores[fn] = fused_scores.get(fn, 0.0) + max(0.0, (sim_val - 0.50) * 75.0)
        except Exception:
            sims_all = None
            file_to_idx = {}

    if md_source:
        scored_md: list[tuple[float, str, str, str, bool]] = []
        for entry in md_source:
            tag, s, sl = entry if len(entry) == 3 else ("MEMORY.md", entry[0], entry[1])
            hits_cnt = 0
            for grp in stem_groups:
                if any(len(g_st) >= 3 and _has_word_prefix(sl, g_st) for g_st in grp):
                    hits_cnt += 1
            if hits_cnt >= 2 or (hits_cnt == 1 and len(stem_groups) == 1 and len(stem_groups[0][0]) >= 4):
                boost = 0.4 if tag == "MEMORY_AGY.md" else (0.2 if tag == "TOP_INSTINCTS" else 0.0)
                md_refs = re.findall(r"([a-zA-Z0-9_.-]+\.md)", s)
                line_fmt = f"  - [{tag}] {s[:230]}"
                l1_kind = "rule" if tag == "TOP_INSTINCTS" else "ref"
                l1_key = ""
                l1_swapped = False
                ref_fn = _line_superseded_ref(s, sup_stems) or (md_refs[-1] if md_refs else "")
                if ref_fn:
                    act_fn, act_meta, _sup_orig = _resolve_active_note(ref_fn)
                    if act_meta and act_meta.get("status") == "superseded":
                        continue
                    if is_meta_orch and act_meta and act_meta.get("type") not in _META_ORCH_NOTE_TYPES:
                        continue
                    if act_fn != ref_fn and act_meta:
                        act_desc = act_meta.get("desc") or act_meta.get("title") or act_fn
                        act_dig = str(act_meta.get("digest", "")).strip()
                        dig_part = f" | Факты: {act_dig[:160]}" if act_dig else ""
                        line_fmt = f"  - [{tag} ↻ актуальная замена] [`{act_fn}`] — {act_desc[:180]}{dig_part}"
                        l1_swapped = True
                    elif _note_meta_eff(ref_fn).get("status") == "superseded":
                        continue
                    if act_meta:
                        l1_key = act_fn
                        if str(act_meta.get("type", "")).lower() in _OWNER_RULE_NOTE_TYPES:
                            l1_kind = "rule"
                elif is_meta_orch and tag == "MEMORY.md":
                    continue
                if hits_cnt == 1 and sims_all is not None and l1_key and l1_key in file_to_idx:
                    if float(sims_all[file_to_idx[l1_key]]) < 0.45:
                        continue
                if l1_key:
                    k_l1 = inj_counts.get(l1_key, 0)
                    if k_l1 >= 2 or (k_l1 == 1 and hits_cnt < 3):
                        continue
                scored_md.append((hits_cnt + boost, line_fmt, l1_kind, l1_key, l1_swapped))
        scored_md.sort(key=lambda x: -x[0])
        for _sc_md, ln_md, kind_md, key_md, swapped_md in scored_md[:2]:
            if ln_md in line_kind:
                continue
            out_lines.append(ln_md)
            line_kind[ln_md] = kind_md
            if key_md:
                line_key[ln_md] = key_md
                if swapped_md:
                    l1_replaced[key_md] = ln_md

    # 2. Layer 2: Unified ONNX Vector + Concept-Group IDF Morphological Fusion across 2,420+ notes
    if _ONNX.notes_inv:
        total_notes = max(len(_ONNX.notes_meta), 2420)
        group_dfs: list[int] = []
        for grp in stem_groups:
            min_df = min((len(_ONNX.notes_inv.get(g_st, [])) for g_st in grp if _ONNX.notes_inv.get(g_st)), default=0)
            group_dfs.append(min_df)
        has_rare_group = any(0 < df <= 90 for df in group_dfs)
        note_scores: dict[str, float] = {}

        for g_idx, grp in enumerate(stem_groups):
            per_fn_best: dict[str, tuple[float, bool, int]] = {}
            for g_st in grp:
                postings = _ONNX.notes_inv.get(g_st, [])
                df = len(postings)
                if df == 0:
                    continue
                if has_rare_group and df > 160:
                    continue
                if len(stem_groups) == 1 and df > 12:
                    continue
                idf_factor = min(1.85, max(0.35, math.log(1.0 + total_notes / (1.0 + df)) / 5.2))
                for fn, w in postings:
                    contrib = w * 2.4 * idf_factor
                    is_hdr = w >= 4.0
                    prev = per_fn_best.get(fn)
                    if prev is None or contrib > prev[0]:
                        per_fn_best[fn] = (contrib, is_hdr or (prev[1] if prev else False), min(df, prev[2]) if prev else df)
                    elif df < prev[2]:
                        per_fn_best[fn] = (prev[0], prev[1] or is_hdr, df)
            for fn, (contrib, is_hdr, df_best) in per_fn_best.items():
                note_scores[fn] = note_scores.get(fn, 0.0) + contrib
                matched_groups_map.setdefault(fn, set()).add(g_idx)
                if is_hdr:
                    header_hit_map[fn] = True
                if df_best < min_matched_df_map.get(fn, 9999):
                    min_matched_df_map[fn] = df_best

        if not is_meta_orch:
            _, syn_raw = expand_synonyms(substantive_tokens, query)
            flat_grp_stems = {s for grp in stem_groups for s in grp}
            syn_note_stems = [
                s for s in dict.fromkeys([_note_stem(x) for x in syn_raw] + syn_raw)
                if s not in flat_grp_stems and s not in _GENERIC_STOP_STEMS
            ]
            for st in syn_note_stems[:10]:
                postings = _ONNX.notes_inv.get(st, [])
                df = len(postings)
                if df == 0 or df > 90:
                    continue
                idf_factor = min(1.4, max(0.30, math.log(1.0 + total_notes / (1.0 + df)) / 5.5))
                for fn, w in postings:
                    if fn in matched_groups_map:  # synonym only reinforces notes that already matched >=1 real query group
                        note_scores[fn] = note_scores.get(fn, 0.0) + w * 1.15 * idf_factor

        for fn, rsc in note_scores.items():
            g_cnt = len(matched_groups_map.get(fn, ()))
            has_hdr = header_hit_map.get(fn, False)
            # Require >=2 matched concept groups, OR a single-concept query with a direct title/description header hit (df <= 12)
            if g_cnt < 2 and not (len(stem_groups) == 1 and has_hdr and min_matched_df_map.get(fn, 9999) <= 12):
                continue
            final_lex = rsc * (1.0 + 0.35 * g_cnt)
            if final_lex >= 10.5:
                lex_sc_map[fn] = final_lex
                fused_scores[fn] = fused_scores.get(fn, 0.0) + min(final_lex, 48.0)

    is_debug_q = bool(DEBUG_QUERY_RE.search(query)) and not is_meta_orch
    for fn in list(fused_scores.keys()):
        meta_raw = _ONNX.notes_meta.get(fn) or {}
        fused_scores[fn] *= _note_type_decay_mult(meta_raw)
        if is_debug_q and meta_raw.get("type") == "trajectory":
            fused_scores[fn] += 10.0
    if inj_counts:
        # F = 1 / (1 + k) ** 2 on the final note score, keyed by the active (post-supersede) file
        for fn in list(fused_scores.keys()):
            k_fn = inj_counts.get(_resolve_active_note(fn)[0], 0)
            if k_fn:
                fused_scores[fn] *= _repeat_suppress_factor(k_fn)

    ranked_fused = sorted(fused_scores.items(), key=lambda kv: -kv[1])
    seen_files: set[str] = set()
    layer2_counts = {"rule": 0, "traj": 0, "ref": 0}
    layer2_clusters: dict[str, int] = {}

    for raw_fn, fsc in ranked_fused:
        if len(seen_files) >= max_items + 4:
            break
        v_sim = vec_sim_map.get(raw_fn, 0.0)
        has_exact_vec = False
        if sims_all is not None and raw_fn in file_to_idx:
            v_sim = float(sims_all[file_to_idx[raw_fn]])
            has_exact_vec = True
        l_sc = lex_sc_map.get(raw_fn, 0.0)
        g_cnt = len(matched_groups_map.get(raw_fn, ()))
        min_df = min_matched_df_map.get(raw_fn, 9999)
        if has_exact_vec and l_sc > 0.0 and v_sim < 0.45 and not (l_sc >= 32.0 and min_df <= 12):
            continue
        if (v_sim < 0.64 and l_sc < 11.0) or (l_sc == 0.0 and v_sim < 0.70):
            continue
        single_grp_ok = (
            len(stem_groups) == 1
            and header_hit_map.get(raw_fn, False)
            and min_df <= 12
            and (not has_exact_vec or v_sim >= 0.56)
        )
        if g_cnt < 2 and v_sim < 0.68 and not single_grp_ok:
            continue

        active_fn, meta, sup_origin = _resolve_active_note(raw_fn)
        if not meta or meta.get("status") == "superseded":
            continue
        if active_fn in seen_files:
            continue
        ntype = str(meta.get("type", "note")).lower()
        if is_meta_orch and ntype not in _META_ORCH_NOTE_TYPES:
            continue
        k_rep = inj_counts.get(active_fn, 0)
        f_rep = _repeat_suppress_factor(k_rep)
        if active_fn not in dbg["notes"]:
            dbg["notes"][active_fn] = {
                "raw": round(fsc / f_rep, 4), "k": k_rep, "f": f_rep, "eff": round(fsc, 4), "shown": False,
            }
        if k_rep and (k_rep >= _MEM_REPEAT_HARD_CAP or fsc < _MEM_REPEAT_SCORE_FLOOR):
            continue
        # Guard secret/token notes unless the query explicitly asks about tokens/keys/auth
        if re.search(r"(?:token|oauth|secret|password|cred|api-key)", active_fn, re.I):
            if not re.search(r"(?:токен|ключ|oauth|авториз|парол|логин|креды|credential|api)", query, re.I):
                continue
        kind = "rule" if ntype in _OWNER_RULE_NOTE_TYPES else ("traj" if ntype == "trajectory" else "ref")
        base = _recall_base_slug(active_fn)
        if layer2_counts[kind] >= (max_items if kind == "ref" else 2) or layer2_clusters.get(base, 0) >= 2:
            continue
        layer2_counts[kind] += 1
        layer2_clusters[base] = layer2_clusters.get(base, 0) + 1
        seen_files.add(active_fn)

        fpath = meta.get("path") or (
            (AGY_BRIDGE_DIR / "memory" / active_fn).as_posix()
            if (AGY_BRIDGE_DIR / "memory" / active_fn).is_file()
            else (default_mem_dir / active_fn).as_posix()
        )
        desc = meta.get("desc") or meta.get("title") or active_fn
        digest = str(meta.get("digest", "")).strip()
        badge_parts = []
        if v_sim >= 0.50:
            badge_parts.append(f"vec:{v_sim:.2f}")
        if l_sc >= 10.0:
            badge_parts.append(f"lex:{l_sc:.0f}")
        badge = "+".join(badge_parts) or f"sc:{fsc:.0f}"
        sup_tag = " [↻ актуальная замена]" if sup_origin else ""
        digest_str = f"\n    ↳ Факты: {digest[:240]}" if digest and digest[:80].lower() not in desc.lower() else ""
        note_line = f"  - [{badge} · {ntype}]{sup_tag} [`{active_fn}`](file:///{fpath}) — {desc[:150]}{digest_str}"
        dup_l1 = l1_replaced.pop(active_fn, "")
        if dup_l1 and dup_l1 in out_lines:
            out_lines.remove(dup_l1)
        out_lines.append(note_line)
        line_kind[note_line] = kind
        line_key[note_line] = active_fn

    # 3. Layer 3: Unified Knowledge Graph 2-Hop Traversal (strict word-prefix boundary, skipped on meta-swarm prompts)
    if not is_meta_orch:
        graph_db = UNIFIED_GRAPH_DB if UNIFIED_GRAPH_DB.is_file() else (TMP_DIR / "graph_ro_copy.db")
        if not graph_db.is_file() and (CLAUDE_DIR / "memory-graph" / "graph.db").is_file():
            try:
                TMP_DIR.mkdir(parents=True, exist_ok=True)
                shutil.copy2(CLAUDE_DIR / "memory-graph" / "graph.db", graph_db)
            except Exception:
                pass
        if graph_db.is_file():
            try:
                conn = sqlite3.connect(f"file:{graph_db.as_posix()}?mode=ro", uri=True)
                graph_added = 0
                cand_terms = sorted(
                    [
                        st for st in base_note_stems
                        if len(st) >= 5
                        and st not in _META_ORCH_STEM_SET
                        and 0 < len(_ONNX.notes_inv.get(st, [])) <= 80
                    ],
                    key=lambda st_: len(_ONNX.notes_inv.get(st_, [])),
                )[:4]
                seen_gnodes: set[str] = set()

                def _g_matched_groups(*haystacks: str) -> int:
                    cnt = 0
                    non_empty = [h for h in haystacks if h]
                    for grp in stem_groups:
                        if any(len(g_st) >= 3 and _has_word_prefix(h, g_st) for h in non_empty for g_st in grp):
                            cnt += 1
                    return cnt

                def _g_vec_sim(fn_or_stem: str) -> float | None:
                    if sims_all is None or not file_to_idx:
                        return None
                    cand_fn = fn_or_stem if fn_or_stem.endswith(".md") else f"{fn_or_stem}.md"
                    idx_s = file_to_idx.get(cand_fn)
                    if idx_s is None:
                        idx_s = file_to_idx.get(fn_or_stem)
                    return float(sims_all[idx_s]) if idx_s is not None else None

                for tok in cand_terms:
                    if graph_added >= 2:
                        break
                    # v5.3: whole-word filter BEFORE the limit, name hits above title hits (no LIKE-substring noise)
                    rows = _graph_match_nodes(_graph_nodes_cached(conn, graph_db), tok, limit=8)
                    for gname, gtype, gtitle, gstatus in rows:
                        if gname in seen_gnodes or f"{gname}.md" in seen_files:
                            continue
                        seen_gnodes.add(gname)
                        name_hay = _norm(str(gname or "").replace(":", " ").replace("-", " ").replace("_", " "))
                        title_hay = _norm(str(gtitle or ""))
                        is_entity_node = str(gname or "").startswith(("proj:", "company:", "person:", "tool:"))
                        in_name_hit = _has_word_prefix(name_hay, tok)
                        g_note_fn = f"{gname}.md"
                        g_act_fn, g_act_meta, _g_orig = _resolve_active_note(g_note_fn)
                        g_sup = bool(
                            gstatus == "superseded"
                            or _overlay_key(gname) in sup_stems
                            or (g_act_meta and g_act_meta.get("status") == "superseded")
                        )
                        if g_sup:
                            # superseded node (graph status / index / overlay): only its live successor may surface
                            # v7.6: require >=2 matched query stems OR vec_sim(qv, successor) >= 0.62
                            if (
                                g_act_meta
                                and g_act_fn != g_note_fn
                                and g_act_meta.get("status") != "superseded"
                                and g_act_fn not in seen_files
                                and not inj_counts.get(g_act_fn, 0)
                            ):
                                m_grps = _g_matched_groups(
                                    name_hay,
                                    title_hay,
                                    _norm(str(g_act_fn).replace("-", " ").replace("_", " ")),
                                    _norm(str(g_act_meta.get("title") or "")),
                                    _norm(str(g_act_meta.get("desc") or "")),
                                )
                                succ_sim = _g_vec_sim(g_act_fn)
                                if not (m_grps >= 2 or (succ_sim is not None and succ_sim >= 0.62)):
                                    continue
                                seen_files.add(g_act_fn)
                                g_desc = str(g_act_meta.get("desc") or g_act_meta.get("title") or "")[:130]
                                g_line = f"  - [Graph ↻ актуальная замена] **`{g_act_fn}`**: {g_desc}"
                                out_lines.append(g_line)
                                line_key[g_line] = g_act_fn
                                if str(g_act_meta.get("type", "")).lower() in _OWNER_RULE_NOTE_TYPES:
                                    line_kind[g_line] = "rule"
                                graph_added += 1
                            if graph_added >= 2:
                                break
                            continue
                        sup_rows = conn.execute(
                            "SELECT src FROM edges WHERE dst = ? AND rel = 'supersedes' ORDER BY rowid DESC LIMIT 1",
                            (gname,),
                        ).fetchall()
                        if sup_rows:
                            succ_name = sup_rows[0][0]
                            succ_row = conn.execute("SELECT title, status FROM nodes WHERE name = ?", (succ_name,)).fetchone()
                            if (succ_row and succ_row[1] == "superseded") or _overlay_key(succ_name) in sup_stems:
                                continue
                            succ_title = succ_row[0] if succ_row else ""
                            m_grps = _g_matched_groups(
                                name_hay,
                                title_hay,
                                _norm(str(succ_name).replace("-", " ").replace("_", " ")),
                                _norm(str(succ_title)),
                            )
                            succ_sim = _g_vec_sim(str(succ_name))
                            if not (m_grps >= 2 or (succ_sim is not None and succ_sim >= 0.62)):
                                continue
                            out_lines.append(
                                f"  - [Graph ↻ актуальный узел] **`{succ_name}`**: {str(succ_title)[:130]}"
                            )
                            graph_added += 1
                        elif is_entity_node:
                            # v7.6: restrict single-stem Layer 3 matches to named entity nodes matching name_hay ONLY
                            m_grps = _g_matched_groups(name_hay, title_hay)
                            if m_grps < 2 and not in_name_hit:
                                continue
                            nbrs = conn.execute(
                                "SELECT n.name, n.title FROM edges e JOIN nodes n ON n.name = e.src "
                                "WHERE e.dst = ? AND COALESCE(n.status,'active') != 'superseded' "
                                "ORDER BY n.mtime DESC LIMIT 8",
                                (gname,),
                            ).fetchall()
                            nbrs = [r for r in nbrs if _overlay_key(r[0]) not in sup_stems][:2]
                            if nbrs:
                                nbr_txt = "; ".join(f"`{r[0]}` ({str(r[1])[:70]})" for r in nbrs)
                                out_lines.append(f"  - [Graph 2-hop `{gname}`] Связанные узлы: {nbr_txt}")
                                graph_added += 1
                        if graph_added >= 2:
                            break
                conn.close()
            except Exception:
                pass

    # 4. Layer 4: Explicit Trajectory / Ruled-Out Hypotheses Lookup on Debug Queries (>=2 substantive stems)
    if is_debug_q and not any("· trajectory]" in ln for ln in out_lines):
        q_subst_stems = set(base_note_stems)
        best_traj: tuple[float, str, dict[str, Any]] | None = None
        for fn, meta in _ONNX.notes_meta.items():
            if meta.get("type") != "trajectory" or meta.get("status") == "superseded" or fn in seen_files:
                continue
            if overlay and _overlay_key(fn) in overlay:
                continue
            overlap = len(q_subst_stems & (set(meta.get("ns", [])) | set(meta.get("ds", []))))
            v_tr = vec_sim_map.get(fn, 0.0)
            k_tr = inj_counts.get(fn, 0)
            if k_tr >= 2 or (k_tr == 1 and overlap < 3):
                continue
            if _trajectory_symptom_ok(overlap, v_tr):
                tr_score = overlap + v_tr
                if best_traj is None or tr_score > best_traj[0]:
                    best_traj = (tr_score, fn, meta)
        if best_traj:
            _, t_fn, t_meta = best_traj
            t_path = t_meta.get("path") or (default_mem_dir / t_fn).as_posix()
            t_dig = str(t_meta.get("digest", ""))[:220]
            t_line = (
                f"  - [Trajectory · ruled-out] [`{t_fn}`](file:///{t_path}) — {t_meta.get('desc', '')[:130]}"
                + (f"\n    ↳ Опыт отладки: {t_dig}" if t_dig else "")
            )
            out_lines.append(t_line)
            line_kind[t_line] = "traj"
            line_key[t_line] = t_fn

    # 5. Layer 5: Antigravity Conversation History FTS5 (`agy_chats.db`, rare-token AND + router-noise strip)
    if not is_meta_orch and AGY_CHATS_DB.is_file() and CHAT_RECALL_CUE_RE.search(query):
        fts_toks = [
            t for t in substantive_tokens
            if len(t) >= 4 and _note_stem(t) not in ("чат", "сесс", "вчер", "прошл", "обсужда", "говор", "останов")
        ][:6]
        if len(fts_toks) >= 2:
            ranked_fts = sorted(fts_toks, key=lambda t_: len(_ONNX.notes_inv.get(_note_stem(t_), [])))
            must_toks = ranked_fts[:2]
            rest_toks = ranked_fts[2:]
            fts_q = f'"{must_toks[0]}"* AND "{must_toks[1]}"*'
            if rest_toks:
                fts_q = f'({fts_q})'
        elif len(fts_toks) == 1 and len(fts_toks[0]) >= 5:
            fts_q = f'"{fts_toks[0]}"*'
        else:
            fts_q = ""
        if fts_q:
            try:
                c_db = sqlite3.connect(f"file:{AGY_CHATS_DB.as_posix()}?mode=ro", uri=True)
                c_rows = c_db.execute(
                    "SELECT m.conv_id, c.title, m.role, snippet(agy_messages_fts, 4, '[', ']', ' … ', 20) "
                    "FROM agy_messages_fts m LEFT JOIN agy_conversations c ON c.conv_id = m.conv_id "
                    "WHERE agy_messages_fts MATCH ? ORDER BY bm25(agy_messages_fts) LIMIT 2",
                    (fts_q,),
                ).fetchall()
                c_db.close()
                for cid, ctitle, crole, csnip in c_rows:
                    cleaned_raw = _ROUTER_SNIPPET_NOISE_RE.sub("", str(csnip))
                    clean_snip = " ".join(cleaned_raw.split())[:170]
                    if len(clean_snip) >= 12 and not _line_superseded_ref(clean_snip, sup_stems):
                        out_lines.append(f"  - [AGY Chat `{str(cid)[:8]}` · {crole}] «{str(ctitle)[:70]}»: {clean_snip}")
            except Exception:
                pass

    final_bullets = _prioritize_recall(out_lines, line_kind, line_key, max_items)
    shown_keys = list(dict.fromkeys(line_key[ln] for ln in final_bullets if ln in line_key))
    for key_s in shown_keys:
        if key_s in dbg["notes"]:
            dbg["notes"][key_s]["shown"] = True
    dbg["shown_keys"] = shown_keys
    dbg["is_meta_orch"] = is_meta_orch
    _RECALL_LAST_DEBUG.clear()
    _RECALL_LAST_DEBUG.update(dbg)
    _mem_inject_record(conv_id, shown_keys)
    return _assemble_recall_sections(final_bullets, line_kind)


def learn_skill_prototype_live(
    query: str,
    skill_name: str,
    skills_list: list[dict[str, Any]],
    source: str = "post_tool_use",
) -> dict[str, Any]:
    """Self-evolving router: persist a VERIFIED user phrasing -> target skill prototype and hot-append to ONNX RAM.

    v5.0: only verified promotions (`dream` / `transcript_forensics` / manual) are accepted. Raw `post_tool_use`
    read_file signals go to `the state directory/pending_prototypes.jsonl` instead (prototype self-poisoning fix).
    The stored query is the Stage-0 sanitized intent (no forwarded posts / dumps / code / file paths).
    """
    src_norm = (source or "").strip().lower()
    if src_norm not in VERIFIED_PROTO_SOURCES:
        return {"ok": False, "skipped": f"unverified_source:{source}", "hint": "append to pending_prototypes.jsonl; promote via dream/transcript_forensics"}
    st0 = extract_stage0_intent(query)
    if st0.get("oos_candidate"):
        return {"ok": False, "skipped": f"stage0_oos:{st0['oos_candidate']}"}
    q_clean = " ".join((st0.get("positive_intent_text") or "").split())[:260]
    if len(q_clean) < 12 or is_conversational_only(q_clean):
        return {"ok": False, "skipped": "query_too_short_or_conversational"}

    sname_map = {s["name"]: idx for idx, s in enumerate(skills_list)}
    if skill_name not in sname_map:
        return {"ok": False, "skipped": f"unknown_skill:{skill_name}"}
    target_idx = sname_map[skill_name]

    UNIFIED_MEM_DIR.mkdir(parents=True, exist_ok=True)
    q_norm = _norm(q_clean)
    if LEARNED_PROTOS_JSONL.is_file():
        for ln in LEARNED_PROTOS_JSONL.read_text(encoding="utf-8", errors="ignore").splitlines():
            if not ln.strip():
                continue
            try:
                row = json.loads(ln)
                if row.get("skill") == skill_name and _norm(str(row.get("query", ""))) == q_norm:
                    return {"ok": True, "added": False, "reason": "already_learned_exact"}
            except Exception:
                continue

    vec_new = None
    if _ONNX.ensure_loaded() and _ONNX.proto_vecs is not None:
        np = _ONNX.np
        vec_new = _ONNX.encode([f"{skill_name}: {q_clean}"])
        # Check if existing prototypes for this skill already have cosine >= 0.91
        same_mask = [pos for pos, s_i in enumerate(_ONNX.proto_skill_idx) if s_i == target_idx]
        if same_mask:
            sims = (_ONNX.proto_vecs[same_mask] @ vec_new[0]).tolist()
            if max(sims, default=0.0) >= 0.91:
                return {"ok": True, "added": False, "reason": f"already_close_cosine:{max(sims):.3f}"}

    record = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "skill": skill_name,
        "query": q_clean,
        "source": source,
    }
    with LEARNED_PROTOS_JSONL.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")

    if vec_new is not None and _ONNX.proto_vecs is not None:
        _ONNX.proto_vecs = _ONNX.np.vstack([_ONNX.proto_vecs, vec_new])
        _ONNX.proto_skill_idx.append(target_idx)
        _ONNX.learned_proto_count += 1

    return {
        "ok": True,
        "added": True,
        "skill": skill_name,
        "learned_total": _ONNX.learned_proto_count,
    }


def _known_failure_trajectory(failures: list[str]) -> str:
    """Match specific contiguous error text against the indexed symptoms of active trajectories."""
    if not failures:
        return ""
    _ONNX.ensure_memory_fresh()
    _load_supersede_overlay()
    documents = {}
    for fn, meta in _ONNX.notes_meta.items():
        if meta.get("type") == "trajectory" and _note_meta_eff(fn).get("status") != "superseded":
            content = " ".join(str(meta.get(k) or "") for k in ("title", "desc", "digest"))
            documents[fn] = " " + " ".join(re.findall(r"[\w-]+", _norm(content))) + " "
    known = []
    for failure in dict.fromkeys(failures):
        words = re.findall(r"[\w-]+", _norm(failure))
        if len(words) < 3:
            return ""
        # Take the symptom before variable paths, offsets and invocation details.
        phrase = " " + " ".join(words[:min(4, len(words))]) + " "
        match = next((fn for fn, content in documents.items() if phrase in content), "")
        if not match:
            return ""
        known.append(match)
    return ", ".join(dict.fromkeys(known))


def classify_learning_signal(user_text: str, telemetry: dict[str, Any] | None = None) -> dict[str, Any]:
    """Fast <6ms Local ONNX Decision Head classifying whether the completed turn MUST persist memory or skill evolution."""
    t0 = time.perf_counter()
    telem = telemetry or {}
    mem_written = bool(telem.get("memory_written", False))
    skill_updated = bool(telem.get("skill_updated", False))
    fix_after_fail = int(telem.get("fix_after_fail_count", 0))
    mutating_actions = int(telem.get("mutating_actions", 0))

    u_clean = " ".join((user_text or "").strip().split())
    if mem_written and (skill_updated or fix_after_fail < 2):
        return {
            "ok": True,
            "should_gate": False,
            "learn_prob": 0.05,
            "signal_type": "already_persisted",
            "reason": "",
            "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
        }

    # Case 1: Non-trivial debugging / skill-script friction during the turn (2+ tool failures recovered by fixes)
    if fix_after_fail >= 2 and not mem_written and not skill_updated:
        failures = [str(x).partition(":")[-1] for x in telem.get("failed_tools") or []]
        known = _known_failure_trajectory(failures)
        if known:
            return {"ok": True, "should_gate": False, "learn_prob": 0.05, "signal_type": "known_trajectory",
                    "reason": known, "latency_ms": round((time.perf_counter() - t0) * 1000, 2)}
        paths = [*failures, *(str(x) for x in telem.get("failed_paths") or [])]
        skill_path = re.search(r"(?i)(?:^|[/\\\s])skills[/\\]([a-z0-9][a-z0-9_-]*)[/\\]", "\n".join(paths))
        if skill_path:
            sk = skill_path[1].lower()
            reason = (
                f"[AUTO-EVOLVE GATE · skill_friction (fails_fixed={fix_after_fail})] В этом ходу при работе со скиллом "
                f"`{sk}` возникло {fix_after_fail} сбоев инструментов, которые ты обошёл. Перед завершением ответа "
                f"зафиксируй найденные грабли в сам скилл командой:\n"
                f"`python \"{AGY_BRIDGE_DIR.as_posix()}/bin/agy-bridge.py\" skill-gotcha {sk} "
                f"--symptom \"<что падало>\" --fix \"<рабочий обход>\"` (или запиши `trajectory` через `@bridge remember`), затем кратко заверши ответ."
            )
            return {
                "ok": True,
                "should_gate": True,
                "learn_prob": 0.91,
                "signal_type": "skill_friction",
                "reason": reason,
                "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
            }
        reason = (
            f"[AUTO-LEARNING GATE · debugging_trajectory (fails_fixed={fix_after_fail})] В этом ходу было отлажено "
            f"{fix_after_fail} ошибок/гипотез без записи в память. Запиши траекторию отладки через:\n"
            f"`python \"{AGY_BRIDGE_DIR.as_posix()}/bin/agy-bridge.py\" remember --type trajectory "
            f"--slug trajectory-<topic> --description \"<симптом и причина>\" --content \"...\"`, затем заверши ответ."
        )
        return {
            "ok": True,
            "should_gate": True,
            "learn_prob": 0.88,
            "signal_type": "debugging_trajectory",
            "reason": reason,
            "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
        }

    has_corr_cue = bool(OWNER_CORRECTION_CUE_RE.search(u_clean))
    if not has_corr_cue and (len(u_clean) < 16 or is_conversational_only(u_clean)):
        return {
            "ok": True,
            "should_gate": False,
            "learn_prob": 0.04,
            "signal_type": "conversational",
            "reason": "",
            "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
        }

    # Cue + ONNX Decision Head scoring on user prompt
    best_type = "owner_correction" if has_corr_cue else "routine_qa"
    max_pos = 0.72 if has_corr_cue else 0.0
    max_neg = 0.0

    if _ONNX.ensure_loaded() and _ONNX.learn_pos_vecs is not None and _ONNX.learn_neg_vecs is not None:
        try:
            uv = _ONNX.encode([u_clean[:350]])[0]
            p_sims = (_ONNX.learn_pos_vecs @ uv).tolist()
            n_sims = (_ONNX.learn_neg_vecs @ uv).tolist()
            best_i = max(range(len(p_sims)), key=lambda i: p_sims[i])
            max_pos = float(p_sims[best_i])
            max_neg = float(max(n_sims, default=0.0))
            if not has_corr_cue:
                best_type = _ONNX.learn_pos_types[best_i]
        except Exception:
            pass

    margin = max_pos - max_neg + (0.28 if has_corr_cue else 0.0) + (0.08 if mutating_actions >= 2 else 0.0)
    learn_prob = round(1.0 / (1.0 + math.exp(-(margin - 0.10) * 9.5)), 3)

    # Case 2: Explicit or high-confidence Owner Correction / Standing Preference
    if not mem_written and (has_corr_cue or (best_type == "owner_correction" and max_pos >= 0.66 and margin >= 0.14)):
        reason = (
            f"[AUTO-LEARNING GATE · owner_correction (noul={learn_prob:.2f})] Владелец дал коррекцию или правило "
            f"поведения, но `@bridge remember` в этом ходу не вызывался. Сохрани правило прямо сейчас:\n"
            f"`python \"{AGY_BRIDGE_DIR.as_posix()}/bin/agy-bridge.py\" remember --type feedback "
            f"--slug feedback-<slug> --description \"<триггер -> правило>\" --content \"<правило + **Why:** + **How to apply:**>\"`, "
            f"после чего заверши ход."
        )
        return {
            "ok": True,
            "should_gate": True,
            "learn_prob": max(learn_prob, 0.85),
            "signal_type": "owner_correction",
            "reason": reason,
            "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
        }

    # Case 3: Major architectural / project state change with 3+ mutating file/command actions
    if (
        not mem_written
        and mutating_actions >= 3
        and best_type in ("state_or_decision", "skill_evolution")
        and max_pos >= 0.65
        and learn_prob >= 0.82
    ):
        reason = (
            f"[AUTO-LEARNING GATE · {best_type} (noul={learn_prob:.2f}, mutations={mutating_actions})] "
            f"Выполнено крупное изменение архитектуры/проекта/скилла без фиксации в памяти. Сохрани итог через "
            f"`@bridge remember --type project --slug <slug> --description \"...\" --content \"...\"` (с путями и откатом) и заверши ход."
        )
        return {
            "ok": True,
            "should_gate": True,
            "learn_prob": learn_prob,
            "signal_type": best_type,
            "reason": reason,
            "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
        }

    return {
        "ok": True,
        "should_gate": False,
        "learn_prob": learn_prob,
        "signal_type": best_type,
        "max_pos_sim": round(max_pos, 3),
        "max_neg_sim": round(max_neg, 3),
        "reason": "",
        "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
    }


# v6.3: Skill Execution Tier Classification (SELF_CLI vs HEAVY_BUILDER)
SELF_CLI_SKILLS = {
    "google-workspace", "outlook-desktop", "email-imap", "use-spark",
    "plaud", "tldv", "zoom", "tg-bot-publish", "max-messenger", "whatsapp-client", "sms-twilio",
    "ozon-shopping", "stock-analysis", "youtube-transcript", "video-downloader", "perplexity",
    "promise-tracker", "server-health", "deepl-pro", "jev", "decision-models",
    "book-mentions-monitor", "maps-places", "home-assistant", "headhunter",
}

HEAVY_BUILDER_SKILLS = {
    "manus-slides", "kp-deck-factory", "slides", "code-cartoon", "cinecode", "sketch-course-video",
    "course-factory", "paper-collage-video", "video-shotcraft", "video-montage", "video-generation", "video-remake",
    "site-deconstruct", "craft-anything", "design-orchestrator", "claude-design", "website-creation",
    "ceo-council", "agent-swarm", "threejs-vfx", "manim", "blender-3d", "autocad-com",
    "editorial-diagrams", "cards-creator", "installer-builder", "autonomous-agent-creator",
}

_BUILD_ACTION_RE = re.compile(
    r"(?<![а-яё])(?:созда\w*|сдела\w*|напиш\w*|собери\w*|собер\w*|разработ\w*|спроектир\w*|реализу\w*|внедр\w*|"
    r"интегрир\w*|сверста\w*|склонир\w*|зареверс\w*|реверс\w*|исправ\w*|почин\w*|доработ\w*|перепиш\w*|"
    r"переработ\w*|пересобр\w*|докрут\w*|довест\w*|доведи\w*|исследу\w*|проанализир\w*|аудит\w*|код\s*ревью|"
    r"найди\s+баг\w*|протестир\w*|отрендер\w*|смонтир\w*|нареж\w*|сгенерир\w*|сгенер\w*|оформ\w*|подготов\w*|"
    r"дожми\w*|прожар\w*|разверн\w*|задепло\w*|оптимизир\w*)(?![а-яё])",
    re.I,
)

_SWARM_SCOPE_RE = re.compile(
    r"(?:все\s+(?:мои\s+)?(?:сесси\w*|чат\w*|файл\w*|проект\w*|скилл\w*)|весь\s+(?:проект|репо\w*|код|флот)|"
    r"несколько\s+(?:файл\w*|дней|недел\w*|вариант\w*)|за\s+недел\w+|консилиум\w*|роем|рой\b|волнам\w*|"
    r"(?:рас)?параллел\w*|опус\w*\s+и\s+астр\w*|кросс[- ]?верифиц\w*|кросс[- ]?ревью|"
    r"(?:лендинг|фронтенд\w*)\s+и\s+бэкенд\w*|веб\s+платформ\w*\s+и\s+.*?(?:мини\s*апп|бот))",
    re.I,
)

_EXPLICIT_SUBAGENT_RE = re.compile(
    r"(?<![а-яёa-z])(?:субагент\w*|опус\w*|opus|астр\w*|astra|кодекс\w*|codex|фейбл\w*|fable|роем|рой\b|консилиум\w*)(?![а-яёa-z])",
    re.I,
)

_SUBAGENT_INVOKE_VERB_RE = re.compile(
    r"(?<![а-яё])(?:запуст\w*|прогон\w*|вызов\w*|позов\w*|переда\w*|делегир\w*|устро\w*|спрос\w*|подключ\w*)(?![а-яё])",
    re.I,
)

_MICRO_SELF_RE = re.compile(
    r"(?:опечатк\w*|одну\s+строк\w*|1\s+строк\w*|быстро\s+глянь|просто\s+(?:скажи|ответь|покажи|объясни)|"
    r"не\s+запускай\s+(?:субагент\w*|ничего|рой\b)|ничего\s+не\s+запуска\w*|без\s+субагент\w*|реши\s+сам|сделай\s+сам|"
    r"только\s+объясни)",
    re.I,
)

_DEFINITIONAL_QUESTION_RE = re.compile(
    r"^\s*(?:(?:объясни|расскажи|поясни|скажи)\s*,?\s*)?"
    r"(?:что\s+(?:такое|означа\w*|знач\w*|это\s+за)|зачем\s+нуж\w*|в\s+ч[её]м\s+(?:разниц\w*|смысл|суть))\b",
    re.I,
)

_SIMPLE_LOOKUP_VERB_RE = re.compile(
    r"(?<![а-яё])(?:пришли\s+мне|скинь\s+мне|отправь\s+в\s+избранн\w*|покажи\s+список|проверь\s+(?:баланс|статус|слоты)|"
    r"найди\s+чат\b|где\s+лежит|какой\s+статус|сколько\s+потратил)(?![а-яё])",
    re.I,
)


# v6.9 (R4): a past-tense question ABOUT model usage / spend ("какая сумма списалась ... когда агенты фейблом ключ
# использовали?", "сколько съел фейбл?", "сколько стоил прогон опусом?") is a lookup, not an order to run Fable.
_PAST_USAGE_RE = re.compile(
    r"(?<![а-яё])(?:использовал\w*|юзал\w*|съел\w*|съедал\w*|сожрал\w*|жрал\w*|списал\w*|списыва\w*|потратил\w*|"
    r"тратил\w*|израсходова\w*|стоил\w*|обошл\w*|отработал\w*|работал[аи]?|запускал\w*|гонял\w*|прогонял\w*|"
    r"крутил\w*|сж[её]г\w*|сжига\w*|ушл[оаи])(?![а-яё])",
    re.I,
)
_QUESTION_LEAD_RE = re.compile(
    r"^\s*(?:(?:а|и|ну|так|слушай|кстати)[\s,]+)?(?:какая|какой|какое|какие|сколько|почему|зачем|когда|кто|что|где|"
    r"откуда|на\s+что|за\s+что|во\s+сколько)(?![а-яё])",
    re.I,
)
# an actual order in the same message keeps the Fable request alive ("сколько съел? и запусти им тесты")
_MODEL_ORDER_CUE_RE = re.compile(
    r"(?<![а-яёa-z])(?:используй|юзай|запусти|запускай|прогони|прогоняй|делегируй|разработай|сделай|вызови|позови|"
    r"передай|подключи|гони|возьми)(?![а-яёa-z])"
    r"|(?<![а-яёa-z])(?:можешь|сможешь|надо|нужно|давай|хочу|попробуй)\s+(?:[а-яёa-z0-9.-]+\s+){0,2}?"
    r"(?:запуст|прогна|прогон|использова|делегирова|вызва|подключ|разработа|сдела)\w*",
    re.I,
)

# v6.4: explicit Fable 5.2 requests ("с фейблами разработай", "роем фейблов 5.2", "fable-subagent")
_FABLE_REQUEST_RE = re.compile(r"(?:фейбл\w*|fable[\s_-]*5\.?[12]?|fable-subagent)", re.I)
_FABLE_USE_CUE_RE = re.compile(
    r"(?<![а-яёa-z])(?:фейблами|фейблом|фейблов|фейблу|через\s+фейбл\w*|с\s+помощью\s+фейбл\w*|на\s+фейбл\w*|"
    r"используй|юзай|запуст\w*|прогон\w*|делегир\w*|роем|рой|субагент\w*|fable-subagent|via\s+fable|with\s+fable|"
    r"using\s+fable|use\s+fable)(?![а-яёa-z])",
    re.I,
)
# Whole-config / whole-project audit = autonomous multi-wave work (>= L2)
_CONFIG_AUDIT_RE = re.compile(
    r"(?<![а-яё])(?:ревью|аудит\w*|провер\w*|пройди\w*|прошерст\w*|разбер\w*)\s+(?:[а-яёa-z0-9.-]+\s+){0,4}?"
    r"(?:конфиг\w*|конфигурац\w*|харнес\w*|роутер\w*|сетап\w*|всей\s+системы|всего\s+проекта|проекта)",
    re.I,
)
FABLE_BRIDGE_CMD = (
    f'python "{AGY_BRIDGE_DIR.as_posix()}/bin/agy-bridge.py" fable --account "<slot>" '
    '--task-id "<track_id>" -m claude-fable-5-2 -e max --own-codebase --mode workspace-write --timeout 5400 '
    '--prompt-file "<ТЗ.md>" -o "<ответ.md>"'
)
# v6.4-w2: Gemini 4 Carbon (`agy-bridge.py carbon`, alias `gemini`; `-m argon` = Gemini 4 Argon)
CARBON_BRIDGE_CMD = '@bridge carbon "<prompt>" [--prompt-file <ТЗ.md>] [--file <путь>] -o "<ответ.md>"'
# v6.8: every L2/L3 turn (and /teamwork, /boost, /ultracode, /uc) runs on the UltraCode adaptive spawn orchestrator —
# the owner no longer has to type «ультракод». The tracks below become nodes of ONE DAG with a live graph.
ULTRACODE_L23_LINE = (
    "  • ULTRACODE v6.8 (включён автоматически для L2/L3): треки ниже = узлы ОДНОГО DAG → "
    "`@bridge ultracode start --spec <spec.json> --conv-id <id>`, затем `@bridge ultracode wait-event --run latest` "
    "(сон 0 токенов) и по `#seq`/`HANDOFF:` — `replan`/`release`/`cancel`/`relay`; провайдеры fable·opus·sonnet·haiku·"
    "astra·sol·pplx·grok·carbon·argon·hydrogen·jev·mcp; живой граф — сайдкар UltraCode Workflow + `ultracode render-ui`. "
    "Шаблон спеки — навык `ultracode`."
)


def _fable_subagent_line(explicit: bool) -> str:
    lead = "ВЛАДЕЛЕЦ ЯВНО ЗАКАЗАЛ FABLE 5.2 — не подменяй на Opus: " if explicit else "Автономная многоволновая работа: "
    return (
        f"    {lead}`invoke_subagent(TypeName=\"fable-subagent\", Model=\"flash_lite\", Role=\"<трек>\", "
        f"Prompt=\"<ТЗ с путями, зоной записи и критериями приёмки>\")` → внутри `{FABLE_BRIDGE_CMD}`; "
        f"волна 2+ — тот же `--account` + `--task-id` и флаг `--resume` (горячий кэш промпта, 1 трек = 1 слот)."
    )


def _carbon_subagent_line(explicit: bool, argon: bool = False) -> str:
    model = "GEMINI 4 ARGON" if argon and not explicit else "GEMINI 4 CARBON"
    lead = (
        f"ВЛАДЕЛЕЦ ЯВНО ЗАКАЗАЛ {model} — не подменяй другой моделью: "
        if explicit
        else "Кросс-модельное мнение Gemini 4 Carbon (независимый взгляд другой семьи моделей): "
    )
    argon_note = " (`-m argon` — Gemini 4 Argon)" if argon else ""
    return (
        f"    {lead}хост Antigravity = Carbon → нативный `invoke_subagent(TypeName=\"reviewer\"|\"verifier\", "
        f"Model=\"inherit\", Role=\"<трек>\", Prompt=\"<ТЗ>\")`; иначе `{CARBON_BRIDGE_CMD}`{argon_note} "
        f"(`gemini-4-carbon`, 1M контекст, $0 по GOOGLE_API_KEY)."
    )


def classify_delegation_level(route_res: dict[str, Any]) -> dict[str, Any]:
    """v6.4 Deterministic-Semantic 4-Level Task Complexity & Delegation Classifier (L0..L3) + explicit Fable 5.2.

    v6.4-w3: an explicit `/boost` or `/teamwork` slash switch always yields level >= 2 (a swarm by definition).
    v6.8: so does `/ultracode` (alias `/uc`) — the UltraCode adaptive spawn orchestrator is a swarm by definition too.
    """
    reason = str(route_res.get("reason") or "")
    swarm_slash = [m for m in ("boost", "teamwork", "swarm", "ultracode") if m in (route_res.get("explicit_slash_modes") or [])]
    if not swarm_slash and reason in (
        "conversational_or_continuation_turn",
        "empty_intent_after_sanitize",
        "plan_status_question",
    ):
        return {"level": 0, "score": 0.0, "reasons": [reason], "silent": True, "fable_requested": False}

    # v6.4: classify the OWNER's words (a forwarded post's verbs must not inflate the level)
    q_text = str(
        route_res.get("owner_intent_text")
        or route_res.get("positive_intent_text")
        or route_res.get("intent_text")
        or route_res.get("query")
        or ""
    ).strip() or " ".join(swarm_slash)
    if not q_text:
        return {"level": 0, "score": 0.0, "reasons": ["empty"], "silent": True, "fable_requested": False}
    if (
        route_res.get("explicit_slash_modes")
        and not swarm_slash
        and is_conversational_only(_WF_MODE_WORD_RE.sub(" ", q_text))
    ):
        # v6.4-w3: "/goal продолжай", a bare "/plan": the switch IS the message — no fresh L0..L3 verdict to give
        return {"level": 0, "score": 0.0, "reasons": ["workflow_slash_only"], "silent": True, "fable_requested": False}

    choices = route_res.get("choices") or []
    tier_a_skills = [str(c.get("name", "")) for c in choices if isinstance(c, dict) and c.get("routing_tier", "A") == "A" and c.get("name")]
    all_skill_names = [str(c.get("name", "")) for c in choices if isinstance(c, dict) and c.get("name")]

    score = 0.0
    reasons_list: list[str] = []

    definitional_only = bool(
        _DEFINITIONAL_QUESTION_RE.search(q_text)
        and not swarm_slash
        and not _SUBAGENT_INVOKE_VERB_RE.search(q_text)
    )
    if definitional_only:
        score -= 4.5
        reasons_list.append("definitional_explanation_only")
    if _MICRO_SELF_RE.search(q_text):
        score -= 4.5
        reasons_list.append("micro_or_explicit_self")

    # Sentence-by-sentence evaluation so a question in sentence 1 never masks a build imperative in sentence 2
    sents = _split_sentences(q_text)
    build_sents = [] if definitional_only else [s for s in sents if _BUILD_ACTION_RE.search(s) and not _DEFINITIONAL_QUESTION_RE.search(s)]
    build_verbs_total = 0 if definitional_only else len(_BUILD_ACTION_RE.findall(q_text))
    owner_clauses = {_norm(c).strip() for c in _split_intent_clauses(q_text) if c.strip()}
    if not definitional_only and ((len(sents) >= 3 and len(build_sents) >= 2) or len(owner_clauses) >= 3):
        score += 1.5
        reasons_list.append("multi_clause_scope")
    # v6.9 (R4): "какая сумма списалась ... когда агенты фейблом ключ использовали?" — past-tense usage / spend question
    past_usage_question = bool(
        not build_sents
        and _PAST_USAGE_RE.search(q_text)
        and not _MODEL_ORDER_CUE_RE.search(q_text)
        and ("?" in q_text or _QUESTION_LEAD_RE.search(q_text))
    )
    has_subagent_invoke = bool(
        not past_usage_question
        and _EXPLICIT_SUBAGENT_RE.search(q_text)
        and (build_sents or _SUBAGENT_INVOKE_VERB_RE.search(q_text) or "?" not in q_text)
    )

    if has_subagent_invoke:
        score += 3.5
        reasons_list.append("explicit_subagent_request")

    if _SWARM_SCOPE_RE.search(q_text):
        # In a subscription swarm directive the named model and the parallelism
        # describe one delegation. Additional build/audit scope scores independently.
        score += 0.5 if has_subagent_invoke and _subscription_swarm_order(_norm(q_text)) else 2.5
        reasons_list.append("swarm_or_broad_scope")

    if build_sents:
        score += 2.0 + min(1.8, 0.5 * max(len(build_sents) - 1, build_verbs_total - 1))
        reasons_list.append(f"build_imperative:{max(len(build_sents), build_verbs_total)}")
    elif ("?" in q_text or past_usage_question) and not has_subagent_invoke:
        score -= 2.0
        reasons_list.append("question_without_build_verb")
    if past_usage_question:
        reasons_list.append("past_usage_question")

    if _SIMPLE_LOOKUP_VERB_RE.search(q_text) and not _SWARM_SCOPE_RE.search(q_text) and not has_subagent_invoke:
        score -= 2.0
        reasons_list.append("simple_lookup_or_send")

    # v6.4: explicit Fable 5.2 request ("с фейблами разработай", "роем фейблов 5.2") vs a mere mention ("фейбл вышел?")
    # v6.9 (R4): never on a past-tense usage / spend question ("... когда агенты фейблом ключ использовали?")
    fable_requested = bool(
        not past_usage_question
        and _FABLE_REQUEST_RE.search(q_text)
        and (_FABLE_USE_CUE_RE.search(q_text) or build_sents or _SUBAGENT_INVOKE_VERB_RE.search(q_text))
    )
    if fable_requested:
        reasons_list.append("explicit_fable_request")
    # v6.4-w2: Gemini 4 Carbon / Argon actually USED ("спроси карбон", "проверь карбоном") vs a mere mention
    # ("я подключил карбон", "карбон вышел?"); >= 2 model families in one order = cross-model run / council.
    q_norm = _norm(q_text)
    families = _model_families(q_norm)
    ext_use = bool(_EXT_MODEL_USE_CUE_RE.search(q_norm))
    carbon_requested = bool("carbon" in families and ext_use)
    argon_requested = bool("argon" in families and ext_use)
    cross_model = bool(len(families) >= 2 and (ext_use or _SWARM_RUN_CUE_RE.search(q_norm)))
    if carbon_requested or argon_requested:
        score += 1.5
        reasons_list.append("explicit_carbon_request" if carbon_requested else "explicit_argon_request")
    if cross_model:
        score += 2.0
        reasons_list.append("cross_model_request")
    config_audit = bool(_CONFIG_AUDIT_RE.search(q_text) and not definitional_only and not _MICRO_SELF_RE.search(q_text))
    if config_audit:
        score += 2.0
        reasons_list.append("full_config_audit")

    # Skill execution profile contribution (only from high-confidence Tier A skills!)
    has_heavy = any(s in HEAVY_BUILDER_SKILLS for s in tier_a_skills)
    has_audit = any(s in AUDIT_ASTRA_SKILLS for s in tier_a_skills) or bool(
        re.search(r"(?:аудит\w*|код\s*ревью|найди\s+баг\w*|безопасн\w*|фактчек\w*|верифиц\w*)", q_text, re.I)
    )
    only_self_cli = bool(tier_a_skills) and all(s in SELF_CLI_SKILLS for s in tier_a_skills)

    if has_heavy:
        score += 2.2
        reasons_list.append("heavy_builder_skill")
    if has_audit and (build_sents or _SWARM_SCOPE_RE.search(q_text) or _EXPLICIT_SUBAGENT_RE.search(q_text)):
        score += 1.5
        reasons_list.append("audit_verification")
    if only_self_cli and not _SWARM_SCOPE_RE.search(q_text) and not _EXPLICIT_SUBAGENT_RE.search(q_text):
        score -= 2.2
        reasons_list.append("self_cli_skill_default")

    if score < 1.8:
        level = 0
    elif score < 3.8:
        level = 1
    elif score < 5.5:
        level = 2
    else:
        level = 3
    micro = bool(_MICRO_SELF_RE.search(q_text))
    if (fable_requested or carbon_requested or argon_requested) and level == 0 and not micro:
        level = 1  # an explicit "do it with Fable / ask Carbon" is a delegation request by definition
    if config_audit and level < 2 and not micro:
        level = 2
    if level < 2 and not micro and (
        cross_model
        or ((carbon_requested or argon_requested) and (_CROSS_REVIEW_CUE_RE.search(q_norm) or _SWARM_SCOPE_RE.search(q_text)))
    ):
        level = 2  # several model families at once, or Carbon + review / council / swarm scope
    if _subscription_swarm_order(q_norm) and level < 2:
        level = 2
        reasons_list.append("subscription_swarm")
    if swarm_slash and level < 2:
        level = 2  # v6.4-w3: the owner switched on /boost, /teamwork or (v6.8) /ultracode explicitly
        reasons_list.append("explicit_slash_" + "_".join(swarm_slash))

    return {
        "level": level,
        "score": round(score, 2),
        "reasons": reasons_list,
        "needs_audit": has_audit or config_audit,
        "only_self_cli": only_self_cli,
        "tier_a_skills": tier_a_skills,
        "all_skills": all_skill_names,
        "fable_requested": fable_requested,
        "carbon_requested": carbon_requested,
        "argon_requested": argon_requested,
        "cross_model": cross_model,
        "model_families": sorted(families),
        "config_audit": config_audit,
        "silent": False,
    }


def build_auto_delegation_hint(route_res: dict[str, Any]) -> str:
    """Emit a calibrated L0..L3 Execution & Delegation verdict based on `classify_delegation_level`."""
    cls = classify_delegation_level(route_res)
    if cls.get("silent"):
        return ""
    level = int(cls["level"])
    sc = cls["score"]
    rs = ", ".join(cls.get("reasons") or [])

    if level == 0:
        return (
            f"[⚡ РЕЖИМ ИСПОЛНЕНИЯ: LEVEL 0 — САМОСТОЯТЕЛЬНО / БЕЗ СУБАГЕНТОВ (score={sc})]\n"
            f"  • Быстрый запрос / вопрос / чтение 1–3 файлов / точечная правка / готовый CLI-скрипт ({rs or 'direct'}).\n"
            f"  • ⛔ НЕ вызывай `invoke_subagent` и `@bridge opus/astra` на этом шаге — выполни сам напрямую за 1–4 вызова инструментов!"
        )

    pools = get_subscription_pools_status()
    c_slots = (pools.get("claude_max_pool") or {}).get("slots", 2)
    a_slots = (pools.get("codex_cli_pool") or {}).get("slots", 2)
    needs_audit = bool(cls.get("needs_audit"))
    fable_req = bool(cls.get("fable_requested"))
    carbon_req = bool(cls.get("carbon_requested") or cls.get("argon_requested"))
    argon_only = bool(cls.get("argon_requested") and not cls.get("carbon_requested"))
    cross_model = bool(cls.get("cross_model"))

    if level == 1:
        if fable_req:
            return (
                f"[⚡ РЕЖИМ ИСПОЛНЕНИЯ: LEVEL 1 — 1 СУБАГЕНТ FABLE 5.2{' + GEMINI 4 CARBON' if carbon_req else ''} (score={sc}, {rs})]\n"
                f"  • Задача средней сложности, владелец явно просит Fable 5.2. Сделай быструю разведку (1–2 чтения) и передай работу 1 субагенту:\n"
                f"{_fable_subagent_line(True)}\n"
                + (f"{_carbon_subagent_line(True, argon_only)}\n" if carbon_req else "")
                + f"  • Пул Claude Max `{c_slots}/6` ($0). НЕ вызывай `silent_wait.py` — используй Reactive Wakeup."
            )
        if carbon_req:
            return (
                f"[⚡ РЕЖИМ ИСПОЛНЕНИЯ: LEVEL 1 — 1 СУБАГЕНТ {'GEMINI 4 ARGON' if argon_only else 'GEMINI 4 CARBON'} (score={sc}, {rs})]\n"
                f"  • Владелец явно просит модель Gemini 4 {'Argon' if argon_only else 'Carbon'}: сделай быструю разведку (1–2 чтения) и передай вопрос / проверку 1 субагенту:\n"
                f"{_carbon_subagent_line(True, argon_only)}\n"
                f"  • $0 (GOOGLE_API_KEY / сессия Antigravity). НЕ вызывай `silent_wait.py` — используй Reactive Wakeup."
            )
        sub_type = "codex-subagent" if (needs_audit and not any(s in HEAVY_BUILDER_SKILLS for s in cls.get("tier_a_skills", []))) else "opus-subagent"
        return (
            f"[⚡ РЕЖИМ ИСПОЛНЕНИЯ: LEVEL 1 — 1 СПЕЦИАЛИЗИРОВАННЫЙ СУБАГЕНТ (score={sc}, {rs})]\n"
            f"  • Задача средней сложности (2–3 файла / скрипт / преза / ревью). Сделай быструю разведку (1–2 чтения) и передай основную работу 1 нативному субагенту:\n"
            f"    `invoke_subagent(TypeName=\"{sub_type}\", Model=\"flash_lite\", Role=\"...\", Prompt=\"<конкретное ТЗ с путями>\")` "
            f"(пул Claude Max `{c_slots}/6`, Codex Pro `{a_slots}/2`, $0). НЕ вызывай `silent_wait.py` — используй Reactive Wakeup."
        )

    # LEVEL 2-3: Fable 5.2 swarm line is ALWAYS present (autonomous multi-wave / multi-file / full config audit);
    # first when the owner asked for Fable explicitly, otherwise as the long-run option next to opus-subagent.
    opus_line = (
        "    `invoke_subagent(TypeName=\"opus-subagent\", Model=\"flash_lite\", ...)` (`claude-opus-5-5 -e max`) — "
        "быстрые пакеты кода/дизайна без многоволнового ведения."
    )
    audit_line = (
        "    Независимый аудит/ревью результата: `invoke_subagent(TypeName=\"codex-subagent\", Model=\"flash_lite\", ...)` "
        f"(`{CODEX_AUDIT_MODEL} -e max`)."
    )
    lines = [
        f"[⚡ РЕЖИМ ИСПОЛНЕНИЯ: LEVEL {level} — ПАРАЛЛЕЛЬНЫЙ РОЙ СУБАГЕНТОВ{' FABLE 5.2' if fable_req else ''}"
        f"{' + GEMINI 4 CARBON' if carbon_req else ''} + ПРИЁМКА ASTRA (score={sc}, {rs})]",
        "  • Крупная мультифайловая задача / глубокое исследование / консилиум / полный аудит конфига. Разбей на 2–4 независимых "
        "трека без пересечения файлов (у каждого своя зона записи) и запусти параллельно:",
        ULTRACODE_L23_LINE,
    ]
    if fable_req:
        lines += [_fable_subagent_line(True)]
    else:
        lines += [opus_line, _fable_subagent_line(False)]
    # v6.4-w2: Gemini 4 Carbon — explicitly ordered, or a cross-model / audit run where another model family's view counts
    if carbon_req:
        lines.append(_carbon_subagent_line(True, argon_only))
    elif cross_model or needs_audit:
        lines.append(_carbon_subagent_line(False))
    lines.append(audit_line)
    lines.append(f"  • Пул Claude Max `{c_slots}/6`, Codex Pro `{a_slots}/2` ($0). НЕ вызывай `silent_wait.py`!")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# v6.4-w3: Antigravity 2.0 workflow modes (/goal /boost /teamwork /grill-me /plan /schedule)
# Natural-language cues are read ONLY in the owner's own words, never in a forwarded / pasted post (its "не позволяйте
# агенту останавливаться раньше времени" is the topic, not an order). `grill_me` and `plan` are conservative: an ordinary
# just-do-it task (code, a skill, a deck, a bug fix, an audit) never switches them on.
# ---------------------------------------------------------------------------
WORKFLOW_MODE_NAMES = ("goal", "boost", "teamwork", "grill_me", "plan", "schedule", "ultracode")
_WF_GOAL_RE = re.compile(
    r"(?<![а-яё])доведи\s+(?:[а-яёa-z0-9_.-]+\s+){0,3}?до\s+"
    r"(?:конца|зел[её]н\w*|победного|идеала|полного\s+исправления|100%|рабочего\s+состояния)"
    r"|(?<![а-яё])(?:пока|до\s+тех\s+пор\s+пока)\s+[^\n.!?]{0,80}?(?:тест\w*|сборк\w*|билд\w*|линтер\w*|проверк\w*|вс[её])"
    r"\s+не\s+(?:позелене\w*|пройд\w*|заработа\w*|исправ\w*|почин\w*|будут\s+зел[её]н\w*)"
    r"|(?<![а-яё])не\s+останавливайся\s*,?\s*(?:пока|до(?![а-яё])|раньше)"
    r"|автономно\s+в\s+несколько\s+волн|гоняй\s+волны\s+по\s+таймерам|работай\s+автономно[^\n.!?]{0,60}?до\s+полного"
    # Antigravity's native /goal prompt (the same phrases the Stop-hook goal gate recognizes)
    r"|until\s+the\s+(?:specified\s+)?goal\s+is\s+(?:completely\s+finished|fully\s+achieved)",
    re.I,
)
_WF_BOOST_RE = re.compile(
    r"(?P<stress>(?<![а-яё])стресс[\s-]?тест\w*)|(?<![а-яё])найди\s+слепые\s+зоны|(?<![а-яё])разбери\s+со\s+всех\s+сторон"
    r"|максимально\s+глубоко\s+и\s+критично|несколько\s+независимых\s+(?:перспектив|точек\s+зрения|мнений)"
    r"|кросс-?модельн\w*\s+(?:консилиум|разбор|аудит|ревью)",
    re.I,
)
# "стресс-тест сервера / API под нагрузкой" is load testing, not a multi-perspective review
_WF_LOAD_TEST_RE = re.compile(
    r"(?<![а-яёa-z])(?:нагрузк\w*|нагрузочн\w*|rps|qps|locust|jmeter|k6|ddos|сервер\w*|эндпоинт\w*|бэкенд\w*|api|апи)(?![а-яёa-z])",
    re.I,
)
_WF_THIRD_PARTY = r"(?:клиент|кандидат|пользовател|юзер|респондент|эксперт|гост|спикер|участник|сотрудник|команд|подрядчик|заказчик)\w*"
_WF_GRILL_RE = re.compile(
    r"(?<![а-яё])проинтервьюируй\s+меня|(?<![а-яё])расспроси\s+меня"
    r"|(?<![а-яё])позадавай\s+(?:мне\s+)?вопрос(?:ы|ов|ами)?(?![а-яё])(?!\s+" + _WF_THIRD_PARTY + r")"
    r"|(?<![а-яё])проведи\s+(?:со\s+мной\s+)?интервью(?![а-яё])(?!\s+(?:с|со)\s+(?!мной)[а-яёa-z])"
    r"|(?<![а-яё])задай\s+(?:мне\s+)?уточняющие\s+вопрос(?:ы|ов)?(?![а-яё])(?!\s+" + _WF_THIRD_PARTY + r")",
    re.I,
)
_WF_GREENFIELD_RE = re.compile(
    r"хочу\s+придумать\s+продукт\s+с\s+нуля|давай\s+спроектируем\s+с\s+нуля"
    r"|помоги\s+сформулировать\s+концепцию\s+(?:с\s+нуля|нового\s+продукта)|ещ[её]\s+не\s+решил\s+какой\s+продукт",
    re.I,
)
_WF_NO_QUESTIONS_RE = re.compile(
    r"(?<![а-яё])(?:не\s+спрашивай|делай\s+сразу|без\s+вопросов|не\s+задавай\s+(?:мне\s+)?(?:лишних\s+)?вопрос\w*)", re.I
)
_WF_PLAN_FIRST_POS_RE = re.compile(
    r"(?<![а-яё])сначала\s+(?:составь|покажи|напиши|согласуй)\s+(?:мне\s+)?план(?![а-яё])"
    r"|(?<![а-яё])покажи\s+(?:мне\s+)?план(?![а-яё])\s+до\s+(?:правок|кода|выполнения|реализации)"
    r"|(?<![а-яё])покажи\s+(?:мне\s+)?план(?![а-яё])\s+и\s+жди",
    re.I,
)
_WF_PLAN_APPROVAL_RAW_RE = re.compile(
    r"(?<![а-яё])без\s+моего\s+(?:ок|окея|подтверждения|аппрува|одобрения)\s+не\s+(?:правь|меняй|трогай|деплой)",
    re.I,
)
# `прод\w*` would also catch "продукт" / "продажи": only the production nouns count
_WF_PROD = r"(?:прод(?:а|е|у|ом)?(?![а-яёa-z])|продакшн\w*|продакшен\w*|production|prod(?![a-z]))"
_WF_PROD_RISK_RE = re.compile(
    r"(?<![а-яё])миграци\w*\s+(?:" + _WF_PROD + r"|боев\w+\s+баз\w*|(?:бд|баз\w*)\s+на\s+проде)"
    r"|(?<![а-яё])удал\w*\s+(?:на\s+" + _WF_PROD + r"|(?:[а-яёa-z]+\s+)?таблиц\w*\s+(?:[\w.`'\"-]+\s+){0,2}?(?:в|на|из)\s+"
    + _WF_PROD + r"|контейнер\w*\s+(?:[\w.-]+\s+){0,2}?на\s+сервере)"
    r"|(?<![а-яё])депло\w*\s+(?:в|на)\s+" + _WF_PROD + r"\s+с\s+даунтайм\w*"
    r"|\bdrop\s+table\b[^\n]*prod",
    re.I,
)
_WF_RECUR_HARD_RE = re.compile(r"24/7|по\s+расписанию|(?<![а-яё])(?:поставь|настрой|добавь)\s+крон(?![а-яё])|\bcron\b", re.I)
_WF_RECUR_SOFT_RE = re.compile(
    r"(?<![а-яё])кажд(?:ое|ый|ую|ые)\s+(?:утро|день|вечер|ночь|час|минуту|понедельник|вторник|среду|четверг|пятницу|"
    r"субботу|воскресенье|неделю|месяц|\d+\s*(?:мин|час|сек))"
    r"|(?<![а-яё])(?:ежедневн|еженедельн|ежечасн)\w*"
    r"|(?<![а-яё])раз\s+в\s+(?:день|час|сутки|неделю|месяц|\d+\s*(?:мин|час))",
    re.I,
)
# "каждый день" alone is often narrative ("пользователи каждый день жалуются на баг"): a recurring cue counts only in a
# clause that also names the recurring job (send / run / check / publish ... or a digest / report / backup)
_WF_RECUR_TASK_RE = re.compile(
    r"(?<![а-яё])(?:присыла\w*|пришли|отправля\w*|отправь|шли|слать|скидыва\w*|скинь|запуска\w*|запусти|проверя\w*|"
    r"проверь|собира\w*|собери|публику\w*|опубликуй|выкладыва\w*|выложи|постить|пости|напомина\w*|напомни|гоняй|гонять|"
    r"прогоняй|прогони|мониторь|мониторить|отслежива\w*|сканиру\w*|парси\w*|обновля\w*|обнови|делай|сделай|пиши|"
    r"напиши|готовь|подготовь|генериру\w*|сгенерируй|бэкап\w*|бекап\w*|сохраняй|синхронизир\w*|выгружа\w*|выгрузи|"
    r"чисти|почисти|дайджест\w*|сводк\w*|отч[её]т\w*|рассылк\w*|напоминани\w*|уведомлени\w*|автоматическ\w*|"
    r"автоматизир\w*|по\s+таймеру|по\s+крону)(?![а-яё])"
    r"|(?<![а-яё\d])в\s+\d{1,2}[:.]\d{2}",
    re.I,
)
_WF_TIMER_RE = re.compile(
    r"(?<![а-яё])таймер\w*\s+(?:через|на)\s+\d+\s*(?:сек|мин|час)"
    r"|(?<![а-яё])(?:напомни|разбуди|проверь)\s+через\s+\d+\s*(?:сек|мин|час)"
    r"|(?<![а-яё])через\s+\d+\s*(?:сек|мин|час)\w*\s+(?:проверь|напомни|разбуди|посмотри|глянь)",
    re.I,
)
_WF_CLAUSE_SPLIT_RE = re.compile(r"[,;!?\n]+|\.(?=\s|$)")
_WF_NEG_BEFORE_RE = re.compile(r"(?<![а-яё])не\s*$", re.I)
# A slash command DESCRIBED with an example ("Пишешь /goal доведи проект X до зелёных тестов — оболочка ...", from the
# owner's own pasted comparison table) is not an order: drop the example before reading natural-language cues.
_WF_SLASH_EXAMPLE_RE = re.compile(
    r"(?<![а-яё])(?:пишешь|напишешь|написать|вводишь|введ[её]шь|набираешь|набер[её]шь|например|типа|пример\w*|скажем)"
    r"\s*[:,—–-]?\s*/(?:goal|boost|teamwork|grill[-_]me|plan|schedule|ultracode|uc)(?=\s|$)[^\n.!?—–]*",
    re.I,
)


def _wf_prod_risk_order(text: str) -> bool:
    """A high-risk prod / DB operation ORDERED by the owner: not negated ("не удаляй на проде") and not asked about
    ("удалить таблицу в проде?", "миграция боевой базы, какие риски?")."""
    for m in _WF_PROD_RISK_RE.finditer(text or ""):
        if _WF_NEG_BEFORE_RE.search(text[max(0, m.start() - 8) : m.start()]):
            continue
        term = re.search(r"[.!?\n]", text[m.end() :])  # the sentence holding the cue ends with "?" -> a question
        if term and term.group(0) == "?":
            continue
        return True
    return False


def classify_workflow_modes(route_res: dict[str, Any], deleg_cls: dict[str, Any] | None = None) -> dict[str, Any]:
    """v6.4-w3 Antigravity workflow modes for one routed turn.

    Explicit leading slash switches (`explicit_slash_modes` from Stage 0) always win; natural-language cues come from
    the owner's words only. `teamwork` is also implied by delegation level >= 2. Returns the shared
    `turn_telemetry.workflow_modes` schema: `modes`, `explicit_slash`, `is_goal` .. `is_schedule`, `schedule_target`
    ("remote_24x7" | "agy_local" | ""), plus `cues` (why each mode fired) and `delegation_level`.
    v6.8: `is_ultracode` — explicit `/ultracode` / `/uc`, or ANY level >= 2 turn (which already covers `/boost` and
    `/teamwork`): the UltraCode adaptive spawn orchestrator and its live graph switch on without the word «ультракод».
    """
    deleg_cls = deleg_cls or classify_delegation_level(route_res)
    explicit_slash = [str(m) for m in (route_res.get("explicit_slash_modes") or []) if str(m) in WORKFLOW_MODE_NAMES]
    level = int(deleg_cls.get("level", 0) or 0)
    out: dict[str, Any] = {
        "modes": [],
        "explicit_slash": explicit_slash,
        "is_goal": False,
        "is_boost": False,
        "is_teamwork": False,
        "is_grill_me": False,
        "is_plan": False,
        "is_schedule": False,
        "is_ultracode": False,
        "schedule_target": "",
        "cues": [],
        "delegation_level": level,
    }
    if str(route_res.get("reason") or "") == "conversational_or_continuation_turn" and not explicit_slash:
        return out
    if "owner_intent_text" in route_res or "positive_intent_text" in route_res:
        # a Stage-0 route: an owner text that is empty because every clause was negated ("не надо каждое утро
        # присылать дайджест") must not fall back to the raw `intent_text`, where the negated clause is still present
        owner_q = str(route_res.get("owner_intent_text") or route_res.get("positive_intent_text") or "").strip()
    else:
        owner_q = str(route_res.get("intent_text") or "").strip()
    owner_raw = str(route_res.get("owner_raw_text") or "").strip() or owner_q
    topic_digest = str(route_res.get("topic_digest") or "").strip()
    if topic_digest:  # a forwarded post never speaks for the owner, not even through a fallback that appended its digest
        owner_q = _ws(owner_q.replace(topic_digest, " "))
        owner_raw = _ws(owner_raw.replace(topic_digest, " "))
    owner_q = _WF_SLASH_EXAMPLE_RE.sub(" ", owner_q)
    owner_raw = _WF_SLASH_EXAMPLE_RE.sub(" ", owner_raw)
    cues: list[str] = out["cues"]
    no_questions = bool(_WF_NO_QUESTIONS_RE.search(owner_raw))

    is_goal = "goal" in explicit_slash or bool(_WF_GOAL_RE.search(owner_q))
    if is_goal:
        cues.append("goal:slash" if "goal" in explicit_slash else "goal:marathon_cue")

    is_boost = "boost" in explicit_slash
    if is_boost:
        cues.append("boost:slash")
    else:
        for m in _WF_BOOST_RE.finditer(owner_q):
            if m.group("stress") and _WF_LOAD_TEST_RE.search(owner_q):
                continue
            is_boost = True
            cues.append("boost:deep_review_cue")
            break

    is_teamwork = "teamwork" in explicit_slash or level >= 2
    if is_teamwork:
        cues.append("teamwork:slash" if "teamwork" in explicit_slash else f"teamwork:level{level}")

    is_grill_me = "grill_me" in explicit_slash
    if is_grill_me:
        cues.append("grill_me:slash")
    elif not is_goal and not no_questions:
        if _WF_GRILL_RE.search(owner_q):
            is_grill_me = True
            cues.append("grill_me:interview_request")
        elif (
            _WF_GREENFIELD_RE.search(owner_q)
            and not route_res.get("file_exts")
            and not route_res.get("choices")
            and not ({"urls", "file_paths"} & set(route_res.get("payload_kinds") or []))
        ):
            is_grill_me = True
            cues.append("grill_me:greenfield_ideation")

    is_plan = "plan" in explicit_slash
    if is_plan:
        cues.append("plan:slash")
    elif _WF_PLAN_FIRST_POS_RE.search(owner_q) or _WF_PLAN_APPROVAL_RAW_RE.search(owner_raw):
        is_plan = True
        cues.append("plan:plan_first_directive")
    elif not no_questions and _wf_prod_risk_order(owner_q):
        is_plan = True
        cues.append("plan:high_risk_prod")

    slash_schedule = "schedule" in explicit_slash
    recurring = bool(
        _WF_RECUR_HARD_RE.search(owner_q)
        or any(
            _WF_RECUR_SOFT_RE.search(cl) and _WF_RECUR_TASK_RE.search(cl) for cl in _WF_CLAUSE_SPLIT_RE.split(owner_q)
        )
        or (slash_schedule and _WF_RECUR_SOFT_RE.search(owner_q))
    )
    timer = bool(_WF_TIMER_RE.search(owner_q))
    is_schedule = slash_schedule or recurring or timer
    if is_schedule:
        out["schedule_target"] = "remote_24x7" if recurring else "agy_local"
        cues.append(
            ("schedule:slash+" if slash_schedule else "schedule:")
            + ("recurring" if recurring else ("session_timer" if timer else "session"))
        )

    # v6.8: the UltraCode spawn orchestrator rides on every swarm-sized turn (L2/L3, which /boost and /teamwork force)
    # and on an explicit /ultracode or /uc
    is_ultracode = "ultracode" in explicit_slash or level >= 2
    if is_ultracode:
        cues.append("ultracode:slash" if "ultracode" in explicit_slash else f"ultracode:level{level}")

    flags = {
        "goal": is_goal,
        "boost": is_boost,
        "teamwork": is_teamwork,
        "grill_me": is_grill_me,
        "plan": is_plan,
        "schedule": is_schedule,
        "ultracode": is_ultracode,
    }
    out["modes"] = [name for name in WORKFLOW_MODE_NAMES if flags[name]]
    for name, on in flags.items():
        out[f"is_{name}"] = on
    return out


_WF_HINT_LINES = {
    "goal": (
        "  • **GOAL MODE (/goal)**: работай автономно волнами до 100% зелёных тестов/сборки (внешний оракул обязателен). "
        "PreToolUse и Stop-хук контролируют доведение до результата; НЕ останавливайся с незакрытыми шагами ☐."
    ),
    "boost": (
        "  • **HYBRID BOOST / TEAMWORK ($0 Credit Shield)**: PreToolUse-хук автоматически переводит обёртки на "
        "Model=\"flash_lite\" и перехватывает запрещённый TypeName=\"self\" → рой Fable 5.2 Ultra (fable-subagent) + "
        f"независимый критик {CODEX_AUDIT_MODEL} Ultra (codex-subagent) за $0, оркестратор на хосте — Gemini 4 Carbon."
    ),
    "grill_me": (
        "  • **GRILL-ME MODE (/grill-me)**: задача на стадии сырой задумки / запроса на интервью — задай 2–4 сфокусированных "
        "структурных вопроса через ask_question (с (Recommended) первым вариантом), чтобы выбить слепые зоны до написания кода."
    ),
    "plan": (
        "  • **PLAN MODE (/plan · Gate Active)**: PreToolUse блокирует мутации кода/прода до записи плана. Сначала запиши "
        "подробный план в артефакт brain/<conv_id>/<slug>_plan.md (с RequestFeedback=true) и дождись согласования."
    ),
    "schedule_remote": (
        "  • **SCHEDULE MODE (24/7 → server, НЕ локальный ПК)**: регулярная задача должна крутиться 24/7 независимо "
        "от сна ПК — настраивай cron/systemd на ssh <host> (локальный /schedule Antigravity работает только пока "
        "открыт ПК)."
    ),
    "schedule_local": (
        "  • **SCHEDULE MODE (Session Timer)**: используй нативный инструмент schedule(DurationSeconds=..., "
        "TimerCondition=\"any\", Prompt=\"...\") (НЕ используй sleep / silent_wait.py в run_command)."
    ),
    "ultracode": (
        "  • **ULTRACODE v6.8 (/ultracode · /uc)**: владелец явно включил адаптивный спавн-оркестратор — исполняй весь план "
        "ОДНИМ DAG (`@bridge ultracode start --spec ...`), а не россыпью отдельных субагентов; координируй через "
        "`wait-event` → `replan`/`release`/`cancel`, MCP-узлы (`mcp_servers`) только с `mode=workspace-write`."
    ),
}


def build_workflow_mode_hint(route_res: dict[str, Any], wf_modes: dict[str, Any] | None = None) -> str:
    """`[🧭 WORKFLOW MODE: ...]` section (header at column 0, bullets indented by 2 spaces, so transcript_forensics'
    `SECTION_START_RE` splits it cleanly). Empty unless goal / boost / grill_me / plan / schedule or an EXPLICIT /teamwork
    is active: an implicit teamwork is already the `[⚡ РЕЖИМ ИСПОЛНЕНИЯ: LEVEL 2/3]` section. v6.8: the same holds for
    ultracode — an implicit (L2/L3) one is the `ULTRACODE_L23_LINE` of that section, only `/ultracode` / `/uc` adds a line."""
    wf = wf_modes if isinstance(wf_modes, dict) else route_res.get("workflow_modes")
    if not isinstance(wf, dict):
        wf = classify_workflow_modes(route_res)
    explicit = [str(m) for m in (wf.get("explicit_slash") or route_res.get("explicit_slash_modes") or [])]
    team_explicit = "teamwork" in explicit
    ultra_explicit = "ultracode" in explicit
    names: list[str] = []
    bullets: list[str] = []
    if wf.get("is_goal"):
        names.append("GOAL")
        bullets.append(_WF_HINT_LINES["goal"])
    if wf.get("is_boost") or team_explicit:
        names.extend(n for n, on in (("BOOST", wf.get("is_boost")), ("TEAMWORK", team_explicit)) if on)
        bullets.append(_WF_HINT_LINES["boost"])
    if wf.get("is_grill_me"):
        names.append("GRILL-ME")
        bullets.append(_WF_HINT_LINES["grill_me"])
    if wf.get("is_plan"):
        names.append("PLAN")
        bullets.append(_WF_HINT_LINES["plan"])
    if wf.get("is_schedule"):
        remote = wf.get("schedule_target") == "remote_24x7"
        names.append("SCHEDULE → REMOTE 24/7" if remote else "SCHEDULE → SESSION TIMER")
        bullets.append(_WF_HINT_LINES["schedule_remote" if remote else "schedule_local"])
    if ultra_explicit:
        names.append("ULTRACODE")
        bullets.append(_WF_HINT_LINES["ultracode"])
    if not bullets:
        return ""
    src = []
    if explicit:
        src.append("явно: " + " ".join("/" + m.replace("_", "-") for m in explicit))
    auto = [
        m
        for m in wf.get("modes") or []
        if m not in explicit
        and not (m == "teamwork" and not team_explicit)
        and not (m == "ultracode" and not ultra_explicit)
    ]
    if auto:
        src.append("по словам владельца: " + ", ".join(m.replace("_", "-") for m in auto))
    return "\n".join([f"[🧭 WORKFLOW MODE: {' + '.join(names)} ({'; '.join(src)})]"] + bullets)


def _detect_host_client(explicit_client: str = "") -> str:
    """Detect whether the caller is Claude Code (`skill-router-hook.py`) vs Antigravity."""
    c = (explicit_client or "").strip().lower()
    if c in ("claude", "agy"):
        return c
    if os.environ.get("CLAUDECODE") == "1" or os.environ.get("CLAUDE_PROJECT_DIR"):
        return "claude"
    argv_low = " ".join(getattr(sys, "argv", [])).lower()
    if "skill-router-hook" in argv_low or "\\.claude\\hooks\\" in argv_low or "/.claude/hooks/" in argv_low:
        return "claude"
    return "agy"


_AGY_INVOKE_SUB_RE = re.compile(
    r'invoke_subagent\(\s*TypeName="([^"]+)"(?:,\s*Model="[^"]+")?(?:,\s*[^)]*)?\)',
)


def _adapt_hint_for_claude(text: str) -> str:
    """Translate Antigravity-only tool/path syntax into Claude Code native Agent / Read / @bridge syntax."""
    if not text:
        return text

    def _sub_invoke(m: re.Match) -> str:
        tname = m.group(1)
        if tname == "fable-subagent":
            return 'Agent(subagent_type="general-purpose", prompt="...") или `@bridge fable "..."`'
        if tname == "codex-subagent":
            return f'`@bridge astra "..."` ({CODEX_AUDIT_MODEL} -e max)'
        if tname == "opus-subagent":
            return 'Agent(subagent_type="general-purpose", prompt="...") или `@bridge opus "..."`'
        return f'Agent(subagent_type="{tname}", prompt="...")'

    out = _AGY_INVOKE_SUB_RE.sub(_sub_invoke, text)
    out = out.replace("`invoke_subagent`", "`Agent`")
    out = out.replace("invoke_subagent", "Agent")
    out = re.sub(r'read_file\(Path="([^"]+)"\)', r'Read(file_path="\1")', out)
    out = out.replace("через `read_file`", "через `Read`")

    def _rewrite_agy_skill_path(m: re.Match) -> str:
        sname = m.group(1)
        doc_name = m.group(2)
        claude_cand = CLAUDE_SKILLS_DIR / sname / "SKILL.md"
        if claude_cand.is_file():
            return claude_cand.as_posix()
        return (AGY_SKILLS_DIR / sname / doc_name).as_posix()

    out = re.sub(
        re.escape(AGY_SKILLS_DIR.as_posix()) + r"/([a-zA-Z0-9_-]+)/(SKILL\.md|GUIDE\.md)",
        _rewrite_agy_skill_path,
        out,
    )
    return out


# v6.6-r2 calm router banner (audit §4.2 "false-alarm fatigue"): no siren emoji, no capitals. Parser contract kept:
# `transcript_forensics.ROUTER_HEAD_RE` / the slicer's `ROUTER_VER_RE` take `[(🚨 )?AUTO-ROUTER v.. (meta): title]`,
# items are matched by the `[Tier-A` / `[Tier-B` prefix only, `fast_compaction` looks for the `AUTO-ROUTER` token.
ROUTER_SKILLS_TITLE = "навыки под запрос"
ROUTER_TIER_A_TAG = "Tier-A · прочитай до начала работы"
ROUTER_TIER_B_TAG = "Tier-B · по необходимости"
ROUTER_DOMAIN_HEADER = "[🛡️ Инварианты задачи (v6.6)]"
_MEM_RULE_LINE_RE = re.compile(r"·\s*(?:feedback|user|instinct)\]|\[TOP_INSTINCTS", re.I)
_MEM_TRAJ_LINE_RE = re.compile(r"\[Trajectory|·\s*trajectory\]", re.I)
MEM_SECTION_RULES = "Правила владельца — применять:"
MEM_SECTION_REFERENCE = "Справочно (проверь дату):"
MEM_SECTION_RULED_OUT = "Исключённые гипотезы:"


def _format_memory_block(mem_lines: list[str], notes_total: int) -> list[str]:
    """v6.6 calm memory banner (audit §4.2 "false-alarm fatigue"): one quiet header and three plain sections, so a
    recalled project note is no longer presented as a mandatory owner invariant."""
    head = f"[📌 AUTO-MEMORY v5.4 · память: {notes_total} заметок, граф, чаты]"
    section_titles = (MEM_SECTION_RULES, MEM_SECTION_REFERENCE, MEM_SECTION_RULED_OUT)
    if any(str(ln).strip() in section_titles for ln in mem_lines):
        return [head, *mem_lines]  # the recall layer already grouped its lines
    rules = [ln for ln in mem_lines if _MEM_RULE_LINE_RE.search(ln)]
    ruled_out = [ln for ln in mem_lines if ln not in rules and _MEM_TRAJ_LINE_RE.search(ln)]
    reference = [ln for ln in mem_lines if ln not in rules and ln not in ruled_out]
    out = [head]
    for title, block in ((MEM_SECTION_RULES, rules), (MEM_SECTION_REFERENCE, reference), (MEM_SECTION_RULED_OUT, ruled_out)):
        if block:
            out.append(f"  {title}")
            out.extend(block)
    return out


def format_ephemeral_hint(
    route_res: dict[str, Any],
    mem_lines: list[str],
    *,
    client: str = "agy",
    domain_rules: list[str] | None = None,
) -> str:
    sections: list[str] = []
    # v6.4: multi-intent / forwarded-topic requests may surface a 4th skill (one per intent)
    multi_intent = len(route_res.get("clauses") or []) >= 2 or bool(route_res.get("topic_ref"))
    max_show = 4 if multi_intent else MAX_FINAL_SKILLS
    choices = (route_res.get("choices", []) if route_res.get("needs_skill") else [])[:max_show]
    routing_rows = route_res.get("routing_rows", []) if route_res.get("needs_skill") else []
    fresh = [c for c in choices if not c.get("already_read")]
    seen_names = list(
        dict.fromkeys(
            [str(c["name"]) for c in choices if c.get("already_read")]
            + [str(x) for x in (route_res.get("excluded_matched") or []) if x]
        )
    )

    if client == "claude" and domain_rules:
        dom_sec = [ROUTER_DOMAIN_HEADER] + [f"  • {r}" for r in domain_rules[:3]]
        sections.append("\n".join(dom_sec))

    deleg_cls = classify_delegation_level(route_res)
    deleg_level = int(deleg_cls.get("level", 0))
    deleg_hint = build_auto_delegation_hint(route_res)
    if deleg_hint:
        sections.append(deleg_hint)
    # v6.4-w3: workflow modes right after the execution level and BEFORE the `[🚨 AUTO-ROUTER ...]` skills block
    wf_hint = build_workflow_mode_hint(route_res, classify_workflow_modes(route_res, deleg_cls))
    if wf_hint and client != "claude":
        sections.append(wf_hint)

    if fresh:
        noul_p = route_res.get("noul_prob", 0.0)
        engine_tag = "ONNX+IDF+Rules" if route_res.get("onnx_used") else "IDF+Rules"
        s2_tag = route_res.get("stage2_status", "skipped")
        if route_res.get("stage3_used"):
            s2_tag += f"+{route_res.get('stage3_route') or 'gemini'}"
        tier_a_fresh = [c for c in fresh if c.get("routing_tier", "A") == "A"]
        tier_b_fresh = [c for c in fresh if c.get("routing_tier", "A") != "A"]
        sec = [
            f"[AUTO-ROUTER v{ROUTER_VERSION} ({engine_tag} → Stage2:{s2_tag}, noul={noul_p:.2f}): {ROUTER_SKILLS_TITLE}]",
        ]
        for idx_c, c in enumerate(tier_a_fresh, 1):
            sname = c["name"]
            rec = c.get("recommended_model") or resolve_recommended_model(sname, c.get("desc", ""))
            model_line = ""
            # Only print heavy subscription model dispatch if delegation level >= 1 and skill is not a simple L0 CLI lookup
            if deleg_level >= 1 and sname not in SELF_CLI_SKILLS and rec and rec.get("primary_model"):
                model_line = (
                    f"\n     🎯 Рекомендуемая модель [{rec.get('status_badge', '✓ ДОСТУПНА')}]: "
                    f"**`{rec['primary_model']}`** (`{rec.get('dispatch', '')}`)"
                )
            sec.append(
                f"  {idx_c}. [{ROUTER_TIER_A_TAG}] **`{sname}`** (prob={c['prob']:.2f}, score={c['score']}) "
                f"-> `read_file(Path=\"{c['path']}\")`\n"
                f"     {c['hint']}{model_line}"
            )
        for c in tier_b_fresh:
            sec.append(
                f"  • [{ROUTER_TIER_B_TAG}] **`{c['name']}`** (prob={c['prob']:.2f}) — `{c['path']}`: {c.get('desc', '')[:130]}"
                " (`SKILL.md` впрок не читай — только если пригодится)"
            )
        if routing_rows and tier_a_fresh:
            sec.append("  Табличный канон роутинга:")
            for r in routing_rows:
                sec.append(f"    {r}")
        sections.append("\n".join(sec))

    if seen_names:
        sections.append(
            "[AUTO-ROUTER v" + ROUTER_VERSION + "] Уже открыты в этой сессии (повторно читать не нужно): "
            + ", ".join(f"`{nm}`" for nm in seen_names)
        )

    neg_sk = route_res.get("negated_skills") or []
    if neg_sk and route_res.get("negated"):
        sections.append(
            "[AUTO-ROUTER v" + ROUTER_VERSION + "] 🚫 Пользователь явно исключил: «"
            + "», «".join(str(x)[:60] for x in route_res.get("negated", [])[:3])
            + "» → НЕ запускай: " + ", ".join(f"`{x}`" for x in neg_sk[:4])
        )

    strong_open = [str(x) for x in (route_res.get("excluded_strong_det") or []) if x]
    if strong_open:
        # v6.6 (E3): the owner's words point at a skill that is already open -> say so instead of promoting neighbours
        sections.append(
            "[AUTO-ROUTER v" + ROUTER_VERSION + "] Запрос относится к уже открытому навыку: "
            + ", ".join(f"`{nm}`" for nm in strong_open[:3])
            + ". Соседние навыки без собственной опоры в словах владельца не предлагаются; после CHECKPOINT перечитай его."
        )

    if mem_lines:
        notes_total = len(_ONNX.notes_files) or 2420
        sections.append("\n".join(_format_memory_block(mem_lines, notes_total)))

    joined = "\n\n".join(sections)
    return _adapt_hint_for_claude(joined) if client == "claude" else joined


# ---------------------------------------------------------------------------
# Persistent Warm Local Micro-Daemon (`127.0.0.1:8215`)
# ---------------------------------------------------------------------------

_INDEX_REBUILD_STATE: dict[str, Any] = {"running": False, "last_ok": 0.0, "last_error": ""}
_INDEX_REBUILD_LOCK = __import__("threading").Lock()


def _start_index_rebuild_async() -> bool:
    """Rebuild the skill index + ONNX prototypes off the request path and swap them in atomically."""
    with _INDEX_REBUILD_LOCK:
        if _INDEX_REBUILD_STATE.get("running"):
            return False
        _INDEX_REBUILD_STATE["running"] = True

    def _job() -> None:
        try:
            new_idx = build_or_load_index(force_rebuild=True, build_vectors=True)
            if new_idx.get("skills"):
                _ONNX.reload_matrices(skills=new_idx.get("skills"))
                _RouterHandler.index_cache = new_idx
                _INDEX_REBUILD_STATE["last_ok"] = time.time()
        except Exception as exc:
            _INDEX_REBUILD_STATE["last_error"] = str(exc)[:200]
        finally:
            _INDEX_REBUILD_STATE["running"] = False

    __import__("threading").Thread(target=_job, daemon=True, name="index-rebuild").start()
    return True


class _RouterHandler(BaseHTTPRequestHandler):
    index_cache: dict[str, Any] = {}
    # v6.4-w2: a client that connects and goes quiet (a hook killed between connect and send, a port probe that never
    # closes) used to pin a handler thread + socket forever; StreamRequestHandler applies this to the connection.
    timeout = 20.0

    def log_message(self, format: str, *args: Any) -> None:
        return  # Quiet

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path.startswith("/health"):
            rv6 = _get_router_v6()
            idx_skills = [str(s.get("name", "")) for s in (self.index_cache.get("skills") or []) if isinstance(s, dict) and s.get("name")]
            rv6_names = set(rv6.skill_names) if rv6 is not None else set()
            v6_missing = sorted(s for s in idx_skills if s not in rv6_names) if rv6_names else []
            cur_cat_sig = _compute_catalog_sig()
            idx_sig = str(self.index_cache.get("sig", ""))
            self._send_json(
                200,
                {
                    "ok": True,
                    "version": ROUTER_VERSION,
                    "catalog_sig": cur_cat_sig,
                    "index_sig": idx_sig,
                    "sig_in_sync": cur_cat_sig == idx_sig,
                    "stage2_frida_url": FRIDA_URL,
                    "stage2_frida_down_until": _FRIDA_STATE.get("down_until", 0.0),
                    "stage2_frida_reachable": _frida_port_open(),
                    "stage2_autoheal": {
                        "enabled": os.environ.get("AGY_FRIDA_AUTOSTART", "1") != "0",
                        "cooldown_s": FRIDA_SPAWN_COOLDOWN_S,
                        "last_spawn_attempt": _FRIDA_STATE.get("last_spawn_attempt", 0.0),
                        "spawn_count": int(_FRIDA_STATE.get("spawn_count", 0.0)),
                        "last_spawn": (_FRIDA_AUTOHEAL_LOG[-1] if _FRIDA_AUTOHEAL_LOG else None),
                    },
                    "index_rebuild_in_progress": bool(_INDEX_REBUILD_STATE.get("running")),
                    "max_final_skills": MAX_FINAL_SKILLS,
                    "onnx_ready": _ONNX.ready,
                    "v6_ready": rv6 is not None,
                    "v6_bundle": _RV6_CACHE.get("version", ""),
                    "v6_bundle_dir": _RV6_CACHE.get("bundle_dir", ""),
                    "v6_coverage": {
                        "trained_classes": len(rv6_names),
                        "catalog_skills": len(idx_skills),
                        "missing_in_v6": v6_missing,
                        "oob_parity_active": True,
                    },
                    "skills": len(idx_skills),
                    "proto_vecs": int(_ONNX.proto_vecs.shape[0]) if _ONNX.proto_vecs is not None else 0,
                    "learned_protos": _ONNX.learned_proto_count,
                    "notes_vecs": int(_ONNX.notes_vecs.shape[0]) if _ONNX.notes_vecs is not None else 0,
                    "notes_inv_stems": len(_ONNX.notes_inv),
                    "unified_graph": UNIFIED_GRAPH_DB.is_file(),
                    "agy_chats_fts5": AGY_CHATS_DB.is_file(),
                    "last_error": _ONNX.last_error,
                },
            )
            return
        self._send_json(404, {"ok": False, "error": "not_found"})

    def do_POST(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8", errors="replace") if length > 0 else "{}"
            req = json.loads(raw)
        except Exception as e:
            self._send_json(400, {"ok": False, "error": str(e)})
            return

        query = str(req.get("query", "")).strip()
        try:
            top_k = int(req.get("top_k", MAX_FINAL_SKILLS))
        except (TypeError, ValueError):
            top_k = MAX_FINAL_SKILLS
        use_jev = bool(req.get("use_jev", False))
        excl_raw = req.get("exclude_skills")
        exclude_skills = [str(x) for x in excl_raw][:80] if isinstance(excl_raw, list) else None
        conv_id = str(req.get("conv_id", ""))[:80]
        req_client = _detect_host_client(str(req.get("client", "")))

        if self.path.startswith("/route_and_recall"):
            t0 = time.perf_counter()
            # v7.6: catalog-sig polling moved to 60s background daemon thread (`_catalog_sig_watcher`) — never walk 403 dirs on the hot path!
            st0 = extract_stage0_intent(query)
            decision_row: dict[str, Any] = {}
            route_res = decide_skills(
                query,
                st0=st0,
                decision_row=decision_row,
                src=str(req.get("src") or "")[:80],
                top_k=top_k,
                use_onnx=True,
                use_jev=use_jev,
                index_data=self.index_cache,
                exclude_skills=exclude_skills,
                conv_id=conv_id,
            )
            mem_q = route_res.get("positive_intent_text") or route_res.get("intent_text") or query
            oos_reasons = {
                "conversational_or_continuation_turn",
                "empty_intent_after_sanitize",
                "plan_status_question",
                "textbook_cs_or_math",
                "textbook_cs_or_generic_coding",
                "local_code_micro_edit",
                "agent_meta_instruction",
                "agent_meta_question",
                "negated_action_info_question",
                "workflow_slash_only",
            }
            mem_lines = recall_memory_hybrid(mem_q, max_items=7, conv_id=str(conv_id or ""), st0=st0) if route_res.get("reason") not in oos_reasons else []
            dom_rules = (
                match_domain_conditions(mem_q)
                if route_res.get("reason") not in ("conversational_or_continuation_turn", "workflow_slash_only")
                else []
            )
            hint = format_ephemeral_hint(route_res, mem_lines, client=req_client, domain_rules=dom_rules)
            total_ms = round((time.perf_counter() - t0) * 1000, 2)
            if decision_row:
                _append_decision_log({**decision_row, "total_ms": total_ms, "hint_chars": len(hint)})
            self._send_json(
                200,
                {
                    "ok": True,
                    "client": req_client,
                    "route": route_res,
                    "memory_lines": mem_lines,
                    "domain_rules": dom_rules,
                    "ephemeral_hint": hint,
                    "total_ms": total_ms,
                },
            )
            return

        if self.path.startswith("/route") or self.path.startswith("/decide"):
            route_res = decide_skills(
                query,
                top_k=top_k,
                use_onnx=True,
                use_jev=use_jev,
                index_data=self.index_cache,
                exclude_skills=exclude_skills,
                conv_id=conv_id,
                src=str(req.get("src") or "")[:80],
            )
            self._send_json(200, route_res)
            return

        if self.path.startswith("/stage0"):
            self._send_json(200, {"ok": True, **extract_stage0_intent(query)})
            return

        if self.path.startswith("/ingest_note"):
            note_p = Path(str(req.get("path", "")).strip())
            src = str(req.get("source", "agy")).strip() or "agy"
            if not note_p.is_file():
                self._send_json(400, {"ok": False, "error": f"note_not_found:{note_p}"})
                return
            try:
                import unified_memory_engine  # type: ignore

                res_ing = unified_memory_engine.ingest_single_note_live(
                    note_p,
                    source=src,
                    encode_fn=_ONNX.encode if _ONNX.ensure_loaded() else None,
                )
                _ONNX.reload_matrices(skills=self.index_cache.get("skills"))
                self._send_json(200, {**res_ing, "daemon_notes_vecs": int(_ONNX.notes_vecs.shape[0]) if _ONNX.notes_vecs is not None else 0})
            except Exception as exc:
                self._send_json(500, {"ok": False, "error": str(exc)})
            return

        if self.path.startswith("/learn_skill_prototype"):
            sk_name = str(req.get("skill", "")).strip()
            src = str(req.get("source", "post_tool_use")).strip()
            res_lp = learn_skill_prototype_live(query, sk_name, self.index_cache.get("skills", []), source=src)
            self._send_json(200, res_lp)
            return

        if self.path.startswith("/classify_learning_signal"):
            telem = req.get("telemetry") if isinstance(req.get("telemetry"), dict) else {}
            res_cls = classify_learning_signal(query, telem)
            self._send_json(200, res_cls)
            return

        if urllib.parse.urlsplit(self.path).path == "/reload_memory":
            reloaded = _ONNX.ensure_memory_fresh(force=True)
            self._send_json(200 if reloaded else 503, {
                "ok": reloaded, "reloaded": reloaded,
                "notes": len(_ONNX.notes_meta), "error": _ONNX.last_error if not reloaded else "",
            })
            return

        if self.path.startswith("/reload"):
            _RouterHandler.index_cache = build_or_load_index(force_rebuild=False, build_vectors=True)
            _ONNX.reload_matrices(skills=_RouterHandler.index_cache.get("skills"))
            rv6 = _get_router_v6(force_reload=True)
            self._send_json(
                200,
                {
                    "ok": True,
                    "version": ROUTER_VERSION,
                    "v6_ready": rv6 is not None,
                    "v6_bundle": _RV6_CACHE.get("version", ""),
                    "v6_bundle_dir": _RV6_CACHE.get("bundle_dir", ""),
                    "skills": len(_RouterHandler.index_cache.get("skills", [])),
                    "notes_vecs": int(_ONNX.notes_vecs.shape[0]) if _ONNX.notes_vecs is not None else 0,
                },
            )
            return

        if self.path.startswith("/rebuild"):
            _RouterHandler.index_cache = build_or_load_index(force_rebuild=True, build_vectors=True)
            _ONNX.reload_matrices(skills=_RouterHandler.index_cache.get("skills"))
            rv6 = _get_router_v6(force_reload=True)
            self._send_json(
                200,
                {
                    "ok": True,
                    "version": ROUTER_VERSION,
                    "v6_ready": rv6 is not None,
                    "v6_bundle": _RV6_CACHE.get("version", ""),
                    "skills": len(_RouterHandler.index_cache.get("skills", [])),
                    "notes_vecs": int(_ONNX.notes_vecs.shape[0]) if _ONNX.notes_vecs is not None else 0,
                },
            )
            return

        if self.path.startswith("/ensure_frida"):
            # v6.4: hook processes inside a non-breakaway Job Object ask the warm daemon to (re)start :8216.
            # The daemon applies its own 120 s cooldown; the spawn runs in a background thread (WMI may take seconds).
            port_up = _frida_port_open()
            if not port_up:
                __import__("threading").Thread(
                    target=ensure_frida_daemon_started,
                    kwargs={"allow_slow_paths": True},
                    daemon=True,
                    name="frida-autoheal-remote",
                ).start()
            self._send_json(
                200,
                {
                    "ok": True,
                    "frida_port_bound": port_up,
                    "spawn_requested": not port_up,
                    "last_spawn_attempt": _FRIDA_STATE.get("last_spawn_attempt", 0.0),
                },
            )
            return

        if self.path.startswith("/shutdown"):
            self._send_json(200, {"ok": True, "status": "shutting_down", "version": ROUTER_VERSION})
            __import__("threading").Timer(0.05, lambda: os._exit(0)).start()
            return

        self._send_json(404, {"ok": False, "error": "unknown_endpoint"})


def is_daemon_running() -> bool:
    try:
        with socket.create_connection((DAEMON_HOST, DAEMON_PORT), timeout=0.15):
            return True
    except OSError:
        return False


def ensure_daemon_started() -> bool:
    """Ensure the warm ONNX router daemon is running on 127.0.0.1:8215 outside any hook Job Object."""
    if is_daemon_running():
        return True
    pyw_exe = str(Path(sys.executable).with_name("pythonw.exe"))
    if not os.path.isfile(pyw_exe):
        pyw_exe = sys.executable
    script_p = str(Path(__file__).resolve())
    cmd_line = f'"{pyw_exe}" -B "{script_p}" serve --port {DAEMON_PORT}'
    # 1) Direct detached spawn: no inherited pipes (stdin/stdout/stderr=DEVNULL + close_fds) so the daemon never
    #    holds claude.exe / agy-bridge.py / hook pipes open; DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP and
    #    CREATE_BREAKAWAY_FROM_JOB so it survives the hook's Job Object.
    if os.name != "nt":
        try:
            subprocess.Popen(
                [sys.executable, "-B", script_p, "serve", "--port", str(DAEMON_PORT)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                start_new_session=True,
            )
            return True
        except OSError:
            return False
    detached_flags = (
        getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
        | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
        | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    )
    popen_kw: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
        "cwd": str(Path(script_p).parent),
    }
    argv = [pyw_exe, "-B", script_p, "serve", "--port", str(DAEMON_PORT)]
    try:
        subprocess.Popen(argv, creationflags=detached_flags | getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0x01000000), **popen_kw)
        return True
    except OSError:
        pass  # inside a Job Object that forbids breakaway -> WMI parenting below
    cmd_esc = cmd_line.replace("'", "''")
    cwd_esc = str(Path(script_p).parent).replace("'", "''")
    wmi_ps = (
        f"$si = New-CimInstance -ClassName Win32_ProcessStartup -Property @{{ShowWindow=[uint16]0}} -ClientOnly; $r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create "
        f"-Arguments @{{CommandLine='{cmd_esc}'; CurrentDirectory='{cwd_esc}'; ProcessStartupInformation=$si}}; "
        f"if ($r.ReturnValue -eq 0) {{ exit 0 }} else {{ exit 1 }}"
    )
    for sh_exe in ("pwsh.exe", "powershell.exe"):
        try:
            # 2) WMI Win32_Process.Create: daemon parented by WmiPrvSE.exe, outside any hook pipe / Job Object.
            rc = subprocess.run(
                [sh_exe, "-NoProfile", "-NonInteractive", "-Command", wmi_ps],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                timeout=15.0,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
            )
            if rc.returncode == 0:
                return True
        except Exception:
            continue
    try:
        # 3) Last resort: detached Popen without breakaway.
        subprocess.Popen(argv, creationflags=detached_flags, **popen_kw)
        return True
    except OSError:
        return False


_NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def query_daemon_or_local(
    query: str,
    top_k: int = MAX_FINAL_SKILLS,
    use_jev: bool = False,
    timeout: float = 2.0,
    exclude_skills: list[str] | None = None,
    conv_id: str = "",
    client: str = "",
) -> dict[str, Any]:
    """Query the warm daemon (Stage 0-2, ~15-60 ms) or fall back to fast in-process lexical+trigger routing."""
    eff_client = _detect_host_client(client)
    eff_timeout = max(float(timeout), 2.5) if eff_client == "claude" else float(timeout)
    if is_conversational_only(query):
        short: dict[str, Any] = {"needs_skill": False, "noul_prob": 0.02, "choices": [], "reason": "conversational_or_continuation_turn", "version": ROUTER_VERSION}
        short["delegation"] = classify_delegation_level(short)
        short["workflow_modes"] = classify_workflow_modes(short, short["delegation"])
        return {"ok": True, "client": eff_client, "route": short, "ephemeral_hint": "", "total_ms": 0.1}

    if is_daemon_running():
        try:
            body = json.dumps(
                {
                    "query": query,
                    "top_k": top_k,
                    "use_jev": use_jev,
                    "exclude_skills": list(exclude_skills or [])[:80],
                    "conv_id": conv_id,
                    "client": eff_client,
                },
                ensure_ascii=False,
            ).encode("utf-8")
            req = urllib.request.Request(
                f"{DAEMON_URL}/route_and_recall",
                data=body,
                method="POST",
                headers={"Content-Type": "application/json", "Connection": "close"},
            )
            with _NO_PROXY_OPENER.open(req, timeout=eff_timeout) as resp:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
        except Exception:
            pass
    else:
        ensure_daemon_started()

    # Instant in-process fallback (no ONNX cold load; Stage 0 + hardened Stage 1 + optional Stage 2)
    t0 = time.perf_counter()
    idx = build_or_load_index(force_rebuild=False, build_vectors=False)
    st0 = extract_stage0_intent(query)
    decision_row: dict[str, Any] = {}
    route_res = decide_skills(
        query,
        st0=st0,
        decision_row=decision_row,
        top_k=top_k,
        use_onnx=False,
        use_jev=use_jev,
        index_data=idx,
        exclude_skills=exclude_skills,
        conv_id=conv_id,
    )
    mem_q = route_res.get("positive_intent_text") or route_res.get("intent_text") or query
    mem_lines = (
        recall_memory_hybrid(mem_q, max_items=6, conv_id=str(conv_id or ""), st0=st0)
        if route_res.get("reason") not in ("conversational_or_continuation_turn", "workflow_slash_only")
        else []
    )
    dom_rules = (
        match_domain_conditions(mem_q)
        if route_res.get("reason") not in ("conversational_or_continuation_turn", "workflow_slash_only")
        else []
    )
    hint = format_ephemeral_hint(route_res, mem_lines, client=eff_client, domain_rules=dom_rules)
    total_ms = round((time.perf_counter() - t0) * 1000, 2)
    if decision_row:
        _append_decision_log({**decision_row, "total_ms": total_ms, "hint_chars": len(hint)})
    return {
        "ok": True,
        "client": eff_client,
        "route": route_res,
        "memory_lines": mem_lines,
        "domain_rules": dom_rules,
        "ephemeral_hint": hint,
        "total_ms": total_ms,
    }


class _ExclusiveThreadingHTTPServer(ThreadingHTTPServer):
    """v6.4: on Windows the stock HTTPServer sets SO_REUSEADDR, which lets a SECOND daemon bind the same port and
    silently share it (verified: two ThreadingHTTPServer binds on one port both succeed). Exclusive bind makes the
    port itself the singleton lock, so a duplicate `serve` exits instead of running stale code side by side."""

    allow_reuse_address = False
    daemon_threads = True

    def server_bind(self) -> None:
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def _frida_startup_autoheal() -> None:
    try:
        if not _frida_port_open(timeout=0.2):
            ensure_frida_daemon_started(force=False, allow_slow_paths=True)
    except Exception as exc:
        _ONNX.last_error = f"frida_autoheal: {exc}"


_CATALOG_SIG_POLL_S = 60.0


def _catalog_sig_watcher(poll_s: float = _CATALOG_SIG_POLL_S) -> None:
    """v7.6 background watcher: polls catalog signature every 60s off the HTTP request thread."""
    while _IS_ROUTER_DAEMON.get("on"):
        time.sleep(poll_s)
        try:
            if not _IS_ROUTER_DAEMON.get("on"):
                break
            cur_sig = _compute_catalog_sig()
            if cur_sig != _RouterHandler.index_cache.get("sig"):
                _start_index_rebuild_async()
        except Exception:
            pass


def run_server(port: int = DAEMON_PORT) -> int:
    _IS_ROUTER_DAEMON["on"] = True
    # v6.4: Stage-2 GPU daemon auto-heal right at startup (background thread: never delays the router)
    __import__("threading").Thread(target=_frida_startup_autoheal, daemon=True, name="frida-startup-autoheal").start()
    idx = build_or_load_index(force_rebuild=False, build_vectors=True)
    _ONNX.ensure_loaded()
    _get_router_v6(force_reload=True)
    _RouterHandler.index_cache = idx
    __import__("threading").Thread(target=_catalog_sig_watcher, daemon=True, name="catalog-sig-watcher").start()
    # Bind AFTER warm-up (hooks get an instant "connection refused" -> in-process fallback while we load), but
    # exclusively: a racing duplicate daemon now fails here instead of sharing the port with stale code.
    try:
        server = _ExclusiveThreadingHTTPServer((DAEMON_HOST, port), _RouterHandler)
    except OSError as exc:
        print(json.dumps({"ok": False, "status": "port_in_use", "url": f"http://{DAEMON_HOST}:{port}", "error": str(exc)}), flush=True)
        return 1
    print(
        json.dumps(
            {
                "ok": True,
                "status": "listening",
                "url": f"http://{DAEMON_HOST}:{port}",
                "version": ROUTER_VERSION,
                "skills": len(idx.get("skills", [])),
                "onnx_ready": _ONNX.ready,
            }
        ),
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Local Fast Skill & Memory Decision Head")
    sub = ap.add_subparsers(dest="cmd")

    p_build = sub.add_parser("build", help="Rebuild skill router index & ONNX prototype vectors")
    p_build.add_argument("--force", action="store_true")

    p_serve = sub.add_parser("serve", help="Run persistent warm local decision daemon")
    p_serve.add_argument("--port", type=int, default=DAEMON_PORT)

    p_start = sub.add_parser("start-daemon", help="Ensure background daemon is running")
    p_frida = sub.add_parser("start-frida", help="v6.4: ensure the Stage-2 FRIDA daemon (:8216) is running (ignores the cooldown)")
    p_frida.add_argument("--wait", type=float, default=0.0, help="Seconds to wait for :8216 to bind (0 = do not wait)")

    p_route = sub.add_parser("route", help="Route a query to top skills")
    p_route.add_argument("query", help="User request in natural language")
    p_route.add_argument("-k", "--top-k", type=int, default=MAX_FINAL_SKILLS)
    p_route.add_argument(
        "--jev",
        action="store_true",
        help="Enable Stage 3 review with gemini-decision-1 then jev-1.14. AGY_STAGE3_ROUTE pins one route.",
    )
    p_route.add_argument("--no-onnx", action="store_true", help="Disable ONNX prototypes (lexical/rules only)")

    p_bench = sub.add_parser("bench", help="Run accuracy & latency benchmark across real Russian prompts")
    p_bench.add_argument(
        "--local", dest="in_process",
        action="store_true",
        help="v6.4-w3: route in-process (ONNX + Stage 2, like the daemon) instead of querying :8215 — checks the code on "
        "disk while the daemon still runs an older build",
    )

    p_models = sub.add_parser("models", help="Inspect subscription pool availability & recommended model per skill")
    p_models.add_argument("skill", nargs="?", default="", help="Optional skill name or cluster to inspect")

    args = ap.parse_args()

    if args.cmd == "models":
        pools = get_subscription_pools_status(force=True)
        idx = build_or_load_index(force_rebuild=False, build_vectors=False)
        skills = idx.get("skills", [])
        target = args.skill.strip().lower()
        if target:
            matched = [s for s in skills if target in s["name"].lower() or target in s.get("desc", "").lower()]
            out_skills = [
                {
                    "skill": s["name"],
                    "tier": s["tier"],
                    "recommended_model": resolve_recommended_model(s["name"], s.get("desc", "")),
                }
                for s in matched[:25]
            ]
            print(json.dumps({"ok": True, "subscription_pools": pools, "matched": out_skills}, ensure_ascii=False, indent=2))
            return 0
        # Summary by cluster
        clusters: dict[str, list[str]] = {}
        for s in skills:
            rm = resolve_recommended_model(s["name"], s.get("desc", ""))
            cl = f"{rm['cluster']} -> {rm['primary_model']} [{rm['status_badge']}]"
            clusters.setdefault(cl, []).append(s["name"])
        print(
            json.dumps(
                {
                    "ok": True,
                    "subscription_pools": pools,
                    "total_skills": len(skills),
                    "cluster_counts": {k: len(v) for k, v in clusters.items()},
                    "sample_skills_per_cluster": {k: v[:12] for k, v in clusters.items()},
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if args.cmd == "build":
        t0 = time.perf_counter()
        idx = build_or_load_index(force_rebuild=True, build_vectors=True)
        print(
            json.dumps(
                {
                    "ok": True,
                    "skills_indexed": len(idx.get("skills", [])),
                    "routing_rows": len(idx.get("routing_rows", [])),
                    "vectors_file": str(ROUTER_VECS_NPZ),
                    "vectors_size_kb": round(ROUTER_VECS_NPZ.stat().st_size / 1024, 1) if ROUTER_VECS_NPZ.is_file() else 0,
                    "elapsed_sec": round(time.perf_counter() - t0, 2),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if args.cmd == "serve":
        return run_server(args.port)

    if args.cmd == "start-frida":
        issued = ensure_frida_daemon_started(force=True, allow_slow_paths=True)
        deadline = time.time() + max(0.0, float(args.wait))
        while time.time() < deadline and not _frida_port_open(timeout=0.2):
            time.sleep(0.5)
        print(
            json.dumps(
                {
                    "ok": issued or _frida_port_open(),
                    "spawn": (_FRIDA_AUTOHEAL_LOG[-1] if _FRIDA_AUTOHEAL_LOG else None),
                    "port_bound": _frida_port_open(),
                },
                ensure_ascii=False,
            )
        )
        return 0 if (issued or _frida_port_open()) else 1

    if args.cmd == "start-daemon":
        ensure_daemon_started()
        for _ in range(55):
            if is_daemon_running():
                break
            time.sleep(0.15)
        if is_daemon_running():
            with _NO_PROXY_OPENER.open(f"{DAEMON_URL}/health", timeout=2.0) as r:
                print(r.read().decode("utf-8"))
            return 0
        print(json.dumps({"ok": False, "error": "daemon_failed_to_start"}))
        return 1

    if args.cmd == "bench":
        test_cases = [
            ('Найди в графе памяти связи заметок о найме', {'graph-memory'}),
            ('Проведи аудит конфигурации и запусти параллельное ревью кода', {'config-health', 'ultracode'}),
            ('Создай навык для сверки счетов поставщика', {'skill-creator'}),
            ('Build a harness for a procurement assistant', {'harness-creator'}),
            ('Настрой шлюз моделей и подключи модель решений для классификации обращений', {'multi-model-gateway', 'jev'}),
            ('Оформи отчет в DOCX с оглавлением и приложением', {'docx'}),
            ('Create an Excel workbook for the quarterly forecast', {'xlsx'}),
            ('Обнови файл PowerPoint для совета директоров', {'pptx'}),
            ('Извлеки текст из PDF за первые три страницы', {'pdf'}),
            ('Подготовь план слайдов о результатах опроса', {'slides'}),
            ('Summarize the meeting transcript and list decisions', {'meeting-analyzer'}),
            ('Проверь обещания по прошлой встрече и сроки', {'promise-tracker'}),
            ('Напиши холодное письмо потенциальному партнеру', {'draft-outreach'}),
            ('Убери канцелярит из черновика рассылки', {'de-ai-ify'}),
            ('Предложи идеи для запуска нового сервиса', {'brainstorming'}),
            ('Draft a feature specification for invoice approvals', {'feature-spec'}),
            ('Write a stakeholder update on the rollout delay', {'stakeholder-comms'}),
            ('Запусти тест в Playwright для формы заявки', {'playwright-automation'}),
            ('Смонтируй видео для демонстрации продукта', {'video-editor'}),
            ('Посмотри видео и укажи время появления ошибки', {'watch-video'}),
        ]
        local_idx: dict[str, Any] = {}

        def _bench_route(q: str) -> dict[str, Any]:
            if not args.in_process:
                return query_daemon_or_local(q, top_k=4, conv_id="__bench__")
            if not local_idx:
                local_idx.update(build_or_load_index(build_vectors=False, persist=False))
            t_b = time.perf_counter()
            r = decide_skills(q, top_k=4, use_onnx=True, use_stage2=False, index_data=local_idx, conv_id="__bench__")
            return {"route": r, "total_ms": round((time.perf_counter() - t_b) * 1000, 2)}

        results = []
        hits_top1 = 0
        hits_top3 = 0
        for q, expected in test_cases:
            res = _bench_route(q)
            route = res.get("route", {})
            got = [c["name"] for c in route.get("choices", [])]
            if not expected:
                ok1 = ok3 = (not route.get("needs_skill", False))
            else:
                ok1 = bool(got and got[0] in expected)
                ok3 = expected.issubset(got[:3])
            hits_top1 += int(ok1)
            hits_top3 += int(ok3)
            results.append(
                {
                    "query": q,
                    "expected": list(expected),
                    "got_top3": got[:3],
                    "noul_prob": route.get("noul_prob", 0.0),
                    "ms": res.get("total_ms", 0.0),
                    "top1_ok": ok1,
                    "top3_ok": ok3,
                }
            )
        all_pass = hits_top1 == hits_top3 == len(test_cases)
        print(
            json.dumps(
                {
                    "ok": all_pass,
                    "version": ROUTER_VERSION,
                    "routing": "in-process (--local)" if args.in_process else "daemon :8215 or in-process fallback",
                    "total": len(test_cases),
                    "top1_accuracy": f"{hits_top1}/{len(test_cases)} ({hits_top1*100//len(test_cases)}%)",
                    "top3_accuracy": f"{hits_top3}/{len(test_cases)} ({hits_top3*100//len(test_cases)}%)",
                    "all_pass": all_pass,
                    "avg_ms": round(sum(r["ms"] for r in results) / len(results), 2),
                    "results": results,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0 if all_pass else 1

    if args.cmd == "route":
        if not args.no_onnx and is_daemon_running():
            res = query_daemon_or_local(args.query, top_k=args.top_k, use_jev=args.jev, conv_id="cli:route")
            print(json.dumps(res.get("route", res), ensure_ascii=False, indent=2))
            return 0
        res = decide_skills(args.query, top_k=args.top_k, use_onnx=not args.no_onnx, use_jev=args.jev, conv_id="cli:route")
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
