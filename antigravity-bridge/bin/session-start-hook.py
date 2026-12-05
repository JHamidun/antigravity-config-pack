#!/usr/bin/env python3
"""Antigravity SessionStart Hook v3.2:
Injects system local time, home volume free space guard, top live Claude Code sessions (<20ms via head/tail seek),
and the full live MEMORY.md (Active Operations, Systems, Projects, Tools, Session Experience) + Antigravity MEMORY_AGY.md.

v3.2: keeps up to 250 newest subagent .db files live (was 50; total .db stays <= 450 of the ~500 prune cap) and checks
the warm daemons :8215 (skill_router_head.py) / :8216 (frida_decision_daemon.py) with a bare TCP connect, spawning a
down one detached without waiting (was: `import skill_router_head` ~1.5 s + a WMI fallback that could block 15 s).
v3.3 (2026-11-10, Wave 2): root-chat restore is atomic like the subagent one; one chat's file race no longer aborts the
protection pass for all the others; `_safe_sqlite_copy` closes its connections on every path (no stuck `.db.tmp`);
the top-sessions refresher lock is an O_EXCL create (parallel session starts spawn exactly one scan).
v3.4 (2026-11-18, auto-memory v5.5):
- FIX: `_load_supersede_overlay` used `BRIDGE_DIR` and `time`, neither defined here (since 37cbdea, 2026-11-15): the
  NameError was swallowed and EVERY session start silently lost both the Claude MEMORY.md snapshot and the
  MEMORY_AGY.md digest (only TOP-INSTINCTS and the co-op feed got through).
- Memory auto-sync: when the newest note in `antigravity-bridge/memory/` is newer than `unified_notes_index.json`
  (+2 s), a detached `pythonw unified_memory_engine.py sync --no-wait` refreshes the index (cooldown 120 s,
  `tmp/mem_sync_stamp.json`); the check is one scandir (~2 ms) and never waits for the sync.
- MEMORY_AGY.md digest: deduplicated latest active entries — pinned owner `feedback` rules plus the newest
  project / trajectory / reference notes, one entry per note (a re-dated note of the same slug counts once), each line
  cut at a word boundary with its `file.md` pointer kept, superseded notes swapped for their successor. Only the
  candidates are resolved (was: every one of ~680 bullets opened its note file).
v3.5: all chat protection, swarm recovery, sync checks, daemon probes and memory digest assembly run detached.
The regular hook reads cached snapshots; active WAL conversations are skipped, and SQLite snapshot failures
never fall back to an inconsistent raw copy. Daily consolidation is rate limited independently of chat backups.
v7.5 (2026-11-25):
- Workspace-aware memory: the payload is read from stdin without ever blocking (daemon thread on the raw fd, joined
  for <= 0.25 s); a real project folder in `workspacePaths[0]` / `cwd` adds `--- WORKSPACE MEMORY (<slug>) ---` with up
  to 4 active project / feedback / gotcha notes that mention the folder name. The detached refresher matches them
  against the unified index and keeps `tmp/workspace_memory_map.json`; the hook only reads that small map.
- No synchronous PowerShell: the skills sync is started through `_spawn_detached`.
- The detached maintenance worker drains the skill-prototype queue once a day (`promote_pending_prototypes.py`) and
  sweeps week-old `*.lock`, `goal_state_*`, `skill_gate_*`, `turn_failflag_*` files next to `turn_telemetry_*.json`.
- The banner's script count is the sync stamp's `copied_scripts`, else a number the refresher counted, else absent.
- Sandbox switches: AGY_HOOK_TMP_DIR (tmp dir), AGY_STATE_DIR (the state directory), AGY_HOOK_NO_SPAWN=1 (no process).
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

CLAUDE_PROJECTS = Path.home() / ".claude/projects"
CLAUDE_SKILLS_DIR = Path.home() / ".claude/skills"
# v7.5: env overrides for tests / hooks_selfcheck (same convention as the sibling hooks). AGY_HOOK_TMP_DIR replaces the
# tmp dir - the parent of SYNC_STAMP_FILE, i.e. every stamp / lock / cache this hook writes; AGY_STATE_DIR replaces
# the state directory (chat backups, swarm status). With both unset the paths are exactly the ones used before.
SYNC_STAMP_FILE = Path(os.environ.get("AGY_HOOK_TMP_DIR") or (Path.home() / ".gemini/antigravity-bridge/tmp")) / "skills_sync_stamp.json"
SYNC_SCRIPT =Path.home() / ".gemini/antigravity-bridge/bin/sync_claude_skills.py"
BRIDGE_MEMORY_MD = Path.home() / ".gemini" / "antigravity-bridge" / "memory" / "MEMORY.md"
AGY_MEMORY_MD = Path.home() / ".gemini/antigravity-bridge/memory/MEMORY_AGY.md"
TOP_INSTINCTS_MD = Path.home() / ".gemini/antigravity-bridge/memory/TOP_INSTINCTS.md"
UNIFIED_INDEX_JSON = Path.home() / ".gemini/antigravity-bridge/memory-index/unified_notes_index.json"
AGY_ROOT = Path.home() / ".gemini/antigravity"
AGY_SUMMARIES_DB = AGY_ROOT / "conversation_summaries.db"
AGY_STATE_DIR = Path(os.environ.get("AGY_STATE_DIR") or str(Path.home() / ".gemini" / "antigravity-bridge" / "state"))  # v7.5: env override (tests)
AGY_CHATS_BACKUP_DIR = AGY_STATE_DIR / "chats-backup"
TITLE_RE =re.compile(r'"customTitle"\s*:\s*"([^"]+)"')

# Subagent .db files kept live in conversations/ (was 50: recent subagents got archived and vanished from the UI)
MAX_LIVE_SUBAGENTS = 250
MIN_LIVE_SUBAGENTS = 50
TOTAL_DB_BUDGET = 450

# Warm daemons the PreInvocation / Stop hooks talk to. Probed with a bare TCP connect (no `import skill_router_head`,
# which costs ~1.5 s, and no blocking WMI fallback); a down daemon is spawned detached and NOT waited for.
BRIDGE_DIR = Path.home() / ".gemini/antigravity-bridge"
BIN_DIR = BRIDGE_DIR / "bin"
PYTHONW_EXE = Path(sys.executable).with_name("pythonw.exe")
DAEMONS: tuple[dict, ...] = (
    {"name": "router", "port": 8215, "script": "skill_router_head.py", "args": ("-B", "{script}", "serve", "--port", "{port}"),
     "env": "AGY_ROUTER_PORT"},
    {"name": "FRIDA", "port": 8216, "script": "frida_decision_daemon.py", "args": ("{script}", "serve"),
     "env": "AGY_FRIDA_PORT"},
)
DAEMON_PROBE_TIMEOUT_S = 0.15
DAEMON_SPAWN_STAMP = SYNC_STAMP_FILE.parent / "daemon_spawn_stamp.json"
DAEMON_RESPAWN_COOLDOWN_S = 90.0  # FRIDA needs ~10-60 s to load; do not stack spawns from parallel sessions

# "Recent Claude Code chats" come from a cache refreshed by a detached copy of this script
TOP_SESSIONS_CACHE = SYNC_STAMP_FILE.parent / "top_claude_sessions.json"
TOP_SESSIONS_LOCK = SYNC_STAMP_FILE.parent / "top_claude_sessions.lock"
TOP_SESSIONS_MAX_AGE_S = 300.0
TOP_SESSIONS_LOCK_TTL_S = 180.0
# Restoring archived subagent .db files back into conversations/ is bounded per run (the first run after raising
# the cap restored 196 files in ~15 s of a 20 s hook timeout) and atomic (`.restoring` temp + os.replace), so a
# hook killed mid-copy never leaves a truncated .db where Antigravity loads it. The rest follows on later runs.
RESTORE_BUDGET_S = 4.0
CHAT_MAINT_LOCK_TTL_S = 300.0
CHAT_BACKUP_TTL_S = 600.0
ACTIVE_WAL_SECONDS = 90.0


def _active_wal(db: Path) -> bool:
    try:
        return time.time() - db.with_name(db.name + "-wal").stat().st_mtime < ACTIVE_WAL_SECONDS
    except FileNotFoundError:
        return False
    except OSError:
        return True  # uncertain file state: leave the live conversation alone


def _stamp_fresh(path: Path, ttl: float) -> bool:
    try:
        return 0 <= time.time() - float(json.loads(path.read_text(encoding="utf-8"))["ts"]) < ttl
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _claim_chat_maintenance() -> str:
    """Reserve the worker before spawning, so simultaneous SessionStarts cannot stack copies."""
    import uuid
    lock = SYNC_STAMP_FILE.parent / "chat_maint.lock"
    try:
        lock.parent.mkdir(parents=True, exist_ok=True)
        try:
            if time.time() - lock.stat().st_mtime < CHAT_MAINT_LOCK_TTL_S:
                return ""
            lock.unlink()
        except FileNotFoundError:
            pass
        token = uuid.uuid4().hex
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        with os.fdopen(fd, "w", encoding="ascii") as fh:
            fh.write(token)
        return token
    except OSError:
        return ""


def _release_chat_maintenance(token: str) -> None:
    lock = SYNC_STAMP_FILE.parent / "chat_maint.lock"
    try:
        if lock.read_text(encoding="ascii") == token:
            lock.unlink(missing_ok=True)
    except OSError:
        pass


def trigger_background_chat_maintenance() -> bool:
    if _stamp_fresh(SYNC_STAMP_FILE.parent / "chats_backup_stamp.json", CHAT_BACKUP_TTL_S):
        return False
    token = _claim_chat_maintenance()
    if not token:
        return False
    exe = str(PYTHONW_EXE if PYTHONW_EXE.is_file() else Path(sys.executable))
    if _spawn_detached([exe, "-B", str(Path(__file__).resolve()),
                        "--background-chat-maintenance", "--maintenance-lock-token", token], {}):
        return True
    _release_chat_maintenance(token)
    return False


def background_chat_maintenance(token: str = "") -> None:
    lock = SYNC_STAMP_FILE.parent / "chat_maint.lock"
    if token:
        try:
            if lock.read_text(encoding="ascii") != token:
                return
        except OSError:
            return
    else:
        token = _claim_chat_maintenance()
    if not token:
        return
    try:
        stamp = SYNC_STAMP_FILE.parent / "chats_backup_stamp.json"
        if _stamp_fresh(stamp, CHAT_BACKUP_TTL_S):
            return
        from chat_compaction_doctor import atomic_write, backup_swarms
        backup_and_protect_agy_chats(force=True)
        backup_swarms(AGY_ROOT, AGY_CHATS_BACKUP_DIR)
        daily_stamp = SYNC_STAMP_FILE.parent / "daily_memory_consolidate_stamp.json"
        if not _stamp_fresh(daily_stamp, 86400.0) and ENGINE_SCRIPT.is_file():
            exe = str(PYTHONW_EXE if PYTHONW_EXE.is_file() else Path(sys.executable))
            if _spawn_detached([exe, "-B", str(ENGINE_SCRIPT), "sync", "--consolidate"], {}):
                atomic_write(daily_stamp, json.dumps({"ts": time.time()}).encode("utf-8"))
        try:
            # v7.5: daily prototype promotion (at most once per 24 h; the stamp is written only after a successful
            # spawn, so a failed spawn is retried by the next maintenance run; no script -> nothing happens).
            proto_stamp = SYNC_STAMP_FILE.parent / "daily_proto_promote_stamp.json"
            if not _stamp_fresh(proto_stamp, 86400.0) and PROMOTE_SCRIPT.is_file():
                exe = str(PYTHONW_EXE if PYTHONW_EXE.is_file() else Path(sys.executable))
                if _spawn_detached([exe, "-B", str(PROMOTE_SCRIPT), "--apply", "--limit", str(PROMOTE_DAILY_LIMIT)], {}):
                    atomic_write(proto_stamp, json.dumps({"ts": time.time()}).encode("utf-8"))
        except Exception:
            pass
        trigger_background_skill_sync_if_needed()
        trigger_memory_autosync_if_needed()
        atomic_write(stamp, json.dumps({"ts": time.time()}).encode("utf-8"))
    finally:
        _release_chat_maintenance(token)


def _safe_sqlite_copy(src_db: Path, dst_db: Path) -> bool:
    """Copy a live SQLite database consistently (including WAL frames) via sqlite3 backup API.

    v3.3: both connections are closed on EVERY path before the temp file is touched — on Windows an open handle made
    `unlink` of the half-written `.db.tmp` fail ("file in use"), leaving it behind on each failed backup.
    """
    import sqlite3
    if _active_wal(src_db):
        return False
    dst_db.parent.mkdir(parents=True, exist_ok=True)
    tmp_dst = dst_db.with_suffix(".db.tmp")
    src_conn = dst_conn = None
    ok = False
    try:
        src_conn = sqlite3.connect(src_db.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.3)
        dst_conn = sqlite3.connect(str(tmp_dst), timeout=0.5)
        deadline = time.monotonic() + RESTORE_BUDGET_S
        def progress(status, remaining, total):
            if time.monotonic() > deadline or _active_wal(src_db):
                raise TimeoutError("Chat became active or backup budget expired")
        with dst_conn:
            src_conn.backup(dst_conn, pages=256, progress=progress, sleep=0.01)
        ok = True
    except Exception:
        ok = False
    finally:
        for c in (dst_conn, src_conn):
            if c is not None:
                try:
                    c.close()
                except Exception:
                    pass
    try:
        if ok and tmp_dst.is_file() and tmp_dst.stat().st_size > 0:
            tmp_dst.replace(dst_db)
            return True
    except OSError:
        pass
    try:
        tmp_dst.unlink(missing_ok=True)
    except OSError:
        pass
    return False  # a failed SQLite snapshot must never fall back to copying an inconsistent live DB


def _atomic_file_copy(src: Path, dst: Path) -> bool:
    """`shutil.copy2` into a `.restoring` sibling + `os.replace`: a hook killed mid-copy (20 s timeout) never leaves a
    truncated file where Antigravity / the backup set reads it (stale `.restoring` files are swept on the next run)."""
    import shutil
    tmp = dst.with_name(dst.name + ".restoring")
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, tmp)
        os.replace(tmp, dst)
        return True
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        return False


def backup_and_protect_agy_chats(force: bool = False) -> int:
    """Two-way root-chat protection & subagent eviction so Antigravity's ~500-file pruneTrajectory never loses or unloads a root chat."""
    import shutil
    import sqlite3
    if not AGY_SUMMARIES_DB.is_file():
        return 0
    import time as _t
    bak_stamp = SYNC_STAMP_FILE.parent / "chats_backup_stamp.json"
    now_ts = _t.time()
    if not force and bak_stamp.is_file():
        try:
            if (now_ts - float(json.loads(bak_stamp.read_text(encoding="utf-8")).get("ts", 0.0))) < 600.0:
                return 0
        except Exception:
            pass
    copied = 0
    conn: sqlite3.Connection | None = None
    try:
        AGY_CHATS_BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        sub_backup_dir = AGY_CHATS_BACKUP_DIR / "subagents"
        sub_backup_dir.mkdir(parents=True, exist_ok=True)
        if _active_wal(AGY_SUMMARIES_DB):
            return 0
        conn = sqlite3.connect(AGY_SUMMARIES_DB.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.3)

        # 1. Keep the newest subagent .db files directly in conversations/ so the Subagents UI tab loads them
        #    immediately (never evict by a time cutoff), and archive only beyond the cap. The cap is 250, shrunk
        #    when root chats grow, so the total .db count stays <= TOTAL_DB_BUDGET (450), safely below
        #    Antigravity's ~500-file pruneTrajectory cap (2026-11-10: 86 root + 54 subagent .db -> 336 projected).
        sub_rows = conn.execute(
            "SELECT conversation_id FROM conversation_summaries WHERE COALESCE(nesting_depth, 0) > 0 ORDER BY last_modified_time DESC"
        ).fetchall()
        sub_ids = {scid for (scid,) in sub_rows}
        try:
            non_sub_dbs = sum(1 for p in (AGY_ROOT / "conversations").glob("*.db") if p.stem not in sub_ids)
        except Exception:
            non_sub_dbs = 0
        live_cap = max(MIN_LIVE_SUBAGENTS, min(MAX_LIVE_SUBAGENTS, TOTAL_DB_BUDGET - non_sub_dbs))
        restore_deadline = _t.monotonic() + RESTORE_BUDGET_S
        for stale in (AGY_ROOT / "conversations").glob("*.db.restoring"):  # left by a hook killed mid-copy
            try:
                stale.unlink()
            except OSError:
                pass
        for idx, (scid,) in enumerate(sub_rows):
            s_db = AGY_ROOT / "conversations" / f"{scid}.db"
            s_dst = sub_backup_dir / f"{scid}.db"
            if _active_wal(s_db):
                continue
            if idx < live_cap:
                if not s_db.is_file() and s_dst.is_file() and _t.monotonic() < restore_deadline:
                    tmp_db = s_db.with_name(s_db.name + ".restoring")
                    try:
                        shutil.copy2(s_dst, tmp_db)
                        os.replace(tmp_db, s_db)
                    except Exception:
                        try:
                            tmp_db.unlink(missing_ok=True)
                        except OSError:
                            pass
            elif s_db.is_file():
                try:
                    ok_bak = True
                    if not s_dst.is_file() or s_db.stat().st_size > s_dst.stat().st_size:
                        ok_bak = _safe_sqlite_copy(s_db, s_dst)
                    if ok_bak and s_dst.is_file() and s_dst.stat().st_size > 0 and not _active_wal(s_db):
                        s_db.unlink(missing_ok=True)
                        for suf in (".db-wal", ".db-shm"):
                            (AGY_ROOT / "conversations" / f"{scid}{suf}").unlink(missing_ok=True)
                except Exception:
                    pass
            # Also move any subagent .db that was previously placed in top-level chats-backup/ into chats-backup/subagents/
            top_sub_bak = AGY_CHATS_BACKUP_DIR / f"{scid}.db"
            if top_sub_bak.is_file():
                try:
                    if not s_dst.is_file() or top_sub_bak.stat().st_size > s_dst.stat().st_size:
                        shutil.copy2(top_sub_bak, s_dst)
                    top_sub_bak.unlink()
                except Exception:
                    pass

        # 2. Backup live root chats to the state directory/chats-backup\ AND auto-restore any missing root chats back to conversations/ and brain/
        rows = conn.execute(
            "SELECT conversation_id, title, last_modified_time FROM conversation_summaries WHERE COALESCE(nesting_depth, 0) = 0"
        ).fetchall()
        for cid, title, lmt in rows:
            # v3.3: one chat's race (Antigravity prunes / rotates a file between is_file() and stat()) used to abort the
            # protection pass for EVERY remaining root chat; each chat is now guarded on its own.
            try:
                copied += _protect_root_chat(conn, cid, title, lmt)
            except Exception:
                continue
    except Exception:
        pass
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
    return copied


