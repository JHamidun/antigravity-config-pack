#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
unified_memory_engine.py — Unified 5-Layer Live Memory, Graph, ONNX Vector & AGY Chat FTS5 Engine (v4.0).

Eliminates split-brain between Claude Code (`~/.claude/projects/*/memory`, 2,361+ notes)
and Antigravity (`~/.gemini/antigravity-bridge/memory`, 120+ notes) while strictly respecting
the Read-Only boundary on `~/.claude/projects`:

1. Unified Vector + Morphological Index (`memory-index/unified_notes_vectors.npz` + `unified_notes_index.json`):
   - Merges all `.md` notes from BOTH stores (~2,480+ notes), aligned 1:1 with 384d quantized ONNX vectors.
   - Incremental mtime sync: reuses existing vectors from `~/.claude/memory-graph/notes_vectors.npz` and prior
     unified runs, encoding ONLY new/modified notes (~15 ms per single note, ~4 s for 700 backlog notes).
   - Extracts factual `digest` (trigger -> action / key facts) so PreInvocation injects actionable knowledge,
     not bare file paths.
2. Unified Bi-Temporal Knowledge Graph (`memory-index/unified_graph.db`):
   - Imports Layer-2 Casebook entities (`case:`, `proj:`, `person:`, `company:`, `tool:`) from `~/.claude/memory-graph/graph.db`
     (read-only copy) and overlays ALL notes from both Claude and Antigravity stores + Antigravity chat cases.
   - Resolves `supersedes` / `superseded_by` chains automatically so superseded notes are swapped for their
     active successor during recall.
3. Antigravity Conversation History FTS5 (`memory-index/agy_chats.db`):
   - Incrementally indexes `~/.gemini/antigravity/brain/*/.system_generated/logs/transcript.jsonl` into SQLite FTS5
     and links `case:agy-<id>` nodes into `unified_graph.db`.
4. Consolidation & TOP-INSTINCTS (`consolidate()`):
   - Computes decayed confidence (`conf - 0.02 * weeks`), ranks top active `feedback` notes into `TOP_INSTINCTS.md`,
     and detects near-duplicate notes (cosine >= 0.92) without mutating protected files.

v4.1 (2026-11-18, auto-memory v5.5):
- Calibrated `DECAY_PROFILE` / `TYPE_WEIGHT` for every note type (`memory`, `trajectory`, `reference` now decay too).
- `notify_router_reload()`: best-effort `POST :8215/reload_memory` (0.25 s) at the end of `ingest_single_note_live`
  and `sync_all`; skipped inside the router daemon itself (its `/ingest_note` handler reloads in-process) and
  debounced for single-note ingests (a burst must not stack daemon reloads).
- `live_ingest_written_note()` (CLI `live-ingest`): the detached worker the PostToolUse hook spawns after a direct
  `write_file` / `edit_file` of `memory/<slug>.md` — upserts the `MEMORY_AGY.md` bullet and live-ingests the note.
- `sync_agy_chats_fts5`: WAL + 30 s busy timeout and one short write transaction per conversation (the old single
  transaction spanning every re-read transcript made the Stop hook fail with `fts5_sync: database is locked`).
- `sync_all`: one sync at a time (`sync.lock`), atomic index writes under `notes.lock`, a second incremental pass when
  notes changed while the first one ran.

v4.2 (2026-11-25, config-upgrade Track 1 — memory, graph integrity, auto-superseding):
- `agy_chats.db` lives in `the state directory` (`AGY_CHATS_DB`, env override). `migrate_agy_chats_db()` copies the legacy
  `memory-index/agy_chats.db` there with the SQLite backup API, verifies the copy (quick_check, FTS5 integrity-check,
  row counts) and only then removes the file on drive C:. While only the legacy file exists it is still read.
- Antigravity SDK subagent sessions (`[Message] timestamp=... sender=<parent>`, no owner step) are no longer indexed
  into FTS5; rows indexed earlier are purged once (`purge_subagent_chat_noise`) and remembered in
  `agy_skipped_conversations`, so an unchanged subagent transcript is never re-read.
- Statuses are a pure function of (frontmatter, supersede overlay): every sync resets `status` / `supersedes` /
  `superseded_by` to what the note file declares and re-applies declarations + overlay. Index-only closures are gone.
- Live auto-supersede: best cosine first, never the note itself, never `feedback` / `user`, only for a note that is
  new to the index, and only with >= 2 shared DISTINCTIVE header stems (MiniLM is anisotropic: unrelated Russian
  project notes score cos 0.93+). An accepted closure is written to `supersede_overlay.json`, so it survives rebuilds.
- Consolidation scans ALL active notes (canonical pair key) and writes Tier-1 overlay records: non-feedback notes
  with the same date-stripped slug -> the older dates are superseded by the newest one.
- Graph: one edge builder for the full rebuild and the live upsert; wikilinks are read outside code fences / spans
  and garbage targets are dropped; `skill:<slug>` / `rule:<slug>` nodes; distinctive-token `about` edges for every
  note; `related:<w>` edges from the persisted `auto_links`; unresolved or self-referencing edges go to
  `quarantine_edges` instead of dangling. The rebuild is one transaction on the live file (readers keep the old
  graph until COMMIT).
