#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""harvest_recent_chats_memory.py — Read-only memory candidate harvester for Antigravity.

Scans:
1. Recent owner (`role='user'`) messages in `the state directory/agy_chats.db`
   (fallback `~/.gemini/antigravity-bridge/memory-index/agy_chats.db`)
   for high-signal correction/preference cues (`без моего апрува`, `никогда не`, `всегда`,
   `запомни`, `не так`, `ты опять`, `я не просил`, `перестань`, `хватит`, `на будущее`).
2. Unclosed multi-failure debugging drafts in `the state directory/trajectory_drafts/*.json`.

Writes deduplicated candidate markdown files ONLY into:
  `~/.gemini/antigravity-bridge/memory/_drafts/_draft_*.md`
(prefixed with `_` inside `_drafts/`, so they are never indexed into live memory until promoted).
Strictly read-only everywhere else: never mutates or deletes files outside `_drafts/`.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any

HOME = Path.home()
AGY_BRIDGE_DIR = HOME / ".gemini" / "antigravity-bridge"
STATE_DIR = Path(os.environ.get("AGY_STATE_DIR") or str(Path.home() / ".gemini" / "antigravity-bridge" / "state"))
PRIMARY_CHATS_DB = Path(os.environ.get("AGY_CHATS_DB") or (STATE_DIR / "agy_chats.db"))
FALLBACK_CHATS_DB = AGY_BRIDGE_DIR / "memory-index" / "agy_chats.db"
TRAJECTORY_DRAFTS_DIR = STATE_DIR / "trajectory_drafts"
DRAFTS_OUT_DIR = AGY_BRIDGE_DIR / "memory" / "_drafts"

OWNER_CUE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("без моего апрува", re.compile(r"\bбез\s+моего\s+апрува\b", re.I)),
    ("никогда не", re.compile(r"\bникогда\s+не\b", re.I)),
    ("запомни", re.compile(r"\bзапомни(?:те)?\b", re.I)),
    ("ты опять", re.compile(r"\bты\s+опять\b", re.I)),
    ("я не просил", re.compile(r"\bя\s+(?:же\s+)?не\s+просил\b", re.I)),
    ("перестань", re.compile(r"\bперестань(?:те)?\b", re.I)),
    ("хватит", re.compile(r"\bхватит\b", re.I)),
    ("на будущее", re.compile(r"\bна\s+будущее\b", re.I)),
    ("не так", re.compile(r"(?:^|[,.;!?\s])не\s+так(?:[,.;!?\s]|$)", re.I)),
    ("всегда", re.compile(r"\bвсегда\s+[а-яёa-z]{3,}", re.I)),
)

# Ignore pasted specs, swarm briefs, or code blocks masquerading as short owner turns
NOISE_RE = re.compile(
    r"(?:^@coordinator\b|^\[Message\]\s+timestamp=|STRICT\s+OWNERSHIP:|DELIVERABLES:|```)",
    re.I | re.M,
)


def resolve_chats_db() -> Path | None:
    for candidate in (PRIMARY_CHATS_DB, FALLBACK_CHATS_DB):
        if candidate.is_file():
            return candidate
    return None


def _parse_iso_dt(raw: str) -> datetime.datetime | None:
    s = (raw or "").strip()
    if not s:
        return None
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(datetime.timezone.utc)
    except ValueError:
        return None


def _detect_cues(text: str) -> list[str]:
    norm = text.replace("ё", "е")
    return [label for label, rx in OWNER_CUE_PATTERNS if rx.search(norm)]


