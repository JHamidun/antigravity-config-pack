#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
post-tool-telemetry-hook.py — Fast (`python -S -B`) PostToolUse Telemetry Hook (v6.4).

1. Tracks per-turn tool execution telemetry (`tmp/turn_telemetry_<conv_id>.json`):
   - `skills_read`: which `SKILL.md` / `GUIDE.md` files were actually opened via `read_file` / `view_file` this turn
   - `session_skills_read`: the same, accumulated over the whole conversation (the PreInvocation hook passes it to the
     router as `exclude_skills` so full hints for already-read skills are not re-injected; a compaction CHECKPOINT
     resets it there)
   - `skills_executed`: skills used through their own scripts without reading SKILL.md
     (e.g. `skills/video-remake/scripts/video_remake.py --swap char_1=hero.jpg`)
   - `failed_skill_reads`: SKILL.md reads that failed, e.g. a routed skill that is not installed yet (`video-remake`)
   - `subagent_invocations` / `subagent_kinds`: delegation actually performed this turn — `invoke_subagent` and
     `agy-bridge.py opus|fable|astra|claude|codex-run|...` (`*-batch` counts 2); forensics compares it with the
     hint's `[⚡ РЕЖИМ ИСПОЛНЕНИЯ: LEVEL 0-3]`
   - `failed_tools` & `fix_after_fail_count`: detects non-trivial debugging trajectories and skill friction
   - `mutating_actions`: counts write/edit tools (all Antigravity names) and mutating `run_command` calls
   - `memory_written` & `skill_updated`: records whether `@bridge remember` or `@bridge skill-gotcha` / `SKILL.md` edits ran
2. Prototype candidates (v5.0 self-poisoning fix):
   - When the agent opens a `SKILL.md` that was NOT in the router's Top-2 `routed_skills` for the current user prompt,
     the hook NO LONGER calls `127.0.0.1:8215/learn_skill_prototype`. It appends a candidate row
     `(ts, conv_id, query, routed_top2, opened_skill)` to `the state directory/pending_prototypes.jsonl`; only verified
     `dream` / `transcript_forensics.py` promotions ever enter `memory-index/learned_skill_prototypes.jsonl`.
3. Fast path (v6.4): a call that cannot change the telemetry (plain `read_file`, `manage_task`, `schedule`,
   `call_mcp_tool`, a non-mutating `run_command`, ...) with no unresolved failure returns `{}` without touching the
   telemetry file (re-opening a freshly written JSON costs ~7 ms of on-access scanning on this machine). An open
   failure is marked by an empty `tmp/turn_failflag_<conv>` file, checked with `os.path.exists` (no open).
   The fast path imports neither `json` nor `re` (+`enum`, ~15.7 ms together): the payload is parsed by the C
   scanner of the built-in `_json` module; `json` / `re` / the regexes load lazily on the full path only.
   The hook does not import typing at runtime or access the network.
4. Wave 3 (/goal & /plan, 2026-11-11) — read by `pre-tool-workflow-hook.py` and the Stop hook's /goal gate:
   - `plan_written`: a SUCCESSFUL write / edit with non-empty content of a `.md` in the chat's artifact dir
     `brain/<conv_id>/` (not `.system_generated/`, `.user_uploaded/`, `scratch/`) lifts the PreToolUse /plan gate;
     never set when the router said `workflow_modes.is_plan == false`. This is the only hook that sets it.
   - `code_mutations_since_verify`: +1 per successful write/edit of a code / config / skill file outside
     `brain/`, `antigravity-bridge/tmp/`, `antigravity-bridge/memory/`, `workflows-progress/`
   - `verification_ran` / `last_verification_failed`: a `run_command` whose simple command actually RUNS an external
     oracle (pytest, pnpm/npm/yarn test|build|type-check, cargo/go test, rules_size_lint.py, delivery_qa, a script's
     --self-test / selftest) with a synchronous exit status, including behind `python -m` / `uv run`
     / `poetry run` / `cmd /c` wrappers. `echo pytest`, `Get-Content pytest.ini`, `pip install pytest` run no oracle;
     a green run resets `code_mutations_since_verify` to 0
5. Wave 3.1 hardening: paths are normalized (`file:///` URIs, MSYS `/c/...`, `..`, case) and compared by directory
   boundary, never by substring; the telemetry read-modify-write runs under an inter-process lock on `<file>.lock`
   (msvcrt, <= 200 ms; on a timeout this call's update is skipped and logged — an unlocked write could roll back
   every update made meanwhile) and replaces the file atomically, so parallel tool calls no longer lose each other's
   updates; a half-written file (the PreInvocation hook writes non-atomically) is re-read before it counts
   as corrupt.
