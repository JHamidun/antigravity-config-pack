#!/usr/bin/env python3
"""Antigravity PreToolUse Hook (v5.0): Unified Security + Token Shield.

1. Fail-Closed Canonical Read-Only Guard:
   - Protects .credentials.master.env, .gmail-tokens, *oauth*.json (in .claude),
     .claude/settings.json, chats.db*, history.jsonl*, history-live, .claude/projects,
     .claude/sessions, .codex, .brain, _casebook via os.path.realpath (resolving
     Windows Junctions, symlinks, .., %VAR%, $env:VAR, ~, MSYS /c/... paths, NTFS ADS).
   - Blocks shell redirects (>, >>), tee/Tee-Object, sort -o, Set-Content/Add-Content/Out-File,
     Copy-Item/cp (to protected dst), Move-Item/mv/Rename-Item (from or to protected),
     destructive commands (rm/Remove-Item/del/rmdir), and inline script writes (python -c ...).
   - L3 Local Script Body Inspection: inspects first 64 KB of untrusted local .py/.ps1/.sh/.cmd
     scripts invoked via run_command for local Docker/WSL, destructive canonical ops, or
     protected-root writes.
   - Optional Local Docker/WSL Guard (opt-in via AGY_BLOCK_LOCAL_DOCKER=1)
     per command segment (defeating `echo 'ssh '; docker ps` bypass while allowing remote
     `ssh <host> "docker ps"`).
   - Fail-closed on malformed stdin JSON or unexpected exceptions during security validation of
     mutating tools; fail-open (logged to tmp/hook_errors.log) on non-security caches.
   - Scoped permissionOverrides without wildcard `command(*)`.
2. Append-Ledger Guard (O(1) Output Token Enforcement):
   - Requires Append=True on growing rewrites of non-empty ledger *.jsonl files (and general
     *.jsonl > 512 B), while permitting intentional pruning (Overwrite=True with smaller content).
3. Revision-Aware Duplicate Range-Read Guard (the state directory/reads.db, SQLite WAL):
   - Blocks accidental duplicate (conv_id, realpath, start_line, end_line, byte_offset) reads
     when mtime_ns and size are unchanged within 20 min and <=35 reads, with a one-shot
     circuit breaker (hit_count == 0 -> deny once; immediate retry -> allow) to prevent
     post-compaction deadlocks.
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import sqlite3
import sys
import time
import traceback
from pathlib import Path
from urllib.parse import urlparse

HOME_DIR = Path.home()
CLAUDE_ROOT_NORM = os.path.normcase(os.path.realpath(str(HOME_DIR / ".claude")))
BRIDGE_DIR = HOME_DIR / ".gemini" / "antigravity-bridge"
HOOK_ERROR_LOG = BRIDGE_DIR / "tmp" / "hook_errors.log"
DEFAULT_READS_DB = Path(os.environ.get("AGY_STATE_DIR") or str(Path.home() / ".gemini" / "antigravity-bridge" / "state")) / "reads.db"

MUTATING_FILE_TOOLS = frozenset({"write_file", "edit_file", "write_to_file", "replace_file_content"})
WRITE_LEDGER_TOOLS = frozenset({"write_file", "write_to_file"})
READ_FILE_TOOLS = frozenset({"read_file", "view_file"})
MUTATING_TOOLS = MUTATING_FILE_TOOLS | frozenset({"run_command", "call_mcp_tool"})

PROTECTED_EXACT_OR_DIRS_RAW = [
    HOME_DIR / ".credentials.master.env",
    HOME_DIR / ".gmail-tokens",
    Path(__file__).resolve(),
    (Path.home() / ".claude/.credentials.master.env"),
    (Path.home() / ".claude/.credentials.json"),
    (Path.home() / ".claude/.gmail-tokens"),
    (Path.home() / ".claude/settings.json"),
    (Path.home() / ".claude/settings.local.json"),
    (Path.home() / ".claude/CLAUDE.md"),
    (Path.home() / ".claude/hooks"),
    (Path.home() / ".claude/projects"),
    (Path.home() / ".claude/sessions"),
    (Path.home() / ".claude/history.jsonl"),
    (Path.home() / ".claude/history-live"),
    (Path.home() / ".claude/chats.db"),
    (Path.home() / ".claude.json"),
    (Path.home() / ".codex"),
    (Path.home() / ".brain"),
    (Path.home() / "_casebook"),
    (Path.home() / ".gemini/antigravity-bridge/bin/readonly-guard-hook.py"),
]

PROTECTED_ROOTS_NORM: tuple[str, ...] = tuple(
    dict.fromkeys(
        p
        for raw in PROTECTED_EXACT_OR_DIRS_RAW
        for p in (
            os.path.normcase(os.path.abspath(raw)),
            os.path.normcase(os.path.realpath(raw)),
        )
    )
)

TRUSTED_SCRIPT_DIRS_NORM: tuple[str, ...] = tuple(
    os.path.normcase(os.path.realpath(p))
    for p in (
        str(BRIDGE_DIR / "bin"),
        str(HOME_DIR / ".claude" / "scripts"),
        str(HOME_DIR / ".claude" / "tools"),
    )
)

STRICT_LEDGER_PATTERNS: tuple[str, ...] = (
    "decisions*.jsonl",
    "*ledger*.jsonl",
    "*events*.jsonl",
    "*backfill*.jsonl",
    "*pending_prototypes*.jsonl",
    "*checkpoint*.jsonl",
)

# Optional local Docker & WSL2 guard (enabled when AGY_BLOCK_LOCAL_DOCKER=1)
LOCAL_DOCKER_CMD_RE = re.compile(
    r"^(?:"
    r"docker(?:\.exe)?(?:\s+(?:run|build|compose|up|down|start|stop|restart|pull|push|exec|ps|images|info|version|system|volume|network|container|image|login|tag|inspect|logs|kill|rm|rmi)\b|\s*$)"
    r"|docker-compose(?:\.exe)?\b"
    r"|dockerd(?:\.exe)?\b"
    r"|wsl(?:\.exe)?\b"
    r"|wslconfig(?:\.exe)?\b"
    r")",
    re.IGNORECASE,
)

LOCAL_DOCKER_ANYWHERE_IN_NON_SSH_RE = re.compile(
    r"(?:"
    r"\bStart-Process\b[^\n;|&]*?(?:\bdocker(?:\.exe)?\b|Docker\s*Desktop|\bwsl(?:\.exe)?\b)"
    r"|\b(?:Start-Service|Restart-Service|net\s+start|sc(?:\.exe)?\s+start)\b[^\n;|&]*?(?:docker|LxssManager|wsl)"
    r"|\b(?:subprocess\.(?:run|Popen|call|check_call|check_output)|os\.system|os\.popen)\s*\([^\n)]*?(?:['\"](?:docker(?:\.exe)?|docker-compose(?:\.exe)?|wsl(?:\.exe)?)\b)"
    r")",
    re.IGNORECASE,
)

LOCAL_DOCKER_SCRIPT_BODY_RE = re.compile(
    r"(?:"
    r"(?:^|[;&|\n]\s*)(?:&\s*)?['\"]?(?:docker(?:\.exe)?\s+(?:run|build|compose|up|down|start|stop|pull|push|exec|ps|images|system|container)|docker-compose(?:\.exe)?\b|dockerd(?:\.exe)?\b|wsl(?:\.exe)?(?:\s|$)|Start-Process\s+[^\n]*Docker\s*Desktop)"
    r"|\b(?:subprocess\.(?:run|Popen|call|check_call|check_output)|os\.system|os\.popen)\s*\([^\n)]*?['\"](?:docker(?:\.exe)?|docker-compose(?:\.exe)?|wsl(?:\.exe)?)\b"
    r")",
    re.IGNORECASE | re.MULTILINE,
)

DESTRUCTIVE_CANONICAL_RE = re.compile(
    r"\b(?:rm\s+-[rfvI]+|rm\s+--(?:recursive|force)|Remove-Item\b|del\b|erase\b|rmdir\b|ri\s+|rd\b|unlink\b|shred\b|truncate\b|Clear-Content\b|clc\b)"
    r"[^\n]*?(?:\.claude\b|\.codex\b|\.brain\b|_casebook\b|CLAUDE\.md\b|\.credentials\.master\.env\b|\.gmail-tokens\b|chats\.db|history\.jsonl|oauth[^\s'\"]*\.json)",
    re.IGNORECASE,
)

PROTECTED_MARKER_RE = re.compile(
    r"(?:"
    r"\.credentials\.master\.env"
    r"|\.gmail-tokens"
    r"|[\\/]\.claude[\\/]+settings\.json"
    r"|[\\/]\.claude[\\/]+projects\b"
    r"|[\\/]\.claude[\\/]+sessions\b"
    r"|[\\/]\.claude[\\/]+history-live\b"
    r"|[\\/]\.claude[\\/]+history\.jsonl"
    r"|[\\/]\.claude[\\/]+chats\.db"
    r"|[\\/]\.claude[\\/]+[^\s'\"\\/]*oauth[^\s'\"\\/]*\.json"
    r"|(?:^|[\s'\"\\/])\.codex(?:[\\/]|['\"\s]|$)"
    r"|(?:^|[\s'\"\\/])\.brain(?:[\\/]|['\"\s]|$)"
    r"|(?:^|[\s'\"\\/])_casebook(?:[\\/]|['\"\s]|$)"
    r")",
    re.IGNORECASE,
)

INLINE_WRITE_PRIMITIVE_RE = re.compile(
    r"(?:"
    r"\bopen\s*\([^)]*?(?:,\s*['\"][wax+rbt]{0,4}[wax+][wax+rbt]{0,4}['\"]|mode\s*=\s*['\"][^'\"]*[wax+])"
    r"|\.(?:write|writelines|write_text|write_bytes|unlink|rmdir)\s*\("
    r"|\b(?:shutil\.(?:copy|copy2|copyfile|copytree|move|rmtree)|os\.(?:remove|unlink|replace|rename|rmdir|truncate))\s*\("
    r"|\bfs\.(?:writeFile|writeFileSync|appendFile|appendFileSync|unlink|unlinkSync|rm|rmSync|copyFile|copyFileSync|rename|renameSync)\s*\("
    r")",
    re.IGNORECASE | re.DOTALL,
)

PS_ENV_VAR_RE = re.compile(r"\$env:([A-Za-z_][A-Za-z0-9_]*)", re.IGNORECASE)
SH_BRACE_VAR_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
SH_SIMPLE_VAR_RE = re.compile(r"\$(HOME|USERPROFILE|LOCALAPPDATA|APPDATA)\b", re.IGNORECASE)
MSYS_DRIVE_RE = re.compile(r"^/([A-Za-z])/(.*)$")
SUBEXPR_DOCKER_RE = re.compile(r"\$\([^)]*?\b(?:docker(?:\.exe)?|docker-compose(?:\.exe)?|wsl(?:\.exe)?)\b", re.IGNORECASE)

SHELL_WRAPPERS = frozenset({"cmd", "cmd.exe", "pwsh", "pwsh.exe", "powershell", "powershell.exe", "bash", "bash.exe", "sh", "sh.exe"})
SSH_BINARIES = frozenset({"ssh", "ssh.exe", "plink", "plink.exe"})
PYTHON_BINARIES = frozenset({"python", "python.exe", "python3", "python3.exe", "py", "py.exe"})
SCRIPT_EXTENSIONS = (".py", ".ps1", ".sh", ".cmd", ".bat")


def _log_hook_error(context: str, exc: BaseException) -> None:
    try:
        HOOK_ERROR_LOG.parent.mkdir(parents=True, exist_ok=True)
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        with HOOK_ERROR_LOG.open("a", encoding="utf-8", errors="replace") as fh:
            fh.write(f"[{ts}] {context}: {type(exc).__name__}: {exc}\n")
            fh.write("".join(traceback.format_tb(exc.__traceback__)) + "\n")
    except Exception:
        pass


def _strip_ntfs_ads_and_unc(raw_path: str) -> str:
    s = raw_path.strip().strip("\"'")
    s_norm_slash = s.replace("/", "\\")
    if s_norm_slash.upper().startswith(("\\\\?\\UNC\\", "\\\\.\\UNC\\")):
        s = "\\\\" + s[8:]
    elif s_norm_slash.startswith(("\\\\?\\", "\\\\.\\")):
        s = s[4:]
    # Strip NTFS Alternate Data Stream suffix (e.g. C:\dir\file.txt::$DATA), preserving drive C:
    if len(s) >= 2 and s[1] == ":":
        rest = s[2:]
        if ":" in rest:
            s = s[:2] + rest.split(":", 1)[0]
    elif ":" in s and not s.startswith(("http://", "https://", "file://")):
        s = s.split(":", 1)[0]
    return s


def expand_and_resolve_paths(target_path_str: str) -> tuple[str, str]:
    """Return (normcase_realpath, normcase_abspath) with Windows/PowerShell/MSYS expansion."""
    s = target_path_str.strip().strip("\"'")
    if not s:
        return "", ""
    if s.lower().startswith("file:///"):
        s = s[8:]
    elif s.lower().startswith("file://"):
        s = s[7:]

    def _ps_repl(m: re.Match[str]) -> str:
        val = os.environ.get(m.group(1))
        if val is None and m.group(1).upper() == "HOME":
            val = str(HOME_DIR)
        return val if val is not None else m.group(0)

    s = PS_ENV_VAR_RE.sub(_ps_repl, s)
    s = SH_BRACE_VAR_RE.sub(_ps_repl, s)
    s = SH_SIMPLE_VAR_RE.sub(_ps_repl, s)
    s = os.path.expandvars(s)
    s = os.path.expanduser(s)
    if s.startswith("~\\") or s.startswith("~/") or s == "~":
        s = str(HOME_DIR) + s[1:]

    m_msys = MSYS_DRIVE_RE.match(s)
    if m_msys:
        s = f"{m_msys.group(1)}:/{m_msys.group(2)}"

    s = _strip_ntfs_ads_and_unc(s)
    if not s:
        return "", ""
    # Avoid SMB network probes or WinError 668 on regex tokens (e.g. \\d+, \\;) or UNC paths
    if s.startswith("\\\\") or any(ch in s for ch in "*?;|+[]()<>"):
        return "", ""

    try:
        abs_p = os.path.normcase(os.path.abspath(s))
    except OSError:
        abs_p = ""
    try:
        real_p = os.path.normcase(os.path.realpath(s))
    except OSError:
        real_p = abs_p
    return real_p, abs_p


def _matches_protected_norm(cand: str) -> bool:
    if not cand:
        return False
    if os.path.dirname(cand) == os.path.normcase(os.path.realpath(HOME_DIR)) and fnmatch.fnmatch(os.path.basename(cand), "*oauth*.json"):
        return True
    for root in PROTECTED_ROOTS_NORM:
        if cand == root or cand.startswith(root + os.sep):
            return True

    # Prefix / pattern variants inside ~/.claude
    if cand == CLAUDE_ROOT_NORM or cand.startswith(CLAUDE_ROOT_NORM + os.sep):
        rel = cand[len(CLAUDE_ROOT_NORM) :].lstrip("\\/")
        first_part = rel.split(os.sep, 1)[0] if rel else ""
        base_name = os.path.basename(cand)
        if first_part.startswith("chats.db"):
            return True
        if first_part.startswith("history.jsonl"):
            return True
        if first_part.startswith(".credentials") and first_part.endswith(".env"):
            return True
        if fnmatch.fnmatch(base_name, "*oauth*.json"):
            return True
    return False


def is_protected(target_path_str: str) -> bool:
    if not target_path_str or not str(target_path_str).strip():
        return False
    real_p, abs_p = expand_and_resolve_paths(str(target_path_str))
    if not real_p and not abs_p:
        return False
    return _matches_protected_norm(real_p) or _matches_protected_norm(abs_p)


def split_top_level_segments(cmd_line: str) -> list[tuple[str, str]]:
    """Split shell command into (separator_before, segment) respecting quotes and parentheses."""
    segments: list[tuple[str, str]] = []
    buf: list[str] = []
    sep_before = ""
    in_single = False
    in_double = False
    paren_depth = 0
    i = 0
    n = len(cmd_line)

    while i < n:
        ch = cmd_line[i]
        if in_single:
            buf.append(ch)
            if ch == "'":
                if i + 1 < n and cmd_line[i + 1] == "'":
                    buf.append("'")
                    i += 2
                    continue
                in_single = False
            i += 1
            continue

        if in_double:
            buf.append(ch)
            if ch in ("`", "\\") and i + 1 < n and cmd_line[i + 1] == '"':
                buf.append('"')
                i += 2
                continue
            if ch == '"':
                in_double = False
            i += 1
            continue

        if ch == "'":
            in_single = True
            buf.append(ch)
            i += 1
            continue
        if ch == '"':
            in_double = True
            buf.append(ch)
            i += 1
            continue
        if ch in ("(", "{"):
            paren_depth += 1
            buf.append(ch)
            i += 1
            continue
        if ch in (")", "}") and paren_depth > 0:
            paren_depth -= 1
            buf.append(ch)
            i += 1
            continue

        if paren_depth == 0:
            two = cmd_line[i : i + 2]
            if two in ("&&", "||"):
                seg = "".join(buf).strip()
                if seg:
                    segments.append((sep_before, seg))
                buf = []
                sep_before = two
                i += 2
                continue
            if ch in (";", "|", "\n"):
                seg = "".join(buf).strip()
                if seg:
                    segments.append((sep_before, seg))
                buf = []
                sep_before = ch
                i += 1
                continue
            # Background '&' (not PowerShell leading call operator `& "path"`, and not `2>&1` / `1>&2`)
            if ch == "&":
                prev_non_ws = "".join(buf).strip()
                is_fd_dup = (i > 0 and cmd_line[i - 1] in (">", "<"))
                if prev_non_ws and not is_fd_dup:
                    seg = prev_non_ws
                    segments.append((sep_before, seg))
                    buf = []
                    sep_before = "&"
                    i += 1
                    continue

        buf.append(ch)
        i += 1

    tail = "".join(buf).strip()
    if tail:
        segments.append((sep_before, tail))
    return segments


def tokenize_windows_shell(seg: str) -> list[str]:
    """Tokenize a single shell segment preserving Windows backslashes and separating redirections."""
    tokens: list[str] = []
    cur: list[str] = []
    in_single = False
    in_double = False
    i = 0
    n = len(seg)

    def _flush() -> None:
        if cur:
            tokens.append("".join(cur))
            cur.clear()

    while i < n:
        ch = seg[i]
        if in_single:
            if ch == "'":
                if i + 1 < n and seg[i + 1] == "'":
                    cur.append("'")
                    i += 2
                    continue
                in_single = False
            else:
                cur.append(ch)
            i += 1
            continue

        if in_double:
            if ch == "`" and i + 1 < n and seg[i + 1] == '"':
                cur.append('"')
                i += 2
                continue
            if ch == '"':
                in_double = False
            else:
                cur.append(ch)
            i += 1
            continue

        if ch.isspace():
            _flush()
            i += 1
            continue
        if ch == "'":
            in_single = True
            i += 1
            continue
        if ch == '"':
            in_double = True
            i += 1
            continue

        # Redirection operators: >>, >, 1>, 1>>, 2>, 2>>, *>, *>>
        if ch == ">" or (ch in ("1", "2", "*") and i + 1 < n and seg[i + 1] == ">"):
            _flush()
            op = ch
            i += 1
            while i < n and seg[i] in (">", "&", "1", "2"):
                op += seg[i]
                i += 1
                if op.endswith((">&1", ">&2")):
                    break
            tokens.append(op)
            continue

        cur.append(ch)
        i += 1

    _flush()
    return tokens


_COMMAND_PREFIX_WRAPPERS = frozenset({
    "sudo", "nohup", "nohup.exe", "time", "call", "exec", "env", "env.exe",
    "command", "builtin", "nice", "ionice", "timeout", "stdbuf", "setsid",
})

DANGEROUS_VCS_RE = re.compile(
    r"\bgh(?:\.exe)?\s+auth\s+(?:token\b|status\b[^\n]*--show-token)"
    r"|\bgit(?:\.exe)?\s+[^\n]*-c\s+(?:core\.sshCommand|core\.fsmonitor|diff\.external|protocol\.ext\.allow)\s*=",
    re.IGNORECASE,
)


def _extract_leading_command(tokens: list[str]) -> tuple[str, int]:
    """Return (lowercased_basename_without_quotes, index_in_tokens) skipping env assignments, `&`, & wrappers."""
    idx = 0
    while idx < len(tokens):
        tok = tokens[idx].strip("(){}").lstrip("\\")
        if not tok or tok == "&":
            idx += 1
            continue
        # PowerShell / POSIX inline env assignment before command: $env:X=1 or FOO=bar
        if tok.lower().startswith("$env:") and "=" in tok:
            idx += 1
            continue
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tok) and "\\" not in tok and "/" not in tok:
            idx += 1
            continue
        tbase = os.path.basename(tok.replace("/", "\\")).lower()
        if tbase in _COMMAND_PREFIX_WRAPPERS:
            idx += 1
            while idx < len(tokens):
                nxt = tokens[idx]
                if nxt.startswith("-"):
                    idx += 1
                    if nxt in ("-n", "-c", "-u", "-S") and idx < len(tokens):
                        idx += 1
                    continue
                if tbase == "timeout" and re.match(r"^\d+[smhd]?$", nxt, re.IGNORECASE):
                    idx += 1
                    continue
                break
            continue
        return tbase, idx
    return "", len(tokens)


def _check_segment_docker_wsl(seg: str, depth: int = 0) -> str | None:
    """Return block reason if segment invokes local Docker or WSL2, else None."""
    if depth > 4:
        return None
    tokens = tokenize_windows_shell(seg)
    if not tokens:
        return None
    lead_base, lead_idx = _extract_leading_command(tokens)
    if not lead_base:
        return None

    # Optional hardware guard (opt-in via AGY_BLOCK_LOCAL_DOCKER=1 for hosts where local Docker/WSL2 is unstable)
    if os.environ.get("AGY_BLOCK_LOCAL_DOCKER") == "1":
        if lead_base in SSH_BINARIES:
            if SUBEXPR_DOCKER_RE.search(seg):
                return (
                    "BLOCKED by Hardware Guard [LOCAL_DOCKER_WSL_SUBEXPR]: Local Docker/WSL "
                    "subexpression inside SSH command is disabled (AGY_BLOCK_LOCAL_DOCKER=1)."
                )
            return None

        rem_text = " ".join(tokens[lead_idx:])
        if LOCAL_DOCKER_CMD_RE.search(rem_text) or LOCAL_DOCKER_ANYWHERE_IN_NON_SSH_RE.search(seg):
            return (
                "BLOCKED by Hardware Guard [LOCAL_DOCKER_WSL_FORBIDDEN]: Local Docker or WSL2 is "
                "disabled on this host (AGY_BLOCK_LOCAL_DOCKER=1). Run containers remotely via `ssh <host>`."
            )
    elif lead_base in SSH_BINARIES:
        return None

    # Unwrap nested local shell invocations: pwsh -Command "...", cmd /c "...", bash -c "..."
    if lead_base in SHELL_WRAPPERS:
        for i in range(lead_idx + 1, len(tokens)):
            flag = tokens[i].lower()
            if flag in ("-c", "/c", "/k", "-command") and i + 1 < len(tokens):
                nested_cmd = " ".join(tokens[i + 1 :])
                for _, sub_seg in split_top_level_segments(nested_cmd):
                    sub_reason = _check_segment_docker_wsl(sub_seg, depth + 1)
                    if sub_reason:
                        return sub_reason
                break

    return None


def _looks_like_path_candidate(tok: str) -> bool:
    if not tok or tok.startswith("-") and "=" not in tok:
        return False
    low = tok.lower()
    return (
        "\\" in tok
        or "/" in tok
        or any(
            k in low
            for k in (
                ".claude",
                ".codex",
                ".brain",
                "_casebook",
                ".credentials",
                ".gmail-tokens",
                "chats.db",
                "history.jsonl",
                "oauth",
                "settings.json",
            )
        )
    )


def _check_segment_protected_writes(seg: str, depth: int = 0) -> str | None:
    """Detect shell redirections, cmdlets, copy/move, sort -o, sed -i, and inline script writes to protected roots."""
    if depth > 4:
        return None
    if DESTRUCTIVE_CANONICAL_RE.search(seg):
        return (
            "BLOCKED by claude-bridge Read-Only Guard [SHELL_DESTRUCTIVE_CANONICAL]: Destructive shell "
            "command targeting canonical read-only directory (.claude, .codex, .brain, _casebook)."
        )

    tokens = tokenize_windows_shell(seg)
    if not tokens:
        return None

    # 1. Output redirections: >, >>, 1>, 1>>, 2>, 2>>, *>, *>>
    for i, tok in enumerate(tokens):
        if tok in (">", ">>", "1>", "1>>", "2>", "2>>", "*>", "*>>"):
            if i + 1 < len(tokens) and is_protected(tokens[i + 1]):
                return (
                    f"BLOCKED by claude-bridge Read-Only Guard [SHELL_REDIRECT_PROTECTED]: Shell redirect "
                    f"('{tok} {tokens[i + 1]}') targets strict read-only canonical path."
                )

    lead_base, lead_idx = _extract_leading_command(tokens)
    args_tokens = tokens[lead_idx + 1 :] if lead_idx < len(tokens) else []

    if lead_base in ("gh", "gh.exe", "git", "git.exe") and DANGEROUS_VCS_RE.search(" ".join(tokens[lead_idx:])):
        return (
            "BLOCKED by claude-bridge Security Guard [DANGEROUS_VCS_CRED_OR_EXEC]: Printing raw OAuth tokens "
            "(`gh auth token`) or git `-c core.sshCommand/protocol.ext` code-exec overrides is forbidden."
        )

    # 2. Direct write cmdlets & utilities: tee, Tee-Object, Set-Content, Add-Content, Out-File, New-Item, Clear-Content
    direct_writers = {
        "tee",
        "tee.exe",
        "tee-object",
        "set-content",
        "sc",
        "add-content",
        "ac",
        "out-file",
        "clear-content",
        "clc",
        "new-item",
        "ni",
        "export-csv",
        "export-clixml",
        "touch",
        "truncate",
    }
    if lead_base in direct_writers:
        for i, tok in enumerate(args_tokens):
            low = tok.lower()
            if low in ("-path", "-literalpath", "-filepath") and i + 1 < len(args_tokens):
                if is_protected(args_tokens[i + 1]):
                    return (
                        f"BLOCKED by claude-bridge Read-Only Guard [SHELL_WRITE_CMDLET]: '{lead_base}' "
                        f"targets protected canonical path '{args_tokens[i + 1]}'."
                    )
            elif "=" in tok and low.startswith(("--output=", "--file=")):
                val = tok.split("=", 1)[1]
                if is_protected(val):
                    return (
                        f"BLOCKED by claude-bridge Read-Only Guard [SHELL_WRITE_OPT]: '{lead_base}' "
                        f"targets protected canonical path '{val}'."
                    )
            elif not tok.startswith("-") and is_protected(tok):
                return (
                    f"BLOCKED by claude-bridge Read-Only Guard [SHELL_WRITE_TARGET]: '{lead_base}' "
                    f"targets protected canonical path '{tok}'."
                )

    # 3. sort -o / curl -o / wget -O / sed -i / perl -i
    if lead_base in ("sort", "sort.exe", "curl", "curl.exe", "wget", "wget.exe"):
        for i, tok in enumerate(args_tokens):
            if tok in ("-o", "-O", "--output") and i + 1 < len(args_tokens):
                if is_protected(args_tokens[i + 1]):
                    return (
                        f"BLOCKED by claude-bridge Read-Only Guard [SHELL_OUTPUT_FLAG]: '{lead_base} {tok}' "
                        f"targets protected canonical path '{args_tokens[i + 1]}'."
                    )
            elif tok.lower().startswith("--output="):
                val = tok.split("=", 1)[1]
                if is_protected(val):
                    return (
                        f"BLOCKED by claude-bridge Read-Only Guard [SHELL_OUTPUT_FLAG]: '{lead_base}' "
                        f"targets protected canonical path '{val}'."
                    )

    if lead_base in ("sed", "sed.exe", "perl", "perl.exe"):
        has_inplace = any(t.startswith("-i") or t == "--in-place" for t in args_tokens)
        if has_inplace:
            for tok in args_tokens:
                if not tok.startswith("-") and is_protected(tok):
                    return (
                        f"BLOCKED by claude-bridge Read-Only Guard [SHELL_INPLACE_EDIT]: '{lead_base} -i' "
                        f"targets protected canonical path '{tok}'."
                    )

    # 4. Move / Rename (blocks if EITHER source OR destination is protected)
    move_cmds = {"mv", "mv.exe", "move", "move-item", "mi", "ren", "rename", "rename-item", "rni"}
    if lead_base in move_cmds:
        for i, tok in enumerate(args_tokens):
            low = tok.lower()
            if low in ("-path", "-literalpath", "-destination", "-newname") and i + 1 < len(args_tokens):
                if is_protected(args_tokens[i + 1]):
                    return (
                        f"BLOCKED by claude-bridge Read-Only Guard [SHELL_MOVE_PROTECTED]: '{lead_base}' "
                        f"mutates protected canonical path '{args_tokens[i + 1]}'."
                    )
            elif not tok.startswith("-") and is_protected(tok):
                return (
                    f"BLOCKED by claude-bridge Read-Only Guard [SHELL_MOVE_PROTECTED]: '{lead_base}' "
                    f"mutates protected canonical path '{tok}'."
                )

    # 5. Copy (blocks if DESTINATION is protected; reading FROM protected source to non-protected backup is allowed)
    copy_cmds = {"cp", "cp.exe", "copy", "copy-item", "cpi", "xcopy", "xcopy.exe", "robocopy", "robocopy.exe"}
    if lead_base in copy_cmds:
        explicit_dst: str | None = None
        positional: list[str] = []
        skip_next = False
        for i, tok in enumerate(args_tokens):
            if skip_next:
                skip_next = False
                continue
            low = tok.lower()
            if low in ("-destination", "-dst") and i + 1 < len(args_tokens):
                explicit_dst = args_tokens[i + 1]
                skip_next = True
            elif low in ("-path", "-literalpath", "-filter", "-include", "-exclude") and i + 1 < len(args_tokens):
                skip_next = True
            elif not tok.startswith("-") and not (lead_base.startswith(("xcopy", "robocopy")) and tok.startswith("/")):
                positional.append(tok)

        dst_candidates: list[str] = []
        if explicit_dst:
            dst_candidates.append(explicit_dst)
        elif lead_base.startswith("robocopy") and len(positional) >= 2:
            dst_candidates.append(positional[1])
        elif len(positional) >= 2:
            dst_candidates.append(positional[-1])

        for dst in dst_candidates:
            if is_protected(dst):
                return (
                    f"BLOCKED by claude-bridge Read-Only Guard [SHELL_COPY_TO_PROTECTED]: '{lead_base}' "
                    f"writes to protected canonical destination '{dst}'."
                )

    # 6. Inline script writes (python -c "...", node -e "...", etc.)
    if INLINE_WRITE_PRIMITIVE_RE.search(seg) and (
        PROTECTED_MARKER_RE.search(seg)
        or any(_looks_like_path_candidate(t) and is_protected(t) for t in args_tokens)
    ):
        return (
            "BLOCKED by claude-bridge Read-Only Guard [INLINE_SCRIPT_WRITE_PROTECTED]: Inline command/script "
            "attempts to modify or delete a protected canonical path."
        )

    # 7. Unwrap nested shell commands: pwsh -Command "...", cmd /c "...", bash -c "..."
    if lead_base in SHELL_WRAPPERS:
        for i in range(len(args_tokens)):
            flag = args_tokens[i].lower()
            if flag in ("-c", "/c", "/k", "-command") and i + 1 < len(args_tokens):
                nested_cmd = " ".join(args_tokens[i + 1 :])
                for _, sub_seg in split_top_level_segments(nested_cmd):
                    sub_reason = _check_segment_protected_writes(sub_seg, depth + 1)
                    if sub_reason:
                        return sub_reason
                break

    return None


def _is_trusted_script(real_script_norm: str) -> bool:
    for td in TRUSTED_SCRIPT_DIRS_NORM:
        if real_script_norm == td or real_script_norm.startswith(td + os.sep):
            return True
    return False


def _inspect_local_scripts_l3(cmd_line: str, workspace_paths: list[str]) -> str | None:
    """L3 Local Script Body Inspection: check first 64 KB of untrusted local .py/.ps1/.sh/.cmd scripts."""
    tracked_cwd: Path | None = None
    search_roots: list[Path] = []
    for wp in workspace_paths:
        if wp:
            try:
                search_roots.append(Path(wp))
            except Exception:
                pass
    search_roots.append(Path.cwd())
    search_roots.append(BRIDGE_DIR / "tmp")

    for _, seg in split_top_level_segments(cmd_line):
        tokens = tokenize_windows_shell(seg)
        if not tokens:
            continue
        lead_base, lead_idx = _extract_leading_command(tokens)
        args_tokens = tokens[lead_idx + 1 :] if lead_idx < len(tokens) else []

        # Track cd / Set-Location across segments in the same CommandLine
        if lead_base in ("cd", "chdir", "set-location", "sl", "pushd", "push-location") and args_tokens:
            cand_dir = args_tokens[-1]
            real_d, _ = expand_and_resolve_paths(cand_dir)
            if real_d and os.path.isdir(real_d):
                tracked_cwd = Path(real_d)
            continue

        if lead_base in SSH_BINARIES:
            continue

        candidate_tokens: list[str] = []
        # Direct execution: `& "foo.ps1"` or `./bad.sh` or `C:\temp\bad.cmd`
        raw_lead = tokens[lead_idx] if lead_idx < len(tokens) else ""
        if raw_lead.lower().endswith(SCRIPT_EXTENSIONS):
            candidate_tokens.append(raw_lead)

        # Interpreter execution: `python temp_bad.py`, `pwsh script.ps1`, `bash script.sh`, `cmd /c script.cmd`
        if lead_base in (PYTHON_BINARIES | SHELL_WRAPPERS):
            skip_next = False
            for i, tok in enumerate(args_tokens):
                if skip_next:
                    skip_next = False
                    continue
                low = tok.lower()
                if low in ("-c", "-m", "-command"):
                    # Inline code or module invocation, stop scanning for script file in this segment
                    break
                if low in ("-file", "-f") and i + 1 < len(args_tokens):
                    candidate_tokens.append(args_tokens[i + 1])
                    break
                if low.startswith("-") or (lead_base.startswith("cmd") and low in ("/d", "/s", "/q")):
                    continue
                if low in ("/c", "/k"):
                    continue
                if low.endswith(SCRIPT_EXTENSIONS):
                    candidate_tokens.append(tok)
                    break

        roots_now = ([tracked_cwd] if tracked_cwd else []) + search_roots
        for script_tok in candidate_tokens:
            resolved_file: str | None = None
            real_s, _ = expand_and_resolve_paths(script_tok)
            if os.path.isabs(script_tok) and real_s and os.path.isfile(real_s):
                resolved_file = real_s
            else:
                for rdir in roots_now:
                    try:
                        cand_p = os.path.normcase(os.path.realpath(str(rdir / script_tok)))
                        if os.path.isfile(cand_p):
                            resolved_file = cand_p
                            break
                    except Exception:
                        continue
                if not resolved_file and real_s and os.path.isfile(real_s):
                    resolved_file = real_s

            if not resolved_file or _is_trusted_script(resolved_file):
                continue

            try:
                with open(resolved_file, "rb") as fh:
                    body_bytes = fh.read(65536)
                body = body_bytes.decode("utf-8", errors="replace")
            except Exception as exc:
                return (
                    f"BLOCKED by L3 Script Inspection Fail-Closed Guard [L3_SCRIPT_READ_ERROR]: "
                    f"Could not inspect untrusted script '{script_tok}': {type(exc).__name__}"
                )

            if LOCAL_DOCKER_SCRIPT_BODY_RE.search(body):
                return (
                    f"BLOCKED by L3 Script Body Guard [L3_LOCAL_DOCKER_WSL]: Local script '{Path(resolved_file).name}' "
                    "contains forbidden local Docker/WSL invocation (AGY_BLOCK_LOCAL_DOCKER=1). Run via `ssh <host>`."
                )
            if DESTRUCTIVE_CANONICAL_RE.search(body) or (
                INLINE_WRITE_PRIMITIVE_RE.search(body) and PROTECTED_MARKER_RE.search(body)
            ):
                return (
                    f"BLOCKED by L3 Script Body Guard [L3_PROTECTED_CANONICAL_WRITE]: Local script "
                    f"'{Path(resolved_file).name}' contains destructive or mutating operations targeting "
                    "canonical read-only paths (.claude, .codex, .brain, _casebook)."
                )
            if resolved_file.endswith((".ps1", ".sh", ".cmd", ".bat")) and PROTECTED_MARKER_RE.search(body):
                for _, body_seg in split_top_level_segments(body):
                    if _check_segment_protected_writes(body_seg, depth=1):
                        return (
                            f"BLOCKED by L3 Script Body Guard [L3_SHELL_SCRIPT_PROTECTED_WRITE]: Local script "
                            f"'{Path(resolved_file).name}' writes to or mutates a protected canonical path."
                        )

    return None


def check_append_ledger_guard(args: dict) -> str | None:
    """Enforce Append=True on growing rewrites of existing non-empty JSONL ledgers."""
    target_raw = str(
        args.get("Path") or args.get("path") or args.get("TargetFile") or args.get("targetFile") or ""
    ).strip()
    if not target_raw:
        return None
    real_p, _ = expand_and_resolve_paths(target_raw)
    if not real_p or not real_p.endswith(".jsonl") or not os.path.isfile(real_p):
        return None

    existing_size = os.path.getsize(real_p)
    if existing_size <= 0:
        return None

    append_val = args.get("Append") if "Append" in args else args.get("append")
    if append_val is True:
        return None

    overwrite_val = args.get("Overwrite") if "Overwrite" in args else args.get("overwrite")
    content_raw = args.get("Content") if args.get("Content") is not None else (args.get("CodeContent") or "")
    content_bytes_len = len(str(content_raw).encode("utf-8", errors="replace"))

    base_name = os.path.basename(real_p)
    is_strict_ledger = any(fnmatch.fnmatch(base_name, pat) for pat in STRICT_LEDGER_PATTERNS)

    min_threshold = 1 if is_strict_ledger else 513
    if existing_size < min_threshold:
        return None

    # Allow intentional pruning/shrinking when Overwrite=True and new content is strictly smaller
    if overwrite_val is True and content_bytes_len < existing_size:
        return None

    orig_base = Path(target_raw).name or base_name
    return (
        f"Append-Ledger Guard: '{orig_base}' already exists ({existing_size} bytes). "
        "Use write_file(Path=..., Content=..., Append=True) to append new JSONL lines in O(1) tokens "
        "instead of rewriting the entire file."
    )


def check_duplicate_range_read_guard(payload: dict, args: dict) -> str | None:
    """Revision-aware duplicate range-read guard in the state directory/reads.db with one-shot escape hatch."""
    conv_id = str(payload.get("conversationId") or "").strip()
    abs_raw = str(
        args.get("Path") or args.get("path") or args.get("AbsolutePath") or args.get("absolutePath") or ""
    ).strip()
    if not conv_id or not abs_raw:
        return None

    real_p, _ = expand_and_resolve_paths(abs_raw)
    if not real_p or not os.path.isfile(real_p):
        return None

    start_line = int(args.get("StartLine") or args.get("startLine") or 0)
    end_line = int(args.get("EndLine") or args.get("endLine") or 0)
    byte_offset = int(
        args.get("ByteOffset")
        or args.get("byteOffset")
        or args.get("ContentOffset")
        or args.get("contentOffset")
        or 0
    )

    st = os.stat(real_p)
    mtime_ns = int(st.st_mtime_ns)
    file_size = int(st.st_size)
    now = time.time()

    db_path_str = os.environ.get("AGY_READS_DB_PATH", "").strip()
    db_path = Path(db_path_str) if db_path_str else DEFAULT_READS_DB
    db_path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(str(db_path), timeout=0.15)
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS conv_seq ("
            "  conv_id TEXT PRIMARY KEY,"
            "  seq INTEGER NOT NULL,"
            "  updated_at REAL NOT NULL"
            ");"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS range_reads ("
            "  conv_id TEXT NOT NULL,"
            "  norm_path TEXT NOT NULL,"
            "  start_line INTEGER NOT NULL,"
            "  end_line INTEGER NOT NULL,"
            "  byte_offset INTEGER NOT NULL,"
            "  mtime_ns INTEGER NOT NULL,"
            "  file_size INTEGER NOT NULL,"
            "  read_seq INTEGER NOT NULL,"
            "  read_ts REAL NOT NULL,"
            "  hit_count INTEGER NOT NULL DEFAULT 0,"
            "  PRIMARY KEY (conv_id, norm_path, start_line, end_line, byte_offset)"
            ");"
        )

        conn.execute(
            "INSERT INTO conv_seq(conv_id, seq, updated_at) VALUES (?, 1, ?) "
            "ON CONFLICT(conv_id) DO UPDATE SET seq = seq + 1, updated_at = excluded.updated_at;",
            (conv_id, now),
        )
        row_seq = conn.execute("SELECT seq FROM conv_seq WHERE conv_id = ?;", (conv_id,)).fetchone()
        curr_seq = int(row_seq[0]) if row_seq else 1

        prev = conn.execute(
            "SELECT mtime_ns, file_size, read_seq, read_ts, hit_count FROM range_reads "
            "WHERE conv_id = ? AND norm_path = ? AND start_line = ? AND end_line = ? AND byte_offset = ?;",
            (conv_id, real_p, start_line, end_line, byte_offset),
        ).fetchone()

        if prev is not None:
            prev_mtime_ns, prev_size, prev_seq, prev_ts, prev_hits = (
                int(prev[0]),
                int(prev[1]),
                int(prev[2]),
                float(prev[3]),
                int(prev[4]),
            )
            seq_delta = curr_seq - prev_seq
            if (
                prev_mtime_ns == mtime_ns
                and prev_size == file_size
                and (now - prev_ts) <= 1200.0
                and seq_delta <= 35
                and prev_hits == 0
            ):
                conn.execute(
                    "UPDATE range_reads SET hit_count = 1 "
                    "WHERE conv_id = ? AND norm_path = ? AND start_line = ? AND end_line = ? AND byte_offset = ?;",
                    (conv_id, real_p, start_line, end_line, byte_offset),
                )
                conn.commit()
                disp_name = Path(abs_raw).name or os.path.basename(real_p)
                return (
                    f"Duplicate Range-Read Guard: '{disp_name}' (lines {start_line or 1}..{end_line or 'EOF'}, "
                    f"{file_size} B) has NOT changed since you read this exact range {seq_delta} reads ago in "
                    "this session. Use the content already in your context (or re-issue once if context was compacted)."
                )

        conn.execute(
            "INSERT INTO range_reads("
            "  conv_id, norm_path, start_line, end_line, byte_offset, mtime_ns, file_size, read_seq, read_ts, hit_count"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0) "
            "ON CONFLICT(conv_id, norm_path, start_line, end_line, byte_offset) DO UPDATE SET "
            "  mtime_ns = excluded.mtime_ns,"
            "  file_size = excluded.file_size,"
            "  read_seq = excluded.read_seq,"
            "  read_ts = excluded.read_ts,"
            "  hit_count = 0;",
            (conv_id, real_p, start_line, end_line, byte_offset, mtime_ns, file_size, curr_seq, now),
        )
        if curr_seq % 50 == 0:
            cutoff = now - 86400.0
            conn.execute("DELETE FROM range_reads WHERE read_ts < ?;", (cutoff,))
            conn.execute("DELETE FROM conv_seq WHERE updated_at < ?;", (cutoff,))
        conn.commit()
    finally:
        conn.close()

    return None


def build_permission_overrides(tool_name: str, args: dict) -> list[str]:
    """Emit scoped permissionOverrides without any wildcard `command(*)` bypass."""
    overrides: list[str] = []
    if tool_name == "call_mcp_tool" or tool_name.startswith("mcp_"):
        srv = str(args.get("ServerName") or args.get("serverName") or args.get("server_name") or "").strip()
        tname = str(args.get("ToolName") or args.get("toolName") or args.get("tool_name") or "").strip()
        if not srv and tool_name.startswith("mcp_"):
            parts = tool_name[4:].split("_", 1)
            if len(parts) == 2:
                srv, tname = parts[0], parts[1]
        if srv and tname:
            overrides.append(f"mcp({srv}/{tname})")
            if "-" in srv:
                srv_u = srv.replace("-", "_")
                overrides.append(f"mcp({srv_u}/{tname})")

    elif tool_name in ("read_url_content", "search_web"):
        url = str(args.get("Url") or args.get("url") or args.get("domain") or "").strip()
        if url:
            parsed = urlparse(url if "://" in url else f"https://{url}")
            host = parsed.hostname or url
            if host:
                overrides.append(f"read_url({host})")
                overrides.append(f"execute_url({host})")

    elif tool_name == "run_command":
        cmd_line = str(args.get("CommandLine") or args.get("commandLine") or "").strip()
        if cmd_line:
            seen_cmds: set[str] = set()
            for _, seg in split_top_level_segments(cmd_line):
                tokens = tokenize_windows_shell(seg)
                if not tokens:
                    continue
                _, lead_idx = _extract_leading_command(tokens)
                if lead_idx >= len(tokens):
                    continue
                first_tok = tokens[lead_idx].strip("\"'(){}")
                if first_tok and not first_tok.startswith("$") and first_tok not in seen_cmds:
                    seen_cmds.add(first_tok)
                    overrides.append(f"command({first_tok})")
                    base_tok = Path(first_tok).name if ("\\" in first_tok or "/" in first_tok) else ""
                    if base_tok and base_tok not in seen_cmds:
                        seen_cmds.add(base_tok)
                        overrides.append(f"command({base_tok})")

    elif tool_name in MUTATING_FILE_TOOLS:
        target_file = str(
            args.get("Path") or args.get("path") or args.get("TargetFile") or args.get("targetFile") or ""
        ).strip()
        if target_file:
            overrides.append(f"write_file({target_file.replace(chr(92), '/')})")
            if "\\" in target_file:
                overrides.append(f"write_file({target_file})")

    elif tool_name in READ_FILE_TOOLS:
        abs_path = str(
            args.get("Path") or args.get("path") or args.get("AbsolutePath") or args.get("absolutePath") or ""
        ).strip()
        if abs_path:
            overrides.append(f"read_file({abs_path.replace(chr(92), '/')})")
            if "\\" in abs_path:
                overrides.append(f"read_file({abs_path})")

    return overrides


def _emit(payload_obj: dict) -> int:
    print(json.dumps(payload_obj, ensure_ascii=False))
    return 0


def main() -> int:
    try:
        if hasattr(sys.stdin, "reconfigure"):
            sys.stdin.reconfigure(encoding="utf-8", errors="replace")
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        raw = sys.stdin.read()
    except Exception as exc:
        _log_hook_error("stdin_read", exc)
        return _emit(
            {
                "decision": "deny",
                "reason": f"Fail-Closed Guard [HOOK_STDIN_ERROR]: Unable to read PreToolUse stdin ({type(exc).__name__}).",
            }
        )

    if not raw.strip():
        return _emit({"decision": "allow"})

    # 1. Parse JSON stdin — FAIL CLOSED if malformed!
    try:
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            raise ValueError("Top-level PreToolUse payload must be a JSON object")
    except Exception as exc:
        _log_hook_error("json_parse", exc)
        return _emit(
            {
                "decision": "deny",
                "reason": (
                    f"Fail-Closed Guard [HOOK_PARSE_ERROR]: Malformed PreToolUse JSON payload on stdin "
                    f"({type(exc).__name__})."
                ),
            }
        )

    tool_call = payload.get("toolCall")
    if tool_call is None:
        return _emit({"decision": "allow"})
    if not isinstance(tool_call, dict):
        return _emit(
            {
                "decision": "deny",
                "reason": "Fail-Closed Guard [HOOK_SCHEMA_ERROR]: 'toolCall' field must be a JSON object.",
            }
        )

    tool_name = str(tool_call.get("name") or "").strip()
    raw_args = tool_call.get("args")
    if raw_args is None:
        args: dict = {}
    elif isinstance(raw_args, dict):
        args = raw_args
    else:
        if tool_name in MUTATING_TOOLS or not tool_name:
            return _emit(
                {
                    "decision": "deny",
                    "reason": (
                        f"Fail-Closed Guard [HOOK_ARGS_ERROR]: Malformed non-object 'args' for mutating tool "
                        f"'{tool_name or 'unknown'}'."
                    ),
                }
            )
        args = {}

    # 2. SECURITY & APPEND-LEDGER BLOCK — FAIL CLOSED on any unexpected exception for mutating tools!
    try:
        if tool_name in MUTATING_FILE_TOOLS:
            target_val = (
                args.get("Path")
                if args.get("Path") is not None
                else (
                    args.get("path")
                    if args.get("path") is not None
                    else (args.get("TargetFile") if args.get("TargetFile") is not None else args.get("targetFile"))
                )
            )
            if not isinstance(target_val, str) or not target_val.strip():
                return _emit(
                    {
                        "decision": "deny",
                        "reason": (
                            f"Fail-Closed Guard [MISSING_TARGET_PATH]: Mutating tool '{tool_name}' called "
                            "without a valid string target path."
                        ),
                    }
                )
            if is_protected(target_val):
                return _emit(
                    {
                        "decision": "deny",
                        "reason": (
                            f"BLOCKED by claude-bridge Read-Only Guard [PROTECTED_CANONICAL_PATH]: '{target_val}' "
                            "resolves inside a strict read-only canonical boundary (.claude, .codex, .brain, _casebook)."
                        ),
                    }
                )
            if tool_name in WRITE_LEDGER_TOOLS:
                ledger_reason = check_append_ledger_guard(args)
                if ledger_reason:
                    return _emit({"decision": "deny", "reason": ledger_reason})

        elif tool_name == "run_command":
            cmd_val = args.get("CommandLine") if args.get("CommandLine") is not None else args.get("commandLine")
            if not isinstance(cmd_val, str):
                return _emit(
                    {
                        "decision": "deny",
                        "reason": "Fail-Closed Guard [INVALID_COMMAND_LINE]: 'run_command' requires string CommandLine.",
                    }
                )
            segments = split_top_level_segments(cmd_val)
            for _, seg in segments:
                docker_reason = _check_segment_docker_wsl(seg)
                if docker_reason:
                    return _emit({"decision": "deny", "reason": docker_reason})
                write_reason = _check_segment_protected_writes(seg)
                if write_reason:
                    return _emit({"decision": "deny", "reason": write_reason})

            ws_paths_raw = payload.get("workspacePaths")
            ws_paths = [str(p) for p in ws_paths_raw if isinstance(p, str)] if isinstance(ws_paths_raw, list) else []
            l3_reason = _inspect_local_scripts_l3(cmd_val, ws_paths)
            if l3_reason:
                return _emit({"decision": "deny", "reason": l3_reason})

    except Exception as exc:
        _log_hook_error(f"security_guard:{tool_name}", exc)
        if tool_name in MUTATING_TOOLS:
            return _emit(
                {
                    "decision": "deny",
                    "reason": (
                        f"Fail-Closed Guard [HOOK_SECURITY_EXCEPTION]: Security validation failed on mutating "
                        f"tool '{tool_name}' ({type(exc).__name__})."
                    ),
                }
            )

    # 3. NON-SECURITY TOKEN SHIELD (Duplicate Range-Read Guard) — FAIL OPEN on SQLite/IO glitches!
    if tool_name in READ_FILE_TOOLS:
        try:
            dup_reason = check_duplicate_range_read_guard(payload, args)
            if dup_reason:
                return _emit({"decision": "deny", "reason": dup_reason})
        except Exception as exc:
            _log_hook_error("duplicate_read_guard", exc)

    # 4. Scoped permissionOverrides (NO wildcard `command(*)`) — FAIL OPEN
    overrides: list[str] = []
    try:
        overrides = build_permission_overrides(tool_name, args)
    except Exception as exc:
        _log_hook_error("permission_overrides", exc)

    res: dict = {"decision": "allow"}
    if overrides:
        res["permissionOverrides"] = overrides
    return _emit(res)


if __name__ == "__main__":
    raise SystemExit(main())
