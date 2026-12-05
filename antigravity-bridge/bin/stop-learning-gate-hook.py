#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
stop-learning-gate-hook.py — Fast (<35 ms, `python -S -B`) Stop Auto-Learning & Live Chat Indexing Hook (v4.1).

v4.1 (2026-11-10): `<USER_SETTINGS_CHANGE>` is stripped from the user text; both gate branches trim the anti-loop map.
Verified against the live :8215 daemon (router v6.3): `/classify_learning_signal` answers in ~8 ms with
`{ok, should_gate, learn_prob, signal_type, reason}` — well inside the 0.35 s socket timeout.

Fires when the agent is about to finish its turn (`Stop` event):
1. Only evaluates clean completions (`terminationReason == "NO_TOOL_CALL"`).
2. Enforces a STRICT Once-Per-User-Turn Anti-Loop Guard (`tmp/stop_gated_turns.json`):
   never blocks stopping more than ONCE for the same `(conversationId, user_step_idx)`.
3. Queries the warm local ONNX Decision Head (`127.0.0.1:8215/classify_learning_signal`) with `user_text` + `turn_telemetry`:
   - If an `owner_correction`, `skill_friction` (2+ tool failures fixed), or major `state_or_decision` occurred
     WITHOUT `@bridge remember` or `@bridge skill-gotcha` in this turn, returns:
     `{"decision": "continue", "reason": "..."}` once so the agent persists the knowledge before finishing!
4. Incrementally indexes the current conversation's `transcript.jsonl` into `memory-index/agy_chats.db` (SQLite FTS5)
   in ~10 ms so past Antigravity turns are immediately searchable!
5. Wave 3 (2026-11-11) bounded /goal continuation gate, checked BEFORE the once-per-turn gates of 2-3 with its own
   counter `goal_continues` (max `MAX_GOAL_CONTINUES = 3` per user turn) in `tmp/goal_state_<conv>.json` (shared with
   `pre-tool-workflow-hook.py`; a new user turn resets it). Only on a clean stop (`NO_TOOL_CALL`), outside subagent
   prompts and when `fullyIdle` is true (a running background task / subagent wakes the agent by itself). /goal =
   telemetry `workflow_modes.is_goal`, a leading `/goal`, Antigravity's native /goal wording, a marathon cue (only
   when the router gave no `is_goal` verdict: it ignores forwarded posts) or this turn's goal state. The turn may not
   end while the last verification failed, the last tool call failed unfixed, code changed since the last green
   check, or the final answer still lists `☐` / `- [ ]` items — unless the answer marks an external blocker
   (`⏸` / `за владельцем:`) or asks the owner a question before changing anything.
6. Wave 3.1 hardening (2026-11-11): the goal state is read, judged and written under the same inter-process lock as
   the PreToolUse hook's merge-writes (`<file>.lock`, msvcrt, <= 200 ms, then logged + unlocked); it writes only its own
   fields (`goal_continues`, `active`) into the file as it is at write time, so `subagents_spawned` /
   `rewritten_self_count` / `kill_attempts` are never rolled back. `stop_gated_turns.json` (shared by every chat) is
   re-read and merged under its lock too. Both files are replaced atomically (temp file + `os.replace`).
7. v6.9 turn identity fix (2026-11-18, bug M3). 72 of 92 keys in `stop_gated_turns.json` were `<conv>:-1:d41d8cd98f`
   (step -1 + MD5 of an EMPTY text): each one locked a whole conversation out of the once-per-turn gates and was
   written without knowing which turn it gated. All 72 were Antigravity SDK SUBAGENT sessions (1,237 of the 1,350
   transcripts on disk): they have no USER_INPUT step at all — the parent's task arrives as a SYSTEM_MESSAGE
   `[Message] timestamp=... sender=<parent>` — so the subagent guard (it only looked at `lastUserInput`) missed them,
   and the PostToolUse hook had created their telemetry with `user_step_idx: -1`. Now:
   a) the owner turn is read from the transcript itself: a 64 KB head probe classifies the session (owner chats always
      open with USER_INPUT at step 0; SDK sessions never contain one), then expanding tail windows
      32 KB -> 512 KB -> 4 MB find the newest USER_INPUT, re-read from `transcript_full.jsonl` when truncated; the
      telemetry (`user_step_idx`, `user_text` / `intent_text`) is the fallback;
   b) an unknown turn (step < 0 and no text) is NEVER claimed or persisted (no gate fires for it: without a turn key
      there is no anti-loop guard);
   c) `--purge-poisoned` removes existing `:-1:d41d8cd98f` keys; every claim drops any it finds;
   d) the FTS write takes `BEGIN IMMEDIATE` (1.5 s busy timeout) and re-checks the checkpoint under the lock; a sync
      that skipped bytes marks the conversation (`mtime 0`) for a full re-index by `unified_memory_engine.py sync`.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

HOME = Path(os.path.expanduser("~"))
AGY_BRIDGE_DIR = HOME / ".gemini" / "antigravity-bridge"
TMP_DIR = Path(os.environ.get("AGY_HOOK_TMP_DIR") or (AGY_BRIDGE_DIR / "tmp"))  # v6.6: env override (tests)
STATE_DIR = Path(os.environ.get("AGY_STATE_DIR") or str(Path.home() / ".gemini" / "antigravity-bridge" / "state"))
# v6.6 Auto-Trajectory Extraction Gate: one draft per conversation, at most ONE soft reminder per session
TRAJ_DRAFTS_DIR = Path(os.environ.get("AGY_TRAJECTORY_DRAFTS_DIR") or (STATE_DIR / "trajectory_drafts"))
TRAJ_MIN_RECOVERED_FAILURES = 2
UNIFIED_DIR = AGY_BRIDGE_DIR / "memory-index"
_CHATS_DB_PRIMARY = STATE_DIR / "agy_chats.db"
_CHATS_DB_FALLBACK = UNIFIED_DIR / "agy_chats.db"
AGY_CHATS_DB = (
    Path(os.environ["AGY_CHATS_DB"])
    if os.environ.get("AGY_CHATS_DB")
    else (_CHATS_DB_PRIMARY if _CHATS_DB_PRIMARY.is_file() or not _CHATS_DB_FALLBACK.is_file() else _CHATS_DB_FALLBACK)
)
GATED_TURNS_FILE = TMP_DIR / "stop_gated_turns.json"
HOOK_ERR_LOG = TMP_DIR / "hook_errors.log"
DAEMON_HOST = "127.0.0.1"
try:
    DAEMON_PORT = int(os.environ.get("AGY_ROUTER_PORT", "8215"))
except (ValueError, TypeError):
    DAEMON_PORT = 8215
DAEMON_URL = f"http://{DAEMON_HOST}:{DAEMON_PORT}"