"""

from __future__ import annotations

import argparse
import collections
import datetime
import json
import os
import re
import shutil
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any, Callable

HOME = Path.home()
CLAUDE_DIR = HOME / ".claude"
CLAUDE_MEM_DIR = CLAUDE_DIR / "projects" / re.sub(r"[^a-zA-Z0-9]", "-", str(HOME)) / "memory"
CLAUDE_GRAPH_DIR = CLAUDE_DIR / "memory-graph"
CLAUDE_OLD_VECS_NPZ = CLAUDE_GRAPH_DIR / "notes_vectors.npz"
CLAUDE_OLD_VECS_META = CLAUDE_GRAPH_DIR / "notes_vectors.json"
CLAUDE_OLD_NOTES_IDX = CLAUDE_GRAPH_DIR / "notes_index.json"
CLAUDE_OLD_GRAPH_DB = CLAUDE_GRAPH_DIR / "graph.db"

AGY_BRIDGE_DIR = HOME / ".gemini" / "antigravity-bridge"
ONNX_DIR = Path(os.environ.get("AGY_MODELS_DIR") or AGY_BRIDGE_DIR / "models") / "onnx"
if not ONNX_DIR.is_dir() and (CLAUDE_DIR / "memory-graph" / "onnx").is_dir():
    ONNX_DIR = CLAUDE_DIR / "memory-graph" / "onnx"
AGY_MEM_DIR = AGY_BRIDGE_DIR / "memory"
AGY_BRAIN_DIR = HOME / ".gemini" / "antigravity" / "brain"

AGY_SUMMARIES_DB = HOME / ".gemini" / "antigravity" / "conversation_summaries.db"  # read-only: `nesting_depth`
AGY_SKILLS_DIR = HOME / ".gemini" / "config" / "skills"  # read-only: `skill:<slug>` graph nodes
CLAUDE_RULES_DIR = CLAUDE_DIR / "rules"  # read-only: `rule:<slug>` graph nodes
CONDITIONS_JSON = AGY_BRIDGE_DIR / "config" / "conditions.json"  # read-only: `rule:<id>` graph nodes

# The memory-index directory and the state directory can be redirected for sandbox runs (same convention as the
# hooks' AGY_HOOK_TMP_DIR / AGY_STATE_DIR): a test never has to touch the live index.
UNIFIED_DIR = Path(os.environ.get("AGY_MEMORY_INDEX_DIR") or (AGY_BRIDGE_DIR / "memory-index"))
STATE_DIR = Path(os.environ.get("AGY_STATE_DIR") or str(Path.home() / ".gemini" / "antigravity-bridge" / "state"))
UNIFIED_VECS_NPZ = UNIFIED_DIR / "unified_notes_vectors.npz"
UNIFIED_INDEX_JSON = UNIFIED_DIR / "unified_notes_index.json"
UNIFIED_GRAPH_DB = UNIFIED_DIR / "unified_graph.db"
# v4.2: harness SQLite lives on the state directory, not on drive C:. LEGACY_AGY_CHATS_DB is the pre-v4.2 location: it is
# read while it is the only copy and moved by `migrate_agy_chats_db()` (see `agy_chats_db_path`).
LEGACY_AGY_CHATS_DB = UNIFIED_DIR / "agy_chats.db"
AGY_CHATS_DB = Path(os.environ.get("AGY_CHATS_DB") or (STATE_DIR / "agy_chats.db"))
TOP_INSTINCTS_MD = AGY_MEM_DIR / "TOP_INSTINCTS.md"
# v6.6: cross-store supersede overlay. Claude's notes directory is read-only for the bridge, so "superseded"
# for those notes lives here: {"<old stem>": {"status", "invalid_at", "superseded_by", "reason"}}.
SUPERSEDE_OVERLAY_JSON = UNIFIED_DIR / "supersede_overlay.json"

FM_RE = re.compile(r"\A---\s*\r?\n(.*?)\r?\n---\s*\r?\n?(.*)\Z", re.S)
# v4.2: a wikilink must close on its own line (`[[a\n- [b` is not a link) and holds no nested bracket.
WIKILINK_RE = re.compile(r"\[\[([^\[\]|#\n]{1,200})(?:[|#][^\[\]\n]*)?\]\]")
MDLINK_RE = re.compile(r"\]\(<?([^)\s>]+?\.md)>?(?:#[^)]*)?\)")
TOKEN_RE = re.compile(r"[a-zа-яё0-9][a-zа-яё0-9_-]*", re.I)
# v4.2: bump when `parse_note_full` changes what it stores, so cached index entries are re-parsed (vectors are kept:
# the embedding text is unchanged, only an edited note is re-encoded).
PARSER_VERSION = 2

STOP_WORDS = {
    "что", "как", "где", "когда", "почему", "зачем", "чем", "чего", "кто", "кого",
    "там", "тут", "это", "этот", "эта", "эти", "тот", "та", "те", "мы", "я", "ты",
    "он", "она", "они", "мне", "меня", "мой", "моя", "мои", "наш", "наши", "его",
    "ее", "их", "был", "была", "были", "было", "быть", "есть", "нет", "не", "ни",
    "и", "а", "но", "или", "же", "ли", "бы", "для", "про", "по", "на", "в", "во",
    "с", "со", "к", "ко", "у", "о", "об", "от", "до", "из", "за", "над", "под",
    "при", "без", "через", "надо", "нужно", "можно", "делать", "сделать", "какие",
    "какой", "какая", "который", "все", "еще", "уже", "так", "тоже", "если", "чтобы",
    "the", "and", "for", "with", "what", "how", "why", "when", "where", "was",
    "were", "are", "is", "of", "to", "in", "on", "at", "it", "this", "that", "from",
}

RU_ENDINGS = (
    "ившись", "ывшись", "ующий", "ившие", "ившим", "ается", "аются", "ением",
    "иями", "ями", "ами", "ому", "ему", "ого", "его", "ыми", "ими", "ая", "яя",
    "ое", "ее", "ую", "юю", "ый", "ий", "ой", "ей", "ем", "ом", "ам", "ям",
    "ах", "ях", "ов", "ев", "ии", "ие", "ия", "ью", "ся", "сь",
    "ить", "ать", "ять", "еть", "ыть", "ила", "или", "ило", "ели", "ела",
    "ил", "ел", "ал", "ял", "ла", "ли", "ло", "ны", "на", "но",
    "а", "я", "о", "е", "у", "ю", "ы", "и", "ь", "й",
)


def stem_word(word: str) -> str:
    w = word.lower().replace("ё", "е")
    if len(w) <= 4:
        return w
    for e in RU_ENDINGS:
        if w.endswith(e) and len(w) - len(e) >= 4:
            return w[: len(w) - len(e)]
    return w


def extract_stems(text: str) -> list[str]:
    out: list[str] = []
    for raw in TOKEN_RE.findall(text or ""):
        t = raw.lower().replace("ё", "е")
        if len(t) < 2 or t in STOP_WORDS:
            continue
        out.append(stem_word(t))
    return out


# ---- v6.6 / auto-memory v5.3: query-side lemmas, bilingual aliases, type weights, supersede overlay ----
# Same tables as the router (`skill_router_head._NOTE_STEM_LEMMA_MAP` / `_BILINGUAL_STEM_ALIASES`).
# `stem_word` / `extract_stems` are deliberately untouched: the index is built with them, so the helpers
# below work against the existing index and need no rebuild.
STEM_LEMMA_MAP = {
    "роя": "рой", "рою": "рой", "роем": "рой", "роями": "рой", "рои": "рой", "роях": "рой", "роям": "рой",
}
BILINGUAL_STEM_ALIASES: dict[str, tuple[str, ...]] = {
    "опус": ("опус", "opus"),
    "opus": ("opus", "опус"),
    "фейбл": ("фейбл", "fable"),
    "fable": ("fable", "фейбл"),
    "астр": ("астр", "astra"),
    "astra": ("astra", "астр"),
    "кодекс": ("кодекс", "codex"),
    "codex": ("codex", "кодекс"),
}
# Expand whole equivalence groups in both directions, including the actual index
# stems (e.g. memory -> memor, роутинг -> роутинг). Keep indexing unchanged.
for _alias_group in (
    ("роутер", "роутинг", "router", "routing"),
    ("десижн", "decision", "jev"),
    ("компакт", "compact", "compaction"),
    ("конфиг", "config", "harness"),
    ("скилл", "skill"),
    ("памят", "память", "memory"),
    ("вектор", "vector", "onnx"),
    ("граф", "graph"),
    ("ультракод", "ultracode"),
    ("фейбл", "fable"),
):
    _alias_stems = tuple(dict.fromkeys(stem_word(w) for w in _alias_group))
    for _alias in dict.fromkeys((*_alias_group, *_alias_stems)):
        BILINGUAL_STEM_ALIASES[_alias] = _alias_stems
TYPE_WEIGHT = {"feedback": 1.3, "user": 1.3, "trajectory": 1.05, "reference": 1.0, "project": 0.95, "memory": 0.80}
# (half-life days, floor) per note type, v5.5 calibration (2026-11-18): every type decays toward its own floor. Owner
# rules stay near full weight for years; project state (what is deployed / pending) goes stale fastest; trajectories
# (rejected hypotheses) and references keep a high floor because they stay true long after they were written.
DECAY_PROFILE = {
    "feedback": (720.0, 0.85),
    "user": (720.0, 0.85),
    "reference": (180.0, 0.65),
    "trajectory": (120.0, 0.55),
    "memory": (90.0, 0.45),
    "project": (45.0, 0.30),
}


def lemma_stem(word: str) -> str:
    """Query-side stem: `stem_word` plus the case forms of «рой» (роя / рою / роем / рои -> рой)."""
    w = (word or "").lower().replace("ё", "е")
    if w in STEM_LEMMA_MAP:
        return STEM_LEMMA_MAP[w]
    s = stem_word(w)
    return STEM_LEMMA_MAP.get(s, s)


def expand_stem_aliases(stem: str) -> tuple[str, ...]:
    """Index stems equivalent to one query stem: every case form of its lemma plus bilingual model names."""
    s = STEM_LEMMA_MAP.get(stem, stem)
    out: list[str] = []
    for f in [s] + sorted(k for k, v in STEM_LEMMA_MAP.items() if v == s) + list(BILINGUAL_STEM_ALIASES.get(s, ())):
        if f not in out:
            out.append(f)
    return tuple(out)


def note_type_weight(ntype: str) -> float:
    return TYPE_WEIGHT.get((ntype or "memory").lower(), TYPE_WEIGHT["memory"])


def note_decay(ntype: str, age_days: float) -> float:
    """D = max(floor, 0.5 ** (age_days / half_life)). An empty or unknown type decays like `memory` — the same
    fallback `note_type_weight` uses (a note without `type:` is parsed as `memory`)."""
    prof = DECAY_PROFILE.get((ntype or "memory").lower()) or DECAY_PROFILE["memory"]
    half, floor = prof
    return max(floor, 0.5 ** (max(0.0, float(age_days)) / half))


def _overlay_stem(value: Any) -> str:
    """Overlay key / successor -> note stem: no [[ ]], no directory, no `.md`."""
    s = str(value or "").strip().strip("[]\"'").replace("\\", "/").split("/")[-1]
    return s[:-3] if s.lower().endswith(".md") else s


# ---- v4.2: note references, wikilink hygiene, lexical anchors ---------------------------------------------------
_SLUG_DATE_SUFFIX_RE = re.compile(r"-\d{4}-\d{2}-\d{2}$")  # same definition as session-start-hook.py
_DOUBLE_DATE_SUFFIX_RE = re.compile(r"(-\d{4}-\d{2}-\d{2})\1$")  # `x-2026-10-24-2026-10-24` (old `remember` bug)
_CODE_SPAN_RE = re.compile(r"```.*?```|~~~.*?~~~|`[^`\n]+`", re.S)
_OPEN_FENCE_RE = re.compile(r"(?m)^[ \t]*(?:```|~~~)")
_LINK_REJECT_CHARS_RE = re.compile(r"[,;={}<>$*\\\t\r\n\"'`|]")
_SKILL_PATH_RE = re.compile(r"(?:^|/)skills/([A-Za-z0-9][\w.-]*)(?:/|$)", re.I)
_RULE_PATH_RE = re.compile(r"(?:^|/)rules/([A-Za-z0-9][\w.-]*?)(?:\.md)?$", re.I)
_MEMORY_PATH_RE = re.compile(r"(?:^|/)memory/([^/]+?)(?:\.md)?$", re.I)
_CODE_LIKE_EXTS = (
    ".py", ".pyw", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".json", ".jsonl", ".sh", ".ps1", ".bat", ".cmd",
    ".yml", ".yaml", ".toml", ".sql", ".html", ".css", ".txt", ".csv", ".log",
)
NOTE_ENTITY_PREFIXES = ("proj:", "company:", "person:", "tool:", "case:", "skill:", "rule:")
# Owner rules are never closed automatically: a wrong closure silently removes a standing instruction from recall.
AUTO_SUPERSEDE_PROTECTED_TYPES = frozenset({"feedback", "user"})
# Header words every status / audit note shares: they prove nothing about two notes describing the same thing.
_GENERIC_ANCHOR_WORDS = (
    "project", "status", "audit", "fix", "update", "session", "handoff", "memory", "note",
    "проект", "статус", "аудит", "сессия", "состояние", "заметка", "память", "итог", "итоги",
)
_GENERIC_ANCHOR_STEMS = frozenset(_GENERIC_ANCHOR_WORDS) | frozenset(stem_word(w) for w in _GENERIC_ANCHOR_WORDS)
_NUMERIC_TOKEN_RE = re.compile(r"^[\d._:/-]+$")  # dates, versions, counters: `2026`, `2026-11-25`, `11`, `1.5`
AUTO_SUPERSEDE_COS_SAME_TYPE = 0.93
AUTO_SUPERSEDE_COS_SAME_PREFIX = 0.88
AUTO_SUPERSEDE_MIN_SHARED_STEMS = 2
# A shared stem is evidence only when it is distinctive. Measured on 3,158 notes (2026-11-25): 99% of header stems
# occur in <= 40 notes; `crm` 152, common project tags would link any two notes of the same big project.
ANCHOR_MAX_DOC_FREQ = 40


def _strip_code(text: str) -> str:
    """Markdown without fenced blocks and inline code spans: `[[0,1,0]]` in a Python example is not a link.
    An unclosed fence hides everything after it (it is code up to the end of the note)."""
    out = _CODE_SPAN_RE.sub(" ", text or "")
    m = _OPEN_FENCE_RE.search(out)
    return out[: m.start()] if m else out


def _clean_link_target(raw: Any) -> str | None:
    """One `[[target]]` / `](target.md)` -> a note stem, `skill:<slug>`, `rule:<slug>`, or None for non-links.

    Dropped: quoted / bracketed captures (JSON and code arrays), pure digits / punctuation (`0,1,0`, `..`, `-`),
    anything shorter than 3 chars, script and data files, URLs, and paths that are not a memory note, a skill or
    a rule (`../../workspace/.../RUNBOOK.md` is a repository document, not a note)."""
    s = str(raw or "").strip()
    if not s or s[0] in "\"'`[({<":
        return None
    s = s.replace("\\", "/")
    if s.lower().startswith("file:///"):
        s = s[8:]
    if "://" in s:
        return None
    if "/" in s:
        m = _SKILL_PATH_RE.search(s)
        if m:
            return f"skill:{m.group(1)}"
        m = _RULE_PATH_RE.search(s)
        if m:
            return f"rule:{m.group(1)}"
        m = _MEMORY_PATH_RE.search(s)
        if not m:
            return None
        s = m.group(1)
    if s.lower().endswith(".md"):
        s = s[:-3]
    s = s.strip()
    if len(s) < 3 or s.startswith(".") or ".." in s:
        return None
    if not any(ch.isalpha() for ch in s) or _LINK_REJECT_CHARS_RE.search(s):
        return None
    if s.lower().endswith(_CODE_LIKE_EXTS):
        return None
    if s.count("(") != s.count(")") or s.count("[") != s.count("]"):
        return None
    return s


def extract_note_links(body: str) -> list[str]:
    """Outgoing references of a note body: wikilinks and `.md` links found outside code, cleaned and deduplicated."""
    prose = _strip_code(body)
    out: list[str] = []
    for raw in WIKILINK_RE.findall(prose):
        tgt = _clean_link_target(raw)
        if tgt:
            out.append(tgt)
    for md_target in MDLINK_RE.findall(prose):
        tgt = _clean_link_target(md_target)
        if tgt:
            out.append(tgt)
    return sorted(set(out))


def note_ref_variants(ref: Any) -> list[str]:
    """Spellings of one DECLARED note id that mean the same note: path / `.md` / brackets stripped, plus the form
    without the doubled date suffix an old `remember --supersedes` appended (`x-2026-10-24-2026-10-24`)."""
    s = _overlay_stem(ref)
    out = [s] if s else []
    m = _DOUBLE_DATE_SUFFIX_RE.search(s)
    if m:
        out.append(s[: -len(m.group(1))])
    return out


def build_note_alias(notes: list[dict[str, Any]]) -> tuple[dict[str, str], dict[str, str]]:
    """-> (alias, key_of): `alias` maps a file stem / frontmatter name (and their lower-case forms) to the canonical
    graph node key; `key_of` maps a note file name to its key. The key is the frontmatter `name` (what Claude's
    graph.db uses), or the file stem when two notes share one name. Both the full rebuild and the live upsert
    use this single rule: a note never gets two nodes."""
    name_count: collections.Counter[str] = collections.Counter()
    for n in notes:
        if n.get("file"):
            name_count[str(n.get("name") or Path(n["file"]).stem)] += 1
    alias: dict[str, str] = {}
    key_of: dict[str, str] = {}
    pending: list[tuple[str, str]] = []
    for n in notes:
        if not n.get("file"):
            continue
        f_stem = Path(n["file"]).stem
        c_name = str(n.get("name") or f_stem)
        key = f_stem if (f_stem != c_name and name_count[c_name] > 1) else c_name
        key_of[n["file"]] = key
        alias[f_stem] = key  # a file stem always wins: links are written by file name
        pending.append((c_name, key))
    for c_name, key in pending:
        alias.setdefault(c_name, key)
    for ref, key in list(alias.items()):
        alias.setdefault(ref.lower(), key)
    return alias, key_of


def resolve_declared_note(ref: Any, alias: dict[str, str]) -> str | None:
    """STRICT resolution for `supersedes` / `superseded_by` / overlay ids: exact spelling, its lower-case form, or
    the doubled-date repair. Never a prefix or a fuzzy match — a wrong predecessor would close a live note."""
    for cand in note_ref_variants(ref):
        hit = alias.get(cand) or alias.get(cand.lower())
        if hit:
            return hit
    return None


def note_anchor_stems(note: dict[str, Any]) -> set[str]:
    """Header stems (slug / name / description / title) that can identify a note's subject: no dates or numbers,
    nothing shorter than 3 chars, no stop words, none of the generic status-note words."""
    out: set[str] = set()
    for s in list(note.get("ns") or []) + list(note.get("ds") or []):
        if len(s) < 3 or s in _GENERIC_ANCHOR_STEMS or s in STOP_WORDS or _NUMERIC_TOKEN_RE.match(s):
            continue
        out.add(s)
    return out


def anchor_doc_freq(notes: list[dict[str, Any]]) -> collections.Counter[str]:
    """In how many notes each anchor stem occurs (the rarity that makes a shared stem meaningful)."""
    df: collections.Counter[str] = collections.Counter()
    for n in notes:
        df.update(note_anchor_stems(n))
    return df


def shared_anchor_stems(
    a: dict[str, Any], b: dict[str, Any], df: collections.Counter[str] | None = None, max_df: int = ANCHOR_MAX_DOC_FREQ
) -> tuple[list[str], list[str]]:
    """-> (shared, distinctive): header stems both notes carry, and the subset rare enough to be evidence."""
    shared = sorted(note_anchor_stems(a) & note_anchor_stems(b))
    if df is None:
        return shared, shared
    return shared, [s for s in shared if df.get(s, 0) <= max_df]


def load_supersede_overlay(path: Path | None = None, today: str | None = None) -> dict[str, dict[str, Any]]:
    """Cross-store supersede overlay -> {old_stem: entry}; only records in force are returned.

    A key may carry `.md`. A record is in force when `invalid_at` is absent or not later than today.
    Missing file, broken JSON or a non-dict payload give an empty overlay — this never raises."""
    p = Path(path) if path else SUPERSEDE_OVERLAY_JSON
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}
    day = today or datetime.date.today().isoformat()
    out: dict[str, dict[str, Any]] = {}
    for key, entry in data.items():
        if not isinstance(entry, dict):
            continue
        if str(entry.get("status") or "superseded").strip().lower() != "superseded":
            continue
        inv = str(entry.get("invalid_at") or "").strip()[:10]
        if inv and inv > day:
            continue
        k = _overlay_stem(key)
        succ = _overlay_stem(entry.get("superseded_by"))
        if k and succ != k:  # v4.2: a record that names itself as its own successor is void
            out[k] = {**entry, "superseded_by": succ}
    return out


def write_supersede_overlay_entries(
    entries: dict[str, dict[str, Any]], path: Path | None = None, lock_wait_s: float = 5.0
) -> dict[str, Any]:
    """Merge automatic records into `supersede_overlay.json` (read-modify-write under `<file>.lock`, atomic replace).

    A key already present is NEVER overwritten when a human or another tool wrote it (no `auto` field). A record
    this engine wrote earlier (`auto` set) is refreshed only when its successor changed. Self-references are
    refused. Nothing is written when nothing changes (the file is tracked in git: no diff churn).
    -> {"added": [...], "updated": [...], "kept": n, "refused": [...], "written": bool}."""
    p = Path(path) if path else SUPERSEDE_OVERLAY_JSON
    res: dict[str, Any] = {"added": [], "updated": [], "kept": 0, "refused": [], "written": False}
    if not entries:
        return res
    lock_fh = _acquire_file_lock(p.with_name(p.name + ".lock"), wait_s=lock_wait_s)
    if lock_fh is None:
        res["error"] = "overlay lock timeout"
        return res
    try:
        try:
            data = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
        except (OSError, ValueError) as exc:  # never rewrite a file we could not read: it may hold manual records
            res["error"] = f"overlay unreadable: {type(exc).__name__}: {exc}"
            return res
        if not isinstance(data, dict):
            res["error"] = "overlay is not a JSON object"
            return res
        existing_by_stem = {_overlay_stem(k): k for k in data}
        for old, entry in sorted(entries.items()):
            old_stem = _overlay_stem(old)
            succ = _overlay_stem(entry.get("superseded_by"))
            if not old_stem or not succ or succ == old_stem:
                res["refused"].append(old_stem or str(old))
                continue
            rec = {**entry, "status": "superseded", "superseded_by": succ}
            raw_key = existing_by_stem.get(old_stem)
            if raw_key is None:
                data[old_stem] = rec
                existing_by_stem[old_stem] = old_stem
                res["added"].append(old_stem)
                continue
            cur = data.get(raw_key)
            if isinstance(cur, dict) and cur.get("auto") and _overlay_stem(cur.get("superseded_by")) != succ:
                data[raw_key] = rec
                res["updated"].append(old_stem)
            else:
                res["kept"] += 1
        if res["added"] or res["updated"]:
            _atomic_write_bytes(p, (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
            res["written"] = True
        return res
    finally:
        _release_file_lock(lock_fh)


def apply_supersede_overlay(notes: list[dict[str, Any]], overlay: dict[str, dict[str, Any]] | None = None) -> int:
    """Materialise overlay records into index metadata (`status`, `superseded_by`, `invalid_at`).

    Returns the number of notes marked. The successor also receives the old stem in `supersedes`, so the graph
    sync writes the edge and `resolve_latest_successor` follows overlay chains as well."""
    ov = load_supersede_overlay() if overlay is None else overlay
    if not ov:
        return 0
    by_stem = {Path(str(n.get("file", ""))).stem: n for n in notes if n.get("file")}
    touched = 0
    for old_stem, entry in ov.items():
        target = by_stem.get(old_stem)
        if target is None:
            continue
        target["status"] = "superseded"
        if entry.get("invalid_at"):
            target["invalid_at"] = str(entry["invalid_at"])[:10]
        succ = str(entry.get("superseded_by") or "")
        if succ:
            sby = set(target.get("superseded_by", []))
            sby.add(succ)
            target["superseded_by"] = sorted(
                sby,
                key=lambda sid: (
                    str((by_stem.get(sid) or {}).get("date", "")),
                    float((by_stem.get(sid) or {}).get("mtime", 0.0)),
                    sid,
                ),
            )
            succ_note = by_stem.get(succ)
            if succ_note is not None and succ_note is not target:
                succ_note["supersedes"] = sorted(set(succ_note.get("supersedes", [])) | {old_stem})
        touched += 1
    return touched


# ---- v4.1: locks, atomic writes, router reload ping ------------------------------------------------------------
SKIP_NOTE_NAMES = frozenset({"MEMORY.md", "MEMORY_AGY.md", "TOP_INSTINCTS.md"})  # indexes, never notes
MEMORY_AGY_MD = AGY_MEM_DIR / "MEMORY_AGY.md"
MEMORY_AGY_HEADER = "# Antigravity Auto-Learned Memory Index (MEMORY_AGY.md)"
BRIDGE_TMP_DIR = AGY_BRIDGE_DIR / "tmp"
LIVE_INGEST_LOG = BRIDGE_TMP_DIR / "mem_live_ingest.jsonl"
RELOAD_PING_STAMP = BRIDGE_TMP_DIR / "mem_reload_ping.stamp"
RELOAD_PING_DEBOUNCE_S = 10.0  # single-note ingests: at most one daemon reload ping per window (sync_all forces)
ROUTER_PORT = os.environ.get("AGY_ROUTER_PORT", "8215")
DEAD_NOTE_STATUSES = frozenset({"superseded", "archived", "deprecated", "obsolete"})


def _acquire_file_lock(lock_path: Path, wait_s: float) -> Any:
    """Exclusive msvcrt byte-range lock on byte 0 of `lock_path` (the OS drops it when the holder dies, so a killed
    process never leaves a stale lock). -> the open handle for `_release_file_lock`, or None on timeout. The same
    byte the inline lock of `ingest_single_note_live` takes, so both interoperate. Non-Windows: no locking."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fh = open(lock_path, "a+b")
    if os.name != "nt":
        return fh
    import msvcrt

    deadline = time.monotonic() + max(0.0, wait_s)
    while True:
        try:
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            return fh
        except OSError:
            if time.monotonic() >= deadline:
                fh.close()
                return None
            time.sleep(0.02)


