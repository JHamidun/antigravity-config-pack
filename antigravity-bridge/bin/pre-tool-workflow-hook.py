#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pre-tool-workflow-hook.py — PreToolUse workflow-mode hook (Wave 3, 2026-11-11): /boost, /teamwork, /goal, /plan.

Runs as the 2nd PreToolUse handler, right after `readonly-guard-hook.py` (security is fail-closed THERE). This hook is
FAIL-OPEN: any internal error -> `{"decision": "allow"}` + one line in `tmp/hook_errors.log`. hooks.json matcher:
`invoke_subagent|manage_subagents|schedule|run_command|write_file|edit_file|write_to_file|replace_file_content|
multi_replace_file_content`. Answers: `{"decision": "allow"}`, `{"decision": "allow", "overwrite": {...}}` (shallow
top-level merge into `toolCall.args`; Antigravity tells the agent which keys were rewritten) or
`{"decision": "deny", "reason": "..."}`.

A. /boost & /teamwork credit shield (`invoke_subagent`, single call AND the batch form `Subagents: [{...}, ...]` —
   the batch form carried 151 of the 215 `TypeName="self"` spawns in the logs):
   * CLI-subscription wrappers (`CLI_WRAPPER_SUBAGENTS`) run their shell on `Model="flash_lite"`: the heavy model
     (claude-fable-5-2 / claude-opus-5-5 / gpt-6-astra, `-e max`) runs in the $0 CLI pool, an `inherit` (Carbon)
     wrapper only burns AI credits.
   * `TypeName="self"` (inherits Carbon + 20k rules + every MCP server on every step: 5-8x credits, Rule 4) is
     rerouted: audit/review/security/QA role -> `codex-subagent`, slides/deck role -> `slide-designer`, any other
     role -> `fable-subagent` (all `flash_lite`). The ROLE decides; the prompt head is read only when the role is
     empty: prompts of builders mention "проверки" / "субагентов" (the old `баг\\w*` stem matched "су-баг-ентов"),
     which sent 138 of 469 builder spawns of the logs to the auditor.
   * The owner explicitly asked for Gemini 4 Carbon / Argon (`carbon_requested` / `argon_requested` in the turn
     telemetry, or a Carbon/Argon word next to an action cue in the request — Russian verbs or `use|with|ask|run`):
     an audit role that writes no code becomes the read-only `reviewer` on `inherit`; any other role is left
     untouched (explicit intent wins).
B. /goal anti-stall shield:
   * `silent_wait.py` RUN by `run_command` (its script / module is the program actually executed, also behind
     `cmd /c`, `powershell -Command`, `Start-Process`; a pytest / grep / diff OF it is fine) and a standalone shell
     sleep >= 15 s are denied in EVERY turn (`Start-Sleep -Seconds 2` inside a compound command stays allowed);
   * `manage_subagents(kill|kill_all)` while a swarm/goal is live and the owner did not ask to stop ("don't stop" /
     "не останавливай" is no stop request): the first call is denied, a deliberate retry of the same Action on the
     same sorted `ConversationIds` within 60 s passes (a genuinely stuck zombie);
   * `schedule(DurationSeconds>=20)` without `TimerCondition` (and no cron) while subagents run gets
     `TimerCondition="any"`, so the wakeup fires the moment a subagent or background task finishes.