# v6.9 (M3): turn identity straight from the transcript (same windows as the PreInvocation hook)
FULL_TRANSCRIPT_NAME = "transcript_full.jsonl"
TAIL_WINDOWS = (32768, 524288, 4194304)
FULL_TAIL_WINDOWS = (262144, 4194304, 33554432)
HEAD_PROBE_BYTES = 65536
MAX_OWNER_CANDIDATES = 256  # marker hits checked per window (a tool output may quote "USER_INPUT")
# a genuine owner step: `{"step_index":N,"source":"USER_EXPLICIT","type":"USER_INPUT",...` (verified on 186 steps)
OWNER_LINE_PREFIX_RE = re.compile(
    rb'\{"step_index":\s*\d+,\s*"source":\s*"USER_EXPLICIT"|\{"step_index":\s*\d+,[^\n]{0,160}?"type":\s*"USER_INPUT"'
)
OWNER_LINE_HEAD_RE = re.compile(rb"(?m)^(?:" + OWNER_LINE_PREFIX_RE.pattern + rb")")
SUBAGENT_SESSION_MARK = b"[Message] timestamp="
TRUNC_MARK_RE = re.compile(r"<truncated \d+ bytes>")
POISONED_KEY_SUFFIX = ":-1:d41d8cd98f"  # md5(b"")[:10] without importing hashlib at startup

OWNER_CORRECTION_CUE_RE = re.compile(
    r"(?:не\s+делай\s+так|больше\s+не\s+|никогда\s+не\s+|запомни(?:\s+правило|\s+на\s+будущее|:|\s+что)?|"
    r"всегда\s+(?:делай|используй|пиши|отправляй|проверяй|вызывай)|по\s+умолчанию\s+(?:делай|используй|ставь)|"
    r"я\s+же\s+(?:просил|говорил|сказал)|ты\s+опять|я\s+не\s+просил|(?<![а-яёa-z0-9_])не\s+так(?![а-яёa-z0-9_])|"
    r"без\s+(?:моего\s+)?ап{1,2}рув[а-яё]*|ты\s+потерял|(?<![а-яёa-z0-9_])хватит(?![а-яёa-z0-9_])|"
    r"(?<![а-яёa-z0-9_])перестань(?![а-яёa-z0-9_])|не\s+тащи|не\s+используй)",
    re.I,
)
OWNER_CORRECTION_FALLBACK_RE = OWNER_CORRECTION_CUE_RE


def _safe_cid(conv_id: str) -> str:
    """Canonical 80-char sanitized conversation ID (matches pre-tool, post-tool, and pre-invocation hooks)."""
    cleaned = re.sub(r"[^A-Za-z0-9_-]", "", conv_id or "")[:80]
    return cleaned or "anon"

# Handoffs include questions as well as imperative and declarative requests.
AGENT_HANDOFF_IMPERATIVE_RE = re.compile(
    r"(?:\?\s*$|"
    r"(?:^|[\n.!;—–])\s*(?:скажи(?:те)?|выбери(?:те)?|уточни(?:те)?|подтверди(?:те)?|пришли(?:те)?|скинь(?:те)?|"
    r"дай(?:те)?\s+знать|напиши(?:те)?\s*,?\s*(?:какой|что|если|куда)|нужен\s+твой\s+ответ|жду\s+(?:подтверждения|ответа|отмашки)|"
    r"какой\s+вариант\s+(?:выбираем|предпочитаешь|оставляем|берём)|согласуй(?:те)?|проверь\s+и\s+скажи|"
    r"let\s+me\s+know|please\s+confirm|which\s+option|tell\s+me\s+which)[^\n]{0,140}$)",
    re.I,
)

# RULE 3.1.3: Forbidden intent-only endings ("Приступаю", "Начинаю работу", "Сейчас сделаю") without execution in the same turn.
FORBIDDEN_INTENT_ONLY_END_RE = re.compile(
    r"(?:^|[\n.!;—–])\s*(?:приступаю(?:\s+к\s+[^\n.!?]{1,50})?|начинаю\s+работу(?:\s+над\s+[^\n.!?]{1,50})?|"
    r"сейчас\s+(?:сделаю|проверю|начну|выполню|соберу|запущу)(?:\s+[^\n.!?]{1,40})?)[.!…]*\s*$",
    re.I,
)


# Wave 3: bounded /goal continuation gate (state shared with pre-tool-workflow-hook.py)
MAX_GOAL_CONTINUES = 3
GOAL_TAIL_CHARS = 4000  # the /goal gate looks for `☐` / `⏸` in the whole final answer, not only its last 600 chars
NATIVE_GOAL_MARKERS = ("until the specified goal is completely finished", "until the goal is fully achieved")
GOAL_SLASH_RE = re.compile(r"(?:^\s*(?:/(?:boost|teamwork|grill[-_]me|plan|schedule)\s+)*/goal(?=\s|$)|(?<!\S)/goal\s*$)", re.I)
# Russian marathon cues (Track W3-A `is_goal` cues; `доведи` takes up to 3 words before `до`)
GOAL_MARATHON_FALLBACK_RE = re.compile(
    r"доведи\s+(?:[^\s.!?]+\s+){0,3}?до\s+(?:конца|зел[её]н\w*|победного|идеала|полного\s+исправления|"
    r"100\s?%|рабочего\s+состояния)|"
    r"(?:пока|до\s+тех\s+пор\s+пока)\s+[^\n.!?]{0,80}?(?:тест\w*|сборк\w*|билд\w*|линтер\w*|проверк\w*|"
    r"вс[её])\s+не\s+(?:позелене\w*|пройд\w*|заработа\w*|исправ\w*|почин\w*|будут\s+зел[её]н\w*)|"
    r"не\s+останавливайся\s+(?:пока|до\b|раньше)|"
    r"автономно\s+в\s+несколько\s+волн|гоняй\s+волны\s+по\s+таймерам|"
    r"работай\s+автономно[^\n.!?]{0,60}?до\s+полного",
    re.I,
)
GOAL_OWNER_BLOCKER_RE = re.compile(r"⏸|за\s+владельцем\s*:", re.I)
UNCHECKED_TASK_RE = re.compile(r"(?:^|\n)\s*(?:☐|- \[ \])\s+\S")


def _transcript_file(conv_id: str, transcript_path_str: str) -> Path | None:
    """The chat's compact transcript: the payload's `transcriptPath`, else the brain folder of `conv_id`."""
    cands: list[Path] = []
    if transcript_path_str:
        cands.append(Path(transcript_path_str))
    if conv_id:
        cands.append(HOME / ".gemini" / "antigravity" / "brain" / conv_id / ".system_generated" / "logs" / "transcript.jsonl")
    for cand in cands:
        try:
            if cand.is_file():
                return cand
        except OSError:
            continue
    return None


def _read_tail(fh: Any, size: int, window: int) -> tuple[bytes, int]:
    """(complete lines of the last `window` bytes up to `size`, start offset); a line cut by the seek is dropped."""
    start = max(0, size - window)
    fh.seek(start)
    data = fh.read(size - start)
    if start:
        nl = data.find(b"\n")
        data = data[nl + 1 :] if nl >= 0 else b""
    return data, start