def _protect_root_chat(conn: sqlite3.Connection, cid: str, title: str, lmt: str) -> int:
    """Back up one live root chat (.db + transcript) or restore it from the backup set; returns files written."""
    copied = 0
    src_db = AGY_ROOT / "conversations" / f"{cid}.db"
    dst_db = AGY_CHATS_BACKUP_DIR / f"{cid}.db"
    if _active_wal(src_db):
        return 0
    if src_db.is_file():
        src_wal = AGY_ROOT / "conversations" / f"{cid}.db-wal"
        wal_mtime = src_wal.stat().st_mtime if src_wal.is_file() else 0.0
        eff_mtime = max(src_db.stat().st_mtime, wal_mtime)
        if not dst_db.is_file() or eff_mtime > dst_db.stat().st_mtime + 1.0 or src_db.stat().st_size > dst_db.stat().st_size:
            if _safe_sqlite_copy(src_db, dst_db):
                copied += 1
    elif dst_db.is_file():
        # v3.3: atomic restore (was a bare copy2 straight into conversations/, where Antigravity loads it)
        if _atomic_file_copy(dst_db, src_db):
            copied += 1
    else:
        rec_md = AGY_CHATS_BACKUP_DIR / f"{cid}_fts_recovered.md"
        if not rec_md.is_file():
            fts_rows = conn.execute(
                "SELECT * FROM conversations_fts WHERE conversation_id = ?",
                (cid,),
            ).fetchall()
            if fts_rows:
                body = f"# Recovered Root Chat: {title} (`{cid}`)\n- Last Modified: `{lmt}`\n\n" + "\n\n---\n\n".join(
                    "\n".join(str(x) for x in r) for r in fts_rows
                )
                rec_md.write_text(body, encoding="utf-8")
                copied += 1
    src_tr = AGY_ROOT / "brain" / cid / ".system_generated" / "logs" / "transcript.jsonl"
    dst_tr = AGY_CHATS_BACKUP_DIR / f"{cid}.transcript.jsonl"
    if src_tr.is_file():
        if not dst_tr.is_file() or src_tr.stat().st_mtime > dst_tr.stat().st_mtime + 1.0 or src_tr.stat().st_size > dst_tr.stat().st_size:
            _atomic_file_copy(src_tr, dst_tr)
    elif dst_tr.is_file():
        _atomic_file_copy(dst_tr, src_tr)
    return copied