6. v6.9 live memory auto-ingest (2026-11-18, bug M2): a SUCCESSFUL write / edit of `antigravity-bridge/memory/<slug>.md`
   (directly in that folder; not `MEMORY_AGY.md`, `TOP_INSTINCTS.md`, `MEMORY.md` or a `_draft`) spawns a detached
   `pythonw unified_memory_engine.py live-ingest <note>` worker: it upserts the note's `MEMORY_AGY.md` bullet,
   live-ingests it into `unified_notes_index.json` + vectors + graph and gets the :8215 daemon to reload. Before, only
   `@bridge remember` indexed a note; a note written with write_file / edit_file stayed invisible to recall.
   Zero hook latency: `_winapi.CreateProcess` (C builtin; `import subprocess` costs ~37 ms under `-S`), no inherited
   handles (the hook's stdout pipe closes on time), out of the hook's Job Object when breakaway is allowed. Kill
   switch: `AGY_MEMORY_LIVE_INGEST=0`; the worker logs every run to `tmp/mem_live_ingest.jsonl`.
7. v7.5 auto-learning noise diet (2026-11-25; 92% of the Stop gates were noise):
   - failure classes: a BENIGN error — a harness educational gate (`[📚 SKILL CONTRACT`, `Duplicate Range-Read`,
     `[📋 PLAN MODE GATE]`, `BLOCKED by media_read_guard`: the tool never ran), a probe of a harness tool (`file does
     not exist`, `path is a directory`, a finished task, an offset past the end) or a search that matched nothing
     (`rg` / `grep` / `findstr` / `Select-String` / `git diff` / `git grep` + a bare `exit status 1`) — is neither a
     failure nor a fix: no `traj_failures` / `failed_tools` / `last_tool_failed` / debt, no `fix_after_fail_count`.
     A KNOWN failure (hard-coded `KNOWN_FAILURES`) queues its documented fix in `pending_inject` on the first hit
     (once per id per user turn) and never asks for a new trajectory. Only the rest is counted as before
   - `friction_skills`: the skills a COUNTED failing call itself touched (`skills/<name>/` in its path argument or
     command line); the debt hint names a skill only then (the Stop hook reads the key for its skill_friction gate)
   - doom-loop detector, per user turn: `doom_edit_counts` (successful edits per file), `doom_err_sigs` (repeats of
     `tool:error[:80]`), `doom_fail_count` -> one `[🔁 DOOM-LOOP DETECTED]` line in `pending_inject` (`doom_nudged`)
   - informational calls (`pytest --version` / `--help` / `--collect-only`, `-V`) are no verification; an oracle a
     harness gate denied did not run; a trajectory note written directly into `memory/` sets `traj_remember_seen`
   - `_safe_cid` names every per-conversation file (`trajectory_drafts/<cid>.json` as the Stop hook writes it);
     `_write_atomic` reports the commit, and the fail marker (under the telemetry lock) and the `pending_inject`
     lines follow a COMMITTED write only
"""

from __future__ import annotations

import os
from pathlib import Path
import sys
import time

TYPE_CHECKING = False
if TYPE_CHECKING:  # annotations only; importing typing costs ~3.6 ms per tool call
    from typing import Any

HOME = os.path.expanduser("~")
BRIDGE_DIR = os.path.join(HOME, ".gemini", "antigravity-bridge")
TMP_DIR = os.environ.get("AGY_HOOK_TMP_DIR") or os.path.join(BRIDGE_DIR, "tmp")  # v6.6: env override (tests)
BRAIN_DIR = os.path.join(HOME, ".gemini", "antigravity", "brain")
HOOK_ERR_LOG = os.path.join(TMP_DIR, "hook_errors.log")
LOCK_TIMEOUT_S = 0.2  # lock wait cap; on timeout this call's telemetry update is skipped (never written unlocked)
# v6.9 live memory auto-ingest (bug M2)
MEMORY_NOTES_DIR = os.path.join(BRIDGE_DIR, "memory")
MEMORY_INDEX_FILE_NAMES = frozenset({"memory.md", "memory_agy.md", "top_instincts.md"})  # case-folded
ENGINE_SCRIPT = os.path.join(BRIDGE_DIR, "bin", "unified_memory_engine.py")
PYTHONW_EXE = str(Path(sys.executable).with_name("pythonw.exe"))
# DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW; + CREATE_BREAKAWAY_FROM_JOB when the job allows it
SPAWN_FLAGS = 0x00000008 | 0x00000200 | 0x08000000
SPAWN_BREAKAWAY = 0x01000000

_RX: dict = {}


def _rx() -> dict:
    """Compiled regexes, built on first use (full path only): importing `re` costs ~12.7 ms on this machine."""
    if not _RX:
        import re

        _RX.update(
            skill_md=re.compile(r"[/\\]skills[/\\]([a-z0-9][a-z0-9_-]{1,50})[/\\](?:SKILL|GUIDE)\.md[\"']?$", re.I),
            # a skill's own script run, e.g. `python ".../skills/video-remake/scripts/video_remake.py" --swap ...`
            skill_script=re.compile(r"[/\\]skills[/\\]+([a-z0-9][a-z0-9_-]{1,50})[/\\]+scripts[/\\]", re.I),
            # v7.5 (F2): any file of a skill, `.../skills/<name>/...` (what a failing call has to touch to name it)
            skill_path=re.compile(r"[/\\]skills[/\\]+([a-z0-9][a-z0-9_-]{1,50})[/\\]", re.I),
            remember=re.compile(
                r"(?:agy-bridge\.py[\"\']?\s+remember\b|unified_memory_engine\.py[\"\']?\s+ingest\b)", re.I
            ),
            gotcha=re.compile(r"agy-bridge\.py[\"\']?\s+skill-gotcha\b", re.I),
            # v6.6: a trajectory note was recorded (`@bridge remember --type trajectory` / `trajectory.py add`)
            traj_remember=re.compile(
                r"(?:\bremember\b.{0,4000}?--type[=\s]+[\"\']?trajectory\b|trajectory\.py[\"\']?\s+add\b)", re.I | re.S
            ),
            # bridge subcommands that start a worker (same set as transcript_forensics.BRIDGE_WORKER_SUBS)
            bridge_worker=re.compile(
                r"agy-bridge\.py[\"\']?\s+(opus-batch|astra-batch|fable-batch|run-codex-profile|codex-run|opus|fable|"
                r"astra|claude|sonnet|haiku|codex|carbon|gemini)(?![\w-])",  # v6.4-w2: Gemini 4 Carbon / Argon worker
                re.I,
            ),
            # v6.4-w2: Antigravity turn wrappers (same state machine as the PreInvocation hook `_clean_user_content`)
            wrap_token=re.compile(
                r"<(/?)(USER_REQUEST|ADDITIONAL_METADATA|USER_SETTINGS_CHANGE|SYSTEM_MESSAGE|CONTEXT_SUMMARY|"
                r"EPHEMERAL_MESSAGE)>|\n?<truncated \d+ bytes>\n?"
            ),
            generic_block=re.compile(
                r"(?m)^[ \t]*<((?!USER_REQUEST>)[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)>[ \t]*\n.*?\n[ \t]*</\1>[ \t]*$", re.S
            ),
            request_split=re.compile(r"(<USER_REQUEST>.*?</USER_REQUEST>)", re.S),
            sys_prefix=re.compile(r"The following is a <SYSTEM_MESSAGE> not actually sent by the user\.[^\n]*"),
        )
    return _RX


class _ScanCtx:
    """Attributes the C scanner of `_json` reads (the same ones json.JSONDecoder exposes)."""

    strict = True
    object_hook = None
    object_pairs_hook = None
    parse_float = float
    parse_int = int
    parse_constant = float  # 'NaN' / 'Infinity' / '-Infinity'


def _loads(text: str):
    """json.loads without importing json/re (C scanner of `_json`); falls back to json.loads on any surprise."""
    s = text.strip()
    try:
        import _json

        obj, end = _json.make_scanner(_ScanCtx())(s, 0)  # type: ignore[arg-type]
        if end == len(s):
            return obj
    except Exception:
        pass
    import json

    return json.loads(s)


def _dumps(obj) -> str:
    import json

    return json.dumps(obj, ensure_ascii=False)


READ_TOOLS = ("read_file", "view_file")
WRITE_TOOLS = ("write_file", "write_to_file")
EDIT_TOOLS = ("edit_file", "replace_file_content", "multi_replace_file_content")
SUBAGENT_TOOLS = ("invoke_subagent",)
PATH_KEYS = ("Path", "AbsolutePath", "TargetFile", "targetFile", "path", "file_path")
CMD_KEYS = ("CommandLine", "commandLine", "command", "Command")
# what a write / edit puts into the file (a plan artifact counts only when this is non-empty)
CONTENT_KEYS = (
    "Content", "CodeContent", "content", "ReplacementContent", "Replacement", "ReplacementChunks", "NewString",
    "new_string",
)
MUTATION_WORDS = ("write", "sync", "git commit", "New-Item", "Set-Content", "skill-gotcha")
# Wave 3: a run_command mentioning none of these runs no oracle (exact detection: `_is_verification`, full path only)
VERIFY_CMD_MARKERS = (
    "pytest", "py.test", "npm", "yarn", "cargo", "go ", "rules_size_lint", "delivery_qa", "self-test", "selftest",
)
# a run_command without any of these cannot change the telemetry (matched on the lowercase command)
RELEVANT_CMD_MARKERS = tuple(
    m.lower()
    for m in ("agy-bridge", "unified_memory_engine", "skills", "trajectory.py") + MUTATION_WORDS + VERIFY_CMD_MARKERS
)
# Wave 3: a write/edit of these needs an external check before a /goal turn may stop
CODE_FILE_EXTS = frozenset({
    ".py", ".pyi", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".vue", ".svelte", ".go", ".rs", ".java", ".kt",
    ".kts", ".swift", ".dart", ".c", ".h", ".cc", ".cpp", ".hpp", ".cs", ".rb", ".php", ".lua", ".sh", ".bash", ".ps1",
    ".psm1", ".bat", ".cmd", ".sql", ".json", ".jsonc", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".xml",
    ".gradle", ".tf",
})
CODE_FILE_NAMES = frozenset({"dockerfile", "makefile"})
# no external check needed for writes under these roots (+ TMP_DIR, read at call time)
NO_VERIFY_ROOTS = (
    BRAIN_DIR, os.path.join(BRIDGE_DIR, "memory"), os.path.join(BRIDGE_DIR, "workflows-progress"),
    os.path.join(HOME, ".claude", "workflows-progress"),
)
NOT_PLAN_DIR_NAMES = frozenset({".system_generated", ".user_uploaded", "scratch"})
# external oracles (P1-5): what `_verifies` accepts as the program a command actually runs
VERIFY_PKG_SCRIPTS = frozenset({"test", "t", "build", "type-check", "typecheck"})
PKG_VALUE_FLAGS = frozenset({"--filter", "-f", "-c", "--dir", "--prefix", "--workspace"})
SELF_TEST_ARGS = frozenset({"--self-test", "--selftest", "selftest"})
VERIFY_SCRIPTS = ("rules_size_lint", "delivery_qa")
SHELL_PARSE_LIMIT = 8192  # quote-aware tokenizer bound (~1 ms)
# v7.5: flags that only print information — `pytest --version` / `--help` / `--collect-only` run no oracle. The short
# ones are compared case-sensitively: `-V` is "version", `-v` (verbose) is a real run
INFO_ONLY_FLAGS = frozenset({
    "--version", "--help", "--collect-only", "--collectonly", "--co", "--fixtures", "--fixtures-per-test", "--markers",
    "--setup-plan", "--setup-only",
})
INFO_ONLY_SHORT_FLAGS = frozenset({"-h", "-V"})
# v7.5 failure classes (F1): errors that are no bug of the agent's work never feed the auto-learning loop.
# Harness educational gates — a PreToolUse hook denied the call, the tool never ran (matched as written):
HARNESS_GATE_ERRORS = ("[📚 SKILL CONTRACT", "Duplicate Range-Read", "[📋 PLAN MODE GATE]", "BLOCKED by media_read_guard")
# probes of a harness tool, matched on the lowercase error (never for run_command: a program's own diagnostics)
PROBE_ERRORS = (
    "file does not exist", "path is a directory", "task is not running (status: done)", "is beyond the content length",
)
# a search that matched nothing exits 1: EVERY simple command of the line is one of these or `git diff` / `git grep`
SEARCH_PROGS = frozenset({"rg", "grep", "findstr", "select-string", "sls"})
GIT_VALUE_FLAGS = frozenset({"-c", "--git-dir", "--work-tree", "--namespace"})  # lowercase: `-C <path>` too
BARE_EXIT_WORDS = frozenset({  # all a bare `exit status 1` / `Command exited with code 1` may say besides the 1
    "exit", "exited", "status", "code", "command", "process", "with", "the", "failed", "returned", "error",
})
# v7.5 (F4): documented failures — the fix is queued at once (pending_inject), a new trajectory is never asked for.
# (id, lowercase marker in the error, one-line nudge)
KNOWN_FAILURES = (
    (
        "edit_target_mismatch", "target content not found in the file",
        "[Known Failure] Target не совпал побайтно: перечитай точный диапазон через read_file, проверь CRLF и "
        "смешанные концы строк, возьми короткий уникальный якорь. Разобрано в "
        "trajectory-edit-file-crlf-multiline-target-mismatch-2026-11-04.md; новую траекторию не пиши.",
    ),
    (
        "artifact_metadata", "artifactmetadata was provided but",
        "[Known Failure] ArtifactMetadata допустим только для файлов в каталоге артефактов чата (brain/<conv_id>/). "
        "Для остальных путей убери аргумент.",
    ),
)
# v7.5 doom-loop detector (per user turn: the PreInvocation hook rebuilds the telemetry on every new turn)
DOOM_EDITS_PER_FILE = 5  # successful edits of one file, with a failure in the same turn
DOOM_SAME_ERROR = 3  # repeats of one error signature
DOOM_MAP_CAP = 12  # entries kept in `doom_edit_counts` / `doom_err_sigs`

# --- command resolution: the same copy lives in pre-tool-workflow-hook.py (a test keeps the copies identical)
RUN_WORDS = frozenset({  # wrappers / shell hosts / env runners / launchers: the program comes after them
    "&", ".", "call", "nohup", "exec", "time", "env", "cmd", "powershell", "pwsh", "bash", "sh", "uv", "uvx", "run",
    "poetry", "pipenv", "pdm", "hatch", "conda", "pipx", "npx", "start-process", "saps", "start",
})
LAUNCH_WORDS = frozenset({"start-process", "saps", "start"})  # asynchronous: the launched program's result is unseen
VALUE_FLAGS = frozenset({  # flags whose value is not the program: python -X / -W, runners, shell hosts, launchers
    "-x", "-w", "--with", "--python", "-p", "--project", "--directory", "--from", "-n", "--name", "--cwd",
    "-executionpolicy", "-ep", "-windowstyle", "-workingdirectory", "-wd", "-encodedcommand", "-ec", "-e",
    "-redirectstandardoutput", "-redirectstandarderror", "-verb",
})


def _clean_user_input(raw: str) -> str:
    """`lastUserInput` without Antigravity wrappers: closed, unclosed (truncated) and orphaned ones (v6.4-w2)."""
    if not raw:
        return ""
    rx = _rx()
    s = rx["sys_prefix"].sub("", raw)
    if "<" in s:
        if "_" in s:
            s = "".join(
                p if p.startswith("<USER_REQUEST>") else rx["generic_block"].sub("", p) for p in rx["request_split"].split(s)
            )
        toks = list(rx["wrap_token"].finditer(s))
        out: list = []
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
    return " ".join(s.strip().split())[:600]


def _arg(args: dict[str, Any], keys: tuple[str, ...]) -> str:
    """First non-empty arg; transcript-style JSON-encoded strings (`"\\"C:\\\\x\\""`) are decoded."""
    for k in keys:
        v = args.get(k)
        if isinstance(v, str) and v.strip():
            v = v.strip()
            if len(v) >= 2 and v[0] == '"' and v[-1] == '"':
                try:
                    dec = _loads(v)
                    if isinstance(dec, str):
                        return dec
                except Exception:
                    pass
            return v
    return ""


def _push_unique(telem: dict[str, Any], key: str, value: str, keep: int = 80) -> bool:
    cur = list(telem.get(key) or [])
    if value in cur:
        return False
    cur.append(value)
    telem[key] = cur[-keep:]
    return True


def _safe_cid(conv_id) -> str:
    """v7.5: the filename-safe conversation id, the same contract in every hook — equals
    `re.sub(r'[^A-Za-z0-9_-]', '', str(conv_id or ''))[:80]` (`.` is dropped, nothing becomes `_`) without importing
    `re`. Names `turn_telemetry_<cid>.json`, `turn_failflag_<cid>`, `pending_inject_<cid>.txt` and
    `trajectory_drafts/<cid>.json`."""
    return "".join(c for c in str(conv_id or "") if c.isascii() and (c.isalnum() or c in "_-"))[:80]


def _bump(telem: dict[str, Any], key: str, item: str, cap: int = DOOM_MAP_CAP) -> int:
    """v7.5: +1 for `item` in the bounded counter map `telem[key]` -> its new count. Over `cap` the coldest entry
    (the oldest among equals) is dropped; the entry just counted always stays."""
    cur = telem.get(key)
    m = {str(k): v for k, v in cur.items() if type(v) is int} if isinstance(cur, dict) else {}
    n = m.pop(item, 0) + 1
    while len(m) >= cap:
        del m[min(m, key=m.get)]
    m[item] = n
    telem[key] = m
    return n


def _can_change_telemetry(t_name: str, t_args: dict[str, Any], err_msg: str) -> bool:
    """False for calls that leave every telemetry field untouched (the fast path skips the file round-trip)."""
    if err_msg or t_name in SUBAGENT_TOOLS or t_name in WRITE_TOOLS or t_name in EDIT_TOOLS:
        return True
    if t_name in READ_TOOLS:
        p = _arg(t_args, PATH_KEYS).lower()
        return "skill.md" in p or "guide.md" in p
    if t_name == "run_command":
        low = _arg(t_args, CMD_KEYS).lower()
        return any(m in low for m in RELEVANT_CMD_MARKERS)
    return False


# ------------------------------------------------------------------------------------------- paths
_HEX = b"0123456789abcdefABCDEF"


def _pct_decode(s: str) -> str:
    """`%XX` escapes of a `file:` URI (urllib.parse would import `re`)."""
    if "%" not in s:
        return s
    raw, out, i = s.encode("utf-8", "replace"), bytearray(), 0
    while i < len(raw):
        if raw[i] == 0x25 and i + 2 < len(raw) and raw[i + 1] in _HEX and raw[i + 2] in _HEX:
            out.append(int(raw[i + 1 : i + 3], 16))
            i += 3
        else:
            out.append(raw[i])
            i += 1
    return out.decode("utf-8", "replace")


def _norm_path(raw: str, cwd: str = "") -> str:
    """Absolute, case-folded form of a tool path for directory-boundary checks: `file:///c%3A/x` URIs and MSYS / Git
    Bash `/c/x` map to `c:\\x`; `..`, `.` and doubled separators collapse (`os.path.abspath`); a relative path
    resolves against `cwd`. "" = no usable path. (Same copy in the PreToolUse and PostToolUse hooks.)"""
    p = (raw or "").strip()
    if p[:5].lower() == "file:":
        p = _pct_decode(p[5:])
        if p[:2] == "//":
            host, _, rest = p[2:].partition("/")
            p = "/" + rest if host.lower() in ("", "localhost") else "//" + host + "/" + rest
        if p[:1] == "/" and p[2:3] == ":":
            p = p[1:]  # `/C:/x` -> `C:/x`
    p = p.replace("\\", "/")
    if sys.platform == "win32" and p[:1] == "/" and p[1:2].isascii() and p[1:2].isalpha() and p[2:3] in ("/", ""):
        p = p[1] + ":/" + p[3:]  # MSYS `/c/x` -> `c:/x`
    if p[:1] == "~":
        p = os.path.expanduser(p)
    try:
        if cwd and p and not os.path.isabs(p):
            p = os.path.join(_norm_path(cwd) or cwd, p)
        return os.path.normcase(os.path.abspath(p)) if p and "\x00" not in p else ""
    except (ValueError, OSError):
        return ""


def _under(p: str, root: str) -> bool:
    """Directory-boundary containment of normalized paths: `workspace-x` is not inside `workspace`."""
    if not (p and root):
        return False
    root = root.rstrip("\\/")
    return p == root or p.startswith(root + os.sep)


def _has_dir(p: str, names) -> bool:
    """A directory component of normalized `p` is one of `names` (lowercase)."""
    return any(part in names for part in p.split(os.sep)[:-1])


def _artifact_roots(conv_id: str, art_dir: str) -> list[str]:
    """The chat's artifact dirs, normalized: `~/.gemini/antigravity/brain/<conv_id>` and the payload's
    `artifactDirectoryPath` when it names this conversation (a broad path such as a drive root never becomes a zone).
    (Same copy in the PreToolUse and PostToolUse hooks.)"""
    cid = "".join(ch for ch in conv_id if ch.isascii() and (ch.isalnum() or ch in "_-")).lower()
    roots = [_norm_path(os.path.join(BRAIN_DIR, cid))] if cid else []
    art = _norm_path(art_dir) if art_dir else ""
    if art and cid and cid in art.split(os.sep):
        roots.append(art)
    return [r for r in roots if r]


def _needs_verification(p: str, is_skill_md: bool) -> bool:
    """A code / config / skill file (normalized path) outside the brain, bridge tmp / memory and workflow-progress
    dirs (Wave 3)."""
    if not p or any(_under(p, _norm_path(r)) for r in (TMP_DIR, *NO_VERIFY_ROOTS)):
        return False
    if is_skill_md:
        return True
    base = p.rsplit(os.sep, 1)[-1]
    dot = base.rfind(".")
    return base in CODE_FILE_NAMES or (dot > 0 and base[dot:] in CODE_FILE_EXTS)


def _is_plan_artifact(p: str, conv_id: str, art_dir: str) -> bool:
    """Normalized `p` is a `.md` in this chat's artifact dir (`brain/<conv_id>/` or `artifactDirectoryPath`), not a
    system / upload / scratch file: what the PreToolUse /plan gate waits for."""
    if not p.endswith(".md") or _has_dir(p, NOT_PLAN_DIR_NAMES):
        return False
    return any(_under(p, r) for r in _artifact_roots(conv_id, art_dir))


def _has_content(t_args: dict[str, Any]) -> bool:
    """The write / edit put something into the file (a transcript-style JSON string `"\\"\\""` is empty too)."""
    return any(
        _arg({k: v}, (k,)).strip() if isinstance(v, str) else bool(v) for k, v in t_args.items() if k in CONTENT_KEYS
    )


# ------------------------------------------------------------------------------------------- shell commands
def _split_commands(cmd: str, limit: int = SHELL_PARSE_LIMIT, *, result_only: bool = False) -> list[list[str]]:
    """Simple commands of a shell line, each a token list with the quotes removed: split on `;` `|` `&` (so `&&`,
    `||` and PowerShell's call operator too) and newlines outside quotes. Approximate on purpose — the PowerShell /
    cmd / POSIX forms agents type; only the first `limit` chars are read (linear)."""
    segs: list[list[str]] = []
    toks: list[str] = []
    cur: list[str] = []
    in_tok, quote = False, ""
    if result_only and len(cmd) > limit:
        return []
    last = len(cmd.rstrip()) - 1
    for i, ch in enumerate(cmd[:limit]):
        if quote:
            if ch == quote:
                quote = ""
            else:
                cur.append(ch)
        elif ch == '"' or ch == "'":
            quote, in_tok = ch, True
        elif result_only and ch == "#" and not in_tok:
            if "\n" in cmd[i:]:
                return []  # The shell dialect determines where verification resumes.
            break
        elif ch in " \t\r\f\v" or ch in ";|&\n":
            if result_only and ch == "|":
                return []  # Pipeline status or a short-circuit OR can mask a failed or skipped oracle.
            if result_only and ch == "&" and (in_tok or toks) and cmd[i + 1:i + 2] != "&":
                return []  # A background launch has no synchronous test result.
            if in_tok:
                toks.append("".join(cur))
                cur, in_tok = [], False
            if ch in ";|&\n" and toks:
                segs.append(toks)
                toks = []
                if result_only and ch in ";\n" and i < last:
                    segs.clear()  # Only the final statement supplies the exit status.
        else:
            cur.append(ch)
            in_tok = True
    if in_tok:
        toks.append("".join(cur))
    if toks:
        segs.append(toks)
    return segs


def _prog_base(tok: str) -> str:
    """Lowercase basename of a program token without `.exe` / `.cmd` / `.bat` (`C:\\Py\\Python.EXE` -> python)."""
    b = tok.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1].lower()
    for ext in (".exe", ".cmd", ".bat"):
        if b.endswith(ext):
            return b[: -len(ext)]
    return b


def _stem(tok: str) -> str:
    b = tok.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1].lower()
    for ext in (".pyw", ".py"):
        if b.endswith(ext):
            return b[: -len(ext)]
    return b


def _is_python(base: str) -> bool:
    b = base.lstrip("$")
    b = b[4:] if b.startswith("env:") else b
    return b.startswith("python") or b in ("py", "pyw")


def _is_cmd_string(w: str) -> bool:
    """A quoted command line (`"python x.py --a"`), not a program path with spaces (`C:\\Program Files\\x.exe`)."""
    parts = w.split(None, 1)
    if len(parts) < 2:
        return False
    f = parts[0].lower()
    return not ("\\" in f or "/" in f) or f.endswith((".exe", ".py", ".pyw", ".cmd", ".bat", ".ps1"))


def _resolve(toks: list[str], py: bool = False, depth: int = 0, *, result_only: bool = False) -> list[tuple[str, str, list[str], str, bool]]:
    """What one simple command runs: [(kind, name, args, head, launched)], usually one item. Env assignments,
    wrappers, shell hosts, env runners and launchers (`&`, `cmd /c`, `powershell -Command`, `uv run`, `poetry run`,
    `Start-Process`, ...) with their flags are skipped; a command string in program position (`cmd /c "x"`,
    `-ArgumentList "x"`) is split again. kind: "module" (`python -X utf8 -m pytest` -> pytest), "script"
    (`python x/rules_size_lint.py`, or a `.py` started directly -> rules_size_lint), "code" (`python -c`, a bare
    interpreter) or "prog" (lowercase basename without `.exe`). `launched`: behind Start-Process / start."""
    launched, i, n = False, 0, len(toks)
    while i < n:
        w = toks[i].strip("'\"")
        lw, b = w.lower(), _prog_base(w)
        if py and lw[:2] == "-m":
            mod = w[2:] or (toks[i + 1].strip("'\"") if i + 1 < n else "")
            return [("module", mod.lower(), toks[i + (1 if w[2:] else 2) :], w, launched)]
        if py and lw[:2] == "-c":
            return [("code", "", toks[i + 1 :], w, launched)]
        if lw[:1] == "-" or (lw[:1] == "/" and 1 < len(lw) <= 8 and "/" not in lw[1:] and "\\" not in lw):
            i += 2 if lw in VALUE_FLAGS else 1  # `-X utf8`, `/c`, `--with pytest`, `-NoProfile`
        elif "=" in w and w.split("=", 1)[0].isidentifier():
            i += 1  # `PYTHONPATH=. pytest`
        elif depth < 3 and _is_cmd_string(w):
            return [
                (k, nm, a, h, la or launched)
                for seg in _split_commands(w, result_only=result_only)
                for k, nm, a, h, la in _resolve(seg, py, depth + 1, result_only=result_only)
            ]
        elif b in RUN_WORDS or _is_python(b):
            launched, py, i = launched or b in LAUNCH_WORDS, py or _is_python(b), i + 1
        elif py or b.endswith((".py", ".pyw")):
            return [("script", _stem(w), toks[i + 1 :], w, launched)]
        else:
            return [("prog", b, toks[i + 1 :], w, launched)]
    return [("code", "", [], "", launched)] if py else []


def _words(args: list[str], value_flags: frozenset = frozenset()) -> list[str]:
    """Lowercase non-flag words of a command's args (flags, `+toolchain` and the values of `value_flags` skipped)."""
    out, j = [], 0
    while j < len(args):
        a = args[j].strip("'\"").lower()
        if a[:1] in ("-", "+"):
            j += 2 if a in value_flags else 1
            continue
        out.append(a)
        j += 1
    return out


def _info_only(args: list[str]) -> bool:
    """v7.5: the command only prints information (`--version`, `--help`, `--collect-only`, `-h`, `-V`, ...): whatever
    the program is, no oracle ran. `-v` (verbose) is a real run: the short flags are compared case-sensitively."""
    for a in args:
        s = a.strip("'\"")
        if s in INFO_ONLY_SHORT_FLAGS or s.lower() in INFO_ONLY_FLAGS:
            return True
    return False


def _verifies(kind: str, name: str, args: list[str], head: str, launched: bool) -> bool:
    """One resolved command runs an external oracle: pytest, a package `test` / `build` / `type-check` script,
    `cargo test`, `go test`, rules_size_lint / delivery_qa, or a script's `--self-test` / `selftest`. Never an
    asynchronous launch (`Start-Process pytest`: its result is not the command's exit code) and never an
    informational call (v7.5: `pytest --version`, `python -m pytest --help`, `pytest --collect-only`)."""
    if launched or kind == "code" or _info_only(args):
        return False
    self_test = any(a.strip("'\"").lower() in SELF_TEST_ARGS for a in args)
    mod = name.rsplit(".", 1)[-1]
    if kind != "prog":
        return (kind == "module" and mod == "pytest") or mod.startswith(VERIFY_SCRIPTS) or self_test
    if name in ("pytest", "py.test") or name.startswith(VERIFY_SCRIPTS):
        return True
    w = _words(args, PKG_VALUE_FLAGS)
    if name in ("npm", "pnpm", "yarn"):
        w = w[1:] if w[:1] in (["run"], ["run-script"]) else w
        return bool(w) and (w[0] in VERIFY_PKG_SCRIPTS or w[0].startswith(("test:", "build:")))
    if name in ("cargo", "go"):
        return w[:1] == ["test"]
    return self_test and ("/" in head or "\\" in head)  # an explicit program path, never `echo --self-test`


def _is_verification(cmd: str) -> bool:
    """A synchronous oracle contributes to the exit status of the final statement."""
    return any(
        _verifies(*r)
        for toks in _split_commands(cmd.strip(), result_only=True)
        for r in _resolve(toks, result_only=True)
    )


# ------------------------------------------------------------------------------------------- v7.5 failure classes
def _is_harness_gate(err_msg: str) -> bool:
    """A PreToolUse hook denied the call with an educational gate: the tool never ran."""
    return any(m in err_msg for m in HARNESS_GATE_ERRORS)


def _is_search_cmd(kind: str, name: str, args: list[str], head: str, launched: bool) -> bool:
    """One resolved command is a search whose exit code 1 means "no match": `rg`, `grep`, `findstr`,
    `Select-String` (`sls`), `git diff`, `git grep`."""
    if kind != "prog" or launched:
        return False
    return name in SEARCH_PROGS or (name == "git" and _words(args, GIT_VALUE_FLAGS)[:1] in (["diff"], ["grep"]))


def _is_benign_failure(t_name: str, t_args: dict[str, Any], err_msg: str) -> bool:
    """The error is an expected non-bug — neither a failure nor a fix: a harness educational gate, a probe of a
    harness tool (missing file, directory, finished task, offset past the end) or a search that matched nothing
    (EVERY simple command of the line is a search program and the error is a bare `exit status 1` /
    `Command exited with code 1`: `rg foo && python build.py` and `exit status 2` stay failures). Imports nothing:
    `main` calls it before the fast-path decision."""
    if not err_msg:
        return False
    if _is_harness_gate(err_msg):
        return True
    low = err_msg.lower()
    if t_name != "run_command":
        return any(m in low for m in PROBE_ERRORS)
    words = [w for w in (t.strip(".,;()[]'\"`") for t in low.replace(":", " ").split()) if w]
    if not (2 <= len(words) <= 8 and words[-1] == "1" and words[-2] in ("code", "status")):
        return False
    if not all(w in BARE_EXIT_WORDS for w in words[:-1]):
        return False
    cmd = _arg(t_args, CMD_KEYS)
    if len(cmd) > SHELL_PARSE_LIMIT:
        return False  # the tokenizer reads only the head of the line: an unseen tail could run anything
    for fd_dup in ("2>&1", "1>&2", ">&1", ">&2"):  # `&` would split `rg foo 2>&1` into `rg foo 2>` and `1`
        cmd = cmd.replace(fd_dup, " ")
    resolved = [r for toks in _split_commands(cmd) for r in _resolve(toks)]
    return bool(resolved) and all(_is_search_cmd(*r) for r in resolved)


def _benign_noop(t_name: str, t_args: dict[str, Any]) -> bool:
    """A benign error on this call leaves every telemetry field untouched (the round-trip can be skipped): a failed
    write / edit records nothing but the failure; other tools still count delegation, a failed SKILL.md read or a
    telemetry-relevant command line."""
    return t_name in WRITE_TOOLS or t_name in EDIT_TOOLS or not _can_change_telemetry(t_name, t_args, "")


def _known_failure(err_msg: str):
    """(id, nudge) of the documented failure the error names, None otherwise (hard-coded table: no file read)."""
    low = err_msg.lower()
    for kid, marker, nudge in KNOWN_FAILURES:
        if marker in low:
            return kid, nudge
    return None


def _skills_touched(t_args: dict[str, Any], rx: dict) -> list[str]:
    """Lowercase names of the skills a call touched: `skills/<name>/` in its path argument or command line (F2)."""
    out: list[str] = []
    for m in rx["skill_path"].finditer(_arg(t_args, PATH_KEYS) + "\n" + _arg(t_args, CMD_KEYS)):
        name = m.group(1).lower()
        if name not in out:
            out.append(name)
    return out


def _doom_loop_nudge(telem: dict[str, Any], cur_path: str = "", cur_base: str = "") -> str:
    """The one-per-turn doom-loop reminder ("" = below the thresholds, or already sent this turn): one file has
    >= DOOM_EDITS_PER_FILE successful edits while the turn has a failure, or one error signature came
    >= DOOM_SAME_ERROR times. `cur_path` / `cur_base`: normalized path and display name of this call's file."""
    if telem.get("doom_nudged"):
        return ""
    edits, sigs = telem.get("doom_edit_counts"), telem.get("doom_err_sigs")
    edits = edits if isinstance(edits, dict) else {}
    hot = max(edits, key=edits.get) if edits else ""
    looping = bool(hot) and edits[hot] >= DOOM_EDITS_PER_FILE and int(telem.get("doom_fail_count", 0) or 0) > 0
    if not looping and not (isinstance(sigs, dict) and any(n >= DOOM_SAME_ERROR for n in sigs.values())):
        return ""
    telem["doom_nudged"] = True
    hot_base = hot.rsplit(os.sep, 1)[-1]
    base = (cur_base if hot == cur_path else hot_base) if looping else (cur_base or hot_base)
    what = f"файла {base[:80]}" if base else "одного файла"
    return (
        f"[🔁 DOOM-LOOP DETECTED] 3+ одинаковых сбоя или 5+ правок {what} с ошибками между ними за один ход: "
        "остановись и не угадывай дальше. Перечитай точный диапазон файла, сверься с исключёнными гипотезами "
        f'(python "{Path.home().as_posix()}/.claude/scripts/trajectory.py" ruled-out "<симптом>") или отдай поиск '
        "первопричины независимому ревьюеру (codex-subagent)."
    )


def _is_trajectory_note(p: str, t_name: str, t_args: dict[str, Any]) -> bool:
    """v7.5 (M3): normalized `p` is a trajectory note written directly into the bridge `memory/` dir —
    `trajectory-*.md`, or (write tools) a note whose frontmatter declares `type: trajectory`."""
    folder, _, base = p.rpartition(os.sep)
    if not p.endswith(".md") or folder != _norm_path(MEMORY_NOTES_DIR) or base.startswith("_"):
        return False
    if base.startswith("trajectory-"):
        return True
    if t_name not in WRITE_TOOLS or base in MEMORY_INDEX_FILE_NAMES:
        return False
    lines = _arg(t_args, ("Content", "CodeContent", "content"))[:4000].lstrip("\ufeff \t\r\n").splitlines()
    if not lines or lines[0].strip() != "---":
        return False
    for ln in lines[1:]:
        if ln.strip() in ("---", "..."):
            break
        key, sep, val = ln.partition(":")
        if sep and ln[:1].strip() and key.strip().lower() == "type":  # a top-level key only
            return val.split("#", 1)[0].strip().strip("\"'").lower() == "trajectory"
    return False


def _drop_trajectory_draft(conv_id) -> None:
    """Remove the session's `trajectory_drafts/<cid>.json` (written by the Stop hook's trajectory gate) once a
    trajectory was recorded; fail-open."""
    try:
        t_state = Path(os.environ.get("AGY_STATE_DIR") or str(Path.home() / ".gemini" / "antigravity-bridge" / "state"))
        t_dir = os.environ.get("AGY_TRAJECTORY_DRAFTS_DIR") or os.path.join(t_state, "trajectory_drafts")
        cid = _safe_cid(str(conv_id or "").strip())
        if cid:
            d_fp = os.path.join(t_dir, cid + ".json")
            if os.path.isfile(d_fp):
                os.unlink(d_fp)
    except Exception:
        pass


def _log_err(msg: str) -> None:
    try:
        os.makedirs(TMP_DIR, exist_ok=True)
        with open(HOOK_ERR_LOG, "a", encoding="utf-8") as fh:
            fh.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] post-tool: {msg}\n")
    except Exception:
        pass


def _state_dir() -> str:
    p = Path(os.environ.get("AGY_STATE_DIR") or str(Path.home() / ".gemini" / "antigravity-bridge" / "state"))
    p.mkdir(parents=True, exist_ok=True)
    return str(p)


def _append_pending_prototype(row: dict[str, Any]) -> None:
    with open(os.path.join(_state_dir(), "pending_prototypes.jsonl"), "a", encoding="utf-8") as fh:
        fh.write(_dumps(row) + "\n")


# ------------------------------------------------------------------------------------------- v6.9 memory live ingest
def _memory_note_target(t_name: str, t_args: dict[str, Any], err_msg: str) -> str:
    """Normalized path of the memory note a SUCCESSFUL write / edit just changed: a `.md` directly inside
    `antigravity-bridge/memory/` (the folder the unified index reads), never one of the index files or a `_draft`.
    "" = nothing to ingest."""
    if err_msg or not (t_name in WRITE_TOOLS or t_name in EDIT_TOOLS):
        return ""
    p = _norm_path(_arg(t_args, PATH_KEYS))
    if not p.endswith(".md"):
        return ""
    folder, _, base = p.rpartition(os.sep)
    if folder != _norm_path(MEMORY_NOTES_DIR) or base in MEMORY_INDEX_FILE_NAMES or base.startswith("_"):
        return ""
    return p


def _quote_arg(arg: str) -> str:
    """One argument of a Windows command line by the MS C runtime rules: byte-for-byte what
    `subprocess.list2cmdline([arg])` produces (a test keeps them identical)."""
    need_quote = (" " in arg) or ("\t" in arg) or not arg
    out: list[str] = ['"'] if need_quote else []
    slashes = 0
    for ch in arg:
        if ch == "\\":
            slashes += 1
        elif ch == '"':
            out.append("\\" * (slashes * 2) + '\\"')
            slashes = 0
        else:
            out.append("\\" * slashes + ch)
            slashes = 0
    out.append("\\" * (slashes * 2 if need_quote else slashes))
    if need_quote:
        out.append('"')
    return "".join(out)


class _StartupInfo:
    """The attributes `_winapi.CreateProcess` reads (`subprocess.STARTUPINFO` without importing subprocess)."""

    dwFlags = 0
    hStdInput = None
    hStdOutput = None
    hStdError = None
    wShowWindow = 0
    lpAttributeList = None


def _spawn_detached(argv: list, cwd: str) -> str:
    """Start `argv` fully detached and return at once: "breakaway" (left the hook's Job Object), "detached" (the
    job forbids breakaway: still detached, no console) or "" (could not start). Handles are NOT inherited, so the
    child never holds the hook's stdout pipe open. `_winapi` is a C builtin: no ~37 ms `import subprocess`."""
    try:
        import _winapi  # type: ignore[import-not-found]
    except ImportError:
        return ""
    cmdline = " ".join(_quote_arg(str(a)) for a in argv)
    for extra, how in ((SPAWN_BREAKAWAY, "breakaway"), (0, "detached")):
        try:
            hp, ht, _pid, _tid = _winapi.CreateProcess(
                None, cmdline, None, None, False, SPAWN_FLAGS | extra, None, cwd, _StartupInfo()
            )
        except OSError:
            continue
        for h in (ht, hp):
            try:
                _winapi.CloseHandle(h)
            except OSError:
                pass
        return how
    return ""


def _pythonw() -> str:
    """The windowless interpreter (a console `python.exe` started detached would flash no window but still costs a
    console allocation); falls back to the running interpreter."""
    if os.path.isfile(PYTHONW_EXE):
        return PYTHONW_EXE
    cand = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return cand if os.path.isfile(cand) else sys.executable


def _spawn_memory_live_ingest(note: str) -> str:
    """Hand a directly written memory note to the detached `live-ingest` worker (MEMORY_AGY.md bullet + live
    index + daemon reload). -> how it started, "disabled" or "" (failure, logged)."""
    if os.environ.get("AGY_MEMORY_LIVE_INGEST", "1") == "0":
        return "disabled"
    how = _spawn_detached([_pythonw(), "-B", ENGINE_SCRIPT, "live-ingest", note], os.path.dirname(ENGINE_SCRIPT))
    if not how:
        _log_err(f"memory live-ingest spawn failed for {note}")
    return how


# ------------------------------------------------------------------------------------------- telemetry file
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


def _read_json_file(path: str) -> dict[str, Any] | None:
    """The JSON object in `path` (None: missing / not an object), read under the lock. Transient failures — a file
    mid-write by the PreInvocation hook (a non-atomic writer), a sharing violation during an antivirus scan — get two
    re-reads 10 ms apart; a file that stays unopenable raises (the update is skipped: rebuilding the telemetry from
    defaults would wipe the turn), content that stays corrupt counts as missing and is replaced."""
    for attempt in range(3):
        try:
            with open(path, encoding="utf-8", errors="ignore") as fh:
                obj = _loads(fh.read())
            return obj if isinstance(obj, dict) else None
        except FileNotFoundError:
            return None
        except OSError:
            if attempt == 2:
                raise
        except Exception:
            pass
        if attempt < 2:
            time.sleep(0.01)
    return None


def _retry_file_op(op, *paths: str) -> None:
    for retry in range(6):
        try:
            op(*paths)
            return
        except FileNotFoundError:
            raise
        except OSError as exc:
            if retry == 5 or (os.name != "nt" and not isinstance(exc, PermissionError)):
                raise
            time.sleep(0.005 * (retry + 1))


def _write_atomic(path: str, data: str) -> bool:
    """Strict temp file + `os.replace` (never falls back to truncating plain write on sharing violation / ENOSPC,
    preserving the previous valid snapshot rather than zeroing out telemetry). v7.5: -> True only after a successful
    `os.replace`; exhausted retries and any other OSError are logged and give False, so the caller never
    acknowledges state it failed to persist."""
    tmp = f"{path}.{os.getpid()}.tmp"
    committed = False
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(data)
        _retry_file_op(os.replace, tmp, path)
        committed = True
    except OSError as exc:
        _log_err(f"atomic write failed: {os.path.basename(path)}: {exc}")
    finally:
        if not committed:
            try:
                _retry_file_op(os.unlink, tmp)
            except FileNotFoundError:
                pass
            except OSError as exc:
                _log_err(f"atomic temp cleanup failed: {os.path.basename(tmp)}: {exc}")
    return committed


def _verification_is_background(t_args: dict[str, Any], payload: dict[str, Any]) -> bool:
    """True when a verification `run_command` was backgrounded / async without a synchronous exit code 0."""
    if t_args.get("IsDaemon") or t_args.get("isDaemon"):
        return True
    if payload.get("isBackground") or payload.get("background") or payload.get("taskId") or payload.get("task_id"):
        return True
    st = str(payload.get("status") or "").strip().lower()
    if st in ("running", "background", "pending", "queued"):
        return True
    out_parts: list[str] = []
    for k in ("output", "toolOutput", "result", "stdout", "response", "message"):
        v = payload.get(k)
        if isinstance(v, str) and v:
            out_parts.append(v)
        elif isinstance(v, dict):
            for sk in ("output", "stdout", "text", "message", "status"):
                sv = v.get(sk)
                if isinstance(sv, str) and sv:
                    out_parts.append(sv)
    out_low = "\n".join(out_parts).lower()
    if "running as a background task" in out_low or "background task" in out_low or "task logs are available at" in out_low:
        return True
    exit_code = payload.get("exitCode", payload.get("exit_code"))
    if exit_code is not None:
        return str(exit_code).strip() != "0"
    if ("toolCall" in payload or "conversationId" in payload or out_low) and "command exited with code 0" not in out_low:
        return True
    return False


def _update_telemetry(
    telem: dict[str, Any], t_name: str, t_args: dict[str, Any], err_msg: str, conv_id: str, payload: dict[str, Any],
    rx: dict, nudges: list | None = None,
) -> str:
    """Apply one tool call to the loaded telemetry (in place); -> the ephemeral debt message ("" = none).
    v7.5: `nudges` (when given) receives the other one-line reminders for the pending_inject queue: the
    `[Known Failure]` fix and the doom-loop notice."""
    # 1. Track failure -> recovery trajectories & inject actionable debt at the moment of failure
    ephemeral_debt = ""
    # v7.5 failure classes: a BENIGN error (harness gate / probe / search no-match) is neither a failure nor a fix;
    # a KNOWN failure is documented already (its fix is nudged at once, no new trajectory); only the rest is COUNTED
    try:
        benign = _is_benign_failure(t_name, t_args, err_msg)
        known = None if (benign or not err_msg) else _known_failure(err_msg)
    except Exception:  # fail-open: an unclassified error is counted, as before v7.5
        benign, known = False, None
    counted = bool(err_msg) and not benign and known is None
    nudges = nudges if nudges is not None else []
    doom_moved, cur_path, cur_base = False, "", ""
    # 0. v6.6 Auto-Trajectory Extraction Gate feed, read by the Stop hook. Session-scoped: the PreInvocation hook
    #    carries the `traj_*` keys over user turns. Bounded: the last 12 failures + the newest successful step.
    try:
        tf = [f for f in (telem.get("traj_failures") or []) if isinstance(f, dict)]
        prev_ok = telem.get("traj_last_ok_step", -1)
        prev_ok = prev_ok if isinstance(prev_ok, int) else -1
        step = payload.get("stepIdx")
        if not isinstance(step, int) or isinstance(step, bool) or step < 0:
            # no stepIdx in the payload: keep the order with a synthetic counter
            step = max([prev_ok] + [f["step"] for f in tf if isinstance(f.get("step"), int)]) + 1
        if counted:
            tf.append({"step": step, "tool": t_name[:60], "err": err_msg[:160]})
            telem["traj_failures"] = tf[-12:]
        elif not err_msg and step > prev_ok:
            telem["traj_last_ok_step"] = step
    except Exception:
        pass
    if counted:
        fails = list(telem.get("failed_tools") or [])
        fails.append(f"{t_name}:{err_msg[:120]}")
        telem["failed_tools"] = fails[-10:]
        telem["last_tool_failed"] = True
        # v7.5 (F2): a skill is named only when THIS failing call touched `skills/<name>/` (path argument or command
        # line); the Stop hook reads `friction_skills` to decide whether its skill_friction gate may name a skill
        try:
            touched = _skills_touched(t_args, rx)
            for sk in touched:
                _push_unique(telem, "friction_skills", sk, keep=10)
        except Exception:
            touched = []
        if len(fails) >= 2 and not telem.get("failure_debt_injected"):
            telem["failure_debt_injected"] = True
            active_sk = touched[0] if touched else None
            sk_hint = (
                f"`@bridge skill-gotcha {active_sk} --symptom \"...\" --fix \"...\"`"
                if active_sk
                else "`@bridge remember --type trajectory --slug trajectory-... --description \"...\" --content \"...\"`"
            )
            ephemeral_debt = (
                f"[⚠️ ДОЛГ В МОМЕНТ СБОЯ (сбоев подряд: {len(fails)})] "
                f"Инструмент `{t_name}` вернул ошибку (`{err_msg[:90]}`). "
                f"1) Сверься с исключёнными гипотезами (`python \"{Path.home().as_posix()}/.claude/scripts/trajectory.py\" ruled-out \"<симптом>\"`), чтобы не повторять чужие грабли; "
                f"2) После обхода сбоя ОБЯЗАТЕЛЬНО закрой долг памяти в этом же ходу через {sk_hint}."
            )
    elif not err_msg:  # v7.5: a benign / known error is no fix either
        if telem.get("last_tool_failed"):
            telem["fix_after_fail_count"] = int(telem.get("fix_after_fail_count", 0)) + 1
            telem["last_tool_failed"] = False
    # v7.5: a known failure queues its documented fix on the FIRST hit, once per id per user turn; known and counted
    # failures feed the doom-loop counters (failures this turn, repeats of one error signature)
    try:
        if known is not None and _push_unique(telem, "known_failures_nudged", known[0], keep=10):
            nudges.append(known[1])
        if counted or known is not None:
            telem["doom_fail_count"] = int(telem.get("doom_fail_count", 0) or 0) + 1
            _bump(telem, "doom_err_sigs", f"{t_name[:40]}:{' '.join(err_msg.lower().split())[:80]}")
            raw_p = _arg(t_args, PATH_KEYS)
            cur_path, cur_base, doom_moved = _norm_path(raw_p)[-240:], os.path.basename(raw_p.rstrip("\\/")), True
    except Exception:
        pass

    # 1b. Delegation actually performed this turn (forensics compares it with the hint's LEVEL 0-3);
    #     counted on the call itself, success or not: the decision to delegate is what is measured.
    if t_name in SUBAGENT_TOOLS:
        telem["subagent_invocations"] = int(telem.get("subagent_invocations", 0) or 0) + 1
        _push_unique(telem, "subagent_kinds", t_name, keep=20)
    elif t_name == "run_command":
        for m_w in rx["bridge_worker"].finditer(_arg(t_args, CMD_KEYS)):
            sub = m_w.group(1).lower()
            telem["subagent_invocations"] = int(telem.get("subagent_invocations", 0) or 0) + (
                2 if sub.endswith("-batch") else 1
            )
            _push_unique(telem, "subagent_kinds", f"bridge:{sub}", keep=20)

    # 2. Track SKILL.md reads; router misses become PENDING prototype candidates (never auto-learned)
    if t_name in READ_TOOLS and err_msg:
        m_fail = rx["skill_md"].search(_arg(t_args, PATH_KEYS))
        if m_fail:  # e.g. a routed skill that is not installed yet (video-remake before its SKILL.md lands)
            _push_unique(telem, "failed_skill_reads", m_fail.group(1).lower(), keep=20)
    elif t_name in READ_TOOLS and not err_msg:
        p_val = _arg(t_args, PATH_KEYS)
        m_sk = rx["skill_md"].search(p_val)
        if m_sk:
            sk_name = m_sk.group(1).lower()
            skills_read = list(telem.get("skills_read") or [])
            if sk_name not in skills_read:
                skills_read.append(sk_name)
                telem["skills_read"] = skills_read
            session_read = list(telem.get("session_skills_read") or [])
            if sk_name not in session_read:
                session_read.append(sk_name)
                telem["session_skills_read"] = session_read[-80:]

            routed_all = [str(x).lower() for x in (telem.get("routed_skills") or [])]
            submitted = list(telem.get("pending_submitted") or [])
            q_for_proto = str(telem.get("user_text", "")).strip()
            if sk_name not in routed_all and sk_name not in submitted and len(q_for_proto) >= 14:
                submitted.append(sk_name)
                telem["pending_submitted"] = submitted
                try:
                    _append_pending_prototype(
                        {
                            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                            "conv_id": conv_id,
                            "user_step_idx": telem.get("user_step_idx", -1),
                            "query": q_for_proto,
                            "routed_top2": routed_all[:2],
                            "routed_skills": routed_all,
                            "opened_skill": sk_name,
                            "source": "post_tool_use",
                            "status": "pending",
                        }
                    )
                except Exception as exc:
                    _log_err(f"pending_prototypes: {exc}")

    # 3. Track memory notes, skill evolutions, and mutating actions (paths normalized: `..`, `file:///`, MSYS)
    elif (t_name in WRITE_TOOLS or t_name in EDIT_TOOLS) and not err_msg:
        telem["mutating_actions"] = int(telem.get("mutating_actions", 0)) + 1
        p_raw = _arg(t_args, PATH_KEYS)
        p_abs = _norm_path(p_raw)
        if p_abs.endswith(".md") and _under(p_abs, _norm_path(os.path.join(BRIDGE_DIR, "memory"))):
            telem["memory_written"] = True
            # v7.5 (M3): a trajectory note written directly is recorded exactly like `@bridge remember --type trajectory`
            if _is_trajectory_note(p_abs, t_name, t_args):
                telem["traj_remember_seen"] = True
                _drop_trajectory_draft(telem.get("conv_id") or conv_id)
        if p_abs:  # v7.5 doom-loop detector: successful edits per file this turn
            try:
                cur_path, cur_base, doom_moved = p_abs[-240:], os.path.basename(p_raw.rstrip("\\/")), True
                _bump(telem, "doom_edit_counts", cur_path)
            except Exception:
                pass
        is_skill_md = bool(rx["skill_md"].search(p_abs or p_raw))
        if is_skill_md:
            telem["skill_updated"] = True
        # Wave 3: plan artifact (lifts the /plan gate: only a real, non-empty write and never against the router's
        # explicit `is_plan: false`) / code change waiting for an external check (/goal gate)
        wf = telem.get("workflow_modes")
        if (
            _is_plan_artifact(p_abs, conv_id, str(payload.get("artifactDirectoryPath") or ""))
            and _has_content(t_args)
            and not (isinstance(wf, dict) and wf.get("is_plan") is False)
        ):
            telem["plan_written"] = True
        if _needs_verification(p_abs, is_skill_md):
            telem["code_mutations_since_verify"] = int(telem.get("code_mutations_since_verify", 0) or 0) + 1

    elif t_name == "run_command":
        cmd_line = _arg(t_args, CMD_KEYS)
        # Wave 3: external oracle runs (failed or green); a green SYNCHRONOUS one clears the unverified-change counter
        # (v7.5: an oracle a harness gate denied did not run; v7.6: a backgrounded/async launch has no finished result yet)
        if _is_verification(cmd_line) and not _is_harness_gate(err_msg):
            if err_msg:
                telem["verification_ran"] = True
                telem["last_verification_failed"] = True
            elif not _verification_is_background(t_args, payload):
                telem["verification_ran"] = True
                telem["last_verification_failed"] = False
                telem["code_mutations_since_verify"] = 0
        if not err_msg:
            if rx["remember"].search(cmd_line):
                telem["memory_written"] = True
            if rx["traj_remember"].search(cmd_line):
                telem["traj_remember_seen"] = True  # v6.6: the Stop hook's trajectory gate stays silent
                _drop_trajectory_draft(telem.get("conv_id") or conv_id)  # v7.5: `_safe_cid` name, as Stop writes it
            if rx["gotcha"].search(cmd_line):
                telem["skill_updated"] = True
            if any(w in cmd_line for w in MUTATION_WORDS):
                telem["mutating_actions"] = int(telem.get("mutating_actions", 0)) + 1
            # skill used through its scripts without reading SKILL.md (e.g. video-remake/scripts/video_remake.py)
            for m_sx in rx["skill_script"].finditer(cmd_line):
                _push_unique(telem, "skills_executed", m_sx.group(1).lower(), keep=40)
    if doom_moved:  # v7.5 doom-loop detector: at most one reminder per user turn
        try:
            doom = _doom_loop_nudge(telem, cur_path, cur_base)
            if doom:
                nudges.append(doom)
        except Exception:
            pass
    return ephemeral_debt


def main() -> int:
    try:
        if hasattr(sys.stdin, "reconfigure"):
            sys.stdin.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        raw_in = sys.stdin.read()
        if not raw_in.strip():
            print("{}")
            return 0
        payload = _loads(raw_in)
        if not isinstance(payload, dict):
            print("{}")
            return 0
    except Exception:
        print("{}")
        return 0

    try:
        conv_id = str(payload.get("conversationId", "")).strip()
        if not conv_id:
            print("{}")
            return 0

        raw_tc = payload.get("toolCall")
        tool_call: dict[str, Any] = raw_tc if isinstance(raw_tc, dict) else {}
        t_name = str(tool_call.get("name", "")).strip()
        raw_args = tool_call.get("args")
        if isinstance(raw_args, str):
            try:
                raw_args = _loads(raw_args)
            except Exception:
                raw_args = {}
        t_args: dict[str, Any] = raw_args if isinstance(raw_args, dict) else {}
        err_msg = str(payload.get("error") or "").strip()
        if t_name == "run_command" and not err_msg:
            exit_code = payload.get("exitCode", payload.get("exit_code"))
            if exit_code is not None and str(exit_code) != "0":
                err_msg = f"Command exited with code {exit_code}"

        safe_cid = _safe_cid(conv_id)
        fail_flag = os.path.join(TMP_DIR, f"turn_failflag_{safe_cid}")
        # v7.5: a benign error (harness gate / probe / search no-match) is neither a failure nor a fix — when the call
        # records nothing else, skip the telemetry round-trip and leave the fail flag exactly as it is
        try:
            benign_skip = bool(err_msg) and _is_benign_failure(t_name, t_args, err_msg) and _benign_noop(t_name, t_args)
        except Exception:
            benign_skip = False
        if benign_skip:
            print("{}")
            return 0
        # FAST PATH: nothing to record and no failure waiting for its fix -> no telemetry file I/O at all
        if not _can_change_telemetry(t_name, t_args, err_msg) and not os.path.exists(fail_flag):
            print("{}")
            return 0

        # v6.9 (M2): a memory note written / edited directly is live-indexed by a detached worker. Started before the
        # telemetry lock, so a telemetry lock timeout below can never swallow it.
        note_target = _memory_note_target(t_name, t_args, err_msg)
        if note_target:
            _spawn_memory_live_ingest(note_target)

        os.makedirs(TMP_DIR, exist_ok=True)
        telem_file = os.path.join(TMP_DIR, f"turn_telemetry_{safe_cid}.json")
        user_txt = _clean_user_input(str(payload.get("lastUserInput", "")))
        rx = _rx()  # `re`, the regexes and `json` load BEFORE the lock: the critical section stays ~1 ms
        _dumps(None)
        fd = _lock(telem_file)  # parallel tool calls run parallel PostToolUse hooks: serialize the read-modify-write
        if fd is None:  # lock timeout: an unlocked write could roll back other writers; lose only this update
            _log_err("telemetry lock timeout: this call's update skipped")
            print("{}")
            return 0
        try:
            telem: dict[str, Any] = {
                "conv_id": conv_id,
                "user_step_idx": -1,
                "user_text": user_txt,
                "routed_skills": [],
                "skills_read": [],
                "session_skills_read": [],
                "pending_submitted": [],
                "failed_tools": [],
                "last_tool_failed": False,
                "fix_after_fail_count": 0,
                "mutating_actions": 0,
                "subagent_invocations": 0,
                "memory_written": False,
                "skill_updated": False,
            }
            loaded = _read_json_file(telem_file)
            if loaded:
                telem.update(loaded)
                if user_txt and not telem.get("user_text"):
                    telem["user_text"] = user_txt
            nudges: list = []  # v7.5: `[Known Failure]` / doom-loop lines; the failure reminder joins them below
            ephemeral_debt = _update_telemetry(telem, t_name, t_args, err_msg, conv_id, payload, rx, nudges)
            committed = _write_atomic(telem_file, _dumps(telem))
            if committed:
                # v7.5: the fail marker follows the COMMITTED telemetry and changes under the same lock (updated after
                # the unlock, an older callback could delete the marker of a newer failure)
                try:
                    if telem.get("last_tool_failed"):
                        if not os.path.exists(fail_flag):
                            open(fail_flag, "w").close()
                    elif os.path.exists(fail_flag):
                        os.remove(fail_flag)
                except OSError as exc:
                    _log_err(f"fail marker update failed: {os.path.basename(fail_flag)}: {exc}")
        finally:
            _unlock(fd)
        if ephemeral_debt:
            nudges.append(ephemeral_debt)
        if committed and nudges:  # v7.5: nothing is announced for an update that was not persisted (logged above)
            # v6.5 P0-3: PostToolUse contract only accepts `{}` (hooks.md:244-265); top-level ephemeralMessage was
            # dropped 112/112 times. Queue it under lock for immediate mid-turn delivery on the next PreInvocation!
            pend_path = os.path.join(TMP_DIR, f"pending_inject_{safe_cid}.txt")
            p_fd = _lock(pend_path)
            if p_fd is not None:
                try:
                    with open(pend_path, "a", encoding="utf-8") as pfh:
                        pfh.write("".join(" ".join(n.split()) + "\n" for n in nudges))  # one line per nudge
                except OSError:
                    pass
                finally:
                    _unlock(p_fd)
    except Exception as exc:
        _log_err(str(exc))

    print("{}")
    return 0


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        print("{}")
