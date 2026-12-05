#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Antigravity PreInvocation Auto-Router, Compaction Rehydrator & 5-Layer Memory Hook (v6.5).

Runs before the model is called. Extracts the latest user prompt from transcript.jsonl,
tracks compaction `CHECKPOINT` epochs across >32 KB gaps and >40 KB checkpoint lines,
rehydrates active task skills + sticky domain rules via a bounded `systemMessage` once per
compaction epoch (including mid-turn `-2` continuations), drains `PostToolUse` `pending_inject`
debts, and injects a transient `ephemeralMessage` ONCE per user message (`conv_id:step_idx`).

v6.5 fixes (verified by Astra + Opus 5.5 + 2x Fable 5.2 30d audit):
- Removed empty-body `compact_step` (`systemMessage: ""` with `metadata.user_markdown`), which caused
  Antigravity protojson validation to drop the entire `injectSteps` array on 56.8% of turns in >=1.5 MB chats.
- Replaced 32 KB tail-only checkpoint glance with `_scan_new_checkpoints` (4 MB initial binary scan +
  line-aligned incremental byte cursor `checkpoint_scan_pos`), catching 100% of mid-turn and >40 KB CHECKPOINTs.
- Emits bounded `[🔄 РЕАНИМАЦИЯ ПОСЛЕ КОМПАКТА (epoch=...)]` `systemMessage` once per `CHECKPOINT` epoch
  before the `step_idx == -2` / duplicate-turn early exits, wiping `session_skills_read` so post-compact turns
  never see false `"Уже открыты в этой сессии"` suppressions.
- Sticky `active_domain_rule_ids` (stored by ID, resolved fresh from `config/conditions.json`) survive short
  continuation turns (`"ещё поправь 3-й слайд"`, `"продолжай"`) and compaction epochs.
- Inter-process `msvcrt` lock + strict `os.replace` atomic writes on `turn_telemetry_<conv>.json` & `pre_inv_cache.json`.
- Records structured `tier_a_obligations` for the safe one-shot `PreToolUse` Tier-A skill gate, and drains
  `tmp/pending_inject_<conv>.txt` queued by `post-tool-telemetry-hook.py`.

v7.5 (2026-11-25 config upgrade):
- `hashlib` / `socket` / `urllib.parse` load lazily: a mid-turn (`-2`) call imports none of them.
- Domain rules are ranked by the `conditions.json` v2 `priority` (then matched terms, then file order) over the UNION
  of daemon-returned and locally matched ids; previous rules stick only to continuation / `<= 180`-char turns.
- A daemon socket TIMEOUT continues with local rules only (no cold `skill_router_head` import, no second daemon call).
- Post-compaction rehydration appends the owner's freshest `memory/TOP_INSTINCTS.md` lines (`<= 2,400` chars in total).
- `_safe_cid` is the shared cross-hook id of the telemetry / pending-inject / trajectory-draft file names.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

# v7.5: `hashlib`, `socket` and `urllib.parse` are imported lazily at their only call sites - the ~75% of calls that
# leave through the mid-turn (-2) fast exit never load them.

HOME = Path.home()
AGY_BRIDGE_DIR = HOME / ".gemini" / "antigravity-bridge"
BIN_DIR = AGY_BRIDGE_DIR / "bin"
TMP_DIR = Path(os.environ.get("AGY_HOOK_TMP_DIR") or (AGY_BRIDGE_DIR / "tmp"))  # v6.6: env override (tests)
CACHE_FILE = TMP_DIR / "pre_inv_cache.json"
# v6.6: session-scoped telemetry keys of the Stop hook's Auto-Trajectory Extraction Gate; a new user turn rebuilds
# the telemetry dict, so they are carried over from the file as it is at write time (under the lock).
SESSION_CARRY_KEYS = ("traj_failures", "traj_last_ok_step", "traj_remember_seen", "traj_gate_fired", "traj_gate_fired_at", "traj_draft_injected")
CONDITIONS_FILE = AGY_BRIDGE_DIR / "config" / "conditions.json"
TOP_INSTINCTS_FILE = AGY_BRIDGE_DIR / "memory" / "TOP_INSTINCTS.md"  # v7.5: read ONLY on the post-compaction path
AGY_SKILLS_DIR = HOME / ".gemini" / "config" / "skills"
BRIDGE_SKILLS_DIR = AGY_BRIDGE_DIR / "skills"
CLAUDE_SKILLS_DIR = HOME / ".claude" / "skills"

ROUTER_TOP_K = 4
MAX_DOMAIN_RULES = 3
DEFAULT_RULE_PRIORITY = 50  # v7.5: `conditions.json` v2 - optional integer `priority` 1..100, higher = more important
MAX_REHYDRATE_SKILLS = 3
# v7.5: post-compaction rehydration budget - the skills/rules part is built first, TOP-INSTINCTS fill what remains.
REHYDRATE_LEGACY_MAX_CHARS = 1350  # message without a TOP-INSTINCTS block: unchanged, byte for byte
REHYDRATE_MAX_CHARS = 2400  # total cap once the block is appended
REHYDRATE_INSTINCTS_MAX_CHARS = 900
MAX_REHYDRATE_INSTINCTS = 8
INSTINCT_TITLE_MAX_CHARS = 120
TOP_INSTINCTS_HEADER = "TOP-INSTINCTS (свежие правила владельца):"
DAEMON_HOST = "127.0.0.1"
try:
    DAEMON_PORT = int(os.environ.get("AGY_ROUTER_PORT", "8215"))
except (ValueError, TypeError):
    DAEMON_PORT = 8215
DAEMON_TIMEOUT_S = 4.2
LOCK_TIMEOUT_S = 0.25

FULL_TRANSCRIPT_NAME = "transcript_full.jsonl"
TAIL_WINDOWS = (32768, 524288, 4194304)
FULL_TAIL_WINDOWS = (262144, 4194304, 33554432)
CHECKPOINT_INIT_WINDOW = 4194304  # 4 MB initial binary scan for CHECKPOINT steps
TRUNC_MARK_RE = re.compile(r"\n?<truncated \d+ bytes>\n?")
SYS_PREFIX_RE = re.compile(r"The following is a <SYSTEM_MESSAGE> not actually sent by the user\.[^\n]*")
WRAPPER_TAGS = ("ADDITIONAL_METADATA", "USER_SETTINGS_CHANGE", "SYSTEM_MESSAGE", "CONTEXT_SUMMARY", "EPHEMERAL_MESSAGE")
STEP_PREFIX_RE = re.compile(r'^\{"step_index":\s*(\d+)')
STEP_PREFIX_B_RE = re.compile(rb'^\{"step_index":\s*(\d+)')
CP_TYPE_B_RE = re.compile(rb'"type"\s*:\s*"CHECKPOINT"')
DELEGATION_LEVEL_RE = re.compile(r"\[⚡\s*РЕЖИМ ИСПОЛНЕНИЯ:\s*LEVEL\s*(\d)")