# v7.5: per-conversation state and O_EXCL lock files the hooks leave in tmp/ are swept once they are a week old
# (before: only turn_telemetry_*.json; ~1,500 *.lock and ~140 goal_state_* files had piled up by 2026-11-25).
STALE_TMP_MAX_AGE_S = 7 * 86400
STALE_TMP_PREFIXES = ("goal_state_", "skill_gate_", "turn_failflag_")


def _cleanup_stale_tmp(tmp_dir, max_age_s: float = STALE_TMP_MAX_AGE_S) -> int:
    """Remove stale hook service files from `tmp_dir`; returns the number of files removed.

    One scandir pass over the top level, regular files only (never a directory or a link), mtime older than
    `max_age_s`: `turn_telemetry_*.json` (as before), `*.lock`, `goal_state_*`, `skill_gate_*`, `turn_failflag_*`.
    Any other name is left alone whatever its age (`pending_inject_*.txt`, the `*.json` caches and stamps,
    `hook_errors.log`, files of other tools). Every unlink is guarded on its own: a lock that another process still
    holds open cannot be unlinked on Windows, which is exactly what should happen."""
    removed = 0
    try:
        cutoff = time.time() - float(max_age_s)
        with os.scandir(tmp_dir) as it:
            for ent in it:
                try:
                    nm = ent.name
                    if not (
                        nm.endswith(".lock")
                        or nm.startswith(STALE_TMP_PREFIXES)
                        or (nm.startswith("turn_telemetry_") and nm.endswith(".json"))
                    ):
                        continue
                    if not ent.is_file(follow_symlinks=False):
                        continue
                    if ent.stat(follow_symlinks=False).st_mtime >= cutoff:
                        continue
                    os.unlink(ent.path)
                    removed += 1
                except Exception:
                    continue
    except Exception:
        pass
    return removed


def trigger_background_skill_sync_if_needed() -> bool:
    """Fast <5ms mtime check on ~/.claude/skills; spawns the detached sync only if modified (never waits for it)."""
    try:
        _cleanup_stale_tmp(SYNC_STAMP_FILE.parent)  # v7.5: was an inline sweep of turn_telemetry_*.json only
    except Exception:
        pass
    try:
        if not CLAUDE_SKILLS_DIR.is_dir() or not SYNC_SCRIPT.is_file():
            return False
        stamp_data: dict = {}
        if SYNC_STAMP_FILE.is_file():
            try:
                loaded = json.loads(SYNC_STAMP_FILE.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    stamp_data = loaded
            except Exception:
                stamp_data = {}
        saved = float(stamp_data.get("max_mtime", 0.0) or 0.0)
        saved_synced_at = float(stamp_data.get("synced_at", 0.0) or 0.0)
        saved_dirs = stamp_data.get("dir_counts")
        skip_dirs = {".trash", "synced", "_graveyard-stubs-20260718", "_graveyard-superpowers-20260718"}
        cur_max = 0.0
        cur_claude_count = 0
        for d in CLAUDE_SKILLS_DIR.iterdir():
            if not d.is_dir():
                continue
            sk_md = d / "SKILL.md"
            if sk_md.is_file():
                mt = sk_md.stat().st_mtime
                if mt > cur_max:
                    cur_max = mt
                if not d.name.startswith((".", "_")) and d.name not in skip_dirs:
                    cur_claude_count += 1
        tier1_cfg = BIN_DIR.parent / "config" / "tier1_skills.json"
        tier1_changed = tier1_cfg.is_file() and tier1_cfg.stat().st_mtime > saved_synced_at + 0.5
        count_changed = not isinstance(saved_dirs, dict) or saved_dirs.get("claude") != cur_claude_count
        if cur_max > saved + 0.5 or tier1_changed or count_changed:
            pyw_exe = str(Path(sys.executable).with_name("pythonw.exe"))
            if not Path(pyw_exe).is_file():
                pyw_exe = sys.executable
            # v7.5: detached spawn (was a synchronous `subprocess.run(["powershell.exe", ... Invoke-CimMethod ...],
            # timeout=2.0)`, 450-900 ms whenever a sync was due). _spawn_detached already falls back to a WMI launch
            # it does not wait for when the Job Object forbids breakaway, so nothing here waits on PowerShell.
            return _spawn_detached([pyw_exe, "-B", str(SYNC_SCRIPT), "--if-changed"], {})
    except Exception:
        pass
    return False


def _port_open(port: int, timeout: float = DAEMON_PROBE_TIMEOUT_S) -> bool:
    import socket

    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False


def _spawn_detached(argv: list[str], env_overrides: dict[str, str]) -> bool:
    """Start a daemon outside the hook's Job Object without waiting for it (Popen returns in ~10 ms)."""
    import os
    if os.environ.get("AGY_HOOK_NO_SPAWN") == "1":  # v7.5: sandbox switch (tests / selfcheck) - no process is created
        return False
    import subprocess

    env = dict(os.environ)
    env.update(env_overrides)
    flags = (
        getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
        | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
        | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    )
    kw = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL,
          "close_fds": True, "cwd": str(BIN_DIR), "env": env}
    try:
        subprocess.Popen(argv, creationflags=flags | getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0x01000000), **kw)
        return True
    except OSError:
        pass  # the hook's Job Object forbids breakaway -> launch WMI without waiting in the hook
    cmd = subprocess.list2cmdline(argv).replace("'", "''")
    env_ps = "".join(f"$env:{k}='{v}'; " for k, v in env_overrides.items())
    wmi_ps = (
        f"{env_ps}$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create "
        f"-Arguments @{{CommandLine='{cmd}'; CurrentDirectory='{BIN_DIR}'}}; if ($r.ReturnValue -eq 0) {{ exit 0 }} else {{ exit 1 }}"
    )
    try:
        subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", wmi_ps],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            close_fds=True, creationflags=flags,
        )
        return True
    except Exception:
        return False


def ensure_daemons_nonblocking() -> dict[str, str]:
    """{name: "up" | "starting" | "cooldown" | "spawn_failed"} for :8215 (router) and :8216 (FRIDA) in <~0.3 s.

    A live daemon costs one loopback connect (~1-15 ms). A down one is spawned detached and never awaited:
    FRIDA needs 10-60 s to load its model; the PreInvocation hook already degrades gracefully meanwhile.
    """
    import time as _t

    stamps: dict = {}
    try:
        stamps = json.loads(DAEMON_SPAWN_STAMP.read_text(encoding="utf-8")) if DAEMON_SPAWN_STAMP.is_file() else {}
    except Exception:
        stamps = {}
    status: dict[str, str] = {}
    spawned = False
    exe = str(PYTHONW_EXE if PYTHONW_EXE.is_file() else Path(sys.executable))
    for dmn in DAEMONS:
        port = int(dmn["port"])
        if _port_open(port):
            status[dmn["name"]] = "up"
            continue
        if _t.time() - float(stamps.get(str(port), 0.0) or 0.0) < DAEMON_RESPAWN_COOLDOWN_S:
            status[dmn["name"]] = "cooldown"  # a parallel session just spawned it; it is still loading
            continue
        script = BIN_DIR / str(dmn["script"])
        if not script.is_file():
            status[dmn["name"]] = "spawn_failed"
            continue
        argv = [exe] + [a.format(script=str(script), port=port) for a in dmn["args"]]
        ok = _spawn_detached(argv, {str(dmn["env"]): str(port)})
        status[dmn["name"]] = "starting" if ok else "spawn_failed"
        stamps[str(port)] = _t.time()
        spawned = True
    if spawned:
        try:
            DAEMON_SPAWN_STAMP.parent.mkdir(parents=True, exist_ok=True)
            DAEMON_SPAWN_STAMP.write_text(json.dumps(stamps), encoding="utf-8")
        except Exception:
            pass
    return status


# v3.4 memory auto-sync: the unified index lags behind a note written outside `@bridge remember` / the PostToolUse
# live-ingest (a script, a failed worker, a note copied in by hand) until somebody runs `sync` by hand.
ENGINE_SCRIPT = BIN_DIR / "unified_memory_engine.py"
# v7.5: the skill-prototype queue (pending_prototypes.jsonl) is drained once a day by the detached maintenance worker.
PROMOTE_SCRIPT = BIN_DIR / "promote_pending_prototypes.py"
PROMOTE_DAILY_LIMIT = 8
MEM_SYNC_STAMP =SYNC_STAMP_FILE.parent / "mem_sync_stamp.json"
MEM_SYNC_COOLDOWN_S = 120.0
MEM_SYNC_SLACK_S = 2.0
MEM_INDEX_FILE_NAMES = frozenset({"MEMORY.md", "MEMORY_AGY.md", "TOP_INSTINCTS.md"})


def _newest_agy_note_mtime(folder: Path) -> float:
    """Newest mtime of an indexable note in `folder` (`*.md` minus the index files and `_drafts`): one scandir,
    the mtimes come from the directory listing itself (no per-file stat call on Windows), ~2 ms for 740 files."""
    best = 0.0
    try:
        with os.scandir(folder) as it:
            for ent in it:
                nm = ent.name
                if nm[-3:] != ".md" or nm in MEM_INDEX_FILE_NAMES or nm[:1] == "_":
                    continue
                mt = ent.stat(follow_symlinks=False).st_mtime
                if mt > best:
                    best = mt
    except OSError:
        return 0.0
    return best


def trigger_memory_autosync_if_needed() -> str:
    """"spawned" | "fresh" | "cooldown" | "no_notes" | "spawn_failed" | "error" — never waits for the sync itself.

    Stale = the newest AGY note is newer than `unified_notes_index.json` by more than 2 s (a missing index counts as
    stale). The stamp is written BEFORE the spawn, so parallel session starts launch at most one sync per 120 s;
    the engine's `sync.lock` + `--no-wait` make a sync that is still running swallow any duplicate anyway."""
    try:
        newest = _newest_agy_note_mtime(AGY_MEMORY_MD.parent)
        if newest <= 0.0:
            return "no_notes"
        try:
            idx_mtime = UNIFIED_INDEX_JSON.stat().st_mtime
        except OSError:
            idx_mtime = 0.0
        if newest <= idx_mtime + MEM_SYNC_SLACK_S:
            return "fresh"
        now = time.time()
        try:
            last = float(json.loads(MEM_SYNC_STAMP.read_text(encoding="utf-8")).get("ts", 0.0) or 0.0)
        except Exception:
            last = 0.0
        if 0.0 <= now - last < MEM_SYNC_COOLDOWN_S:
            return "cooldown"
        if not ENGINE_SCRIPT.is_file():
            return "spawn_failed"
        MEM_SYNC_STAMP.parent.mkdir(parents=True, exist_ok=True)
        MEM_SYNC_STAMP.write_text(
            json.dumps({"ts": now, "newest_note_mtime": newest, "index_mtime": idx_mtime}), encoding="utf-8"
        )
        exe = str(PYTHONW_EXE if PYTHONW_EXE.is_file() else Path(sys.executable))
        ok = _spawn_detached([exe, "-B", str(ENGINE_SCRIPT), "sync", "--no-wait"], {})
        return "spawned" if ok else "spawn_failed"
    except Exception:
        return "error"