def _release_file_lock(fh: Any) -> None:
    if fh is None:
        return
    try:
        if os.name == "nt":
            import msvcrt

            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
    except OSError:
        pass
    finally:
        fh.close()


def _replace_with_retry(tmp: Path, target: Path) -> None:
    """`os.replace` that survives a reader holding `target` open for a moment (Windows sharing violation)."""
    for attempt in range(10):
        try:
            os.replace(tmp, target)
            return
        except PermissionError:
            if attempt == 9:
                try:
                    tmp.unlink()
                except OSError:
                    pass
                raise
            time.sleep(0.02 * (attempt + 1))


def _unlink_quiet(path: Path) -> bool:
    try:
        path.unlink()
        return True
    except OSError:
        return False


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    """Temp file + replace: a reader (the router daemon, a hook) never sees a half-written file.
    v4.2: the temp file is removed on EVERY failure path (a full disk used to leave it behind)."""
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_bytes(data)
        _replace_with_retry(tmp, path)
    finally:
        if tmp.exists():  # only after a failure: a successful replace has already consumed it
            _unlink_quiet(tmp)


def _atomic_save_npz(path: Path, mat: Any) -> None:
    import numpy as np

    tmp = path.with_name(f"{path.stem}_{os.getpid()}.tmp.npz")  # savez appends `.npz` to any other suffix
    try:
        np.savez_compressed(tmp, vecs=mat)
        _replace_with_retry(tmp, path)
    finally:
        if tmp.exists():
            _unlink_quiet(tmp)


# Temp files this engine (any version) may leave in memory-index when a process dies mid-write. The live files
# (`unified_notes_vectors.npz`, `unified_notes_index.json`) never match: every pattern requires a pid.
_ORPHAN_TEMP_RES = (
    re.compile(r"^unified_notes_vectors_\d+(?:\.tmp)?\.npz$"),  # v4.1 live ingest / `_atomic_save_npz`
    re.compile(r"^unified_notes_index_\d+\.json$"),  # v4.1 live ingest
    re.compile(r"^unified_notes_index\.json\.\d+\.tmp$"),  # `_atomic_write_bytes`
    re.compile(r"^supersede_overlay\.json\.\d+\.tmp$"),
)
ORPHAN_TEMP_MIN_AGE_S = 900.0  # an in-flight temp file of a live writer is seconds old, never 15 minutes


def sweep_orphan_temp_files(folder: Path | None = None, min_age_s: float = ORPHAN_TEMP_MIN_AGE_S) -> dict[str, Any]:
    """Remove stale temp files of dead writers from memory-index (e.g. `unified_notes_vectors_64056.npz`).
    Only pid-suffixed names older than `min_age_s` are touched. Never raises."""
    root = Path(folder) if folder else UNIFIED_DIR
    removed: list[str] = []
    freed = 0
    now = time.time()
    try:
        entries = list(os.scandir(root))
    except OSError:
        return {"removed": removed, "freed_bytes": 0}
    for ent in entries:
        if not ent.is_file(follow_symlinks=False) or not any(rx.match(ent.name) for rx in _ORPHAN_TEMP_RES):
            continue
        try:
            st = ent.stat(follow_symlinks=False)
        except OSError:
            continue
        if now - st.st_mtime < min_age_s:
            continue
        if _unlink_quiet(Path(ent.path)):
            removed.append(ent.name)
            freed += int(st.st_size)
    return {"removed": sorted(removed), "freed_bytes": freed}


def agy_chats_db_path() -> Path:
    """The chat FTS database to READ right now: `AGY_CHATS_DB` (the state directory), or the legacy memory-index copy while
    it is still the only one (before `migrate_agy_chats_db` ran). Resolved per call, so a long-lived process (the
    router daemon) follows the migration without a restart."""
    if AGY_CHATS_DB.is_file() or not LEGACY_AGY_CHATS_DB.is_file():
        return AGY_CHATS_DB
    return LEGACY_AGY_CHATS_DB


def migrate_agy_chats_db() -> dict[str, Any]:
    """Migrate legacy `memory-index/agy_chats.db` off drive C: to `the state directory/agy_chats.db` using SQLite backup API,
    verifying `PRAGMA quick_check == 'ok'` and exact row counts before unlinking the legacy file."""
    src = LEGACY_AGY_CHATS_DB
    dst = AGY_CHATS_DB
    if os.path.normcase(os.path.abspath(str(src))) == os.path.normcase(os.path.abspath(str(dst))):
        return {"ok": True, "status": "same_path", "path": str(dst)}
    if not src.is_file():
        return {"ok": True, "status": "already_migrated" if dst.is_file() else "no_source", "path": str(dst)}
    # P1 safety: if dst already exists and passes quick_check with >= src counts, NEVER overwrite newer D: DB with stale C: copy!
    if dst.is_file() and dst.stat().st_size > 0:
        try:
            d_con = sqlite3.connect(f"file:{dst.as_posix()}?mode=ro", uri=True, timeout=5.0)
            try:
                d_qc = str(d_con.execute("PRAGMA quick_check;").fetchone()[0])
                d_msgs = int(d_con.execute("SELECT COUNT(*) FROM agy_messages_fts").fetchone()[0])
            finally:
                d_con.close()
            if d_qc.lower() == "ok" and d_msgs > 0:
                removed_legacy = []
                for suf in ("", "-wal", "-shm"):
                    lp = Path(str(src) + suf)
                    if lp.is_file() and _unlink_quiet(lp):
                        removed_legacy.append(lp.name)
                return {
                    "ok": True,
                    "status": "already_migrated_cleaned_legacy" if removed_legacy else "already_migrated_legacy_locked",
                    "dst": str(dst),
                    "dst_messages": d_msgs,
                    "removed_legacy": removed_legacy,
                }
        except Exception:
            pass
    dst.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    # Checkpoint WAL on source first so backup captures every committed frame cleanly
    src_con = sqlite3.connect(str(src), timeout=30.0)
    try:
        try:
            src_con.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        except sqlite3.Error:
            pass
        src_convs = int(src_con.execute("SELECT COUNT(*) FROM agy_conversations").fetchone()[0])
        src_msgs = int(src_con.execute("SELECT COUNT(*) FROM agy_messages_fts").fetchone()[0])
        tmp_dst = dst.with_name(f"{dst.name}.{os.getpid()}.migrating")
        _unlink_quiet(tmp_dst)
        dst_con = sqlite3.connect(str(tmp_dst), timeout=30.0)
        try:
            src_con.backup(dst_con)
            dst_con.execute("PRAGMA journal_mode=DELETE;")
            qc = str(dst_con.execute("PRAGMA quick_check;").fetchone()[0])
            dst_convs = int(dst_con.execute("SELECT COUNT(*) FROM agy_conversations").fetchone()[0])
            dst_msgs = int(dst_con.execute("SELECT COUNT(*) FROM agy_messages_fts").fetchone()[0])
        finally:
            dst_con.close()
    finally:
        src_con.close()

    if qc.lower() != "ok" or dst_convs != src_convs or dst_msgs != src_msgs:
        _unlink_quiet(tmp_dst)
        return {
            "ok": False,
            "status": "verification_failed",
            "quick_check": qc,
            "src_counts": {"conversations": src_convs, "messages": src_msgs},
            "dst_counts": {"conversations": dst_convs, "messages": dst_msgs},
        }

    src_bytes = int(src.stat().st_size)
    _replace_with_retry(tmp_dst, dst)
    removed_legacy = []
    for suf in ("", "-wal", "-shm"):
        lp = Path(str(src) + suf)
        if lp.is_file() and _unlink_quiet(lp):
            removed_legacy.append(lp.name)
    return {
        "ok": True,
        "status": "migrated",
        "src_freed_bytes": src_bytes,
        "dst": str(dst),
        "dst_bytes": int(dst.stat().st_size),
        "quick_check": qc,
        "conversations": dst_convs,
        "messages": dst_msgs,
        "removed_legacy": removed_legacy,
        "elapsed_sec": round(time.perf_counter() - t0, 2),
    }


def newest_note_mtime(folders: tuple[Path, ...] | None = None) -> float:
    """Newest mtime among indexable notes (`*.md` minus the index files and `_drafts`); 0.0 when none."""
    best = 0.0
    for folder in folders if folders is not None else (AGY_MEM_DIR, CLAUDE_MEM_DIR):
        try:
            with os.scandir(folder) as it:
                for ent in it:
                    nm = ent.name
                    if nm[-3:] != ".md" or nm in SKIP_NOTE_NAMES or nm[:1] == "_":
                        continue
                    mt = ent.stat(follow_symlinks=False).st_mtime
                    if mt > best:
                        best = mt
        except OSError:
            continue
    return best


def _inside_router_daemon() -> bool:
    """True inside `skill_router_head.py serve`: its `/ingest_note` handler calls `ingest_single_note_live` and then
    reloads its matrices itself; a self-addressed ping from there would start a second, parallel reload."""
    main_mod = sys.modules.get("__main__")
    return Path(str(getattr(main_mod, "__file__", "") or "")).name.lower() == "skill_router_head.py"


def notify_router_reload(reason: str = "", force: bool = False, timeout: float = 0.25) -> str:
    """Best-effort `POST http://127.0.0.1:8215/reload_memory` so the warm router daemon picks up the new notes now.

    Never raises, never waits more than `timeout`: a reload that outlives it still runs in the daemon (the request
    is already delivered). Skipped inside the daemon itself, with `AGY_MEMORY_RELOAD_PING=0`, and — unless `force`
    (sync_all) — when another ping went out less than RELOAD_PING_DEBOUNCE_S ago: a burst of ingests must not stack
    daemon reloads. -> "sent" | "sent_no_reply:<exc>" | "failed:<exc>" | "skipped:<why>"."""
    if os.environ.get("AGY_MEMORY_RELOAD_PING", "1") == "0":
        return "skipped:disabled"
    if _inside_router_daemon():
        return "skipped:inside_daemon"
    if not force:
        try:
            if 0.0 <= time.time() - RELOAD_PING_STAMP.stat().st_mtime < RELOAD_PING_DEBOUNCE_S:
                return "skipped:debounced"
        except OSError:
            pass
    try:
        RELOAD_PING_STAMP.parent.mkdir(parents=True, exist_ok=True)
        RELOAD_PING_STAMP.write_text(f"{time.time():.3f} {reason}"[:120], encoding="utf-8")
    except OSError:
        pass
    try:
        import urllib.request

        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # loopback: never via a proxy
        req = urllib.request.Request(
            f"http://127.0.0.1:{ROUTER_PORT}/reload_memory",
            data=b"{}",
            method="POST",
            headers={"Content-Type": "application/json", "Connection": "close"},
        )
        with opener.open(req, timeout=timeout) as resp:
            resp.read(512)
        return "sent"
    except TimeoutError as exc:
        # urllib raises a bare timeout only while waiting for the reply: the request was delivered and the daemon
        # keeps reloading after we hang up (connect / send failures arrive wrapped in URLError below)
        return f"sent_no_reply:{type(exc).__name__}"
    except Exception as exc:
        reason_exc = getattr(exc, "reason", None)  # URLError: refused (daemon down), connect timeout, ...
        return f"failed:{type(reason_exc if isinstance(reason_exc, BaseException) else exc).__name__}"


class QuantizedOnnxEncoder:
    """Fast local 384d quantized ONNX encoder (~1.2s cold load, ~3ms/query)."""

    def __init__(self) -> None:
        if sys.flags.no_site or "-S" in getattr(sys, "orig_argv", []):
            import site
            site.main()
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        model_p = ONNX_DIR / "model_quantized.onnx"
        if not model_p.is_file():
            model_p = ONNX_DIR / "model.onnx"
        if not model_p.is_file():
            raise RuntimeError(f"ONNX model not found in {ONNX_DIR}")

        self.np = np
        self.tok = Tokenizer.from_file(str(ONNX_DIR / "tokenizer.json"))
        self.tok.enable_truncation(max_length=256)
        self.tok.enable_padding(pad_id=0, pad_token="<pad>")
        so = ort.SessionOptions()
        so.log_severity_level = 3
        so.intra_op_num_threads = 2
        so.inter_op_num_threads = 1
        so.enable_cpu_mem_arena = False
        so.enable_mem_pattern = False
        self.sess = ort.InferenceSession(str(model_p), so, providers=["CPUExecutionProvider"])
        self.inputs = {i.name for i in self.sess.get_inputs()}

    def encode(self, texts: list[str], batch_size: int = 48) -> Any:
        np = self.np
        if not texts:
            return np.zeros((0, 384), dtype=np.float32)
        chunks = []
        for i in range(0, len(texts), batch_size):
            batch = [t if t.strip() else "_" for t in texts[i : i + batch_size]]
            enc = self.tok.encode_batch(batch)
            ids = np.array([e.ids for e in enc], dtype=np.int64)
            mask = np.array([e.attention_mask for e in enc], dtype=np.int64)
            feed = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in self.inputs:
                feed["token_type_ids"] = np.zeros_like(ids)
            hidden = self.sess.run(None, feed)[0]
            m = mask[..., None].astype(np.float32)
            vec = (hidden * m).sum(axis=1) / np.clip(m.sum(axis=1), 1e-9, None)
            vec /= np.clip(np.linalg.norm(vec, axis=1, keepdims=True), 1e-9, None)
            chunks.append(vec.astype(np.float32))
        return np.vstack(chunks)