GENERIC_BLOCK_RE = re.compile(
    r"(?m)^[ \t]*<((?!USER_REQUEST>)[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)>[ \t]*\n.*?\n[ \t]*</\1>[ \t]*$", re.S
)
REQUEST_BLOCK_SPLIT_RE = re.compile(r"(<USER_REQUEST>.*?</USER_REQUEST>)", re.S)
WRAP_TOKEN_RE = re.compile(r"<(/?)(USER_REQUEST|" + "|".join(WRAPPER_TAGS) + r")>|\n?<truncated \d+ bytes>\n?")


def _safe_cid(conv_id: Any) -> str:
    """v7.5: shared cross-hook contract for every filename component derived from the conversation id.

    Chars outside `[A-Za-z0-9_-]` are dropped (`.` is not kept, nothing becomes `_`), then cut to 80 chars - the
    same id in `turn_telemetry_<cid>.json`, `pending_inject_<cid>.txt` and `trajectory_drafts/<cid>.json`.
    """
    return re.sub(r"[^A-Za-z0-9_-]", "", str(conv_id or ""))[:80]


def _lock(path: str, timeout: float = LOCK_TIMEOUT_S) -> int | None:
    """Exclusive inter-process byte-range lock on `<path>.lock` (auto-released by OS on process exit)."""
    try:
        import msvcrt

        fd = os.open(path + ".lock", os.O_RDWR | os.O_CREAT)
    except (ImportError, OSError):
        return None
    deadline = time.monotonic() + timeout
    while True:
        try:
            os.lseek(fd, 0, 0)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return fd
        except OSError:
            if time.monotonic() >= deadline:
                try:
                    os.close(fd)
                except OSError:
                    pass
                return None
            time.sleep(0.005)


def _unlock(fd: int | None) -> None:
    if fd is not None:
        try:
            import msvcrt

            os.lseek(fd, 0, 0)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except (ImportError, OSError):
            pass
        try:
            os.close(fd)
        except OSError:
            pass


def _write_atomic(path: Path, data: str) -> bool:
    """Strict temp-file + `os.replace` write (never falls back to truncating plain open)."""
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(data, encoding="utf-8")
        for attempt in range(6):
            try:
                os.replace(tmp, path)
                return True
            except PermissionError:
                if attempt == 5:
                    return False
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


def _unwrap_artifact_comments(text: str) -> str:
    """Keep review instructions and the artifact basename, never selection/UI metadata."""
    header = r"Comments on artifact URI:\s*(file://[^\s]+)"
    blocks = re.compile(header + r"(.*?)(?=Comments on artifact URI:|\Z)", re.S)
    marks = re.compile(r"(?mi)^[ \t]*(Selection|Comment)[ \t]*:[ \t]*")

    def unwrap(match: re.Match[str]) -> str:
        from urllib.parse import unquote, urlsplit  # v7.5: lazy - only a `file://` artifact comment needs it

        basename = unquote(urlsplit(match.group(1)).path).replace("\\", "/").rsplit("/", 1)[-1]
        instructions = []
        body = match.group(2)
        sections = list(marks.finditer(body))
        if not any(s.group(1).lower() == "comment" for s in sections):  # compact single-line UI payload
            sections = list(re.finditer(r"\b(Selection|Comment)[ \t]*:[ \t]*", body, re.I))
        for i, section in enumerate(sections):
            if section.group(1).lower() != "comment":
                continue
            end = sections[i + 1].start() if i + 1 < len(sections) else len(body)
            quoted = body[section.end():end].strip()
            try:
                comment, consumed = json.JSONDecoder().raw_decode(quoted)
                instructions.append(str(comment))
                if quoted[consumed:].strip():
                    instructions.append(quoted[consumed:].strip())
            except ValueError:  # UI comments can contain literal multiline text.
                close = {'"': '"', '«': '»', '“': '”'}.get(quoted[:1])
                endings = list(re.finditer(re.escape(close) + r"[ \t]*(?=\r?\n|$)", quoted[1:])) if close else []
                if endings:
                    end_quote = endings[-1].start() + 1
                    instructions.append(quoted[1:end_quote])
                    if quoted[end_quote + 1:].strip():
                        instructions.append(quoted[end_quote + 1:].strip())
                else:
                    instructions.append(quoted[1:] if close else quoted)
        # Stage 0 recognizes the marker as weak topic context, not another user order.
        return "\n".join([*instructions, f"[артефакт: {basename}]"]) + "\n"

    return blocks.sub(unwrap, text).strip()


def _explicit_goal(text: str) -> bool:
    return bool(re.search(r"(?:^\s*(?:/(?:boost|teamwork|grill[-_]me|plan|schedule)\s+)*/goal(?=\s|$)|(?<!\S)/goal\s*$)", text or "", re.I))


QUOTE_TOKEN_RE = re.compile(r"@\[Quote\]\s*", re.I)


def _clean_user_content(raw: str) -> str:
    """The user's prompt without Antigravity wrappers (metadata, settings change, system message, summary)."""
    s = QUOTE_TOKEN_RE.sub("", SYS_PREFIX_RE.sub("", raw or ""))
    if "<" not in s:
        return QUOTE_TOKEN_RE.sub("", _unwrap_artifact_comments(s)).strip()
    if "_" in s:
        s = "".join(p if p.startswith("<USER_REQUEST>") else GENERIC_BLOCK_RE.sub("", p) for p in REQUEST_BLOCK_SPLIT_RE.split(s))
    toks = list(WRAP_TOKEN_RE.finditer(s))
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
    return QUOTE_TOKEN_RE.sub("", _unwrap_artifact_comments("".join(out))).strip()


def _needs_full_step(obj: dict[str, Any], raw_content: str) -> bool:
    return (
        "content" in (obj.get("truncated_fields") or [])
        or TRUNC_MARK_RE.search(raw_content) is not None
        or ("<CONTEXT_SUMMARY>" in raw_content and "</CONTEXT_SUMMARY>" not in raw_content)
    )


def _load_full_step(tr_path: Path, step_idx: int) -> dict[str, Any] | None:
    """The untruncated copy of one step from sibling transcript_full.jsonl, matched by `step_index` prefix."""
    full = tr_path.with_name(FULL_TRANSCRIPT_NAME)
    if step_idx < 0 or full == tr_path or not full.is_file():
        return None
    needles = (b'{"step_index":%d,' % step_idx, b'{"step_index": %d,' % step_idx)
    try:
        size = full.stat().st_size
        for window in FULL_TAIL_WINDOWS:
            start = max(0, size - window)
            with full.open("rb") as fh:
                fh.seek(start)
                data = fh.read()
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


def _read_tail_lines(path: Path, size: int, window: int) -> list[str]:
    """Complete non-empty lines of the last `window` bytes (a line cut by the seek is dropped, never half-parsed)."""
    start = max(0, size - window)
    with path.open("rb") as fh:
        if start:
            fh.seek(start)
        data = fh.read()
    if start:
        nl = data.find(b"\n")
        data = data[nl + 1 :] if nl >= 0 else b""
    return [ln for ln in data.decode("utf-8", errors="ignore").splitlines() if ln.strip()]