C. Conservative /plan gate (the turn telemetry says `workflow_modes.is_plan`; only when the router gave no verdict, a
   leading `/plan`; and no plan artifact was written yet): file mutations outside scratch/state zones — write/edit
   tools and explicit shell writes (`Set-Content` / `Add-Content` / `Out-File` / `Tee-Object` / `tee`) — and prod
   deploy / migration commands are denied. A `.md` written into `brain/<conv_id>/` (the chat's artifact dir) is
   allowed; the PostToolUse hook records `plan_written=true` only once that write really succeeded, which lifts the
   gate (this hook never sets it: a denied or failed write used to lift the gate too).

Paths: every path is normalized before a zone check (`file:///c%3A/x` URIs, MSYS `/c/x`, `..`, case) and compared by
directory boundary (`p == root or p.startswith(root + os.sep)`), never by substring: `workspace/../repo/x.py`
is not a safe zone.

State: reads `tmp/turn_telemetry_<conv>.json` (PreInvocation + PostToolUse hooks; never written here) and updates
`tmp/goal_state_<conv>.json` (shared with the Stop hook): `{turn_key, active, subagents_spawned, rewritten_self_count,
kill_attempts, kill_denied_once, goal_continues}`, reset when a new user turn starts. Each update is a read-merge-write
under an inter-process lock on `<file>.lock` (msvcrt, waits <= 200 ms): only this call's deltas are applied to the
file as it is at write time, so the Stop gate's `goal_continues` and the counters of parallel calls survive; the file
is replaced atomically. On a lock timeout the decision still goes out (fail-open) but this call's update is skipped
and logged: an unlocked write could roll back every update made meanwhile. Works without the telemetry file: falls
back to the cleaned `lastUserInput` (leading `/goal` / `/plan`, Antigravity's native /goal wording, marathon cues).

Fast path: no `json` / `re` import (json pulls in re, ~13 ms on this machine): the payload is parsed by the C scanner
of the built-in `_json`, answers are serialized with `_json.encode_basestring`; `re`, the telemetry file and the goal
state are touched only on the rare branches that need them (a plain `run_command` / `manage_subagents list` /
`schedule` with a TimerCondition never opens a file).
"""

from __future__ import annotations

import os
from pathlib import Path
import sys

TYPE_CHECKING = False
if TYPE_CHECKING:  # annotations only; importing typing costs ~3.6 ms per tool call
    from typing import Any

HOME = os.path.expanduser("~")
BRIDGE_DIR = os.path.join(HOME, ".gemini", "antigravity-bridge")
TMP_DIR = os.environ.get("AGY_HOOK_TMP_DIR") or os.path.join(BRIDGE_DIR, "tmp")  # v7.5: env override (tests), as in the sibling hooks
BRAIN_DIR = os.path.join(HOME, ".gemini", "antigravity", "brain")
HOOK_ERR_LOG = os.path.join(TMP_DIR, "hook_errors.log")

ALLOW = '{"decision": "allow"}'
FLASH_LITE = "flash_lite"
CLI_WRAPPER_SUBAGENTS = frozenset(
    {"fable-subagent", "opus-subagent", "codex-subagent", "implementer", "slide-designer", "memory-agent", "roast-seat"}
)
FILE_WRITE_TOOLS = frozenset(
    {"write_file", "edit_file", "write_to_file", "replace_file_content", "multi_replace_file_content"}
)
PATH_KEYS = ("Path", "TargetFile", "AbsolutePath", "targetFile", "path", "file_path")
CMD_KEYS = ("CommandLine", "commandLine", "command", "Command")
CWD_KEYS = ("Cwd", "cwd", "WorkingDirectory", "workingDirectory")
WORKFLOW_SLASH_TOKENS = {
    "/goal": "goal", "/boost": "boost", "/teamwork": "teamwork", "/grill-me": "grill_me", "/grill_me": "grill_me",
    "/plan": "plan", "/schedule": "schedule",
}
NATIVE_GOAL_MARKERS = ("until the specified goal is completely finished", "until the goal is fully achieved")
CARBON_WORDS = ("карбон", "carbon", "аргон", "argon")
# /plan gate zones: normalized roots compared by directory boundary (+ TMP_DIR and $AGY_STATE_DIR, read at call
# time); a directory named `scratch` / `scratchpad` anywhere is agent scratch space
PLAN_SAFE_ROOTS = (os.path.join(BRIDGE_DIR, "workflows-progress"), Path(os.environ.get("AGY_STATE_DIR") or str(Path.home() / ".gemini" / "antigravity-bridge" / "state")),)
PLAN_SAFE_DIR_NAMES = frozenset({"scratch", "scratchpad"})
# cheap pre-check before the prod/deploy regexes (whitespace-normalized lowercase head of the command)
RISKY_CMD_HINTS = ("ssh ", "git push", "alembic", "prisma", "drop table", "migrate")
RISKY_SCAN_LIMIT = 4096  # prod-command regexes read only the head of a command, in one linear pass
SHELL_PARSE_LIMIT = 8192  # quote-aware tokenizer bound (~1 ms)
# explicit shell file writes -> which positional args are target paths (1: the first one, 0: all, POSIX `tee`)
SHELL_WRITE_CMDLETS = {"set-content": 1, "add-content": 1, "out-file": 1, "tee-object": 1, "tee": 0}
SHELL_WRITE_HINTS = ("set-content", "add-content", "out-file", "tee")
PS_PATH_PARAMS = ("path", "literalpath", "filepath", "pspath", "lp")
PS_VALUE_PARAMS = (
    "value", "encoding", "inputobject", "width", "stream", "filter", "include", "exclude", "credential", "variable",
    "erroraction", "warningaction", "informationaction", "errorvariable", "warningvariable", "informationvariable",
    "outvariable", "outbuffer", "pipelinevariable", "ea", "wa", "ev", "wv", "ov", "ob", "pv", "iv", "infa",
)
CD_COMMANDS = frozenset({"cd", "chdir", "set-location", "sl", "pushd"})
KILL_ACTIONS = ("kill", "kill_all")
KILL_RETRY_WINDOW_S = 60.0
MIN_SCHEDULE_S = 20
SHORT_SCHEDULE_CAP_S = 120
MAX_SHORT_SCHEDULES_PER_TURN = 6
MIN_STANDALONE_SLEEP_S = 15
LOCK_TIMEOUT_S = 0.2  # lock wait cap; on timeout the decision still goes out, this call's state update is skipped
SKILL_GATE_LOCK_TIMEOUT_S = 0.65  # longer cap for 12-thread concurrent write bursts; still fails open on timeout
SUBAGENT_MARKERS = ("[subagent", "you are running as a subagent", "you are a specialized subagent")
GIT_VAL_FLAGS = frozenset({"-c", "-C", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env"})
SSH_VAL_FLAGS = frozenset({"-b", "-c", "-D", "-E", "-e", "-F", "-I", "-i", "-J", "-L", "-l", "-m", "-O", "-o", "-p", "-Q", "-R", "-S", "-W", "-w"})
SQL_CLIS = frozenset({"psql", "sqlite3", "mysql", "sqlcmd", "cockroach"})

# --- command resolution: the same copy lives in post-tool-telemetry-hook.py (a test keeps the copies identical)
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

DENY_SILENT_WAIT = (
    "[⏱️ GOAL & SWARM GUARD · Rule 4] НЕ вызывай silent_wait.py через run_command (потолок 10с плодит фоновые "
    "Wait-таски). Используй нативный Reactive Wakeup или schedule(DurationSeconds=180, TimerCondition='any', "
    "Prompt='...')!"
)
DENY_SLEEP = (
    "[⏱️ TIMER GUARD] Не используй shell sleep как таймер ожидания! Вызови нативный инструмент "
    "schedule(DurationSeconds=..., TimerCondition='any', Prompt='...') или просто заверши ход для Reactive Wakeup."
)
DENY_KILL = (
    "[🛡️ SWARM & GOAL GUARD · Rule 4] НЕ убивай живых субагентов (kill/kill_all), пока работает рой! Воркеры "
    "Fable 5.2 / Opus 5.5 выполняют задачу по подпискам ($0). Дождись их ответа через Reactive Wakeup или "
    "schedule(DurationSeconds=180, TimerCondition='any'). (Повторный вызов разрешён только если субагент реально завис.)"
)
DENY_PLAN_WRITE = (
    "[📋 PLAN MODE GATE] Активен режим /plan: перед правкой рабочих файлов сначала запиши артефакт плана (.md) "
    "в директорию артефактов чата (brain/<conv_id>/ с RequestFeedback=true)."
)
DENY_PLAN_SHELL_WRITE = (
    "[📋 PLAN MODE GATE] Активен режим /plan: запись файлов из shell (Set-Content / Add-Content / Out-File / "
    "Tee-Object) вне scratch/state-зон заблокирована до записи артефакта плана (.md) в brain/<conv_id>/."
)
DENY_PLAN_CMD = (
    "[📋 PLAN MODE GATE] Активен режим /plan: деплой/миграции заблокированы до записи и согласования плана "
    "в артефакте чата."
)
DENY_POLL_CAP = (
    "[⏱️ POLL CAP · Rule 4] Превышен лимит коротких таймеров schedule (<120с) за один ход (6). "
    "Заверши ход без вызовов инструментов — система разбудит тебя автоматически через Reactive Wakeup!"
)
DENY_PAID_ANTHROPIC = (
    "[🛑 PAID ANTHROPIC API GUARD] Прямой платный ключ ANTHROPIC_API_KEY "
    "(pay-per-token API) заблокирован по умолчанию для защиты от случайных списаний! "
    "Для роёв/кода используй подключённые CLI-подписки (`@bridge fable|opus` / `ultracode`) "
    "или явно разреши платный API (`--allow-paid-anthropic`)."
)
PAID_CMD_HINTS = (
    "allow-paid-anthropic",
    "agy_allow_paid_anthropic",
    "sk-ant-api03-",
    "anthropic_api_key",
)
SCRIPT_WRITE_EXTS = (".py", ".js", ".cjs", ".mjs", ".ts", ".ps1", ".sh", ".cmd", ".bat")

_I, _S = 2, 16  # re.IGNORECASE, re.DOTALL (numeric: the table below is built without importing `re`)
_CYR = "(?<![а-яё])"  # a Cyrillic stem must start a word: `баг` is not in "субагент", `дека` not in "идека"
_ACT = (
    "(?:" + _CYR + r"(?:прогони\w*|проверь|спроси|запусти\w*|ревью\w*|аудит\w*|оцени\w*|сделай)"
    r"|\b(?:use|with|ask|run)\b)"  # English cues: "use Carbon", "ask Argon", "review it with Carbon"
)
_MODEL = r"(?:" + _CYR + r"(?:карбон\w*|аргон\w*)|\b(?:carbon|argon)\b)"
_PATTERNS: dict[str, tuple[str, int]] = {
    # audit / review / bug-hunt / security / fact-check / red-team / QA / verification role
    "audit": (
        r"\b(?:audit\w*|review\w*|security|bug\w*|fact[- ]?check\w*|verif\w*|red[- ]?team\w*|critic(?:s|ism|ize)?|"
        r"qa|blind[- ]?spot\w*)\b|"
        + _CYR
        + r"(?:аудит\w*|ревью\w*|безопасн\w*|баг\w*|фактчек\w*|проверк\w*|верифик\w*|критик\w*|слепые\s+зоны)",
        _I,
    ),
    "slides": (r"\b(?:slides?|deck|pptx|presentation\w*)\b|" + _CYR + r"(?:слайд\w*|презентац\w*|дек[аиу](?![а-яё]))", _I),
    # a Carbon audit that must WRITE code keeps its explicit Carbon role (the `reviewer` cannot edit files)
    "write_needed": (
        r"\b(?:write_file|edit_file|write_to_file|replace_file_content|fix(?:es|ing)?|implement\w*|refactor\w*|"
        r"patch(?:es|ing)?)\b|"
        + _CYR
        + r"(?:исправ\w*|почин\w*|внеси\s+правк\w*|внедри\w*|реализу\w*|перепиши\w*|отрефактор\w*)",
        _I,
    ),
    # explicit Carbon / Argon request: the model word within 80 chars of an action cue (either order)
    "carbon_cue": (_MODEL + r".{0,80}?" + _ACT + "|" + _ACT + r".{0,80}?" + _MODEL, _I | _S),
    # Russian marathon cues (Track W3-A `is_goal` cues; `доведи` takes up to 3 words before `до`)
    "goal_cue": (
        r"доведи\s+(?:[^\s.!?]+\s+){0,3}?до\s+(?:конца|зел[её]н\w*|победного|идеала|полного\s+исправления|"
        r"100\s?%|рабочего\s+состояния)|"
        r"(?:пока|до\s+тех\s+пор\s+пока)\s+[^\n.!?]{0,80}?(?:тест\w*|сборк\w*|билд\w*|линтер\w*|проверк\w*|"
        r"вс[её])\s+не\s+(?:позелене\w*|пройд\w*|заработа\w*|исправ\w*|почин\w*|будут\s+зел[её]н\w*)|"
        r"не\s+останавливайся\s+(?:пока|до\b|раньше)|"
        r"автономно\s+в\s+несколько\s+волн|гоняй\s+волны\s+по\s+таймерам|"
        r"работай\s+автономно[^\n.!?]{0,60}?до\s+полного",
        _I,
    ),
    "owner_cancel": (
        _CYR + r"(?:убей\w*|убить|убива\w*|останови\w*|останавлива\w*|отмени\w*|отменя\w*|прерви\w*|прерыва\w*|"
        r"стоп(?![а-яё]))|\b(?:kill\w*|stop|cancel\w*|abort\w*|terminate\w*)\b",
        _I,
    ),
    # a negation right before a cancel verb (searched in the text that precedes it): "do not stop", "don't kill",
    # "never abort", "не останавливай", "никого не убивай", "не надо их отменять"
    "cancel_negation": (
        r"(?:^|[^\w'’])(?:do\s+not|don['’]?t|dont|never|not|no\s+need\s+to|without|нельзя|не)\s+"
        r"(?:[\w'’-]+\s+){0,3}$",
        _I,
    ),
    # the WHOLE command is a wait timer (no chaining): `Start-Sleep -Seconds 30`, `sleep 60`, `timeout /t 30`
    "sleep": (
        r"\s*(?:start-sleep\s+(?:-(?:seconds|s)\s+)?|sleep\s+|timeout(?:\.exe)?\s+/t\s+)(?P<n>\d+)(?:\s+/nobreak)?\s*",
        _I,
    ),
    "risky_cmd": (r"\bgit\s+push\b|\b(?:alembic\s+upgrade|prisma\s+migrate\s+deploy|drop\s+table)\b", _I),
    # `ssh <host>` first; its danger verbs are then looked for only up to the end of THAT line (see `_is_risky_cmd`)
    "remote_danger": (
        r"docker\s+(?:restart|stop|rm|up|compose)|systemctl\s+(?:restart|stop)|rm\s+-|alembic\s+upgrade|migrate",
        _I,
    ),
    # `$env:NAME` / `${env:NAME}` / `%NAME%` in a shell-write target
    "env_ref": (r"\$\{env:([^}]+)\}|\$env:([a-z_][a-z0-9_]*)|%([a-z_][a-z0-9_]*)%", _I),
    # Antigravity turn wrappers (same state machine as the PreInvocation hook `_clean_user_content`)
    "wrap_token": (
        r"<(/?)(USER_REQUEST|ADDITIONAL_METADATA|USER_SETTINGS_CHANGE|SYSTEM_MESSAGE|CONTEXT_SUMMARY|"
        r"EPHEMERAL_MESSAGE)>|\n?<truncated \d+ bytes>\n?",
        0,
    ),
    "generic_block": (r"(?m)^[ \t]*<((?!USER_REQUEST>)[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)>[ \t]*\n.*?\n[ \t]*</\1>[ \t]*$", _S),
    "request_split": (r"(<USER_REQUEST>.*?</USER_REQUEST>)", _S),
    "sys_prefix": (r"The following is a <SYSTEM_MESSAGE> not actually sent by the user\.[^\n]*", 0),
}
_RX: dict = {}


def _re(name: str):
    """One compiled regex, built on first use (rare branches only): importing `re` costs ~12.7 ms on this machine,
    so the fast path never does it, and a branch compiles only the patterns it actually needs."""
    rx = _RX.get(name)
    if rx is None:
        import re

        src, flags = _PATTERNS[name]
        rx = _RX[name] = re.compile(src, flags)
    return rx


# ------------------------------------------------------------------------------------------- JSON without json/re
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


def _enc(obj) -> str:
    """json.dumps(obj, ensure_ascii=False) for plain JSON data, without importing json (and therefore re)."""
    import _json

    esc = _json.encode_basestring
    if isinstance(obj, str):
        return esc(obj)
    if obj is True:
        return "true"
    if obj is False or obj is None:
        return "false" if obj is False else "null"
    if isinstance(obj, int):
        return str(int(obj))
    if isinstance(obj, float):
        return repr(obj) if obj == obj and obj not in (float("inf"), float("-inf")) else "null"
    if isinstance(obj, dict):
        return "{" + ", ".join(esc(str(k)) + ": " + _enc(v) for k, v in obj.items()) + "}"
    if isinstance(obj, (list, tuple)):
        return "[" + ", ".join(_enc(v) for v in obj) + "]"
    return esc(str(obj))


def _allow_overwrite(upd: dict[str, Any]) -> str:
    return '{"decision": "allow", "overwrite": ' + _enc(upd) + "}"


def _deny(reason: str) -> str:
    return '{"decision": "deny", "reason": ' + _enc(reason) + "}"


def _decode(v):
    """Transcript-style JSON-encoded scalars (`"\\"kill_all\\""`, `"300"`) -> the value; anything else unchanged."""
    if isinstance(v, str):
        s = v.strip()
        if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
            try:
                dec = _loads(s)
                if isinstance(dec, str):
                    return dec
            except Exception:
                pass
        return s
    return v


def _arg_str(args: dict[str, Any], keys: tuple[str, ...]) -> str:
    """First non-empty string arg (JSON-encoded strings decoded)."""
    for k in keys:
        v = _decode(args.get(k))
        if isinstance(v, str) and v.strip():
            return v.strip()
    return ""


def _int(v, default: int = 0) -> int:
    v = _decode(v)
    if isinstance(v, bool):
        return int(v)
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return default


def _load_json(path: str, strict: bool = False) -> dict[str, Any]:
    """A JSON object file; {} when missing or not an object. Transient failures — a file mid-write by a non-atomic
    writer (the PreInvocation hook), a sharing violation while another process replaces it or an antivirus scans
    it — get two re-reads 10 ms apart. `strict` (a merge-write under the lock) raises when the file stays unopenable:
    restarting from an empty state would wipe every counter; content that stays corrupt still self-heals to {}."""
    for attempt in range(3):
        try:
            with open(path, encoding="utf-8", errors="ignore") as fh:
                obj = _loads(fh.read())
            return obj if isinstance(obj, dict) else {}
        except FileNotFoundError:
            return {}
        except OSError:
            if strict and attempt == 2:
                raise
        except Exception:
            pass
        if attempt < 2:
            import time

            time.sleep(0.01)
    return {}


def _write_json(path: str, obj: dict[str, Any]) -> bool:
    """Strict temp file + `os.replace` (never truncates `path` in-place on sharing violation / ENOSPC)."""
    import time

    data, tmp = _enc(obj), f"{path}.{os.getpid()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(data)
        for attempt in range(8):
            try:
                os.replace(tmp, path)
                return True
            except PermissionError:
                if attempt == 7:
                    return False
                time.sleep(0.005 * (attempt + 1))
    except OSError:
        return False
    finally:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
    return False


def _lock(path: str, timeout: float = LOCK_TIMEOUT_S):
    """Exclusive inter-process lock on `<path>.lock`: a msvcrt byte-range lock polled for up to `timeout`; the
    OS drops it when the holder exits, so a killed hook never leaves a stale lock. -> the fd, or None on timeout /
    error: the hook never hangs on it (fail-open). (Same copy in the PreToolUse / PostToolUse / Stop hooks.)"""
    import time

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


def _log_err(msg: str) -> None:
    try:
        import time

        os.makedirs(TMP_DIR, exist_ok=True)
        with open(HOOK_ERR_LOG, "a", encoding="utf-8") as fh:
            fh.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] pre-tool-workflow: {msg}\n")
    except Exception:
        pass


def _fnv1a(text: str) -> str:
    """Stable 48-bit FNV-1a hex of a turn text (same function in the Stop hook; no hashlib/OpenSSL import)."""
    h = 0xCBF29CE484222325
    for b in text.encode("utf-8", "ignore"):
        h = ((h ^ b) * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return f"{h:016x}"[:12]


def _safe_cid(conv_id) -> str:
    """v7.5: the conversation id as a file-name component, identical in every hook: equals
    `re.sub(r'[^A-Za-z0-9_-]', '', str(conv_id or ''))[:80]` (written without `re`: the fast path never imports it)."""
    return "".join(ch for ch in str(conv_id or "") if ch.isascii() and (ch.isalnum() or ch in "_-"))[:80]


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
    p = os.fspath(raw or "").strip()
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


def _in_safe_zone(p: str) -> bool:
    """Scratch / bridge-state / agent-work zone: writes there never need a plan first."""
    roots = [TMP_DIR, *PLAN_SAFE_ROOTS, os.environ.get("AGY_STATE_DIR", "")]
    return any(_under(p, _norm_path(r)) for r in roots if r) or _has_dir(p, PLAN_SAFE_DIR_NAMES)


# ------------------------------------------------------------------------------------------- shell commands
def _split_commands(cmd: str, limit: int = SHELL_PARSE_LIMIT) -> list[list[str]]:
    """Simple commands of a shell line, each a token list with the quotes removed: split on `;` `|` `&` (so `&&`,
    `||` and PowerShell's call operator too) and newlines outside quotes. Approximate on purpose — the PowerShell /
    cmd / POSIX forms agents type; only the first `limit` chars are read (linear)."""
    segs: list[list[str]] = []
    toks: list[str] = []
    cur: list[str] = []
    in_tok, quote = False, ""
    for ch in cmd[:limit]:
        if quote:
            if ch == quote:
                quote = ""
            else:
                cur.append(ch)
        elif ch == '"' or ch == "'":
            quote, in_tok = ch, True
        elif ch in " \t\r\f\v" or ch in ";|&\n":
            if in_tok:
                toks.append("".join(cur))
                cur, in_tok = [], False
            if ch in ";|&\n" and toks:
                segs.append(toks)
                toks = []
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


def _resolve(toks: list[str], py: bool = False, depth: int = 0) -> list[tuple[str, str, list[str], str, bool]]:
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
                for seg in _split_commands(w)
                for k, nm, a, h, la in _resolve(seg, py, depth + 1)
            ]
        elif b in RUN_WORDS or _is_python(b):
            launched, py, i = launched or b in LAUNCH_WORDS, py or _is_python(b), i + 1
        elif py or b.endswith((".py", ".pyw")):
            return [("script", _stem(w), toks[i + 1 :], w, launched)]
        else:
            return [("prog", b, toks[i + 1 :], w, launched)]
    return [("code", "", [], "", launched)] if py else []


def _invokes_silent_wait(cmd: str) -> bool:
    """`silent_wait.py` is the program actually RUN: `python ...silent_wait.py`, `python -m bin.silent_wait`,
    `& "...\\silent_wait.py"`, behind `cmd /c` / `powershell -Command` / `Start-Process`. Reading, grepping, diffing
    or testing it (`pytest tests/test_silent_wait.py`, `rg chunk silent_wait.py`) runs another program."""
    return any(
        kind != "code" and name.rsplit(".", 1)[-1] == "silent_wait"
        for toks in _split_commands(cmd)
        if any("silent_wait" in t.lower() for t in toks)
        for kind, name, _a, _h, _l in _resolve(toks)
    )


def _is_standalone_sleep(cmd: str) -> bool:
    """The ENTIRE command is one shell sleep >= 15 s (compound commands with `;` / `&&` / `|` / newline pass)."""
    s = cmd.strip().rstrip(";").strip()
    if not s.lower().startswith(("start-sleep", "sleep", "timeout")) or any(ch in s for ch in ("\n", ";", "|", "&")):
        return False  # `python x.py --timeout 30` / a compound command: no regex import at all
    m = _re("sleep").fullmatch(s)
    return bool(m) and int(m.group("n")) >= MIN_STANDALONE_SLEEP_S


def _is_risky_cmd(cmd: str) -> bool:
    """Prod deploy / migration command resolved by executed program (`_split_commands` + `_resolve`), never matching
    quoted grep/rg patterns like `rg 'git push' README.md` or `Select-String 'drop table'` (fixes Astra G2)."""
    for toks in _split_commands(cmd, RISKY_SCAN_LIMIT):
        for kind, name, c_args, _head, _launched in _resolve(toks):
            if kind == "code":
                continue
            low_args = [a.lower() for a in c_args]
            if name == "git":
                idx = 0
                while idx < len(c_args):
                    tok = c_args[idx]
                    if tok in GIT_VAL_FLAGS:
                        idx += 2
                        continue
                    if tok.startswith("-"):
                        idx += 1
                        continue
                    if tok.lower() == "push":
                        return True
                    break
            elif name == "alembic":
                if any(x in ("upgrade", "downgrade") for x in low_args[:5]):
                    return True
            elif name == "prisma":
                if "migrate" in low_args[:5] and "deploy" in low_args[:6]:
                    return True
            elif name in SQL_CLIS:
                if "drop table" in " ".join(low_args):
                    return True
            elif name == "ssh":
                idx = 0
                host = ""
                while idx < len(c_args):
                    tok = c_args[idx]
                    if tok in SSH_VAL_FLAGS:
                        idx += 2
                        continue
                    if tok.startswith("-") and len(tok) == 2 and tok[:2] in SSH_VAL_FLAGS:
                        idx += 2
                        continue
                    if tok.startswith("-"):
                        idx += 1
                        continue
                    host = tok.lower()
                    idx += 1
                    break
                if host:
                    remote_cmd = " ".join(c_args[idx:])
                    if remote_cmd and _re("remote_danger").search(remote_cmd):
                        return True
    return False


def _ps_param(name: str, full: tuple[str, ...]) -> bool:
    """PowerShell accepts an unambiguous prefix of a parameter name (`-Pat`, `-LiteralP`, `-FilePath`)."""
    return any(name == f or (len(name) >= 3 and f.startswith(name)) for f in full)


def _expand_env(t: str) -> str:
    if "$" not in t and "%" not in t:
        return t

    def sub(m) -> str:
        val = os.environ.get(m.group(1) or m.group(2) or m.group(3))
        return m.group(0) if val is None else val

    return _re("env_ref").sub(sub, t)


def _shell_write_targets(cmd: str, cwd: str) -> list[str]:
    """Normalized target paths of explicit shell file writes: `Set-Content` / `Add-Content` / `Out-File` / `Tee-Object`
    / `tee` (segment head, or right after `{` / `(`) with `-Path` / `-LiteralPath` / `-FilePath` or the first
    positional argument. Relative paths resolve against `Cwd` and any earlier `cd` / `Set-Location` of the line.
    A target that is no plain path (`$p`, `$(...)`) yields "" (never a safe zone); provider paths (`env:X`,
    `variable:x`) are no file writes and are skipped."""
    out: list[str] = []
    for toks in _split_commands(cmd):
        if _prog_base(toks[0]) in CD_COMMANDS:
            dest = next((t for t in toks[1:] if not t.startswith("-")), "")
            cwd = (_norm_path(_expand_env(dest), cwd) or cwd) if dest else cwd
            continue
        for j, tok in enumerate(toks):
            glued = tok.lstrip("{(")
            if j and glued == tok and not toks[j - 1].endswith(("{", "(")):
                continue
            mode = SHELL_WRITE_CMDLETS.get(_prog_base(glued))
            if mode is None:
                continue
            named: list[str] = []
            pos: list[str] = []
            k = j + 1
            while k < len(toks) and not toks[k].startswith(("}", ")")):
                t = toks[k]
                if t.startswith("-") and len(t) > 1 and not t[1].isdigit():
                    pname, sep, val = t[1:].partition(":")
                    pname = pname.lower()
                    if _ps_param(pname, PS_PATH_PARAMS):
                        if sep:
                            named.append(val)
                        elif k + 1 < len(toks):
                            named.append(toks[k + 1])
                            k += 1
                    elif not sep and _ps_param(pname, PS_VALUE_PARAMS):
                        k += 1
                    k += 1
                    continue
                pos.append(t)
                k += 1
            for cand in named or (pos if mode == 0 else pos[:1]):
                for part in cand.split(","):
                    part = _expand_env(part.strip())
                    if not part:
                        continue
                    drive = part.split(":", 1)[0]
                    if ":" in part and len(drive) >= 2 and drive.isalpha() and drive.lower() != "file":
                        continue  # PowerShell provider path (env:, variable:, function:, HKCU:): not a file
                    out.append("" if ("$" in part or "`" in part) else _norm_path(part, cwd))
    return out


# ------------------------------------------------------------------------------------------- user text
def _clean_user_input(raw: str) -> str:
    """`lastUserInput` without Antigravity wrappers: closed, unclosed (truncated) and orphaned ones (v6.4-w2).

    Same state machine as the PreInvocation hook `_clean_user_content` (copied: hooks are standalone scripts; a test
    keeps the copies identical)."""
    if not raw:
        return ""
    s = _re("sys_prefix").sub("", raw)
    if "<" in s:
        if "_" in s:
            s = "".join(
                p if p.startswith("<USER_REQUEST>") else _re("generic_block").sub("", p)
                for p in _re("request_split").split(s)
            )
        toks = list(_re("wrap_token").finditer(s))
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


def _leading_slash_modes(text: str) -> list[str]:
    """Leading Antigravity workflow slash tokens (`/goal /boost ...`), normalized like Track W3-A (`grill-me`->`grill_me`)."""
    modes: list[str] = []
    for tok in text.split():
        mode = WORKFLOW_SLASH_TOKENS.get(tok.lower())
        if mode is None:
            break
        if mode not in modes:
            modes.append(mode)
    return modes


def _owner_asked_to_stop(text: str) -> bool:
    """A stop / kill / cancel verb that is not negated ("do not stop", "не останавливай", "никого не убивай")."""
    if not text:
        return False
    neg = _re("cancel_negation")
    return any(not neg.search(text[max(0, m.start() - 80) : m.start()]) for m in _re("owner_cancel").finditer(text))


def _kill_targets(args: dict[str, Any]) -> str:
    """Sorted target ids of a kill: the retry hatch is per target set (denying `kill [A]` must not open `kill [B]`)."""
    keys = ("ConversationIds", "conversationIds", "ConversationId", "conversationId")
    raw = next((args[k] for k in keys if k in args), None)
    for _ in range(3):  # a list, its JSON (once or twice encoded) or a comma / space separated string
        if isinstance(raw, str):
            try:
                raw = _loads(raw) if raw.strip()[:1] in ("[", '"') else raw.replace(",", " ").split()
            except Exception:
                raw = raw.replace(",", " ").split()
    items = raw if isinstance(raw, list) else ([] if raw is None else [raw])
    key = ",".join(sorted({str(x).strip().strip('"').lower() for x in items} - {""}))
    return key if len(key) <= 160 else "h" + _fnv1a(key)


def _new_goal_state(conv_id: str, turn_key: str, step_idx: int) -> dict[str, Any]:
    return {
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
        "short_schedules": 0,
    }


# ------------------------------------------------------------------------------------------- per-call context
class _Ctx:
    """Lazily loaded turn state: nothing is read until a branch needs it."""

    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload
        self.conv_id = str(payload.get("conversationId") or "").strip()
        self.safe_cid = _safe_cid(self.conv_id)
        self.raw_user = str(payload.get("lastUserInput") or "")
        self._telem: dict[str, Any] | None = None
        self._user: str | None = None
        self._turn_key: str | None = None
        self._gs: dict[str, Any] | None = None
        self._art_roots: list[str] | None = None
        self.gs_dirty = False
        # this call's own changes, merged into the goal-state file as it is at write time (never a whole snapshot)
        self._gs_inc: dict[str, int] = {}
        self._gs_activated = ""
        self._kill_set: dict[str, float] = {}
        self._kill_pop: list[str] = []

    # --- turn telemetry (PreInvocation + PostToolUse hooks)
    def telem_path(self) -> str:
        return os.path.join(TMP_DIR, f"turn_telemetry_{self.safe_cid}.json")

    def telem(self) -> dict[str, Any]:
        if self._telem is None:
            t = _load_json(self.telem_path()) if self.safe_cid else {}
            if t and str(t.get("conv_id") or self.conv_id) != self.conv_id:
                t = {}  # another conversation's file (sanitized-id collision)
            self._telem = t
        return self._telem

    def wf(self) -> dict[str, Any]:
        w = self.telem().get("workflow_modes")
        return w if isinstance(w, dict) else {}

    def user(self) -> str:
        """Cleaned `lastUserInput` (regex state machine: rare branches only)."""
        if self._user is None:
            self._user = _clean_user_input(self.raw_user)
        return self._user

    def owner_text(self) -> str:
        """The owner's words of this turn; a system wake-up (subagent message) falls back to the routed turn text."""
        return self.user() or " ".join(str(self.telem().get("user_text") or "").split())[:600]

    def slash_modes(self) -> list[str]:
        return _leading_slash_modes(self.user())

    def step_idx(self) -> int:
        return _int(self.telem().get("user_step_idx"), -1)

    def turn_key(self) -> str:
        """`s<user_step_idx>` from the telemetry; without it, a hash of the owner text; "" = unknown (keep state)."""
        if self._turn_key is None:
            step = self.step_idx()
            if step >= 0:
                self._turn_key = f"s{step}"
            else:
                txt = self.owner_text()
                self._turn_key = f"h{_fnv1a(txt)}" if txt else ""
        return self._turn_key

    # --- goal state (shared with the Stop hook)
    def gs_path(self) -> str:
        return os.path.join(TMP_DIR, f"goal_state_{self.safe_cid}.json")

    def goal_state(self) -> dict[str, Any]:
        """This turn's goal state as read now (decisions); writes go through the deltas below."""
        if self._gs is None:
            gs = _load_json(self.gs_path()) if self.safe_cid else {}
            tk = self.turn_key()
            if not gs or (tk and gs.get("turn_key") != tk):
                gs = _new_goal_state(self.conv_id, tk, self.step_idx())
            if not isinstance(gs.get("kill_denied_once"), dict):
                gs["kill_denied_once"] = {}
            self._gs = gs
        return self._gs

    def gs_bump(self, key: str, n: int = 1) -> None:
        if n:
            gs = self.goal_state()
            gs[key] = _int(gs.get(key)) + n
            self._gs_inc[key] = self._gs_inc.get(key, 0) + n
            self.gs_dirty = True

    def kill_mark(self, key: str, ts: float | None) -> None:
        """Remember (ts) or consume (None) a denied kill of this turn + target set."""
        denied = self.goal_state()["kill_denied_once"]
        if ts is None:
            denied.pop(key, None)
            self._kill_set.pop(key, None)
            self._kill_pop.append(key)
        else:
            denied[key] = ts
            self._kill_set[key] = ts
        self.gs_dirty = True

    def flush(self) -> None:
        """Merge this call's deltas into `goal_state_<conv>.json` as it is NOW, under the file lock: the Stop gate's
        `goal_continues` and the counters of parallel calls are never rolled back; atomic replace."""
        if not (self.gs_dirty and self.safe_cid and self._gs is not None):
            return
        self.gs_dirty = False
        path, fd = self.gs_path(), None
        try:
            import time

            os.makedirs(TMP_DIR, exist_ok=True)
            fd = _lock(path)
            if fd is None:  # lock timeout: an unlocked write could roll back other writers; lose only this delta
                _log_err("goal_state lock timeout: this call's update skipped")
                return
            cur = _load_json(path, strict=True)
            tk = self.turn_key()
            if not cur or (tk and cur.get("turn_key") != tk):
                cur = _new_goal_state(self.conv_id, tk, self.step_idx())
            for k, n in self._gs_inc.items():
                cur[k] = _int(cur.get(k)) + n
            if self._gs_activated and not cur.get("active"):
                cur["active"], cur["activated_by"] = True, self._gs_activated
            kd = cur.get("kill_denied_once")
            kd = dict(kd) if isinstance(kd, dict) else {}
            now = time.time()
            for k in [k for k, v in kd.items() if not isinstance(v, (int, float)) or now - v > 3600]:
                kd.pop(k, None)
            for k in self._kill_pop:
                kd.pop(k, None)
            kd.update(self._kill_set)
            cur["kill_denied_once"] = kd
            cur["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            _write_json(path, cur)
        except Exception as exc:  # state is best-effort: never turn a decision into an error
            _log_err(f"goal_state write: {type(exc).__name__}: {exc}")
        finally:
            _unlock(fd)

    def goal_active(self) -> bool:
        """/goal: telemetry `is_goal`, native /goal wording, leading `/goal`, marathon cue (only when the router gave no
        verdict: Track W3-A judges the owner's own words and ignores forwarded posts), or this turn's goal state."""
        wf = self.wf()
        how = ""
        if wf.get("is_goal"):
            how = "telemetry"
        else:
            low = self.raw_user.lower()
            if any(m in low for m in NATIVE_GOAL_MARKERS):
                how = "native_goal"
            elif "/goal" in low and "goal" in self.slash_modes():
                how = "slash"
            elif "is_goal" not in wf and self.owner_text() and _re("goal_cue").search(self.owner_text()):
                how = "marathon_cue"
        gs = self.goal_state()
        if how and not gs.get("active"):
            gs["active"], gs["activated_by"] = True, how
            self._gs_activated = how
            self.gs_dirty = True
        return bool(how) or bool(gs.get("active"))

    def swarm_live(self) -> bool:
        return (
            _int(self.telem().get("subagent_invocations")) > 0
            or _int(self.goal_state().get("subagents_spawned")) > 0
            or self.goal_active()
        )

    def carbon_requested(self) -> bool:
        t = self.telem()
        if t.get("carbon_requested") or t.get("argon_requested"):
            return True
        txt = self.owner_text()
        low = txt.lower()
        return any(w in low for w in CARBON_WORDS) and bool(_re("carbon_cue").search(txt))

    # --- /plan gate
    def plan_gate_active(self) -> bool:
        if self.telem().get("plan_written"):
            return False
        is_plan = self.wf().get("is_plan")
        if is_plan is not None:  # the router judged the owner's words: its verdict wins over the `/plan` fallback
            return bool(is_plan)
        return "/plan" in self.raw_user.lower() and "plan" in self.slash_modes()

    def zone_ok(self, p: str) -> bool:
        """Normalized `p` may be written before a plan: the chat's artifact dir or a scratch / state zone."""
        if not p:
            return False
        if self._art_roots is None:
            self._art_roots = _artifact_roots(self.conv_id, str(self.payload.get("artifactDirectoryPath") or ""))
        return any(_under(p, r) for r in self._art_roots) or _in_safe_zone(p)


# ------------------------------------------------------------------------------------------- A. subagents
def _route_subagent(ctx: _Ctx, type_name: str, model: str, role: str, prompt: str) -> dict[str, Any] | None:
    """Keys to overwrite for one subagent spec (None = leave it as is)."""
    t = type_name.strip().lower()
    if t in CLI_WRAPPER_SUBAGENTS:
        return None if model.strip().lower() == FLASH_LITE else {"Model": FLASH_LITE}
    if t != "self":
        return None
    text = role.strip() or prompt[:500]  # the role decides; the prompt head only when there is no role
    is_audit = bool(_re("audit").search(text))
    if not ctx.carbon_requested():
        if is_audit:
            return {"TypeName": "codex-subagent", "Model": FLASH_LITE}  # gpt-6-astra -e max, $0
        if _re("slides").search(text):
            return {"TypeName": "slide-designer", "Model": FLASH_LITE}
        return {"TypeName": "fable-subagent", "Model": FLASH_LITE}  # claude-fable-5-2 -e max, $0
    if is_audit and not _re("write_needed").search(f"{role}\n{prompt[:1500]}"):
        return {"TypeName": "reviewer", "Model": "inherit"}  # light read-only Carbon reviewer instead of bloated self
    return None  # explicit Carbon build / custom role: never break the owner's intent


def _on_invoke_subagent(ctx: _Ctx, args: dict[str, Any]) -> str:
    out = ALLOW
    spawned, rewritten_self = 1, 0
    if "Subagents" in args:  # batch form: rewrite the list as a whole (overwrite is a shallow top-level merge)
        raw = args.get("Subagents")
        items = raw
        for _ in range(2):  # a list, or its JSON (once or twice encoded)
            if isinstance(items, str):
                try:
                    items = _loads(items)
                except Exception:
                    items = None
        if isinstance(items, list):
            spawned = len(items)
            new_items: list = []
            changed = False
            for it in items:
                upd = None
                if isinstance(it, dict):
                    upd = _route_subagent(
                        ctx, str(_decode(it.get("TypeName")) or ""), str(_decode(it.get("Model")) or ""),
                        str(_decode(it.get("Role")) or ""), str(_decode(it.get("Prompt")) or ""),
                    )
                if upd:
                    changed = True
                    if str(_decode(it.get("TypeName")) or "").strip().lower() == "self":
                        rewritten_self += 1
                    new_items.append({**it, **upd})
                else:
                    new_items.append(it)
            if changed:
                out = _allow_overwrite({"Subagents": _enc(new_items) if isinstance(raw, str) else new_items})
    else:
        type_name = _arg_str(args, ("TypeName", "typeName"))
        upd = _route_subagent(
            ctx, type_name, _arg_str(args, ("Model", "model")), _arg_str(args, ("Role", "role")),
            _arg_str(args, ("Prompt", "prompt")),
        )
        if upd:
            out = _allow_overwrite(upd)
            if type_name.strip().lower() == "self":
                rewritten_self = 1
    if ctx.safe_cid:
        ctx.goal_active()  # persists `active` once a /goal turn spawns its swarm
        ctx.gs_bump("subagents_spawned", max(spawned, 0))
        ctx.gs_bump("rewritten_self_count", rewritten_self)
    return out


# ------------------------------------------------------------------------------------------- B. /goal shield
def _on_manage_subagents(ctx: _Ctx, args: dict[str, Any]) -> str:
    action = _arg_str(args, ("Action", "action")).lower()
    if action not in KILL_ACTIONS or not ctx.safe_cid:
        return ALLOW  # `list` (95% of calls) never touches a file
    if _owner_asked_to_stop(ctx.owner_text()):
        return ALLOW  # the owner asked to stop / kill / cancel (a negated "don't stop" is no such request)
    if not ctx.swarm_live():
        return ALLOW
    import time

    key = f"{ctx.turn_key() or '?'}:{action}:{_kill_targets(args)}"
    now = time.time()
    ctx.gs_bump("kill_attempts")
    ts = ctx.goal_state()["kill_denied_once"].get(key)
    if isinstance(ts, (int, float)) and 0 <= now - ts <= KILL_RETRY_WINDOW_S:
        ctx.kill_mark(key, None)  # deliberate retry: a genuinely stuck zombie can still be cleaned up (one-shot)
        return ALLOW
    ctx.kill_mark(key, now)
    return _deny(DENY_KILL)


def _on_schedule(ctx: _Ctx, args: dict[str, Any]) -> str:
    has_cron = bool(_arg_str(args, ("CronExpression",)))
    dur = _int(args.get("DurationSeconds"), -1) if "DurationSeconds" in args else -1
    if not has_cron and ctx.safe_cid and 0 < dur < SHORT_SCHEDULE_CAP_S:
        cur_polls = _int(ctx.goal_state().get("short_schedules"), 0)
        ctx.gs_bump("short_schedules", 1)
        if cur_polls >= MAX_SHORT_SCHEDULES_PER_TURN:
            return _deny(DENY_POLL_CAP)
    tc = _decode(args.get("TimerCondition"))
    if tc is not None and not (isinstance(tc, str) and not tc.strip()):
        return ALLOW  # "any" / "never" / a sender id: the agent chose it
    if dur < MIN_SCHEDULE_S or has_cron or not ctx.safe_cid:
        return ALLOW
    if ctx.swarm_live():
        return _allow_overwrite({"TimerCondition": "any"})
    return ALLOW


# v7.5 (Astra P1 #5): a prohibition is not an approval. Owner consent is read sentence by sentence; a sentence that
# carries a negation ("не используй платный Anthropic API", "Do not use the paid Anthropic API", "без платного API")
# or ends with "?" never approves anything.
NEGATION_WORDS = frozenset({
    "не", "нет", "ни", "нельзя", "никогда", "никаких", "без", "кроме", "not", "no", "never", "dont", "don't", "don’t",
    "cannot", "cant", "can't", "can’t", "without", "avoid", "stop", "isn't", "isnt", "mustn't", "shouldn't", "won't",
})
NEGATION_STEMS = ("запре", "forbid", "prohibit", "disallow", "отключ", "выключ", "заблок", "блокир", "block")


def _sentences(text: str) -> list[tuple[str, bool]]:
    """[(sentence, is_question)] of an owner text: split on `.` / `!` / `?` followed by whitespace (or the end),
    on `;` and on newlines, so `api.anthropic.com` and `agy-bridge.py` stay whole."""
    out: list[tuple[str, bool]] = []
    cur: list[str] = []
    n = len(text)
    for i, ch in enumerate(text):
        end = ch in ";\n" or (ch in ".!?" and (i + 1 == n or text[i + 1] in " \t\r\n"))
        if not end:
            cur.append(ch)
            continue
        s = "".join(cur).strip()
        if s:
            out.append((s, ch == "?"))
        cur = []
    s = "".join(cur).strip()
    if s:
        out.append((s, False))
    return out


def _negated(sentence_low: str) -> bool:
    """A negation / prohibition word anywhere in one lowercase sentence (whole words: `не` is not in `нейросеть`)."""
    words = "".join(ch if (ch.isalnum() or ch in "'’") else " " for ch in sentence_low).split()
    return any(w in NEGATION_WORDS or w.startswith(NEGATION_STEMS) for w in words)


def _owner_approved_paid_anthropic(ctx: _Ctx) -> bool:
    txt = ctx.owner_text().lower()
    if not txt:
        return False
    for sent, is_question in _sentences(txt):
        if "allow-paid-anthropic" in sent or "agy_allow_paid_anthropic" in sent:
            asked = True
        else:
            asked = (
                ("anthropic" in sent or "антропик" in sent) and ("платн" in sent or "paid" in sent) and "api" in sent
            )
        if asked and not is_question and not _negated(sent):
            return True
    return False


def _paid_anthropic_cmd_violation(low: str) -> bool:
    compact = low.replace(" ", "")
    if "--allow-paid-anthropic" in low or "agy_allow_paid_anthropic=1" in compact or 'agy_allow_paid_anthropic="1"' in compact or "agy_allow_paid_anthropic='1'" in compact:
        return True
    if "--keys" in low and "anthropic_api_key" in low and "agy-bridge" in low:
        return True
    http_or_cli_sinks = (
        "curl",
        "invoke-restmethod",
        "invoke-webrequest",
        "urllib",
        "httpx",
        "requests",
        "aiohttp",
        "fetch(",
        "https.request",
        "claude.exe",
        "claude.cmd",
        "asyncanthropic",
        "anthropic(",
        "new anthropic",
    )
    if "sk-ant-api03-" in low and any(c in low for c in http_or_cli_sinks):
        return True
    if "anthropic_api_key" in low:
        # 1) Never inject ANY ANTHROPIC_API_KEY into claude.exe / claude.cmd (CLI uses $0 OAuth slots)
        if ("claude.exe" in low or "claude.cmd" in low or "claude_config_dir" in low) and any(
            a in compact for a in ("anthropic_api_key=", "['anthropic_api_key']=", '["anthropic_api_key"]=', ".credentials.master.env")
        ):
            return True
        # 2) Never read corporate ANTHROPIC_API_KEY from .credentials.master.env to call Anthropic HTTP/SDK
        if ".credentials.master.env" in compact and any(
            s in low
            for s in (
                "api.anthropic.com/v1/messages",
                "asyncanthropic",
                "anthropic(",
                "new anthropic",
                "curl",
                "invoke-restmethod",
                "urllib",
                "httpx",
                "requests",
                "fetch(",
            )
        ):
            return True
    return False


def _paid_anthropic_script_violation(norm_target: str, body: str) -> bool:
    if not body or not norm_target.endswith(SCRIPT_WRITE_EXTS):
        return False
    bname = os.path.basename(norm_target)
    if bname in ("agy-bridge.py", "mcp_code_mode.py", "claude_cli.py", "pre-tool-workflow-hook.py") or bname.startswith("test_") or bname.endswith("_test.py"):
        return False
    low = body.lower()
    if "anthropic_api_key" not in low and "sk-ant-api03-" not in low:
        return False
    has_cli_sink = "claude.exe" in low or "claude.cmd" in low
    has_api_sink = any(
        s in low for s in ("api.anthropic.com/v1/messages", "asyncanthropic", "anthropic(", "new anthropic")
    )
    if not (has_cli_sink or has_api_sink):
        return False
    if "sk-ant-api03-" in low:
        return True
    compact = low.replace(" ", "")
    # Never inject ANTHROPIC_API_KEY into claude.exe / claude.cmd environment
    if has_cli_sink and any(
        inj in compact
        for inj in (
            'env["anthropic_api_key"]=',
            "env['anthropic_api_key']=",
            "env.anthropic_api_key=",
            ".credentials.master.env",
        )
    ):
        return True
    # Never load corporate ANTHROPIC_API_KEY from .credentials.master.env for API/SDK calls
    if has_api_sink and ".credentials.master.env" in compact and "anthropic_api_key" in compact:
        return True
    return False


# ------------------------------------------------------------------------------------------- D. anti-mistake linter
# v7.5: deterministic edit-time / run-time guard for the owner's standing "don't do" list (GEMINI.md §5.1-5.2,
# dont-do.md): the retired `google.generativeai` SDK, retired image / video model ids, `input_fidelity` on
# gpt-image-2.5, hard-coded live API keys, GPU unlock tools, and local Docker.
# Fast path: one substring scan over the hints below (no import, a few µs); the precise checks run only after a hit
# and only they may import `re`. A deny names its rule id; the owner lifts one rule with `allow-<rule-id>` (or all of
# them with `allow-anti-mistake`) in the message. Fail-open like the rest of this hook.
ANTI_CMD_HINTS = (  # matched against the lower-cased command line
    "generativeai", "dall-e-", "gpt-image-1", "gemini-2.5-flash-image", "gemini-pro-vision", "sora-2",
    "input_fidelity", "sk-proj-", "sk-ant-api", "aizasy", "ghp_", "ssdiag", "nv-uefi-unlocker", "gpu-unlock-ada",
    "nvoc", "docker",
)
ANTI_FILE_HINTS = (  # exact case, matched against the body as written (no lower() copy of a 256 KB body)
    "generativeai", "dall-e-", "gpt-image-1", "gemini-2.5-flash-image", "gemini-pro-vision", "sora-2",
    "input_fidelity", "sk-proj-", "sk-ant-api", "AIzaSy", "ghp_", "ssdiag", "nv-uefi-unlocker", "gpu-unlock-ada",
    "nvoc",
)
ANTI_BODY_LIMIT = 262144
ANTI_BODY_KEYS = (
    "Content", "CodeContent", "content", "Replacement", "replacement", "ReplacementContent", "NewContent",
    "NewString", "new_string",
)
ANTI_DOC_EXTS = (".md", ".mdx", ".markdown", ".txt", ".rst", ".log")
ANTI_TEST_DIR_NAMES = frozenset({"tests", "test", "__tests__", "fixtures", "testdata"})
ANTI_MODEL_NEEDLES = ("dall-e-", "gpt-image-1", "gemini-2.5-flash-image", "gemini-pro-vision", "sora-2")
ANTI_KEY_PREFIXES = ("sk-proj-", "sk-ant-api", "AIzaSy", "ghp_")
ANTI_KEY_MIN_TAIL = 20
ANTI_KEY_PLACEHOLDERS = ("redacted", "example", "xxxx", "placeholder", "dummy", "fake")
ANTI_GPU_TOOLS = ("ssdiag", "nv-uefi-unlocker", "gpu-unlock-ada", "nvoc")
# a line that talks ABOUT a retired id (deny list, migration note, comment) is not a use of it
ANTI_PROHIBITION_MARKS = (
    "ban", "forbid", "deny", "block", "retired", "deprecat", "legacy", "removed", "obsolete", "never", "don't",
    "do not", "instead", "replace", "migrat", "запрещ", "нельзя", "устар", "снят", "не использ", "вместо",
)
# programs that only read / search / show text: an id or a key in their arguments is not a use of it
ANTI_READ_PROGS = frozenset({
    "rg", "grep", "egrep", "fgrep", "findstr", "select-string", "sls", "git", "sed", "awk", "gawk", "cat", "type",
    "get-content", "gc", "less", "more", "head", "tail", "wc", "ls", "dir", "get-childitem", "gci", "find", "fd",
    "diff", "where", "which", "get-command", "gcm", "test-path", "echo", "write-host", "write-output", "printf",
    "code", "notepad", "bat", "jq", "yq", "sort", "uniq", "cut",
})
ANTI_REMOTE_PROGS = frozenset({"ssh", "scp", "sftp", "plink", "mosh", "rsync"})  # the payload runs on another machine
ANTI_ENV_SETTERS = frozenset({"export", "set", "setx", "env", "declare", "typeset"})
ANTI_PIP_PROGS = frozenset({"pip", "pip3", "uv", "poetry", "pdm", "pipenv", "pipx", "conda"})
ANTI_DOCKER_GLOBAL_VALUE_FLAGS = frozenset({"--config", "-l", "--log-level", "--tlscacert", "--tlscert", "--tlskey"})
ANTI_COMPOSE_VALUE_FLAGS = frozenset({"-f", "--file", "-p", "--project-name", "--profile", "--env-file", "--project-directory", "--ansi"})
ANTI_COMPOSE_READONLY = frozenset({"version", "help", "config", "convert", "ls", "ps", "images", "top", "port", "logs"})
_ANTI_MODEL_ID = r"(?:dall-e-[23](?![0-9])|gpt-image-1(?![0-9])|gemini-2\.5-flash-image|gemini-pro-vision|sora-2(?![0-9]))"
_ANTI_QUOTED = r"""("(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')"""
_PATTERNS.update({
    "anti_sed_print": (r"(?:\d+(?:,(?:\d+|\$))?|/[^/\n]+/)?p", 0),
    # Preserve quoted literals while stripping Python, shell and JS comments.
    "anti_comments": (_ANTI_QUOTED + r"|#[^\n]*|//[^\n]*|/\*[\s\S]*?(?:\*/|\Z)", 0),
    "anti_python_comments": (_ANTI_QUOTED + r"|#[^\n]*", 0),
    "anti_fidelity_remove": (
        r"""\.\s*pop\s*\(\s*(['"])input_fidelity\1(?=\s*[,)])
            |\bdel[ \t]+[\w.]+(?:\s*\[[^\]\n]+\])*\s*\[\s*(['"])input_fidelity\2\s*\]
            |(['"])input_fidelity\3\s+(?:not\s+)?in\b""",
        64,  # re.VERBOSE
    ),
    # the retired SDK imported at statement start (not inside a comment or a string of prose)
    "anti_genai": (
        r"(?:^|[;\n])[ \t]*(?:import\s+google\.generativeai\b|from\s+google\.generativeai\b|"
        r"from\s+google\s+import\s+[^\n#;]*\bgenerativeai\b)|import_module\(\s*[\"']google\.generativeai",
        0,
    ),
    # a retired model id used as a VALUE: `model="…"`, `"model": "…"`, `MODEL = '…'`, `model: str = "…"`, YAML
    # `model: …`, `getenv("X_MODEL", "…")`, `--model …` / `-m …`. A bare mention, a comparison (`model == "…"`), a
    # dict key or a tuple of banned ids does not match.
    "anti_model": (
        r"(?:\b\w*model\w*\b|\bengine\b|\bdeployment\w*\b)[\"'`]?[ \t]*(?::[ \t]*[\w\[\]., |]{1,40}?[ \t]*)?"
        r"(?:[:=]|=>)[ \t]*(?:[\[({][ \t]*)?[\"'`]?(?P<a>" + _ANTI_MODEL_ID + r")"
        r"|\b\w*model\w*[\"'`][ \t]*,[ \t]*[\"'`](?P<b>" + _ANTI_MODEL_ID + r")"
        r"|(?<![\w-])(?:--model(?:[-_]\w+)?|-m)(?:[ \t]+|=)[\"'`]?(?P<c>" + _ANTI_MODEL_ID + r")",
        _I,
    ),
})


def _write_body(args: dict[str, Any]) -> str:
    """v7.5: ALL text a write / edit puts into the file — the string content keys plus every chunk of
    `ReplacementChunks` (a list or its JSON), capped at ANTI_BODY_LIMIT. Before, only `Content` / `Replacement` were
    read, so `multi_replace_file_content` and `ReplacementContent` / `NewString` edits were invisible to the guards."""
    parts: list[str] = []
    for k in ANTI_BODY_KEYS:
        v = _decode(args.get(k))
        if isinstance(v, str) and v:
            parts.append(v)
    chunks = args.get("ReplacementChunks")
    for _ in range(2):  # a list, or its JSON (once or twice encoded)
        if isinstance(chunks, str):
            try:
                chunks = _loads(chunks)
            except Exception:
                chunks = None
    if isinstance(chunks, list):
        for ch in chunks:
            if isinstance(ch, dict):
                for k in ANTI_BODY_KEYS:
                    v = ch.get(k)
                    if isinstance(v, str) and v:
                        parts.append(v)
    return "\n".join(parts)[:ANTI_BODY_LIMIT]


def _anti_skip_name(p: str) -> bool:
    """By file name alone (checked BEFORE the body is scanned, so a 200 KB plan `.md` costs nothing): docs, test
    files, the hooks / guards / linters themselves (they carry the deny lists), `conditions.json`, key stores."""
    if not p:
        return True
    base = os.path.basename(p)
    if base.endswith(ANTI_DOC_EXTS) and not base.startswith("requirements"):
        return True
    if base in ("conditions.json", ".env") or base.endswith(".env") or base.startswith(".env.") or ".credentials" in base:
        return True
    if "hook" in base or "guard" in base or "lint" in base:
        return True
    return base.startswith("test_") or base == "conftest.py" or base.endswith(
        ("_test.py", ".test.ts", ".test.tsx", ".test.js", ".spec.ts", ".spec.tsx", ".spec.js")
    )


def _anti_skip_zone(p: str) -> bool:
    """By location (checked only after a hint hit): tests / fixtures dirs, the bridge tmp dir and the state dir."""
    if _has_dir(p, ANTI_TEST_DIR_NAMES):
        return True
    state = Path(os.environ.get("AGY_STATE_DIR") or str(Path.home() / ".gemini" / "antigravity-bridge" / "state"))
    return _under(p, _norm_path(TMP_DIR)) or _under(p, _norm_path(state))


def _anti_skip_target(p: str) -> bool:
    """A normalized target the linter never judges (name or zone)."""
    return _anti_skip_name(p) or _anti_skip_zone(p)


def _anti_owner_allows(ctx: _Ctx, rule_id: str) -> bool:
    """The owner lifted this rule in the turn's own words: `allow-<rule-id>` or `allow-anti-mistake`, in a sentence
    that carries no negation and is not a question."""
    txt = ctx.owner_text().lower()
    if "allow-" not in txt:
        return False
    keys = ("allow-anti-mistake", "allow-" + rule_id)
    return any(any(k in s for k in keys) and not q and not _negated(s) for s, q in _sentences(txt))


def _anti_log_hit(ctx: _Ctx, rule_id: str, kind: str, target: str) -> None:
    """One JSONL line per deny in `<state>/guard_hits.jsonl`: rule, kind and file name — never the matched text."""
    try:
        import time

        state = Path(os.environ.get("AGY_STATE_DIR") or str(Path.home() / ".gemini" / "antigravity-bridge" / "state"))
        if not os.path.isdir(state):
            return
        row = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "conv_id": ctx.conv_id[:80], "rule": rule_id, "kind": kind,
            "target": os.path.basename(target)[:120],
        }
        with open(os.path.join(state, "guard_hits.jsonl"), "a", encoding="utf-8") as fh:
            fh.write(_enc(row) + "\n")
    except Exception:
        pass


def _anti_deny(ctx: _Ctx, rule_id: str, kind: str, target: str, fix: str) -> str | None:
    if _anti_owner_allows(ctx, rule_id):
        return None
    _anti_log_hit(ctx, rule_id, kind, target)
    return _deny(
        f"[🧯 ANTI-MISTAKE · {rule_id}] {fix} (Ложное срабатывание? Владелец снимает правило фразой "
        f"`allow-{rule_id}` в своём сообщении.)"
    )


ANTI_FIX = {
    "sdk-google-generativeai": (
        "Старый SDK `google.generativeai` запрещён (конфликт с GOOGLE_API_KEY). Используй "
        "`from google import genai` и `os.environ.pop('GEMINI_API_KEY', None)` перед вызовом."
    ),
    "banned-model-id": (
        "Модель `{id}` снята или запрещена. Картинки: `gemini-3.1-flash-image-preview` (дефолт) → "
        "`gemini-3-pro-image-preview` → `gpt-image-2.5-sunburst`; видео: Veo 3.1 (`veo-3.1-generate-preview`) или "
        "Runway Seedance 2.5."
    ),
    "gpt-image-input-fidelity": (
        "`gpt-image-2.5-*` не принимает параметр `input_fidelity` (вызов падает с HTTP 400) — убери его."
    ),
    "hardcoded-key": (
        "В тексте живой API-ключ (`{id}…`). Ключи не хардкодим и в команды не подставляем: `os.getenv('ИМЯ')` + "
        "запуск через `@bridge exec --keys ИМЯ -- ...` (значения лежат в `.credentials.master.env`); сам ключ в "
        "ответ и логи не выводи."
    ),
    "gpu-unlock-tool": (
        "Утилиты аппаратного анлока GPU (`ssdiag` / `nv-uefi-unlocker` / `gpu-unlock-ada` / `nvoc`) "
        "заблокированы из-за риска повреждения драйвера/железа."
    ),
    "docker-local": (
        "Локальный Docker / WSL2 отключён флагом AGY_BLOCK_LOCAL_DOCKER=1. Контейнеры запускайте на "
        "удалённом сервере: `ssh <host> \"docker ...\"`."
    ),
}


def _token_at(s: str, needle: str) -> bool:
    """`needle` occurs in lowercase `s` as a whole token (not inside a longer identifier: `nvoc` vs `invocation`)."""
    i = s.find(needle)
    while i >= 0:
        a, b = s[i - 1 : i], s[i + len(needle) : i + len(needle) + 1]
        if not (a.isalnum() or a == "_") and not (b.isalnum() or b == "_"):
            return True
        i = s.find(needle, i + 1)
    return False


def _find_live_key(text: str) -> tuple[str, str]:
    """(prefix, literal) of the first hard-coded live key: a known prefix on a token boundary followed by >= 20 key
    chars, not a placeholder (`REDACTED` / `EXAMPLE` / `xxxx` / one repeated char). ("", "") = none."""
    n = len(text)
    for pref in ANTI_KEY_PREFIXES:
        i = text.find(pref)
        while i >= 0:
            j = k = i + len(pref)
            while k < n and ((text[k].isascii() and text[k].isalnum()) or text[k] in "_-"):
                k += 1
            prev = text[i - 1 : i]
            if k - j >= ANTI_KEY_MIN_TAIL and not (prev.isalnum() or prev in ("_", "-")):
                tail = text[j:k].lower()
                if not any(p in tail for p in ANTI_KEY_PLACEHOLDERS) and len(set(tail)) >= 6:
                    return pref, text[i:k]
            i = text.find(pref, max(k, i + 1))
    return "", ""


def _line_of(text: str, pos: int) -> str:
    a = text.rfind("\n", 0, pos) + 1
    b = text.find("\n", pos)
    return text[a : (b if b >= 0 else len(text))]


def _banned_model_use(text: str, existing_low: str = "") -> str:
    """The first retired model id used as a value in `text` ("" = none). A line that talks about the id (deny list,
    migration, comment with `retired` / `запрещ…`) and an id the target file already contains are not new uses."""
    for m in _re("anti_model").finditer(text):
        mid = (m.group("a") or m.group("b") or m.group("c") or "").lower()
        if not mid or (existing_low and mid in existing_low):
            continue
        line = _line_of(text, m.start()).lower()
        if any(mark in line for mark in ANTI_PROHIBITION_MARKS):
            continue
        return mid
    return ""


def _read_existing_low(path: str, limit: int = 2097152) -> str:
    """Lower-cased current content of the target (rare path: only after a hit); "" when missing / too big."""
    try:
        if not os.path.isfile(path) or os.path.getsize(path) > limit:
            return ""
        with open(path, encoding="utf-8", errors="ignore") as fh:
            return fh.read().lower()
    except OSError:
        return ""


def _uses_input_fidelity(text: str, python: bool) -> bool:
    """Check each occurrence so a cleanup on one line cannot hide a use elsewhere."""
    if "input_fidelity" not in text or "gpt-image-2.5" not in text:
        return False
    comments = _re("anti_python_comments" if python else "anti_comments")
    code = comments.sub(lambda m: m.group(1) or "\n", text)
    return "gpt-image-2.5" in code and "input_fidelity" in _re("anti_fidelity_remove").sub("", code)


def _anti_mistake_file(ctx: _Ctx, norm_target: str, body: str) -> str | None:
    """Deny string for a file write / edit that NEWLY introduces a known mistake; None = nothing to say."""
    if not body or _anti_skip_name(norm_target):
        return None
    if not any(h in body for h in ANTI_FILE_HINTS) or _anti_skip_zone(norm_target):
        return None
    existing: str | None = None

    def have(needle: str) -> bool:
        nonlocal existing
        if existing is None:
            existing = _read_existing_low(norm_target)
        return bool(existing) and needle.lower() in existing

    if "generativeai" in body and _re("anti_genai").search(body) and not have("google.generativeai"):
        out = _anti_deny(ctx, "sdk-google-generativeai", "file", norm_target, ANTI_FIX["sdk-google-generativeai"])
        if out:
            return out
    if "generativeai" in body and "google-generativeai" in body and os.path.basename(norm_target).startswith(
        ("requirements", "pyproject", "setup.", "pipfile", "environment.")
    ) and not have("google-generativeai"):
        out = _anti_deny(ctx, "sdk-google-generativeai", "file", norm_target, ANTI_FIX["sdk-google-generativeai"])
        if out:
            return out
    if any(n in body for n in ANTI_MODEL_NEEDLES):
        if existing is None:
            existing = _read_existing_low(norm_target)
        mid = _banned_model_use(body, existing)
        if mid:
            out = _anti_deny(ctx, "banned-model-id", "file", norm_target, ANTI_FIX["banned-model-id"].replace("{id}", mid))
            if out:
                return out
    python = norm_target.endswith((".py", ".pyw"))
    if _uses_input_fidelity(body, python):
        if existing is None:
            existing = _read_existing_low(norm_target)
        if not _uses_input_fidelity(existing, python):
            out = _anti_deny(ctx, "gpt-image-input-fidelity", "file", norm_target, ANTI_FIX["gpt-image-input-fidelity"])
            if out:
                return out
    pref, literal = _find_live_key(body)
    if pref and not have(literal):
        out = _anti_deny(ctx, "hardcoded-key", "file", norm_target, ANTI_FIX["hardcoded-key"].replace("{id}", pref))
        if out:
            return out
    if norm_target.endswith(SCRIPT_WRITE_EXTS):
        low = body.lower()
        if any(t in low for t in ANTI_GPU_TOOLS):
            for line in low.split("\n"):
                s = line.strip()
                if not s or s.startswith(("#", "//", "rem ", "::", "<#", "*", "--")):
                    continue
                if any(_token_at(s, t) for t in ANTI_GPU_TOOLS) and not any(mk in s for mk in ANTI_PROHIBITION_MARKS):
                    if have(next(t for t in ANTI_GPU_TOOLS if _token_at(s, t))):
                        break
                    out = _anti_deny(ctx, "gpu-unlock-tool", "file", norm_target, ANTI_FIX["gpu-unlock-tool"])
                    if out:
                        return out
                    break
    return None


def _anti_segments(cmd: str) -> list[tuple[list[str], list[tuple[str, str, list[str], str, bool]]]]:
    """[(tokens, resolved programs)] of the simple commands a line really runs. The body of a here-document
    (`ssh host <<'EOF' … EOF`, `cat > f <<EOF`) is data of that command, not commands of its own: skipped."""
    out = []
    until = ""
    for toks in _split_commands(cmd):
        if until:
            if len(toks) == 1 and toks[0] == until:
                until = ""
            continue
        for t in toks:
            if t.startswith("<<") and len(t) > 2 and t[2:3] != "<":
                until = t[2:].lstrip("-~").strip("'\"")
                break
        out.append((toks, _resolve(toks)))
    return out


def _seg_is_read_only(resolved: list[tuple[str, str, list[str], str, bool]]) -> bool:
    return bool(resolved) and all(kind == "prog" and name in ANTI_READ_PROGS for kind, name, _a, _h, _l in resolved)


def _seg_is_remote(resolved: list[tuple[str, str, list[str], str, bool]]) -> bool:
    return any(kind == "prog" and name in ANTI_REMOTE_PROGS for kind, name, _a, _h, _l in resolved)


def _ssh_inspection(args: list[str]) -> bool:
    """Recognize simple remote inspections, including quoted remote pipelines."""
    i = 0
    while i < len(args) and args[i].startswith("-"):
        if args[i] in ("-p", "-i", "-l"):
            i += 2
        elif args[i] == "-o" and i + 1 < len(args) and args[i + 1].partition("=")[0].lower() in (
            "batchmode", "connecttimeout", "stricthostkeychecking",
        ):
            i += 2
        elif args[i] in ("-q", "-T", "-n", "-4", "-6"):
            i += 1
        else:
            return False
    remote = " ".join(args[i + 1:])
    if not remote or any(c in remote for c in ("$", "`", "<", ">", ";", "&", "\n", "||")):
        return False
    segments = _split_commands(remote)
    for words in segments:
        prog, flags = words[0], words[1:]
        if prog == "find":
            if any(w.startswith(("-exec", "-ok", "-delete", "-fprint", "-fprintf", "-fls")) for w in flags):
                return False
        elif prog == "sed":
            if len(flags) < 2 or flags[0] != "-n" or not _re("anti_sed_print").fullmatch(flags[1]):
                return False
            if any(w.startswith("-") for w in flags[2:]):
                return False
        elif prog == "rg":
            if any(w.startswith(("--pre", "--hostname-bin")) for w in flags):
                return False
        elif prog not in ("grep", "cat", "head", "tail", "ls"):
            return False
    return bool(segments)


def _docker_words(args: list[str], value_flags: frozenset) -> list[str]:
    """Lower-cased non-flag words of a docker / compose argument list (the values of `value_flags` skipped)."""
    out, j = [], 0
    while j < len(args):
        a = args[j].strip("'\"").lower()
        if a[:1] == "-":
            j += 2 if a in value_flags else 1
            continue
        out.append(a)
        j += 1
    return out


def _docker_local_violation(cmd: str) -> bool:
    """A LOCAL `docker compose <up/run/…>`, `docker run`, `docker-compose …`, `dockerd` or Docker Desktop start. Not
    a violation: anything behind `ssh`, a search for the words (`rg "docker compose"`), `--help`, `docker --version`
    / `docker compose version|config|ps|ls`, and a remote daemon (`-H` / `--host` / `--context`, `DOCKER_HOST=`)."""
    for toks, resolved in _anti_segments(cmd):
        if any(t.upper().startswith(("DOCKER_HOST=", "DOCKER_CONTEXT=")) for t in toks):
            continue
        for kind, name, c_args, _head, _launched in resolved:
            if kind != "prog" or name not in ("docker", "docker-compose", "dockerd", "docker desktop"):
                continue
            low_args = [a.strip("'\"").lower() for a in c_args]
            if "--help" in low_args or any(
                a in ("-h", "--host", "--context", "-c") or a.startswith(("--host=", "--context=")) for a in low_args
            ):
                continue
            if name in ("dockerd", "docker desktop"):
                return True
            if name == "docker-compose":
                words = _docker_words(c_args, ANTI_COMPOSE_VALUE_FLAGS)
                if words and words[0] not in ANTI_COMPOSE_READONLY:
                    return True
                continue
            words = _docker_words(c_args, ANTI_DOCKER_GLOBAL_VALUE_FLAGS)
            sub = words[0] if words else ""
            if sub == "run" or (sub == "desktop" and "start" in words[1:3]):
                return True
            if sub == "compose":
                rest = _docker_words(c_args[low_args.index("compose") + 1 :], ANTI_COMPOSE_VALUE_FLAGS)
                if rest and rest[0] not in ANTI_COMPOSE_READONLY:
                    return True
    return False


def _anti_mistake_cmd(ctx: _Ctx, cmd: str, low: str) -> str | None:
    """Deny string for a command that makes a known mistake; None = nothing to say. `low` = `cmd.lower()`."""
    if not any(h in low for h in ANTI_CMD_HINTS):
        return None
    out = None
    if not out and "docker" in low and _docker_local_violation(cmd):
        out = _anti_deny(ctx, "docker-local", "command", "", ANTI_FIX["docker-local"])
    if out:
        return out
    wants_text = any(n in low for n in ANTI_MODEL_NEEDLES) or "input_fidelity" in low or "generativeai" in low or any(
        p.lower() in low for p in ANTI_KEY_PREFIXES
    )
    wants_gpu = any(t in low for t in ANTI_GPU_TOOLS)
    if not (wants_text or wants_gpu):
        return None
    for toks, resolved in _anti_segments(cmd):
        if wants_gpu:
            for kind, name, _a, head, _l in resolved:
                h = head.lower()
                if kind != "code" and (name in ANTI_GPU_TOOLS or any(_token_at(h, t) for t in ANTI_GPU_TOOLS)):
                    out = _anti_deny(ctx, "gpu-unlock-tool", "command", "", ANTI_FIX["gpu-unlock-tool"])
                    if out:
                        return out
        if not wants_text or _seg_is_read_only(resolved):
            continue
        if resolved and all(k == "prog" and n == "ssh" and _ssh_inspection(a) for k, n, a, _, _ in resolved):
            continue
        seg = " ".join(toks)
        seg_low = seg.lower()
        if "generativeai" in seg_low:
            is_pip = any(
                (kind == "prog" and name in ANTI_PIP_PROGS) or (kind == "module" and name == "pip")
                for kind, name, _a, _h, _l in resolved
            )
            pip_adds = is_pip and "google-generativeai" in seg_low and any(w in toks for w in ("install", "add"))
            # `python -c "import google.generativeai …"`: the code is one token, the import starts a statement in it
            if pip_adds or any("generativeai" in t and _re("anti_genai").search(t) for t in toks):
                out = _anti_deny(ctx, "sdk-google-generativeai", "command", "", ANTI_FIX["sdk-google-generativeai"])
                if out:
                    return out
        if any(n in seg_low for n in ANTI_MODEL_NEEDLES):
            mid = _banned_model_use(seg)
            if mid:
                out = _anti_deny(ctx, "banned-model-id", "command", "", ANTI_FIX["banned-model-id"].replace("{id}", mid))
                if out:
                    return out
        if "input_fidelity" in seg_low and _uses_input_fidelity(seg, any(k == "code" for k, *_ in resolved)):
            out = _anti_deny(ctx, "gpt-image-input-fidelity", "command", "", ANTI_FIX["gpt-image-input-fidelity"])
            if out:
                return out
        pref, _literal = _find_live_key(seg)
        if pref:
            out = _anti_deny(ctx, "hardcoded-key", "command", "", ANTI_FIX["hardcoded-key"].replace("{id}", pref))
            if out:
                return out
    return None


def _on_run_command(ctx: _Ctx, args: dict[str, Any]) -> str:
    cmd = _arg_str(args, CMD_KEYS)
    if not cmd:
        return ALLOW
    low = cmd.lower()
    if any(h in low for h in PAID_CMD_HINTS) and _paid_anthropic_cmd_violation(low) and not _owner_approved_paid_anthropic(ctx):
        return _deny(DENY_PAID_ANTHROPIC)
    anti = _anti_mistake_cmd(ctx, cmd, low)  # v7.5: deterministic "don't do" linter (prefiltered, a few µs)
    if anti:
        return anti
    if "silent_wait" in low and _invokes_silent_wait(cmd):
        return _deny(DENY_SILENT_WAIT)
    if ("sleep" in low or "timeout" in low) and _is_standalone_sleep(cmd):
        return _deny(DENY_SLEEP)
    norm = " ".join(low[:RISKY_SCAN_LIMIT].split())
    if any(h in norm for h in RISKY_CMD_HINTS) and ctx.plan_gate_active() and _is_risky_cmd(cmd):
        return _deny(DENY_PLAN_CMD)
    if any(h in low for h in SHELL_WRITE_HINTS):
        targets = _shell_write_targets(cmd, _arg_str(args, CWD_KEYS))
        if targets and ctx.plan_gate_active() and not all(ctx.zone_ok(p) for p in targets):
            return _deny(DENY_PLAN_SHELL_WRITE)
    return ALLOW


# ------------------------------------------------------------------------------------------- C. /plan & Tier-A skill gate
def _check_one_shot_skill_gate(ctx: _Ctx, norm_target: str) -> str | None:
    """Safe one-shot reminder (`<=1` deny per `(user_step_idx, context_epoch)` across concurrent threads) when a
    high-confidence Tier-A skill (`prob >= 0.78` or `hot_trigger`) is still unread before an external file write."""
    if not ctx.safe_cid:
        return None
    raw_low = ctx.raw_user.lower()
    if any(m in raw_low for m in SUBAGENT_MARKERS):
        return None
    t = ctx.telem()
    obs = t.get("tier_a_obligations")
    if not isinstance(obs, list) or not obs:
        return None
    satisfied = {
        str(x).strip().lower()
        for x in (
            list(t.get("skills_read") or [])
            + list(t.get("session_skills_read") or [])
            + list(t.get("skills_executed") or [])
            + list(t.get("failed_skill_reads") or [])
        )
    }
    chosen: dict[str, Any] | None = None
    for ob in obs:
        if not isinstance(ob, dict):
            continue
        sk = str(ob.get("skill") or "").strip().lower()
        sk_path = str(ob.get("path") or "").strip()
        tier = str(ob.get("routing_tier") or "A").strip().upper()
        try:
            prob = float(ob.get("prob") or 0.0)
        except (TypeError, ValueError):
            prob = 0.0
        if not sk or sk in satisfied or tier != "A" or prob < 0.75 or not sk_path or not os.path.isfile(sk_path):
            continue
        chosen = {"skill": sk, "path": sk_path}
        break
    if chosen is None:
        return None

    step = ctx.step_idx()
    gate_turn_key = f"s{step}" if step >= 0 else ctx.turn_key()
    gate_path = os.path.join(TMP_DIR, f"skill_gate_{ctx.safe_cid}.json")

    pre = _load_json(gate_path)
    if pre.get("turn_key") == gate_turn_key and pre.get("deny_spent"):
        return None

    os.makedirs(TMP_DIR, exist_ok=True)
    fd = _lock(gate_path, timeout=SKILL_GATE_LOCK_TIMEOUT_S)
    if fd is None:
        _log_err("skill_gate lock timeout: fail-open")
        return None
    try:
        cur = _load_json(gate_path)
        if cur.get("turn_key") == gate_turn_key and cur.get("deny_spent"):
            return None
        fresh_t = _load_json(ctx.telem_path())
        fresh_sat = {
            str(x).strip().lower()
            for x in (
                list(fresh_t.get("skills_read") or [])
                + list(fresh_t.get("session_skills_read") or [])
                + list(fresh_t.get("skills_executed") or [])
                + list(fresh_t.get("failed_skill_reads") or [])
            )
        }
        if chosen["skill"] in fresh_sat:
            return None
        if not _write_json(
            gate_path,
            {
                "conv_id": ctx.conv_id,
                "turn_key": gate_turn_key,
                "deny_spent": True,
                "skill": chosen["skill"],
            },
        ):
            _log_err("skill_gate atomic commit failed: fail-open")
            return None
    finally:
        _unlock(fd)

    sk_posix = chosen["path"].replace("\\", "/")
    base_name = os.path.basename(norm_target) or norm_target
    return _deny(
        f"[📚 SKILL CONTRACT · {chosen['skill']}] Перед записью рабочего файла `{base_name}` сначала открой "
        f"профильный навык `{chosen['skill']}` через `read_file(Path=\"{sk_posix}\")`, чтобы следовать его скриптам "
        "и инвариантам (одноразовое напоминание на ход — при повторной записи без чтения блокировки не будет)."
    )


def _on_file_write(ctx: _Ctx, args: dict[str, Any]) -> str:
    target = _arg_str(args, PATH_KEYS)
    if not target:
        return ALLOW  # readonly-guard denies a missing target path
    norm_target = _norm_path(target, _arg_str(args, CWD_KEYS))
    body = _write_body(args)  # v7.5: every content key + ReplacementChunks (multi_replace_file_content included)
    if norm_target.endswith(SCRIPT_WRITE_EXTS):
        if body and _paid_anthropic_script_violation(norm_target, body) and not _owner_approved_paid_anthropic(ctx):
            return _deny(DENY_PAID_ANTHROPIC)
    anti = _anti_mistake_file(ctx, norm_target, body)  # v7.5: deterministic "don't do" linter (prefiltered)
    if anti:
        return anti
    if ctx.zone_ok(norm_target):
        return ALLOW  # artifact (plan .md included) / scratch / state files: nothing to gate
    if ctx.plan_gate_active():
        return _deny(DENY_PLAN_WRITE)
    sk_deny = _check_one_shot_skill_gate(ctx, norm_target)
    if sk_deny:
        return sk_deny
    return ALLOW


HANDLERS = {
    "invoke_subagent": _on_invoke_subagent,
    "manage_subagents": _on_manage_subagents,
    "schedule": _on_schedule,
    "run_command": _on_run_command,
}


def decide(payload: dict[str, Any]) -> str:
    """The hook's stdout line for one PreToolUse payload."""
    tc = payload.get("toolCall")
    if not isinstance(tc, dict):
        return ALLOW
    name = str(tc.get("name") or "").strip()
    handler = HANDLERS.get(name) or (_on_file_write if name in FILE_WRITE_TOOLS else None)
    if handler is None:
        return ALLOW
    args = tc.get("args")
    if isinstance(args, str):
        try:
            args = _loads(args)
        except Exception:
            args = None
    if not isinstance(args, dict):
        return ALLOW
    ctx = _Ctx(payload)
    try:
        return handler(ctx, args)
    finally:
        ctx.flush()


def main() -> int:
    out = ALLOW
    try:
        if hasattr(sys.stdin, "reconfigure"):
            sys.stdin.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        raw = sys.stdin.read()
        if raw.strip():
            payload = _loads(raw)
            if isinstance(payload, dict):
                out = decide(payload)
    except Exception as exc:  # FAIL-OPEN: security is enforced fail-closed by readonly-guard-hook.py
        _log_err(f"{type(exc).__name__}: {exc}")
        out = ALLOW
    sys.stdout.write(out + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