def parse_note_full(path: Path, source: str) -> dict[str, Any]:
    """Parse frontmatter, supersedes, links, digest, embedding text, and stems from a memory `.md` file."""
    raw = path.read_text(encoding="utf-8", errors="replace")
    st = path.stat()
    name = path.stem
    ntype = "memory"
    status = "active"
    desc = ""
    title = ""
    date_str = ""
    trigger_str = ""
    action_str = ""
    confidence = 0.85
    supersedes: list[str] = []
    superseded_by: list[str] = []

    m = FM_RE.match(raw)
    body = raw
    if m:
        fm = m.group(1)
        body = m.group(2)
        for key, pat in (
            ("name", r"^name:\s*(.+)$"),
            ("type", r"^\s*type:\s*(.+)$"),
            ("status", r"^\s*status:\s*(.+)$"),
            ("desc", r"^description:\s*(.+)$"),
            ("date", r"^\s*(?:date|valid_at|last_confirmed):\s*(.+)$"),
            ("trigger", r"^\s*trigger:\s*(.+)$"),
            ("action", r"^\s*action:\s*(.+)$"),
            ("conf", r"^\s*confidence:\s*([0-9.]+)\s*$"),
        ):
            mm = re.search(pat, fm, re.M)
            if not mm:
                continue
            val = mm.group(1).strip().strip("\"'")
            if key == "name" and val:
                name = val
            elif key == "type" and val:
                ntype = val.split()[0].lower()
            elif key == "status" and val:
                status = val.split()[0].lower()
            elif key == "desc" and val and not val.startswith(">"):
                desc = val[:240]
            elif key == "date" and val:
                date_str = val[:10]
            elif key == "trigger" and val:
                trigger_str = val[:160]
            elif key == "action" and val:
                action_str = val[:180]
            elif key == "conf":
                try:
                    confidence = float(val)
                except ValueError:
                    pass

        for field, val in re.findall(r"^\s*(supersedes|superseded_by):[ \t]*(.*)$", fm, re.M):
            vals = [val]
            if not val.strip():
                tail = fm.split(f"{field}:", 1)[1].split("\n")[1:]
                for ln in tail:
                    lm = re.match(r"^\s*-\s*(?:-\s*)?(.+)$", ln)
                    if not lm:
                        break
                    vals.append(lm.group(1))
            for v in vals:
                ids = re.findall(r"\[\[([^\]|#]+)", v) or re.findall(r"(?<![\w-])([A-Za-z0-9][\w.-]*-[\w.-]+)", v)[:1]
                for tok in ids:
                    tok_clean = Path(tok.strip().strip("[]\"'")).stem
                    if tok_clean and tok_clean.lower() not in ("null", "none"):
                        (supersedes if field == "supersedes" else superseded_by).append(tok_clean)

    body_clean = body.strip()
    h1 = re.search(r"^#\s+(.+)$", body_clean, re.M)
    if h1:
        title = h1.group(1).strip()[:200]
    if not desc:
        desc = title or path.stem.replace("-", " ")

    if not date_str:
        dm = re.search(r"(202[4-9]-\d{2}-\d{2})", path.stem)
        date_str = dm.group(1) if dm else datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d")

    # Build compact factual digest (~260 chars) for direct PreInvocation injection
    digest_lines: list[str] = []
    if trigger_str and action_str:
        digest_lines.append(f"{trigger_str} → {action_str}")
    for ln in body_clean.splitlines():
        s = ln.strip()
        if not s or s.startswith(("#", "---", "```", "> [Antigravity")):
            continue
        s = re.sub(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]", lambda x: x.group(2) or x.group(1), s)
        digest_lines.append(s)
        if sum(len(x) for x in digest_lines) >= 280:
            break
    digest = " · ".join(digest_lines)[:300]

    # Links for Knowledge Graph (cleaned outside code fences/spans)
    links = extract_note_links(body_clean)

    head_lines = "\n".join(body_clean.splitlines()[:24])
    head_clean = re.sub(r"\[\[([^\]]+)\]\]", r"\1", head_lines)
    embed_text = f"{path.stem.replace('-', ' ')}. {desc}\n{head_clean}"[:2000]

    ns = sorted(set(extract_stems(f"{path.stem.replace('-', ' ')} {name.replace('-', ' ')}")))
    ds = sorted(set(extract_stems(f"{desc} {title} {trigger_str} {action_str}")))
    bs_counts = collections.Counter(extract_stems(body_clean[:6000]))
    bs = {k: int(v) for k, v in bs_counts.most_common(90)}

    return {
        "pv": PARSER_VERSION,
        "file": path.name,
        "path": path.as_posix(),
        "source": source,
        "name": name,
        "type": ntype,
        "status": status,
        "fm_status": status,
        "confidence": round(confidence, 3),
        "desc": desc,
        "title": title or desc,
        "date": date_str,
        "mtime": round(st.st_mtime, 2),
        "size": st.st_size,
        "digest": digest,
        "supersedes": sorted(set(supersedes)),
        "superseded_by": sorted(set(superseded_by)),
        "fm_supersedes": sorted(set(supersedes)),
        "fm_superseded_by": sorted(set(superseded_by)),
        "links": links,
        "ns": ns,
        "ds": ds,
        "bs": bs,
        "_embed_text": embed_text,
    }


def collect_all_note_paths() -> list[tuple[Path, str]]:
    """Collect all memory `.md` files across Antigravity (priority on name clash) and Claude Code."""
    seen_names: set[str] = set()
    items: list[tuple[Path, str]] = []

    for folder, src in ((AGY_MEM_DIR, "agy"), (CLAUDE_MEM_DIR, "claude")):
        if not folder.is_dir():
            continue
        for p in sorted(folder.glob("*.md")):
            if p.name in SKIP_NOTE_NAMES or p.name.startswith("_"):
                continue
            if p.name in seen_names:
                continue
            seen_names.add(p.name)
            items.append((p, src))
    return items


def _available_encoder(encode_fn):
    if encode_fn is not None:
        return encode_fn
    if not (ONNX_DIR / "tokenizer.json").is_file():
        return None
    if not any((ONNX_DIR / name).is_file() for name in ("model_quantized.onnx", "model.onnx")):
        return None
    try:
        return QuantizedOnnxEncoder().encode
    except ImportError:
        return None