def _scan_new_checkpoints(tr_path: Path, size: int, prev_scan_pos: int, prev_cp: int) -> tuple[int, int]:
    """Fast binary incremental scan for compaction `CHECKPOINT` steps across >32 KB gaps and >40 KB lines.

    Returns `(highest_checkpoint_step, new_line_aligned_scan_pos)`.
    """
    best = prev_cp
    if size <= 0:
        return best, 0
    try:
        use_incremental = 0 < prev_scan_pos <= size
        with tr_path.open("rb") as fh:
            if use_incremental:
                if prev_scan_pos == size:
                    return best, size
                # Verify previous cursor sits right after a newline; otherwise fall back to 4 MB tail scan
                fh.seek(prev_scan_pos - 1)
                prev_byte = fh.read(1)
                if prev_byte == b"\n":
                    start = prev_scan_pos
                    data = fh.read()
                    drop_partial_head = False
                else:
                    start = max(0, size - CHECKPOINT_INIT_WINDOW)
                    fh.seek(start)
                    data = fh.read()
                    drop_partial_head = start > 0
            else:
                start = max(0, size - CHECKPOINT_INIT_WINDOW)
                if start:
                    fh.seek(start)
                data = fh.read()
                drop_partial_head = start > 0

        if not data:
            return best, prev_scan_pos if use_incremental else size

        last_nl = data.rfind(b"\n")
        if last_nl >= 0:
            aligned_end = start + last_nl + 1
            scan_buf = data[: last_nl + 1]
        elif start == 0:
            aligned_end = len(data)
            scan_buf = data
        else:
            return best, start

        offset = 0
        if drop_partial_head:
            first_nl = scan_buf.find(b"\n")
            if first_nl < 0:
                return best, aligned_end
            offset = first_nl + 1

        pos = offset
        needle = b'"CHECKPOINT"'
        while True:
            hit = scan_buf.find(needle, pos)
            if hit < 0:
                break
            ln_start = scan_buf.rfind(b"\n", offset, hit)
            ln_start = offset if ln_start < 0 else ln_start + 1
            ln_end = scan_buf.find(b"\n", hit)
            if ln_end < 0:
                ln_end = len(scan_buf)
            line_b = scan_buf[ln_start:ln_end].strip()
            pos = ln_end + 1
            if not line_b.startswith(b"{"):
                continue
            head_b = line_b[:512]
            m = STEP_PREFIX_B_RE.match(head_b)
            if m and CP_TYPE_B_RE.search(head_b):
                best = max(best, int(m.group(1)))
                continue
            try:
                obj = json.loads(line_b.decode("utf-8", errors="ignore"))
                if isinstance(obj, dict) and obj.get("type") == "CHECKPOINT":
                    best = max(best, int(obj.get("step_index", -1)))
            except Exception:
                continue
        return best, aligned_end
    except Exception:
        return best, prev_scan_pos


def _resolve_transcript_path(payload: dict[str, Any]) -> Path | None:
    conv_id = str(payload.get("conversationId", "")).strip()
    tr_path_str = str(payload.get("transcriptPath", "")).strip()
    candidates: list[Path] = []
    if tr_path_str:
        candidates.append(Path(tr_path_str))
    if conv_id:
        candidates.append(
            HOME / ".gemini" / "antigravity" / "brain" / conv_id / ".system_generated" / "logs" / "transcript.jsonl"
        )
    for c in candidates:
        if c.is_file():
            return c
    return None


def _extract_latest_user_turn(
    tr_path: Path | None,
    is_conv_already_routed: bool = False,
    info: dict[str, Any] | None = None,
    prev_routed_step: int = -1,
) -> tuple[int, str, bool]:
    """(step_idx, cleaned user text, was_compacted) of the newest USER_INPUT; step_idx -2 = same turn, already routed."""
    info = info if info is not None else {}
    if not tr_path:
        return -1, "", False
    info["transcript"] = str(tr_path)

    try:
        size = int(info.get("transcript_size") or tr_path.stat().st_size)
        info["transcript_size"] = size
        for window in TAIL_WINDOWS:
            lines = _read_tail_lines(tr_path, size, window)
            if not lines:
                if size <= window:
                    return -1, "", False
                continue
            if is_conv_already_routed:
                tail_check = lines[-16:]
                if not any('"USER_INPUT"' in ln or '"USER_EXPLICIT"' in ln for ln in tail_check):
                    try:
                        json.loads(lines[-1])
                        return -2, "", False
                    except Exception:
                        pass
            scan_lines = lines[-16:] if is_conv_already_routed else lines
            for ln in reversed(scan_lines):
                if '"USER_INPUT"' not in ln and '"USER_EXPLICIT"' not in ln:
                    continue
                try:
                    obj = json.loads(ln)
                except Exception:
                    continue
                if not isinstance(obj, dict) or not (obj.get("type") == "USER_INPUT" or obj.get("source") == "USER_EXPLICIT"):
                    continue
                step_idx = int(obj.get("step_index", 0))
                if is_conv_already_routed and prev_routed_step >= 0 and step_idx == prev_routed_step:
                    return -2, "", False
                raw_content = str(obj.get("content", "")).strip()
                info["source"] = "compact"
                if _needs_full_step(obj, raw_content):
                    info["truncated"] = True
                    full_obj = _load_full_step(tr_path, step_idx)
                    full_content = str((full_obj or {}).get("content", "")).strip()
                    if full_content:
                        raw_content = full_content
                        info["source"] = "transcript_full"
                    else:
                        info["source"] = "compact_salvaged"
                was_compacted = "<CONTEXT_SUMMARY>" in raw_content
                content = _clean_user_content(raw_content)
                if content:
                    return step_idx, content, was_compacted
            if is_conv_already_routed and window == TAIL_WINDOWS[0]:
                return -2, "", False
            if size <= window:
                break
    except Exception:
        pass
    return -1, "", False


def _load_telemetry(telem_file: Path | None, conv_id: str) -> dict[str, Any]:
    """Read `turn_telemetry_<conv>.json` with two brief retries on mid-replace sharing violations."""
    if not telem_file:
        return {}
    for attempt in range(3):
        try:
            if not telem_file.is_file():
                return {}
            prev = json.loads(telem_file.read_text(encoding="utf-8", errors="ignore"))
            if not isinstance(prev, dict) or str(prev.get("conv_id", "")) != conv_id:
                return {}
            return prev
        except OSError:
            if attempt < 2:
                time.sleep(0.008)
        except Exception:
            return {}
    return {}


def _skills_from_telemetry(prev: dict[str, Any]) -> list[str]:
    out: list[str] = []
    for x in list(prev.get("session_skills_read") or []) + list(prev.get("skills_read") or []):
        sx = str(x).strip().lower()
        if sx and sx not in out:
            out.append(sx)
    return out[-80:]