def get_disk_free_gb(drive: str) -> tuple[float, float]:
    try:
        if os.name == "nt":
            import ctypes
            free, total = ctypes.c_ulonglong(), ctypes.c_ulonglong()
            if not ctypes.windll.kernel32.GetDiskFreeSpaceExW(str(drive), ctypes.byref(free), ctypes.byref(total), None):
                return -1.0, -1.0
            return round(free.value / 1024**3, 1), round(total.value / 1024**3, 1)
        import shutil
        usage = shutil.disk_usage(drive)
        return round(usage.free / 1024**3, 1), round(usage.total / 1024**3, 1)
    except Exception:
        return -1.0, -1.0


def _scan_top_claude_sessions(limit: int = 4) -> list[str]:
    """Full scan of ~/.claude/projects (2026-11-10: 570 dirs, 46,867 *.jsonl -> 12-60 s, beyond the 20 s hook
    timeout). Runs only in the detached refresher (`--refresh-top-sessions`), never inline in the hook."""
    if not CLAUDE_PROJECTS.exists():
        return []
    candidates: list[tuple[float, Path]] = []
    for pdir in os.scandir(CLAUDE_PROJECTS):
        if not pdir.is_dir():
            continue
        try:
            for ent in os.scandir(pdir.path):
                if ent.name.endswith(".jsonl"):
                    try:
                        candidates.append((ent.stat().st_mtime, Path(ent.path)))  # DirEntry.stat: no extra syscall
                    except OSError:
                        pass
        except OSError:
            continue
    candidates.sort(key=lambda x: x[0], reverse=True)
    items: list[str] = []
    for _, f in candidates[:12]:
        title = ""
        try:
            st = f.stat()
            with f.open("rb") as fp:
                head = fp.read(65536).decode("utf-8", errors="ignore")
                tail = ""
                if st.st_size > 65536:
                    fp.seek(max(0, st.st_size - 131072))
                    tail = fp.read(131072).decode("utf-8", errors="ignore")
            matches = TITLE_RE.findall(head + "\n" + tail)
            if matches:
                title = matches[-1]
        except Exception:
            pass
        label = f'"{title}" ({f.stem[:8]})' if title else f.stem[:8]
        items.append(label)
        if len(items) >= limit:
            break
    return items


def refresh_top_sessions_cache(limit: int = 8) -> list[str]:
    """Detached refresher body: scan, then atomically replace the cache read by the hook."""
    import time as _t

    try:
        items = _scan_top_claude_sessions(limit)
        TOP_SESSIONS_CACHE.parent.mkdir(parents=True, exist_ok=True)
        tmp = TOP_SESSIONS_CACHE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps({"ts": _t.time(), "items": items}, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, TOP_SESSIONS_CACHE)
        return items
    finally:
        try:
            TOP_SESSIONS_LOCK.unlink(missing_ok=True)
        except OSError:
            pass


