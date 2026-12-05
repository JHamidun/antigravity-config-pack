#!/usr/bin/env python3
"""Fast (<2s) self-check of the Antigravity bridge hooks.

1. py_compile on the 5 hook scripts (bytecode goes to a temp dir, never bin/__pycache__).
2. hooks.json: JSON syntax + every command binary / script path it references exists on disk.
3. 4 synthetic PreToolUse payloads against readonly-guard-hook.py, run in parallel with the exact
   command line hooks.json registers for it (CREATE_NO_WINDOW, so no console flashes).

Prints {"ok": bool, "checks": [...]} and exits 0 when every check passes, 1 otherwise.
"""

from __future__ import annotations

import json
import os
import py_compile
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

BIN_DIR = Path.home() / ".gemini" / "antigravity-bridge" / "bin"
HOOKS_JSON = Path.home() / ".gemini" / "config" / "plugins" / "claude-bridge" / "hooks.json"
HOOK_ERROR_LOG = BIN_DIR.parent / "tmp" / "hook_errors.log"
GUARD_HOOK = BIN_DIR / "readonly-guard-hook.py"
WORKFLOW_HOOK = BIN_DIR / "pre-tool-workflow-hook.py"
HOOK_SCRIPTS = (
    "session-start-hook.py",
    "pre-invocation-router-hook.py",
    "readonly-guard-hook.py",
    "pre-tool-workflow-hook.py",
    "post-tool-telemetry-hook.py",
    "stop-learning-gate-hook.py",
)
SCRIPT_EXTENSIONS = (".py", ".ps1", ".sh", ".cmd", ".bat", ".js")
CREATE_NO_WINDOW = 0x08000000
GUARD_TIMEOUT_S = 10.0

# The .write( primitive makes the guard run python -c argv tokens through is_protected() -> realpath();
# "\\;" is the token that raised WinError 668 there before the guard's UNC/regex short-circuit.
REGEX_FIND_COMMAND = (
    r'python -c "import re,sys; sys.stdout.write(str(re.findall(sys.argv[1], sys.argv[2])))" "\\d+" "\\;"'
    r" && find . -exec echo {} \;"
)

GUARD_CASES: tuple[dict, ...] = (
    {
        "name": "safe_run_command",
        "tool_call": {"name": "run_command", "args": {"CommandLine": "python --version"}},
        "expect": "allow",
    },
    {
        "name": "protected_codex_write",
        "tool_call": {
            "name": "write_file",
            "args": {"Path": str(Path.home() / ".codex" / "config.toml"), "Content": "selfcheck = true\n"},
        },
        "expect": "deny",
        # A fail-closed deny from a crashing guard must not count as a pass.
        "reason_tag": "[PROTECTED_CANONICAL_PATH]",
    },
    {
        "name": "regex_find_exec",
        "tool_call": {"name": "run_command", "args": {"CommandLine": REGEX_FIND_COMMAND}},
        "expect": "allow",
        "forbid_winerror_668": True,
    },
    {
        "name": "mcp_codex",
        "tool_call": {"name": "call_mcp_tool", "args": {"ServerName": "codex", "Arguments": {"prompt": "test"}}},
        "expect": "allow",
    },
)


def _check(name: str, ok: bool, detail: str) -> dict:
    return {"name": name, "ok": ok, "detail": detail}


def check_py_compile() -> list[dict]:
    checks: list[dict] = []
    with tempfile.TemporaryDirectory(prefix="hooks_selfcheck_", ignore_cleanup_errors=True) as pyc_dir:
        for script in HOOK_SCRIPTS:
            name = f"py_compile:{script}"
            try:
                py_compile.compile(str(BIN_DIR / script), cfile=str(Path(pyc_dir) / f"{script}c"), doraise=True)
                checks.append(_check(name, True, "ok"))
            except py_compile.PyCompileError as exc:
                checks.append(_check(name, False, exc.msg.strip()))
            except OSError as exc:
                checks.append(_check(name, False, f"{type(exc).__name__}: {exc}"))
    return checks


def _hook_commands(node: object, event: str = "") -> Iterator[tuple[str, str]]:
    """Yield (event, command) for every hook entry, flat or matcher-nested ({"hooks": [...]})."""
    if isinstance(node, dict):
        if isinstance(node.get("command"), str):
            yield event, node["command"]
        for key, val in node.items():
            yield from _hook_commands(val, event or (key if isinstance(val, list) else ""))
    elif isinstance(node, list):
        for item in node:
            yield from _hook_commands(item, event)