def _extract_last_assistant_tail(conv_id: str, transcript_path_str: str, max_chars: int = 600) -> tuple[str, int]:
    """Return (last_assistant_text_tail, assistant_tool_calls_in_last_step) from transcript.jsonl (<3 ms).

    `max_chars` only widens the returned tail: `detect_agent_handoff` reads its last 320 chars and the intent-only
    check needs `len(tail) < 420`, so both see the same thing at 600 or 4000. v6.9: a 512 KB second window when the
    last 32 KB hold no assistant text (a final answer longer than 32 KB)."""
    tr_file = _transcript_file(conv_id, transcript_path_str)
    if tr_file is None:
        return "", 0
    try:
        size = tr_file.stat().st_size
        with tr_file.open("rb") as fh:
            for window in TAIL_WINDOWS[:2]:
                data, start = _read_tail(fh, size, window)
                for ln in reversed(data.decode("utf-8", errors="ignore").splitlines()):
                    if '"PLANNER_RESPONSE"' in ln or '"MODEL"' in ln:
                        try:
                            obj = json.loads(ln)
                            if obj.get("type") == "PLANNER_RESPONSE" or obj.get("source") == "MODEL":
                                txt = str(obj.get("content") or "").strip()
                                tcalls = len(obj.get("tool_calls") or [])
                                if txt:
                                    return txt[-max_chars:], tcalls
                        except Exception:
                            continue
                if start == 0:
                    break
    except Exception:
        pass
    return "", 0


def _last_owner_step(data: bytes) -> dict[str, Any] | None:
    """The newest genuine owner step (USER_INPUT / USER_EXPLICIT) among the complete lines of `data`.

    Byte-level `rfind` for the markers (C speed on 4 MB), then the line is checked from its START: a tool output that
    merely quotes "USER_INPUT" (this hook's own source, a log) is skipped as a whole line."""
    end = len(data)
    for _ in range(MAX_OWNER_CANDIDATES):
        hit = max(data.rfind(b'"USER_EXPLICIT"', 0, end), data.rfind(b'"USER_INPUT"', 0, end))
        if hit < 0:
            return None
        ls = data.rfind(b"\n", 0, hit) + 1
        end = ls  # the next candidate is on an earlier line, whatever this one turns out to be
        if not OWNER_LINE_PREFIX_RE.match(data, ls):
            continue
        le = data.find(b"\n", hit)
        try:
            obj = json.loads(data[ls : le if le >= 0 else len(data)].decode("utf-8", errors="replace"))
        except ValueError:
            continue  # still being written
        if isinstance(obj, dict) and (obj.get("type") == "USER_INPUT" or obj.get("source") == "USER_EXPLICIT"):
            return obj
    return None


def _load_full_step(tr_file: Path, step_idx: int) -> dict[str, Any] | None:
    """The untruncated copy of one step from the sibling transcript_full.jsonl (matched on the `step_index` prefix).
    Two windows only (256 KB, 4 MB): the Stop hook stays fast and falls back to the compact text beyond that."""
    full = tr_file.with_name(FULL_TRANSCRIPT_NAME)
    if step_idx < 0 or full == tr_file or not full.is_file():
        return None
    needles = (b'{"step_index":%d,' % step_idx, b'{"step_index": %d,' % step_idx)
    try:
        size = full.stat().st_size
        with full.open("rb") as fh:
            for window in FULL_TAIL_WINDOWS[:2]:
                start = max(0, size - window)
                fh.seek(start)
                data = fh.read(size - start)
                for needle in needles:
                    pos = data.rfind(b"\n" + needle)
                    if pos >= 0:
                        pos += 1
                    elif start == 0 and data.startswith(needle):
                        pos = 0
                    else:
                        continue
                    end = data.find(b"\n", pos)
                    obj = json.loads(data[pos : end if end >= 0 else len(data)].decode("utf-8", errors="replace"))
                    if isinstance(obj, dict) and int(obj.get("step_index", -1)) == step_idx:
                        return obj
                    return None
                if start == 0:
                    break
    except Exception:
        return None
    return None


def _scan_owner_turn(tr_file: Path | None) -> dict[str, Any]:
    """Newest owner turn of a transcript.

    -> {"step", "text" (full text when truncated: for the classifier), "key_text" (the compact step's own text:
    identical at every Stop of the turn, so the turn key never drifts), "source", "subagent_session"}.
    A 64 KB head probe settles the session kind first: an owner chat always opens with USER_INPUT at step 0, an
    Antigravity SDK subagent session never contains one and opens with `[Message] timestamp=... sender=<parent>`
    (1,237 of 1,350 transcripts on 2026-11-18, none misclassified). Owner chats get the expanding tail scan."""
    turn: dict[str, Any] = {"step": -1, "text": "", "key_text": "", "source": "", "subagent_session": False}
    if tr_file is None:
        return turn
    try:
        size = tr_file.stat().st_size
        with tr_file.open("rb") as fh:
            head = fh.read(min(size, HEAD_PROBE_BYTES))
            if not OWNER_LINE_HEAD_RE.search(head):
                if SUBAGENT_SESSION_MARK in head:
                    turn["subagent_session"] = True
                    turn["source"] = "subagent_session"
                if size <= HEAD_PROBE_BYTES or turn["subagent_session"]:
                    return turn
            for window in TAIL_WINDOWS:
                data, start = _read_tail(fh, size, window)
                obj = _last_owner_step(data)
                if obj is not None:
                    step = int(obj.get("step_index", -1))
                    raw = str(obj.get("content", ""))
                    turn["step"], turn["source"] = step, f"transcript_tail_{window // 1024}k"
                    turn["key_text"] = turn["text"] = _clean_user_input(raw, max_len=600)
                    if "content" in (obj.get("truncated_fields") or []) or TRUNC_MARK_RE.search(raw):
                        full = _load_full_step(tr_file, step)
                        full_txt = _clean_user_input(str((full or {}).get("content", "")), max_len=600)
                        if full_txt:
                            turn["text"] = full_txt
                    return turn
                if start == 0:
                    break
    except Exception as exc:
        _log_err(f"owner_turn_scan: {exc}")
    return turn


def _resolve_user_turn(conv_id: str, transcript_path_str: str, telem: dict[str, Any]) -> dict[str, Any]:
    """The turn this Stop belongs to: the transcript first, then the telemetry the PreInvocation hook wrote at the
    start of the turn (`user_step_idx`, `user_text` / `intent_text`) when the owner step is beyond the 4 MB window."""
    turn = _scan_owner_turn(_transcript_file(conv_id, transcript_path_str))
    if turn["step"] < 0 and not turn["subagent_session"]:
        try:
            t_step = int(telem.get("user_step_idx", -1))
        except (TypeError, ValueError):
            t_step = -1
        t_text = _clean_user_input(str(telem.get("user_text") or telem.get("intent_text") or ""), max_len=600)
        if t_step >= 0 or t_text:
            turn.update(step=t_step, text=t_text, key_text=t_text, source="telemetry")
    return turn


def _turn_key(conv_id: str, step_idx: int, key_text: str) -> str:
    """`<conv>:<step>:<md5(text)[:10]>`; "" when the turn is unknown (no step and no text): such a turn is never
    claimed — the old code wrote `<conv>:-1:d41d8cd98f`, one key that silently locked the whole conversation out."""
    if step_idx < 0 and not (key_text or "").strip():
        return ""
    import hashlib

    return f"{conv_id}:{step_idx}:{hashlib.md5((key_text or '').encode('utf-8', errors='ignore')).hexdigest()[:10]}"