def _resolve_skill_doc_path(sk_name: str) -> str:
    """Canonical readable SKILL.md / GUIDE.md path for `sk_name` (empty string if missing)."""
    slug = sk_name.strip().lower()
    if not slug:
        return ""
    for cand in (
        AGY_SKILLS_DIR / slug / "SKILL.md",
        BRIDGE_SKILLS_DIR / slug / "SKILL.md",
        AGY_SKILLS_DIR / slug / "GUIDE.md",
        CLAUDE_SKILLS_DIR / slug / "SKILL.md",
    ):
        if cand.is_file():
            return cand.as_posix()
    return ""


def _snapshot_active_task_skills(prev: dict[str, Any]) -> list[str]:
    """Top <=3 active task skills from the pre-compaction epoch (prioritizing actually opened/executed skills)."""
    out: list[str] = []
    sources = (
        list(prev.get("skills_read") or [])
        + list(prev.get("skills_executed") or [])
        + list(prev.get("session_skills_read") or [])[-3:]
        + list(prev.get("active_task_skills") or [])
        + list(prev.get("routed_skills") or [])[:2]
    )
    for x in sources:
        sx = str(x).strip().lower()
        if sx and sx not in out and _resolve_skill_doc_path(sx):
            out.append(sx)
            if len(out) >= MAX_REHYDRATE_SKILLS:
                break
    return out


def _load_conditions() -> list[dict[str, Any]]:
    try:
        raw = json.loads(CONDITIONS_FILE.read_text(encoding="utf-8")).get("conditions") or []
        return [c for c in raw if isinstance(c, dict) and c.get("id") and c.get("rule")]
    except Exception:
        return []


def _condition_priority(cond: dict[str, Any]) -> int:
    """v7.5: optional `priority` 1..100 of a `conditions.json` v2 entry; missing / non-int / out of range -> 50."""
    p = cond.get("priority")
    if isinstance(p, int) and not isinstance(p, bool) and 1 <= p <= 100:
        return p
    return DEFAULT_RULE_PRIORITY


def _rule_rank_key(row: tuple[int, int, int, str]) -> tuple[int, int, int]:
    """v7.5: sort key of a `(priority, matched_terms, file_order, id)` row - priority desc, terms desc, file order asc."""
    return (-row[0], -row[1], row[2])


def _score_conditions(query: str, conds: list[dict[str, Any]] | None = None) -> list[tuple[int, int, int, str]]:
    """v7.5: EVERY condition matching `query` as `(priority, matched_terms, file_order, id)`, best first.

    `matched_terms` = number of distinct keywords found (substring, lower-cased, `ё` -> `е` on both sides) + 1 when
    the regex hits the raw query (`re.I`; evaluated even when a keyword already hit; a broken regex is "no hit").
    A malformed entry is skipped and never raises; a repeated id keeps its best row.
    """
    if not query:
        return []
    cond_list = conds if conds is not None else _load_conditions()
    text = " " + query.lower().replace("ё", "е") + " "
    scored: list[tuple[int, int, int, str]] = []
    for order, c in enumerate(cond_list):
        try:
            cid = str(c.get("id") or "").strip()
            if not cid:
                continue
            kws = c.get("keywords")
            terms = len(
                {
                    kw
                    for kw in (str(k).lower().replace("ё", "е") for k in (kws if isinstance(kws, (list, tuple)) else []) if str(k).strip())
                    if kw in text
                }
            )
            if c.get("regex"):
                try:
                    if re.search(str(c["regex"]), query, re.I) is not None:
                        terms += 1
                except Exception:  # `re.error` (broken pattern) / RecursionError: no hit, never raises
                    pass
            if terms:
                scored.append((_condition_priority(c), terms, order, cid))
        except Exception:
            continue
    scored.sort(key=_rule_rank_key)
    ranked: list[tuple[int, int, int, str]] = []
    for row in scored:
        if all(row[3] != kept[3] for kept in ranked):
            ranked.append(row)
    return ranked


def _match_condition_ids(query: str, conds: list[dict[str, Any]] | None = None) -> list[str]:
    """Return up to `MAX_DOMAIN_RULES` condition IDs matching `query` (v7.5: ranked by priority, not file order)."""
    return [row[3] for row in _score_conditions(query, conds)[:MAX_DOMAIN_RULES]]


def _rank_rule_ids(daemon_ids: list[str], query: str, conds: list[dict[str, Any]]) -> list[str]:
    """v7.5: top `MAX_DOMAIN_RULES` of the UNION of daemon-returned ids and ids matched locally on `query`.

    Both sets are ranked together by `_rule_rank_key`; an id only the daemon matched gets `matched_terms = 1`.
    """
    ranked = _score_conditions(query, conds)
    have = {row[3] for row in ranked}
    extra = {str(x).strip() for x in daemon_ids} - have - {""}
    if extra:
        for order, c in enumerate(conds):
            try:
                cid = str(c.get("id") or "").strip()
                if cid in extra:
                    extra.discard(cid)
                    ranked.append((_condition_priority(c), 1, order, cid))
            except Exception:
                continue
        ranked.sort(key=_rule_rank_key)
    return [row[3] for row in ranked[:MAX_DOMAIN_RULES]]


def _ids_from_rule_texts(rules: list[str], conds: list[dict[str, Any]]) -> list[str]:
    """Map `[Domain Rule: ...]` strings back to canonical `conditions.json` IDs."""
    out: list[str] = []
    for r in rules:
        rs = str(r).strip()
        if not rs:
            continue
        head = rs.split("]", 1)[0] + "]" if "]" in rs else rs[:40]
        for c in conds:
            cid = str(c.get("id") or "").strip()
            cr = str(c.get("rule") or "").strip()
            if cid and (cr == rs or (head.startswith("[Domain Rule:") and cr.startswith(head))):
                if cid not in out:
                    out.append(cid)
                break
    return out[:MAX_DOMAIN_RULES]


def _resolve_rules_by_ids(rule_ids: list[str], conds: list[dict[str, Any]] | None = None) -> list[str]:
    """Resolve fresh `[Domain Rule: ...]` text from `conditions.json` by ID (never persists stale rule text)."""
    if not rule_ids:
        return []
    cond_list = conds if conds is not None else _load_conditions()
    by_id = {str(c["id"]).strip(): str(c["rule"]).strip() for c in cond_list if c.get("id") and c.get("rule")}
    out: list[str] = []
    for rid in rule_ids:
        txt = by_id.get(str(rid).strip(), "")
        if txt and txt not in out:
            out.append(txt)
            if len(out) >= MAX_DOMAIN_RULES:
                break
    return out