def get_top_claude_sessions(limit: int = 4) -> list[str]:
    """Recent Claude Code chats from the refresher's cache (<1 ms); a stale or missing cache spawns one detached
    refresher (lock-guarded) and this session start shows the previous list (or none on the very first run)."""
    if not CLAUDE_PROJECTS.is_dir():
        return []
    import time as _t

    items: list[str] = []
    age = None
    try:
        data = json.loads(TOP_SESSIONS_CACHE.read_text(encoding="utf-8"))
        items = [str(x) for x in data.get("items") or []]
        age = _t.time() - float(data.get("ts", 0.0))
    except Exception:
        pass
    if age is None or age > TOP_SESSIONS_MAX_AGE_S:
        try:
            lock_age = _t.time() - TOP_SESSIONS_LOCK.stat().st_mtime if TOP_SESSIONS_LOCK.is_file() else None
        except OSError:
            lock_age = None
        if lock_age is None or lock_age > TOP_SESSIONS_LOCK_TTL_S:
            try:
                TOP_SESSIONS_LOCK.parent.mkdir(parents=True, exist_ok=True)
                if lock_age is not None:
                    TOP_SESSIONS_LOCK.unlink(missing_ok=True)  # stale lock of a refresher that died
                # v3.3: O_EXCL create — two session starts at the same moment used to both pass the check above and
                # both spawn a 12-60 s scan of ~47k files; now exactly one wins the lock.
                fd = os.open(str(TOP_SESSIONS_LOCK), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                try:
                    os.write(fd, str(_t.time()).encode("ascii"))
                finally:
                    os.close(fd)
                exe = str(PYTHONW_EXE if PYTHONW_EXE.is_file() else Path(sys.executable))
                if not _spawn_detached([exe, "-B", str(Path(__file__).resolve()), "--refresh-top-sessions"], {}):
                    TOP_SESSIONS_LOCK.unlink(missing_ok=True)  # nobody will release it otherwise
            except Exception:
                pass
    return items[:limit]


def _load_supersede_overlay() -> dict[str, str]:
    """Return {stem_lower: successor_stem_or_empty} for active entries in memory-index/supersede_overlay.json."""
    ov_path = BRIDGE_DIR / "memory-index" / "supersede_overlay.json"
    try:
        data = json.loads(ov_path.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}
    today = time.strftime("%Y-%m-%d")
    out: dict[str, str] = {}
    for k, entry in data.items():
        if not isinstance(entry, dict):
            continue
        if str(entry.get("status") or "superseded").strip().lower() != "superseded":
            continue
        inv = str(entry.get("invalid_at") or "").strip()[:10]
        if inv and inv > today:
            continue
        stem = str(k).strip().strip("[]")
        if stem.lower().endswith(".md"):
            stem = stem[:-3]
        succ = str(entry.get("superseded_by") or "").strip().strip('"').strip("'").strip("[]")
        if "|" in succ:
            succ = succ.split("|", 1)[0].strip()
        if succ.lower().endswith(".md"):
            succ = succ[:-3]
        if succ.lower() in ("none", "null", "~", "false"):
            succ = ""
        if stem:
            out[stem.lower()] = succ
    return out


def _resolve_active_note_file(
    fn: str,
    search_dirs: list[Path],
    overlay: dict[str, str] | None = None,
) -> tuple[str | None, str, str]:
    """Follow superseded_by chain (via supersede_overlay.json + YAML frontmatter) up to 5 hops."""
    ov = overlay if overlay is not None else _load_supersede_overlay()
    cur = fn if fn.endswith(".md") else f"{fn}.md"
    visited: set[str] = set()
    hop_count = 0
    last_title = ""
    last_desc = ""
    while cur and cur.lower() not in visited and hop_count < 6:
        visited.add(cur.lower())
        stem_lc = cur[:-3].lower() if cur.lower().endswith(".md") else cur.lower()
        if stem_lc in ov:
            succ = ov[stem_lc]
            if not succ:
                return None, "", ""
            cur = f"{succ}.md"
            hop_count += 1
            continue
        target_path: Path | None = None
        for d in search_dirs:
            cand = d / cur
            if cand.is_file():
                target_path = cand
                break
        if not target_path:
            return cur, last_title, last_desc
        try:
            head = target_path.read_text(encoding="utf-8", errors="ignore")[:8192]
        except Exception:
            return cur, last_title, last_desc
        m_sup = re.search(r"^\s*superseded_by:\s*([^\r\n#]+)", head, flags=re.M | re.I)
        m_status = re.search(r"^\s*status:\s*(superseded|archived|deprecated|obsolete)\b", head, flags=re.M | re.I)
        m_desc = re.search(r"^\s*description:\s*(.+)$", head, flags=re.M | re.I)
        m_h1 = re.search(r"^#\s+(.+)$", head, flags=re.M)
        if m_desc:
            last_desc = m_desc.group(1).strip().strip('"').strip("'")
        if m_h1:
            last_title = m_h1.group(1).strip()
        if m_sup:
            nxt = m_sup.group(1).strip().strip('"').strip("'").strip("[]")
            if "|" in nxt:
                nxt = nxt.split("|", 1)[0].strip()
            if nxt and nxt.lower() not in ("none", "null", "~", "false"):
                cur = nxt if nxt.endswith(".md") else f"{nxt}.md"
                hop_count += 1
                continue
        if m_status and hop_count == 0:
            return None, "", ""
        break
    return cur, last_title, last_desc


def _filter_superseded_lines(raw_text: str, search_dirs: list[Path]) -> str:
    ov = _load_supersede_overlay()
    out_lines: list[str] = []
    seen_files: set[str] = set()
    for line in raw_text.splitlines():
        md_refs = re.findall(r"([a-zA-Z0-9_.-]+\.md)", line)
        if not md_refs:
            out_lines.append(line)
            continue
        ref = md_refs[-1]
        active_fn, title, desc = _resolve_active_note_file(ref, search_dirs, overlay=ov)
        if active_fn is None:
            continue
        if active_fn != ref:
            summary = desc or title
            if summary:
                line = f"- **{title or active_fn}** ({summary}) -> `{active_fn}`"
            else:
                line = line.replace(ref, active_fn)
        if active_fn in seen_files:
            continue
        seen_files.add(active_fn)
        out_lines.append(line)
    return "\n".join(out_lines)


AGY_DIGEST_MAX_ENTRIES = 32
AGY_DIGEST_MAX_BYTES = 4600
AGY_DIGEST_LINE_MAX_BYTES = 230  # one entry incl. its `file.md` pointer (Cyrillic is 2 bytes a letter): ~20 fit
AGY_DIGEST_FEEDBACK_MAX = 12  # pinned owner rules ...
AGY_DIGEST_FEEDBACK_BYTES_SHARE = 0.45  # ... and at most this share of the bytes; the rest goes to the newest notes
AGY_DIGEST_MAX_RESOLVE = 160  # note heads read per session start (was: one per bullet, ~680)
AGY_DIGEST_FB_HEADER = "**Правила владельца (feedback, свежие сверху):**"
AGY_DIGEST_RECENT_HEADER = "**Свежие проекты, траектории и справки:**"
_AGY_BULLET_RE = re.compile(
    r"^-\s+\[(\d{4}-\d{2}-\d{2})\]\s*\(([\w-]+)\)\s*(?:\*\*(.+?)\*\*\s*:?)?\s*(.*?)\s*(?:->|→)\s*`([^`\s]+\.md)`\s*$"
)
_SLUG_DATE_SUFFIX_RE = re.compile(r"-\d{4}-\d{2}-\d{2}$")
_FILE_DATE_RE = re.compile(r"(20\d\d-\d\d-\d\d)")


def _parse_agy_bullets(raw_text: str) -> list[dict]:
    """MEMORY_AGY.md bullets -> [{pos, date, type, slug, desc, file}]; the `remember` format
    `- [date] (type) **slug**: desc -> `file.md`` and, loosely, any other bullet that points at a `.md`."""
    out: list[dict] = []
    for pos, ln in enumerate(raw_text.splitlines()):
        s = ln.strip()
        if not s.startswith("- "):
            continue
        m = _AGY_BULLET_RE.match(s)
        if m:
            date, ntype, slug, desc, fname = m.groups()
        else:
            refs = re.findall(r"`([^`\s]+\.md)`", s) or re.findall(r"([A-Za-z0-9_.-]+\.md)", s)
            if not refs:
                continue
            fname = refs[-1]
            dm = _FILE_DATE_RE.search(s)
            date, ntype, slug, desc = (dm.group(1) if dm else ""), ("feedback" if "`[feedback]" in s else "memory"), "", s[2:]
        fname = Path(fname).name
        slug = (slug or Path(fname).stem).strip()
        ntype = (ntype or "memory").lower()
        if slug.startswith("feedback-"):
            ntype = "feedback"
        out.append({"pos": pos, "date": date or "", "type": ntype, "slug": slug, "desc": (desc or "").strip(), "file": fname})
    return out


def _fit_digest_line(prefix: str, desc: str, suffix: str, max_bytes: int = AGY_DIGEST_LINE_MAX_BYTES) -> str:
    """`prefix + desc + suffix` within `max_bytes` of UTF-8: the description is cut at a word boundary (with `…`),
    the `file.md` pointer in `suffix` always survives (the old digest cut lines at 217 chars, pointer included)."""
    d = " ".join((desc or "").split())
    room = max_bytes - len((prefix + suffix).encode("utf-8"))
    if len(d.encode("utf-8")) <= room:
        return prefix + d + suffix
    if room <= 12:
        return prefix.rstrip() + suffix
    cut = d.encode("utf-8")[: room - 3].decode("utf-8", errors="ignore")  # `…` takes 3 bytes
    sp = cut.rfind(" ")
    if sp >= int(len(cut) * 0.6):
        cut = cut[:sp]
    return prefix + cut.rstrip(" ,;:.—–-") + "…" + suffix


def _compact_agy_memory_digest(
    raw_text: str,
    search_dirs: list[Path],
    max_entries: int = AGY_DIGEST_MAX_ENTRIES,
    max_bytes: int = AGY_DIGEST_MAX_BYTES,
) -> str:
    """Deduplicated latest ACTIVE entries of MEMORY_AGY.md within `max_entries` / `max_bytes`.

    Two groups, newest first: pinned owner `feedback` rules (<= 12 and <= 45% of the bytes: a burst of project
    notes never evicts them), then the newest project / trajectory / reference / other notes. One entry per note:
    the same file twice, or the same slug re-dated (`x-2026-11-16` / `x-2026-11-17`), shows once (the newest). A
    superseded note is swapped for its active successor (overlay + `superseded_by`) or dropped; a pointer to a note
    that exists in neither memory folder is dropped. Only candidates are resolved (<= 160 note heads read)."""
    bullets = _parse_agy_bullets(raw_text)
    bullets.sort(key=lambda b: (b["date"], b["pos"]), reverse=True)  # newest first; same day: later line first
    ov = _load_supersede_overlay()
    seen_files: set[str] = set()
    seen_slugs: set[str] = set()
    state = {"resolved": 0}

    def _pick(cands: list[dict], max_n: int, budget: int) -> tuple[list[str], int]:
        lines: list[str] = []
        used = 0
        for b in cands:
            if len(lines) >= max_n or state["resolved"] >= AGY_DIGEST_MAX_RESOLVE:
                break
            base = _SLUG_DATE_SUFFIX_RE.sub("", Path(b["file"]).stem).lower()
            if b["file"].lower() in seen_files or base in seen_slugs:
                continue
            state["resolved"] += 1
            active_fn, title, desc = _resolve_active_note_file(b["file"], search_dirs, overlay=ov)
            if active_fn is None:
                continue
            fname = Path(active_fn).name
            succ_base = _SLUG_DATE_SUFFIX_RE.sub("", Path(fname).stem).lower()
            if fname.lower() in seen_files or (fname != b["file"] and succ_base in seen_slugs):
                continue
            if not any((d / fname).is_file() for d in search_dirs):
                continue  # dead pointer
            text, date = b["desc"], b["date"]
            if fname != b["file"]:  # superseded -> its successor's own description and date
                text = desc or title or text
                fd = _FILE_DATE_RE.search(fname)
                date = fd.group(1) if fd else date
            tag = "" if b["type"] == "feedback" else f"({b['type']}) "  # the group header already says feedback
            line = _fit_digest_line(f"- [{date}] {tag}", text, f" -> `{fname}`")
            nb = len(line.encode("utf-8")) + 1
            if used + nb > budget:
                break
            seen_files.update((b["file"].lower(), fname.lower()))
            seen_slugs.update((base, succ_base))
            lines.append(line)
            used += nb
        return lines, used

    hdr_bytes = len(AGY_DIGEST_FB_HEADER.encode("utf-8")) + len(AGY_DIGEST_RECENT_HEADER.encode("utf-8")) + 2
    room = max(0, max_bytes - hdr_bytes)
    fb_cands = [b for b in bullets if b["type"] == "feedback"]
    other_cands = [b for b in bullets if b["type"] != "feedback"]
    fb_lines, fb_used = _pick(
        fb_cands, min(AGY_DIGEST_FEEDBACK_MAX, max_entries), min(room, int(max_bytes * AGY_DIGEST_FEEDBACK_BYTES_SHARE))
    )
    recent_lines, _ = _pick(other_cands, max_entries - len(fb_lines), room - fb_used)
    out: list[str] = []
    if fb_lines:
        out += [AGY_DIGEST_FB_HEADER] + fb_lines
    if recent_lines:
        out += [AGY_DIGEST_RECENT_HEADER] + recent_lines
    return "\n".join(out)


def get_recent_project_activity_feed(max_agy: int = 20, max_workers: int = 8) -> str:
    """Build Anthropic-style 'Recent Project Activity' co-op digest across AGY chats, Claude/Codex subagents, and workspaces."""
    import sqlite3
    bullets: list[str] = []
    try:
        if AGY_SUMMARIES_DB.is_file():
            conn = sqlite3.connect(f"file:{AGY_SUMMARIES_DB.as_posix()}?mode=ro", uri=True, timeout=0.4)
            rows = conn.execute(
                "SELECT conversation_id, title, workspace_uris, step_count, substr(last_modified_time, 1, 16) "
                "FROM conversation_summaries WHERE COALESCE(nesting_depth, 0) = 0 AND COALESCE(title, '') != '' "
                "ORDER BY last_modified_time DESC LIMIT ?",
                (max_agy,),
            ).fetchall()
            conn.close()
            for cid, title, ws_raw, steps, lmt in rows:
                ws_label = ""
                if ws_raw:
                    try:
                        ws_list = json.loads(ws_raw) if str(ws_raw).startswith("[") else [str(ws_raw)]
                        if ws_list:
                            ws_label = f" [{Path(str(ws_list[0]).replace('file:///', '')).name}]"
                    except Exception:
                        pass
                bullets.append(f"- **[AGY Chat · {lmt}]{ws_label}** «{title}» (`{cid[:8]}`, {steps or 0} шагов)")
    except Exception:
        pass

    swarm_file = AGY_STATE_DIR / "swarm_status.json"  # v7.5: follows the AGY_STATE_DIR override
    if swarm_file.is_file():
        try:
            sw_data = json.loads(swarm_file.read_text(encoding="utf-8", errors="ignore"))
            workers = list((sw_data.get("workers") or {}).values())
            workers.sort(key=lambda w: str(w.get("updated_at", "")), reverse=True)
            for w in workers[:max_workers]:
                st_w = w.get("status") or ("running" if w.get("pid") else "done")
                mod_w = w.get("model", "opus")
                sl_w = w.get("slot", "auto")
                tid_w = str(w.get("task_id") or "").strip()
                sum_w = str(w.get("delta_note") or w.get("summary") or w.get("task_preview") or "").strip()
                note_w = (f"`{tid_w}` — {sum_w}" if (tid_w and sum_w) else (sum_w or tid_w))[:130]
                if not note_w:
                    continue
                bullets.append(f"- **[Co-op Worker · {mod_w}@{sl_w} · {st_w}]** {note_w}")
        except Exception:
            pass
    if not bullets:
        return ""
    return "## ⚡ Недавняя активность в проектах (Co-op Recent Activity: AGY + Claude/Codex)\n" + "\n".join(bullets)


def get_live_memory_digest() -> str:
    lines_out: list[str] = []
    recent_coop = get_recent_project_activity_feed()
    if recent_coop:
        lines_out.append(recent_coop + "\n")
    mem_dirs = [AGY_MEMORY_MD.parent]
    if TOP_INSTINCTS_MD.is_file():
        try:
            ti_raw = TOP_INSTINCTS_MD.read_text(encoding="utf-8", errors="ignore").strip()
            if ti_raw:
                lines_out.append(ti_raw + "\n")
        except Exception:
            pass
    if BRIDGE_MEMORY_MD.is_file():
        try:
            raw = BRIDGE_MEMORY_MD.read_text(encoding="utf-8", errors="ignore").strip()
            if raw:
                lines_out.append(_filter_superseded_lines(raw, mem_dirs))
        except Exception as exc:  # v3.4: visible, never again a silently missing section
            lines_out.append(f"## MEMORY.md: снимок не собран ({type(exc).__name__}: {exc})")
    if AGY_MEMORY_MD.is_file():
        try:
            agy_raw = AGY_MEMORY_MD.read_text(encoding="utf-8", errors="ignore").strip()
            if agy_raw:
                compact_agy = _compact_agy_memory_digest(agy_raw, mem_dirs)
                if compact_agy:
                    n_entries = sum(1 for ln in compact_agy.splitlines() if ln.startswith("- "))
                    lines_out.append(
                        f"\n## Antigravity Auto-Learned Memory (MEMORY_AGY.md — {n_entries} актуальных записей: "
                        "правила владельца + свежие проекты и траектории)\n" + compact_agy
                    )
        except Exception as exc:  # v3.4: visible, never again a silently missing section
            lines_out.append(f"\n## Antigravity Auto-Learned Memory: дайджест не собран ({type(exc).__name__}: {exc})")
    return "\n".join(lines_out)


# ----------------------------------------------------------------------------------------------------------------
# v7.5: workspace-aware memory. The hook payload on stdin names the opened workspace. Notes that mention its folder
# name are matched by the detached refresher, which keeps a small `slug -> [bullet, ...]` map in tmp/; the
# synchronous path only reads that map (the 10 MB unified index is never parsed there).
# ----------------------------------------------------------------------------------------------------------------
STDIN_READ_TIMEOUT_S = 0.25
STDIN_MAX_BYTES = 1 << 20
WORKSPACE_MAP_NAME = "workspace_memory_map.json"  # {"v", "ts", "index_mtime", "overlay_mtime", "slugs": {slug: [bullet]}}
WORKSPACE_RECENT_NAME = "workspace_recent.json"  # {"ts", "slugs": [...]}: workspaces seen by the hook, unknown to the map
WORKSPACE_MAP_VERSION = 1
WORKSPACE_MAP_MAX_AGE_S = 86400.0  # rebuilt daily even when nothing changed (the overlay's `invalid_at` is a date)
WORKSPACE_MAX_BULLETS = 4
WORKSPACE_GROUP_BULLETS = 2  # feedback/gotcha and project get 2 each; a short group is filled from the other
WORKSPACE_RECENT_MAX = 30
WORKSPACE_MAX_SLUGS = 600
WORKSPACE_RULE_TYPES = ("feedback", "gotcha")
WORKSPACE_PROJECT_TYPE = "project"
# Umbrella hubs: opening one of them is not "a project", but their sub-folders are the slugs worth precomputing.
WORKSPACE_HUB_DIRS = (Path.home() / "projects",)
WORKSPACE_SCAN_DIRS = WORKSPACE_HUB_DIRS
WORKSPACE_SLUG_STOPLIST = frozenset({
    "src", "app", "apps", "test", "tests", "docs", "doc", "tools", "tool", "projects", "project", "work", "tmp",
    "temp", "code", "main", "master", "desktop", "documents", "downloads", "users", "user", "home",
    "config", "configs", "logs", "archive", "backup", "backups", "output", "outputs", "reports", "scratch",
    "sandbox", "build", "dist", "data", "misc", "repo", "repos", "source", "sources", "workspace", "workspaces",
    "frontend", "backend", "server", "client", "site", "core", "scripts", "demo", "new folder",
    "routine", "venv", "venvs", "browsers", "node_modules",
})


def _atomic_write_text(path: Path, text: str) -> None:
    """Small cache write that a reader never sees half-done: pid-unique temp file + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def _read_stdin_payload(timeout_s: float = STDIN_READ_TIMEOUT_S) -> dict:
    """The hook payload from stdin as a dict, or {} - without ever blocking the hook.

    Skipped when stdin is missing or a terminal (on Windows NUL counts as one). Otherwise a daemon thread drains the
    raw fd with os.read (not sys.stdin.read(): a daemon thread parked inside the buffered reader makes the
    interpreter abort at shutdown) and is joined for at most `timeout_s`. The thread ends on EOF, on a read error,
    or as soon as the bytes received so far parse as one JSON document, so a writer that keeps the pipe open after
    the payload costs no wait at all. A timeout, malformed JSON, a non-object payload or any error give {}.
    Nothing may touch fd 0 after the thread has started: on Windows even a file-type query on a pipe waits for the
    pending synchronous read."""
    try:
        stream = sys.stdin
        if stream is None:
            return {}
        try:
            fd = stream.fileno()
        except Exception:
            raw_mem = stream.read()  # in-memory stand-in (tests): no OS handle to block on
            data = json.loads(raw_mem) if raw_mem else {}
            return data if isinstance(data, dict) else {}
        if os.isatty(fd):
            return {}
        import threading

        chunks: list[bytes] = []
        complete: list[dict] = []

        def _pump() -> None:
            try:
                size = 0
                while size <= STDIN_MAX_BYTES:
                    chunk = os.read(fd, 65536)
                    if not chunk:
                        return
                    chunks.append(chunk)
                    size += len(chunk)
                    if chunk.rstrip()[-1:] == b"}":
                        try:
                            parsed = json.loads(b"".join(chunks))
                        except ValueError:
                            continue
                        if isinstance(parsed, dict):
                            complete.append(parsed)
                        return
            except Exception:
                return

        worker = threading.Thread(target=_pump, name="agy-session-start-stdin", daemon=True)
        worker.start()
        worker.join(max(0.0, float(timeout_s)))
        if complete:
            return complete[0]
        if worker.is_alive() or not chunks:
            return {}
        data = json.loads(b"".join(list(chunks)))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _ws_slug_ok(slug: str) -> bool:
    """A folder name that can stand for a project: already lower-cased and stripped, 4-64 chars of letters, digits and
    `_ .+-`, starting with a letter, digit or `_` (no dot-folders), at least 4 chars once the separators around it
    are dropped, containing a letter, and not a generic name."""
    if not isinstance(slug, str) or slug != slug.strip().lower():
        return False
    if not re.fullmatch(r"\w[\w .+\-]{3,63}", slug):
        return False
    core = slug.strip("_-. ")
    if len(core) < 4 or not any(c.isalpha() for c in core):
        return False
    return core not in WORKSPACE_SLUG_STOPLIST and slug not in WORKSPACE_SLUG_STOPLIST


def _ws_decode_path(raw: str) -> str:
    """A workspace path as the payload may spell it (`C:\\workspace\\x`, `C:/workspace/x/`, `file:///c%3A/workspace/x`,
    MSYS `/c/workspace/x`) -> a normalized OS path; "" when unusable."""
    p = (raw or "").strip().strip("\"'")
    if not p or "\x00" in p or len(p) > 1024:
        return ""
    if p[:5].lower() == "file:":
        p = p[5:]
        if "%" in p:
            p = re.sub(
                rb"%([0-9A-Fa-f]{2})", lambda m: bytes((int(m.group(1), 16),)), p.encode("utf-8", "replace")
            ).decode("utf-8", "replace")
        if p[:2] == "//":
            host, _, rest = p[2:].partition("/")
            p = "/" + rest if host.lower() in ("", "localhost") else "//" + host + "/" + rest
        if p[:1] == "/" and p[2:3] == ":":
            p = p[1:]  # `/C:/x` -> `C:/x`
    p = p.replace("\\", "/")
    if os.name == "nt" and p[:1] == "/" and p[1:2].isascii() and p[1:2].isalpha() and p[2:3] in ("/", ""):
        p = p[1] + ":/" + p[3:]  # MSYS `/c/x` -> `c:/x`
    return os.path.normpath(p)


def _workspace_slug_from_path(raw: str) -> str:
    """Lower-cased folder name of a workspace path, or "" for a location that is not a project: a drive root, the
    user home, an umbrella hub itself (WORKSPACE_HUB_DIRS), a dot-folder, a generic or too short name."""
    p = _ws_decode_path(raw)
    if not p:
        return ""
    key = os.path.normcase(p).rstrip("\\/")
    skip = [os.path.expanduser("~")] + [str(h) for h in WORKSPACE_HUB_DIRS]
    if any(key == os.path.normcase(os.path.normpath(s)).rstrip("\\/") for s in skip):
        return ""
    slug = os.path.basename(p.rstrip("\\/")).strip().lower()
    return slug if _ws_slug_ok(slug) else ""


def _workspace_slug(payload) -> str:
    """Workspace slug of a hook payload: `workspacePaths[0]`, else `cwd`; "" when there is no real project."""
    if not isinstance(payload, dict):
        return ""
    raw = ""
    ws = payload.get("workspacePaths")
    if isinstance(ws, (list, tuple)) and ws and isinstance(ws[0], str):
        raw = ws[0]
    if not raw.strip():
        cwd = payload.get("cwd")
        raw = cwd if isinstance(cwd, str) else ""
    return _workspace_slug_from_path(raw)


def _ws_slug_matcher(slug: str):
    """(probe, pattern) deciding "this text mentions the folder name", or None. The slug's parts (split on `-`, `_`
    and space) must follow each other, joined by any run of those three characters, on a token boundary - no letter
    or digit right before or after - so `demo` matches `demo-bot` and `Demo:` but not `demonstration`. Both are meant for
    lower-cased text; `probe` (the longest part) is a cheap substring pre-check."""
    parts = [p for p in re.split(r"[-_ ]+", str(slug or "").strip().lower()) if p]
    if not parts:
        return None
    body = r"[-_ ]+".join(re.escape(p) for p in parts)
    return max(parts, key=len), re.compile(r"(?<![^\W_])" + body + r"(?![^\W_])")


def _ws_blank_ref(value) -> bool:
    """True when a `superseded_by` value names no successor: None, "", [], "[]", "none", [""] ..."""
    if isinstance(value, (list, tuple, set)):
        return all(_ws_blank_ref(v) for v in value)
    return str(value if value is not None else "").strip().strip("[]\"'").strip().lower() in ("", "none", "null", "~", "false")


def _ws_prepare_notes(notes, overlay: dict[str, str] | None = None) -> list[tuple]:
    """ACTIVE project / feedback / gotcha notes of the unified index, newest first (date, then mtime; a tie keeps the
    index order): [(type, date, file, lower-cased "name\\ntitle\\ndesc", text for the bullet)]. Active = status
    `active`, no `superseded_by`, and neither the file stem nor the name is listed in the supersede overlay."""
    ov = overlay if overlay is not None else _load_supersede_overlay()
    rows: list[tuple] = []
    for n in notes or []:
        if not isinstance(n, dict):
            continue
        ntype = str(n.get("type") or "").strip().lower()
        if ntype != WORKSPACE_PROJECT_TYPE and ntype not in WORKSPACE_RULE_TYPES:
            continue
        if str(n.get("status") or "").strip().lower() != "active" or not _ws_blank_ref(n.get("superseded_by")):
            continue
        fname = str(n.get("file") or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
        if not fname:
            continue
        name = str(n.get("name") or "").strip()
        stem = fname[:-3] if fname.lower().endswith(".md") else fname
        if stem.lower() in ov or (name and name.lower() in ov):
            continue
        title = str(n.get("title") or "").strip()
        desc = str(n.get("desc") or "").strip()
        date = str(n.get("date") or "").strip()[:10]
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            dm = _FILE_DATE_RE.search(fname)
            date = dm.group(1) if dm else ""
        try:
            mtime = float(n.get("mtime") or 0.0)
        except (TypeError, ValueError):
            mtime = 0.0
        rows.append((date, mtime, ntype, fname, "\n".join((name, title, desc)).lower(), desc or title or name))
    rows.sort(key=lambda r: (r[0], r[1]), reverse=True)
    return [(r[2], r[0], r[3], r[4], r[5]) for r in rows]


def _ws_pick_bullets(prepared: list[tuple], slug: str, limit: int = WORKSPACE_MAX_BULLETS) -> list[str]:
    """Up to `limit` bullets `- [<type> · <date>] <desc> (<file>)` for the notes that mention `slug`: the newest
    feedback / gotcha notes first (2), then the newest project notes (2); a group that is short gives its places to
    the other one. One bullet per note: the same file, or the same slug re-dated, shows once (the newest)."""
    matcher = _ws_slug_matcher(slug)
    if matcher is None or limit <= 0:
        return []
    probe, pattern = matcher
    rules: list[tuple] = []
    projects: list[tuple] = []
    seen_files: set[str] = set()
    seen_bases: set[str] = set()
    for ntype, date, fname, hay, text in prepared:
        if probe not in hay or not pattern.search(hay):
            continue
        group = projects if ntype == WORKSPACE_PROJECT_TYPE else rules
        if len(group) >= limit:
            if len(rules) >= limit and len(projects) >= limit:
                break
            continue
        fkey = fname.lower()
        base = _SLUG_DATE_SUFFIX_RE.sub("", fkey[:-3] if fkey.endswith(".md") else fkey)
        if fkey in seen_files or base in seen_bases:
            continue
        seen_files.add(fkey)
        seen_bases.add(base)
        group.append((ntype, date, fname, text))
    n_rules = min(len(rules), min(limit, WORKSPACE_GROUP_BULLETS))
    n_projects = min(len(projects), limit - n_rules)
    n_rules = min(len(rules), limit - n_projects)
    lines: list[str] = []
    for ntype, date, fname, text in rules[:n_rules] + projects[:n_projects]:
        tag = f"{ntype} · {date}" if date else ntype
        lines.append(_fit_digest_line(f"- [{tag}] ", text, f" ({fname})"))
    return lines


def _workspace_bullets(notes, slug: str, overlay: dict[str, str] | None = None,
                       limit: int = WORKSPACE_MAX_BULLETS) -> list[str]:
    """The refresher's matcher for one slug over raw index notes (see _ws_prepare_notes / _ws_pick_bullets)."""
    return _ws_pick_bullets(_ws_prepare_notes(notes, overlay), slug, limit)