def _atomic_write_draft(path: Path, content: str) -> bool:
    """Write a `_draft_*.md` file inside `DRAFTS_OUT_DIR` only if absent or changed. Returns True if created."""
    DRAFTS_OUT_DIR.mkdir(parents=True, exist_ok=True)
    # Hard safety guard: never write outside DRAFTS_OUT_DIR or without leading `_`
    if os.path.normcase(os.path.abspath(str(path.parent))) != os.path.normcase(os.path.abspath(str(DRAFTS_OUT_DIR))):
        raise RuntimeError(f"Refusing write outside _drafts: {path}")
    if not path.name.startswith("_"):
        raise RuntimeError(f"Draft filename must start with '_': {path.name}")
    if path.is_file():
        return False
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(content, encoding="utf-8", newline="\n")
        os.replace(tmp, path)
        return True
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def harvest(days: int = 14, max_candidates: int = 40) -> dict[str, Any]:
    now_utc = datetime.datetime.now(datetime.timezone.utc)
    cutoff_utc = now_utc - datetime.timedelta(days=max(1, int(days)))
    cutoff_iso = cutoff_utc.strftime("%Y-%m-%d")

    chats_db = resolve_chats_db()
    scanned_user_msgs = 0
    feedback_candidates: list[dict[str, Any]] = []
    seen_hashes: set[str] = set()

    if chats_db is not None:
        con = sqlite3.connect(f"file:{chats_db.as_posix()}?mode=ro", uri=True, timeout=15.0)
        try:
            rows = con.execute(
                """
                SELECT m.conv_id, COALESCE(c.title, ''), m.step_index, m.created_at, m.content
                FROM agy_messages_fts m
                LEFT JOIN agy_conversations c ON c.conv_id = m.conv_id
                WHERE m.role = 'user' AND m.created_at >= ?
                ORDER BY m.created_at DESC
                """,
                (cutoff_iso,),
            ).fetchall()
        finally:
            con.close()

        for conv_id, title, step_idx, created_at, content in rows:
            dt = _parse_iso_dt(str(created_at or ""))
            if dt is not None and dt < cutoff_utc:
                continue
            scanned_user_msgs += 1
            text = (content or "").strip()
            if len(text) < 12 or len(text) > 1800 or NOISE_RE.search(text):
                continue
            cues = _detect_cues(text)
            if not cues:
                continue
            norm_key = re.sub(r"\s+", " ", text.lower())[:300]
            sig = hashlib.sha1(norm_key.encode("utf-8", errors="replace")).hexdigest()[:12]
            if sig in seen_hashes:
                continue
            seen_hashes.add(sig)
            day_str = (str(created_at or "")[:10]) or now_utc.strftime("%Y-%m-%d")
            conv_short = re.sub(r"[^a-zA-Z0-9]", "", str(conv_id))[:8] or "chat"
            fname = f"_draft_feedback_{day_str}_{conv_short}_s{int(step_idx or 0)}_{sig[:6]}.md"
            draft_path = DRAFTS_OUT_DIR / fname
            preview = re.sub(r"\s+", " ", text)[:180]
            md = (
                "---\n"
                f'name: "draft-feedback-{conv_short}-s{int(step_idx or 0)}"\n'
                "type: feedback\n"
                "status: draft\n"
                f"date: {day_str}\n"
                f"description: {json.dumps(preview, ensure_ascii=False)}\n"
                "---\n\n"
                f"# Owner Correction / Preference Candidate (`{conv_id}`)\n\n"
                f"- **Conversation**: `{conv_id}` ({title[:120] or 'untitled'})\n"
                f"- **Created at**: `{created_at}` · **Step**: `{step_idx}`\n"
                f"- **Matched cues**: {', '.join(f'`{c}`' for c in cues)}\n\n"
                "## Verbatim Owner Message\n\n"
                f"> {text.replace(chr(10), chr(10) + '> ')}\n\n"
                "## Promotion Command\n\n"
                "Review, refine **Why** + **How to apply**, and promote via `@bridge remember --type feedback ...`.\n"
            )
            created_new = _atomic_write_draft(draft_path, md)
            feedback_candidates.append(
                {
                    "kind": "feedback_cue",
                    "conv_id": conv_id,
                    "step_index": step_idx,
                    "created_at": created_at,
                    "cues": cues,
                    "preview": preview,
                    "draft_file": str(draft_path),
                    "written_new": created_new,
                }
            )
            if len(feedback_candidates) >= max_candidates:
                break

    trajectory_candidates: list[dict[str, Any]] = []
    scanned_traj_files = 0
    if TRAJECTORY_DRAFTS_DIR.is_dir():
        for jf in sorted(TRAJECTORY_DRAFTS_DIR.glob("*.json")):
            try:
                st = jf.stat()
            except OSError:
                continue
            mtime_utc = datetime.datetime.fromtimestamp(st.st_mtime, tz=datetime.timezone.utc)
            if mtime_utc < cutoff_utc:
                continue
            scanned_traj_files += 1
            try:
                data = json.loads(jf.read_text(encoding="utf-8", errors="replace"))
            except ValueError:
                continue
            if not isinstance(data, dict) or data.get("closed"):
                continue
            failures = [f for f in (data.get("failures") or []) if isinstance(f, dict)]
            # Filter out benign read-only / range-read / missing-probe noise so only real multi-error debugging surfaces
            real_failures = [
                f
                for f in failures
                if not any(
                    benign in str(f.get("err") or "")
                    for benign in ("file does not exist", "Duplicate Range-Read", "beyond the content length")
                )
            ]
            if len(real_failures) < 2:
                continue
            conv_id = str(data.get("conv_id") or jf.stem)
            conv_short = re.sub(r"[^a-zA-Z0-9]", "", conv_id)[:8] or "traj"
            day_str = str(data.get("created_at") or mtime_utc.strftime("%Y-%m-%d"))[:10]
            sig = hashlib.sha1(jf.name.encode("utf-8")).hexdigest()[:6]
            fname = f"_draft_trajectory_{day_str}_{conv_short}_{sig}.md"
            draft_path = DRAFTS_OUT_DIR / fname
            bullets = "\n".join(
                f"- step `{f.get('step')}` (`{f.get('tool')}`): `{str(f.get('err') or '')[:200]}`"
                for f in real_failures[:8]
            )
            md = (
                "---\n"
                f'name: "draft-trajectory-{conv_short}"\n'
                "type: trajectory\n"
                "status: draft\n"
                f"date: {day_str}\n"
                f'description: "Unclosed debugging trajectory candidate ({len(real_failures)} tool failures) in {conv_short}"\n'
                "---\n\n"
                f"# Trajectory Candidate (`{conv_id}`)\n\n"
                f"- **Source draft**: `{jf}`\n"
                f"- **Created at**: `{data.get('created_at', '')}`\n\n"
                "## Recorded Failures\n\n"
                f"{bullets}\n"
            )
            created_new = _atomic_write_draft(draft_path, md)
            trajectory_candidates.append(
                {
                    "kind": "trajectory_draft",
                    "conv_id": conv_id,
                    "created_at": data.get("created_at", ""),
                    "failure_count": len(real_failures),
                    "draft_file": str(draft_path),
                    "written_new": created_new,
                }
            )

    total_drafts_on_disk = sum(1 for p in DRAFTS_OUT_DIR.glob("_*.md") if p.is_file())
    written_new_total = sum(1 for x in (*feedback_candidates, *trajectory_candidates) if x["written_new"])

    return {
        "ok": True,
        "days": days,
        "cutoff_utc": cutoff_utc.isoformat(timespec="seconds"),
        "chats_db": str(chats_db) if chats_db else None,
        "drafts_dir": str(DRAFTS_OUT_DIR),
        "scanned_user_messages": scanned_user_msgs,
        "scanned_trajectory_drafts": scanned_traj_files,
        "feedback_candidates_found": len(feedback_candidates),
        "trajectory_candidates_found": len(trajectory_candidates),
        "written_new_drafts": written_new_total,
        "total_drafts_in_dir": total_drafts_on_disk,
        "feedback_candidates": feedback_candidates[:15],
        "trajectory_candidates": trajectory_candidates[:10],
    }


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Read-only owner-cue & trajectory candidate harvester -> memory/_drafts/")
    ap.add_argument("--days", type=int, default=14, help="Lookback window in days (default: 14)")
    ap.add_argument("--max-candidates", type=int, default=40, help="Max feedback candidates per run")
    ap.add_argument("--json", action="store_true", help="Emit JSON report to stdout")
    args = ap.parse_args(argv)

    res = harvest(days=args.days, max_candidates=args.max_candidates)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(
            f"[Harvester] days={res['days']} | db={res['chats_db']} | "
            f"scanned_msgs={res['scanned_user_messages']} -> feedback={res['feedback_candidates_found']}, "
            f"trajectories={res['trajectory_candidates_found']} | new_drafts={res['written_new_drafts']} "
            f"(total in _drafts/: {res['total_drafts_in_dir']})"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