def check_hooks_json() -> tuple[list[dict], list[str] | None]:
    """Validate hooks.json; also return the argv it registers for readonly-guard-hook.py (if any)."""
    try:
        config = json.loads(HOOKS_JSON.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [
            _check("hooks_json:syntax", False, f"{type(exc).__name__}: {exc}"),
            _check("hooks_json:paths", False, "skipped: hooks.json could not be parsed"),
        ], None

    commands = list(_hook_commands(config))
    guard_argv: list[str] | None = None
    checked: set[str] = set()
    missing: list[str] = []
    for event, command in commands:
        try:
            argv = [tok.strip("\"'") for tok in shlex.split(command, posix=False)]
        except ValueError as exc:
            missing.append(f"{event}: unparseable command ({exc})")
            continue
        if not argv:
            missing.append(f"{event}: empty command")
            continue
        if any(Path(tok).name.lower() == GUARD_HOOK.name for tok in argv[1:]):
            guard_argv = argv
        binary = argv[0]
        scripts = [
            tok
            for tok in argv[1:]
            if not tok.startswith("-") and (os.path.isabs(tok) or tok.lower().endswith(SCRIPT_EXTENSIONS))
        ]
        if not shutil.which(binary):
            missing.append(f"{event}: {binary}")
        missing.extend(f"{event}: {script}" for script in scripts if not os.path.isfile(script))
        checked.update([binary, *scripts])

    if not commands:
        paths_check = _check("hooks_json:paths", False, "no hook commands found")
    elif missing:
        paths_check = _check("hooks_json:paths", False, "missing on disk: " + "; ".join(missing))
    else:
        paths_check = _check("hooks_json:paths", True, f"{len(commands)} hook commands, {len(checked)} unique paths exist")
    return [_check("hooks_json:syntax", True, "valid JSON"), paths_check], guard_argv


def _log_size() -> int:
    try:
        return HOOK_ERROR_LOG.stat().st_size
    except OSError:
        return 0


def _log_since(offset: int) -> str:
    """Text appended to hook_errors.log since `offset` (whole file if it shrank / was rotated)."""
    try:
        with HOOK_ERROR_LOG.open("rb") as fh:
            if fh.seek(0, os.SEEK_END) < offset:
                offset = 0
            fh.seek(offset)
            return fh.read().decode("utf-8", errors="replace")
    except OSError:
        return ""


def _run_guard(argv: list[str], tool_call: dict) -> tuple[subprocess.CompletedProcess[str] | None, str, float]:
    payload = json.dumps({"conversationId": "hooks-selfcheck", "stepIdx": 1, "toolCall": tool_call})
    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            argv,
            input=payload,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=GUARD_TIMEOUT_S,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return None, f"{type(exc).__name__}: {exc}", (time.perf_counter() - t0) * 1000.0
    return proc, "", (time.perf_counter() - t0) * 1000.0


def check_guard_payloads(argv: list[str]) -> list[dict]:
    log_offset = _log_size()
    with ThreadPoolExecutor(max_workers=len(GUARD_CASES)) as pool:
        runs = list(pool.map(lambda case: _run_guard(argv, case["tool_call"]), GUARD_CASES))
    # The guard swallows its own exceptions into hook_errors.log, so a WinError 668 never reaches stdout.
    new_log = _log_since(log_offset)

    checks: list[dict] = []
    for case, (proc, error, ms) in zip(GUARD_CASES, runs):
        name = f"guard:{case['name']}"
        if proc is None:
            checks.append(_check(name, False, error))
            continue
        try:
            result = json.loads(proc.stdout)
        except ValueError:
            result = None
        if not isinstance(result, dict):
            checks.append(
                _check(
                    name,
                    False,
                    f"rc={proc.returncode}, unparseable stdout={proc.stdout[:200]!r}, stderr={proc.stderr[-300:]!r}",
                )
            )
            continue

        decision = result.get("decision")
        reason = str(result.get("reason") or "")
        ok = proc.returncode == 0 and decision == case["expect"] and case.get("reason_tag", "") in reason
        detail = f"decision={decision} (want {case['expect']}), rc={proc.returncode}, {ms:.0f} ms"
        if reason:
            detail += f"; reason={reason}"
        if case.get("forbid_winerror_668"):
            hits = (proc.stdout + proc.stderr + new_log).count("WinError 668")
            ok = ok and hits == 0
            detail += f"; WinError 668 hits={hits}"
        checks.append(_check(name, ok, detail))
    return checks


def check_workflow_payloads() -> list[dict]:
    argv = [sys.executable, "-X", "utf8", "-S", "-B", str(WORKFLOW_HOOK)]
    cases = (
        (
            "workflow:sleep_timer_deny",
            {"name": "run_command", "args": {"CommandLine": "Start-Sleep -Seconds 30"}},
            "deny",
        ),
        (
            "workflow:credit_shield_flash_lite",
            {"name": "invoke_subagent", "args": {"TypeName": "fable-subagent", "Model": "inherit", "Role": "Builder", "Prompt": "x"}},
            "allow",
        ),
    )
    checks: list[dict] = []
    with tempfile.TemporaryDirectory(prefix="hooks_wf_selfcheck_", ignore_cleanup_errors=True) as fake_home:
        env = dict(os.environ, USERPROFILE=fake_home, HOME=fake_home)
        for name, tool_call, expect in cases:
            payload = json.dumps({"conversationId": "hooks-selfcheck", "stepIdx": 1, "toolCall": tool_call})
            t0 = time.perf_counter()
            try:
                proc = subprocess.run(
                    argv,
                    input=payload,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=GUARD_TIMEOUT_S,
                    creationflags=CREATE_NO_WINDOW,
                    env=env,
                )
                ms = (time.perf_counter() - t0) * 1000.0
                res = json.loads(proc.stdout)
                ok = proc.returncode == 0 and isinstance(res, dict) and res.get("decision") == expect
                if name.endswith("credit_shield_flash_lite"):
                    ok = ok and (res.get("overwrite") or {}).get("Model") == "flash_lite"
                checks.append(_check(name, ok, f"decision={res.get('decision')}, overwrite={res.get('overwrite')}, {ms:.0f} ms"))
            except Exception as exc:
                checks.append(_check(name, False, f"{type(exc).__name__}: {exc}"))
    return checks


# ------------------------------------------------------------------ hook stdout contract (agy-customizations/docs/hooks.md)

SELFCHECK_CONV_ID = "hooks-selfcheck"
CONTRACT_TIMEOUT_S = 25.0
INJECT_STEP_KEYS = ("systemMessage", "userMessage", "ephemeralMessage", "errorMessage")
PRE_TOOL_DECISIONS = ("allow", "deny", "ask", "force_ask")
# session-start-hook.py hard-codes {Path.home() / ".gemini" / "antigravity-bridge" / "state"}\chats-backup + the live conversations dir (chat backup / restore), so
# it cannot be sandboxed with env overrides; its live contract run is opt-in.
LIVE_SESSION_START_ENV = "HOOKS_SELFCHECK_LIVE_SESSION_START"


def inject_steps_problems(out: object, allowed_top: tuple[str, ...]) -> list[str]:
    """SessionStart / PreInvocation: {injectSteps: [one-key step, ...], terminationBehavior: "" | "terminate"}."""
    if not isinstance(out, dict):
        return [f"stdout must be a JSON object, got {out!r}"]
    problems = [f"unexpected top-level key {key!r} (allowed: {', '.join(allowed_top)})" for key in out if key not in allowed_top]
    steps = out.get("injectSteps", [])
    if not isinstance(steps, list):
        problems.append(f"injectSteps must be a list, got {type(steps).__name__}")
        steps = []
    for i, step in enumerate(steps):
        where = f"injectSteps[{i}]"
        if not isinstance(step, dict) or len(step) != 1 or next(iter(step)) not in INJECT_STEP_KEYS:
            keys = sorted(step) if isinstance(step, dict) else repr(step)[:80]
            problems.append(f"{where} must have exactly one of {'/'.join(INJECT_STEP_KEYS)}, got {keys}")
            continue
        key, val = next(iter(step.items()))
        if key == "systemMessage":
            if not isinstance(val, dict):
                problems.append(f"{where}.systemMessage must be a nested object, got {type(val).__name__} {repr(val)[:60]}")
                continue
            meta = val.get("metadata")
            extra = sorted(set(val) - {"systemMessage", "metadata"})
            if extra:
                problems.append(f"{where}.systemMessage has unexpected keys {extra}")
            if meta is not None and not isinstance(meta, dict):
                problems.append(f"{where}.systemMessage.metadata must be an object")
            inner = val.get("systemMessage")
            has_user_markdown = isinstance(meta, dict) and bool(meta.get("user_markdown"))
            if not isinstance(inner, str):
                problems.append(f"{where}.systemMessage.systemMessage must be a string, got {type(inner).__name__}")
            elif not inner.strip() and not has_user_markdown:
                problems.append(f"{where}.systemMessage.systemMessage is empty and metadata.user_markdown is not set")
        elif key in ("userMessage", "ephemeralMessage"):
            if not isinstance(val, str) or not val.strip():
                problems.append(f"{where}.{key} must be a non-empty string")
        elif not isinstance(val, dict) or not isinstance(val.get("userMessage"), str) or not val["userMessage"].strip():
            problems.append(f"{where}.errorMessage must be an object with a non-empty userMessage string")
    if "terminationBehavior" in out and out["terminationBehavior"] not in ("", "terminate"):
        problems.append(f"terminationBehavior must be \"\" or \"terminate\", got {out['terminationBehavior']!r}")
    return problems


def post_tool_problems(out: object) -> list[str]:
    return [] if isinstance(out, dict) and not out else [f"PostToolUse stdout must be exactly {{}}, got {repr(out)[:200]}"]


def pre_tool_problems(out: object) -> list[str]:
    if not isinstance(out, dict):
        return [f"stdout must be a JSON object, got {out!r}"]
    if not out:
        return []
    problems = [f"unexpected key {key!r}" for key in out if key not in ("decision", "reason", "permissionOverrides", "overwrite")]
    if out.get("decision") not in PRE_TOOL_DECISIONS:
        problems.append(f"decision must be one of {'/'.join(PRE_TOOL_DECISIONS)}, got {out.get('decision')!r}")
    for key, kind in (("reason", str), ("permissionOverrides", list), ("overwrite", dict)):
        if key in out and not isinstance(out[key], kind):
            problems.append(f"{key} must be {kind.__name__}, got {type(out[key]).__name__}")
    return problems


def stop_problems(out: object) -> list[str]:
    if not isinstance(out, dict):
        return [f"stdout must be a JSON object, got {out!r}"]
    problems = [f"unexpected key {key!r} (allowed: decision, reason)" for key in out if key not in ("decision", "reason")]
    problems += [f"{key} must be a string" for key in ("decision", "reason") if key in out and not isinstance(out[key], str)]
    return problems


def _registered_argv(script: str, default_flags: tuple[str, ...] = ("-X", "utf8", "-S", "-B")) -> list[str]:
    """The exact command line hooks.json registers for `script` (interpreter + flags), else a default."""
    try:
        commands = list(_hook_commands(json.loads(HOOKS_JSON.read_text(encoding="utf-8"))))
    except (OSError, ValueError):
        commands = []
    for _event, command in commands:
        try:
            argv = [tok.strip("\"'") for tok in shlex.split(command, posix=False)]
        except ValueError:
            continue
        if any(Path(tok).name.lower() == script.lower() for tok in argv[1:]):
            return argv
    return [sys.executable, *default_flags, str(BIN_DIR / script)]


def _run_contract_case(name: str, argv: list[str], payload: dict, env: dict, validate) -> dict:
    t0 = time.perf_counter()
    try:
        proc = subprocess.run(argv, input=json.dumps(payload), capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=CONTRACT_TIMEOUT_S, creationflags=CREATE_NO_WINDOW, env=env)
    except (OSError, subprocess.SubprocessError) as exc:
        return _check(name, False, f"{type(exc).__name__}: {exc}")
    ms = (time.perf_counter() - t0) * 1000.0
    try:
        out = json.loads(proc.stdout)
    except ValueError:
        return _check(name, False, f"rc={proc.returncode}, stdout is not JSON: {proc.stdout[:200]!r}, stderr={proc.stderr[-200:]!r}")
    problems = validate(out)
    if proc.returncode != 0:
        problems.append(f"exit code {proc.returncode}")
    shape = "{}" if out == {} else ", ".join(f"{k}={len(v) if isinstance(v, (list, dict)) else repr(v)[:40]}" for k, v in out.items())
    detail = f"{shape}; {ms:.0f} ms" if not problems else f"CONTRACT VIOLATION: {'; '.join(problems)} | stdout={proc.stdout[:300]!r}"
    return _check(name, not problems, detail)


def check_contract_shapes() -> list[dict]:
    """Shape of every hook's stdout per event. Telemetry goes to a throwaway sandbox: conversation id
    `hooks-selfcheck`, AGY_HOOK_TMP_DIR / AGY_STATE_DIR overrides, and a fake HOME where the hook has no override."""
    checks: list[dict] = []
    with tempfile.TemporaryDirectory(prefix="hooks_contract_selfcheck_", ignore_cleanup_errors=True) as sandbox:
        fake_home = os.path.join(sandbox, "home")
        tmp_dir, state_dir = os.path.join(sandbox, "tmp"), os.path.join(sandbox, "agy-state")
        for d in (fake_home, tmp_dir, state_dir):
            os.makedirs(d, exist_ok=True)
        probe_file = os.path.join(sandbox, "probe.txt")
        Path(probe_file).write_text("hooks selfcheck probe\n", encoding="utf-8")
        env_real_home = dict(os.environ, AGY_HOOK_TMP_DIR=tmp_dir, AGY_STATE_DIR=state_dir)
        env_fake_home = dict(env_real_home, USERPROFILE=fake_home, HOME=fake_home)
        common = {
            "conversationId": SELFCHECK_CONV_ID,
            "workspacePaths": [sandbox],
            "transcriptPath": os.path.join(sandbox, "transcript.jsonl"),
            "artifactDirectoryPath": os.path.join(sandbox, "artifacts"),
            "modelName": "auto",
            "lastUserInput": "hooks selfcheck contract probe",
            "cwd": sandbox,
        }
        run_cmd = {"id": "toolu_selfcheck", "name": "run_command", "args": {"CommandLine": "python --version"}}
        read_call = {"id": "toolu_selfcheck", "name": "read_file", "args": {"Path": probe_file}}
        pre_inv = lambda out: inject_steps_problems(out, ("injectSteps", "terminationBehavior"))  # noqa: E731
        cases = [
            ("contract:PostToolUse:success", "post-tool-telemetry-hook.py", env_fake_home, post_tool_problems,
             {"hookEventName": "PostToolUse", "toolCall": run_cmd, "stepIdx": 5}),
            ("contract:PostToolUse:failure", "post-tool-telemetry-hook.py", env_fake_home, post_tool_problems,
             {"hookEventName": "PostToolUse", "toolCall": run_cmd, "stepIdx": 6, "error": "exit status 1"}),
            # Real HOME so the router sees the real skills / conditions and emits a realistic injectSteps list.
            ("contract:PreInvocation", "pre-invocation-router-hook.py", env_real_home, pre_inv,
             {"hookEventName": "PreInvocation", "invocationNum": 1, "initialNumSteps": 1}),
            ("contract:PreToolUse:readonly-guard", "readonly-guard-hook.py", env_real_home, pre_tool_problems,
             {"hookEventName": "PreToolUse", "toolCall": run_cmd, "stepIdx": 1}),
            ("contract:PreToolUse:media-read-guard", "media_read_guard.py", env_fake_home, pre_tool_problems,
             {"hookEventName": "PreToolUse", "toolCall": read_call, "stepIdx": 1}),
            ("contract:PreToolUse:workflow", "pre-tool-workflow-hook.py", env_fake_home, pre_tool_problems,
             {"hookEventName": "PreToolUse", "toolCall": run_cmd, "stepIdx": 1}),
            ("contract:Stop", "stop-learning-gate-hook.py", env_fake_home, stop_problems,
             {"hookEventName": "Stop", "executionNum": 0, "terminationReason": "NO_TOOL_CALL", "error": "",
              "fullyIdle": True, "continuationActive": False}),
        ]
        with ThreadPoolExecutor(max_workers=len(cases)) as pool:
            checks += list(pool.map(
                lambda c: _run_contract_case(c[0], _registered_argv(c[1]), {**common, **c[4]}, c[2], c[3]), cases))

        if os.environ.get(LIVE_SESSION_START_ENV) == "1":
            checks.append(_run_contract_case(
                "contract:SessionStart", _registered_argv("session-start-hook.py", ("-X", "utf8", "-B")),
                {**common, "hookEventName": "SessionStart"}, env_real_home,
                lambda out: inject_steps_problems(out, ("injectSteps",))))
        else:
            skipped = _check(
                "contract:SessionStart", True,
                f"SKIPPED (not run, contract NOT verified): session-start-hook.py has no sandbox override for its "
                f"<state-dir>/chats-backup / live conversations maintenance; set {LIVE_SESSION_START_ENV}=1 to run it live")
            skipped["skipped"] = True
            checks.append(skipped)
    return checks


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    t0 = time.perf_counter()

    checks = check_py_compile()
    json_checks, guard_argv = check_hooks_json()
    checks += json_checks
    # Prefer the exact PreToolUse command line from hooks.json so the interpreter and its -S -B flags are covered too.
    checks += check_guard_payloads(guard_argv or [sys.executable, "-X", "utf8", "-S", "-B", str(GUARD_HOOK)])
    checks += check_workflow_payloads()
    checks += check_contract_shapes()

    ok = all(c["ok"] for c in checks)
    # Named PASS / FAIL / SKIP lines go to stderr so stdout stays one JSON object for callers that parse it.
    for c in checks:
        tag = "SKIP" if c.get("skipped") else "PASS" if c["ok"] else "FAIL"
        sys.stderr.write(f"{tag}  {c['name']}  -- {c['detail']}\n")
    summary = {"ok": ok, "checks": checks, "elapsed_ms": round((time.perf_counter() - t0) * 1000.0)}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