def _top_instinct_bullets() -> list[str]:
    """v7.5: up to `MAX_REHYDRATE_INSTINCTS` `- <date> <title>` bullets from `memory/TOP_INSTINCTS.md` (`[]` on any error).

    Source lines look like ``N. `YYYY-MM-DD` **title** — [`file.md`](file:///...)``: the trailing markdown link is
    dropped and the title cut to `INSTINCT_TITLE_MAX_CHARS`. Called only while building the rehydration message.
    """
    try:
        with TOP_INSTINCTS_FILE.open("r", encoding="utf-8", errors="ignore") as fh:
            raw = fh.read(65536)
    except Exception:
        return []
    bullets: list[str] = []
    for ln in raw.splitlines():
        m = re.match(r"\s*\d{1,3}[.)]\s+(\S.*)$", ln)
        if not m:
            continue
        rest = m.group(1).strip()
        date = ""
        dm = re.match(r"`(\d{4}-\d{2}-\d{2}|без даты)`\s*", rest)
        if dm:
            date = dm.group(1) if dm.group(1)[:1].isdigit() else ""
            rest = rest[dm.end() :]
        link = rest.rfind("](")
        if link >= 0 and rest.endswith(")"):
            opener = rest.rfind("[", 0, link)
            if opener >= 0:
                rest = rest[:opener]
        title = rest.strip().rstrip("—–-").strip()
        if title.startswith("**"):
            title = title[2:]
        if title.endswith("**"):
            title = title[:-2]
        title = " ".join(title.split())
        if not title:
            continue
        if len(title) > INSTINCT_TITLE_MAX_CHARS:
            title = title[: INSTINCT_TITLE_MAX_CHARS - 1].rstrip() + "…"
        bullets.append(f"- {date} {title}" if date else f"- {title}")
        if len(bullets) >= MAX_REHYDRATE_INSTINCTS:
            break
    return bullets


def _build_rehydration_message(cp_step: int, active_skills: list[str], sticky_rules: list[str]) -> str:
    """Bounded `systemMessage` emitted at most once per compaction CHECKPOINT.

    v7.5: the skills + sticky-rules part is built first; when `TOP_INSTINCTS.md` yields bullets, a compact block of
    the owner's freshest standing rules is appended into the remaining budget (`<= 2,400` chars in total, the block
    `<= 900`, whole bullets only), so the block never cuts into the skills/rules part. Without bullets (missing /
    unreadable / empty file) the message is the legacy `<= 1,350`-char one, byte for byte.
    """
    lines = [
        f"[🔄 РЕАНИМАЦИЯ ПОСЛЕ КОМПАКТА (epoch={cp_step})] Контекст диалога был сжат — полные тексты ранее открытых `SKILL.md` выгружены из окна."
    ]
    if active_skills:
        sk_parts = []
        for sk in active_skills[:MAX_REHYDRATE_SKILLS]:
            p = _resolve_skill_doc_path(sk)
            sk_parts.append(f"`{sk}` (`{p}`)" if p else f"`{sk}`")
        lines.append(
            "Активные навыки текущей задачи: "
            + ", ".join(sk_parts)
            + ". Перед продолжением профильных шагов перечитай нужный файл через `read_file` "
            "(если одноразовый Duplicate Range-Read Guard отклонит 1-й вызов — повтори `read_file` ещё раз, со 2-й попытки чтение пройдёт штатно)."
        )
    if sticky_rules:
        lines.extend(sticky_rules[:MAX_DOMAIN_RULES])
    msg = "\n".join(lines).strip()
    try:
        bullets = _top_instinct_bullets()
        if bullets:
            base = msg[:REHYDRATE_MAX_CHARS]
            budget = min(REHYDRATE_INSTINCTS_MAX_CHARS, REHYDRATE_MAX_CHARS - len(base) - 1)
            block = TOP_INSTINCTS_HEADER
            for bullet in bullets:
                if len(block) + 1 + len(bullet) > budget:
                    break
                block += "\n" + bullet
            return base + "\n" + block if block != TOP_INSTINCTS_HEADER else base
    except Exception:
        pass
    return msg[:REHYDRATE_LEGACY_MAX_CHARS]


def _drain_pending_inject(safe_cid: str) -> str:
    """Atomically drain queued `PostToolUse` debt reminders (`pending_inject_<safe_cid>.txt`)."""
    if not safe_cid:
        return ""
    pend_file = TMP_DIR / f"pending_inject_{safe_cid}.txt"
    if not pend_file.is_file():
        return ""
    fd = _lock(str(pend_file))
    if fd is None:
        return ""
    try:
        if not pend_file.is_file():
            return ""
        raw = pend_file.read_text(encoding="utf-8", errors="ignore")
        try:
            pend_file.unlink()
        except OSError:
            _write_atomic(pend_file, "")
    except Exception:
        return ""
    finally:
        _unlock(fd)
    uniq: list[str] = []
    for ln in raw.splitlines():
        s = ln.strip()
        if s and s not in uniq:
            uniq.append(s)
            if len(uniq) >= 3:
                break
    return "\n".join(uniq)[:1200]