def _build_workspace_memory_map(notes, slugs, overlay: dict[str, str] | None = None) -> dict[str, list[str]]:
    """{slug: [bullet, ...]} for every requested slug; an empty list records "looked, nothing to show"."""
    prepared = _ws_prepare_notes(notes, overlay)
    return {str(s): _ws_pick_bullets(prepared, str(s)) for s in slugs}


def _load_recent_workspaces() -> list[str]:
    try:
        data = json.loads((SYNC_STAMP_FILE.parent / WORKSPACE_RECENT_NAME).read_text(encoding="utf-8"))
        raw = data.get("slugs") if isinstance(data, dict) else data
        if not isinstance(raw, list):
            return []
        return [s for s in raw if _ws_slug_ok(s)][-WORKSPACE_RECENT_MAX:]
    except (OSError, ValueError):
        return []


def _workspace_candidate_slugs() -> list[str]:
    """Slugs the refresher precomputes: the hook's recently seen workspaces, then the sub-folder names of
    WORKSPACE_SCAN_DIRS (generic and too short names are dropped by _ws_slug_ok)."""
    out: list[str] = []
    seen: set[str] = set()
    names: list[str] = list(_load_recent_workspaces())
    for root in WORKSPACE_SCAN_DIRS:
        try:
            with os.scandir(root) as it:
                names += sorted(ent.name for ent in it if ent.is_dir())
        except OSError:
            continue
    for nm in names:
        s = str(nm).strip().lower()
        if s not in seen and _ws_slug_ok(s):
            seen.add(s)
            out.append(s)
    return out[:WORKSPACE_MAX_SLUGS]