def detect_agent_handoff(assistant_tail: str) -> dict[str, Any]:
    """Detect whether the agent is handing off to the human (question '?' OR imperative request)."""
    tail = (assistant_tail or "").strip()
    if not tail:
        return {"is_handoff": False, "kind": "none"}
    last_chunk = tail[-320:]
    has_q = "?" in last_chunk
    has_imp = bool(AGENT_HANDOFF_IMPERATIVE_RE.search(last_chunk))
    is_intent_only = bool(FORBIDDEN_INTENT_ONLY_END_RE.search(last_chunk)) and len(tail) < 420
    return {
        "is_handoff": has_q or has_imp,
        "kind": "question_mark" if has_q else ("imperative_request" if has_imp else "statement"),
        "is_forbidden_intent_only": is_intent_only,
    }

_SYS_PREFIX_RE = re.compile(r"The following is a <SYSTEM_MESSAGE> not actually sent by the user\.[^\n]*")
_WRAP_TOKEN_RE = re.compile(
    r"<(/?)(USER_REQUEST|ADDITIONAL_METADATA|USER_SETTINGS_CHANGE|SYSTEM_MESSAGE|CONTEXT_SUMMARY|EPHEMERAL_MESSAGE)>"
    r"|\n?<truncated \d+ bytes>\n?"
)
_GENERIC_BLOCK_RE = re.compile(
    r"(?m)^[ \t]*<((?!USER_REQUEST>)[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)>[ \t]*\n.*?\n[ \t]*</\1>[ \t]*$", re.S
)
_REQUEST_SPLIT_RE = re.compile(r"(<USER_REQUEST>.*?</USER_REQUEST>)", re.S)


def _clean_user_input(raw: str, max_len: int = 600) -> str:
    """User text without Antigravity wrappers; `<USER_SETTINGS_CHANGE>` ("The user has changed setting `Model
    Selection`...", 4.5% of user turns) used to leak into the learning-signal query and the FTS index.

    v6.4-w2: same state machine as the PreInvocation hook `_clean_user_content` (a test keeps the copies identical):
    unclosed / orphaned wrappers around a `<truncated N bytes>` cut are dropped too; tags typed inside the request stay.
    """
    if not raw:
        return ""
    s = _SYS_PREFIX_RE.sub("", raw)
    if "<" in s:
        if "_" in s:
            s = "".join(p if p.startswith("<USER_REQUEST>") else _GENERIC_BLOCK_RE.sub("", p) for p in _REQUEST_SPLIT_RE.split(s))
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
            if name is None:  # `<truncated N bytes>`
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
        s = "".join(out)
    return " ".join(s.strip().split())[:max_len]


LOCK_TIMEOUT_S = 0.2  # lock wait cap; on timeout the merge-save of this gate's own fields still runs (logged)


def _lock(path: str):
    """Exclusive inter-process lock on `<path>.lock`: a msvcrt byte-range lock polled for up to LOCK_TIMEOUT_S; the
    OS drops it when the holder exits, so a killed hook never leaves a stale lock. -> the fd, or None on timeout /
    error: the hook never hangs on it (fail-open). (Same copy in the PreToolUse / PostToolUse / Stop hooks.)"""
    try:
        import msvcrt

        fd = os.open(path + ".lock", os.O_RDWR | os.O_CREAT)
    except (ImportError, OSError):
        return None
    deadline = time.monotonic() + LOCK_TIMEOUT_S
    while True:
        try:
            os.lseek(fd, 0, 0)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return fd
        except OSError:
            if time.monotonic() >= deadline:
                os.close(fd)
                return None
            time.sleep(0.005)


def _unlock(fd) -> None:
    if fd is not None:
        try:
            import msvcrt

            os.lseek(fd, 0, 0)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except (ImportError, OSError):
            pass
        os.close(fd)


def _read_json_dict(path: Path) -> dict[str, Any]:
    """The JSON object in `path`; {} when missing / not an object / still unparsable after two re-reads 10 ms apart
    (a non-atomic writer may be mid-write). A file that stays unopenable (sharing violation during another process's
    replace or an antivirus scan) raises: a merge-save must never restart from an empty state."""
    for attempt in range(3):
        try:
            obj = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
            return obj if isinstance(obj, dict) else {}
        except FileNotFoundError:
            return {}
        except OSError:
            if attempt == 2:
                raise
        except ValueError:
            pass
        if attempt < 2:
            time.sleep(0.01)
    return {}


def _atomic_write_text(path: Path, data: str) -> bool:
    """Strict temp file + `os.replace` (never truncates target on sharing violation / ENOSPC)."""
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(data, encoding="utf-8")
        for attempt in range(6):
            try:
                os.replace(tmp, path)
                return True
            except PermissionError:
                if attempt == 5:
                    raise
                time.sleep(0.005 * (attempt + 1))
    except OSError:
        return False
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
    return False


def _claim_gated_turn(turn_key: str, entry: dict[str, Any]) -> bool:
    """Atomically check-and-claim `turn_key` under `GATED_TURNS_FILE` lock (fixes Astra R5 check-then-act race).
    Returns True iff THIS process is the first claimant AND persisted the claim; fails open (False) otherwise.
    v6.9: an unknown turn ("" / `:-1:d41d8cd98f`) is never claimed, and poisoned keys found in the file are dropped."""
    if not turn_key or turn_key.endswith(POISONED_KEY_SUFFIX):
        return False
    fd = _lock(str(GATED_TURNS_FILE))
    if fd is None:
        return False
    try:
        merged = _read_json_dict(GATED_TURNS_FILE)
        if turn_key in merged:
            return False
        for k in [k for k in merged if k.endswith(POISONED_KEY_SUFFIX)]:
            merged.pop(k, None)
        if len(merged) > 100:
            for k in list(merged)[: len(merged) - 70]:
                if k != turn_key:
                    merged.pop(k, None)
        merged[turn_key] = entry
        return _atomic_write_text(GATED_TURNS_FILE, json.dumps(merged, ensure_ascii=False))
    finally:
        _unlock(fd)


def purge_poisoned_gated_turns() -> dict[str, Any]:
    """Remove every `<conv>:-1:d41d8cd98f` key (unknown step + empty text) from `stop_gated_turns.json`, under the
    same lock and atomic replace as a claim. CLI: `stop-learning-gate-hook.py --purge-poisoned`."""
    fd = _lock(str(GATED_TURNS_FILE))
    if fd is None:
        return {"ok": False, "error": "lock_timeout"}
    try:
        merged = _read_json_dict(GATED_TURNS_FILE)
        bad = [k for k in merged if k.endswith(POISONED_KEY_SUFFIX)]
        for k in bad:
            merged.pop(k, None)
        ok = (not bad) or _atomic_write_text(GATED_TURNS_FILE, json.dumps(merged, ensure_ascii=False))
        return {"ok": bool(ok), "removed": len(bad), "remaining": len(merged), "file": str(GATED_TURNS_FILE)}
    finally:
        _unlock(fd)


# ------------------------------------------------------------------ Wave 3: bounded /goal continuation gate
def _truthy(v: Any, default: bool = True) -> bool:
    if v is None:
        return default
    if isinstance(v, str):
        return v.strip().lower() not in ("", "false", "0", "no")
    return bool(v)