def sync_unified_vectors_and_index(
    encode_fn: Callable[[list[str]], Any] | None = None,
) -> dict[str, Any]:
    """Incrementally build/update unified ONNX vectors + morphological index across all 2,480+ notes."""
    import numpy as np

    t0 = time.perf_counter()
    UNIFIED_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Load previously computed vectors (from unified store first, then Claude's 1,778 store)
    cached_vecs: dict[str, tuple[float, Any, dict[str, Any]]] = {}
    if UNIFIED_VECS_NPZ.is_file() and UNIFIED_INDEX_JSON.is_file():
        try:
            # Close the ZIP handle before os.replace below (Windows denies replacing an open NPZ).
            with np.load(UNIFIED_VECS_NPZ, allow_pickle=False) as z:
                vecs_arr = z["vecs"]
            idx_data = json.loads(UNIFIED_INDEX_JSON.read_text(encoding="utf-8", errors="ignore"))
            notes_prev = idx_data.get("notes", [])
            if len(notes_prev) == vecs_arr.shape[0]:
                for i, n in enumerate(notes_prev):
                    if n.get("embedding_pending"):
                        continue
                    cached_vecs[n["path"]] = (float(n.get("mtime", 0.0)), vecs_arr[i], n)
        except Exception:
            cached_vecs = {}

    seed_vecs_by_file: dict[str, Any] = {}
    if not cached_vecs and CLAUDE_OLD_VECS_NPZ.is_file() and CLAUDE_OLD_VECS_META.is_file():
        try:
            with np.load(CLAUDE_OLD_VECS_NPZ, allow_pickle=False) as z_old:
                v_old = z_old["vecs"]
            m_old = json.loads(CLAUDE_OLD_VECS_META.read_text(encoding="utf-8", errors="ignore")).get("meta", [])
            if len(m_old) == v_old.shape[0]:
                for i, m in enumerate(m_old):
                    fn = m.get("file", "")
                    if fn:
                        seed_vecs_by_file[fn] = v_old[i]
        except Exception:
            pass

    all_paths = collect_all_note_paths()
    final_notes: list[dict[str, Any]] = []
    final_vecs: list[Any] = [None] * len(all_paths)
    to_encode_indices: list[int] = []
    to_encode_texts: list[str] = []
    reused_count = 0

    for idx_i, (p, src) in enumerate(all_paths):
        p_key = p.as_posix()
        cur_mtime = round(p.stat().st_mtime, 2)
        prev = cached_vecs.get(p_key)
        if prev and abs(prev[0] - cur_mtime) < 0.5 and "digest" in prev[2] and prev[2].get("pv") == PARSER_VERSION:
            n_cached = dict(prev[2])
            n_cached["status"] = n_cached.get("fm_status", "active")
            n_cached["supersedes"] = list(n_cached.get("fm_supersedes", []))
            n_cached["superseded_by"] = list(n_cached.get("fm_superseded_by", []))
            final_notes.append(n_cached)
            final_vecs[idx_i] = prev[1]
            reused_count += 1
            continue

        parsed = parse_note_full(p, src)
        embed_txt = parsed.pop("_embed_text")
        if prev and abs(prev[0] - cur_mtime) < 0.5:
            if "auto_links" in prev[2]:
                parsed["auto_links"] = prev[2]["auto_links"]
            final_notes.append(parsed)
            final_vecs[idx_i] = prev[1]
            reused_count += 1
            continue

        final_notes.append(parsed)

        if p.name in seed_vecs_by_file and src == "claude":
            final_vecs[idx_i] = seed_vecs_by_file[p.name]
            reused_count += 1
        else:
            to_encode_indices.append(idx_i)
            to_encode_texts.append(embed_txt)

    pending_count = 0
    if to_encode_texts:
        encoder = _available_encoder(encode_fn)
        if encoder is None:
            # Keep lexical notes searchable and row-aligned until model assets are installed.
            pending_count = len(to_encode_indices)
            for pos in to_encode_indices:
                final_notes[pos]["embedding_pending"] = True
                final_vecs[pos] = np.zeros(384, dtype=np.float32)
        else:
            for pos, vec_row in zip(to_encode_indices, encoder(to_encode_texts)):
                final_vecs[pos] = vec_row

    # Cross-mark `superseded` status in memory index whenever a newer note declares `supersedes` / `superseded_by`
    alias_map, key_of = build_note_alias(final_notes)
    key_to_note = {key_of[n["file"]]: n for n in final_notes if n.get("file") in key_of}
    stem_to_note: dict[str, dict[str, Any]] = {Path(n["file"]).stem: n for n in final_notes}
    for n in final_notes:
        stem_to_note.setdefault(n["name"], n)
    for n in final_notes:
        cur_stem = Path(n["file"]).stem
        for old_id in list(n.get("supersedes", [])):
            t_key = resolve_declared_note(old_id, alias_map)
            target = key_to_note.get(t_key) if t_key else None
            if target and target is not n:
                target["status"] = "superseded"
                sby = set(target.get("superseded_by", []))
                sby.add(cur_stem)
                target["superseded_by"] = sorted(
                    sby,
                    key=lambda sid: (
                        str((stem_to_note.get(sid) or {}).get("date", "")),
                        float((stem_to_note.get(sid) or {}).get("mtime", 0.0)),
                        sid,
                    ),
                )
        for succ_id in list(n.get("superseded_by", [])):
            s_key = resolve_declared_note(succ_id, alias_map)
            succ_n = key_to_note.get(s_key) if s_key else None
            if succ_n and succ_n is not n:
                n["status"] = "superseded"
                succ_n["supersedes"] = sorted(set(succ_n.get("supersedes", [])) | {cur_stem})

    # v6.6: cross-store supersede overlay (covers notes the bridge cannot edit, i.e. Claude's directory)
    apply_supersede_overlay(final_notes)

    mat = np.vstack(final_vecs).astype(np.float32) if final_vecs else np.zeros((0, 384), dtype=np.float32)
    payload = {
        "v": 4,
        "built_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "count": len(final_notes),
        "claude_count": sum(1 for n in final_notes if n["source"] == "claude"),
        "agy_count": sum(1 for n in final_notes if n["source"] == "agy"),
        "notes": final_notes,
    }
    # v4.1: both files replaced atomically (npz first, the JSON that must match it last) and under `notes.lock`, the
    # lock `ingest_single_note_live` holds for its read-modify-write: a live upsert can no longer interleave with
    # this write and roll it back (or be rolled back by it).
    lock_fh = _acquire_file_lock(UNIFIED_INDEX_JSON.parent / "notes.lock", wait_s=30.0)
    try:
        _atomic_save_npz(UNIFIED_VECS_NPZ, mat)
        _atomic_write_bytes(UNIFIED_INDEX_JSON, json.dumps(payload, ensure_ascii=False).encode("utf-8"))
    finally:
        _release_file_lock(lock_fh)

    return {
        "ok": True,
        "total_notes": len(final_notes),
        "claude_notes": payload["claude_count"],
        "agy_notes": payload["agy_count"],
        "encoded_new": len(to_encode_texts) - pending_count,
        "embeddings_pending": pending_count,
        "reused_vectors": reused_count,
        "matrix_shape": list(mat.shape),
        "notes_lock": "held" if lock_fh is not None else "timeout_wrote_anyway",
        "elapsed_sec": round(time.perf_counter() - t0, 2),
    }


_SYS_PREFIX_RE = re.compile(r"The following is a <SYSTEM_MESSAGE> not actually sent by the user\.[^\n]*")
_WRAPPER_TAGS = ("ADDITIONAL_METADATA", "USER_SETTINGS_CHANGE", "SYSTEM_MESSAGE", "CONTEXT_SUMMARY", "EPHEMERAL_MESSAGE")
_GENERIC_BLOCK_RE = re.compile(
    r"(?m)^[ \t]*<((?!USER_REQUEST>)[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)>[ \t]*\n.*?\n[ \t]*</\1>[ \t]*$", re.S
)
_REQUEST_BLOCK_SPLIT_RE = re.compile(r"(<USER_REQUEST>.*?</USER_REQUEST>)", re.S)
_WRAP_TOKEN_RE = re.compile(r"<(/?)(USER_REQUEST|" + "|".join(_WRAPPER_TAGS) + r")>|\n?<truncated \d+ bytes>\n?")


def _clean_user_content(raw: str) -> str:
    """Strip Antigravity wrappers from USER_INPUT steps (canonical v6.4-w2 state machine)."""
    s = _SYS_PREFIX_RE.sub("", raw or "")
    if "<" not in s:
        return s.strip()
    if "_" in s:
        s = "".join(
            p if p.startswith("<USER_REQUEST>") else _GENERIC_BLOCK_RE.sub("", p)
            for p in _REQUEST_BLOCK_SPLIT_RE.split(s)
        )
    toks = list(_WRAP_TOKEN_RE.finditer(s))
    out: list[str] = []
    wrap, lost, in_req, pos = "", False, False, 0
    for i, m in enumerate(toks):
        name, closing = m.group(2), bool(m.group(1))
        if in_req and name is not None and name != "USER_REQUEST":
            continue
        dropping = bool(wrap) or lost
        if not dropping:
            out.append(s[pos : m.start()])
        pos = m.end()
        ahead = toks[i + 1 :]
        if name is None:
            tags_ahead = [t for t in ahead if t.group(2)]
            if in_req:
                if any(t.group(1) and t.group(2) == "USER_REQUEST" for t in tags_ahead):
                    out.append(" … ")
                    continue
                in_req = False
            elif wrap and any(t.group(1) and t.group(2) == wrap for t in tags_ahead):
                continue
            wrap, lost = "", False
            nxt = tags_ahead[0] if tags_ahead else None
            if nxt is not None and nxt.group(1) and nxt.group(2) != "USER_REQUEST":
                lost = True
            elif not dropping:
                out.append(" … ")
            continue
        if name == "USER_REQUEST":
            if closing:
                in_req = False
                continue
            if wrap and not any(t.group(1) and t.group(2) == wrap for t in ahead):
                wrap = ""
            in_req = not (wrap or lost)
            continue
        if closing:
            if name == wrap or (lost and not wrap):
                wrap, lost = "", False
            elif not dropping:
                out.append(m.group(0))
            continue
        if dropping:
            continue
        own_line = (m.start() == 0 or s[m.start() - 1] == "\n") and s[m.end() : m.end() + 1] in ("\n", "\r", "")
        if own_line or any(
            t.group(2) is None or (t.group(2) == name and t.group(1)) or (t.group(2) == "USER_REQUEST" and not t.group(1))
            for t in ahead
        ):
            wrap = name
        else:
            out.append(m.group(0))
    if not (wrap or lost):
        out.append(s[pos:])
    return "".join(out).strip()


AGY_CHATS_BUSY_TIMEOUT_S = 30.0


def _parse_transcript_for_fts(tr_file: Path, conv_id: str, size: int) -> dict[str, Any] | None:
    """FTS rows of one transcript, read up to the `size` snapshot (the file may grow meanwhile). `consumed` is the
    byte offset right after the last complete line actually parsed: the Stop hook's incremental sync resumes there.
    None when the file cannot be read."""
    try:
        with tr_file.open("rb") as fh:
            data = fh.read(size)
    except OSError:
        return None
    last_nl = data.rfind(b"\n")
    consumed = last_nl + 1
    body = data[:consumed]
    tail = data[consumed:]
    if tail.strip():
        try:
            json.loads(tail.decode("utf-8", errors="replace"))
            body, consumed = data, len(data)  # a complete last line without its newline
        except ValueError:
            pass  # still being written: the next sync picks it up
    rows: list[tuple[str, int, str, str, str]] = []
    first_user_title = first_at = last_at = ""
    step_count = 0
    for raw_ln in body.split(b"\n"):
        ln = raw_ln.strip()
        if not ln:
            continue
        try:
            obj = json.loads(ln.decode("utf-8", errors="replace"))
        except ValueError:
            continue
        if not isinstance(obj, dict):
            continue
        step_count += 1
        stype = str(obj.get("type", ""))
        src = str(obj.get("source", ""))
        created = str(obj.get("created_at", ""))
        if created:
            if not first_at:
                first_at = created
            last_at = created
        raw_c = str(obj.get("content", "")).strip()
        if not raw_c:
            continue
        if stype == "USER_INPUT" or src == "USER_EXPLICIT":
            role = "user"
            clean_c = _clean_user_content(raw_c)
            if len(clean_c) < 4:
                continue
            if not first_user_title:
                first_user_title = clean_c.splitlines()[0][:140]
        elif stype == "PLANNER_RESPONSE" or src == "MODEL":
            role = "assistant"
            clean_c = raw_c
            if len(clean_c) < 4:
                continue
        else:
            continue
        try:
            s_idx = int(obj.get("step_index", step_count))
        except (TypeError, ValueError):
            s_idx = step_count
        rows.append((conv_id, s_idx, role, created, clean_c[:4000]))
    return {
        "rows": rows,
        "title": first_user_title or f"AGY {conv_id[:8]}",
        "first_at": first_at,
        "last_at": last_at,
        "step_count": step_count,
        "consumed": consumed,
        "max_step": max((r[1] for r in rows), default=max(0, step_count - 1)),
    }


def _replace_conversation_rows(con: sqlite3.Connection, conv_id: str, parsed: dict[str, Any], mt: float, tr_file: Path) -> None:
    """Replace one conversation's FTS rows in ONE short write transaction.

    `conv_id` is UNINDEXED in the FTS5 table, so finding its rows is a full scan: that scan runs under a read snapshot
    BEFORE the write lock is taken, and the write itself is only rowid deletes + inserts. The table's top rowid is read
    first, so rows another writer (the Stop hook) adds for this conversation after the scan are caught by
    `rowid > top AND conv_id = ?` (a rowid range, cheap)."""
    top_row = con.execute("SELECT rowid FROM agy_messages_fts ORDER BY rowid DESC LIMIT 1").fetchone()
    top = int(top_row[0]) if top_row else 0
    old_rowids = [int(r[0]) for r in con.execute("SELECT rowid FROM agy_messages_fts WHERE conv_id = ?", (conv_id,))]
    con.execute("BEGIN IMMEDIATE")
    try:
        for i in range(0, len(old_rowids), 500):
            chunk = old_rowids[i : i + 500]
            con.execute(f"DELETE FROM agy_messages_fts WHERE rowid IN ({','.join('?' * len(chunk))})", chunk)
        con.execute("DELETE FROM agy_messages_fts WHERE rowid > ? AND conv_id = ?", (top, conv_id))
        if parsed["rows"]:
            con.executemany("INSERT INTO agy_messages_fts VALUES (?,?,?,?,?)", parsed["rows"])
        con.execute(
            "INSERT OR REPLACE INTO fts_sync_state VALUES (?,?,?,?)",
            (conv_id, parsed["consumed"], parsed["max_step"], parsed["consumed"]),
        )
        con.execute(
            "INSERT OR REPLACE INTO agy_conversations VALUES (?,?,?,?,?,?,?)",
            (conv_id, parsed["title"], mt, parsed["step_count"], parsed["first_at"], parsed["last_at"], tr_file.as_posix()),
        )
        con.commit()
    except BaseException:
        con.rollback()
        raise


def sync_agy_chats_fts5() -> dict[str, Any]:
    """Incrementally index Antigravity `transcript.jsonl` conversations into SQLite FTS5 (`agy_chats.db`).

    v4.1: WAL + a 30 s busy timeout and ONE SHORT WRITE TRANSACTION PER CONVERSATION. The old code held a single write
    transaction from the first changed conversation until every changed transcript (up to 35 MB each) had been
    re-read, so the Stop hook's incremental write (1.5 s busy timeout) failed with `fts5_sync: database is locked`.
    A conversation is re-indexed when its transcript mtime differs from `agy_conversations.mtime`; the Stop hook stores
    mtime 0.0 there when its 128 KB budget skipped part of a transcript, so the gap is repaired here."""
    t0 = time.perf_counter()
    UNIFIED_DIR.mkdir(parents=True, exist_ok=True)
    chats_db = agy_chats_db_path()
    chats_db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(chats_db), timeout=AGY_CHATS_BUSY_TIMEOUT_S)
    try:
        return _sync_agy_chats_fts5(con, t0)
    finally:
        con.close()