def refresh_workspace_memory_map(force: bool = False) -> bool:
    """Detached refresher only: rebuild tmp/workspace_memory_map.json; True when the file was rewritten.

    The rebuild parses the 10 MB unified index (0.2-0.4 s) and is skipped while the map is current: same index and
    overlay mtimes, every candidate slug already present, younger than a day."""
    target = SYNC_STAMP_FILE.parent / WORKSPACE_MAP_NAME
    try:
        idx_mtime = UNIFIED_INDEX_JSON.stat().st_mtime
    except OSError:
        return False  # no index: whatever map exists stays
    try:
        ov_mtime = (BRIDGE_DIR / "memory-index" / "supersede_overlay.json").stat().st_mtime
    except OSError:
        ov_mtime = 0.0
    slugs = _workspace_candidate_slugs()
    if not force:
        try:
            prev = json.loads(target.read_text(encoding="utf-8"))
            if (
                prev.get("v") == WORKSPACE_MAP_VERSION
                and prev.get("index_mtime") == idx_mtime
                and prev.get("overlay_mtime") == ov_mtime
                and 0 <= time.time() - float(prev.get("ts") or 0.0) < WORKSPACE_MAP_MAX_AGE_S
                and all(s in prev["slugs"] for s in slugs)
            ):
                return False
        except Exception:
            pass
    data = json.loads(UNIFIED_INDEX_JSON.read_bytes())
    notes = data.get("notes") if isinstance(data, dict) else None
    if not isinstance(notes, list):
        return False
    snap = {
        "v": WORKSPACE_MAP_VERSION, "ts": time.time(), "index_mtime": idx_mtime, "overlay_mtime": ov_mtime,
        "slugs": _build_workspace_memory_map(notes, slugs),
    }
    _atomic_write_text(target, json.dumps(snap, ensure_ascii=False, separators=(",", ":")))
    return True


def _request_session_memory_refresh() -> bool:
    """Spawn the detached `--refresh-session-memory` worker now, under the same O_EXCL lock get_cached_memory_digest
    uses (so one hook run never starts two refreshers); True when a worker was started."""
    lock = SYNC_STAMP_FILE.parent / "session_memory_digest.lock"
    try:
        lock.parent.mkdir(parents=True, exist_ok=True)
        try:
            if time.time() - lock.stat().st_mtime > 300:
                lock.unlink()
        except FileNotFoundError:
            pass
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.close(fd)
        exe = str(PYTHONW_EXE if PYTHONW_EXE.is_file() else Path(sys.executable))
        if _spawn_detached([exe, "-B", str(Path(__file__).resolve()), "--refresh-session-memory"], {}):
            return True
        lock.unlink(missing_ok=True)
    except OSError:
        pass
    return False


def _remember_recent_workspace(slug: str) -> bool:
    """Queue a workspace the map does not know yet: one tiny atomic write of tmp/workspace_recent.json plus a refresh
    request, so the bullets are there from this workspace's next session. True when the list was rewritten."""
    try:
        if not _ws_slug_ok(slug):
            return False
        cur = _load_recent_workspaces()
        if slug in cur:
            return False
        cur = (cur + [slug])[-WORKSPACE_RECENT_MAX:]
        _atomic_write_text(
            SYNC_STAMP_FILE.parent / WORKSPACE_RECENT_NAME,
            json.dumps({"ts": time.time(), "slugs": cur}, ensure_ascii=False),
        )
        _request_session_memory_refresh()
        return True
    except Exception:
        return False


def _workspace_memory_section(slug: str) -> str:
    """`--- WORKSPACE MEMORY (<slug>) ---` with up to 4 precomputed bullets (about 1 KB at most), or "".

    Synchronous path: reads the refresher's small map only. A slug the map has no entry for (or no map yet) is
    queued for the refresher and gives no section; an entry with no bullets gives no section either."""
    if not slug:
        return ""
    entry = None
    try:
        data = json.loads((SYNC_STAMP_FILE.parent / WORKSPACE_MAP_NAME).read_text(encoding="utf-8"))
        slugs = data.get("slugs") if isinstance(data, dict) else None
        if isinstance(slugs, dict):
            entry = slugs.get(slug)
    except (OSError, ValueError):
        entry = None
    if not isinstance(entry, list):
        _remember_recent_workspace(slug)
        return ""
    bullets: list[str] = []
    for item in entry:
        line = " ".join(item.split()) if isinstance(item, str) else ""
        if not line:
            continue
        if not line.startswith("- "):
            line = "- " + line
        if len(line.encode("utf-8")) > AGY_DIGEST_LINE_MAX_BYTES:
            line = line.encode("utf-8")[: AGY_DIGEST_LINE_MAX_BYTES - 3].decode("utf-8", errors="ignore").rstrip() + "…"
        bullets.append(line)
        if len(bullets) >= WORKSPACE_MAX_BULLETS:
            break
    if not bullets:
        return ""
    return f"\n--- WORKSPACE MEMORY ({slug}) ---\n" + "\n".join(bullets)


# v7.5: the "N scripts" figure of the SessionStart banner is counted, not hard-coded. The detached refresher counts
# the script files of the Antigravity skills tree the way sync_claude_skills.py counts `copied_scripts` (same six
# suffixes, same skipped sub-folders: its EXCLUDE_SUBDIRS + JUNCTION_SUBDIRS) and keeps the number in its cache.
SKILL_SCRIPT_SUFFIXES = (".py", ".mjs", ".js", ".ts", ".sh", ".ps1")
SKILL_SCRIPT_SKIP_DIRS = frozenset({
    ".git", "__pycache__", ".venv", "venv", ".cache", "tmp", "output", "outputs", "renders", "_samples", "_review",
    "node_modules", "browse", "remotion-overlays", "engines", "luts", "configs", "catalog", "canvas-fonts", "ooxml",
    "vendor", "profiles", "data", "handoff",
})
SKILL_SCRIPT_MAX_BYTES = 5 * 1048576
SCRIPTS_RECOUNT_AFTER_S = 6 * 3600.0
SCRIPTS_COUNT_MAX_ENTRIES = 150000
SCRIPTS_COUNT_BUDGET_S = 8.0


