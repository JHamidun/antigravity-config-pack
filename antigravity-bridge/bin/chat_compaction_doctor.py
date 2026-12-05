#!/usr/bin/env python3
"""Read-only chat health scan and atomic swarm metadata backup/recovery."""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sqlite3
import sys
import tempfile
from pathlib import Path

AGY_ROOT = Path.home() / ".gemini" / "antigravity"
_STATE_DIR = Path(os.environ.get("AGY_STATE_DIR") or str(Path.home() / ".gemini" / "antigravity-bridge" / "state"))
BACKUP_DIR = _STATE_DIR / "chats-backup"
REPORT_PATH = _STATE_DIR / "forensics" / "chat_compaction_health.json"
REPAIR_SCRIPT = Path.home() / ".gemini" / "antigravity-bridge" / "tools" / "repair_agy_trajectory.py"
TAIL_LIMIT = 3 * 1024**2
WAL_LIMIT = 20 * 1024**2
CHECKPOINT = re.compile(rb'"type"\s*:\s*"CHECKPOINT"')


def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


def valid_members(data: bytes) -> bool:
    if not data or b"\x00" in data:
        return False
    try:
        value = json.loads(data)
        return isinstance(value, (dict, list)) and bool(value)
    except (ValueError, UnicodeError):
        return False


def backup_swarms(root: Path = AGY_ROOT, backup: Path = BACKUP_DIR) -> dict:
    result = {"backed_up": 0, "restored": 0, "errors": []}
    for members in (root / "brain").glob("*/.system_generated/swarm/members.json"):
        cid = members.parents[2].name
        dest = backup / "swarm-members" / f"{cid}.members.json"
        try:
            data = members.read_bytes()
            if valid_members(data):
                atomic_write(dest, data)
                result["backed_up"] += 1
            elif b"\x00" in data and dest.is_file():
                saved = dest.read_bytes()
                # Recheck the live file: don't overwrite a concurrent healthy writer.
                if valid_members(saved) and members.read_bytes() == data:
                    atomic_write(members, saved)
                    with (backup / "swarm-restores.log").open("a", encoding="utf-8") as fh:
                        fh.write(f"{datetime.datetime.now(datetime.timezone.utc).isoformat()} restored {cid}\n")
                    result["restored"] += 1
        except (OSError, ValueError) as exc:
            result["errors"].append({"conversation_id": cid, "error": str(exc)})
    return result


def transcript_tail_bytes(path: Path) -> int:
    """Count bytes after the last checkpoint line, with bounded memory even for 90 MB lines."""
    offset = checkpoint_end = 0
    overlap = b""
    checkpoint_line = False
    with path.open("rb") as fh:
        while block := fh.read(256 * 1024):
            for piece in block.splitlines(keepends=True):
                checkpoint_line = checkpoint_line or bool(CHECKPOINT.search(overlap + piece))
                offset += len(piece)
                if piece.endswith(b"\n"):
                    if checkpoint_line:
                        checkpoint_end = offset
                    checkpoint_line, overlap = False, b""
                else:
                    overlap = (overlap + piece)[-128:]
    if checkpoint_line:
        checkpoint_end = offset
    return offset - checkpoint_end


def scan_chats(root: Path = AGY_ROOT) -> dict:
    chats = {}
    def chat(cid):
        return chats.setdefault(cid, {"conversation_id": cid, "issues": [], "bloated": False})

    for db in (root / "conversations").glob("*.db"):
        item = chat(db.stem)
        conn = None
        try:
            item["db_bytes"] = db.stat().st_size
            wal = db.with_name(db.name + "-wal")
            item["wal_bytes"] = wal.stat().st_size if wal.exists() else 0
            if item["wal_bytes"] > WAL_LIMIT:
                item["issues"].append("huge_wal")
                item["bloated"] = True
            conn = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.3)
            conn.execute("PRAGMA query_only=ON")
            # Inspect lengths in SQLite; never pull raw trajectory blobs into Python.
            columns = {r[1] for r in conn.execute("PRAGMA table_info(steps)")}
            if {"status", "step_payload"} <= columns:
                count, biggest = conn.execute(
                    "SELECT COUNT(*), COALESCE(MAX(length(step_payload)),0) FROM steps "
                    "WHERE status=3 AND length(step_payload)>?", (TAIL_LIMIT,)
                ).fetchone()
                item.update(oversized_status3_steps=count, largest_status3_bytes=biggest)
                if count:
                    item["issues"].append("oversized_status3_steps")
                    item["bloated"] = True
            item["db_status"] = "read_only_ok"
        except (OSError, sqlite3.Error) as exc:
            item["db_status"] = "skipped"
            item["db_error"] = str(exc)
        finally:
            if conn is not None:
                conn.close()

    for brain in (root / "brain").glob("*"):
        if not brain.is_dir():
            continue
        item = chat(brain.name)
        members = brain / ".system_generated/swarm/members.json"
        try:
            if members.exists():
                data = members.read_bytes()
                if b"\x00" in data:
                    item["issues"].append("null_corrupted_swarm_members")
                elif not valid_members(data):
                    item["issues"].append("invalid_or_empty_swarm_members")
            transcript = brain / ".system_generated/logs/transcript.jsonl"
            if transcript.exists():
                item["transcript_tail_bytes"] = transcript_tail_bytes(transcript)
                if item["transcript_tail_bytes"] > TAIL_LIMIT:
                    item["issues"].append("oversized_uncompacted_tail")
                    item["bloated"] = True
        except OSError as exc:
            item["scan_error"] = str(exc)

    repair_exists = REPAIR_SCRIPT.is_file()
    for cid, item in chats.items():
        if item["bloated"] and repair_exists and (root / "conversations" / f"{cid}.db").is_file():
            item["remediation_command"] = (
                f'python "{REPAIR_SCRIPT}" "{root / "conversations" / (cid + ".db")}" --apply'
            )
    return {"generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "repair_script_exists": repair_exists, "chats": sorted(chats.values(), key=lambda c: c["conversation_id"]),
            "bloated_chats": sum(c["bloated"] for c in chats.values()),
            "chats_with_issues": sum(bool(c["issues"]) for c in chats.values())}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scan", action="store_true")
    parser.add_argument("--backup-swarms", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    report = {}
    if args.backup_swarms:
        report["swarm_maintenance"] = backup_swarms()
    if args.scan or not args.backup_swarms:
        report.update(scan_chats())
    atomic_write(REPORT_PATH, json.dumps(report, ensure_ascii=False, indent=2).encode("utf-8"))
    if args.json:
        print(json.dumps(report, ensure_ascii=False))
    else:
        print(f'Chat health: {report.get("bloated_chats", 0)} bloated; report: {REPORT_PATH}')
        if "swarm_maintenance" in report:
            print("Swarm maintenance: " + json.dumps(report["swarm_maintenance"]))
        for item in report.get("chats", []):
            if item["issues"]:
                print(f'{item["conversation_id"]}: {", ".join(item["issues"])}')
            if item.get("remediation_command"):
                print(item["remediation_command"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