def _rehydrate_and_commit_checkpoint(
    telem_file: Path | None,
    conv_id: str,
    prev: dict[str, Any],
    cp_step: int,
    new_scan_pos: int,
    conds: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """Atomically advance telemetry to `cp_step`, wipe stale `session_skills_read`, and build 1-shot `systemMessage`."""
    prev_rehydrated = int(prev.get("rehydrated_epoch", -1) or -1)
    active_skills = _snapshot_active_task_skills(prev)
    sticky_ids = [str(x) for x in (prev.get("active_domain_rule_ids") or []) if str(x).strip()][:MAX_DOMAIN_RULES]
    if not sticky_ids and prev.get("user_text"):
        sticky_ids = _match_condition_ids(str(prev.get("user_text", "")), conds)
    sticky_rules = _resolve_rules_by_ids(sticky_ids, conds)

    updated = dict(prev) if prev else {"conv_id": conv_id, "user_step_idx": -1}
    committed = False
    if telem_file:
        fd = _lock(str(telem_file))
        if fd is None:
            return None, updated
        try:
            fresh = _load_telemetry(telem_file, conv_id)
            if fresh:
                prev_rehydrated = max(prev_rehydrated, int(fresh.get("rehydrated_epoch", -1) or -1))
                if not active_skills:
                    active_skills = _snapshot_active_task_skills(fresh)
                updated = dict(fresh)
            if prev_rehydrated >= cp_step:
                if new_scan_pos > int(updated.get("checkpoint_scan_pos", 0) or 0):
                    updated["checkpoint_scan_pos"] = new_scan_pos
                    _write_atomic(telem_file, json.dumps(updated, ensure_ascii=False))
                return None, updated
            if not sticky_ids and updated.get("active_domain_rule_ids"):
                sticky_ids = [str(x) for x in (updated.get("active_domain_rule_ids") or []) if str(x).strip()][:MAX_DOMAIN_RULES]
                sticky_rules = _resolve_rules_by_ids(sticky_ids, conds)
            updated["conv_id"] = conv_id
            updated["last_checkpoint_step"] = cp_step
            updated["context_epoch"] = cp_step
            updated["rehydrated_epoch"] = cp_step
            updated["checkpoint_scan_pos"] = max(int(updated.get("checkpoint_scan_pos", 0) or 0), new_scan_pos)
            updated["compactions_seen"] = int(updated.get("compactions_seen", 0) or 0) + 1
            updated["session_skills_read"] = []
            updated["skills_read"] = []
            updated["active_task_skills"] = active_skills
            updated["active_domain_rule_ids"] = sticky_ids
            _write_atomic(telem_file, json.dumps(updated, ensure_ascii=False))
            verify_saved = _load_telemetry(telem_file, conv_id)
            committed = int((verify_saved or {}).get("rehydrated_epoch", -1) or -1) >= cp_step
        finally:
            _unlock(fd)
        if not committed:
            return None, updated
    elif prev_rehydrated >= cp_step:
        return None, updated

    msg = _build_rehydration_message(cp_step, active_skills, sticky_rules)
    return {"systemMessage": {"systemMessage": msg}}, updated


def _save_scan_pos_only(telem_file: Path | None, conv_id: str, new_scan_pos: int) -> None:
    if not telem_file or new_scan_pos <= 0 or not telem_file.is_file():
        return
    fd = _lock(str(telem_file))
    if fd is None:
        return
    try:
        cur = _load_telemetry(telem_file, conv_id)
        if cur and new_scan_pos > int(cur.get("checkpoint_scan_pos", 0) or 0):
            cur["checkpoint_scan_pos"] = new_scan_pos
            _write_atomic(telem_file, json.dumps(cur, ensure_ascii=False))
    finally:
        _unlock(fd)


def _cache_touch(cache: dict[str, Any], key: str, value: Any) -> None:
    cache.pop(key, None)
    cache[key] = value


def _save_cache(cache_data: dict[str, Any]) -> None:
    fd = _lock(str(CACHE_FILE))
    try:
        if fd is not None:
            _write_atomic(CACHE_FILE, json.dumps(cache_data, ensure_ascii=False))
    finally:
        _unlock(fd)


def _query_daemon(user_text: str, exclude_skills: list[str], conv_id: str) -> dict[str, Any]:
    """`POST /route_and_recall` to the warm daemon over a raw socket."""
    import socket  # v7.5: lazy - a mid-turn (-2) call never opens a socket

    body = json.dumps(
        {"query": user_text, "top_k": ROUTER_TOP_K, "exclude_skills": exclude_skills, "conv_id": conv_id},
        ensure_ascii=False,
    ).encode("utf-8")
    head = (
        f"POST /route_and_recall HTTP/1.0\r\nHost: {DAEMON_HOST}:{DAEMON_PORT}\r\n"
        f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n"
    ).encode("ascii")
    chunks: list[bytes] = []
    with socket.create_connection((DAEMON_HOST, DAEMON_PORT), timeout=DAEMON_TIMEOUT_S) as sock:
        sock.sendall(head + body)
        while True:
            chunk = sock.recv(65536)
            if not chunk:
                break
            chunks.append(chunk)
    status_line, _, rest = b"".join(chunks).partition(b"\r\n")
    if status_line.split()[1:2] != [b"200"]:
        raise RuntimeError(f"daemon replied {status_line[:80]!r}")
    res = json.loads(rest.partition(b"\r\n\r\n")[2].decode("utf-8"))
    if not isinstance(res, dict) or res.get("ok") is False or not isinstance(res.get("route"), dict):
        raise RuntimeError("daemon reply has no route")
    return res


def _import_router_fallback() -> Any:
    """Cold in-process import of the 9k-line `skill_router_head` (daemon down); a seam so tests can stub it."""
    if sys.flags.no_site:
        import site

        site.main()
    if str(BIN_DIR) not in sys.path:
        sys.path.insert(0, str(BIN_DIR))
    import skill_router_head as router  # type: ignore

    return router


def _route_or_local_rules(user_text: str, session_read: list[str], conv_id: str) -> tuple[dict[str, Any], Any]:
    """v7.5 (R5): `(daemon reply, in-process router module or None)` with the failure of `_query_daemon` split in two.

    - socket TIMEOUT (`socket.timeout` / `TimeoutError`): the daemon is alive but slow -> an empty route, NO cold
      import of `skill_router_head` and NO second daemon call; the turn still gets its locally matched domain rules,
      the slash-command hint, the drained nudges and its telemetry write within ~`DAEMON_TIMEOUT_S`.
    - any other failure (connection refused = daemon down, bad reply): the in-process fallback, unchanged.
    """
    import socket  # lazy: only reached after the mid-turn fast exit

    try:
        return _query_daemon(user_text, session_read, conv_id), None
    except (socket.timeout, TimeoutError):
        return {
            "route": {"choices": [], "reason": "daemon_timeout_local_rules_only"},
            "ephemeral_hint": "",
            "domain_rules": [],
        }, None
    except Exception:
        router = _import_router_fallback()
        return (
            router.query_daemon_or_local(
                user_text,
                top_k=ROUTER_TOP_K,
                exclude_skills=session_read,
                conv_id=conv_id,
            ),
            router,
        )


# v6.8: Antigravity-owned slash commands (`/ultracode`, `/uc`, ...) live in the bridge itself, because ~/.claude is
# read-only for the harness. They win over a same-named ~/.claude/commands/<name>.md.
BRIDGE_COMMANDS_DIR = Path(__file__).resolve().parent.parent / "commands"


def _slash_command_dirs() -> list[Path]:
    return [BRIDGE_COMMANDS_DIR, HOME / ".claude" / "commands"]


def _resolve_slash_command(user_text: str) -> str:
    """Zero-context-budget bridge for bridge `commands/<name>.md` and ~/.claude/commands/<name>.md on a leading /<name>."""
    s = (user_text or "").lstrip()
    if not s.startswith("/"):
        return ""
    m = re.match(r"^/([a-zA-Z0-9][a-zA-Z0-9_-]{1,48})(?:\s|$)", s)
    if not m:
        return ""
    cmd_name = m.group(1).lower()
    cmd_path = next((d / f"{cmd_name}.md" for d in _slash_command_dirs() if (d / f"{cmd_name}.md").is_file()), None)
    if cmd_path is None:
        return ""
    try:
        raw = cmd_path.read_text(encoding="utf-8", errors="ignore").strip()
        body = re.sub(r"^---\s*\n.*?\n---\s*\n", "", raw, flags=re.S).strip()
        if len(body) > 2200:
            body = body[:2200] + f"\n... [truncated; full command spec: {cmd_path.as_posix()}]"
        return f"[Slash Command /{cmd_name} ({cmd_path.as_posix()})]:\n{body}"
    except Exception:
        return ""


def _domain_rules_with_sticky(
    res: dict[str, Any],
    user_text: str,
    prev: dict[str, Any],
    conds: list[dict[str, Any]],
    router: Any = None,
) -> tuple[list[str], list[str]]:
    """Compute `(domain_rule_texts, active_domain_rule_ids)` with sticky carry-over across continuation turns."""
    route = res.get("route") or {}
    reason = str(route.get("reason") or "")
    prev_ids = [str(x) for x in (prev.get("active_domain_rule_ids") or []) if str(x).strip()][:MAX_DOMAIN_RULES]
    if reason == "workflow_slash_only":
        return [], prev_ids

    intent = str(route.get("positive_intent_text") or "").strip()
    if not intent and "intent_text" not in route:
        if router is not None and hasattr(router, "extract_stage0_intent"):
            intent = str(router.extract_stage0_intent(user_text).get("positive_intent_text", "")).strip()
        else:
            intent = user_text.strip()
    match_target = intent or user_text.strip()

    ready_rules = [str(r) for r in (res.get("domain_rules") or []) if r] if isinstance(res.get("domain_rules"), list) else []
    # v7.5 (C2): the ids the daemon returned and the ids matched locally are UNIONED first and only then ranked
    # (priority desc, matched terms desc, file order asc), so three lower-priority rules the daemon listed first can
    # never push out a priority-100 safety rule matched locally.
    matched_ids = _rank_rule_ids(_ids_from_rule_texts(ready_rules, conds), match_target, conds)

    if matched_ids:
        merged_rules = _resolve_rules_by_ids(matched_ids, conds)  # rule TEXT always resolved fresh by id
        for r in ready_rules:  # a daemon rule with no id in the local conditions.json keeps a free slot, behind the ranked ones
            if len(merged_rules) >= MAX_DOMAIN_RULES:
                break
            if r not in merged_rules and not _ids_from_rule_texts([r], conds):
                merged_rules.append(r)
        return merged_rules[:MAX_DOMAIN_RULES], matched_ids

    # Sticky continuation: short follow-up ("ещё поправь 3-й слайд", "продолжай") keeps the active task's domain rules!
    # v7.5 (C3): `or not choices` removed - it is true for 48.7% of decisions and glued old rules to long new-topic prompts.
    is_short_followup = reason == "conversational_or_continuation_turn" or len(user_text) <= 180
    if prev_ids and is_short_followup:
        return _resolve_rules_by_ids(prev_ids, conds), prev_ids

    return ready_rules[:MAX_DOMAIN_RULES], prev_ids


def _build_tier_a_obligations(route: dict[str, Any], session_read: list[str]) -> list[dict[str, Any]]:
    """High-confidence Tier-A skill obligations (`prob >= 0.78` or `hot_trigger`) for one-shot `PreToolUse` reminder."""
    read_set = {s.lower() for s in session_read}
    out: list[dict[str, Any]] = []
    for c in (route.get("choices") or [])[:2]:
        if not isinstance(c, dict):
            continue
        name = str(c.get("name") or "").strip().lower()
        if not name or name in read_set:
            continue
        tier = str(c.get("routing_tier") or "A").strip().upper()
        prob = float(c.get("prob", 0.0) or 0.0)
        hot = bool(c.get("hot_trigger", False))
        if tier != "A" or (not hot and prob < 0.78):
            continue
        p = _resolve_skill_doc_path(name)
        if not p:
            continue
        out.append({"skill": name, "path": p, "routing_tier": "A", "prob": round(max(prob, 0.85 if hot else prob), 4)})
    return out


def _emit_steps_or_empty(steps: list[dict[str, Any]]) -> int:
    if not steps:
        print("{}")
        return 0
    print(json.dumps({"injectSteps": steps}, ensure_ascii=False))
    return 0


def main() -> int:
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        raw_in = sys.stdin.read()
        if not raw_in.strip():
            print("{}")
            return 0
        payload = json.loads(raw_in)
    except Exception:
        print("{}")
        return 0

    try:
        conv_id = str(payload.get("conversationId", "")).strip()
        safe_cid = _safe_cid(conv_id)  # v7.5: telemetry file id, same contract in every hook (adds the 80-char cut)
        TMP_DIR.mkdir(parents=True, exist_ok=True)
        cache_data: dict[str, str] = {}
        if CACHE_FILE.is_file():
            try:
                loaded_cache = json.loads(CACHE_FILE.read_text(encoding="utf-8", errors="ignore"))
                if isinstance(loaded_cache, dict):
                    cache_data = loaded_cache
            except Exception:
                cache_data = {}

        conv_routed_key = f"_conv_routed:{conv_id}" if conv_id else ""
        routed_val = str(cache_data.get(conv_routed_key, "")) if conv_routed_key else ""
        is_conv_already_routed = bool(routed_val)
        prev_routed_step = -1
        if routed_val:
            parts = routed_val.split(":")
            if len(parts) >= 3 and parts[-2].lstrip("-").isdigit():
                prev_routed_step = int(parts[-2])

        telem_file = TMP_DIR / f"turn_telemetry_{safe_cid}.json" if safe_cid else None
        prev = _load_telemetry(telem_file, conv_id)
        prev_cp = int(prev.get("last_checkpoint_step", -1) or -1)
        prev_scan_pos = int(prev.get("checkpoint_scan_pos", 0) or 0)

        tr_path = _resolve_transcript_path(payload)
        tr_size = tr_path.stat().st_size if tr_path else 0
        cp_step, new_scan_pos = (
            _scan_new_checkpoints(tr_path, tr_size, prev_scan_pos, prev_cp) if tr_path else (prev_cp, 0)
        )
        compacted_since = cp_step > prev_cp

        info: dict[str, Any] = {"transcript_size": tr_size, "checkpoint_step": cp_step}
        step_idx, user_text, was_compacted = _extract_latest_user_turn(
            tr_path, is_conv_already_routed=is_conv_already_routed, info=info, prev_routed_step=prev_routed_step
        )

        conds: list[dict[str, Any]] | None = None
        rehydrate_step: dict[str, Any] | None = None
        if compacted_since:
            conds = _load_conditions()
            rehydrate_step, prev = _rehydrate_and_commit_checkpoint(
                telem_file, conv_id, prev, cp_step, new_scan_pos, conds
            )
        elif new_scan_pos > prev_scan_pos + 65536:
            _save_scan_pos_only(telem_file, conv_id, new_scan_pos)

        drained_pending = _drain_pending_inject(safe_cid)

        def _midturn_exit() -> int:
            mid_steps: list[dict[str, Any]] = []
            if rehydrate_step:
                mid_steps.append(rehydrate_step)
            if drained_pending:
                mid_steps.append({"ephemeralMessage": drained_pending})
            return _emit_steps_or_empty(mid_steps)

        if step_idx == -2 or not user_text or len(user_text) < 2:
            return _midturn_exit()

        import hashlib  # v7.5: lazy - first needed after the mid-turn fast exit above

        txt_hash = hashlib.md5(user_text.encode("utf-8", errors="ignore")).hexdigest()[:8]
        cache_key = f"{conv_id}:{step_idx}:{txt_hash}"

        def _mark_routed_and_exit(force_write: bool = False) -> int:
            if force_write or (conv_routed_key and cache_data.get(conv_routed_key) != cache_key):
                if conv_routed_key:
                    _cache_touch(cache_data, conv_routed_key, cache_key)
                _cache_touch(cache_data, "_last_conv_id", conv_id)
                _save_cache(cache_data)
            return _midturn_exit()

        if cache_key in cache_data:
            return _mark_routed_and_exit()

        prev_step = prev.get("user_step_idx", -1)
        if prev_step == step_idx and (
            prev.get("routed_text_hash") == txt_hash
            or ("routed_text_hash" not in prev and str(prev.get("user_text", "")) == user_text[:600])
        ):
            _cache_touch(cache_data, cache_key, "")
            return _mark_routed_and_exit(force_write=True)

        session_read = [] if (was_compacted or compacted_since) else _skills_from_telemetry(prev)

        # v7.5 (R5): a daemon TIMEOUT yields an empty route (local rules only, no cold import, no second daemon call);
        # any other failure still takes the in-process `skill_router_head` fallback.
        res, router = _route_or_local_rules(user_text, session_read, conv_id)

        route = res.get("route") or {}
        hint = str(res.get("ephemeral_hint", "")).strip()
        if conds is None:
            conds = _load_conditions()
        try:
            rules, active_domain_rule_ids = _domain_rules_with_sticky(res, user_text, prev, conds, router)
        except Exception:
            rules, active_domain_rule_ids = [], list(prev.get("active_domain_rule_ids") or [])[:MAX_DOMAIN_RULES]

        if rules:
            missing_rules = [r for r in rules if r not in hint]
            if missing_rules:
                hint = (hint + "\n\n" if hint else "") + "\n".join(missing_rules)

        slash_cmd_hint = _resolve_slash_command(user_text)
        if slash_cmd_hint:
            hint = (slash_cmd_hint + "\n\n" + hint).strip() if hint else slash_cmd_hint

        routed_skills = [
            str(c.get("name", ""))
            for c in (route.get("choices") or [])[:ROUTER_TOP_K]
            if isinstance(c, dict) and c.get("name")
        ]
        tier_a_obligations = _build_tier_a_obligations(route, session_read)

        active_task_skills: list[str] = []
        for sk in (
            [ob["skill"] for ob in tier_a_obligations]
            + [s.lower() for s in routed_skills[:2]]
            + session_read[-2:]
            + [str(x).lower() for x in (prev.get("active_task_skills") or [])]
        ):
            if sk and sk not in active_task_skills and _resolve_skill_doc_path(sk):
                active_task_skills.append(sk)
                if len(active_task_skills) >= MAX_REHYDRATE_SKILLS:
                    break

        m_lvl = DELEGATION_LEVEL_RE.search(hint)
        wf_raw, deleg_raw = route.get("workflow_modes"), route.get("delegation")
        wf_modes: dict[str, Any] = wf_raw if isinstance(wf_raw, dict) else {}
        if _explicit_goal(user_text):
            wf_modes = {**wf_modes, "is_goal": True}
        deleg_info: dict[str, Any] = deleg_raw if isinstance(deleg_raw, dict) else {}
        epoch_val = max(prev_cp, cp_step, 0)

        if telem_file:
            telem_state = {
                "conv_id": conv_id,
                "user_step_idx": step_idx,
                "context_epoch": epoch_val,
                "rehydrated_epoch": int(prev.get("rehydrated_epoch", -1) or -1),
                "checkpoint_scan_pos": max(prev_scan_pos, new_scan_pos),
                "user_text": user_text[:600],
                "routed_text_hash": txt_hash,
                "user_text_source": info.get("source", "compact"),
                "routed_skills": routed_skills,
                "tier_a_obligations": tier_a_obligations,
                "active_task_skills": active_task_skills,
                "active_domain_rule_ids": active_domain_rule_ids,
                "delegation_level_proposed": int(m_lvl.group(1)) if m_lvl else None,
                "skills_read": [],
                "session_skills_read": session_read,
                "pending_submitted": [],
                "failed_tools": [],
                "last_tool_failed": False,
                "fix_after_fail_count": 0,
                "mutating_actions": 0,
                "subagent_invocations": 0,
                "subagent_kinds": [],
                "memory_written": False,
                "skill_updated": False,
                "last_checkpoint_step": max(prev_cp, cp_step),
                "compactions_seen": int(prev.get("compactions_seen", 0) or 0),
                "workflow_modes": wf_modes,
                "fable_requested": bool(deleg_info.get("fable_requested", False)),
                "carbon_requested": bool(deleg_info.get("carbon_requested", False)),
                "argon_requested": bool(deleg_info.get("argon_requested", False)),
                "plan_written": False,
                "verification_ran": False,
                "last_verification_failed": False,
                "code_mutations_since_verify": 0,
            }
            fd = _lock(str(telem_file))
            try:
                if fd is not None:
                    try:
                        cur_t = _load_telemetry(telem_file, conv_id)  # fresh read under the lock
                        for carry_key in SESSION_CARRY_KEYS:
                            if carry_key in cur_t:
                                telem_state[carry_key] = cur_t[carry_key]
                    except Exception:
                        pass
                    _write_atomic(telem_file, json.dumps(telem_state, ensure_ascii=False))
            finally:
                _unlock(fd)

        if len(cache_data) > 120:
            cache_data = dict(list(cache_data.items())[-80:])
        _cache_touch(cache_data, cache_key, hint)
        if conv_routed_key:
            _cache_touch(cache_data, conv_routed_key, cache_key)
        _cache_touch(cache_data, "_last_conv_id", conv_id)
        _save_cache(cache_data)

        traj_draft_note = ""
        if conv_id:
            try:
                t_state = Path(os.environ.get("AGY_STATE_DIR") or str(Path.home() / ".gemini" / "antigravity-bridge" / "state"))
                t_dir = Path(os.environ.get("AGY_TRAJECTORY_DRAFTS_DIR") or (t_state / "trajectory_drafts"))
                # v7.5: the Stop hook writes the draft as `<_safe_cid(conv_id)>.json`; the old `[:120]` name with `.` kept
                # and `_` substitution missed it. `safe_cid` (telemetry file id, set above) is exactly that id.
                d_file = t_dir / f"{safe_cid}.json"
                if (
                    safe_cid
                    and d_file.is_file()
                    and not telem_state.get("traj_remember_seen")
                    and not telem_state.get("traj_draft_injected")
                ):
                    traj_draft_note = (
                        f"[🧭 TRAJECTORY DRAFT READY] Черновик отладочной траектории сессии сохранён в `{d_file}` — "
                        "при завершении задачи зафиксируй подтверждённую причину и отброшенные гипотезы через "
                        "`@bridge remember --type trajectory --slug <slug> --description \"...\" --content-file <note.md>`."
                    )
                    telem_state["traj_draft_injected"] = True
                    fd_d = _lock(str(telem_file))
                    try:
                        if fd_d is not None:
                            _write_atomic(telem_file, json.dumps(telem_state, ensure_ascii=False))
                    finally:
                        _unlock(fd_d)
            except Exception:
                pass

        steps: list[dict[str, Any]] = []
        if rehydrate_step:
            steps.append(rehydrate_step)
        ephemeral_combined = "\n\n".join(x for x in (hint, drained_pending, traj_draft_note) if x)
        if ephemeral_combined:
            steps.append({"ephemeralMessage": ephemeral_combined})
        return _emit_steps_or_empty(steps)
    except Exception:
        print("{}")
        return 0


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        print("{}")