def _sync_agy_chats_fts5(con: sqlite3.Connection, t0: float) -> dict[str, Any]:
    con.execute(f"PRAGMA busy_timeout={int(AGY_CHATS_BUSY_TIMEOUT_S * 1000)};")
    try:
        con.execute("PRAGMA journal_mode=WAL;")
    except sqlite3.OperationalError:
        pass  # another connection holds the database; it is already WAL (the Stop hook sets it on every sync)
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS agy_conversations (
            conv_id TEXT PRIMARY KEY,
            title TEXT,
            mtime REAL,
            step_count INTEGER,
            first_at TEXT,
            last_at TEXT,
            transcript_path TEXT
        );
        CREATE TABLE IF NOT EXISTS fts_sync_state (
            conv_id TEXT PRIMARY KEY,
            last_byte_offset INTEGER,
            last_step_index INTEGER,
            file_size INTEGER
        );
        CREATE VIRTUAL TABLE IF NOT EXISTS agy_messages_fts USING fts5(
            conv_id UNINDEXED,
            step_index UNINDEXED,
            role UNINDEXED,
            created_at UNINDEXED,
            content
        );
        """
    )

    existing_mtimes = dict(con.execute("SELECT conv_id, mtime FROM agy_conversations").fetchall())
    indexed_convs = 0
    indexed_msgs = 0
    failed: list[str] = []

    if AGY_BRAIN_DIR.is_dir():
        for conv_dir in sorted(AGY_BRAIN_DIR.iterdir()):
            if not conv_dir.is_dir():
                continue
            tr_file = conv_dir / ".system_generated" / "logs" / "transcript.jsonl"
            conv_id = conv_dir.name
            try:
                st = tr_file.stat()
            except OSError:
                continue
            mt = round(st.st_mtime, 2)
            prev_mt = existing_mtimes.get(conv_id)
            if prev_mt is not None and abs(float(prev_mt or 0.0) - mt) < 1.0:
                continue
            parsed = _parse_transcript_for_fts(tr_file, conv_id, int(st.st_size))  # outside any transaction
            if parsed is None:
                continue
            try:
                _replace_conversation_rows(con, conv_id, parsed, mt, tr_file)
            except sqlite3.Error as exc:  # e.g. still locked after 30 s: skip this chat, keep syncing the rest
                failed.append(f"{conv_id[:8]}: {exc}")
                continue
            indexed_convs += 1
            indexed_msgs += len(parsed["rows"])

    total_convs = con.execute("SELECT COUNT(*) FROM agy_conversations").fetchone()[0]
    total_msgs = con.execute("SELECT COUNT(*) FROM agy_messages_fts").fetchone()[0]
    return {
        "ok": not failed,
        "updated_conversations": indexed_convs,
        "updated_messages": indexed_msgs,
        "failed_conversations": failed[:20],
        "total_conversations": total_convs,
        "total_messages": total_msgs,
        "elapsed_sec": round(time.perf_counter() - t0, 2),
    }


def search_agy_chats(query: str, limit: int = 8) -> list[dict[str, Any]]:
    """FTS5 full-text search across all indexed Antigravity conversations."""
    chats_db = agy_chats_db_path()
    if not chats_db.is_file():
        return []
    tokens = [t for t in TOKEN_RE.findall(query.lower()) if len(t) >= 2 and t not in STOP_WORDS][:8]
    if not tokens:
        return []
    fts_q = " OR ".join(f'"{t}"*' for t in tokens)
    try:
        con = sqlite3.connect(f"file:{chats_db.as_posix()}?mode=ro", uri=True)
        rows = con.execute(
            """
            SELECT m.conv_id, c.title, m.step_index, m.role, m.created_at,
                   snippet(agy_messages_fts, 4, '[', ']', ' … ', 28) AS snip
            FROM agy_messages_fts m
            LEFT JOIN agy_conversations c ON c.conv_id = m.conv_id
            WHERE agy_messages_fts MATCH ?
            ORDER BY bm25(agy_messages_fts)
            LIMIT ?
            """,
            (fts_q, limit),
        ).fetchall()
        con.close()
        return [
            {
                "conv_id": r[0],
                "title": r[1],
                "step_index": r[2],
                "role": r[3],
                "created_at": r[4],
                "snippet": r[5],
            }
            for r in rows
        ]
    except Exception:
        return []


def sync_unified_graph(notes_list: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Build/update `unified_graph.db` combining Claude's Layer-2 Casebook graph + ALL Claude & AGY notes + AGY chats."""
    t0 = time.perf_counter()
    UNIFIED_DIR.mkdir(parents=True, exist_ok=True)

    # Seed from Claude's read-only graph.db into a staging copy so readers keep a consistent DB until atomic replace
    tmp_graph = UNIFIED_GRAPH_DB.with_name(f"unified_graph.{os.getpid()}.tmp.db")
    _unlink_quiet(tmp_graph)
    if CLAUDE_OLD_GRAPH_DB.is_file():
        shutil.copy2(CLAUDE_OLD_GRAPH_DB, tmp_graph)

    con = sqlite3.connect(str(tmp_graph))
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS nodes(name TEXT PRIMARY KEY, type TEXT, title TEXT, status TEXT, file TEXT, mtime REAL);
        CREATE TABLE IF NOT EXISTS edges(src TEXT, dst TEXT, rel TEXT);
        CREATE TABLE IF NOT EXISTS quarantine_edges(src TEXT, dst TEXT, rel TEXT, reason TEXT);
        CREATE INDEX IF NOT EXISTS i_src ON edges(src);
        CREATE INDEX IF NOT EXISTS i_dst ON edges(dst);
        DELETE FROM quarantine_edges;
        """
    )

    if notes_list is None:
        if UNIFIED_INDEX_JSON.is_file():
            notes_list = json.loads(UNIFIED_INDEX_JSON.read_text(encoding="utf-8", errors="ignore")).get("notes", [])
        else:
            notes_list = []

    alias, key_of = build_note_alias(notes_list)
    for n in notes_list:
        n["_node_key"] = key_of.get(n["file"], n.get("name") or Path(n["file"]).stem)

    # Register `skill:<slug>` and `rule:<id>` nodes
    now_ts = round(time.time(), 2)
    skill_keywords: list[tuple[str, str]] = []
    if AGY_SKILLS_DIR.is_dir():
        for sk_dir in sorted(AGY_SKILLS_DIR.iterdir()):
            if not sk_dir.is_dir() or sk_dir.name.startswith("."):
                continue
            sk_file = sk_dir / "SKILL.md"
            if not sk_file.is_file():
                sk_file = sk_dir / "GUIDE.md"
            if not sk_file.is_file():
                continue
            sk_node = f"skill:{sk_dir.name}"
            con.execute(
                "INSERT OR REPLACE INTO nodes VALUES (?,?,?,?,?,?)",
                (sk_node, "skill", f"Skill {sk_dir.name}", "active", sk_file.as_posix(), round(sk_file.stat().st_mtime, 2)),
            )
            alias[sk_node] = sk_node
            alias[sk_node.lower()] = sk_node
            if len(sk_dir.name) >= 5:
                skill_keywords.append((sk_dir.name.lower(), sk_node))

    if CONDITIONS_JSON.is_file():
        try:
            cond_data = json.loads(CONDITIONS_JSON.read_text(encoding="utf-8", errors="ignore"))
            for c_item in cond_data.get("conditions", []):
                cid = str(c_item.get("id") or "").strip()
                if cid:
                    r_node = f"rule:{cid}"
                    con.execute(
                        "INSERT OR REPLACE INTO nodes VALUES (?,?,?,?,?,?)",
                        (r_node, "rule", str(c_item.get("rule") or cid)[:180], "active", CONDITIONS_JSON.as_posix(), now_ts),
                    )
                    alias[r_node] = r_node
                    alias[r_node.lower()] = r_node
        except Exception:
            pass
    if CLAUDE_RULES_DIR.is_dir():
        for rf in sorted(CLAUDE_RULES_DIR.glob("*.md")):
            r_node = f"rule:{rf.stem}"
            con.execute(
                "INSERT OR REPLACE INTO nodes VALUES (?,?,?,?,?,?)",
                (r_node, "rule", f"Rule {rf.stem}", "active", rf.as_posix(), round(rf.stat().st_mtime, 2)),
            )
            alias[r_node] = r_node
            alias[r_node.lower()] = r_node

    # Collect known Layer-2 entity keys (`proj:`, `company:`, `person:`, `tool:`) for automatic linking
    entity_keywords: list[tuple[str, str]] = []
    for (ename,) in con.execute(
        "SELECT name FROM nodes WHERE name LIKE 'proj:%' OR name LIKE 'company:%' OR name LIKE 'person:%' OR name LIKE 'tool:%'"
    ).fetchall():
        _, _, label = ename.partition(":")
        clean_lbl = label.strip().lower()
        if len(clean_lbl) >= 4 and clean_lbl not in ("claude", "python", "windows", "google", "agent"):
            entity_keywords.append((clean_lbl, ename))

    # Upsert all note nodes and rebuild note-originated edges cleanly
    note_keys = [n["_node_key"] for n in notes_list]
    for chunk_i in range(0, len(note_keys), 400):
        batch_k = note_keys[chunk_i : chunk_i + 400]
        qmarks = ",".join("?" * len(batch_k))
        con.execute(f"DELETE FROM edges WHERE src IN ({qmarks})", batch_k)

    df_anchors = anchor_doc_freq(notes_list)
    topic_nodes_added: set[str] = set()
    candidate_edges: list[tuple[str, str, str]] = []
    seen_edges: set[tuple[str, str, str]] = set()
    quarantined: list[tuple[str, str, str, str]] = []

    def _queue_edge(src_k: str, dst_k: str, rel_k: str) -> None:
        if not src_k or not dst_k:
            return
        if src_k == dst_k:
            quarantined.append((src_k, dst_k, rel_k, "self_loop"))
            return
        e = (src_k, dst_k, rel_k)
        if e not in seen_edges:
            seen_edges.add(e)
            candidate_edges.append(e)

    for n in notes_list:
        nk = n["_node_key"]
        con.execute(
            "INSERT OR REPLACE INTO nodes VALUES (?,?,?,?,?,?)",
            (nk, n.get("type", "memory"), n.get("desc") or n.get("title", ""), n.get("status", "active"), n["path"], float(n.get("mtime", 0.0))),
        )
        for lnk in n.get("links", []):
            dst = alias.get(lnk) or alias.get(lnk.lower()) or lnk
            _queue_edge(nk, dst, "link")
        for sup_old in n.get("supersedes", []):
            dst = resolve_declared_note(sup_old, alias) or alias.get(sup_old) or Path(sup_old).stem
            _queue_edge(nk, dst, "supersedes")
            con.execute("UPDATE nodes SET status = 'superseded' WHERE name = ?", (dst,))
        for al in n.get("auto_links", []) or []:
            if isinstance(al, dict) and al.get("target"):
                dst = alias.get(str(al["target"])) or alias.get(str(al["target"]).lower()) or str(al["target"])
                w = float(al.get("weight", 0.7))
                _queue_edge(nk, dst, f"related:{w:.2f}")

        hay = f"{Path(n['file']).stem.lower()} {n.get('desc', '').lower()}"
        matched_ents = 0
        for kw, ename in entity_keywords:
            if kw in hay:
                rel = "about" if ename.startswith("proj:") else ("for_company" if ename.startswith("company:") else ("involves" if ename.startswith("person:") else "uses"))
                _queue_edge(nk, ename, rel)
                matched_ents += 1
                if matched_ents >= 5:
                    break
        matched_sk = 0
        for sk_kw, sk_node in skill_keywords:
            if sk_kw in hay:
                _queue_edge(nk, sk_node, "uses")
                matched_sk += 1
                if matched_sk >= 3:
                    break

        # Distinctive anchor-stem `about` edges (`proj:<stem>` if present, else `topic:<stem>` when 2 <= df <= ANCHOR_MAX_DOC_FREQ)
        anchors_sorted = sorted(
            (s for s in note_anchor_stems(n) if 2 <= df_anchors.get(s, 0) <= ANCHOR_MAX_DOC_FREQ and len(s) >= 4),
            key=lambda s: (df_anchors.get(s, 999), s),
        )
        for st_tok in anchors_sorted[:3]:
            t_node = f"topic:{st_tok}"
            if t_node not in topic_nodes_added:
                topic_nodes_added.add(t_node)
                con.execute(
                    "INSERT OR IGNORE INTO nodes VALUES (?,?,?,?,?,?)",
                    (t_node, "topic", f"Topic {st_tok}", "active", "", now_ts),
                )
            _queue_edge(nk, t_node, "about")

    # Add real parent Antigravity conversation nodes (`case:agy-<short>`, skipping pure SDK subagent sessions `AGY <hex>`)
    if agy_chats_db_path().is_file():
        try:
            c_chats = sqlite3.connect(f"file:{agy_chats_db_path().as_posix()}?mode=ro", uri=True)
            for cid, ctitle, cmt, cpath in c_chats.execute(
                "SELECT conv_id, title, mtime, transcript_path FROM agy_conversations"
            ).fetchall():
                if not ctitle or ctitle.startswith(f"AGY {cid[:8]}"):
                    continue
                ckey = f"case:agy-{cid[:8]}"
                con.execute(
                    "INSERT OR REPLACE INTO nodes VALUES (?,?,?,?,?,?)",
                    (ckey, "case", f"[AGY] {ctitle[:160]}", "active", cpath, float(cmt)),
                )
                hay_c = ctitle.lower()
                cnt_c = 0
                for kw, ename in entity_keywords:
                    if kw in hay_c:
                        rel = "in_project" if ename.startswith("proj:") else ("for_company" if ename.startswith("company:") else "uses")
                        _queue_edge(ckey, ename, rel)
                        cnt_c += 1
                        if cnt_c >= 4:
                            break
                for sk_kw, sk_node in skill_keywords:
                    if sk_kw in hay_c:
                        _queue_edge(ckey, sk_node, "uses")
                        cnt_c += 1
                        if cnt_c >= 6:
                            break
            c_chats.close()
        except Exception:
            pass

    # Quarantine any pre-existing or newly queued edge whose `dst` or `src` does not resolve to an existing node
    valid_nodes = {r[0] for r in con.execute("SELECT name FROM nodes").fetchall()}
    existing_dangling = con.execute(
        "SELECT rowid, src, dst, rel FROM edges WHERE dst NOT IN (SELECT name FROM nodes) OR src NOT IN (SELECT name FROM nodes) OR src = dst"
    ).fetchall()
    if existing_dangling:
        bad_rowids = [r[0] for r in existing_dangling]
        for i in range(0, len(bad_rowids), 400):
            chunk = bad_rowids[i : i + 400]
            con.execute(f"DELETE FROM edges WHERE rowid IN ({','.join('?' * len(chunk))})", chunk)
        for _, b_src, b_dst, b_rel in existing_dangling:
            # Rescue case-insensitive or stem match in `alias` if unambiguous, else quarantine
            rescued = alias.get(b_dst) or alias.get(str(b_dst).lower())
            if rescued and rescued in valid_nodes and b_src in valid_nodes and b_src != rescued:
                _queue_edge(b_src, rescued, b_rel)
            else:
                quarantined.append((b_src, b_dst, b_rel, "seed_unresolved_node"))

    final_edges: list[tuple[str, str, str]] = []
    for e_src, e_dst, e_rel in candidate_edges:
        if e_src in valid_nodes and e_dst in valid_nodes and e_src != e_dst:
            final_edges.append((e_src, e_dst, e_rel))
        else:
            quarantined.append((e_src, e_dst, e_rel, "unresolved_target"))

    if final_edges:
        con.executemany("INSERT INTO edges VALUES (?,?,?)", final_edges)
    if quarantined:
        con.executemany("INSERT INTO quarantine_edges VALUES (?,?,?,?)", quarantined)

    con.commit()
    total_nodes = con.execute("SELECT COUNT(*) FROM nodes").fetchone()[0]
    total_edges = con.execute("SELECT COUNT(*) FROM edges").fetchone()[0]
    sup_edges = con.execute("SELECT COUNT(*) FROM edges WHERE rel = 'supersedes'").fetchone()[0]
    about_edges = con.execute("SELECT COUNT(*) FROM edges WHERE rel = 'about'").fetchone()[0]
    quarantined_cnt = len(quarantined)
    con.close()
    _replace_with_retry(tmp_graph, UNIFIED_GRAPH_DB)
    return {
        "ok": True,
        "nodes": total_nodes,
        "edges": total_edges,
        "supersedes_edges": sup_edges,
        "about_edges": about_edges,
        "quarantined_edges": quarantined_cnt,
        "elapsed_sec": round(time.perf_counter() - t0, 2),
    }


def ingest_single_note_live(
    note_path: Path,
    source: str = "agy",
    encode_fn: Callable[[list[str]], Any] | None = None,
    notify: bool = True,
) -> dict[str, Any]:
    """Fast <30ms incremental upsert of a newly written note into unified vectors, JSON index, and SQLite graph.

    v4.1: a successful upsert ends with a best-effort `POST :8215/reload_memory` (skipped inside the router daemon,
    whose `/ingest_note` handler reloads its own matrices right after this call)."""
    res = _ingest_single_note_live_impl(Path(note_path), source=source, encode_fn=encode_fn)
    if notify and res.get("ok"):
        res["reload_ping"] = notify_router_reload(f"ingest {Path(note_path).name}")
    return res


def _ingest_single_note_live_impl(
    note_path: Path,
    source: str = "agy",
    encode_fn: Callable[[list[str]], Any] | None = None,
) -> dict[str, Any]:
    import numpy as np

    t0 = time.perf_counter()
    if not UNIFIED_INDEX_JSON.is_file() or not UNIFIED_VECS_NPZ.is_file():
        res_v = sync_unified_vectors_and_index(encode_fn=encode_fn)
        res_g = sync_unified_graph()
        return {"ok": True, "mode": "full_bootstrap", "vectors": res_v, "graph": res_g}

    parsed = parse_note_full(note_path, source)
    embed_txt = parsed.pop("_embed_text")
    encoder = _available_encoder(encode_fn)
    if encoder is None:
        parsed["embedding_pending"] = True
        vec_1 = np.zeros(384, dtype=np.float32)
    else:
        vec_1 = encoder([embed_txt])[0].astype(np.float32)

    lock_file = UNIFIED_INDEX_JSON.parent / "notes.lock"
    locked = False
    with lock_file.open("a+b") as lfh:
        if os.name == "nt":
            import msvcrt

            deadline_l = time.monotonic() + 2.5
            while time.monotonic() < deadline_l:
                try:
                    lfh.seek(0)
                    msvcrt.locking(lfh.fileno(), msvcrt.LK_NBLCK, 1)
                    locked = True
                    break
                except OSError:
                    time.sleep(0.02)
            if not locked:
                return {"ok": False, "error": "notes.lock contention timeout; live ingest aborted to prevent race"}
        try:
            idx_data = json.loads(UNIFIED_INDEX_JSON.read_text(encoding="utf-8", errors="ignore"))
            notes_list: list[dict[str, Any]] = idx_data.get("notes", [])
            with np.load(UNIFIED_VECS_NPZ, allow_pickle=False) as z:
                mat = z["vecs"].copy()

            existing_pos = next((i for i, n in enumerate(notes_list) if n["file"] == parsed["file"]), -1)
            auto_links: list[dict[str, Any]] = []
            supersedes_candidates: list[dict[str, Any]] = []
            auto_supersede_log: list[dict[str, Any]] = []

            # Automatically compute semantic similarity weights & supersedes candidates at the moment of write!
            if mat.shape[0] > 0:
                sims = (mat @ vec_1).tolist()
                cur_stem = Path(parsed["file"]).stem
                cur_prefix = "-".join(cur_stem.split("-")[:3])
                scored_neighbors: list[tuple[float, dict[str, Any]]] = []
                for idx_n, sim_val in enumerate(sims):
                    if idx_n == existing_pos or idx_n >= len(notes_list):
                        continue
                    cand_n = notes_list[idx_n]
                    cand_file = str(cand_n.get("file", ""))
                    cand_stem = Path(cand_file).stem
                    if not cand_file or cand_stem == cur_stem or cand_n.get("status") == "superseded":
                        continue
                    s_f = round(float(sim_val), 3)
                    if s_f >= 0.62:
                        scored_neighbors.append((s_f, cand_n))
                    same_type = cand_n.get("type") == parsed.get("type")
                    same_prefix = len(cur_prefix) >= 8 and cand_stem.startswith(cur_prefix)
                    if (same_type and s_f >= 0.86) or (same_prefix and s_f >= 0.78):
                        supersedes_candidates.append(
                            {"file": cand_file, "weight": s_f, "type": cand_n.get("type"), "desc": cand_n.get("desc", "")[:120]}
                        )
                        # Auto-supersede when cosine >= 0.93 on same note type (or same slug prefix >= 0.88) and no manual --supersedes was passed
                        if not parsed.get("supersedes") and ((same_type and s_f >= 0.93) or (same_prefix and s_f >= 0.88)):
                            # v6.6: never silent — log the decision, require date order, never auto-close feedback
                            cand_date, cur_date = str(cand_n.get("date", "")), str(parsed.get("date", ""))
                            if cand_n.get("type") == "feedback":
                                verdict = "skipped: feedback is never auto-closed"
                            elif cand_date and cur_date and cur_date < cand_date:
                                verdict = "skipped: new note is older than the candidate"
                            else:
                                verdict = "closed"
                                parsed.setdefault("supersedes", []).append(cand_stem)
                            auto_supersede_log.append({"file": cand_file, "weight": s_f, "verdict": verdict})
                            print(
                                f"[unified_memory_engine] auto-supersede {cur_stem} -> {cand_stem} cos={s_f}: {verdict}",
                                file=sys.stderr,
                            )

                scored_neighbors.sort(key=lambda x: -x[0])
                for w_val, nb in scored_neighbors[:4]:
                    auto_links.append(
                        {"target": Path(nb["file"]).stem, "file": nb["file"], "weight": w_val, "type": nb.get("type", "memory")}
                    )
                parsed["auto_links"] = auto_links

            if existing_pos >= 0:
                notes_list[existing_pos] = parsed
                mat[existing_pos] = vec_1
            else:
                notes_list.append(parsed)
                mat = np.vstack([mat, vec_1[None, :]]) if mat.shape[0] > 0 else vec_1[None, :]

            # Mark superseded targets immediately (sorted chronologically so sby[-1] is always newest)
            stem_lookup = {Path(x["file"]).stem: x for x in notes_list if "file" in x}
            for old_id in parsed.get("supersedes", []):
                old_stem = Path(old_id).stem
                for n in notes_list:
                    if n is not parsed and (Path(n["file"]).stem == old_stem or n.get("name") == old_stem):
                        n["status"] = "superseded"
                        sby = set(n.get("superseded_by", []))
                        sby.add(Path(parsed["file"]).stem)
                        n["superseded_by"] = sorted(
                            sby,
                            key=lambda sid: (
                                str((stem_lookup.get(sid) or {}).get("date", "")),
                                float((stem_lookup.get(sid) or {}).get("mtime", 0.0)),
                                sid,
                            ),
                        )

            # v6.6: a live upsert re-parses the note, so overlay status must be re-applied on every write
            apply_supersede_overlay(notes_list)

            tmp_npz = UNIFIED_VECS_NPZ.with_name(f"unified_notes_vectors_{os.getpid()}.npz")
            np.savez_compressed(tmp_npz, vecs=mat)
            tmp_npz.replace(UNIFIED_VECS_NPZ)
            idx_data["built_at"] = datetime.datetime.now().isoformat(timespec="seconds")
            idx_data["generation"] = int(idx_data.get("generation", 0)) + 1
            idx_data["count"] = len(notes_list)
            idx_data["agy_count"] = sum(1 for n in notes_list if n.get("source") == "agy")
            idx_data["notes"] = notes_list
            tmp_json = UNIFIED_INDEX_JSON.with_name(f"unified_notes_index_{os.getpid()}.json")
            tmp_json.write_text(json.dumps(idx_data, ensure_ascii=False), encoding="utf-8")
            tmp_json.replace(UNIFIED_INDEX_JSON)
        finally:
            if locked and os.name == "nt":
                import msvcrt

                try:
                    lfh.seek(0)
                    msvcrt.locking(lfh.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass

    # Incremental SQLite graph upsert (<5 ms) with auto-weighted edges
    if UNIFIED_GRAPH_DB.is_file():
        con = sqlite3.connect(str(UNIFIED_GRAPH_DB))
        nk = Path(parsed["file"]).stem
        con.execute(
            "INSERT OR REPLACE INTO nodes VALUES (?,?,?,?,?,?)",
            (nk, parsed["type"], parsed["desc"], parsed["status"], parsed["path"], float(parsed["mtime"])),
        )
        con.execute("DELETE FROM edges WHERE src = ?", (nk,))
        for sup_old in parsed.get("supersedes", []):
            old_s = Path(sup_old).stem
            con.execute("INSERT INTO edges VALUES (?,?,?)", (nk, old_s, "supersedes"))
            con.execute("UPDATE nodes SET status = 'superseded' WHERE name = ? OR file LIKE ?", (old_s, f"%/{old_s}.md"))
        for lnk in parsed.get("links", []):
            con.execute("INSERT INTO edges VALUES (?,?,?)", (nk, Path(lnk).stem, "link:1.00"))
        for al in auto_links:
            con.execute("INSERT INTO edges VALUES (?,?,?)", (nk, al["target"], f"related:{al['weight']:.2f}"))
        con.commit()
        con.close()

    return {
        "ok": True,
        "mode": "incremental_upsert",
        "file": parsed["file"],
        "total_notes": len(notes_list),
        "auto_linked_edges": auto_links,
        "auto_supersedes": parsed.get("supersedes", []),
        "supersedes_candidates": supersedes_candidates[:3],
        "auto_supersede_log": auto_supersede_log,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
    }


def resolve_latest_successor(con: sqlite3.Connection, node_name_or_stem: str) -> tuple[str, list[str]]:
    """Follow incoming `supersedes` edges (`new --supersedes--> old`) to the latest active successor."""
    cur = node_name_or_stem
    chain: list[str] = []
    visited = {cur}
    for _ in range(8):
        row = con.execute(
            """
            SELECT e.src FROM edges e
            LEFT JOIN nodes n ON n.name = e.src
            WHERE (e.dst = ? OR e.dst LIKE ?) AND e.rel = 'supersedes'
            ORDER BY COALESCE(n.mtime, 0) DESC LIMIT 1
            """,
            (cur, f"{cur}%"),
        ).fetchone()
        if not row or row[0] in visited:
            break
        cur = row[0]
        visited.add(cur)
        chain.append(cur)
    return cur, chain


_FM_HEAD_RE = re.compile(r"\A---\s*\r?\n(.*?)(?:\r?\n---|\Z)", re.S)
_FM_RANK_FIELD_RE = re.compile(r"^\s*(status|invalid_at|last_confirmed|valid_at|date):\s*(.+)$", re.M)
_FILE_DATE_RE = re.compile(r"(20\d\d-\d\d-\d\d)")


def _live_rank_fields(path_str: str) -> dict[str, str] | None:
    """status / invalid_at / last_confirmed / valid_at / date read straight from the note file.

    The index can lag behind the file and folds the three date keys into one field, so ranking reads the source.
    Returns None when the file cannot be read (a dead pointer must not reach TOP_INSTINCTS)."""
    try:
        with open(path_str, "r", encoding="utf-8", errors="replace") as fh:
            head = fh.read(4096)
    except OSError:
        return None
    out: dict[str, str] = {}
    m = _FM_HEAD_RE.match(head)
    if m:
        for key, val in _FM_RANK_FIELD_RE.findall(m.group(1)):
            out.setdefault(key, val.strip().strip("\"'"))
    return out


def build_top_instincts(
    notes: list[dict[str, Any]] | None = None,
    overlay: dict[str, dict[str, Any]] | None = None,
    out_path: Path | None = None,
    top_k: int = 10,
    today: str | None = None,
) -> dict[str, Any]:
    """Rebuild TOP_INSTINCTS.md only — reads the index, writes one markdown file, touches no vectors or graph.

    Active `feedback` rules are ranked by `last_confirmed`, else `valid_at` / `date`, else the date in the file
    name — never by file mtime — and feedback does not decay. A rule is dropped when it is superseded in its own
    frontmatter, in the index, or in the cross-store overlay, or when its `invalid_at` has passed."""
    if notes is None:
        notes = []
        if UNIFIED_INDEX_JSON.is_file():
            notes = json.loads(UNIFIED_INDEX_JSON.read_text(encoding="utf-8", errors="ignore")).get("notes", [])
    day = today or datetime.date.today().isoformat()
    ov = load_supersede_overlay(today=day) if overlay is None else overlay

    ranked: list[tuple[str, float, str, dict[str, Any]]] = []
    skipped = 0
    for n in notes:
        if n.get("type") != "feedback":
            continue
        fname = str(n.get("file", ""))
        live = _live_rank_fields(str(n.get("path", "")))
        if live is None:
            continue
        status = (live.get("status") or str(n.get("status") or "active")).split()[0].lower()
        invalid_at = (live.get("invalid_at") or str(n.get("invalid_at") or ""))[:10]
        if (
            status == "superseded"
            or n.get("status") == "superseded"
            or Path(fname).stem in ov
            or (invalid_at[:2] == "20" and invalid_at <= day)
        ):
            skipped += 1
            continue
        fdate = _FILE_DATE_RE.search(fname)
        rank_date = (
            live.get("last_confirmed") or live.get("valid_at") or live.get("date") or (fdate.group(1) if fdate else "")
        )[:10]
        ranked.append((rank_date, float(n.get("confidence", 0.85)), fname, n))

    ranked.sort(key=lambda x: x[2])
    ranked.sort(key=lambda x: (x[0], x[1]), reverse=True)
    top = ranked[: max(0, int(top_k))]

    lines = [
        "<!-- TOP-INSTINCTS:BEGIN -->",
        "## 🧠 TOP-INSTINCTS (Активные правила и коррекции владельца: сверху свежие и подтверждённые, по last_confirmed / date)",
    ]
    for rank, (rdate, _conf, fname, n) in enumerate(top, 1):
        lines.append(
            f"{rank}. `{rdate or 'без даты'}` **{str(n.get('desc') or fname)[:165]}** — [`{fname}`](file:///{n.get('path', '')})"
        )
    lines.append("<!-- TOP-INSTINCTS:END -->\n")
    target = Path(out_path) if out_path else TOP_INSTINCTS_MD
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(lines), encoding="utf-8")
    return {
        "ok": True,
        "top_instincts_count": len(top),
        "top_instincts_file": str(target),
        "active_feedback_total": len(ranked),
        "superseded_feedback_skipped": skipped,
        "files": [x[2] for x in top],
    }


def consolidate_and_build_top_instincts() -> dict[str, Any]:
    """Run v4.2 consolidation: Tier-1 date-series & high-cosine auto-supersede overlay, graph refresh, TOP-INSTINCTS, and duplicate scan."""
    import numpy as np

    if not UNIFIED_INDEX_JSON.is_file():
        sync_unified_vectors_and_index()

    idx_data = json.loads(UNIFIED_INDEX_JSON.read_text(encoding="utf-8", errors="ignore"))
    notes = idx_data.get("notes", [])
    df = anchor_doc_freq(notes)

    overlay_candidates: dict[str, dict[str, Any]] = {}
    # 1. Tier-1: non-feedback notes sharing the exact same date-stripped slug (`<base>-YYYY-MM-DD`)
    by_base_slug: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    for n in notes:
        if n.get("status") == "superseded" or str(n.get("type") or "").lower() in AUTO_SUPERSEDE_PROTECTED_TYPES:
            continue
        stem = Path(str(n.get("file", ""))).stem
        if not _SLUG_DATE_SUFFIX_RE.search(stem):
            continue
        base = _SLUG_DATE_SUFFIX_RE.sub("", stem)
        if len(base) >= 8:
            by_base_slug[base].append(n)

    for base, grp in by_base_slug.items():
        if len(grp) < 2:
            continue
        grp_sorted = sorted(grp, key=lambda x: (str(x.get("date", "")), float(x.get("mtime", 0.0)), str(x.get("file", ""))))
        newest = grp_sorted[-1]
        newest_stem = Path(newest["file"]).stem
        newest_date = str(newest.get("date") or datetime.date.today().isoformat())[:10]
        for older in grp_sorted[:-1]:
            old_stem = Path(older["file"]).stem
            if old_stem != newest_stem and str(older.get("date", "")) < newest_date:
                overlay_candidates[old_stem] = {
                    "superseded_by": newest_stem,
                    "invalid_at": newest_date,
                    "auto": "tier1_same_slug_date_series",
                    "reason": f"newer dated note in series '{base}'",
                }

    # 2. Full active-note cosine scan (3158x3158 float32 matmul ~12ms): near-duplicates + conservative Tier-2 auto-supersede
    near_dups: list[dict[str, Any]] = []
    if UNIFIED_VECS_NPZ.is_file() and len(notes) > 10:
        try:
            with np.load(UNIFIED_VECS_NPZ, allow_pickle=False) as z:
                vecs = z["vecs"]
            active_idx = [i for i, n in enumerate(notes) if n.get("status") != "superseded"]
            if active_idx and vecs.shape[0] == len(notes):
                sub = vecs[active_idx] @ vecs[active_idx].T
                np.fill_diagonal(sub, 0.0)
                hi_r, hi_c = np.where(np.triu(sub, k=1) >= 0.92)
                pairs_scored = sorted(
                    ((float(sub[r, c]), active_idx[int(r)], active_idx[int(c)]) for r, c in zip(hi_r.tolist(), hi_c.tolist())),
                    key=lambda x: -x[0],
                )
                for sim_val, i_orig, j_orig in pairs_scored:
                    na, nb = notes[i_orig], notes[j_orig]
                    if len(near_dups) < 20:
                        near_dups.append({"sim": round(sim_val, 3), "note_a": na["file"], "note_b": nb["file"]})
                    ta, tb = str(na.get("type") or "").lower(), str(nb.get("type") or "").lower()
                    if ta != tb or ta in AUTO_SUPERSEDE_PROTECTED_TYPES:
                        continue
                    _, dist_stems = shared_anchor_stems(na, nb, df)
                    if sim_val >= AUTO_SUPERSEDE_COS_SAME_TYPE and len(dist_stems) >= AUTO_SUPERSEDE_MIN_SHARED_STEMS:
                        da, db = str(na.get("date", ""))[:10], str(nb.get("date", ""))[:10]
                        if da and db and da != db:
                            older_n, newer_n = (na, nb) if da < db else (nb, na)
                            old_s, new_s = Path(older_n["file"]).stem, Path(newer_n["file"]).stem
                            if old_s not in overlay_candidates and new_s not in overlay_candidates:
                                overlay_candidates[old_s] = {
                                    "superseded_by": new_s,
                                    "invalid_at": str(newer_n.get("date", ""))[:10],
                                    "auto": "tier2_cosine_distinctive_stems",
                                    "cosine": round(sim_val, 3),
                                    "shared_distinctive_stems": dist_stems[:6],
                                }
        except Exception:
            pass

    ov_write = write_supersede_overlay_entries(overlay_candidates)
    if ov_write.get("written"):
        apply_supersede_overlay(notes)
        lock_fh = _acquire_file_lock(UNIFIED_INDEX_JSON.parent / "notes.lock", wait_s=15.0)
        try:
            idx_data["notes"] = notes
            _atomic_write_bytes(UNIFIED_INDEX_JSON, json.dumps(idx_data, ensure_ascii=False).encode("utf-8"))
        finally:
            _release_file_lock(lock_fh)
        sync_unified_graph(notes)

    ti_res = build_top_instincts(notes)
    ov_total = len(load_supersede_overlay())
    return {
        "ok": True,
        "overlay_total_entries": ov_total,
        "overlay_added": len(ov_write.get("added", [])),
        "overlay_updated": len(ov_write.get("updated", [])),
        "top_instincts_count": ti_res["top_instincts_count"],
        "top_instincts_file": ti_res["top_instincts_file"],
        "active_feedback_total": ti_res["active_feedback_total"],
        "superseded_feedback_skipped": ti_res["superseded_feedback_skipped"],
        "near_duplicates_92pct": near_dups[:15],
    }


def sync_all(consolidate: bool = False, lock_wait_s: float = 900.0, notify: bool = True) -> dict[str, Any]:
    """Full incremental sync: vectors + index, AGY chat FTS5, unified graph (+ TOP-INSTINCTS with `consolidate`).

    v4.1: one sync at a time (`memory-index/sync.lock`; `lock_wait_s=0` -> skip when one is already running, which is
    what the SessionStart auto-sync wants). Notes written while the vector pass ran get a second incremental pass.
    Ends with a forced `POST :8215/reload_memory` so the warm router daemon serves the new index immediately."""
    sync_lock = _acquire_file_lock(UNIFIED_INDEX_JSON.parent / "sync.lock", wait_s=lock_wait_s)
    if sync_lock is None:
        return {"ok": False, "skipped": "sync_already_running"}
    try:
        orphan_sweep = sweep_orphan_temp_files(min_age_s=60.0)
        mig_res = migrate_agy_chats_db()
        t_scan = time.time()
        v_res = sync_unified_vectors_and_index()
        if newest_note_mtime() > t_scan:  # a note landed while the scan ran: pick it up now, not at the next sync
            v_res["second_pass"] = sync_unified_vectors_and_index()
        c_res = sync_agy_chats_fts5()
        idx_notes = json.loads(UNIFIED_INDEX_JSON.read_text(encoding="utf-8", errors="ignore")).get("notes", [])
        g_res = sync_unified_graph(idx_notes)
        out: dict[str, Any] = {
            "ok": bool(v_res.get("ok")) and bool(c_res.get("ok")) and bool(g_res.get("ok")),
            "orphan_sweep": orphan_sweep,
            "agy_chats_migration": mig_res,
            "vectors_and_index": v_res,
            "agy_chats_fts5": c_res,
            "unified_graph": g_res,
        }
        if consolidate:
            out["consolidation"] = consolidate_and_build_top_instincts()
            out["unified_graph"] = sync_unified_graph(
                json.loads(UNIFIED_INDEX_JSON.read_text(encoding="utf-8", errors="ignore")).get("notes", [])
            )
    finally:
        _release_file_lock(sync_lock)
    out["reload_ping"] = notify_router_reload("sync_all", force=True) if notify else "skipped:notify=False"
    return out


# ---- v4.1: live ingest of a memory note written directly with write_file / edit_file (PostToolUse worker) ----
def is_live_memory_note(path: Path) -> bool:
    """A note the index tracks: `<AGY_MEM_DIR>/<slug>.md` directly (no subfolder), not an index file, not `_draft`."""
    try:
        parent = os.path.normcase(os.path.abspath(str(Path(path).parent)))
        root = os.path.normcase(os.path.abspath(str(AGY_MEM_DIR)))
    except (OSError, ValueError):
        return False
    name = Path(path).name
    return (
        parent == root
        and name.lower().endswith(".md")
        and name.upper() not in {n.upper() for n in SKIP_NOTE_NAMES}
        and not name.startswith("_")
    )


def memory_agy_bullet(meta: dict[str, Any]) -> str:
    """The `MEMORY_AGY.md` line of a note, in the format `agy-bridge.py remember` writes."""
    desc = " ".join(str(meta.get("desc") or "").split())
    return f"- [{meta.get('date', '')}] ({meta.get('type', 'memory')}) **{meta.get('name', '')}**: {desc} -> `{meta['file']}`"


def ensure_memory_agy_bullet(note_path: Path, index_md: Path | None = None) -> str:
    """Add or refresh the note's bullet in `MEMORY_AGY.md` (in place: an edit keeps the bullet's position).

    A superseded / archived note loses its bullet; notes it `supersedes` lose theirs (as `remember --supersedes`
    does). Read-modify-write under `MEMORY_AGY.md.lock`, atomic replace, line endings preserved (the file is CRLF).
    -> "added" | "updated" | "unchanged" | "removed" | "absent" | "skipped:lock_timeout"."""
    idx = Path(index_md) if index_md else MEMORY_AGY_MD
    note_path = Path(note_path)
    meta = parse_note_full(note_path, "agy")
    meta.pop("_embed_text", None)
    tag = f"`{note_path.name}`"
    dead = str(meta.get("status", "active")).lower() in DEAD_NOTE_STATUSES
    sup_tags = {f"`{Path(s).stem}.md`" for s in meta.get("supersedes", []) if s}
    bullet = memory_agy_bullet(meta)

    lock_fh = _acquire_file_lock(idx.with_name(idx.name + ".lock"), wait_s=3.0)
    if lock_fh is None:
        return "skipped:lock_timeout"
    try:
        raw = idx.read_bytes() if idx.is_file() else b""
        eol = "\r\n" if b"\r\n" in raw[:65536] else ("\n" if raw else os.linesep)
        text = raw.decode("utf-8", errors="replace")
        lines = text.splitlines() if text else [MEMORY_AGY_HEADER, ""]
        out: list[str] = []
        placed = False
        removed = 0
        before = ""
        for ln in lines:
            is_bullet = ln.startswith("- ")
            if is_bullet and tag in ln:
                if dead or placed:
                    removed += 1
                    continue
                before = ln
                out.append(bullet)
                placed = True
                continue
            if is_bullet and sup_tags and any(t in ln for t in sup_tags):
                removed += 1
                continue
            out.append(ln)
        status = "unchanged"
        if dead:
            status = "removed" if removed else "absent"
        elif not placed:
            while out and not out[-1].strip():
                out.pop()
            out.append(bullet)
            status = "added"
        elif before != bullet or removed:
            status = "updated"
        if status in ("unchanged", "absent"):
            return status
        _atomic_write_bytes(idx, (eol.join(out).rstrip("\r\n") + eol).encode("utf-8"))
        return status
    finally:
        _release_file_lock(lock_fh)


def _ingest_via_daemon(note_path: Path, source: str, timeout: float = 8.0) -> dict[str, Any] | None:
    """`POST :8215/ingest_note`: the warm daemon encodes with its loaded model and reloads its matrices itself (the
    path `agy-bridge.py remember` takes). None when the daemon is down or the ingest did not succeed."""
    try:
        import urllib.request

        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        req = urllib.request.Request(
            f"http://127.0.0.1:{ROUTER_PORT}/ingest_note",
            data=json.dumps({"path": str(note_path), "source": source}, ensure_ascii=False).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json", "Connection": "close"},
        )
        with opener.open(req, timeout=timeout) as resp:
            res = json.loads(resp.read().decode("utf-8", errors="replace"))
        return res if isinstance(res, dict) and res.get("ok") else None
    except Exception:
        return None


def _append_live_ingest_log(rec: dict[str, Any]) -> None:
    """One JSON line per worker run: the detached worker has no console, this is where its outcome is visible."""
    try:
        LIVE_INGEST_LOG.parent.mkdir(parents=True, exist_ok=True)
        if LIVE_INGEST_LOG.is_file() and LIVE_INGEST_LOG.stat().st_size > 2_000_000:
            os.replace(LIVE_INGEST_LOG, LIVE_INGEST_LOG.with_suffix(".jsonl.1"))
        with LIVE_INGEST_LOG.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
    except OSError:
        pass


def live_ingest_written_note(note_path: str | Path, source: str = "agy", settle_s: float = 1.0) -> dict[str, Any]:
    """Body of the detached worker the PostToolUse hook spawns after a successful `write_file` / `edit_file` of
    `antigravity-bridge/memory/<slug>.md` (no `@bridge remember` was called, so nothing else indexes it).

    1. Settle: wait `settle_s`; if the note changed meanwhile, a later edit's own worker takes over (edit bursts).
    2. Upsert the note's `MEMORY_AGY.md` bullet.
    3. Ingest: the warm daemon's `/ingest_note` first (no 1.2 s model load, in-daemon reload), else in-process
       `ingest_single_note_live`, which ends with the `/reload_memory` ping.
    Every run appends its outcome to `tmp/mem_live_ingest.jsonl`."""
    t0 = time.perf_counter()
    p = Path(note_path)
    try:
        p = p.resolve()  # on-disk case: the hook hands over a case-folded path
    except OSError:
        pass
    rec: dict[str, Any] = {"ts": datetime.datetime.now().isoformat(timespec="seconds"), "note": str(p), "ok": False}
    try:
        if not is_live_memory_note(p):
            rec["skipped"] = "not_a_memory_note"
            return rec
        try:
            m0 = p.stat().st_mtime_ns
        except FileNotFoundError:
            rec["skipped"] = "missing"
            return rec
        if settle_s > 0:
            time.sleep(settle_s)
            try:
                if p.stat().st_mtime_ns != m0:
                    rec["skipped"] = "superseded_by_newer_edit"
                    return rec
            except FileNotFoundError:
                rec["skipped"] = "deleted"
                return rec
        try:
            rec["memory_agy"] = ensure_memory_agy_bullet(p)
        except Exception as exc:  # the index must still learn about the note
            rec["memory_agy"] = f"error:{exc}"
        res = _ingest_via_daemon(p, source)
        if res is not None:
            rec["via"] = "daemon"
            rec["reload_ping"] = "skipped:daemon_reloaded_itself"
        else:
            rec["via"] = "local"
            res = ingest_single_note_live(p, source=source)
            rec["reload_ping"] = res.get("reload_ping", "")
        rec["ok"] = bool(res.get("ok"))
        rec["ingest"] = {k: res.get(k) for k in ("mode", "file", "total_notes", "auto_supersedes", "error") if k in res}
        return rec
    except Exception as exc:
        rec["error"] = f"{type(exc).__name__}: {exc}"
        return rec
    finally:
        rec["elapsed_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        _append_live_ingest_log(rec)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Unified 5-Layer Live Memory, Graph & AGY Chat FTS5 Engine (v4.0)")
    sub = ap.add_subparsers(dest="cmd")

    p_sync = sub.add_parser("sync", help="Incrementally sync all notes (Claude + AGY), ONNX vectors, graph, and AGY chats")
    p_sync.add_argument("--consolidate", action="store_true", help="Also rebuild TOP-INSTINCTS and scan near-duplicates")
    p_sync.add_argument(
        "--no-wait", action="store_true", help="Skip (do not wait) when another sync is already running (auto-sync)"
    )

    p_ing = sub.add_parser("ingest", help="Fast <30ms incremental upsert of a single note")
    p_ing.add_argument("path", help="Path to markdown note")
    p_ing.add_argument("--source", default="agy")

    p_live = sub.add_parser(
        "live-ingest", help="PostToolUse worker: MEMORY_AGY.md bullet + live ingest of a directly written memory note"
    )
    p_live.add_argument("path", help="Path to memory/<slug>.md")
    p_live.add_argument("--source", default="agy")
    p_live.add_argument("--settle", type=float, default=1.0, help="Seconds to let an edit burst finish first")

    p_chats = sub.add_parser("search-chats", help="Search Antigravity conversation history via FTS5")
    p_chats.add_argument("query")
    p_chats.add_argument("-n", "--limit", type=int, default=8)

    sub.add_parser("stats", help="Show unified memory, vector, graph, and AGY chat FTS5 statistics")
    sub.add_parser("top-instincts", help="Rebuild memory/TOP_INSTINCTS.md only (reads the index; no vector/graph rebuild)")

    args = ap.parse_args()
    if args.cmd == "top-instincts":
        print(json.dumps(build_top_instincts(), ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "sync":
        res_sync = sync_all(consolidate=args.consolidate, lock_wait_s=0.0 if args.no_wait else 900.0)
        print(json.dumps(res_sync, ensure_ascii=False, indent=2))
        return 0 if res_sync.get("ok") else 1
    if args.cmd == "ingest":
        print(json.dumps(ingest_single_note_live(Path(args.path), source=args.source), ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "live-ingest":
        res_live = live_ingest_written_note(args.path, source=args.source, settle_s=args.settle)
        print(json.dumps(res_live, ensure_ascii=False, indent=2, default=str))
        return 0 if res_live.get("ok") or res_live.get("skipped") else 1
    if args.cmd == "search-chats":
        print(json.dumps({"ok": True, "hits": search_agy_chats(args.query, limit=args.limit)}, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "stats":
        stats: dict[str, Any] = {"ok": True}
        if UNIFIED_INDEX_JSON.is_file():
            d = json.loads(UNIFIED_INDEX_JSON.read_text(encoding="utf-8", errors="ignore"))
            stats["notes"] = {
                "total": d.get("count", 0),
                "claude": d.get("claude_count", 0),
                "agy": d.get("agy_count", 0),
                "superseded": sum(1 for n in d.get("notes", []) if n.get("status") == "superseded"),
                "built_at": d.get("built_at"),
            }
        if UNIFIED_GRAPH_DB.is_file():
            con = sqlite3.connect(f"file:{UNIFIED_GRAPH_DB.as_posix()}?mode=ro", uri=True)
            stats["graph"] = {
                "nodes": con.execute("SELECT COUNT(*) FROM nodes").fetchone()[0],
                "edges": con.execute("SELECT COUNT(*) FROM edges").fetchone()[0],
                "supersedes": con.execute("SELECT COUNT(*) FROM edges WHERE rel='supersedes'").fetchone()[0],
            }
            con.close()
        if agy_chats_db_path().is_file():
            con = sqlite3.connect(f"file:{agy_chats_db_path().as_posix()}?mode=ro", uri=True)
            stats["agy_chats_fts5"] = {
                "conversations": con.execute("SELECT COUNT(*) FROM agy_conversations").fetchone()[0],
                "messages": con.execute("SELECT COUNT(*) FROM agy_messages_fts").fetchone()[0],
            }
            con.close()
        print(json.dumps(stats, ensure_ascii=False, indent=2))
        return 0

    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