def _fnv1a(text: str) -> str:
    """Stable 48-bit FNV-1a hex of a turn text (same function in pre-tool-workflow-hook.py)."""
    h = 0xCBF29CE484222325
    for b in text.encode("utf-8", "ignore"):
        h = ((h ^ b) * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return f"{h:016x}"[:12]


def _goal_turn_key(telem: dict[str, Any], user_text: str) -> str:
    """Same key as pre-tool-workflow-hook.py: `s<user_step_idx>`, else a hash of the owner text, else "" (unknown)."""
    try:
        step = int(telem.get("user_step_idx", -1))
    except (TypeError, ValueError):
        step = -1
    if step >= 0:
        return f"s{step}"
    txt = " ".join((user_text or "").split())[:600]
    return f"h{_fnv1a(txt)}" if txt else ""


def _as_int(v: Any) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def _load_goal_state(path: Path, conv_id: str, turn_key: str, step_idx: int) -> dict[str, Any]:
    """This turn's goal state; a new user turn (other `turn_key`) starts from zero."""
    gs = _read_json_dict(path)
    if not gs or (turn_key and gs.get("turn_key") != turn_key):
        gs = {
            "conv_id": conv_id,
            "turn_key": turn_key,
            "user_step_idx": step_idx,
            "active": False,
            "activated_by": "",
            "subagents_spawned": 0,
            "rewritten_self_count": 0,
            "kill_attempts": 0,
            "kill_denied_once": {},
            "goal_continues": 0,
        }
    return gs


def _save_goal_state(path: Path, gs: dict[str, Any]) -> bool:
    """Write this gate's own fields (`goal_continues`, `active`) into the goal state AS IT IS NOW: the PreToolUse
    hook's counters (`subagents_spawned`, `rewritten_self_count`, `kill_attempts`, `kill_denied_once`) written
    meanwhile are never rolled back. The caller holds the file lock. Returns True iff durable commit succeeded."""
    try:
        cur = _read_json_dict(path)
    except OSError as exc:
        _log_err(f"goal_state read failed: {exc}")
        return False
    if cur and cur.get("turn_key") == gs.get("turn_key"):
        cur["goal_continues"] = max(_as_int(cur.get("goal_continues")), _as_int(gs.get("goal_continues")))
        if gs.get("active") and not cur.get("active"):
            cur["active"], cur["activated_by"] = True, gs.get("activated_by", "")
        gs = cur
    gs["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    return _atomic_write_text(path, json.dumps(gs, ensure_ascii=False))


def _goal_activation(telem: dict[str, Any], user_text: str, raw_last_user: str, gs: dict[str, Any]) -> str:
    """How /goal is on for this turn ("" = it is not)."""
    raw_wf = telem.get("workflow_modes")
    wf: dict[str, Any] = raw_wf if isinstance(raw_wf, dict) else {}
    if wf.get("is_goal"):
        return "telemetry"
    clean_full_user = _clean_user_input(raw_last_user, max_len=len(raw_last_user)) if raw_last_user else ""
    if GOAL_SLASH_RE.search(user_text or "") or GOAL_SLASH_RE.search(clean_full_user):
        return "slash"
    low = (raw_last_user or "").lower()
    if any(m in low for m in NATIVE_GOAL_MARKERS):
        return "native_goal"
    # the router's verdict wins when it gave one: it reads the owner's own words, never a forwarded post
    if "is_goal" not in wf and GOAL_MARATHON_FALLBACK_RE.search(user_text or ""):
        return "marathon_cue"
    return "goal_state" if gs.get("active") else ""


def _goal_gate_reason(telem: dict[str, Any], gs: dict[str, Any], asst_tail: str) -> str:
    """Continue-reason of the bounded /goal gate ("" = let the turn stop); counts the continuation in `gs`."""
    if GOAL_OWNER_BLOCKER_RE.search(asst_tail):
        return ""  # an external blocker is marked: the owner has to act
    if int(telem.get("mutating_actions", 0) or 0) == 0 and detect_agent_handoff(asst_tail).get("is_handoff"):
        return ""  # a clarifying question before any change: a genuine owner decision
    why: list[str] = []
    if telem.get("last_verification_failed"):
        why.append("последний прогон тестов/сборки завершился ошибкой")
    if telem.get("last_tool_failed"):
        why.append("последний вызов инструмента упал с ошибкой и не был исправлен")
    if int(telem.get("code_mutations_since_verify", 0) or 0) > 0:
        why.append("внесены правки в код без запуска внешней проверки (pytest / build / selftest)")
    if UNCHECKED_TASK_RE.search(asst_tail):
        why.append("в живом списке задач остались незавершённые пункты (☐ / - [ ])")
    done = int(gs.get("goal_continues", 0) or 0)
    if not why or done >= MAX_GOAL_CONTINUES:
        return ""
    k = done + 1
    gs["goal_continues"] = k
    return (
        f"[🏁 GOAL MODE GATE · продолжение {k}/{MAX_GOAL_CONTINUES}] Активен режим /goal, но {'; '.join(why)}. "
        "Доведи задачу до зелёной проверки внешнего оракула (или явно пометь внешний блокер `⏸ за владельцем:`), "
        "прежде чем завершать ход!"
    )


DEGRADED_LOG = STATE_DIR / "degraded.jsonl"
SUBAGENT_PROMPT_MARKERS = (
    "[РЕЖИМ СУБПОДРЯДЧИКА",
    "[STRICT READ-ONLY",
    "[ЛИСТОВОЙ ПОДАГЕНТ",
    "You are a subagent",
    "[Message] timestamp=",
)


def _log_err(msg: str) -> None:
    ts = time.strftime("%Y-%m-%dT%H:%M:%S")
    try:
        TMP_DIR.mkdir(parents=True, exist_ok=True)
        with HOOK_ERR_LOG.open("a", encoding="utf-8") as fh:
            fh.write(f"[{ts}] stop-gate: {msg}\n")
    except Exception:
        pass
    try:
        DEGRADED_LOG.parent.mkdir(parents=True, exist_ok=True)
        with DEGRADED_LOG.open("a", encoding="utf-8") as dfh:
            dfh.write(json.dumps({"ts": ts, "component": "stop-learning-gate-hook", "error": msg}, ensure_ascii=False) + "\n")
    except Exception:
        pass


# ------------------------------------------------------------------ v6.6: Auto-Trajectory Extraction Gate
def _recovered_failures(telem: dict[str, Any]) -> list[dict[str, Any]]:
    """Session failures (`traj_failures`, written by the PostToolUse hook) that a LATER successful step followed."""
    try:
        last_ok = int(telem.get("traj_last_ok_step", -1))
    except (TypeError, ValueError):
        return []
    out: list[dict[str, Any]] = []
    for f in telem.get("traj_failures") or []:
        if not isinstance(f, dict):
            continue
        try:
            st = int(f.get("step", -1))
        except (TypeError, ValueError):
            continue
        if 0 <= st < last_ok:
            out.append({"step": st, "tool": str(f.get("tool", ""))[:60], "err": str(f.get("err", ""))[:160]})
    return out[-12:]


def _trajectory_gate_reason(
    payload: dict[str, Any], conv_id: str, safe_cid: str, telem_file: Path, turn_key: str
) -> str:
    """One soft reminder per session to record the rejected hypotheses ("" = stay silent, the default).

    Fires only on a fully idle stop that no Stop hook is already continuing, when the session has
    >= TRAJ_MIN_RECOVERED_FAILURES tool errors followed by a later success, no `remember --type trajectory` call was
    seen and the gate has not fired yet. Once-guards: the telemetry flag `traj_gate_fired` (set under the telemetry
    lock), the draft file itself and the once-per-user-turn claim shared with the other gates. Fail-open."""
    try:
        if payload.get("fullyIdle") is not True or _truthy(payload.get("continuationActive"), default=False):
            return ""
        if not conv_id or not safe_cid or safe_cid == "anon":
            return ""
        telem = _read_json_dict(telem_file)
        if not telem or telem.get("traj_gate_fired") or telem.get("traj_remember_seen"):
            return ""
        if len(_recovered_failures(telem)) < TRAJ_MIN_RECOVERED_FAILURES:
            return ""
        draft = TRAJ_DRAFTS_DIR / f"{safe_cid[:80]}.json"
        if draft.exists():
            return ""
        ts = time.strftime("%Y-%m-%dT%H:%M:%S")
        if not _claim_gated_turn(turn_key, {"ts": ts, "signal": "auto_trajectory_gate", "prob": 1.0}):
            return ""
        fd = _lock(str(telem_file))
        if fd is None:
            return ""
        try:
            cur = _read_json_dict(telem_file)
            failures = _recovered_failures(cur)
            if (
                cur.get("traj_gate_fired")
                or cur.get("traj_remember_seen")
                or len(failures) < TRAJ_MIN_RECOVERED_FAILURES
                or draft.exists()
            ):
                return ""
            hint = (
                "Запиши траекторию: симптом, проверенные и отброшенные гипотезы, решение — "
                '`@bridge remember --type trajectory --slug trajectory-... --description "<симптом>" --content-file <файл.md>`'
                "(Layer 4; перед этим `trajectory.py ruled-out \"<симптом>\"`)."
            )
            TRAJ_DRAFTS_DIR.mkdir(parents=True, exist_ok=True)
            body = {"conv_id": conv_id, "created_at": ts, "failures": failures, "hint": hint}
            if not _atomic_write_text(draft, json.dumps(body, ensure_ascii=False, indent=1)):
                return ""
            cur["traj_gate_fired"], cur["traj_gate_fired_at"] = True, ts
            _atomic_write_text(telem_file, json.dumps(cur, ensure_ascii=False))  # the draft is the durable once-mark
        finally:
            _unlock(fd)
        return (
            f"[AUTO-TRAJECTORY · мягкое напоминание, один раз за сессию] В этой сессии {len(failures)} сбоя(ев) "
            "инструментов были обойдены последующими успешными шагами, а траектория не записана. Если разбор был "
            "нетривиальным, сохрани отброшенные гипотезы через "
            '`@bridge remember --type trajectory --slug trajectory-... --description "<симптом>" --content-file <файл.md>`'
            f'(Layer 4; сверка: `python "{Path.home().as_posix()}/.claude/scripts/trajectory.py" ruled-out "<симптом>"`). '
            f"Черновик со списком сбоев: `{draft}`. Если записывать нечего — просто заверши ход."
        )
    except Exception as exc:
        _log_err(f"trajectory_gate: {exc}")
        return ""


def _sync_single_conversation_fts5(conv_id: str, transcript_path_str: str) -> None:
    """Fast ~10ms incremental FTS5 update using byte-offset checkpoints (fts_sync_state)."""
    if not conv_id:
        return
    db_path = AGY_CHATS_DB
    if not db_path.is_file():
        if db_path == _CHATS_DB_PRIMARY and _CHATS_DB_FALLBACK.is_file():
            db_path = _CHATS_DB_FALLBACK
        else:
            return
    tr_file = Path(transcript_path_str) if transcript_path_str else (
        HOME / ".gemini" / "antigravity" / "brain" / conv_id / ".system_generated" / "logs" / "transcript.jsonl"
    )
    if not tr_file.is_file():
        return
    import sqlite3

    con: Any = None
    try:
        st = tr_file.stat()
        mt = round(st.st_mtime, 2)
        fsize = int(st.st_size)
        con = sqlite3.connect(str(db_path), timeout=4.0)
        con.execute("PRAGMA journal_mode=WAL;")
        con.execute("PRAGMA busy_timeout=4000;")
        con.execute(
            "CREATE TABLE IF NOT EXISTS fts_sync_state ("
            "conv_id TEXT PRIMARY KEY, last_byte_offset INTEGER, last_step_index INTEGER, file_size INTEGER)"
        )
        row = con.execute(
            "SELECT mtime, title, first_at, step_count FROM agy_conversations WHERE conv_id = ?",
            (conv_id,),
        ).fetchone()
        chk = con.execute(
            "SELECT last_byte_offset, last_step_index, file_size FROM fts_sync_state WHERE conv_id = ?",
            (conv_id,),
        ).fetchone()

        # v6.9: a sync that has to skip bytes (128 KB budget) leaves a gap only the full re-index can fill. Such a
        # conversation gets `agy_conversations.mtime = 0.0` (sticky until `unified_memory_engine.py sync` rewrites the
        # real mtime): the bulk sync re-indexes every conversation whose stored mtime differs from the transcript's.
        gap = False
        chk_offset = int(chk[0] or 0) if chk is not None else None
        if chk is not None:
            last_offset = int(chk[0] or 0)
            last_indexed_step = int(chk[1] if chk[1] is not None else -1)
            prev_fsize = int(chk[2] or 0)
            if fsize == prev_fsize and last_offset == fsize:
                return
            if fsize < last_offset:
                last_offset = max(0, fsize - 131072)
                last_indexed_step = -1
                gap = last_offset > 0
            elif fsize - last_offset > 131072:
                # Real-time Stop hook budget (<25ms): never parse >128 KB in the synchronous hook path
                last_offset = fsize - 131072
                gap = True
        else:
            if row and row[3] is not None and int(row[3]) > 0:
                last_indexed_step = int(row[3]) - 1
            else:
                last_indexed_step = -1
            last_offset = max(0, fsize - 131072)
            gap = last_offset > 0 and not (row and row[3] is not None and int(row[3]) > 0)

        # v6.4-w2: the checkpointed offset sits right AFTER a newline, i.e. on the first byte of the next step. The old
        # code dropped "the partial first line" unconditionally, so every incremental sync lost the first new step —
        # usually the owner's USER_INPUT (471 interior gaps among 2,079 user steps of 78 synced chats, 2026-11-10).
        # Only an offset in the middle of a line (first sync / >128 KB catch-up) skips up to the next newline.
        at_line_start = last_offset == 0
        with tr_file.open("rb") as fh:
            if last_offset > 0:
                fh.seek(last_offset - 1)
                at_line_start = fh.read(1) == b"\n"
            fh.seek(last_offset)
            raw_chunk = fh.read(131072)

        if not raw_chunk:
            return

        if not at_line_start:
            first_nl = raw_chunk.find(b"\n")
            if first_nl >= 0:
                raw_chunk = raw_chunk[first_nl + 1 :]
                last_offset += first_nl + 1

        last_nl = raw_chunk.rfind(b"\n")
        if last_nl >= 0:
            complete_bytes = raw_chunk[: last_nl + 1]
            new_byte_offset = last_offset + last_nl + 1
        elif len(raw_chunk) < 131072:
            return  # only a line still being written: index it once it is complete
        else:
            complete_bytes = raw_chunk  # a single >128 KB line: skip past it
            new_byte_offset = last_offset + len(raw_chunk)

        lines = complete_bytes.decode("utf-8", errors="ignore").split("\n")

        new_rows: list[tuple[str, int, str, str, str]] = []
        title = str(row[1]) if row and row[1] else ""
        first_at = str(row[2]) if row and row[2] else ""
        last_at = ""
        max_seen_step = max(0, last_indexed_step)

        for ln in lines:
            ln = ln.strip()
            if not ln:
                continue
            try:
                obj = json.loads(ln)
            except Exception:
                continue
            s_idx = int(obj.get("step_index", max_seen_step + 1))
            if s_idx > max_seen_step:
                max_seen_step = s_idx
            if s_idx <= last_indexed_step:
                continue
            created = str(obj.get("created_at", ""))
            if created:
                if not first_at:
                    first_at = created
                last_at = created
            stype = str(obj.get("type", ""))
            src = str(obj.get("source", ""))
            role = "user" if (stype == "USER_INPUT" or src == "USER_EXPLICIT") else (
                "assistant" if (stype == "PLANNER_RESPONSE" or src == "MODEL") else ""
            )
            if not role:
                continue
            content = str(obj.get("content", ""))
            # wrappers exist only in user turns; an assistant text that merely mentions a tag is indexed verbatim
            raw_c = _clean_user_input(content, max_len=3500) if role == "user" else " ".join(content.split())[:3500]
            if len(raw_c) < 4:
                continue
            if role == "user" and not title:
                title = raw_c[:140]
            if role:
                new_rows.append((conv_id, s_idx, role, created, raw_c[:3500]))

        # v6.9: take the write lock up front (busy_timeout applies; a deferred BEGIN that upgrades later can fail with
        # SQLITE_BUSY at once), then re-check the checkpoint under it: if `unified_memory_engine.py sync` or another
        # Stop hook advanced it meanwhile, these rows are already indexed -> write nothing (no duplicates).
        con.execute("BEGIN IMMEDIATE")
        cur_chk = con.execute("SELECT last_byte_offset FROM fts_sync_state WHERE conv_id = ?", (conv_id,)).fetchone()
        if (int(cur_chk[0] or 0) if cur_chk is not None else None) != chk_offset:
            con.rollback()
            return
        if new_rows:
            con.executemany("INSERT INTO agy_messages_fts VALUES (?,?,?,?,?)", new_rows)
        con.execute(
            "INSERT OR REPLACE INTO fts_sync_state VALUES (?,?,?,?)",
            (conv_id, new_byte_offset, max_seen_step, fsize),
        )
        gap_pending = bool(row) and row[0] is not None and float(row[0] or 0.0) == 0.0
        if new_rows or not row or gap:
            con.execute(
                "INSERT OR REPLACE INTO agy_conversations VALUES (?,?,?,?,?,?,?)",
                (
                    conv_id,
                    title or f"AGY {conv_id[:8]}",
                    0.0 if (gap or gap_pending) else mt,
                    max_seen_step + 1,
                    first_at,
                    last_at,
                    tr_file.as_posix(),
                ),
            )
        con.commit()
    except sqlite3.OperationalError as exc:
        if "locked" in str(exc).lower() or "busy" in str(exc).lower():
            return  # concurrent Stop hook or bulk sync holds agy_chats.db; skip cleanly without degraded log spam
        _log_err(f"fts5_sync: {exc}")
    except Exception as exc:
        _log_err(f"fts5_sync: {exc}")
    finally:
        if con is not None:
            try:
                con.close()  # every path, incl. "database is locked" mid-transaction (rolled back, lock released)
            except Exception:
                pass


def main() -> int:
    if "--purge-poisoned" in sys.argv[1:]:  # maintenance CLI, not a hook call
        print(json.dumps(purge_poisoned_gated_turns(), ensure_ascii=False))
        return 0
    try:
        if hasattr(sys.stdin, "reconfigure"):
            sys.stdin.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        raw_in = sys.stdin.read()
        if not raw_in.strip():
            print(json.dumps({"decision": "stop"}))
            return 0
        payload: dict[str, Any] = json.loads(raw_in)
    except Exception:
        print(json.dumps({"decision": "stop"}))
        return 0

    try:
        conv_id = str(payload.get("conversationId", "")).strip()
        tr_path = str(payload.get("transcriptPath", "")).strip()
        term_reason = str(payload.get("terminationReason", "")).strip()
        if term_reason != "NO_TOOL_CALL" or not _truthy(payload.get("fullyIdle", True)):
            _sync_single_conversation_fts5(conv_id, tr_path)
            print(json.dumps({"decision": "stop"}))
            return 0
        last_user = _clean_user_input(str(payload.get("lastUserInput", "")), max_len=600)

        TMP_DIR.mkdir(parents=True, exist_ok=True)
        safe_cid = _safe_cid(conv_id)
        telem_file = TMP_DIR / f"turn_telemetry_{safe_cid}.json"
        telem: dict[str, Any] = {}
        if telem_file.is_file():
            try:
                loaded = json.loads(telem_file.read_text(encoding="utf-8", errors="ignore"))
                if isinstance(loaded, dict):
                    telem = loaded
            except Exception:
                telem = {}

        # v6.9 (M3): the turn comes from the transcript itself (expanding tail windows + transcript_full), the
        # telemetry is only the fallback; an SDK subagent session (no USER_INPUT at all) is recognised as such.
        turn = _resolve_user_turn(conv_id, tr_path, telem)
        step_idx = int(turn["step"])
        user_text = last_user or str(turn["text"])
        turn_key = _turn_key(conv_id, step_idx, last_user or str(turn["key_text"]))

        gated_map = _read_json_dict(GATED_TURNS_FILE)

        raw_last_user = str(payload.get("lastUserInput", ""))
        is_subagent_prompt = bool(turn["subagent_session"]) or any(
            m in raw_last_user or m in user_text for m in SUBAGENT_PROMPT_MARKERS
        )

        # WAVE 3 /goal GATE: its own bounded counter (MAX_GOAL_CONTINUES per user turn), checked BEFORE the
        # once-per-turn learning gates. `fullyIdle=false`: a background task / subagent is still running and
        # Reactive Wakeup resumes the agent by itself, so the stop is never forced to continue then.
        asst: tuple[str, int] | None = None
        if not is_subagent_prompt and _truthy(payload.get("fullyIdle", True)):
            gs_file = TMP_DIR / f"goal_state_{safe_cid}.json"
            goal_reason = ""
            lock_fd = _lock(str(gs_file))  # the same lock as the PreToolUse hook's merge-writes
            if lock_fd is None:
                _log_err("goal_state lock timeout: skipping unlocked goal_state evaluation (fail-open)")
            else:
                try:
                    gs = _load_goal_state(gs_file, conv_id, _goal_turn_key(telem, user_text), step_idx)
                    how = _goal_activation(telem, user_text, raw_last_user, gs)
                    if how:
                        asst = _extract_last_assistant_tail(conv_id, tr_path, max_chars=GOAL_TAIL_CHARS)
                        goal_reason = _goal_gate_reason(telem, gs, asst[0])
                        if goal_reason or not gs.get("active"):
                            if not gs.get("active"):
                                gs["active"], gs["activated_by"] = True, how
                            if not _save_goal_state(gs_file, gs) and goal_reason:
                                _log_err("goal_state save failed: suppressing forced continue to prevent infinite 1/3 loop")
                                goal_reason = ""
                finally:
                    _unlock(lock_fd)
            if goal_reason:
                print(json.dumps({"decision": "continue", "reason": goal_reason}, ensure_ascii=False))
                return 0

        # STRICT ANTI-LOOP & SUBAGENT GUARD: Never gate more than ONCE per user turn or on orchestrator/subagent prompts!
        # v6.9: nor on a turn we cannot identify (no step, no text): without a key there is no once-per-turn guard.
        if not turn_key or turn_key in gated_map or is_subagent_prompt:
            _sync_single_conversation_fts5(conv_id, tr_path)
            print(json.dumps({"decision": "stop"}))
            return 0

        # Inspect last assistant response for imperative handoffs beyond '?' and RULE 3.1.3 (intent-only stop)
        asst_tail, asst_tcalls = asst if asst is not None else _extract_last_assistant_tail(conv_id, tr_path)
        handoff_info = detect_agent_handoff(asst_tail)
        telem["agent_handoff"] = handoff_info

        if (
            handoff_info.get("is_forbidden_intent_only")
            and int(telem.get("mutating_actions", 0)) == 0
            and not telem.get("skills_read")
            and asst_tcalls == 0
        ):
            if not _claim_gated_turn(
                turn_key,
                {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "signal": "forbidden_intent_only_stop", "prob": 0.99},
            ):
                _sync_single_conversation_fts5(conv_id, tr_path)
                print(json.dumps({"decision": "stop"}))
                return 0
            print(
                json.dumps(
                    {
                        "decision": "continue",
                        "reason": (
                            "[ДОЛГ АВТОНОМНОГО РЕЖИМА · RULE 3.1.3] Запрещённый финал хода («Приступаю» / «Начинаю работу» / «Сейчас сделаю») "
                            "без фактического выполнения в этом же ходу. Выполни задачу инструментами прямо сейчас и заверши ход результатом!"
                        ),
                    },
                    ensure_ascii=False,
                )
            )
            return 0

        # Query Warm Local ONNX Decision Head on 127.0.0.1:8215 (<10ms over raw socket without importing urllib/ssl)
        cls_res: dict[str, Any] = {}
        try:
            import socket

            body = json.dumps({"query": user_text, "telemetry": telem}, ensure_ascii=False).encode("utf-8")
            head = (
                f"POST /classify_learning_signal HTTP/1.0\r\nHost: {DAEMON_HOST}:{DAEMON_PORT}\r\n"
                f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n"
            ).encode("ascii")
            chunks: list[bytes] = []
            with socket.create_connection((DAEMON_HOST, DAEMON_PORT), timeout=0.35) as sock:
                sock.sendall(head + body)
                while True:
                    chunk = sock.recv(16384)
                    if not chunk:
                        break
                    chunks.append(chunk)
            raw_resp = b"".join(chunks)
            status_line, _, rest = raw_resp.partition(b"\r\n")
            if status_line.split()[1:2] == [b"200"]:
                cls_res = json.loads(rest.partition(b"\r\n\r\n")[2].decode("utf-8", errors="replace"))
        except Exception:
            cls_res = {}

        # Explicit owner correction cue checked BEFORE any length gate (works even for short cues like "не так" / "хватит")
        if (
            not cls_res.get("should_gate")
            and not telem.get("memory_written")
            and OWNER_CORRECTION_CUE_RE.search(user_text)
        ):
            cls_res = {
                "should_gate": True,
                "signal_type": "owner_correction_cue",
                "learn_prob": 0.95,
                "reason": (
                    "[AUTO-LEARNING GATE · owner_correction] Владелец дал правило/коррекцию. "
                    "Сохрани её через `@bridge remember --type feedback --slug feedback-... --description \"...\" --content \"...\"` и заверши ход."
                ),
            }

        if cls_res.get("should_gate") and cls_res.get("reason"):
            ts_now = time.strftime("%Y-%m-%dT%H:%M:%S")
            if not _claim_gated_turn(
                turn_key,
                {
                    "ts": ts_now,
                    "signal": cls_res.get("signal_type", ""),
                    "prob": cls_res.get("learn_prob", 0.0),
                },
            ):
                _sync_single_conversation_fts5(conv_id, tr_path)
                print(json.dumps({"decision": "stop"}))
                return 0
            final_reason = str(cls_res["reason"])
            sig_t = str(cls_res.get("signal_type") or "").lower()
            if "friction" in sig_t:
                # v7.5 (F2): attribute a skill ONLY if a failing tool call actually touched `skills/<name>/`
                friction_sk = [str(s) for s in (telem.get("friction_skills") or []) if s][:4]
                if friction_sk and "какой `SKILL.md`" not in final_reason:
                    sk_hint = f" (затронутые при сбоях: {', '.join(friction_sk)})"
                    final_reason += (
                        f" Также проверь: какой `SKILL.md`{sk_hint} должен был предотвратить эту ошибку? "
                        "Мелкую граблю допиши через `@bridge skill-gotcha` + `@bridge remember`, "
                        "а структурную правку скилла предложи владельцу как diff."
                    )
                elif not friction_sk and "какой `SKILL.md`" not in final_reason:
                    final_reason += (
                        " Если разбор сбоев был нетривиальным, зафиксируй траекторию через "
                        '`@bridge remember --type trajectory --slug trajectory-... --description "..." --content-file <файл.md>`.'
                    )
                # Mark traj_gate_fired on skill_friction too so auto-trajectory won't double-gate later in the session
                tfd = _lock(str(telem_file))
                if tfd is not None:
                    try:
                        cur_t = _read_json_dict(telem_file)
                        if cur_t:
                            cur_t["traj_gate_fired"] = True
                            cur_t["traj_gate_fired_at"] = ts_now
                            _atomic_write_text(telem_file, json.dumps(cur_t, ensure_ascii=False))
                    except Exception:
                        pass
                    finally:
                        _unlock(tfd)
            elif "correction" in sig_t and "какой `SKILL.md`" not in final_reason:
                active_sk = [str(s) for s in (telem.get("routed_skills") or []) if s][:4]
                sk_hint = f" (активные в ходе: {', '.join(active_sk)})" if active_sk else ""
                final_reason += (
                    f" Также проверь: какой `SKILL.md`{sk_hint} или правило в `conditions.json` должно было "
                    "предотвратить эту ошибку? Мелкую граблю допиши через `@bridge skill-gotcha` + `@bridge remember`, "
                    "а структурную правку скилла/правила предложи владельцу как diff (или оформи через `/learn`)."
                )
            print(json.dumps({"decision": "continue", "reason": final_reason}, ensure_ascii=False))
            return 0

        # v6.6 Auto-Trajectory Extraction Gate: lowest priority, at most ONE soft reminder per session
        traj_reason = _trajectory_gate_reason(payload, conv_id, safe_cid, telem_file, turn_key)
        if traj_reason:
            print(json.dumps({"decision": "continue", "reason": traj_reason}, ensure_ascii=False))
            return 0

        _sync_single_conversation_fts5(conv_id, tr_path)
        print(json.dumps({"decision": "stop"}))
        return 0
    except Exception as exc:
        _log_err(str(exc))
        print(json.dumps({"decision": "stop"}))
        return 0


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        print('{"decision": "stop"}')