def _count_skill_scripts(skills_dir=None) -> int:
    """Detached refresher only (a ~0.4 s walk): script files under `<skills>/<skill>/**`. Links and junctions are not
    followed below a skill folder, dot-folders and SKILL_SCRIPT_SKIP_DIRS are skipped, and so are dot-files and
    files over 5 MB. Returns 0 when the tree is missing or the walk ran out of budget (unknown beats wrong)."""
    root = str(skills_dir) if skills_dir is not None else os.path.join(os.path.expanduser("~"), ".gemini", "config", "skills")
    deadline = time.monotonic() + SCRIPTS_COUNT_BUDGET_S
    total = visited = 0
    try:
        with os.scandir(root) as it:
            stack = [ent.path for ent in it if not ent.name.startswith(".") and ent.is_dir()]
    except OSError:
        return 0
    while stack:
        try:
            it = os.scandir(stack.pop())
        except OSError:
            continue
        with it:
            for ent in it:
                visited += 1
                if visited > SCRIPTS_COUNT_MAX_ENTRIES or time.monotonic() > deadline:
                    return 0
                try:
                    nm = ent.name
                    if nm.startswith(".") or ent.is_symlink() or getattr(ent, "is_junction", lambda: False)():
                        continue
                    if ent.is_dir(follow_symlinks=False):
                        if nm not in SKILL_SCRIPT_SKIP_DIRS:
                            stack.append(ent.path)
                    elif nm.lower().endswith(SKILL_SCRIPT_SUFFIXES):
                        if ent.stat(follow_symlinks=False).st_size <= SKILL_SCRIPT_MAX_BYTES:
                            total += 1
                except OSError:
                    continue
    return total


def _scripts_count_fields(cache: Path) -> dict:
    """{"scripts_count", "scripts_counted_at", "scripts_synced_at"} for the refresher's cache file. The previous
    number is carried over; a recount happens when there is none, after 6 h, or when the skills sync stamp changed.
    A failed count is recorded as an attempt too (count 0 = unknown), so it is not retried on every run."""
    prev: dict = {}
    try:
        loaded = json.loads(cache.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            prev = loaded
    except (OSError, ValueError):
        pass
    try:
        synced_at = float(json.loads(SYNC_STAMP_FILE.read_text(encoding="utf-8")).get("synced_at") or 0.0)
    except Exception:
        synced_at = 0.0
    try:
        count = int(prev.get("scripts_count") or 0)
        counted_at = float(prev.get("scripts_counted_at") or 0.0)
        prev_synced = float(prev.get("scripts_synced_at") or 0.0)
    except (TypeError, ValueError):
        count, counted_at, prev_synced = 0, 0.0, 0.0
    now = time.time()
    if not (0 <= now - counted_at < SCRIPTS_RECOUNT_AFTER_S) or prev_synced != synced_at:
        fresh = _count_skill_scripts()
        count = fresh if fresh > 0 else count
        counted_at, prev_synced = now, synced_at
    return {"scripts_count": max(0, count), "scripts_counted_at": counted_at, "scripts_synced_at": prev_synced}


def _cached_scripts_count() -> int:
    """Synchronous path: the refresher's script count from tmp/session_memory_digest.json; 0 = unknown."""
    try:
        data = json.loads((SYNC_STAMP_FILE.parent / "session_memory_digest.json").read_text(encoding="utf-8"))
        count = int(data.get("scripts_count") or 0)
        return count if 0 < count < 10000000 else 0
    except Exception:
        return 0


def refresh_session_memory_cache() -> None:
    from chat_compaction_doctor import atomic_write
    cache = SYNC_STAMP_FILE.parent / "session_memory_digest.json"
    try:
        snap = {"ts": time.time(), "digest": get_live_memory_digest()}
        try:
            snap.update(_scripts_count_fields(cache))  # v7.5: the counted script total rides in the same cache
        except Exception:
            pass
        atomic_write(cache, json.dumps(snap, ensure_ascii=False).encode("utf-8"))
        ensure_daemons_nonblocking()
        try:
            refresh_workspace_memory_map()  # v7.5: per-workspace bullets (parses the 10 MB index: detached only)
        except Exception:
            pass
    finally:
        (SYNC_STAMP_FILE.parent / "session_memory_digest.lock").unlink(missing_ok=True)


def get_cached_memory_digest() -> str:
    """Use a recent atomic snapshot; resolve note heads and probe daemons in a detached worker."""
    cache = SYNC_STAMP_FILE.parent / "session_memory_digest.json"
    lock = cache.with_suffix(".lock")
    data = {}
    try:
        data = json.loads(cache.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    if time.time() - float(data.get("ts", 0)) >= 60:
        try:
            lock.parent.mkdir(parents=True, exist_ok=True)
            try:
                if time.time() - lock.stat().st_mtime > 300:
                    lock.unlink()
            except FileNotFoundError:
                pass
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.close(fd)
            exe = str(PYTHONW_EXE if PYTHONW_EXE.is_file() else Path(sys.executable))
            if not _spawn_detached([exe, "-B", str(Path(__file__).resolve()), "--refresh-session-memory"], {}):
                lock.unlink(missing_ok=True)
        except OSError:
            pass
    if data.get("digest"):
        return str(data["digest"])
    # First launch still sees owner memory while the full filtered snapshot is being built.
    parts = []
    for path in (TOP_INSTINCTS_MD, BRIDGE_MEMORY_MD):
        try:
            with path.open("r", encoding="utf-8", errors="replace") as fh:
                parts.append(fh.read(12000))
        except OSError:
            pass
    return "\n".join(parts)


def main() -> int:
    if "--refresh-top-sessions" in sys.argv[1:]:  # detached refresher spawned by get_top_claude_sessions
        refresh_top_sessions_cache()
        return 0
    if "--refresh-session-memory" in sys.argv[1:]:
        refresh_session_memory_cache()
        return 0
    if "--background-chat-maintenance" in sys.argv[1:]:
        token = ""
        if "--maintenance-lock-token" in sys.argv:
            token = sys.argv[sys.argv.index("--maintenance-lock-token") + 1]
        background_chat_maintenance(token)
        return 0
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    except Exception:
        pass

    now_local = time.strftime("%Y-%m-%d %H:%M %Z")
    header_parts = [f"Time: {now_local}"]
    free, total = get_disk_free_gb(str(Path.home()))
    if free >= 0:
        warn = " [LOW DISK SPACE]" if free < 15.0 else ""
        header_parts.append(f"Home volume: {free}/{total} GB free{warn}")

    top_sessions = get_top_claude_sessions(4)
    if top_sessions:
        header_parts.append("Recent Claude Code chats: " + ", ".join(top_sessions))

    if trigger_background_chat_maintenance():
        header_parts.append("Chat maintenance scheduled in background")

    mem_digest = get_cached_memory_digest()
    # v6.6: no hardcoded counts. The sync stamp wins when it carries the values; otherwise count the skill folders
    # (one scandir, ~2 ms); if both fail the phrase carries no number rather than a stale one.
    skill_summary = "skills (Tier-1 inline + Tier-2 auto-routed)"
    t1_sk = t2_sk = 0
    try:
        scripts_cnt = 0  # v7.5: no hard-coded figure; 0 = not known yet
        if SYNC_STAMP_FILE.is_file():
            st_data = json.loads(SYNC_STAMP_FILE.read_text(encoding="utf-8", errors="ignore"))
            t1_sk = int(st_data.get("tier1_count") or st_data.get("tier1_inline_skills") or 0)
            t2_sk = int(st_data.get("tier2_count") or st_data.get("tier2_routed_skills") or 0)
            if int(st_data.get("copied_scripts") or 0) > 0:
                scripts_cnt = int(st_data["copied_scripts"])
            if t1_sk > 0 and t2_sk <= 0 and int(st_data.get("total_skills") or st_data.get("synced_skills") or 0) > t1_sk:
                t2_sk = int(st_data.get("total_skills") or st_data.get("synced_skills")) - t1_sk
    except Exception:
        t1_sk = t2_sk = 0
        scripts_cnt = 0
    # v7.5: script count sources in order: the sync stamp's `copied_scripts` (above), then the number the detached
    # refresher counted into its cache; with neither the phrase carries no number (never walk the tree here).
    if scripts_cnt <= 0:
        scripts_cnt = _cached_scripts_count()
    scripts_phrase = f"{scripts_cnt:,} scripts" if scripts_cnt > 0 else "scripts"
    if t1_sk <= 0 or t2_sk <= 0:
        try:
            t1_sk = t2_sk = 0
            with os.scandir(os.path.join(os.path.expanduser("~"), ".gemini", "config", "skills")) as sk_it:
                for sk_ent in sk_it:
                    if not sk_ent.is_dir():
                        continue
                    if os.path.isfile(os.path.join(sk_ent.path, "SKILL.md")):
                        t1_sk += 1  # Tier-1: inline SKILL.md
                    elif os.path.isfile(os.path.join(sk_ent.path, "GUIDE.md")):
                        t2_sk += 1  # Tier-2: GUIDE.md without SKILL.md
        except Exception:
            t1_sk = t2_sk = 0
    if t1_sk > 0 or t2_sk > 0:
        skill_summary = f"{t1_sk + t2_sk} skills ({t1_sk} Tier-1 inline + {t2_sk} Tier-2 auto-routed)"
    # v7.5: workspace-aware memory. The payload is read last, after every spawn of this run, and never blocks (a pipe
    # that stays open costs <= 0.25 s); any failure leaves the message exactly as it was without this section.
    ws_section = ""
    try:
        ws_section = _workspace_memory_section(_workspace_slug(_read_stdin_payload()))
    except Exception:
        ws_section = ""
    msg_lines = [
        "[claude-bridge v3.2 SessionStart] " + " | ".join(header_parts),
        f"Active Skills: {skill_summary} + {scripts_phrase} in {Path.home().as_posix()}/.gemini/config/skills/<skill>/",
        f"5-Layer Memory Recall: `python \"{BRIDGE_DIR.as_posix()}/bin/agy-bridge.py\" recall \"<query>\" [--jev]`",
    ]
    if mem_digest:
        msg_lines.append("\n--- LIVE MEMORY SNAPSHOT ---\n" + mem_digest)
    if ws_section:
        msg_lines.append(ws_section)

    out = {
        "injectSteps": [
            {
                "systemMessage": {
                    "systemMessage": "\n".join(msg_lines)
                }
            }
        ]
    }
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        print("{}")
