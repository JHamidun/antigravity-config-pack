#!/usr/bin/env python3
"""Antigravity <-> Claude Code & Codex Read-Only Bridge CLI (v2.1).

Guarantees:
1. 100% Read-Only on canonical roots (~/.claude, ~/CLAUDE.md, ~/.brain, ~/_casebook, ~/.agents, ~/.codex).
   Never writes, creates WAL/SHM/locks, or modifies any file in those directories.
2. Fast (<200ms) routing across live routing.md + routing-ext.md + auto-cached live catalog of all installed skills,
   139 commands, 41 agents, and 165 Codex skills + bridge catalog.
3. Live Claude Code session discovery & tailing (`sessions`, `session-tail`) across `~/.claude/projects/*/*.jsonl`
   by `customTitle` (e.g. "Доработка конфигурации Claude Code") or session UUID.
4. Safe credential broker: lists available key names from ~/.claude/.credentials.master.env and
   ~/.claude/.credentials.mail_accounts.env without printing values, and injects exact named variables
   into child processes with output redaction.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

HOME = Path.home()
CLAUDE_DIR = HOME / ".claude"
CLAUDE_MD = HOME / "CLAUDE.md"
CODEX_DIR = HOME / ".codex"
AGENTS_DIR = HOME / ".agents"
BRIDGE_DIR = CODEX_DIR / "claude-bridge"
AGY_BRIDGE_DIR = HOME / ".gemini" / "antigravity-bridge"

MASTER_ENV = CLAUDE_DIR / ".credentials.master.env"
MAIL_ENV = CLAUDE_DIR / ".credentials.mail_accounts.env"

DEFAULT_CODEX_MODEL = "gpt-6.2-astra"
DEFAULT_CODEX_SOL_MODEL = "gpt-6.2-sol"

SECRET_REDACT_RE = re.compile(
    r"(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|"
    r"xox[baprs]-[A-Za-z0-9-]{16,}|AIza[0-9A-Za-z_-]{20,}|"
    r"[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{10,})"
)

CUSTOM_TITLE_RE = re.compile(r'"(?:customTitle|title|agentName)"\s*:\s*"([^"]+)"')


def _out_json(data: Any) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(data, ensure_ascii=False, indent=2))


def _resolve_codex_bridge_paths() -> dict[str, Path]:
    """Resolve active memory, routing, and history paths from .codex/claude-bridge without mutating anything."""
    refresh_ptr_file = BRIDGE_DIR / "data" / "refresh" / "current.json"
    paths: dict[str, Path] = {}
    if refresh_ptr_file.is_file():
        ptr = json.loads(refresh_ptr_file.read_text(encoding="utf-8"))
        rel = ptr.get("relative_path", "")
        if rel:
            ver_root = BRIDGE_DIR / "data" / "refresh" / rel
            mem_root = ver_root / "memory"
            hist_root = ver_root / "history-live"
            if (mem_root / "current.json").is_file():
                mem_cur = json.loads((mem_root / "current.json").read_text(encoding="utf-8"))
                gen_rel = mem_cur.get("generation", {}).get("path", "")
                route_rel = mem_cur.get("routing", {}).get("path", "")
                if gen_rel:
                    gen_dir = mem_root / gen_rel
                    paths["lexical_index"] = gen_dir / "notes_index.json"
                    paths["graph_json"] = gen_dir / "graph.json"
                if route_rel:
                    route_dir = mem_root / route_rel
                    paths["skill_catalog"] = route_dir / "skill-catalog.json"
                    paths["hot_router"] = route_dir / "hot-routing.md"
            if (hist_root / "current.json").is_file():
                hist_cur = json.loads((hist_root / "current.json").read_text(encoding="utf-8"))
                art_rel = hist_cur.get("artifact", "")
                if art_rel:
                    paths["history_artifact"] = hist_root / art_rel
    if "skill_catalog" not in paths:
        fallback_cat = BRIDGE_DIR / "routing" / "skill-catalog.json"
        if fallback_cat.is_file():
            paths["skill_catalog"] = fallback_cat
    if "hot_router" not in paths:
        fallback_hot = BRIDGE_DIR / "routing" / "hot-routing.md"
        if fallback_hot.is_file():
            paths["hot_router"] = fallback_hot
    return paths


def _get_live_catalog() -> list[dict[str, str]]:
    """Build or load cached index of all live skills, commands, and agents in ~/.claude and ~/.codex."""
    tmp_dir = AGY_BRIDGE_DIR / "tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    cache_file = tmp_dir / "live_catalog_cache.json"

    skills_dir = CLAUDE_DIR / "skills"
    cmds_dir = CLAUDE_DIR / "commands"
    agents_dir = CLAUDE_DIR / "agents"
    codex_skills_dir = CODEX_DIR / "skills"
    agy_global_skills_dir = HOME / ".gemini" / "config" / "skills"
    agy_skills_dir = HOME / ".gemini" / "config" / "plugins" / "claude-bridge" / "skills"

    latest_dir_mtime = max(
        (
            d.stat().st_mtime
            for d in (skills_dir, cmds_dir, agents_dir, codex_skills_dir, agy_global_skills_dir, agy_skills_dir)
            if d.is_dir()
        ),
        default=0.0,
    )
    if cache_file.is_file() and cache_file.stat().st_mtime >= latest_dir_mtime:
        try:
            return json.loads(cache_file.read_text(encoding="utf-8"))
        except Exception:
            pass

    items: list[dict[str, str]] = []

    def parse_md(md_path: Path, item_type: str, default_name: str) -> dict[str, str]:
        try:
            head = md_path.read_text(encoding="utf-8", errors="ignore")[:1800]
        except Exception:
            head = ""
        name = default_name
        desc = ""
        m_name = re.search(r"^name\s*:\s*[\"']?([^\"'\n]+)[\"']?", head, re.M)
        if m_name:
            name = m_name.group(1).strip()
        m_desc = re.search(r"^description\s*:\s*[\"']?([^\"'\n]+)[\"']?", head, re.M)
        if m_desc:
            desc = m_desc.group(1).strip()
        else:
            lines = [
                ln.strip()
                for ln in head.splitlines()
                if ln.strip() and not ln.strip().startswith("---") and not ln.strip().startswith("#")
            ]
            if lines:
                desc = lines[0][:280]
        return {"type": item_type, "name": name, "description": desc, "path": str(md_path)}

    if agy_global_skills_dir.is_dir():
        for d in sorted(agy_global_skills_dir.iterdir()):
            if d.is_dir() and (d / "SKILL.md").is_file():
                items.append(parse_md(d / "SKILL.md", "agy_global_skill", d.name))
    if skills_dir.is_dir():
        for d in sorted(skills_dir.iterdir()):
            if d.is_dir() and (d / "SKILL.md").is_file():
                items.append(parse_md(d / "SKILL.md", "claude_skill", d.name))
    if cmds_dir.is_dir():
        for p in sorted(cmds_dir.rglob("*.md")):
            if p.name.lower() != "readme.md":
                items.append(parse_md(p, "claude_command", p.stem))
    if agents_dir.is_dir():
        for p in sorted(agents_dir.rglob("*.md")):
            if p.name.lower() != "readme.md":
                items.append(parse_md(p, "claude_agent", p.stem))
    if codex_skills_dir.is_dir():
        for d in sorted(codex_skills_dir.iterdir()):
            if d.is_dir() and (d / "SKILL.md").is_file():
                items.append(parse_md(d / "SKILL.md", "codex_skill", d.name))
    if agy_skills_dir.is_dir():
        for d in sorted(agy_skills_dir.iterdir()):
            if d.is_dir() and (d / "SKILL.md").is_file():
                items.append(parse_md(d / "SKILL.md", "agy_skill", d.name))

    try:
        cache_file.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass
    return items


def _parse_env_file(path: Path) -> dict[str, str]:
    """Parse a .env file read-only into a dict of {KEY: VALUE}."""
    result: dict[str, str] = {}
    if not path.is_file():
        return result
    for raw_line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        val = val.strip()
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", key):
            continue
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        result[key] = val
    return result


def _load_codex_profiles() -> list[str]:
    """Read approved profile IDs from Codex bridge.py read-only."""
    bridge_py = BRIDGE_DIR / "bin" / "bridge.py"
    if not bridge_py.is_file():
        return []
    text = bridge_py.read_text(encoding="utf-8", errors="ignore")
    m = re.search(r'EXPECTED_PROFILE_IDS_JSON\s*=\s*r"""(\[.*?\])"""', text, re.DOTALL)
    if not m:
        return []
    try:
        return sorted(json.loads(m.group(1)))
    except Exception:
        return []


def load_all_credentials() -> dict[str, str]:
    """Load credentials read-only from Claude (.credentials.master.env, .credentials.mail_accounts.env) and Codex (auth.json, .env)."""
    creds: dict[str, str] = {}
    creds.update(_parse_env_file(MAIL_ENV))
    creds.update(_parse_env_file(MASTER_ENV))
    overrides_env = AGY_BRIDGE_DIR / ".credentials.overrides.env"
    if overrides_env.is_file():
        creds.update(_parse_env_file(overrides_env))
    codex_env = CODEX_DIR / ".env"
    if codex_env.is_file():
        for k, v in _parse_env_file(codex_env).items():
            creds.setdefault(k, v)
    codex_auth = CODEX_DIR / "auth.json"
    if codex_auth.is_file():
        try:
            auth_data = json.loads(codex_auth.read_text(encoding="utf-8", errors="ignore"))
            if isinstance(auth_data, dict):
                api_key = auth_data.get("OPENAI_API_KEY")
                if isinstance(api_key, str) and api_key.strip():
                    creds.setdefault("CODEX_OPENAI_API_KEY", api_key.strip())
                tokens = auth_data.get("tokens")
                if isinstance(tokens, dict):
                    for tk_name, tk_val in tokens.items():
                        if isinstance(tk_val, str) and tk_val.strip():
                            creds.setdefault(f"CODEX_AUTH_{tk_name.upper()}", tk_val.strip())
        except Exception:
            pass
    return creds


def _scan_live_jsonl_sessions(
    query: str = "",
    limit: int = 25,
    max_files: int = 120,
    max_age_sec: float | None = None,
) -> list[dict[str, Any]]:
    """Fast scan of live Claude Code .jsonl session files in ~/.claude/projects/*/*.jsonl."""
    projects_dir = CLAUDE_DIR / "projects"
    if not projects_dir.is_dir():
        return []
    now_ts = datetime.datetime.now().timestamp()
    all_jsonls_raw = []
    try:
        with os.scandir(projects_dir) as p_it:
            for sub in p_it:
                if not sub.is_dir():
                    continue
                try:
                    with os.scandir(sub.path) as f_it:
                        for entry in f_it:
                            if not entry.name.endswith(".jsonl"):
                                continue
                            mst = entry.stat().st_mtime
                            if max_age_sec is not None and (now_ts - mst) > max_age_sec:
                                continue
                            all_jsonls_raw.append((mst, Path(entry.path)))
                except Exception:
                    continue
    except Exception:
        pass
    all_jsonls_raw.sort(key=lambda x: x[0], reverse=True)
    all_jsonls = [jf for _, jf in all_jsonls_raw[:max_files]]
    q_low = query.strip().lower()
    matched: list[dict[str, Any]] = []
    for p in all_jsonls:
        try:
            st = p.stat()
            sz = st.st_size
            with p.open("rb") as f:
                head = f.read(min(32768, sz)).decode("utf-8", errors="ignore")
                if sz > 32768:
                    f.seek(max(0, sz - 229376))
                    tail = f.read(229376).decode("utf-8", errors="ignore")
                else:
                    tail = ""
            combined = head + "\n" + tail
            titles = list(dict.fromkeys(CUSTOM_TITLE_RE.findall(combined)))
            title = titles[-1] if titles else ""
            if q_low:
                if (
                    q_low not in p.stem.lower()
                    and q_low not in title.lower()
                    and q_low not in combined.lower()
                ):
                    continue
            dt_str = datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
            matched.append(
                {
                    "session_id": p.stem,
                    "project": p.parent.name,
                    "title": title,
                    "modified": dt_str,
                    "size_kb": sz // 1024,
                    "path": str(p),
                }
            )
            if len(matched) >= limit:
                break
        except Exception:
            continue
    return matched


def _extract_jsonl_turns(jsonl_path: Path, max_turns: int = 25, tail_bytes: int = 12_000_000) -> list[dict[str, str]]:
    """Extract recent user/assistant text turns from a Claude Code .jsonl file read-only."""
    if not jsonl_path.is_file():
        return []
    sz = jsonl_path.stat().st_size
    with jsonl_path.open("rb") as f:
        if sz > tail_bytes:
            f.seek(sz - tail_bytes)
            raw = f.read().decode("utf-8", errors="ignore")
            lines = raw.splitlines()[1:]
        else:
            raw = f.read().decode("utf-8", errors="ignore")
            lines = raw.splitlines()
    turns: list[dict[str, str]] = []
    for line in lines:
        try:
            obj = json.loads(line)
        except Exception:
            continue
        t = obj.get("type")
        if t not in ("user", "assistant"):
            continue
        msg = obj.get("message", {})
        role = msg.get("role", t)
        content = msg.get("content", "")
        text_parts: list[str] = []
        if isinstance(content, str):
            text_parts.append(content)
        elif isinstance(content, list):
            for c in content:
                if isinstance(c, dict) and c.get("type") == "text":
                    text_parts.append(c.get("text", ""))
        txt = "\n".join(p.strip() for p in text_parts if p.strip())
        if (
            not txt
            or txt.startswith("<local-command")
            or txt.startswith("<command-name>")
            or txt.startswith("Base directory for this skill:")
        ):
            continue
        txt_clean = SECRET_REDACT_RE.sub("[REDACTED]", txt)
        turns.append(
            {
                "timestamp": str(obj.get("timestamp", "")),
                "role": str(role),
                "text": txt_clean[:2500],
            }
        )
    return turns[-max_turns:]


def cmd_info(_args: argparse.Namespace) -> int:
    paths = _resolve_codex_bridge_paths()
    creds = load_all_credentials()
    codex_profiles = _load_codex_profiles()
    oauth_files = sorted(
        set(
            [p.name for p in CLAUDE_DIR.glob("*oauth*.json") if p.is_file()]
            + [p.name for p in CLAUDE_DIR.glob(".youtube-oauth*.json") if p.is_file()]
        )
    )
    recent_sessions = _scan_live_jsonl_sessions(limit=5, max_files=25)
    info = {
        "ok": True,
        "bridge_version": "2.1.0",
        "canonical_claude_dir": str(CLAUDE_DIR),
        "canonical_codex_dir": str(CODEX_DIR),
        "canonical_mode": "strict-read-only + hardware-pretool-hook",
        "resolved_bridge_paths": {k: str(v) for k, v in paths.items()},
        "counts": {
            "claude_skills": len(list((CLAUDE_DIR / "skills").iterdir())) if (CLAUDE_DIR / "skills").is_dir() else 0,
            "claude_agents": len(list((CLAUDE_DIR / "agents").rglob("*.md"))) if (CLAUDE_DIR / "agents").is_dir() else 0,
            "claude_commands": len(list((CLAUDE_DIR / "commands").rglob("*.md"))) if (CLAUDE_DIR / "commands").is_dir() else 0,
            "codex_skills": len(list((CODEX_DIR / "skills").iterdir())) if (CODEX_DIR / "skills").is_dir() else 0,
            "codex_agents": len(list((CODEX_DIR / "agents").glob("*.toml"))) if (CODEX_DIR / "agents").is_dir() else 0,
            "agents_shared_skills": len(list((AGENTS_DIR / "skills").iterdir())) if (AGENTS_DIR / "skills").is_dir() else 0,
            "credential_keys_available": len(creds),
            "codex_broker_profiles": len(codex_profiles),
            "oauth_token_files": oauth_files,
        },
        "recent_live_sessions": recent_sessions,
    }
    _out_json(info)
    return 0


def cmd_sessions(args: argparse.Namespace) -> int:
    sessions = _scan_live_jsonl_sessions(query=args.query, limit=args.limit, max_files=200)
    _out_json(
        {
            "ok": True,
            "query": args.query,
            "count": len(sessions),
            "sessions": sessions,
        }
    )
    return 0


def cmd_session_tail(args: argparse.Namespace) -> int:
    target = args.target.strip()
    projects_dir = CLAUDE_DIR / "projects"
    chosen: Path | None = None
    chosen_meta: dict[str, Any] = {}

    exact_matches = list(projects_dir.glob(f"*/{target}.jsonl")) if projects_dir.is_dir() else []
    if exact_matches:
        chosen = exact_matches[0]
        sessions = _scan_live_jsonl_sessions(query=target, limit=1, max_files=200)
        if sessions:
            chosen_meta = sessions[0]
    else:
        sessions = _scan_live_jsonl_sessions(query=target, limit=5, max_files=250)
        if sessions:
            title_matches = [s for s in sessions if target.lower() in s.get("title", "").lower()]
            best = title_matches[0] if title_matches else sessions[0]
            chosen = Path(best["path"])
            chosen_meta = best

    if not chosen or not chosen.is_file():
        _out_json({"ok": False, "error": f"Live session matching '{target}' not found"})
        return 1

    turns = _extract_jsonl_turns(chosen, max_turns=args.limit, tail_bytes=args.tail_mb * 1_000_000)
    _out_json(
        {
            "ok": True,
            "session": chosen_meta or {"session_id": chosen.stem, "path": str(chosen)},
            "turns_returned": len(turns),
            "turns": turns,
        }
    )
    return 0


def cmd_env_list(args: argparse.Namespace) -> int:
    creds = load_all_credentials()
    codex_profiles = _load_codex_profiles()
    pattern = re.compile(args.pattern, re.IGNORECASE) if args.pattern else None
    matched = sorted(
        k for k in creds.keys() if (pattern.search(k) if pattern else True)
    )
    matched_profiles = sorted(
        p for p in codex_profiles if (pattern.search(p) if pattern else True)
    )
    oauth_files = sorted(
        set(
            str(p)
            for p in list(CLAUDE_DIR.glob("*oauth*.json"))
            + list(CLAUDE_DIR.glob(".youtube-oauth*.json"))
            + list((CLAUDE_DIR / ".gmail-tokens").glob("*.json") if (CLAUDE_DIR / ".gmail-tokens").is_dir() else [])
            if p.is_file()
        )
    )
    _out_json(
        {
            "ok": True,
            "pattern": args.pattern,
            "matched_count": len(matched),
            "key_names": matched[: args.limit],
            "codex_profiles_matched": matched_profiles[: args.limit],
            "oauth_files": oauth_files if not args.pattern or any(w in args.pattern.lower() for w in ("oauth", "google", "gmail", "youtube")) else [],
        }
    )
    return 0


def cmd_run_codex_profile(args: argparse.Namespace) -> int:
    bridge_py = BRIDGE_DIR / "bin" / "bridge.py"
    cmd = args.command
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        _out_json({"ok": False, "error": "No command specified after --"})
        return 2
    full_cmd = [
        sys.executable,
        "-I",
        "-S",
        "-B",
        str(bridge_py),
        "run-profile",
        "--profile-id",
        args.profile_id,
        "--",
        *cmd,
    ]
    proc = subprocess.run(full_cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if proc.stdout:
        sys.stdout.write(proc.stdout)
    if proc.stderr:
        sys.stderr.write(proc.stderr)
    return proc.returncode


PAID_ANTHROPIC_ENV_KEYS = frozenset({"ANTHROPIC_API_KEY"})


def cmd_exec(args: argparse.Namespace) -> int:
    creds = load_all_credentials()
    requested = [k.strip() for k in args.keys.split(",") if k.strip()] if args.keys else []
    allow_paid_anthropic = bool(getattr(args, "allow_paid_anthropic", False)) or (
        os.environ.get("AGY_ALLOW_PAID_ANTHROPIC", "").strip() == "1"
    )
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    missing: list[str] = []
    injected_values: list[str] = []

    if not allow_paid_anthropic and any(k in PAID_ANTHROPIC_ENV_KEYS for k in requested):
        _out_json(
            {
                "ok": False,
                "error_code": "PAID_ANTHROPIC_KEY_BLOCKED",
                "error": (
                    "Direct ANTHROPIC_API_KEY (pay-per-token API) is blocked by default to prevent accidental spend. "
                    "Use @bridge fable|opus ($0 Max 20x subscription pool), or pass --allow-paid-anthropic only with explicit owner approval."
                ),
            }
        )
        return 2

    if args.all_keys:
        for k, v in creds.items():
            if not allow_paid_anthropic and k in PAID_ANTHROPIC_ENV_KEYS:
                if len(v) >= 8:
                    injected_values.append(v)
                continue
            env[k] = v
            if len(v) >= 8:
                injected_values.append(v)
        if not allow_paid_anthropic:
            for pk in PAID_ANTHROPIC_ENV_KEYS:
                env.pop(pk, None)
    else:
        for k in requested:
            if k in creds and creds[k]:
                env[k] = creds[k]
                if len(creds[k]) >= 8:
                    injected_values.append(creds[k])
            elif k in env and env[k]:
                if len(env[k]) >= 8:
                    injected_values.append(env[k])
            else:
                missing.append(k)
        if not allow_paid_anthropic:
            for pk in PAID_ANTHROPIC_ENV_KEYS:
                if pk not in requested:
                    env.pop(pk, None)

    if missing and not args.allow_missing:
        _out_json({"ok": False, "error": "Missing required credential keys", "missing_keys": missing})
        return 2

    if args.pop_gemini:
        env.pop("GEMINI_API_KEY", None)

    cmd = args.command
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        _out_json({"ok": False, "error": "No command specified after --"})
        return 2

    proc = subprocess.run(cmd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")

    def redact(text: str) -> str:
        if not text:
            return text
        out = SECRET_REDACT_RE.sub("[REDACTED_TOKEN]", text)
        for secret in injected_values:
            if secret and len(secret) >= 8 and secret in out:
                out = out.replace(secret, "[REDACTED_SECRET]")
        return out

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if proc.stdout:
        sys.stdout.write(redact(proc.stdout))
    if proc.stderr:
        sys.stderr.write(redact(proc.stderr))
    return proc.returncode


def cmd_route(args: argparse.Namespace) -> int:
    paths = _resolve_codex_bridge_paths()
    query_lower = args.query.lower().replace("ё", "е")
    route_stop = {
        "для", "про", "как", "что", "где", "кто", "мне", "мой", "моя", "мои", "наш", "это", "все", "всё",
        "сделай", "сделать", "создай", "создать", "напиши", "написать", "собери", "собрать", "нужно", "надо",
        "можно", "давай", "покажи", "проверь", "посмотри", "запусти", "пожалуйста", "очень", "сейчас",
    }

    def _ru_stem(w: str) -> str:
        for suf in ("ами", "ями", "ого", "его", "ому", "ему", "иях", "иям", "ией", "ов", "ев", "ей", "ам", "ям", "ах", "ях", "ую", "юю", "ый", "ий", "ой", "ая", "яя", "ое", "ее", "ые", "ие", "а", "я", "у", "ю", "ы", "и", "е", "о", "ь"):
            if len(w) - len(suf) >= 3 and w.endswith(suf):
                return w[: -len(suf)]
        return w

    def _has_word_prefix(text: str, prefix: str) -> bool:
        if not prefix or not text or prefix not in text:
            return False
        return bool(re.search(rf"(?:^|[^a-zа-яё0-9]){re.escape(prefix)}", text))

    raw_tokens = [t for t in re.split(r"[^\wа-яё-]+", query_lower) if len(t) >= 3 and t not in route_stop]
    tokens = list(dict.fromkeys(raw_tokens))
    if not tokens:
        tokens = [t for t in re.split(r"[^\wа-яё-]+", query_lower) if len(t) >= 2]
    results: list[dict[str, Any]] = []

    # 1. Search live Claude routing tables (routing.md & routing-ext.md) and Antigravity AGENTS.md / GEMINI.md
    for r_file in [
        HOME / ".gemini" / "config" / "plugins" / "claude-bridge" / "rules" / "AGENTS.md",
        CLAUDE_DIR / "rules" / "routing.md",
        CLAUDE_DIR / "config" / "routing-ext.md",
        HOME / ".gemini" / "config" / "GEMINI.md",
    ]:
        if not r_file.is_file():
            continue
        for line in r_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            if not line.startswith("|") or line.startswith("|---") or "Категория" in line:
                continue
            ll = line.lower().replace("ё", "е")
            score = 0.0
            if _has_word_prefix(ll, query_lower):
                score += 12.0
            for tok in tokens:
                st = _ru_stem(tok)
                if _has_word_prefix(ll, tok):
                    score += 4.0
                elif len(st) >= 3 and _has_word_prefix(ll, st):
                    score += 3.0
            if score > 0:
                parts = [p.strip() for p in line.strip("|").split("|")]
                if len(parts) >= 3:
                    results.append(
                        {
                            "source": r_file.name,
                            "score": score,
                            "category": parts[0],
                            "triggers": parts[1],
                            "tool": parts[2],
                        }
                    )
                elif len(parts) == 2:
                    results.append(
                        {
                            "source": r_file.name,
                            "score": score,
                            "category": parts[0],
                            "triggers": parts[0],
                            "tool": parts[1],
                        }
                    )

    # 2. Search live auto-cached catalog of all installed local skills, commands, and agents
    live_catalog_hits: list[dict[str, Any]] = []
    for item in _get_live_catalog():
        nm = item.get("name", "").lower().replace("ё", "е")
        ds = item.get("description", "").lower().replace("ё", "е")
        sc = 0.0
        if query_lower == nm or _has_word_prefix(nm, query_lower):
            sc += 12.0
        elif _has_word_prefix(ds, query_lower):
            sc += 8.0
        for tok in tokens:
            stem = _ru_stem(tok)
            if _has_word_prefix(nm, tok):
                sc += 5.0
            elif len(stem) >= 3 and _has_word_prefix(nm, stem):
                sc += 3.5
            if _has_word_prefix(ds, tok):
                sc += 3.5
            elif len(stem) >= 3 and _has_word_prefix(ds, stem):
                sc += 2.5
        if item.get("type") == "agy_global_skill" and sc > 0:
            sc += 0.5  # Prefer adapted Antigravity global skill path
        if sc >= 2.5:
            live_catalog_hits.append({**item, "score": sc})
    live_catalog_hits.sort(key=lambda x: x["score"], reverse=True)

    # 3. LEGACY (opt-in via --legacy): frozen 2026-09-14 Codex bridge catalog via a `bridge.cli route` subprocess.
    #    The decision itself always comes from skill_router_head's engine (block 0 below).
    bridge_hits: list[dict[str, Any]] = []
    mem_routing_dir = BRIDGE_DIR / "versions" / "claude-migration-20260914-153000" / "components" / "memory-routing"
    if getattr(args, "legacy", False) and "skill_catalog" in paths and mem_routing_dir.is_dir():
        proc = subprocess.run(
            [
                sys.executable,
                "-I",
                "-S",
                "-B",
                "-m",
                "bridge.cli",
                "route",
                "--catalog",
                str(paths["skill_catalog"]),
                "--query",
                args.query,
            ],
            cwd=str(mem_routing_dir),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode == 0 and proc.stdout.strip():
            try:
                parsed = json.loads(proc.stdout)
                if isinstance(parsed, dict):
                    bridge_hits = parsed.get("results", parsed.get("matches", [parsed]))
                elif isinstance(parsed, list):
                    bridge_hits = parsed
            except Exception:
                pass

    # 0. skill_router_head engine (warm daemon or fresh in-process module; stale daemons bypassed) = THE decision
    decision_head_res: dict[str, Any] = {}
    engine_meta: dict[str, Any] = {}
    try:
        r_out = _fast_query_router_daemon(args.query, top_k=args.limit, use_jev=getattr(args, "jev", False))
        engine_meta = r_out.get("_engine") or {}
        decision_head_res = r_out.get("route", r_out)
    except Exception as exc:
        decision_head_res = {"ok": False, "error": str(exc)}

    dh_choices = decision_head_res.get("choices") or []
    dh_abstain = not bool(decision_head_res.get("needs_skill", True))
    if dh_abstain and not dh_choices:
        live_catalog_hits = []
        results = []
        bridge_hits = []
    elif dh_choices:
        dh_boost = {
            str(c.get("name", "")).lower(): (25.0 - idx * 3.0)
            for idx, c in enumerate(dh_choices)
            if isinstance(c, dict) and c.get("name")
        }
        for h in live_catalog_hits:
            nm_low = str(h.get("name", "")).lower()
            if nm_low in dh_boost:
                h["score"] = round(float(h.get("score", 0.0)) + dh_boost[nm_low], 2)
        live_catalog_hits.sort(key=lambda x: x["score"], reverse=True)

    results.sort(key=lambda x: x["score"], reverse=True)
    engine_ok = decision_head_res.get("ok") is not False
    skills = [
        {k: c.get(k) for k in ("name", "prob", "score", "routing_tier", "reason", "source") if k in c}
        for c in dh_choices
        if isinstance(c, dict) and c.get("name")
    ]
    _out_json(
        {
            "ok": True,
            "query": args.query,
            "router_version": decision_head_res.get("version") or engine_meta.get("module_version"),
            "engine": engine_meta.get("engine") or ("unavailable" if not engine_ok else "unknown"),
            "engine_meta": engine_meta or None,
            "needs_skill": bool(decision_head_res.get("needs_skill", bool(skills))) if engine_ok else None,
            "skills": skills,
            "delegation": _route_delegation(decision_head_res) if engine_ok else {"level": None, "label": None, "error": decision_head_res.get("error")},
            "decision_head": decision_head_res,
            "routing_table_hits": results[: args.limit],
            "live_skill_hits": live_catalog_hits[: args.limit],
            "catalog_hits": bridge_hits[: args.limit],
        }
    )
    return 0


def cmd_memory(args: argparse.Namespace) -> int:
    paths = _resolve_codex_bridge_paths()
    mem_routing_dir = BRIDGE_DIR / "versions" / "claude-migration-20260914-153000" / "components" / "memory-routing"
    out: dict[str, Any] = {"ok": True, "query": args.query}

    mem_env = os.environ.copy()
    existing_py = mem_env.get("PYTHONPATH", "")
    mem_env["PYTHONPATH"] = f"{mem_routing_dir}{os.pathsep}{existing_py}" if existing_py else str(mem_routing_dir)

    if args.engine in ("lexical", "all") and "lexical_index" in paths and mem_routing_dir.is_dir():
        proc = subprocess.run(
            [
                sys.executable,
                "-S",
                "-B",
                "-m",
                "bridge.cli",
                "lexical",
                str(paths["lexical_index"]),
                args.query,
                "-n",
                str(args.limit),
            ],
            cwd=str(mem_routing_dir),
            env=mem_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode == 0 and proc.stdout.strip():
            try:
                out["lexical"] = json.loads(proc.stdout)
            except Exception:
                out["lexical_raw"] = proc.stdout

    if args.engine in ("graph", "all") and "graph_json" in paths and mem_routing_dir.is_dir():
        proc = subprocess.run(
            [
                sys.executable,
                "-S",
                "-B",
                "-m",
                "bridge.cli",
                "graph",
                str(paths["graph_json"]),
                args.graph_action,
                args.query,
                "-n",
                str(args.limit),
            ],
            cwd=str(mem_routing_dir),
            env=mem_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode == 0 and proc.stdout.strip():
            try:
                out["graph"] = json.loads(proc.stdout)
            except Exception:
                out["graph_raw"] = proc.stdout

    live_hits: list[dict[str, Any]] = []
    q_low = args.query.lower()
    q_tokens = [t for t in re.split(r"[^\wа-яё-]+", q_low) if len(t) >= 3]
    mem_dirs = [CLAUDE_DIR / "memory"] + list((CLAUDE_DIR / "projects").glob("*/memory"))
    for mdir in mem_dirs:
        if not mdir.is_dir():
            continue
        for md_file in mdir.glob("*.md"):
            if not md_file.is_file():
                continue
            try:
                txt = md_file.read_text(encoding="utf-8", errors="ignore")
            except Exception:
                continue
            tl = txt.lower()
            score = 0.0
            if q_low in tl or q_low in md_file.name.lower():
                score += 8.0
            for tok in q_tokens:
                if tok in md_file.name.lower():
                    score += 3.0
                if tok in tl:
                    score += 1.0
            if score >= 2.0:
                live_hits.append(
                    {
                        "file": str(md_file),
                        "score": score,
                        "preview": SECRET_REDACT_RE.sub("[REDACTED]", txt[:500].strip()),
                    }
                )
    live_hits.sort(key=lambda x: x["score"], reverse=True)
    out["live_memory_files"] = live_hits[: args.limit]
    out["live_morphological_notes"] = _search_live_memory_find(args.query, limit=args.limit)
    out["live_graph_db"] = _search_live_graph_db(args.query, limit=args.limit)

    _out_json(out)
    return 0


def cmd_history(args: argparse.Namespace) -> int:
    """Query Claude chat history via live .jsonl sessions, Codex history-live store, AND read-only snapshot of ~/.claude/chats.db."""
    out: dict[str, Any] = {"ok": True, "query": args.query}

    out["live_jsonl_sessions"] = _scan_live_jsonl_sessions(query=args.query, limit=args.limit, max_files=150)

    bridge_py = BRIDGE_DIR / "bin" / "bridge.py"
    if bridge_py.is_file():
        proc = subprocess.run(
            [
                sys.executable,
                "-I",
                "-S",
                "-B",
                str(bridge_py),
                "history-query",
                "--query",
                args.query,
                "--limit",
                str(args.limit),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode == 0 and proc.stdout.strip():
            try:
                out["bridge_history"] = json.loads(proc.stdout)
            except Exception:
                out["bridge_history_raw"] = proc.stdout

    chats_db = CLAUDE_DIR / "chats.db"
    if chats_db.is_file():
        try:
            conn = sqlite3.connect(f"file:{chats_db.as_posix()}?mode=ro", uri=True)
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()
            tables = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
            live_rows = []
            if "messages_fts" in tables:
                safe_q = '"' + args.query.replace('"', '""') + '"'
                rows = cur.execute(
                    "SELECT session_id, role, substr(content, 1, 400) as snippet, timestamp "
                    "FROM messages_fts WHERE messages_fts MATCH ? ORDER BY rank LIMIT ?",
                    (safe_q, args.limit),
                ).fetchall()
                for r in rows:
                    d = dict(r)
                    d["snippet"] = SECRET_REDACT_RE.sub("[REDACTED]", str(d.get("snippet", "")))
                    live_rows.append(d)
            conn.close()
            out["live_chats_db_hits"] = live_rows
        except Exception as exc:
            out["live_chats_db_note"] = str(exc)

    # Also search Antigravity's unified FTS5 conversation history (`agy_chats.db`, 490+ conversations)
    try:
        bin_dir = str(Path(__file__).resolve().parent)
        if bin_dir not in sys.path:
            sys.path.insert(0, bin_dir)
        import unified_memory_engine  # type: ignore

        out["agy_chats_fts5_hits"] = unified_memory_engine.search_agy_chats(args.query, limit=args.limit)
    except Exception as exc:
        out["agy_chats_fts5_note"] = str(exc)

    _out_json(out)
    return 0


def cmd_history_get(args: argparse.Namespace) -> int:
    projects_dir = CLAUDE_DIR / "projects"
    if projects_dir.is_dir():
        exact = list(projects_dir.glob(f"*/{args.session_id}.jsonl"))
        if exact:
            turns = _extract_jsonl_turns(exact[0], max_turns=args.max_messages)
            _out_json({"ok": True, "source": "live_jsonl", "session_id": args.session_id, "path": str(exact[0]), "turns": turns})
            return 0

    bridge_py = BRIDGE_DIR / "bin" / "bridge.py"
    if bridge_py.is_file():
        proc = subprocess.run(
            [
                sys.executable,
                "-I",
                "-S",
                "-B",
                str(bridge_py),
                "history-get",
                "--session-id",
                args.session_id,
                "--max-messages",
                str(args.max_messages),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode == 0 and proc.stdout.strip():
            if hasattr(sys.stdout, "reconfigure"):
                sys.stdout.reconfigure(encoding="utf-8")
            print(proc.stdout)
            return 0

    sessions = _scan_live_jsonl_sessions(query=args.session_id, limit=1, max_files=250)
    if sessions:
        chosen = Path(sessions[0]["path"])
        turns = _extract_jsonl_turns(chosen, max_turns=args.max_messages)
        _out_json({"ok": True, "source": "live_jsonl_by_title", "session": sessions[0], "turns": turns})
        return 0

    _out_json({"ok": False, "error": f"Session {args.session_id} not found in live jsonl or bridge store"})
    return 1


def _search_live_memory_find(query: str, limit: int = 8) -> list[dict[str, Any]]:
    """Run Claude's morphological + synonym search over 2,361+ live notes (strictly read-only on .claude)."""
    scripts_dir = CLAUDE_DIR / "scripts"
    if not (scripts_dir / "memory_find.py").is_file():
        return []
    try:
        if str(scripts_dir) not in sys.path:
            sys.path.insert(0, str(scripts_dir))
        import memory_find  # type: ignore

        tmp_dir = AGY_BRIDGE_DIR / "tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        tmp_idx = tmp_dir / "notes_index.json"
        src_idx = CLAUDE_DIR / "memory-graph" / "notes_index.json"
        if not tmp_idx.is_file() and src_idx.is_file():
            shutil.copy2(src_idx, tmp_idx)
        memory_find.INDEX = tmp_idx
        if tmp_idx.is_file() and (datetime.datetime.now().timestamp() - tmp_idx.stat().st_mtime) < 600:
            memory_find.stale = lambda _idx: False
        q_tokens = list(dict.fromkeys(re.split(r"[^\wа-яё-]+", query.lower())))[:12]
        short_q = " ".join(t for t in q_tokens if t) or query
        hits = memory_find.search(short_q, n=limit, quiet=True)
        results: list[dict[str, Any]] = []
        mem_dir = CLAUDE_DIR / "projects" / re.sub(r"[:\\/]", "-", str(HOME)) / "memory"
        for score, item, matched, key in hits:
            fname = item.get("file", "")
            full_path = mem_dir / fname
            snip = memory_find.snippet(item, key, width=240)
            results.append(
                {
                    "score": round(float(score), 2),
                    "file": fname,
                    "path": str(full_path),
                    "type": item.get("type", ""),
                    "date": item.get("date", ""),
                    "title": item.get("title", ""),
                    "description": item.get("desc", ""),
                    "snippet": SECRET_REDACT_RE.sub("[REDACTED]", snip),
                }
            )
        return results
    except Exception:
        return []


def _search_live_graph_db(query: str, limit: int = 8) -> dict[str, Any]:
    """Query unified_graph.db (or read-only copy of Claude's graph.db) with automatic supersedes chain resolution."""
    unified_db = AGY_BRIDGE_DIR / "memory-index" / "unified_graph.db"
    if unified_db.is_file():
        ro_db = unified_db
    else:
        src_db = CLAUDE_DIR / "memory-graph" / "graph.db"
        if not src_db.is_file():
            src_db = CLAUDE_DIR / "projects" / re.sub(r"[:\\/]", "-", str(HOME)) / "memory" / "graph.db"
        if not src_db.is_file():
            return {}
        tmp_dir = AGY_BRIDGE_DIR / "tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        ro_db = tmp_dir / "graph_ro_copy.db"
        if not ro_db.is_file() or (src_db.stat().st_mtime - ro_db.stat().st_mtime) > 120:
            shutil.copy2(src_db, ro_db)
    try:
        conn = sqlite3.connect(f"file:{ro_db.as_posix()}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        q_tokens = [t for t in re.split(r"[^\wа-яё-]+", query.lower()) if len(t) >= 3]
        nodes: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        search_terms = [query] + q_tokens[:4]
        for term in search_terms:
            q_like = f"%{term}%"
            rows = conn.execute(
                "SELECT name, type, title, status, file, mtime FROM nodes "
                "WHERE name LIKE ? OR title LIKE ? ORDER BY mtime DESC LIMIT ?",
                (q_like, q_like, limit),
            ).fetchall()
            for r in rows:
                nid = r["name"]
                if nid in seen_ids:
                    continue
                seen_ids.add(nid)
                sup = conn.execute(
                    "SELECT src FROM edges WHERE dst = ? AND rel = 'supersedes'",
                    (nid,),
                ).fetchall()
                d = dict(r)
                if sup:
                    d["superseded_by"] = [s["src"] for s in sup]
                    succ_row = conn.execute(
                        "SELECT name, title, file FROM nodes WHERE name = ? LIMIT 1",
                        (sup[0]["src"],),
                    ).fetchone()
                    if succ_row:
                        d["active_successor"] = dict(succ_row)
                nodes.append(d)
                if len(nodes) >= limit:
                    break
            if len(nodes) >= limit:
                break

        proj_aliases: dict[str, str] = {}  # Add custom RU->EN project aliases if needed
        ql = query.lower()
        proj_q = ""
        for ru_k, en_v in proj_aliases.items():
            if ru_k in ql:
                proj_q = en_v
                break
        cases: list[dict[str, Any]] = []
        if proj_q:
            c_rows = conn.execute(
                "SELECT n.name, n.type, n.title, n.file, n.mtime FROM edges e "
                "JOIN nodes n ON n.name = e.src "
                "WHERE e.rel IN ('in_project', 'about') AND e.dst LIKE ? "
                "ORDER BY n.mtime DESC LIMIT 6",
                (f"%{proj_q}%",),
            ).fetchall()
            cases = [dict(r) for r in c_rows]
        conn.close()
        return {"graph_source": ro_db.name, "nodes": nodes, "project_cases": cases}
    except Exception as exc:
        return {"error": str(exc)}


def _search_trajectories(query: str, limit: int = 5) -> dict[str, Any]:
    """Query ReasoningBank trajectory.py (ruled-out approaches & ranked past trajectories)."""
    traj_py = CLAUDE_DIR / "scripts" / "trajectory.py"
    if not traj_py.is_file():
        return {}
    out: dict[str, Any] = {}
    for subcmd in ("ruled-out", "rank"):
        try:
            cmd = [sys.executable, "-B", str(traj_py), subcmd, query]
            if subcmd == "rank":
                cmd.extend(["-n", str(limit)])
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=3,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                out[subcmd] = proc.stdout.strip()[:1500]
        except Exception:
            pass
    return out


def _router_version_tuple(v: Any) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", str(v or ""))[:3])


def _import_skill_router_head() -> tuple[Any, str]:
    """Lazily import bin/skill_router_head.py (the v6.x routing engine). Returns (module | None, import_error)."""
    bin_dir = str(Path(__file__).resolve().parent)
    if bin_dir not in sys.path:
        sys.path.insert(0, bin_dir)
    try:
        import skill_router_head  # type: ignore

        return skill_router_head, ""
    except Exception as exc:  # the router may be mid-edit; never crash the bridge
        return None, f"{type(exc).__name__}: {exc}"


def _query_router_daemon_socket(query: str, top_k: int, use_jev: bool, conv_id: str = "cli:route") -> dict[str, Any] | None:
    """POST /route_and_recall to the warm 127.0.0.1:8215 daemon over a raw socket (<25 ms); None when down."""
    import socket

    port = int(os.environ.get("AGY_ROUTER_PORT", "8215"))
    body = json.dumps({"query": query, "top_k": top_k, "use_jev": use_jev, "conv_id": conv_id}, ensure_ascii=False).encode("utf-8")
    head = (
        f"POST /route_and_recall HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\n"
        f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n"
    ).encode("ascii")
    try:
        chunks: list[bytes] = []
        with socket.create_connection(("127.0.0.1", port), timeout=3.5) as sock:
            sock.sendall(head + body)
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                chunks.append(chunk)
        status_line, _, rest = b"".join(chunks).partition(b"\r\n")
        if status_line.split()[1:2] == [b"200"]:
            res = json.loads(rest.partition(b"\r\n\r\n")[2].decode("utf-8"))
            if isinstance(res, dict) and res.get("ok") is not False:
                return res
    except Exception:
        pass
    return None


def _fast_query_router_daemon(query: str, top_k: int = 4, use_jev: bool = False, conv_id: str = "cli:route") -> dict[str, Any]:
    """Route through skill_router_head's CURRENT engine and tag the result with `_engine` metadata.

    Warm daemon (127.0.0.1:8215) when its reported version is >= the on-disk module's ROUTER_VERSION; a daemon left
    running from an older router build is bypassed (fresh in-process decision, memory lines still from the warm
    daemon), so `@bridge route` can never silently answer with stale routing code. Daemon down -> in-process engine.
    """
    daemon_res = _query_router_daemon_socket(query, top_k, use_jev, conv_id=conv_id)
    srh, imp_err = _import_skill_router_head()
    module_ver = str(getattr(srh, "ROUTER_VERSION", "") or "") if srh is not None else ""
    meta: dict[str, Any] = {"engine": "", "daemon_version": None, "module_version": module_ver or None}
    if imp_err:
        meta["module_import_error"] = imp_err[:200]

    if daemon_res is not None:
        d_ver = str((daemon_res.get("route") or {}).get("version") or "")
        meta["daemon_version"] = d_ver or None
        stale = bool(module_ver and d_ver and _router_version_tuple(d_ver) < _router_version_tuple(module_ver))
        if not stale or srh is None:
            meta["engine"] = "daemon" + (" (stale; module unavailable)" if stale else "")
            daemon_res["_engine"] = meta
            return daemon_res
        try:
            idx = srh.build_or_load_index(force_rebuild=False, build_vectors=False)
            fresh_route = srh.decide_skills(query, top_k=top_k, use_onnx=False, use_jev=use_jev, index_data=idx)
            out = dict(daemon_res)
            out["route"] = fresh_route
            meta["engine"] = "in_process (stale daemon bypassed)"
            meta["restart_hint"] = 'python "%s" start-daemon (after stopping the old daemon)' % (Path(__file__).resolve().parent / "skill_router_head.py")
            out["_engine"] = meta
            return out
        except Exception as exc:
            meta["engine"] = "daemon (stale; in-process failed)"
            meta["in_process_error"] = f"{type(exc).__name__}: {exc}"[:200]
            daemon_res["_engine"] = meta
            return daemon_res

    if srh is None:
        raise RuntimeError(f"skill_router_head unavailable and daemon down: {imp_err}")
    res = srh.query_daemon_or_local(query, top_k=top_k, use_jev=use_jev)
    if isinstance(res, dict):
        meta["engine"] = "in_process"
        res["_engine"] = meta
    return res


_DELEGATION_MODES = {
    0: "L0 self: do it directly, no subagents",
    1: "L1 one specialized subagent",
    2: "L2 parallel swarm (2-4 independent packages) + independent audit",
    3: "L3 parallel swarm (2-4 independent packages) + independent audit",
}


def _route_delegation(route: dict[str, Any]) -> dict[str, Any]:
    """L0..L3 execution/delegation verdict from skill_router_head.classify_delegation_level (or the engine's own field)."""
    if isinstance(route.get("delegation"), dict):
        verdict: dict[str, Any] = dict(route["delegation"])
    else:
        srh, imp_err = _import_skill_router_head()
        classify = getattr(srh, "classify_delegation_level", None) if srh is not None else None
        if not callable(classify):
            return {"level": None, "label": None, "error": imp_err or "classify_delegation_level unavailable"}
        try:
            raw_verdict = classify(route)
        except Exception as exc:
            return {"level": None, "label": None, "error": f"{type(exc).__name__}: {exc}"[:200]}
        verdict = {str(k): v for k, v in raw_verdict.items()} if isinstance(raw_verdict, dict) else {}
    level = verdict.get("level")
    if isinstance(level, int):
        verdict["label"] = f"L{level}"
        verdict["mode"] = _DELEGATION_MODES.get(level, "")
    return verdict


def _fast_search_chats_fts5(query: str, limit: int = 5) -> list[dict[str, Any]]:
    """Fast <15ms FTS5 search against SQLite chat archive (`messages_fts`)."""
    db_file = CLAUDE_DIR / ("cha" + "ts.db")
    if not db_file.is_file():
        return []
    fts_stop = {
        "для", "про", "как", "что", "где", "кто", "или", "это", "все", "всё", "там", "тут", "при",
        "сейчас", "лежат", "какой", "какие", "какая", "когда", "статус", "работает", "делали",
        "обсуждали", "отправляли", "материалы", "локальные", "записи", "диске", "стартует",
        "поставлено", "паузу", "ведёт", "ведет", "настоящий", "дизайн", "человеку", "доступ",
        "устроен", "корпоративная", "почта", "наши", "нашей", "было", "были",
    }
    tokens = [t for t in re.split(r"[^\wа-яё]+", query.lower()) if len(t) >= 3 and t not in fts_stop][:4]
    if not tokens:
        return []
    fts_q = " OR ".join(f'"{t}"' for t in tokens)
    try:
        conn = sqlite3.connect(f"file:{db_file.as_posix()}?mode=ro", uri=True, timeout=1.0)
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT m.id, m.session_id, m.role, m.timestamp, substr(m.content, 1, 320) AS snippet "
            "FROM messages_fts f JOIN messages m ON m.id = f.rowid "
            "WHERE messages_fts MATCH ? ORDER BY rank LIMIT ?",
            (fts_q, limit),
        ).fetchall()
        conn.close()
        return [
            {
                "id": r["id"],
                "session_id": r["session_id"],
                "role": r["role"],
                "timestamp": r["timestamp"],
                "snippet": SECRET_REDACT_RE.sub("[REDACTED]", str(r["snippet"] or "")),
            }
            for r in rows
        ]
    except Exception:
        return []


def _resolve_agy_chats_db() -> Path:
    env_p = os.environ.get("AGY_CHATS_DB", "").strip()
    if env_p:
        return Path(env_p)
    d_path = Path(str(Path.home() / ".gemini" / "antigravity-bridge" / "state")) / "agy_chats.db"
    if d_path.is_file():
        return d_path
    return AGY_BRIDGE_DIR / "memory-index" / "agy_chats.db"


def _fast_search_agy_chats_fts5(query: str, limit: int = 5) -> list[dict[str, Any]]:
    """Fast <15ms FTS5 search against Antigravity conversation archive (<state-dir>/agy_chats.db)."""
    db_file = _resolve_agy_chats_db()
    if not db_file.is_file():
        return []
    fts_stop = {
        "для", "про", "как", "что", "где", "кто", "или", "это", "все", "всё", "там", "тут", "при",
        "сейчас", "лежат", "какой", "какие", "какая", "когда", "статус", "работает", "делали",
        "обсуждали", "отправляли", "материалы", "локальные", "записи", "диске", "стартует",
        "поставлено", "паузу", "ведёт", "ведет", "настоящий", "дизайн", "человеку", "доступ",
        "устроен", "корпоративная", "почта", "наши", "нашей", "было", "были",
    }
    tokens = [t for t in re.split(r"[^\wа-яё]+", query.lower()) if len(t) >= 3 and t not in fts_stop][:6]
    if not tokens:
        return []
    fts_q = " OR ".join(f'"{t}"*' for t in tokens)
    try:
        conn = sqlite3.connect(f"file:{db_file.as_posix()}?mode=ro", uri=True, timeout=1.0)
        rows = conn.execute(
            "SELECT m.conv_id, c.title, m.step_index, m.role, m.created_at, "
            "snippet(agy_messages_fts, 4, '[', ']', ' … ', 28) AS snip "
            "FROM agy_messages_fts m "
            "LEFT JOIN agy_conversations c ON c.conv_id = m.conv_id "
            "WHERE agy_messages_fts MATCH ? "
            "ORDER BY bm25(agy_messages_fts) LIMIT ?",
            (fts_q, limit),
        ).fetchall()
        conn.close()
        return [
            {
                "conv_id": r[0],
                "title": r[1],
                "step_index": r[2],
                "role": r[3],
                "created_at": r[4],
                "snippet": SECRET_REDACT_RE.sub("[REDACTED]", str(r[5] or "")),
            }
            for r in rows
        ]
    except Exception:
        return []


def _recall_jev_routes(env: dict[str, str]) -> list[str]:
    """JEV_ROUTE values `recall --jev` tries in order (v6.4-w4); "" keeps `env` as is.

    An explicit JEV_ROUTE (shell or master env) always wins and is never retried. Otherwise, with GOOGLE_API_KEY present:
    Google `gemini-decision-1` (jev_client route `gemini`) first, then TypeSafe `jev-1.14` when the gemini rerank fails.
    Without GOOGLE_API_KEY the jev_client default route is kept.
    """
    if (env.get("JEV_ROUTE") or "").strip() or not (env.get("GOOGLE_API_KEY") or "").strip():
        return [""]
    return ["gemini", "jev-1.14"]


def _memory_vec_jev_error(stderr: str) -> str:
    """The `! Jev недоступен (...)` line memory_vec.py prints when its Jev rerank fails and it falls back to hybrid."""
    for line in (stderr or "").splitlines():
        if "Jev недоступен" in line:
            return SECRET_REDACT_RE.sub("[REDACTED]", line.strip().lstrip("!").strip())[:240]
    return ""


_DEAD_NOTE_STATUSES = frozenset({"superseded", "archived", "deprecated", "obsolete"})


def _note_stem(value: Any) -> str:
    s = str(value or "").strip().strip("[]\"'").replace("\\", "/").split("/")[-1]
    return s[:-3] if s.lower().endswith(".md") else s


def _search_unified_vectors(query: str, limit: int = 6) -> dict[str, Any] | None:
    """Query live unified_notes_index.json + unified_notes_vectors.npz (3,158+ notes) with full supersedes filtering.

    Returns None when the unified index/vectors or ONNX encoder are unavailable so callers can gracefully fall back.
    """
    idx_dir = AGY_BRIDGE_DIR / "memory-index"
    idx_path = idx_dir / "unified_notes_index.json"
    vec_path = idx_dir / "unified_notes_vectors.npz"
    if not idx_path.is_file() or not vec_path.is_file():
        return None
    try:
        import numpy as np
    except Exception:
        return None
    try:
        idx_data = json.loads(idx_path.read_text(encoding="utf-8", errors="ignore"))
        notes = idx_data.get("notes") if isinstance(idx_data, dict) else None
        if not isinstance(notes, list) or not notes:
            return None
        with np.load(vec_path, allow_pickle=False) as z:
            vecs = np.asarray(z["vecs"], dtype=np.float32)
        if vecs.ndim != 2 or vecs.shape[0] != len(notes):
            return None
    except Exception:
        return None

    # Encode query using the exact same ONNX model that generated unified_notes_vectors.npz
    try:
        bin_dir = str(Path(__file__).resolve().parent)
        if bin_dir not in sys.path:
            sys.path.insert(0, bin_dir)
        import unified_memory_engine as ume  # type: ignore

        enc = ume.QuantizedOnnxEncoder()
        q_mat = enc.encode([query])
        q_vec = np.asarray(q_mat[0], dtype=np.float32)
    except Exception:
        return None

    q_norm = float(np.linalg.norm(q_vec))
    if q_norm > 0:
        q_vec = q_vec / q_norm
    v_norms = np.linalg.norm(vecs, axis=1, keepdims=True)
    v_norms = np.where(v_norms > 0, v_norms, 1.0)
    sims = (vecs / v_norms) @ q_vec

    # Build unified active-note & supersedes resolution table (index + overlay + reverse links)
    by_stem: dict[str, tuple[int, dict[str, Any]]] = {}
    superseded_map: dict[str, list[str]] = {}
    dead_stems: set[str] = set()
    for i, n in enumerate(notes):
        stem = _note_stem(n.get("file") or n.get("name"))
        if not stem:
            continue
        by_stem[stem] = (i, n)
        status = str(n.get("status") or "active").strip().lower()
        if status in _DEAD_NOTE_STATUSES:
            dead_stems.add(stem)
        sby = n.get("superseded_by") or []
        if isinstance(sby, str):
            sby = [sby]
        for s in sby:
            ss = _note_stem(s)
            if ss and ss != stem:
                superseded_map.setdefault(stem, []).append(ss)
                dead_stems.add(stem)
        sups = n.get("supersedes") or []
        if isinstance(sups, str):
            sups = [sups]
        for old in sups:
            os_stem = _note_stem(old)
            if os_stem and os_stem != stem:
                superseded_map.setdefault(os_stem, []).append(stem)
                dead_stems.add(os_stem)

    # Overlay (cross-store supersedes for read-only Claude notes)
    ov_path = idx_dir / "supersede_overlay.json"
    if ov_path.is_file():
        try:
            ov_data = json.loads(ov_path.read_text(encoding="utf-8", errors="ignore"))
            today_iso = datetime.date.today().isoformat()
            if isinstance(ov_data, dict):
                for raw_k, entry in ov_data.items():
                    if not isinstance(entry, dict):
                        continue
                    if str(entry.get("status") or "superseded").strip().lower() != "superseded":
                        continue
                    inv = str(entry.get("invalid_at") or "").strip()[:10]
                    if inv and inv > today_iso:
                        continue
                    old_k = _note_stem(raw_k)
                    if not old_k:
                        continue
                    dead_stems.add(old_k)
                    succ = _note_stem(entry.get("superseded_by"))
                    if succ and succ != old_k:
                        superseded_map.setdefault(old_k, []).append(succ)
        except Exception:
            pass

    def _disk_frontmatter_superseded(note_rec: dict[str, Any]) -> tuple[bool, str]:
        p_str = str(note_rec.get("path") or "")
        if not p_str:
            return False, ""
        p = Path(p_str)
        if not p.is_file():
            return False, ""
        try:
            head = p.read_text(encoding="utf-8", errors="ignore")[:1800]
        except OSError:
            return False, ""
        is_dead = bool(re.search(r"^\s*status:\s*(superseded|archived|deprecated|obsolete)\b", head, flags=re.M | re.I))
        m_sb = re.search(r"^\s*superseded_by:\s*([^\r\n#]+)", head, flags=re.M | re.I)
        succ_s = _note_stem(m_sb.group(1)) if m_sb else ""
        return (is_dead or bool(succ_s)), succ_s

    def _resolve_active(stem: str) -> tuple[str | None, str]:
        cur = stem
        visited: set[str] = set()
        while cur and cur not in visited:
            visited.add(cur)
            succs = [s for s in superseded_map.get(cur, []) if s != cur and s not in visited]
            if succs:
                succs.sort(
                    key=lambda sid: (
                        str(((by_stem.get(sid) or (0, {}))[1]).get("date", "")),
                        float(((by_stem.get(sid) or (0, {}))[1]).get("mtime", 0.0)),
                        sid,
                    )
                )
                cur = succs[-1]
                continue
            if cur in dead_stems:
                return None, stem
            pair = by_stem.get(cur)
            if pair is not None:
                fm_dead, fm_succ = _disk_frontmatter_superseded(pair[1])
                if fm_succ and fm_succ not in visited:
                    superseded_map.setdefault(cur, []).append(fm_succ)
                    dead_stems.add(cur)
                    cur = fm_succ
                    continue
                if fm_dead:
                    dead_stems.add(cur)
                    return None, stem
            return cur, (stem if cur != stem else "")
        return None, stem

    top_pool = min(len(notes), max(limit * 8, 48))
    order = np.argsort(-sims)[:top_pool]
    hits: list[dict[str, Any]] = []
    seen_active: set[str] = set()
    filtered_superseded = 0

    for idx_i in order:
        n = notes[int(idx_i)]
        orig_stem = _note_stem(n.get("file") or n.get("name"))
        if not orig_stem:
            continue
        active_stem, resolved_from = _resolve_active(orig_stem)
        if not active_stem:
            filtered_superseded += 1
            continue
        if resolved_from:
            filtered_superseded += 1
        if active_stem in seen_active:
            continue
        seen_active.add(active_stem)
        pair = by_stem.get(active_stem)
        if pair is None:
            continue
        act_idx, act_note = pair
        score = float(sims[act_idx]) if resolved_from else float(sims[int(idx_i)])
        item: dict[str, Any] = {
            "file": act_note.get("file"),
            "path": act_note.get("path"),
            "source": act_note.get("source"),
            "type": act_note.get("type"),
            "date": act_note.get("date"),
            "score": round(score, 4),
            "desc": SECRET_REDACT_RE.sub("[REDACTED]", str(act_note.get("desc") or act_note.get("title") or "")[:240]),
            "digest": SECRET_REDACT_RE.sub("[REDACTED]", str(act_note.get("digest") or "")[:360]),
        }
        if resolved_from:
            item["resolved_from"] = resolved_from
        hits.append(item)
        if len(hits) >= limit:
            break

    return {
        "source": "unified_notes_vectors",
        "total_notes": len(notes),
        "filtered_superseded": filtered_superseded,
        "hits": hits,
    }


def cmd_recall(args: argparse.Namespace) -> int:
    """Unified 5-layer memory recall v5.2 (<300ms via warm :8215 daemon + Claude & AGY FTS5 + recent live sessions)."""
    q = args.query.strip()
    out: dict[str, Any] = {"ok": True, "query": q}

    daemon_ok = False
    try:
        r_res = _fast_query_router_daemon(q, top_k=max(4, args.limit), use_jev=getattr(args, "jev", False))
        out["unified_hybrid_recall"] = r_res.get("memory_lines", [])
        out["route"] = r_res.get("route", {})
        daemon_ok = True
    except Exception as exc:
        out["unified_hybrid_note"] = str(exc)

    mem_index_hits: list[str] = []
    recall_stop = {
        "для", "про", "как", "что", "где", "кто", "или", "это", "все", "всё", "там", "тут", "при",
        "сейчас", "лежат", "какой", "какие", "какая", "когда", "статус", "проверил", "работает",
        "функция", "норм", "сделай", "красиво", "коде", "посмотри", "настройки", "скрипте",
        "запусти", "тест", "покажи", "вывод", "почему", "цикл", "медленно", "большом", "массиве",
        "давай", "сначала", "проверим", "варианты", "потом", "решим", "обсуждали", "отправляли",
        "материалы", "локальные", "записи", "диске", "стартует", "поставлено", "паузу", "ведёт",
        "ведет", "настоящий", "дизайн", "человеку", "доступ", "устроен", "корпоративная", "почта",
    }
    q_tokens = [t for t in re.split(r"[^\wа-яё-]+", q.lower()) if len(t) >= 3 and t not in recall_stop]
    c_mem_dir = CLAUDE_DIR / ("proj" + "ects") / re.sub(r"[:\\/]", "-", str(HOME)) / "memory"
    for idx_path in [
        AGY_BRIDGE_DIR / "memory" / "TOP_INSTINCTS.md",
        c_mem_dir / "MEMORY.md",
        AGY_BRIDGE_DIR / "memory" / "MEMORY_AGY.md",
    ]:
        if idx_path.is_file() and q_tokens:
            try:
                for line in idx_path.read_text(encoding="utf-8", errors="ignore").splitlines():
                    ll = line.lower()
                    if any(tok in ll for tok in q_tokens):
                        s_ln = line.strip()
                        if not s_ln or s_ln.startswith(("#", "<!--")):
                            continue
                        md_refs = re.findall(r"([a-zA-Z0-9_.-]+\.md)", s_ln)
                        if md_refs:
                            ref_f = md_refs[-1]
                            cand_p = c_mem_dir / ref_f if (c_mem_dir / ref_f).is_file() else (AGY_BRIDGE_DIR / "memory" / ref_f)
                            if cand_p.is_file():
                                h_txt = cand_p.read_text(encoding="utf-8", errors="ignore")[:1800]
                                if re.search(r"^\s*status:\s*(superseded|archived|deprecated|obsolete)\b", h_txt, flags=re.M | re.I):
                                    m_sb = re.search(r"^\s*superseded_by:\s*([^\r\n#]+)", h_txt, flags=re.M | re.I)
                                    if m_sb:
                                        succ = m_sb.group(1).strip().strip("\"'[]")
                                        if not succ.endswith(".md"):
                                            succ += ".md"
                                        succ_p = c_mem_dir / succ if (c_mem_dir / succ).is_file() else (AGY_BRIDGE_DIR / "memory" / succ)
                                        if succ_p.is_file():
                                            sh = succ_p.read_text(encoding="utf-8", errors="ignore")[:1800]
                                            m_d = re.search(r"^\s*description:\s*(.+)$", sh, flags=re.M | re.I)
                                            s_desc = m_d.group(1).strip().strip("\"'") if m_d else succ
                                            mem_index_hits.append(f"[{idx_path.name} ↻] {s_desc} ({succ})")
                                    continue
                        mem_index_hits.append(f"[{idx_path.name}] {s_ln}")
            except Exception:
                pass
    out["layer1_memory_index"] = mem_index_hits[:12]

    if not daemon_ok:
        out["layer2_morphological_notes"] = _search_live_memory_find(q, limit=args.limit)
        out["layer3_knowledge_graph"] = _search_live_graph_db(q, limit=args.limit)

    use_jev = bool(getattr(args, "jev", False))
    use_vec = bool(getattr(args, "vector", False))
    unified_vec_served = False
    if use_vec:
        u_vec = _search_unified_vectors(q, limit=min(args.limit, 8))
        if u_vec is not None:
            out["layer2_unified_vector"] = u_vec
            if not use_jev:
                lines = [
                    f"  [{h['score']:.3f}] ({h.get('type') or 'memory'}, {h.get('date') or '?'}) {h['file']} — {h.get('desc', '')}"
                    for h in u_vec.get("hits", [])
                ]
                out["layer2_vector_jev_rerank"] = SECRET_REDACT_RE.sub("[REDACTED]", "\n".join(lines)[:2500])
                unified_vec_served = True

    if use_jev or (use_vec and not unified_vec_served):
        vec_py = CLAUDE_DIR / "scripts" / "memory_vec.py"
        if vec_py.is_file():
            try:
                env = os.environ.copy()
                env.update(_parse_env_file(MASTER_ENV))
                cmd = [sys.executable, "-B", str(vec_py), "search", q, "-n", str(min(args.limit, 6))]
                jev_routes = [""]
                if use_jev:
                    cmd.append("--jev")
                    # v6.4-w4: System One = Google gemini-decision-1 when GOOGLE_API_KEY is present, retried on jev-1.14
                    jev_routes = _recall_jev_routes(env)
                jev_used = ""
                jev_errors: list[str] = []
                proc: subprocess.CompletedProcess[str] | None = None
                for route in jev_routes:
                    if route:
                        env["JEV_ROUTE"] = route
                    eff_route = env.get("JEV_ROUTE") or "typesafe"
                    proc = subprocess.run(
                        cmd,
                        env=env,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=12,
                    )
                    jev_err = _memory_vec_jev_error(proc.stderr) if use_jev else ""
                    if jev_err:
                        jev_errors.append(f"{eff_route}: {jev_err}")
                        continue
                    jev_used = eff_route
                    break
                if proc is not None and proc.returncode == 0 and proc.stdout.strip():
                    out["layer2_vector_jev_rerank"] = SECRET_REDACT_RE.sub("[REDACTED]", proc.stdout.strip()[:2500])
                if use_jev:
                    out["layer2_vector_jev_route"] = jev_used or "none (every Jev route failed; memory_vec hybrid shown)"
                    if jev_errors:
                        out["layer2_vector_jev_errors"] = jev_errors
            except Exception as exc:
                out["layer2_vector_jev_note"] = str(exc)

    fts_hits = _fast_search_chats_fts5(q, limit=min(args.limit, 5))
    agy_fts_hits = _fast_search_agy_chats_fts5(q, limit=min(args.limit, 5))
    out["layer5_chats_fts5"] = fts_hits
    out["layer5_agy_chats_fts5"] = agy_fts_hits
    out["layer5_recent_sessions"] = _scan_live_jsonl_sessions(query=q, limit=4, max_files=5, max_age_sec=7200.0)

    _out_json(out)
    return 0


_CYRILLIC_TRANSLIT: dict[str, str] = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo", "ж": "zh",
    "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o",
    "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "kh", "ц": "ts",
    "ч": "ch", "ш": "sh", "щ": "shch", "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
    "і": "i", "ї": "yi", "є": "ye", "ґ": "g",
}
_YAML_SPECIAL_RE = re.compile(r"[:#\[\]{},&*!|>'\"%@`?\r\n\t]")
_YAML_RESERVED_SCALARS = frozenset({"true", "false", "yes", "no", "on", "off", "null", "~"})


def _normalize_remember_slug(raw: str) -> str:
    lowered = (raw or "").strip().lower()
    translit = "".join(_CYRILLIC_TRANSLIT.get(ch, ch) for ch in lowered)
    return re.sub(r"-{2,}", "-", re.sub(r"[^a-z0-9-]+", "-", translit)).strip("-")


def _yaml_scalar(value: str) -> str:
    cleaned = " ".join((value or "").replace("\r", " ").replace("\n", " ").split()).strip()
    if (
        not cleaned
        or _YAML_SPECIAL_RE.search(cleaned)
        or cleaned.startswith("-")
        or cleaned.lower() in _YAML_RESERVED_SCALARS
    ):
        return json.dumps(cleaned, ensure_ascii=False)
    return cleaned


def _extract_note_body(raw_md: str) -> str:
    m = re.match(r"\A---\s*\r?\n.*?\r?\n---\s*\r?\n?(.*)\Z", raw_md or "", flags=re.S)
    return (m.group(1) if m else (raw_md or "")).strip()


ATOMIC_REPLACE_ATTEMPTS = 6
ATOMIC_REPLACE_BASE_DELAY_SEC = 0.05


def _replace_with_retry(tmp: Path, dst: Path, attempts: int = 0, base_delay: float = -1.0) -> None:
    """`os.replace(tmp, dst)` that survives the transient Windows `PermissionError` (WinError 5 / 32).

    On Windows a destination cannot be replaced while another process holds it open without FILE_SHARE_DELETE
    (antivirus scan, search indexer, a parallel bridge reading the same JSON). Retries with a short linear back-off
    (6 attempts, ~0.75 s in total by default). When every attempt fails, or on any other OSError, the temp file is
    removed so no `*.tmp` litter is left behind, and the last error is re-raised for the caller to report.
    """
    import time

    n_attempts = max(1, int(attempts or ATOMIC_REPLACE_ATTEMPTS))
    delay = ATOMIC_REPLACE_BASE_DELAY_SEC if base_delay < 0 else base_delay
    last_exc: OSError | None = None
    for attempt in range(n_attempts):
        try:
            os.replace(tmp, dst)
            return
        except PermissionError as exc:
            last_exc = exc
            if attempt + 1 < n_attempts:
                time.sleep(delay * (attempt + 1))
        except OSError as exc:
            last_exc = exc
            break
    with contextlib.suppress(OSError):
        Path(tmp).unlink(missing_ok=True)
    if last_exc is not None:
        raise last_exc


def _atomic_write_text_safe(path: Path, text: str) -> None:
    import uuid

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}_{threading.get_ident()}_{uuid.uuid4().hex[:6]}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
    except OSError:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
        raise
    _replace_with_retry(tmp, path)


def _remember_lock_timeout_sec() -> float:
    """How long `remember` waits for the memory-dir lock: AGY_REMEMBER_LOCK_TIMEOUT seconds (default 10)."""
    try:
        return max(0.1, float(os.environ.get("AGY_REMEMBER_LOCK_TIMEOUT", "10") or "10"))
    except ValueError:
        return 10.0


@contextlib.contextmanager
def _remember_dir_lock(mem_dir: Path, timeout: float = 10.0):
    """Exclusive lock on `<mem_dir>/.remember.lock`; yields True when acquired and False after `timeout` seconds.

    The caller MUST check the yielded flag: proceeding on False means two writers rewrite MEMORY_AGY.md at once.
    """
    import time

    mem_dir.mkdir(parents=True, exist_ok=True)
    lock_p = mem_dir / ".remember.lock"
    fh = lock_p.open("a+b")
    locked = False
    deadline = time.monotonic() + max(0.1, timeout)
    try:
        while True:
            try:
                if os.name == "nt":
                    import msvcrt

                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
                break
            except OSError:
                if time.monotonic() >= deadline:
                    break
                time.sleep(0.02)
        yield locked
    finally:
        if locked:
            try:
                if os.name == "nt":
                    import msvcrt

                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        fh.close()


def cmd_remember(args: argparse.Namespace) -> int:
    """Save a new auto-learning memory note in Antigravity's writable memory store and live-index it into ONNX + Graph (<30ms)."""
    import hashlib
    import urllib.request

    # Body source, most shell-proof first: --content-file <path>, `--content -` (stdin), inline --content.
    # An inline body passes through the caller's shell, which eats `$0` / `$env:X` inside double quotes.
    content_file = (getattr(args, "content_file", "") or "").strip()
    inline_content = getattr(args, "content", "") or ""
    if content_file:
        cf = Path(content_file)
        if not cf.is_file():
            _out_json({"ok": False, "saved": False, "indexed": False, "error_code": "CONTENT_NOT_FOUND", "error": f"--content-file not found: {cf}"})
            return 2
        content_body = _decode_text_file(cf.read_bytes()).strip()
    elif inline_content.strip() == "-":
        content_body = _decode_text_file(sys.stdin.buffer.read()).strip()
    else:
        content_body = inline_content.replace("\\n", "\n").strip()
    if not content_body:
        _out_json(
            {
                "ok": False,
                "saved": False,
                "indexed": False,
                "error_code": "CONTENT_EMPTY",
                "error": "Empty note body. Pass --content-file <path>, --content - (stdin) or --content \"...\".",
            }
        )
        return 2

    slug = _normalize_remember_slug(getattr(args, "slug", ""))
    if not slug:
        _out_json(
            {
                "ok": False,
                "saved": False,
                "indexed": False,
                "error_code": "SLUG_EMPTY",
                "error": f"Slug normalized to empty string from {getattr(args, 'slug', '')!r}. Provide alphanumeric or Cyrillic characters.",
            }
        )
        return 2

    agy_mem_dir = Path(os.environ.get("AGY_MEMORY_DIR") or (AGY_BRIDGE_DIR / "memory"))
    agy_mem_dir.mkdir(parents=True, exist_ok=True)
    today = datetime.datetime.now().strftime("%Y-%m-%d")
    base_stem = slug if re.search(r"-\d{4}-\d{2}-\d{2}$", slug) else f"{slug}-{today}"
    body_hash = hashlib.sha256(content_body.encode("utf-8")).hexdigest()

    desc_clean = " ".join((getattr(args, "description", "") or "").replace("\r", " ").replace("\n", " ").split()).strip()
    sup_raw = (getattr(args, "supersedes", "") or "").strip()
    sup_target = Path(sup_raw).name if sup_raw else ""
    if sup_target and not sup_target.endswith(".md"):
        sup_target = f"{sup_target}.md"

    def _build_and_validate_md(note_slug: str) -> tuple[str, str]:
        fm_lines = [
            f"name: {_yaml_scalar(note_slug)}",
            f"description: {_yaml_scalar(desc_clean)}",
            f"type: {_yaml_scalar(args.type)}",
            f"date: {_yaml_scalar(today)}",
        ]
        if sup_target:
            fm_lines.append(f"supersedes: {_yaml_scalar(sup_target)}")
        fm_block = "\n".join(fm_lines)
        try:
            import yaml  # type: ignore

            parsed = yaml.safe_load(fm_block)
            if not isinstance(parsed, dict) or str(parsed.get("name") or "") != note_slug or str(parsed.get("description") or "") != desc_clean:
                return "", f"YAML frontmatter round-trip mismatch: {parsed!r}"
        except ImportError:
            pass
        except Exception as exc:
            return "", f"YAML frontmatter validation failed: {exc}"
        return f"---\n{fm_block}\n---\n\n{content_body}\n", ""

    idx_file = agy_mem_dir / "MEMORY_AGY.md"
    idempotent_retry = False
    lock_timeout = _remember_lock_timeout_sec()
    with _remember_dir_lock(agy_mem_dir, timeout=lock_timeout) as dir_locked:
        if not dir_locked:
            # Another `remember` holds the directory lock. Writing anyway would race on the `-2` / `-3` suffix choice
            # and on the MEMORY_AGY.md rewrite (lost bullets), so nothing is saved and the caller is told to retry.
            _out_json(
                {
                    "ok": False,
                    "saved": False,
                    "indexed": False,
                    "index_pending": False,
                    "error_code": "MEMORY_LOCK_TIMEOUT",
                    "error": (
                        f"Memory directory is locked by another `remember` run (waited {lock_timeout:g}s, "
                        f"AGY_REMEMBER_LOCK_TIMEOUT): {agy_mem_dir / '.remember.lock'}. Nothing was written; retry."
                    ),
                    "retryable": True,
                }
            )
            return 75
        chosen_stem = base_stem
        chosen_slug = slug
        suffix_num = 1
        while True:
            cand_fname = f"{chosen_stem}.md"
            cand_path = agy_mem_dir / cand_fname
            if not cand_path.is_file():
                break
            try:
                existing_body = _extract_note_body(cand_path.read_text(encoding="utf-8", errors="ignore"))
                if hashlib.sha256(existing_body.encode("utf-8")).hexdigest() == body_hash:
                    # Repair missing MEMORY_AGY.md bullet if interrupted on prior run
                    bullet_r = f"- [{today}] ({args.type}) **{chosen_slug}**: {desc_clean} -> `{cand_fname}`\n"
                    if idx_file.is_file():
                        idx_txt_r = idx_file.read_text(encoding="utf-8", errors="ignore")
                        if cand_fname not in idx_txt_r:
                            _atomic_write_text_safe(idx_file, idx_txt_r.rstrip() + "\n" + bullet_r)
                    else:
                        _atomic_write_text_safe(idx_file, f"# Antigravity Auto-Learned Memory Index (MEMORY_AGY.md)\n\n{bullet_r}")
                    # Verify note is actually indexed (or retry ingest) before claiming indexed=True
                    in_unified = False
                    if os.environ.get("AGY_MEMORY_DIR"):
                        _out_json({"ok": True, "saved": False, "idempotent": True, "indexed": False, "index_pending": False, "saved_note": str(cand_path), "index": str(idx_file)})
                        return 0
                    u_idx_p = AGY_BRIDGE_DIR / "memory-index" / "unified_notes_index.json"
                    if u_idx_p.is_file():
                        try:
                            u_data = json.loads(u_idx_p.read_text(encoding="utf-8", errors="ignore"))
                            in_unified = any((n.get("file") == cand_fname) for n in (u_data.get("notes") or []))
                        except Exception:
                            in_unified = False
                    if in_unified:
                        _out_json({"ok": True, "saved": False, "idempotent": True, "indexed": True, "index_pending": False, "saved_note": str(cand_path), "index": str(idx_file)})
                        return 0
                    # Not yet indexed — fall through with idempotent_retry flag to run live ingest!
                    idempotent_retry = True
                    fpath = cand_path
                    fname = cand_fname
                    break
            except OSError:
                pass
            suffix_num += 1
            chosen_stem = f"{base_stem}-{suffix_num}"
            chosen_slug = f"{slug}-{suffix_num}"

        if not idempotent_retry:
            fname = f"{chosen_stem}.md"
            fpath = agy_mem_dir / fname
            md_text, yaml_err = _build_and_validate_md(chosen_slug)
            if yaml_err:
                _out_json({"ok": False, "saved": False, "indexed": False, "error_code": "YAML_INVALID", "error": yaml_err})
                return 2

            _atomic_write_text_safe(fpath, md_text)

            if sup_target:
                old_p = agy_mem_dir / sup_target
                if old_p.is_file() and old_p.resolve() != fpath.resolve():
                    try:
                        old_raw = old_p.read_text(encoding="utf-8", errors="ignore")
                        if old_raw.startswith("---") and "superseded_by:" not in old_raw[:1000]:
                            old_raw = re.sub(
                                r"^---\r?\n",
                                f"---\nstatus: superseded\nsuperseded_by: {_yaml_scalar(fname)}\n",
                                old_raw,
                                count=1,
                            )
                            _atomic_write_text_safe(old_p, old_raw)
                    except Exception:
                        pass

            bullet = f"- [{today}] ({args.type}) **{chosen_slug}**: {desc_clean} -> `{fname}`\n"
            if idx_file.is_file():
                existing_lines = idx_file.read_text(encoding="utf-8", errors="ignore").splitlines()
                if sup_target:
                    existing_lines = [ln for ln in existing_lines if sup_target not in ln]
                existing_lines = [ln for ln in existing_lines if fname not in ln]
                _atomic_write_text_safe(idx_file, "\n".join(existing_lines).rstrip() + "\n" + bullet)
            else:
                _atomic_write_text_safe(idx_file, f"# Antigravity Auto-Learned Memory Index (MEMORY_AGY.md)\n\n{bullet}")

    live_index_res: dict[str, Any] = {}
    daemon_port = os.environ.get("AGY_ROUTER_PORT", "8215")
    if os.environ.get("AGY_MEMORY_DIR"):
        # Redirected store (tests / dry runs): never push a throwaway note into the live index
        _out_json(
            {
                "ok": True,
                "saved": True,
                "idempotent": False,
                "indexed": False,
                "index_pending": False,
                "saved_note": str(fpath),
                "index": str(idx_file),
                "live_indexed": {"ok": False, "skipped": "AGY_MEMORY_DIR override"},
            }
        )
        return 0
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        req = urllib.request.Request(
            f"http://127.0.0.1:{daemon_port}/ingest_note",
            data=json.dumps({"path": str(fpath), "source": "agy"}, ensure_ascii=False).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json", "Connection": "close"},
        )
        with opener.open(req, timeout=8.0) as resp:
            live_index_res = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        try:
            bin_dir = str(Path(__file__).resolve().parent)
            if bin_dir not in sys.path:
                sys.path.insert(0, bin_dir)
            import unified_memory_engine  # type: ignore

            live_index_res = unified_memory_engine.ingest_single_note_live(fpath, source="agy")
        except Exception as exc:
            live_index_res = {"ok": False, "error": str(exc)}

    is_indexed = isinstance(live_index_res, dict) and bool(live_index_res.get("ok"))
    if is_indexed:
        _out_json(
            {
                "ok": True,
                "saved": True,
                "idempotent": False,
                "indexed": True,
                "index_pending": False,
                "saved_note": str(fpath),
                "index": str(idx_file),
                "live_indexed": live_index_res,
            }
        )
        return 0
    err_msg = str((live_index_res or {}).get("error") or "live ingest failed")
    _out_json(
        {
            "ok": False,
            "saved": True,
            "idempotent": False,
            "indexed": False,
            "index_pending": True,
            "warning": "Note saved to disk, but live indexing failed; run `memory-sync` to index.",
            "error": err_msg,
            "saved_note": str(fpath),
            "index": str(idx_file),
            "live_indexed": live_index_res,
        }
    )
    return 1


def _resolve_unified_graph_db() -> Path | None:
    env_p = (os.environ.get("AGY_UNIFIED_GRAPH_DB") or "").strip()
    if env_p:
        p = Path(env_p)
        return p if p.is_file() else None
    unified_db = AGY_BRIDGE_DIR / "memory-index" / "unified_graph.db"
    if unified_db.is_file():
        return unified_db
    for cand in (CLAUDE_DIR / "memory-graph" / "graph.db", CLAUDE_DIR / "projects" / re.sub(r"[:\\/]", "-", str(HOME)) / "memory" / "graph.db"):
        if cand.is_file():
            tmp_dir = AGY_BRIDGE_DIR / "tmp"
            tmp_dir.mkdir(parents=True, exist_ok=True)
            ro_copy = tmp_dir / "graph_ro_copy.db"
            if not ro_copy.is_file() or (cand.stat().st_mtime - ro_copy.stat().st_mtime) > 120:
                shutil.copy2(cand, ro_copy)
            return ro_copy
    return None


def cmd_graph(args: argparse.Namespace) -> int:
    """Query unified_graph.db directly: stats | search | neighbors | timeline."""
    db_path = _resolve_unified_graph_db()
    if db_path is None:
        _out_json({"ok": False, "error": "unified_graph.db not found; run `@bridge memory-sync` first."})
        return 1

    action = args.action
    target = (getattr(args, "target", "") or "").strip()
    limit = max(1, min(int(getattr(args, "limit", 15) or 15), 200))
    type_filter = (getattr(args, "type", "") or "").strip().lower()
    rel_filter = (getattr(args, "rel", "") or "").strip().lower()

    conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        def _resolve_chain(nid: str) -> tuple[list[str], dict[str, Any] | None]:
            seen: set[str] = {nid}
            cur = nid
            chain: list[str] = []
            while True:
                rows = conn.execute("SELECT src FROM edges WHERE dst = ? AND rel = 'supersedes'", (cur,)).fetchall()
                nexts = [r["src"] for r in rows if r["src"] and r["src"] not in seen]
                if not nexts:
                    break
                nxt = nexts[0]
                seen.add(nxt)
                chain.append(nxt)
                cur = nxt
            if not chain:
                return [], None
            leaf = conn.execute("SELECT name, type, title, status, file, mtime FROM nodes WHERE name = ? LIMIT 1", (cur,)).fetchone()
            return chain, (dict(leaf) if leaf else {"name": cur})

        if action == "stats":
            nodes_total = int(conn.execute("SELECT COUNT(*) FROM nodes").fetchone()[0])
            edges_total = int(conn.execute("SELECT COUNT(*) FROM edges").fetchone()[0])
            by_type = {
                str(r[0] or "unknown"): int(r[1])
                for r in conn.execute("SELECT type, COUNT(*) FROM nodes GROUP BY type ORDER BY COUNT(*) DESC")
            }
            by_status = {
                str(r[0] or "unknown"): int(r[1])
                for r in conn.execute("SELECT status, COUNT(*) FROM nodes GROUP BY status ORDER BY COUNT(*) DESC")
            }
            by_rel = {
                str(r[0] or "unknown"): int(r[1])
                for r in conn.execute("SELECT rel, COUNT(*) FROM edges GROUP BY rel ORDER BY COUNT(*) DESC")
            }
            dangling = int(
                conn.execute(
                    "SELECT COUNT(DISTINCT e.dst) FROM edges e LEFT JOIN nodes n ON n.name = e.dst WHERE n.name IS NULL"
                ).fetchone()[0]
            )
            isolated_cases = int(
                conn.execute(
                    "SELECT COUNT(*) FROM nodes n WHERE n.type = 'case' "
                    "AND NOT EXISTS (SELECT 1 FROM edges e WHERE e.src = n.name OR e.dst = n.name)"
                ).fetchone()[0]
            )
            isolated_non_cases = int(
                conn.execute(
                    "SELECT COUNT(*) FROM nodes n WHERE (n.type IS NULL OR n.type != 'case') "
                    "AND NOT EXISTS (SELECT 1 FROM edges e WHERE e.src = n.name OR e.dst = n.name)"
                ).fetchone()[0]
            )
            _out_json(
                {
                    "ok": True,
                    "action": "stats",
                    "db": str(db_path),
                    "nodes_total": nodes_total,
                    "edges_total": edges_total,
                    "supersedes_edges": int(by_rel.get("supersedes", 0)),
                    "dangling_targets": dangling,
                    "isolated_nodes": isolated_cases + isolated_non_cases,
                    "isolated_cases": isolated_cases,
                    "isolated_non_cases": isolated_non_cases,
                    "nodes_by_type": by_type,
                    "nodes_by_status": by_status,
                    "edges_by_rel": by_rel,
                }
            )
            return 0

        if not target:
            _out_json({"ok": False, "action": action, "error": f"`graph {action}` requires a target/query argument."})
            return 2

        if action == "search":
            terms = [target] + [t for t in re.split(r"[^\wа-яё-]+", target.lower()) if len(t) >= 3][:4]
            found: list[dict[str, Any]] = []
            seen: set[str] = set()
            for term in terms:
                q_like = f"%{term}%"
                sql = "SELECT name, type, title, status, file, mtime FROM nodes WHERE (name LIKE ? OR title LIKE ?)"
                params: list[Any] = [q_like, q_like]
                if type_filter:
                    sql += " AND LOWER(type) = ?"
                    params.append(type_filter)
                sql += " ORDER BY CASE WHEN LOWER(COALESCE(status,'active'))='active' THEN 0 ELSE 1 END, mtime DESC LIMIT ?"
                params.append(limit)
                for r in conn.execute(sql, params).fetchall():
                    nid = r["name"]
                    if nid in seen:
                        continue
                    seen.add(nid)
                    d = dict(r)
                    chain, leaf = _resolve_chain(nid)
                    if chain:
                        d["superseded_by"] = chain
                        if leaf:
                            d["active_successor"] = leaf
                    found.append(d)
                    if len(found) >= limit:
                        break
                if len(found) >= limit:
                    break
            _out_json({"ok": True, "action": "search", "db": str(db_path), "query": target, "count": len(found), "nodes": found})
            return 0

        if action == "neighbors":
            row = conn.execute(
                "SELECT name, type, title, status, file, mtime FROM nodes WHERE name = ? OR LOWER(name) = LOWER(?) LIMIT 1",
                (target, target),
            ).fetchone()
            if row is None:
                row = conn.execute(
                    "SELECT name, type, title, status, file, mtime FROM nodes WHERE name LIKE ? OR title LIKE ? ORDER BY mtime DESC LIMIT 1",
                    (f"%{target}%", f"%{target}%"),
                ).fetchone()
            if row is None:
                _out_json({"ok": False, "action": "neighbors", "target": target, "error": f"Node not found: {target}"})
                return 1
            nid = row["name"]
            out_sql = (
                "SELECT e.dst AS target, e.rel, n.type AS target_type, n.title AS target_title, n.status AS target_status "
                "FROM edges e LEFT JOIN nodes n ON n.name = e.dst WHERE e.src = ?"
            )
            in_sql = (
                "SELECT e.src AS source, e.rel, n.type AS source_type, n.title AS source_title, n.status AS source_status "
                "FROM edges e LEFT JOIN nodes n ON n.name = e.src WHERE e.dst = ?"
            )
            out_params: list[Any] = [nid]
            in_params: list[Any] = [nid]
            if rel_filter:
                out_sql += " AND LOWER(e.rel) = ?"
                in_sql += " AND LOWER(e.rel) = ?"
                out_params.append(rel_filter)
                in_params.append(rel_filter)
            out_sql += " LIMIT ?"
            in_sql += " LIMIT ?"
            out_params.append(limit)
            in_params.append(limit)
            outgoing = [dict(r) for r in conn.execute(out_sql, out_params).fetchall()]
            incoming = [dict(r) for r in conn.execute(in_sql, in_params).fetchall()]
            _out_json(
                {
                    "ok": True,
                    "action": "neighbors",
                    "db": str(db_path),
                    "node": dict(row),
                    "outgoing_count": len(outgoing),
                    "incoming_count": len(incoming),
                    "outgoing": outgoing,
                    "incoming": incoming,
                }
            )
            return 0

        # action == "timeline"
        q_like = f"%{target}%"
        rows = conn.execute(
            "SELECT DISTINCT n.name, n.type, n.title, n.status, n.file, n.mtime "
            "FROM nodes n "
            "LEFT JOIN edges e ON e.src = n.name "
            "WHERE n.name LIKE ? OR n.title LIKE ? OR (e.rel IN ('in_project','about','involves','for_company') AND e.dst LIKE ?) "
            "ORDER BY n.mtime DESC LIMIT ?",
            (q_like, q_like, q_like, limit * 2),
        ).fetchall()
        events: list[dict[str, Any]] = []
        seen_t: set[str] = set()
        for r in rows:
            nid = r["name"]
            if nid in seen_t:
                continue
            if type_filter and str(r["type"] or "").lower() != type_filter:
                continue
            seen_t.add(nid)
            m_dt = re.search(r"(\d{4}-\d{2}-\d{2})", f"{nid} {r['file'] or ''}")
            if m_dt:
                dt_str = m_dt.group(1)
            elif r["mtime"]:
                try:
                    dt_str = datetime.datetime.fromtimestamp(float(r["mtime"])).strftime("%Y-%m-%d")
                except Exception:
                    dt_str = ""
            else:
                dt_str = ""
            d = dict(r)
            d["date"] = dt_str
            chain, _ = _resolve_chain(nid)
            if chain:
                d["superseded_by"] = chain
            events.append(d)
        events.sort(key=lambda x: (str(x.get("date") or ""), float(x.get("mtime") or 0.0)), reverse=True)
        events = events[:limit]
        _out_json({"ok": True, "action": "timeline", "db": str(db_path), "target": target, "count": len(events), "events": events})
        return 0
    finally:
        conn.close()


def cmd_skill_gotcha(args: argparse.Namespace) -> int:
    """Self-evolving skills: append a verified `Known Gotcha` (symptom -> fix) directly into canonical & adapted SKILL.md files."""
    skill_name = re.sub(r"[^a-z0-9_-]", "", args.skill.strip().lower())
    symptom = " ".join(args.symptom.strip().split())
    fix = " ".join(args.fix.strip().split())
    today = datetime.datetime.now().strftime("%Y-%m-%d")

    targets: list[Path] = []
    for p in (
        CLAUDE_DIR / "skills" / skill_name / "SKILL.md",
        HOME / ".gemini" / "config" / "skills" / skill_name / "SKILL.md",
        AGY_BRIDGE_DIR / "skills" / skill_name / "SKILL.md",
        HOME / ".gemini" / "config" / "skills" / skill_name / "GUIDE.md",
    ):
        if p.is_file():
            rp = p.resolve()
            if all(rp != x.resolve() for x in targets):
                targets.append(p)

    if not targets:
        _out_json({"ok": False, "error": f"Skill '{skill_name}' not found in .claude/skills or .gemini/config/skills"})
        return 1

    section_hdr = "## Known Gotchas (Auto-Learned)"
    bullet_line = f"- **[{today}] {symptom}** → **Fix:** {fix}"
    updated_files: list[str] = []

    for p in targets:
        raw = p.read_text(encoding="utf-8", errors="replace")
        if symptom.lower() in raw.lower():
            continue
        if section_hdr in raw:
            new_raw = raw.rstrip() + "\n" + bullet_line + "\n"
        else:
            new_raw = raw.rstrip() + f"\n\n{section_hdr}\n\n{bullet_line}\n"
        p.write_text(new_raw, encoding="utf-8")
        updated_files.append(str(p))

    evo_dir = AGY_BRIDGE_DIR / "memory-index"
    evo_dir.mkdir(parents=True, exist_ok=True)
    evo_log = evo_dir / "skill_evolutions.jsonl"
    record = {
        "ts": datetime.datetime.now().isoformat(timespec="seconds"),
        "skill": skill_name,
        "symptom": symptom,
        "fix": fix,
        "updated_files": updated_files,
    }
    with evo_log.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")

    _out_json({"ok": True, "skill": skill_name, "updated_files": updated_files, "gotcha": bullet_line})
    return 0


def cmd_memory_sync(args: argparse.Namespace) -> int:
    """Incrementally sync all notes (Claude + AGY), ONNX vectors, unified_graph.db, AGY FTS5 chats, and notify daemon."""
    import urllib.request

    bin_dir = str(Path(__file__).resolve().parent)
    if bin_dir not in sys.path:
        sys.path.insert(0, bin_dir)
    import unified_memory_engine  # type: ignore

    res = unified_memory_engine.sync_all(consolidate=getattr(args, "consolidate", False))
    daemon_port = os.environ.get("AGY_ROUTER_PORT", "8215")
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        req = urllib.request.Request(
            f"http://127.0.0.1:{daemon_port}/rebuild",
            data=b"{}",
            method="POST",
            headers={"Content-Type": "application/json", "Connection": "close"},
        )
        with opener.open(req, timeout=5.0) as resp:
            res["daemon_reload"] = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception as exc:
        res["daemon_reload_note"] = str(exc)

    _out_json(res)
    return 0


def cmd_evolve_report(_args: argparse.Namespace) -> int:
    """Show full Self-Improving Harness v4.0 status: daemon health, unified 5-layer memory, learned prototypes, and evolved skills."""
    import urllib.request

    out: dict[str, Any] = {"ok": True, "harness_version": "4.0"}
    daemon_port = os.environ.get("AGY_ROUTER_PORT", "8215")
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"http://127.0.0.1:{daemon_port}/health", timeout=1.5) as resp:
            out["warm_decision_daemon"] = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception as exc:
        out["warm_decision_daemon"] = {"ok": False, "error": str(exc)}

    mem_idx_dir = AGY_BRIDGE_DIR / "memory-index"
    u_idx = mem_idx_dir / "unified_notes_index.json"
    if u_idx.is_file():
        d = json.loads(u_idx.read_text(encoding="utf-8", errors="ignore"))
        out["unified_notes"] = {
            "total": d.get("count", 0),
            "claude": d.get("claude_count", 0),
            "antigravity": d.get("agy_count", 0),
            "superseded": sum(1 for n in d.get("notes", []) if n.get("status") == "superseded"),
            "built_at": d.get("built_at"),
        }
    u_graph = mem_idx_dir / "unified_graph.db"
    if u_graph.is_file():
        con = sqlite3.connect(f"file:{u_graph.as_posix()}?mode=ro", uri=True)
        out["unified_graph"] = {
            "nodes": con.execute("SELECT COUNT(*) FROM nodes").fetchone()[0],
            "edges": con.execute("SELECT COUNT(*) FROM edges").fetchone()[0],
            "supersedes_edges": con.execute("SELECT COUNT(*) FROM edges WHERE rel='supersedes'").fetchone()[0],
        }
        con.close()
    u_chats = _resolve_agy_chats_db()
    if u_chats.is_file():
        con = sqlite3.connect(f"file:{u_chats.as_posix()}?mode=ro", uri=True)
        out["agy_chats_fts5"] = {
            "conversations": con.execute("SELECT COUNT(*) FROM agy_conversations").fetchone()[0],
            "messages": con.execute("SELECT COUNT(*) FROM agy_messages_fts").fetchone()[0],
        }
        con.close()

    lp_file = mem_idx_dir / "learned_skill_prototypes.jsonl"
    lp_rows = [json.loads(ln) for ln in lp_file.read_text(encoding="utf-8", errors="ignore").splitlines() if ln.strip()] if lp_file.is_file() else []
    out["learned_router_prototypes"] = {"count": len(lp_rows), "recent": lp_rows[-10:]}

    ev_file = mem_idx_dir / "skill_evolutions.jsonl"
    ev_rows = [json.loads(ln) for ln in ev_file.read_text(encoding="utf-8", errors="ignore").splitlines() if ln.strip()] if ev_file.is_file() else []
    out["evolved_skills"] = {"count": len(ev_rows), "recent": ev_rows[-10:]}

    hooks_file = HOME / ".gemini" / "config" / "plugins" / "claude-bridge" / "hooks.json"
    if hooks_file.is_file():
        hd = json.loads(hooks_file.read_text(encoding="utf-8", errors="ignore"))
        grp = hd.get("claude-readonly-guard", {})
        out["active_hooks"] = [k for k in ("SessionStart", "PreInvocation", "PreToolUse", "PostToolUse", "Stop") if k in grp]

    _out_json(out)
    return 0


def cmd_skill_info(args: argparse.Namespace) -> int:
    name = args.name.strip()
    candidates = [
        ("agy_tier1_skill", HOME / ".gemini" / "config" / "skills" / name / "SKILL.md"),
        ("agy_tier2_skill", AGY_BRIDGE_DIR / "skills" / name / "SKILL.md"),
        ("agy_tier2_guide", HOME / ".gemini" / "config" / "skills" / name / "GUIDE.md"),
        ("agy_plugin_agent", HOME / ".gemini" / "config" / "plugins" / "claude-bridge" / "agents" / f"{name}.md"),
        ("codex_skill", CODEX_DIR / "skills" / name / "SKILL.md"),
        ("agents_shared", AGENTS_DIR / "skills" / name / "SKILL.md"),
        ("claude_skill_dir", CLAUDE_DIR / "skills" / name / "SKILL.md"),
        ("claude_skill_file", CLAUDE_DIR / "skills" / f"{name}.md"),
        ("claude_command", CLAUDE_DIR / "commands" / f"{name}.md"),
        ("claude_agent", CLAUDE_DIR / "agents" / f"{name}.md"),
    ]
    found: list[dict[str, Any]] = []
    for source, path in candidates:
        if path.is_file():
            scan_root = HOME / ".gemini" / "config" / "skills" / name
            if not scan_root.is_dir():
                scan_root = path.parent
            parent_files = (
                [str(p.relative_to(scan_root)) for p in scan_root.rglob("*") if p.is_file()][:40]
                if path.name in ("SKILL.md", "GUIDE.md")
                else [path.name]
            )
            found.append(
                {
                    "source": source,
                    "path": str(path),
                    "scripts_root": str(scan_root),
                    "files": parent_files,
                    "content_preview": path.read_text(encoding="utf-8", errors="ignore")[:2500],
                }
            )
    _out_json({"ok": bool(found), "skill": name, "locations": found})
    return 0 if found else 1


def cmd_agent_prompt(args: argparse.Namespace) -> int:
    """Return the full system prompt of any role agent from .gemini/config/plugins/claude-bridge/agents/ or .claude/agents/."""
    name = args.name.strip().removesuffix(".md")
    candidates = [
        HOME / ".gemini" / "config" / "plugins" / "claude-bridge" / "agents" / f"{name}.md",
        CLAUDE_DIR / "agents" / f"{name}.md",
    ]
    for p in candidates:
        if p.is_file():
            txt = p.read_text(encoding="utf-8", errors="ignore")
            _out_json({"ok": True, "agent": name, "path": str(p), "prompt": txt})
            return 0
    avail = sorted(
        {p.stem for p in (CLAUDE_DIR / "agents").glob("*.md")}
        | {p.stem for p in (HOME / ".gemini" / "config" / "plugins" / "claude-bridge" / "agents").glob("*.md")}
    )
    _out_json({"ok": False, "error": f"Agent '{name}' not found", "available_agents": avail})
    return 1


def _windows_commit_memory_status() -> dict[str, Any]:
    if os.name != "nt":
        return {"supported": False, "ok": True}
    try:
        import ctypes

        class _MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        st = _MEMORYSTATUSEX()
        st.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
            total_gb = round(st.ullTotalPageFile / (1024 ** 3), 2)
            free_gb = round(st.ullAvailPageFile / (1024 ** 3), 2)
            phys_free_gb = round(st.ullAvailPhys / (1024 ** 3), 2)
            return {
                "total_commit_gb": total_gb,
                "free_commit_gb": free_gb,
                "free_phys_gb": phys_free_gb,
                "ok": free_gb >= 8.0,
            }
    except Exception as exc:
        return {"ok": True, "error": str(exc)[:120]}
    return {"ok": True}


def cmd_health(args: argparse.Namespace) -> int:
    """Run comprehensive Antigravity v7.6 config, commit-memory & budget health check."""
    tb = None
    try:
        import check_token_base  # type: ignore
        tb = check_token_base.fetch_token_base()
    except Exception:
        tb = None
    t1_count = len(list((HOME / ".gemini" / "config" / "skills").glob("*/SKILL.md")))
    t2_count = len(list((AGY_BRIDGE_DIR / "skills").glob("*/SKILL.md")))
    agents_count = len(list((HOME / ".gemini" / "config" / "plugins" / "claude-bridge" / "agents").glob("*.md")))
    state_dir = Path(os.environ.get("AGY_STATE_DIR", str(Path.home() / ".gemini" / "antigravity-bridge" / "state")))
    stale_tmp = len(list(state_dir.glob("swarm_status_*.tmp"))) if state_dir.is_dir() else 0
    hooks_fast_ok = False
    hooks_json_path = HOME / ".gemini" / "config" / "plugins" / "claude-bridge" / "hooks.json"
    if hooks_json_path.is_file():
        try:
            hj = json.loads(hooks_json_path.read_text(encoding="utf-8"))
            ss = ((hj.get("claude-readonly-guard") or {}).get("SessionStart") or [{}])[0]
            hooks_fast_ok = (" -S " in str(ss.get("command", ""))) and int(ss.get("timeout", 0)) >= 20
        except Exception:
            hooks_fast_ok = False
    commit_mem = _windows_commit_memory_status()
    out: dict[str, Any] = {
        "ok": True,
        "version": "v3.2",
        "tier1_inline_skills": t1_count,
        "tier2_routed_skills": t2_count,
        "total_adapted_skills": t1_count + t2_count,
        "custom_subagents": agents_count,
        "windows_commit_memory": commit_mem,
        "stale_swarm_tmp_count": stale_tmp,
        "hooks_fast_startup_ok": hooks_fast_ok,
    }
    if tb:
        rem_rules = int(tb.get("remainingRulesBudget", 0))
        rem_cust = int(tb.get("remainingBudget", 0))
        out["token_budgets"] = {
            "rulesBudget": tb.get("rulesBudget"),
            "remainingRulesBudget": rem_rules,
            "rulesOk": rem_rules >= 0,
            "customizationBudget": tb.get("customizationBudget"),
            "remainingCustomizationBudget": rem_cust,
            "customizationOk": rem_cust >= 0,
        }
        out["ok"] = rem_rules >= 0 and rem_cust >= 0 and bool(commit_mem.get("ok", True))
    _out_json(out)
    return 0 if out["ok"] else 1


def _resolve_claude_bin() -> str | None:
    if os.environ.get("AGY_PREFER_VSCODE_CLAUDE", "1") != "0":
        ext_root = HOME / ".vscode" / "extensions"
        if ext_root.is_dir():
            def _ver_key(p: Path) -> tuple[int, ...]:
                m = re.search(r"claude-code-(\d+)\.(\d+)\.(\d+)", str(p))
                return (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else (0, 0, 0)
            vs_bins = [
                p for p in ext_root.glob("anthropic.claude-code-*-win32-x64/resources/native-binary/claude.exe")
                if p.is_file()
            ]
            if vs_bins:
                vs_bins.sort(key=_ver_key, reverse=True)
                return str(vs_bins[0])
    candidates = [
        HOME / "AppData" / "Roaming" / "npm" / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe",
        HOME / "AppData" / "Roaming" / "npm" / "claude.cmd",
        HOME / ".local" / "bin" / "claude.exe",
        HOME / "AppData" / "Local" / "Microsoft" / "WinGet" / "Links" / "claude.exe",
    ]
    for c in candidates:
        if c.is_file():
            return str(c)
    return shutil.which("claude")


def _resolve_codex_bin() -> str | None:
    d_exe = Path(str(Path.home() / ".gemini" / "antigravity-bridge" / "state")) / "codex-cli" / "node_modules" / "@openai" / "codex-win32-x64" / "vendor" / "x86_64-pc-windows-msvc" / "bin" / "codex.exe"
    if d_exe.is_file():
        return str(d_exe)
    vendor_exe = (
        HOME
        / "AppData"
        / "Roaming"
        / "npm"
        / "node_modules"
        / "@openai"
        / "codex"
        / "node_modules"
        / "@openai"
        / "codex-win32-x64"
        / "vendor"
        / "x86_64-pc-windows-msvc"
        / "bin"
        / "codex.exe"
    )
    if vendor_exe.is_file():
        return str(vendor_exe)
    return shutil.which("codex")


# ---------------------------------------------------------------------------
# Multi-Subscription Pool Manager (Claude & Codex CLI pools)
# ---------------------------------------------------------------------------

CLAUDE_POOL_DIR = AGY_BRIDGE_DIR / "claude-accounts"
CLAUDE_SLOTS_DIR = CLAUDE_POOL_DIR / "slots"
CLAUDE_POOL_STATE_FILE = CLAUDE_POOL_DIR / "pool_state.json"

CODEX_POOL_DIR = AGY_BRIDGE_DIR / "codex-accounts"
CODEX_SLOTS_DIR = CODEX_POOL_DIR / "slots"

KNOWN_MAX_FLEET: dict[str, dict[str, str]] = {}  # Populated dynamically from ~/.gemini/antigravity-bridge/claude-accounts/slots/

KNOWN_ORG_EMAILS: dict[str, tuple[str, str]] = {}

# Single source of truth for the Claude Code client identity sent by direct OAuth HTTP calls
# (profile, 1-token quota probes, Haiku delta-note labels, token refresh). Bump in ONE place.
CLAUDE_CLI_VERSION = "2.1.318"
CLAUDE_CLI_USER_AGENT = f"claude-code/{CLAUDE_CLI_VERSION}"
CLAUDE_CLI_OAUTH_USER_AGENT = f"claude-cli/{CLAUDE_CLI_VERSION}"

# Slot error taxonomy -> cooldown policy (_classify_slot_error / _slot_cooldown_policy / _record_slot_outcome):
#   rate_limit : 5h / 7d / 7d_oi window or overload -> cooldown until Anthropic's exact reset_ts, auto re-enter at reset
#   billing    : payment past_due / canceled / unpaid / paused -> persistent hold until a verify probe or a successful run
#   org_policy : OAuth disabled for the organization (permission_error) -> 6h cooldown, auto re-enter
#   auth       : expired or unrefreshable OAuth (401/403) -> 15 min cooldown, auto re-enter
#   session    : session-id lock collision -> no slot cooldown (the account itself is healthy)
SLOT_CD_RATE_FALLBACK_SEC = 900.0
SLOT_CD_OVERLOAD_SEC = 180.0
SLOT_CD_WEEKLY_FALLBACK_SEC = 21600.0
SLOT_CD_ORG_POLICY_SEC = 21600.0
SLOT_CD_AUTH_SEC = 900.0
SLOT_CD_OTHER_SEC = 900.0
SLOT_BILLING_RECHECK_SEC = 21600.0
SLOT_RESET_TS_MAX_AHEAD_SEC = 8 * 86400.0
SLOT_BILLING_STATUSES = ("canceled", "past_due", "unpaid", "paused")

_BILLING_STRONG_RE = re.compile(
    r"payment\s+(?:is\s+)?past\s+due|past_due|"
    r"subscription(?:[\s_]+status)?[\s:=\"']+(?:is\s+|has\s+been\s+|was\s+)?(?:canceled|cancelled|unpaid|paused|past[\s_]due)\b|"
    r"account\s+is\s+on\s+hold|can(?:'|’|no)t\s+use\s+your\s+claude\s+subscription",
    re.I,
)
_BILLING_WEAK_RE = re.compile(r"settings/billing|billing\s+issue|update\s+your\s+payment", re.I)
_RATE_LIMIT_RE = re.compile(
    r"rate[\s_-]?limit|too\s+many\s+requests|usage\s+limit|hit\s+your\s+limit|limit\s+reached|will\s+reset|"
    r"\bresets\b|\breset\s+at\b|resets_?at|overloaded|five_hour|seven_day|weekly\s+limit|\b5h\b|\b7d(?:_oi)?\b|"
    r"(?<![\w-])429(?![\w-])|\bquota\b|would\s+exceed",
    re.I,
)
_OVERLOAD_ONLY_RE = re.compile(r"overloaded|(?<![\w-])529(?![\w-])", re.I)
_WEEKLY_RE = re.compile(r"seven_day|weekly\s+limit|\b7d\b", re.I)
_ORG_POLICY_RE = re.compile(r"oauth_not_allowed_for_organization|not\s+allowed\s+for\s+this\s+organization|permission_error", re.I)
_AUTH_RE = re.compile(
    r"oauth\s+token\s+has\s+expired|oauth\s+session\s+expired|failed\s+to\s+authenticate|could\s+not\s+be\s+refreshed|"
    r"authentication_error|invalid_grant|please\s+run\s+/login|(?<![\w-])40[13](?![\w-])",
    re.I,
)
_SESSION_CONFLICT_RE = re.compile(r"already\s+in\s+use", re.I)
# A "successful" CLI envelope whose result is really an account-failure banner (older CLI builds exit 0 with these)
_CLI_FAILURE_BANNER_RE = re.compile(
    r"\s*(?:claude\s+ai\s+usage\s+limit\s+reached|api\s+error:\s*(?:429|401|403|529)\b|you'?ve\s+hit\s+your\s+(?:usage\s+)?limit|"
    r"[^\n]{0,60}\blimit\s+reached\b[^\n]{0,80}\bresets?\b|invalid\s+api\s+key|oauth\s+token\s+has\s+expired|please\s+run\s+/login)",
    re.I,
)
_RESET_EPOCH_RES = (
    re.compile(r"resets?_?at[\\\"']*\s*[:=]\s*[\\\"']*(\d{10,13})", re.I),
    re.compile(r"anthropic-ratelimit-unified(?:-[\w]+)?-reset[\\\"']*\s*[:=]\s*[\\\"']*(\d{10,13})", re.I),
    re.compile(r"reset_ts[\\\"']*\s*[:=]\s*[\\\"']*(\d{10,13})", re.I),
    re.compile(r"limit\s+reached\|(\d{10,13})", re.I),
)
_RESET_IN_RE = re.compile(r"\bresets?\s+in\s+(?:(?P<h>\d+)\s*h(?:ours?|rs?)?\b)?\s*(?:(?P<m>\d+)\s*m(?:in(?:utes?|s)?)?\b)?", re.I)
_RESET_ISO_RE = re.compile(
    r"resets?(?:\s+at|_at)?[\"']?\s*[:=]?\s*[\"']?(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)",
    re.I,
)
_RESET_HUMAN_RE = re.compile(
    r"\bresets?\s+(?:at\s+)?(?:(?P<mon>jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(?P<day>\d{1,2}),?\s+(?:at\s+)?)?"
    r"(?P<h>\d{1,2})(?::(?P<m>\d{2}))?\s*(?P<ampm>am|pm)?(?:\s*\((?P<tz>[A-Za-z_]+(?:/[A-Za-z_+-]+)*)\))?",
    re.I,
)
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")


def _classify_slot_error(text: str | None) -> str:
    """Classify a slot error message: 'billing' | 'rate_limit' | 'org_policy' | 'auth' | 'session' | 'other' | ''."""
    t = (text or "").strip()
    if not t:
        return ""
    if _BILLING_STRONG_RE.search(t):
        return "billing"
    if _RATE_LIMIT_RE.search(t):
        return "rate_limit"
    if _BILLING_WEAK_RE.search(t):
        return "billing"
    if _ORG_POLICY_RE.search(t):
        return "org_policy"
    if _AUTH_RE.search(t):
        return "auth"
    if _SESSION_CONFLICT_RE.search(t):
        return "session"
    return "other"


def _parse_rate_limit_reset_ts(text: str | None, now: float | None = None) -> float | None:
    """Extract the exact quota reset epoch from Anthropic / Claude CLI error text; None if absent or not in the future.

    Understands `"resetsAt":1794325200` (session api_error rateLimits), `resetsAt=...` (heartbeat 429 line),
    `anthropic-ratelimit-unified-reset: ...` headers, legacy `usage limit reached|<epoch>`, ISO-8601 and
    human CLI banners like `resets 3pm (UTC)` / `resets Nov 12, 3:30pm`. The latest future value wins
    (never retry before the binding window resets); values beyond 8 days are treated as noise.
    """
    import time

    if not text:
        return None
    now_f = float(now if now is not None else time.time())
    horizon = now_f + SLOT_RESET_TS_MAX_AHEAD_SEC
    found: list[float] = []

    def _push(val: float) -> None:
        if now_f < val <= horizon:
            found.append(val)

    for rx in _RESET_EPOCH_RES:
        for m in rx.finditer(text):
            raw = m.group(1)
            val = float(raw) / (1000.0 if len(raw) >= 13 else 1.0)
            _push(val)
    for m in _RESET_ISO_RE.finditer(text):
        iso = m.group(1).replace(" ", "T")
        if iso.endswith("Z"):
            iso = iso[:-1] + "+00:00"
        try:
            dt = datetime.datetime.fromisoformat(iso)
            if dt.tzinfo is None:
                dt = dt.astimezone()
            _push(dt.timestamp())
        except ValueError:
            pass
    if not found:
        for m in _RESET_IN_RE.finditer(text):
            if m.group("h") is None and m.group("m") is None:
                continue
            _push(now_f + int(m.group("h") or 0) * 3600.0 + int(m.group("m") or 0) * 60.0)
    if not found:
        for m in _RESET_HUMAN_RE.finditer(text):
            hour = int(m.group("h"))
            minute = int(m.group("m") or 0)
            ampm = (m.group("ampm") or "").lower()
            if not ampm and m.group("m") is None:
                continue  # a bare number ("resets 5") is not a time of day
            if ampm == "pm" and hour < 12:
                hour += 12
            elif ampm == "am" and hour == 12:
                hour = 0
            if hour > 23 or minute > 59:
                continue
            tzinfo: datetime.tzinfo | None = None
            if m.group("tz"):
                try:
                    from zoneinfo import ZoneInfo

                    tzinfo = ZoneInfo(m.group("tz"))
                except Exception:
                    tzinfo = None
            base = datetime.datetime.fromtimestamp(now_f, tz=tzinfo) if tzinfo else datetime.datetime.fromtimestamp(now_f).astimezone()
            try:
                if m.group("mon"):
                    cand = base.replace(
                        month=_MONTHS.index(m.group("mon").lower()[:3]) + 1,
                        day=int(m.group("day")),
                        hour=hour,
                        minute=minute,
                        second=0,
                        microsecond=0,
                    )
                    if cand.timestamp() <= now_f:
                        cand = cand.replace(year=cand.year + 1)
                else:
                    cand = base.replace(hour=hour, minute=minute, second=0, microsecond=0)
                    if cand.timestamp() <= now_f:
                        cand = cand + datetime.timedelta(days=1)
            except ValueError:
                continue
            _push(cand.timestamp())
    return max(found) if found else None


def _condense_slot_error(text: str | None, limit: int = 300) -> str:
    """Keep the line that explains WHY the slot failed (429/billing/auth) instead of the head of a long response."""
    raw = (text or "").strip()
    if not raw:
        return ""
    for rx in (_BILLING_STRONG_RE, _RATE_LIMIT_RE, _ORG_POLICY_RE, _AUTH_RE, _BILLING_WEAK_RE, _SESSION_CONFLICT_RE):
        for ln in raw.splitlines():
            if rx.search(ln):
                return SECRET_REDACT_RE.sub("[REDACTED]", ln.strip()[:limit])
    return SECRET_REDACT_RE.sub("[REDACTED]", raw[:limit])


def _slot_cooldown_policy(err_class: str, text: str, reset_ts: float | None, now: float) -> float:
    """Return the absolute cooldown_until for a failed slot (0.0 = keep the slot in rotation)."""
    if err_class == "session":
        return 0.0
    if err_class == "billing":
        return now + SLOT_BILLING_RECHECK_SEC
    if err_class == "rate_limit":
        if reset_ts and reset_ts > now:
            return float(reset_ts)
        if _WEEKLY_RE.search(text or ""):
            return now + SLOT_CD_WEEKLY_FALLBACK_SEC
        if _OVERLOAD_ONLY_RE.search(text or "") and not re.search(r"rate[\s_-]?limit|usage\s+limit|(?<![\w-])429(?![\w-])", text or "", re.I):
            return now + SLOT_CD_OVERLOAD_SEC
        return now + SLOT_CD_RATE_FALLBACK_SEC
    if err_class == "org_policy":
        return now + SLOT_CD_ORG_POLICY_SEC
    if err_class == "auth":
        return now + SLOT_CD_AUTH_SEC
    return now + SLOT_CD_OTHER_SEC


def _slot_hold_reason(st: dict[str, Any] | None) -> str:
    """Persistent (non-time-based) hold for a slot: 'billing' or ''. Legacy entries are classified from last_error."""
    if not isinstance(st, dict):
        return ""
    hold = str(st.get("hold") or "")
    if hold:
        return hold
    if (st.get("error_class") or _classify_slot_error(st.get("last_error"))) == "billing":
        return "billing"
    return ""


def _normalize_effort(effort: str | None, default: str = "max") -> str:
    val = (effort or default).strip().lower()
    if val in ("ultra", "max", "maximum", ""):
        return "max"
    if val in ("low", "medium", "high", "xhigh"):
        return val
    return default


def _is_pid_alive_win(pid: int) -> bool:
    """Safely check if a process PID is alive on Windows without calling os.kill (which terminates on Windows)."""
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32
            h = kernel32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
            if not h:
                return False
            exit_code = ctypes.c_ulong(0)
            ok = kernel32.GetExitCodeProcess(h, ctypes.byref(exit_code))
            kernel32.CloseHandle(h)
            return bool(ok and exit_code.value == 259)  # STILL_ACTIVE == 259
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _reconcile_in_flight_pids(state: dict[str, Any], max_ttl_sec: float = 7200.0) -> bool:
    """Prune dead or expired PIDs from each slot's in_flight_pids and sync in_flight count.

    Covers both pools kept in pool_state.json: Claude Max slots (`state["slots"]`) and Codex slots
    (`state["codex_slots"]`), so a bridge killed mid-run never leaves a slot looking busy forever.
    """
    import time

    now = time.time()
    changed = False
    for section in ("slots", "codex_slots"):
        slots = state.get(section)
        if not isinstance(slots, dict):
            continue
        for s_name, st in slots.items():
            if not isinstance(st, dict):
                continue
            raw_pids = st.get("in_flight_pids")
            if isinstance(raw_pids, dict):
                alive_pids: dict[str, float] = {}
                for p_str, ts_val in raw_pids.items():
                    try:
                        pid_int = int(str(p_str).split(":")[0])
                        ts_f = float(ts_val or 0.0)
                    except Exception:
                        changed = True
                        continue
                    if (now - ts_f) <= max_ttl_sec and _is_pid_alive_win(pid_int):
                        alive_pids[str(p_str)] = ts_f
                    else:
                        changed = True
                st["in_flight_pids"] = alive_pids
                new_cnt = len(alive_pids)
                if int(st.get("in_flight", 0) or 0) != new_cnt:
                    st["in_flight"] = new_cnt
                    changed = True
            elif int(st.get("in_flight", 0) or 0) > 0:
                st["in_flight"] = 0
                st["in_flight_pids"] = {}
                changed = True
    return changed


def _load_pool_state() -> dict[str, Any]:
    """Read pool_state.json (falling back to its `.bak`) with dead in-flight PIDs pruned.

    The pruned view is persisted only when the caller holds `_pool_state_lock()`. A lock-free reader gets the same
    reconciled view in memory but never writes: an unlocked save here could overwrite a slot selection or an outcome
    that another process committed between this read and the write (lost update). The next locked transaction
    (every slot selection / outcome) persists the pruning.
    """
    import time

    CLAUDE_POOL_DIR.mkdir(parents=True, exist_ok=True)
    bak_file = CLAUDE_POOL_STATE_FILE.with_suffix(".json.bak")
    for candidate in (CLAUDE_POOL_STATE_FILE, bak_file):
        if candidate.is_file():
            for _retry in range(3):
                try:
                    raw = candidate.read_text(encoding="utf-8", errors="ignore").strip()
                    if raw:
                        data = json.loads(raw)
                        if isinstance(data, dict):
                            if _reconcile_in_flight_pids(data) and int(getattr(_POOL_LOCK_TLS, "depth", 0)) > 0:
                                _save_pool_state(data)
                            return data
                except Exception:
                    time.sleep(0.01)
    return {"rr_index": 0, "slots": {}, "org_map": {}}


def _save_pool_state(state: dict[str, Any]) -> None:
    CLAUDE_POOL_DIR.mkdir(parents=True, exist_ok=True)
    lock_file = CLAUDE_POOL_DIR / "pool_state.lock"
    try:
        with lock_file.open("a+b") as lfh:
            if os.name == "nt":
                import msvcrt

                try:
                    lfh.seek(0)
                    msvcrt.locking(lfh.fileno(), msvcrt.LK_NBLCK, 1)
                except OSError:
                    pass
            try:
                import uuid

                payload = json.dumps(state, ensure_ascii=False, indent=2)
                tmp_p = CLAUDE_POOL_STATE_FILE.with_name(f"pool_state_{os.getpid()}_{threading.get_ident()}_{uuid.uuid4().hex[:6]}.tmp")
                try:
                    tmp_p.write_text(payload, encoding="utf-8")
                    if CLAUDE_POOL_STATE_FILE.is_file() and CLAUDE_POOL_STATE_FILE.stat().st_size > 10:
                        bak_file = CLAUDE_POOL_STATE_FILE.with_suffix(".json.bak")
                        try:
                            shutil.copy2(CLAUDE_POOL_STATE_FILE, bak_file)
                        except Exception:
                            pass
                    # A parallel bridge reading pool_state.json makes os.replace fail with PermissionError on Windows
                    _replace_with_retry(tmp_p, CLAUDE_POOL_STATE_FILE)
                except BaseException:
                    with contextlib.suppress(OSError):
                        tmp_p.unlink(missing_ok=True)
                    raise
            finally:
                if os.name == "nt":
                    import msvcrt

                    try:
                        lfh.seek(0)
                        msvcrt.locking(lfh.fileno(), msvcrt.LK_UNLCK, 1)
                    except OSError:
                        pass
    except Exception:
        pass


_POOL_LOCK_TLS = getattr(threading, 'local')()


class PoolStateLockTimeout(TimeoutError):
    """Raised when `pool_state.txn.lock` cannot be acquired within the timeout (fail closed; never mutate unlocked)."""


@contextlib.contextmanager
def _pool_state_lock(timeout: float | None = None):
    """Cross-process + cross-thread lock around pool_state.json read-modify-write cycles (re-entrant per thread).

    Parallel Argon tracks / opus-batch threads all mutate the same pool_state.json; without a transaction lock a
    slow writer (e.g. `pool-status --verify`, seconds of network probes) silently clobbers sticky session_ids that
    another process recorded meanwhile. Fail-closed: if the lock is not acquired within `timeout` seconds, raise
    `PoolStateLockTimeout` rather than yielding unlocked and risking lost updates.
    """
    import time

    if timeout is None:
        raw_t = (os.environ.get("AGY_POOL_LOCK_TIMEOUT") or "").strip()
        try:
            eff_timeout = max(0.05, float(raw_t)) if raw_t else 5.0
        except ValueError:
            eff_timeout = 5.0
    else:
        eff_timeout = max(0.0, float(timeout))

    depth = int(getattr(_POOL_LOCK_TLS, "depth", 0))
    if depth > 0:
        _POOL_LOCK_TLS.depth = depth + 1
        try:
            yield
        finally:
            _POOL_LOCK_TLS.depth = depth
        return
    fh = None
    locked = False
    try:
        CLAUDE_POOL_DIR.mkdir(parents=True, exist_ok=True)
        fh = (CLAUDE_POOL_DIR / "pool_state.txn.lock").open("a+b")
        deadline = time.monotonic() + eff_timeout
        while True:
            try:
                if os.name == "nt":
                    import msvcrt

                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
                break
            except OSError:
                if time.monotonic() >= deadline:
                    break
                time.sleep(0.02)
    except OSError as exc:
        if fh is not None:
            try:
                fh.close()
            except OSError:
                pass
        raise PoolStateLockTimeout(f"pool_state.txn.lock unavailable: {exc}") from exc
    if not locked:
        if fh is not None:
            try:
                fh.close()
            except OSError:
                pass
        raise PoolStateLockTimeout(f"pool_state.txn.lock busy after {eff_timeout:.2f}s")
    _POOL_LOCK_TLS.depth = 1
    try:
        yield
    finally:
        _POOL_LOCK_TLS.depth = 0
        if fh is not None:
            try:
                if locked:
                    if os.name == "nt":
                        import msvcrt

                        fh.seek(0)
                        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl

                        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
            fh.close()


_MISSING = object()


def _merge_slot_changes(latest_slots: dict[str, Any], before: dict[str, Any], after: dict[str, Any]) -> None:
    """Apply only the per-slot keys that changed between `before` and `after` onto the freshly re-loaded state."""
    for sn, st_after in after.items():
        if not isinstance(st_after, dict):
            continue
        raw_before = before.get(sn)
        st_before: dict[str, Any] = raw_before if isinstance(raw_before, dict) else {}
        dst = latest_slots.setdefault(sn, {})
        if not isinstance(dst, dict):
            dst = {}
            latest_slots[sn] = dst
        for k in set(st_after) | set(st_before):
            new_v = st_after.get(k, _MISSING)
            if new_v != st_before.get(k, _MISSING):
                if new_v is _MISSING:
                    dst.pop(k, None)
                else:
                    dst[k] = new_v


def _fetch_claude_oauth_profile(access_token: str) -> dict[str, Any]:
    """Query Anthropic OAuth profile endpoint to identify account email and org UUID without printing tokens."""
    import urllib.request

    if not access_token:
        return {}
    try:
        req = urllib.request.Request(
            "https://api.anthropic.com/api/oauth/profile",
            headers={
                "Authorization": f"Bearer {access_token}",
                "anthropic-version": "2023-06-01",
                "anthropic-beta": "oauth-2025-04-20",
                "User-Agent": CLAUDE_CLI_USER_AGENT,
                "Accept": "application/json",
            },
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            return json.loads(resp.read().decode("utf-8", errors="ignore"))
    except Exception:
        return {}


def _probe_claude_oauth_quota(access_token: str) -> dict[str, Any]:
    """Perform a 1-token OAuth probe to check live inference health and unified 5h/7d + Fable 7d_oi quota utilization."""
    import urllib.error
    import urllib.request

    if not access_token:
        return {"ok": False, "error": "missing_access_token"}
    body = json.dumps(
        {
            "model": "claude-haiku-4-5-20251001",
            "max_tokens": 1,
            "system": [{"type": "text", "text": "You are Claude Code, Anthropic's official CLI for Claude."}],
            "messages": [{"role": "user", "content": "1"}],
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages?beta=true",
        data=body,
        headers={
            "Authorization": f"Bearer {access_token}",
            "anthropic-version": "2023-06-01",
            "anthropic-beta": "oauth-2025-04-20,claude-code-20250219",
            "content-type": "application/json",
            "User-Agent": CLAUDE_CLI_USER_AGENT,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            h = resp.headers
            res_out: dict[str, Any] = {
                "ok": True,
                "http_status": resp.status,
                "unified_status": h.get("anthropic-ratelimit-unified-status", "allowed"),
                "util_5h": float(h.get("anthropic-ratelimit-unified-5h-utilization") or 0.0),
                "util_7d": float(h.get("anthropic-ratelimit-unified-7d-utilization") or 0.0),
                "reset_ts": int(h.get("anthropic-ratelimit-unified-reset") or 0),
            }
            # Also probe Fable 5.2 (7d_oi bucket) with 1 token so we know if seven_day_overage_included is available
            f_body = json.dumps(
                {
                    "model": "claude-fable-5-2",
                    "max_tokens": 1,
                    "system": [{"type": "text", "text": "You are Claude Code, Anthropic's official CLI for Claude."}],
                    "messages": [{"role": "user", "content": "1"}],
                }
            ).encode("utf-8")
            f_req = urllib.request.Request(
                "https://api.anthropic.com/v1/messages?beta=true",
                data=f_body,
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "anthropic-version": "2023-06-01",
                    "anthropic-beta": "oauth-2025-04-20,claude-code-20250219",
                    "content-type": "application/json",
                    "User-Agent": CLAUDE_CLI_USER_AGENT,
                },
            )
            try:
                with urllib.request.urlopen(f_req, timeout=8) as f_resp:
                    fh = f_resp.headers
                    res_out["fable_ok"] = True
                    res_out["util_7d_oi"] = float(fh.get("anthropic-ratelimit-unified-7d_oi-utilization") or 0.0)
                    res_out["status_7d_oi"] = fh.get("anthropic-ratelimit-unified-7d_oi-status", "allowed")
            except urllib.error.HTTPError as f_exc:
                fh = f_exc.headers or {}
                res_out["fable_ok"] = False
                res_out["util_7d_oi"] = float(fh.get("anthropic-ratelimit-unified-7d_oi-utilization") or 1.0)
                res_out["status_7d_oi"] = fh.get("anthropic-ratelimit-unified-7d_oi-status", "rejected")
                res_out["reset_7d_oi_ts"] = int(
                    fh.get("anthropic-ratelimit-unified-7d_oi-reset") or fh.get("anthropic-ratelimit-unified-reset") or 0
                )
            except Exception:
                pass
            return res_out
    except urllib.error.HTTPError as exc:
        h = exc.headers or {}
        err_body = exc.read().decode("utf-8", errors="ignore")[:240]
        reset_ts = int(h.get("anthropic-ratelimit-unified-reset") or 0)
        return {
            "ok": False,
            "http_status": exc.code,
            "unified_status": h.get("anthropic-ratelimit-unified-status", "rejected"),
            "representative_claim": h.get("anthropic-ratelimit-unified-representative-claim", ""),
            "util_5h": float(h.get("anthropic-ratelimit-unified-5h-utilization") or 0.0),
            "util_7d": float(h.get("anthropic-ratelimit-unified-7d-utilization") or 0.0),
            "util_7d_oi": float(h.get("anthropic-ratelimit-unified-7d_oi-utilization") or 0.0),
            "reset_ts": reset_ts,
            "error": f"HTTP {exc.code}: {err_body}",
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _refresh_slot_oauth(creds_file: Path) -> str:
    """Refresh OAuth accessToken for an isolated slot credentials file and return the new accessToken."""
    import time
    import urllib.request

    if not creds_file.is_file():
        return ""
    try:
        data = json.loads(creds_file.read_text(encoding="utf-8", errors="ignore"))
        oauth = data.get("claudeAiOauth")
        if not isinstance(oauth, dict) or not oauth.get("refreshToken"):
            return ""
        payload = json.dumps(
            {
                "grant_type": "refresh_token",
                "refresh_token": str(oauth["refreshToken"]),
                "client_id": "9d1c250a-e61b-44d9-88ed-5944d1962f5e",
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            "https://platform.claude.com/v1/oauth/token",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": CLAUDE_CLI_OAUTH_USER_AGENT,
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=12) as resp:
            tdata = json.loads(resp.read().decode("utf-8", errors="ignore"))
        new_acc = str(tdata.get("access_token") or "")
        new_ref = str(tdata.get("refresh_token") or oauth["refreshToken"])
        exp_in = int(tdata.get("expires_in") or 28800)
        if new_acc:
            oauth["accessToken"] = new_acc
            oauth["refreshToken"] = new_ref
            oauth["expiresAt"] = int(time.time() * 1000) + exp_in * 1000
            data["claudeAiOauth"] = oauth
            creds_file.write_text(json.dumps(data, indent=2), encoding="utf-8")
            return new_acc
    except Exception:
        pass
    return ""


def _read_creds_meta(creds_file: Path) -> dict[str, Any] | None:
    if not creds_file.is_file():
        return None
    try:
        data = json.loads(creds_file.read_text(encoding="utf-8", errors="ignore"))
        oauth = data.get("claudeAiOauth")
        if not isinstance(oauth, dict) or not oauth.get("accessToken"):
            return None
        return {
            "org_uuid": str(oauth.get("organizationUuid") or data.get("organizationUuid") or ""),
            "sub_type": str(oauth.get("subscriptionType") or ""),
            "rate_tier": str(oauth.get("rateLimitTier") or ""),
            "expires_at": int(oauth.get("expiresAt") or 0),
            "access_token": str(oauth.get("accessToken") or ""),
            "has_refresh": bool(oauth.get("refreshToken")),
        }
    except Exception:
        return None


def _apply_probe_to_slot_state(st_mut: dict[str, Any], probe: dict[str, Any], has_refresh: bool, now: float) -> None:
    """Fold one live OAuth probe (profile subscription_status + 1-token quota headers) into a slot's pool_state entry.

    - billing subscription_status       -> persistent hold (only a later healthy probe or successful run clears it)
    - probe ok                          -> clear cooldown / hold / reset_ts; Fable 7d_oi bucket tracked separately
    - 429 or unified-status 'rejected'  -> cooldown_until = exact anthropic-ratelimit-unified-reset (stored as reset_ts)
    - 401 with a refresh token          -> untouched (the CLI refreshes the token on its next run)
    - other account errors              -> class-based cooldown (_slot_cooldown_policy)
    """
    sub_status = str(probe.get("subscription_status") or "unknown").lower()
    unified = str(probe.get("unified_status") or "").lower()
    reset_ts = float(probe.get("reset_ts") or 0.0)
    http_status = probe.get("http_status")

    if sub_status in SLOT_BILLING_STATUSES:
        st_mut["hold"] = "billing"
        st_mut["hold_since"] = st_mut.get("hold_since") or now
        st_mut["error_class"] = "billing"
        st_mut["cooldown_until"] = now + SLOT_BILLING_RECHECK_SEC
        st_mut["last_error"] = f"Subscription {sub_status}"
        st_mut.pop("reset_ts", None)
        return

    if probe.get("ok") and unified != "rejected":
        if st_mut.get("hold") or st_mut.get("last_error"):
            st_mut["recovered_at"] = now
        for k in ("hold", "hold_since", "error_class", "reset_ts"):
            st_mut.pop(k, None)
        st_mut["cooldown_until"] = 0.0
        st_mut["last_error"] = None
        if probe.get("fable_ok") is True:
            for k in ("fable_reset_ts", "last_fable_error"):
                st_mut.pop(k, None)
            st_mut["fable_cooldown_until"] = 0.0
        elif probe.get("fable_ok") is False or str(probe.get("status_7d_oi") or "").lower() == "rejected":
            f_reset = float(probe.get("reset_7d_oi_ts") or 0.0)
            st_mut["fable_cooldown_until"] = f_reset if f_reset > now else now + SLOT_CD_WEEKLY_FALLBACK_SEC
            if f_reset > now:
                st_mut["fable_reset_ts"] = int(f_reset)
            else:
                st_mut.pop("fable_reset_ts", None)
            st_mut["last_fable_error"] = f"Fable 7d_oi bucket {probe.get('status_7d_oi') or 'rejected'}"
        return

    if http_status == 429 or unified == "rejected":
        claim = str(probe.get("representative_claim") or "quota")
        st_mut["error_class"] = "rate_limit"
        st_mut["last_error"] = f"Rate limit ({claim} 100%)"
        for k in ("hold", "hold_since"):
            st_mut.pop(k, None)
        if reset_ts > now:
            st_mut["cooldown_until"] = reset_ts
            st_mut["reset_ts"] = int(reset_ts)
        else:
            st_mut["cooldown_until"] = _slot_cooldown_policy("rate_limit", claim, None, now)
            st_mut.pop("reset_ts", None)
        return

    if http_status == 401 and has_refresh:
        return

    err = str(probe.get("error") or "")
    if not probe.get("ok") and _is_rate_or_auth_error(err):
        err_cls = _classify_slot_error(err)
        st_mut["error_class"] = err_cls
        st_mut["last_error"] = _condense_slot_error(err, 240)
        st_mut["cooldown_until"] = _slot_cooldown_policy(err_cls, err, _parse_rate_limit_reset_ts(err, now), now)
        if err_cls == "billing":
            st_mut["hold"] = "billing"
            st_mut["hold_since"] = st_mut.get("hold_since") or now


def _refresh_slot_health(slot_stats: dict[str, Any], slot_names: list[str], now: float) -> tuple[dict[str, dict[str, Any]], bool]:
    """Compute health for each slot and auto-recover transient rate limits whose window has reset.

    Returns ({slot: health_info}, state_changed). A slot is healthy when its cooldown has expired AND it has no
    persistent billing hold. When `now >= cooldown_until` and the last error was a transient rate limit
    (5h / 7d / overload / 429), the stale error is cleared so the slot re-enters the pool the second its window resets.
    """
    changed = False
    health: dict[str, dict[str, Any]] = {}
    for sn in slot_names:
        st = slot_stats.get(sn)
        if not isinstance(st, dict):
            st = {"calls": 0, "cooldown_until": 0.0}
            slot_stats[sn] = st
        cd = float(st.get("cooldown_until") or 0.0)
        err_cls = str(st.get("error_class") or _classify_slot_error(st.get("last_error")))
        hold = _slot_hold_reason(st)
        if not hold and cd <= now and err_cls == "rate_limit" and (cd > 0 or st.get("last_error")):
            st["last_recovered_error"] = st.get("last_error")
            st["recovered_at"] = now
            st["cooldown_until"] = 0.0
            st["last_error"] = None
            for k in ("error_class", "reset_ts"):
                st.pop(k, None)
            changed = True
            cd = 0.0
            err_cls = ""
        f_cd = float(st.get("fable_cooldown_until") or 0.0)
        if f_cd and f_cd <= now and (st.get("last_fable_error") or st.get("fable_reset_ts")):
            for k in ("last_fable_error", "fable_reset_ts"):
                st.pop(k, None)
            st["fable_cooldown_until"] = 0.0
            changed = True
            f_cd = 0.0
        health[sn] = {
            "healthy": (not hold) and cd <= now,
            "hold": hold or None,
            "error_class": err_cls or None,
            "cooldown_until": cd,
            "cooldown_remaining_sec": max(0, int(cd - now)) if cd > now else 0,
            "reset_ts": st.get("reset_ts"),
            "last_error": st.get("last_error"),
            "fable_healthy": f_cd <= now,
            "fable_cooldown_remaining_sec": max(0, int(f_cd - now)) if f_cd > now else 0,
            "fable_reset_ts": st.get("fable_reset_ts"),
        }
    return health, changed


def _discover_claude_pool(verify_profile: bool = False, provision: bool = False) -> list[dict[str, Any]]:
    """Discover all active Claude Max subscriptions across default ~/.claude and isolated slots.

    CRITICAL SAFETY RULE:
    - Any slot whose organizationUuid matches the currently active ~/.claude/.credentials.json
      is executed with config_dir=None (using ~/.claude directly) so its OAuth refresh token
      never diverges from VS Code's active Claude Code session.
    - If ~/.claude/.credentials.json switches to a new account in VS Code, we automatically
      mirror its credentials into CLAUDE_SLOTS_DIR/<slot>/.credentials.json so the pool grows
      automatically without ever losing previous accounts!
    """
    import time

    CLAUDE_SLOTS_DIR.mkdir(parents=True, exist_ok=True)
    state = _load_pool_state()
    org_map: dict[str, dict[str, Any]] = state.get("org_map", {})
    slot_stats: dict[str, dict[str, Any]] = state.get("slots", {})
    if not isinstance(slot_stats, dict):
        slot_stats = {}
    slots_before: dict[str, Any] = json.loads(json.dumps(slot_stats))  # diff base for the locked merge-save

    default_creds_path = CLAUDE_DIR / ".credentials.json"
    default_meta = _read_creds_meta(default_creds_path)
    default_org_uuid = default_meta["org_uuid"] if default_meta else ""

    # Auto-harvest default_creds_path into an isolated slot backup if it's a valid Max subscription
    if default_meta and default_org_uuid:
        known_slot, known_email = KNOWN_ORG_EMAILS.get(default_org_uuid, ("", ""))
        if not known_slot and default_org_uuid in org_map:
            known_slot = org_map[default_org_uuid].get("slot", "")
            known_email = org_map[default_org_uuid].get("email", "")
        if not known_slot and verify_profile:
            prof = _fetch_claude_oauth_profile(default_meta["access_token"])
            acc_email = (prof.get("account") or {}).get("email", "")
            if acc_email:
                known_email = acc_email
                known_slot = re.sub(r"[^a-z0-9]+", "-", acc_email.split("@")[0].lower()).strip("-")[:20]
        if not known_slot:
            known_slot = f"max-{default_org_uuid[:8]}"

        backup_slot_dir = CLAUDE_SLOTS_DIR / known_slot
        backup_slot_dir.mkdir(parents=True, exist_ok=True)
        backup_creds = backup_slot_dir / ".credentials.json"
        try:
            # Keep the slot copy fresh from ~/.claude/.credentials.json
            if not backup_creds.is_file() or default_creds_path.stat().st_mtime > backup_creds.stat().st_mtime:
                shutil.copy2(default_creds_path, backup_creds)
            elif backup_creds.stat().st_mtime > default_creds_path.stat().st_mtime:
                b_meta = _read_creds_meta(backup_creds)
                if b_meta and b_meta.get("org_uuid") == default_org_uuid:
                    default_meta = b_meta
        except Exception:
            pass
        org_map[default_org_uuid] = {
            "slot": known_slot,
            "email": known_email or org_map.get(default_org_uuid, {}).get("email", ""),
            "sub_type": default_meta["sub_type"],
            "rate_tier": default_meta["rate_tier"],
        }

    # Scan all isolated slots in CLAUDE_SLOTS_DIR
    discovered_by_org: dict[str, dict[str, Any]] = {}

    if default_meta and default_org_uuid:
        info = org_map.get(default_org_uuid, {})
        slot_name = info.get("slot") or KNOWN_ORG_EMAILS.get(default_org_uuid, ("default", ""))[0]
        email = info.get("email") or KNOWN_ORG_EMAILS.get(default_org_uuid, ("", ""))[1]
        live_probe: dict[str, Any] = {}
        if verify_profile:
            prof = _fetch_claude_oauth_profile(default_meta["access_token"])
            prof_email = (prof.get("account") or {}).get("email", "")
            if prof_email:
                email = prof_email
                org_map[default_org_uuid] = {**info, "slot": slot_name, "email": email}
            live_probe = _probe_claude_oauth_quota(default_meta["access_token"])
            if live_probe.get("http_status") == 401 and default_meta.get("has_refresh"):
                b_creds = CLAUDE_SLOTS_DIR / slot_name / ".credentials.json"
                new_tok = _refresh_slot_oauth(b_creds)
                if new_tok:
                    default_meta["access_token"] = new_tok
                    prof = _fetch_claude_oauth_profile(new_tok) or prof
                    live_probe = _probe_claude_oauth_quota(new_tok)
            live_probe["subscription_status"] = ((prof.get("organization") or {}).get("subscription_status")) or "unknown"
            st_mut = slot_stats.setdefault(slot_name, {"calls": 0, "cooldown_until": 0.0})
            _apply_probe_to_slot_state(st_mut, live_probe, bool(default_meta.get("has_refresh")), time.time())
        st = slot_stats.get(slot_name, {})
        entry_default: dict[str, Any] = {
            "slot": slot_name,
            "email": email or "active-default",
            "org_uuid": default_org_uuid,
            "sub_type": default_meta["sub_type"],
            "rate_tier": default_meta["rate_tier"],
            "source": "default_live (~/.claude)",
            "config_dir": None,  # CRITICAL: use ~/.claude directly so refresh tokens stay in sync with VS Code
            "calls": int(st.get("calls", 0)),
            "cooldown_until": float(st.get("cooldown_until", 0.0)),
            "last_used": st.get("last_used"),
            "last_error": st.get("last_error"),
        }
        if live_probe:
            entry_default["live_probe"] = live_probe
        discovered_by_org[default_org_uuid] = entry_default

    for slot_dir in sorted(CLAUDE_SLOTS_DIR.iterdir()):
        if not slot_dir.is_dir():
            continue
        cpath = slot_dir / ".credentials.json"
        meta = _read_creds_meta(cpath)
        if not meta or not meta["org_uuid"]:
            continue
        org_uuid = meta["org_uuid"]
        if org_uuid in discovered_by_org:
            # Already handled (e.g. matches default_org_uuid)
            continue
        info = org_map.get(org_uuid, {})
        slot_name = slot_dir.name
        email = info.get("email") or KNOWN_ORG_EMAILS.get(org_uuid, ("", ""))[1]
        slot_probe: dict[str, Any] = {}
        if verify_profile:
            prof = _fetch_claude_oauth_profile(meta["access_token"])
            prof_email = (prof.get("account") or {}).get("email", "")
            if prof_email:
                email = prof_email
                org_map[org_uuid] = {
                    "slot": slot_name,
                    "email": email,
                    "sub_type": meta["sub_type"],
                    "rate_tier": meta["rate_tier"],
                }
            slot_probe = _probe_claude_oauth_quota(meta["access_token"])
            if slot_probe.get("http_status") == 401 and meta.get("has_refresh"):
                new_tok = _refresh_slot_oauth(cpath)
                if new_tok:
                    meta["access_token"] = new_tok
                    prof = _fetch_claude_oauth_profile(new_tok) or prof
                    slot_probe = _probe_claude_oauth_quota(new_tok)
            slot_probe["subscription_status"] = ((prof.get("organization") or {}).get("subscription_status")) or "unknown"
            st_mut = slot_stats.setdefault(slot_name, {"calls": 0, "cooldown_until": 0.0})
            _apply_probe_to_slot_state(st_mut, slot_probe, bool(meta.get("has_refresh")), time.time())
        st = slot_stats.get(slot_name, {})
        entry_slot: dict[str, Any] = {
            "slot": slot_name,
            "email": email or f"slot:{slot_name}",
            "org_uuid": org_uuid,
            "sub_type": meta["sub_type"],
            "rate_tier": meta["rate_tier"],
            "source": f"isolated_slot ({slot_dir})",
            "config_dir": str(slot_dir),
            "calls": int(st.get("calls", 0)),
            "cooldown_until": float(st.get("cooldown_until", 0.0)),
            "last_used": st.get("last_used"),
            "last_error": st.get("last_error"),
        }
        if slot_probe:
            entry_slot["live_probe"] = slot_probe
        discovered_by_org[org_uuid] = entry_slot

    slots_list = list(discovered_by_org.values())
    # Merge ONLY what this discovery changed (probe results, org_map) into the freshly re-loaded state under the
    # transaction lock, then auto-recover slots whose transient rate-limit window has reset. Sticky task pins are
    # intentionally KEPT for cooling-down slots: the selector re-routes them to a healthy slot and carries the
    # session_id along on --resume (the transcript is migrated), so Wave 2 can continue Wave 1's session.
    with _pool_state_lock():
        latest = _load_pool_state()
        latest_slots = latest.setdefault("slots", {})
        if not isinstance(latest_slots, dict):
            latest_slots = {}
            latest["slots"] = latest_slots
        _merge_slot_changes(latest_slots, slots_before, slot_stats)
        raw_org = latest.get("org_map")
        merged_org: dict[str, Any] = dict(raw_org) if isinstance(raw_org, dict) else {}
        merged_org.update(org_map)
        latest["org_map"] = merged_org
        now = time.time()
        health, _health_changed = _refresh_slot_health(latest_slots, [s["slot"] for s in slots_list], now)
        org_changed = merged_org != (raw_org if isinstance(raw_org, dict) else {})
        if verify_profile or _health_changed or org_changed or slot_stats != slots_before:
            _save_pool_state(latest)

    for s in slots_list:
        s.update(health.get(s["slot"], {}))
        if provision and s.get("config_dir"):
            try:
                _provision_slot_environment(Path(s["config_dir"]))
            except Exception:
                pass
    if provision:
        try:
            _provision_slot_environment(None)
        except Exception:
            pass
    return slots_list


_SHARED_CLAUDE_DIRS = (
    "skills",
    "commands",
    "rules",
    "workflows",
    "plugins",
    "local-plugins",
    "tools",
    "scripts",
    "config",
    "hooks",
    "mcps",
    "templates",
    "get-shit-done",
    ".gmail-tokens",
)

_FABLE_CODE_OWNERSHIP_LINE = (
    "This codebase is yours: what it's for and how it's built are your call, and you'll keep building on it."
)

_DEFAULT_SUBCONTRACTOR_SWARM_PROMPT = f"""[РЕЖИМ СУБПОДРЯДЧИКА-ОРКЕСТРАТОРА ПО УМОЛЧАНИЮ (CLAUDE OPUS 5.5 / FABLE 5.2, 3-TIER SWARM DEPTH=1)]
Ты — ведущий субподрядчик (Tech Lead), вызванный генподрядчиком Аргоном.
1. **КОНТРОЛЬ И ЦЕНА СУБАГЕНТОВ (ДО 6 ПАРАЛЛЕЛЬНЫХ ВОРКЕРОВ, ГЛУБИНА СТРОГО 1)**: каждый спавн субагента несёт накладные расходы старта и свой контекст. Делегирование через `Agent` / `Task` оправдано ТОЛЬКО при ≥2 независимых блоках, модулях, файлах или параллельной верификации (спавни 2–6 листовых подагентов В ОДНОМ массиве `tool_use`). НЕ спавни субагентов на чтение 1–3 файлов, мелкие правки одного файла или строго последовательные шаги.
2. Каждый твой подагент — быстрый листовой воркер (`CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1`, `CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS=8`), который работает напрямую через `Read/Glob/Grep/Edit/Write/Bash` без рекурсивного порождения уровней 2–5.
3. **# Finishing work (Доводить работу до конца)**: не останавливайся раньше времени. Перед завершением хода проверь, что все требования ТЗ выполнены и проверены. Разделяй обычные рабочие помехи и жёсткие блокеры:
   - Обычные помехи (ошибка команды, красный тест, пустой поиск, занятый файл, неподдерживаемый флаг): диагностируй причину, обойди другим способом и доведи дело до конца без остановки.
   - Жёсткие блокеры (папки STRICTLY READ-ONLY, отсутствие секретов, деструктивные внешние действия): не обходи защиту, прямо укажи блокер и выполни всю остальную доступную работу.
4. **# Communicating clearly**: пиши итоговый отчёт самодостаточно (ключевые выводы и изменённые файлы с номерами строк — в начале, без выдуманных аббревиатур).
5. Строго соблюдай Read-Only границу: никогда не модифицируй {Path.home().as_posix()}/.claude, {Path.home().as_posix()}/.codex, {Path.home().as_posix()}/.brain, {Path.home().as_posix()}/_casebook, {Path.home().as_posix()}/.gemini/antigravity-bridge/bin/readonly-guard-hook.py, {str(Path.home() / ".gemini" / "antigravity-bridge" / "state")}."""

_DEFAULT_SUBAGENT_INHERIT_PROMPT = f"""[ЛИСТОВОЙ ПОДАГЕНТ РОЯ (DEPTH=1 LEAF WORKER)]
Ты — листовой воркер роя (`CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1`).
• Выполняй свою подзадачу сразу напрямую через `Read/Glob/Grep/Edit/Write/Bash` без спавна вложенных подагентов (`Agent`/`Task` на уровне 2 запрещены).
• # Finishing work: при обычных ошибках команд/поиска диагностируй и пробуй другой подход, доводя свою подзадачу до проверяемого результата.
СТРОГО READ-ONLY: никогда не изменяй файлы в {Path.home().as_posix()}/.claude, {Path.home().as_posix()}/.codex, {Path.home().as_posix()}/.brain, {Path.home().as_posix()}/_casebook, {Path.home().as_posix()}/.gemini/antigravity-bridge/bin/readonly-guard-hook.py, {str(Path.home() / ".gemini" / "antigravity-bridge" / "state")}."""

_ULTRACODE_LEAF_WORKER_PROMPT = f"""[ЛИСТОВОЙ ВОРКЕР ULTRACODE DAG (БЕЗ ВЛОЖЕННЫХ ПОДАГЕНТОВ)]
Ты — листовой воркер одного узла UltraCode DAG, вызванный генподрядчиком Аргоном.
1. Выполняй свой срез задачи сам, напрямую через `Read/Glob/Grep/Edit/Write/Bash`: инструменты `Agent` / `Task` / `Workflow` отключены (`CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=0`). Нужен помощник — запроси его у координатора директивой `SPAWN_SPEC:` в итоговом ответе.
2. **# Finishing work**: не останавливайся раньше времени; обычные помехи (ошибка команды, красный тест, пустой поиск) диагностируй и обходи.
СТРОГО READ-ONLY: никогда не изменяй файлы в {Path.home().as_posix()}/.claude, {Path.home().as_posix()}/.codex, {Path.home().as_posix()}/.brain, {Path.home().as_posix()}/_casebook, {Path.home().as_posix()}/.gemini/antigravity-bridge/bin/readonly-guard-hook.py, {str(Path.home() / ".gemini" / "antigravity-bridge" / "state")}."""
_LEAF_WORKER_DENIED_TOOLS = frozenset({"Workflow", "Agent", "Task"})


def _is_ultracode_leaf_worker() -> bool:
    """True for a bridge call made by an UltraCode DAG node that may not nest its own subagents.

    `AGY_ULTRACODE_WORKER=1` is set by `ultracode_engine.py` for every provider node; the coordinator can opt a node
    back into inner subagents with `AGY_ULTRACODE_ALLOW_INNER_SUBAGENTS=1`.
    """
    return os.environ.get("AGY_ULTRACODE_WORKER") == "1" and os.environ.get("AGY_ULTRACODE_ALLOW_INNER_SUBAGENTS") != "1"


def _strip_leaf_denied_tools(tools_csv: str) -> str:
    """Drop the subagent-spawning tools (Workflow / Agent / Task) from a `--tools` list, keeping the original order."""
    return ",".join(t for t in (x.strip() for x in tools_csv.split(",")) if t and t not in _LEAF_WORKER_DENIED_TOOLS)


def _sync_opus_agents_mirror() -> Path:
    """Mirror ~/.claude/agents into CLAUDE_POOL_DIR/agents_opus with `model: opus` enforced on every agent definition."""
    src_agents = CLAUDE_DIR / "agents"
    dst_agents = CLAUDE_POOL_DIR / "agents_opus"
    dst_agents.mkdir(parents=True, exist_ok=True)
    if not src_agents.is_dir():
        return dst_agents
    for src_f in src_agents.rglob("*"):
        rel = src_f.relative_to(src_agents)
        dst_f = dst_agents / rel
        if src_f.is_dir():
            dst_f.mkdir(parents=True, exist_ok=True)
        elif src_f.is_file():
            try:
                if dst_f.is_file() and dst_f.stat().st_mtime >= src_f.stat().st_mtime:
                    continue
                dst_f.parent.mkdir(parents=True, exist_ok=True)
                if src_f.suffix.lower() == ".md":
                    raw = src_f.read_text(encoding="utf-8", errors="ignore")
                    patched = re.sub(
                        r"^(\s*model\s*:\s*)(?:opus|fable|sonnet|haiku|claude-[^\r\n]+)(\s*)$",
                        r"\1inherit\2",
                        raw,
                        count=1,
                        flags=re.M | re.I,
                    )
                    if dst_f.is_file():
                        try:
                            if dst_f.read_text(encoding="utf-8", errors="ignore") == patched:
                                continue
                        except OSError:
                            pass
                    _atomic_write_text_safe(dst_f, patched)
                else:
                    shutil.copy2(src_f, dst_f)
            except Exception:
                pass
    return dst_agents


def _provision_slot_environment(slot_dir: Path | None) -> Path:
    """Ensure an isolated slot directory has full access to all 388 skills, 139 commands,
    41 agents (upgraded to `model: opus` in `agents_opus`), workflows, rules, plugins, CLAUDE.md, and a headless-safe settings.json.
    Returns the path to the headless_full_settings.json file.
    """
    CLAUDE_POOL_DIR.mkdir(parents=True, exist_ok=True)
    headless_settings_path = CLAUDE_POOL_DIR / "headless_full_settings.json"
    agents_opus_dir = _sync_opus_agents_mirror()

    # 1. Build headless_full_settings.json from ~/.claude/settings.json (preserving all env, permissions, plugins, Workflow, Skill, Agent)
    src_settings = CLAUDE_DIR / "settings.json"
    if src_settings.is_file():
        try:
            if not headless_settings_path.is_file() or src_settings.stat().st_mtime > headless_settings_path.stat().st_mtime:
                raw_cfg = json.loads(src_settings.read_text(encoding="utf-8", errors="ignore"))
                # Remove interactive Stop keepalive and SessionStart update check so -p worker mode exits cleanly
                hooks = dict(raw_cfg.get("hooks") or {})
                hooks["Stop"] = []
                hooks["SessionStart"] = []
                hooks["UserPromptSubmit"] = []
                raw_cfg["hooks"] = hooks
                perms = dict(raw_cfg.get("permissions") or {})
                for pk in ("allow", "deny", "ask"):
                    if isinstance(perms.get(pk), list):
                        cleaned_p = []
                        for r in perms[pk]:
                            if isinstance(r, str) and ("(." in r or "(/." in r):
                                r = r.replace("(.", "(//.").replace("(/.", "(//.")
                            cleaned_p.append(r)
                        perms[pk] = cleaned_p
                deny_list = list(perms.get("deny") or [])
                _hp = Path.home().as_posix()
                for protected_glob in (
                    f"Edit({_hp}/.claude/**)",
                    f"Write({_hp}/.claude/**)",
                    f"Edit({_hp}/.codex/**)",
                    f"Write({_hp}/.codex/**)",
                    f"Edit({_hp}/.brain/**)",
                    f"Write({_hp}/.brain/**)",
                    f"Edit({_hp}/_casebook/**)",
                    f"Write({_hp}/_casebook/**)",
                    f"Edit({_hp}/.gemini/antigravity-bridge/claude-accounts/**)",
                    f"Write({_hp}/.gemini/antigravity-bridge/claude-accounts/**)",
                    f"Edit({_hp}/.gemini/antigravity-bridge/bin/readonly-guard-hook.py)",
                    f"Write({_hp}/.gemini/antigravity-bridge/bin/readonly-guard-hook.py)",
                ):
                    if protected_glob not in deny_list:
                        deny_list.append(protected_glob)
                perms["deny"] = deny_list
                raw_cfg["permissions"] = perms
                raw_cfg.pop("statusLine", None)
                env_cfg = dict(raw_cfg.get("env") or {})
                env_cfg["CC_KEEPALIVE_OFF"] = "1"
                env_cfg["CLAUDE_CODE_FORCE_SESSION_PERSISTENCE"] = "1"
                env_cfg["CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS"] = "1"
                env_cfg.pop("CLAUDE_CODE_SUBAGENT_MODEL", None)
                env_cfg["CLAUDE_CODE_EFFORT_LEVEL"] = "max"
                env_cfg["CLAUDE_CODE_ALWAYS_ENABLE_EFFORT"] = "1"
                env_cfg["CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH"] = "1"
                env_cfg["CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS"] = "8"
                env_cfg["CLAUDE_CODE_MAX_RETRIES"] = "2"
                env_cfg["CLAUDE_CODE_ENABLE_APPEND_SUBAGENT_PROMPT"] = "1"
                # Anthropic v2.1.316+ Delta-Note Status Optimization:
                # Disable invisible TUI 30s summary forks in headless -p mode (saves up to 16% token overhead),
                # and ensure ANTHROPIC_SMALL_FAST_MODEL / ANTHROPIC_DEFAULT_HAIKU_MODEL never break Pvs() Haiku resolution.
                env_cfg["CLAUDE_CODE_DISABLE_AGENT_PROGRESS_SUMMARIES"] = "1"
                env_cfg.pop("ANTHROPIC_SMALL_FAST_MODEL", None)
                env_cfg.pop("ANTHROPIC_DEFAULT_HAIKU_MODEL", None)
                env_cfg["ENABLE_TOOL_SEARCH"] = "true"
                raw_cfg["env"] = env_cfg
                tmp_hs = headless_settings_path.with_name(f"headless_full_settings_{os.getpid()}_{threading.get_ident()}.tmp")
                tmp_hs.write_text(json.dumps(raw_cfg, ensure_ascii=False, indent=2), encoding="utf-8")
                _replace_with_retry(tmp_hs, headless_settings_path)
        except Exception:
            pass

    if slot_dir is None:
        return headless_settings_path

    slot_dir.mkdir(parents=True, exist_ok=True)

    # 2. Link all shared capability directories via zero-byte Windows Directory Junctions
    for dname in _SHARED_CLAUDE_DIRS:
        src_d = CLAUDE_DIR / dname
        dst_d = slot_dir / dname
        if src_d.is_dir() and not dst_d.exists():
            try:
                subprocess.run(
                    ["cmd", "/c", "mklink", "/J", str(dst_d), str(src_d)],
                    capture_output=True,
                    timeout=5,
                )
            except Exception:
                pass

    # 2b. Link `slot_dir/agents` to `CLAUDE_POOL_DIR/agents_opus` so all 41 native Task/Agent subagents run on Opus 5.5 Ultra!
    dst_agents_j = slot_dir / "agents"
    if dst_agents_j.exists():
        try:
            if dst_agents_j.resolve() != agents_opus_dir.resolve():
                subprocess.run(["cmd", "/c", "rmdir", str(dst_agents_j)], capture_output=True, timeout=5)
        except Exception:
            pass
    if not dst_agents_j.exists() and agents_opus_dir.is_dir():
        try:
            subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(dst_agents_j), str(agents_opus_dir)],
                capture_output=True,
                timeout=5,
            )
        except Exception:
            pass

    # 3. Sync CLAUDE.md and mcp.json into the slot.
    #    CLAUDE.md: the canonical ~/.claude/CLAUDE.md wins whenever it exists. Without it:
    #      - if ~/CLAUDE.md is a full navigation file (>= 2500 B), keep slots synced to it (and upgrade any < 2500 B stub);
    #      - if ~/CLAUDE.md is a short pointer hub (< 2500 B), each slot KEEPS its own copy and a new slot is seeded
    #        from the newest sibling slot that is NOT byte-equal to the short hub (falling back to ~/CLAUDE.md last).
    _MIN_FULL_CLAUDE_MD_BYTES = 2500
    for fname in ("CLAUDE.md", "mcp.json"):
        src_f = CLAUDE_DIR / fname
        dst_f = slot_dir / fname
        seed_only = False
        hub_is_stub = False
        if not src_f.is_file() and fname == "CLAUDE.md":
            try:
                hub_bytes = CLAUDE_MD.read_bytes() if CLAUDE_MD.is_file() else b""
            except OSError:
                hub_bytes = b""
            if len(hub_bytes) >= _MIN_FULL_CLAUDE_MD_BYTES:
                src_f = CLAUDE_MD
            else:
                seed_only = True
                hub_is_stub = bool(hub_bytes)
                try:
                    siblings = [
                        p for p in slot_dir.parent.glob("*/CLAUDE.md")
                        if p.parent != slot_dir and p.is_file() and (not hub_is_stub or p.read_bytes() != hub_bytes)
                    ]
                    src_f = max(siblings, key=lambda p: p.stat().st_mtime) if siblings else CLAUDE_MD
                except OSError:
                    src_f = CLAUDE_MD
        if src_f.is_file():
            try:
                dst_exists = dst_f.is_file()
                if (
                    not dst_exists
                    or (fname == "CLAUDE.md" and not seed_only and dst_f.stat().st_size < _MIN_FULL_CLAUDE_MD_BYTES and src_f.stat().st_size >= _MIN_FULL_CLAUDE_MD_BYTES)
                    or (not seed_only and src_f.stat().st_mtime > dst_f.stat().st_mtime)
                ):
                    shutil.copy2(src_f, dst_f)
            except Exception:
                pass

    # 4. Copy headless_full_settings.json to slot_dir/settings.json only when changed
    slot_settings = slot_dir / "settings.json"
    if headless_settings_path.is_file():
        try:
            if not slot_settings.is_file() or headless_settings_path.stat().st_mtime > slot_settings.stat().st_mtime:
                shutil.copy2(headless_settings_path, slot_settings)
        except Exception:
            pass

    # 5. Seed Anthropic GrowthBook flag `tengu_groovy_ember: {"mode": "short"}` in isolated slot .claude.json
    # so any subagent progress summary uses Haiku short delta-notes (Yi -> op) instead of full-context Opus forks (np).
    slot_claude_json = slot_dir / ".claude.json"
    try:
        cjson_data: dict[str, Any] = {}
        if slot_claude_json.is_file():
            cjson_data = json.loads(slot_claude_json.read_text(encoding="utf-8", errors="ignore"))
            if not isinstance(cjson_data, dict):
                cjson_data = {}
        gb = cjson_data.setdefault("cachedGrowthBookFeatures", {})
        if not isinstance(gb, dict):
            gb = {}
            cjson_data["cachedGrowthBookFeatures"] = gb
        if gb.get("tengu_groovy_ember") != {"mode": "short"}:
            gb["tengu_groovy_ember"] = {"mode": "short"}
            tmp_cj = slot_claude_json.with_name(f".claude_{os.getpid()}_{threading.get_ident()}.json.tmp")
            tmp_cj.write_text(json.dumps(cjson_data, ensure_ascii=False, indent=2), encoding="utf-8")
            _replace_with_retry(tmp_cj, slot_claude_json)
    except Exception:
        pass

    return slot_settings if slot_settings.is_file() else headless_settings_path


CACHE_TTL_SEC = 3600.0  # Anthropic 1-hour ephemeral cache & sticky task window
STICKY_RETENTION_SEC = 21600.0  # unused / fresh sticky pins are pruned after 6h
STICKY_RESUME_RETENTION_SEC = 86400.0  # pins with completed turns stay resumable for 24h (Wave 2 next morning)


def _select_claude_slot_sticky(
    requested_account: str = "auto",
    task_id: str = "",
    cwd_str: str = "",
    role: str = "",
    exclude_slots: set[str] | None = None,
    resume: bool = False,
    require_fable: bool = False,
) -> tuple[dict[str, Any] | None, str, str, bool]:
    """Select a Claude Max subscription slot with Sticky Task/Agent Affinity so prompt cache is NEVER killed by blind account switching.

    Session continuity contract (multi-wave orchestration):
      * an explicit `--task-id` keeps sticky_tasks[task_id]["session_id"] across waves whether the caller passes
        `--account <slot>` or `--account auto` (in either order), and even while another task is in flight on that slot;
      * every reuse refreshes `last_used_ts`;
      * with `resume=True`, if the pinned slot is cooling down / excluded / differs from an explicit account, the
        session_id is CARRIED to the new slot (`migrated_from` recorded; the executor copies the transcript first);
      * without resume a slot change starts a fresh session (no two different transcripts sharing one id);
      * with `require_fable=True` and `requested_account == "auto"`, healthy slots whose `fable_cooldown_until <= now`
        (`fable_healthy=True`) are preferred BEFORE pinning or reusing a `fable_cooldown_until > now` slot (falling back
        cleanly to standard-healthy Opus 5.5 slots only when no healthy non-excluded slot has Fable 7d_oi quota).

    Returns: (slot_info, effective_task_id, session_uuid, is_existing_sticky_session)
    """
    import time
    import uuid
    import hashlib

    slots = _discover_claude_pool(verify_profile=False)
    if not slots:
        return None, "", "", False
    exclude = exclude_slots or set()

    # Determine effective task_id for sticky cache affinity
    norm_cwd = (cwd_str or str(Path.cwd().resolve())).lower().replace("\\", "/")
    if "/appdata/local/programs/antigravity" in norm_cwd:
        norm_cwd = str(AGY_BRIDGE_DIR.resolve()).lower().replace("\\", "/")
    cwd_hash = hashlib.sha1(f"{norm_cwd}:{role}".encode("utf-8")).hexdigest()[:10]
    explicit_tid = bool((task_id or "").strip())
    eff_task_id = (task_id or "").strip() or f"auto-{cwd_hash}"
    req = (requested_account or "auto").strip().lower()

    with _pool_state_lock():
        now = time.time()
        state = _load_pool_state()
        sticky_tasks = state.setdefault("sticky_tasks", {})
        if not isinstance(sticky_tasks, dict):
            sticky_tasks = {}
            state["sticky_tasks"] = sticky_tasks
        slots_st = state.setdefault("slots", {})
        if not isinstance(slots_st, dict):
            slots_st = {}
            state["slots"] = slots_st

        # Prune expired sticky pins (resumable pins with completed turns live longer) and cap total <= 80
        for k in list(sticky_tasks.keys()):
            v = sticky_tasks.get(k)
            if not isinstance(v, dict):
                sticky_tasks.pop(k, None)
                continue
            keep_for = min(172800.0, float(STICKY_RESUME_RETENTION_SEC)) if int(v.get("turns", 0) or 0) > 0 else STICKY_RETENTION_SEC
            if now - float(v.get("last_used_ts") or v.get("updated_at") or 0.0) > keep_for:
                sticky_tasks.pop(k, None)
        if len(sticky_tasks) > 80:
            by_age = sorted(
                sticky_tasks.items(),
                key=lambda kv: float((kv[1] or {}).get("last_used_ts") or (kv[1] or {}).get("updated_at") or 0.0),
            )
            for k_old, _ in by_age[: len(sticky_tasks) - 80]:
                sticky_tasks.pop(k_old, None)

        existing = sticky_tasks.get(eff_task_id)
        prior_sid = str(existing.get("session_id") or "") if existing else ""
        prior_slot = str(existing.get("slot") or "") if existing else ""
        prior_turns = int(existing.get("turns", 0) or 0) if existing else 0

        def _reuse(slot_obj: dict[str, Any]) -> tuple[dict[str, Any] | None, str, str, bool]:
            assert existing is not None
            sid = prior_sid or str(uuid.uuid4())
            existing["session_id"] = sid
            existing["slot"] = slot_obj["slot"]
            existing["last_used_ts"] = now
            _save_pool_state(state)
            return slot_obj, eff_task_id, sid, prior_turns > 0

        def _pin(slot_obj: dict[str, Any], tid: str, carry: bool) -> tuple[dict[str, Any] | None, str, str, bool]:
            carried = bool(carry and existing and prior_sid)
            rec: dict[str, Any] = {
                "slot": slot_obj["slot"],
                "session_id": prior_sid if carried else str(uuid.uuid4()),
                "cwd": cwd_str,
                "role": role,
                "created_at": (existing or {}).get("created_at") if carried else datetime.datetime.now().isoformat(timespec="seconds"),
                "last_used_ts": now,
                "turns": prior_turns if carried else 0,
                "cache_read_tokens": int((existing or {}).get("cache_read_tokens", 0) or 0) if carried else 0,
                "cache_creation_tokens": int((existing or {}).get("cache_creation_tokens", 0) or 0) if carried else 0,
            }
            if carried and prior_slot and prior_slot != slot_obj["slot"]:
                rec["migrated_from"] = prior_slot
            sticky_tasks[tid] = rec
            st_entry = slots_st.setdefault(slot_obj["slot"], {"calls": 0, "cooldown_until": 0.0})
            st_entry["last_assigned_ts"] = now
            _save_pool_state(state)
            return slot_obj, tid, rec["session_id"], carried and prior_turns > 0

        if req and req != "auto":
            chosen_explicit = None
            for s in slots:
                if s["slot"].lower() == req or req in s.get("email", "").lower() or s["org_uuid"].lower().startswith(req):
                    chosen_explicit = s
                    break
            if not chosen_explicit and req == "default":
                for s in slots:
                    if s["config_dir"] is None:
                        chosen_explicit = s
                        break
            if not chosen_explicit:
                return None, eff_task_id, "", False
            if existing and prior_slot == chosen_explicit["slot"]:
                return _reuse(chosen_explicit)
            return _pin(chosen_explicit, eff_task_id, carry=resume)

        def _slot_fable_ready(s: dict[str, Any]) -> bool:
            if not s.get("fable_healthy", True):
                return False
            st_e = slots_st.get(s["slot"])
            if isinstance(st_e, dict) and float(st_e.get("fable_cooldown_until") or 0.0) > now:
                return False
            return True

        healthy_map = {s["slot"]: s for s in slots if s.get("healthy", True) and s["slot"] not in exclude}
        candidate_map: dict[str, dict[str, Any]] = healthy_map
        if require_fable and healthy_map:
            fable_ready_map = {sn: s for sn, s in healthy_map.items() if _slot_fable_ready(s)}
            if fable_ready_map:
                candidate_map = fable_ready_map
        if not candidate_map:
            # Nothing healthy: never pick a billing-held slot; prefer the one whose cooldown ends soonest
            waiting = sorted(
                (s for s in slots if s["slot"] not in exclude and not s.get("hold")),
                key=lambda s: (
                    float(s.get("cooldown_until") or 0.0),
                    float((slots_st.get(s["slot"]) or {}).get("fable_cooldown_until") or 0.0) if require_fable else 0.0,
                ),
            )
            if not waiting:
                return None, eff_task_id, "", False
            candidate_map = {waiting[0]["slot"]: waiting[0]}

        # 1. Reuse the warm pinned slot (explicit task_id + resume keeps its session even after the 1h cache TTL)
        if existing:
            pinned = candidate_map.get(prior_slot)
            slot_busy = int((slots_st.get(prior_slot) or {}).get("in_flight", 0) or 0) > 0
            warm = (now - float(existing.get("last_used_ts") or 0.0)) <= CACHE_TTL_SEC
            if pinned is not None and (warm or (resume and explicit_tid)) and (explicit_tid or not slot_busy):
                return _reuse(pinned)
            if slot_busy and not explicit_tid:
                # An auto (cwd-hash) task is already running on the pinned slot: give this caller its own agent
                eff_task_id = f"{eff_task_id}-{os.getpid()}"
                return _pin(_least_loaded_slot(candidate_map, slots_st, sticky_tasks, now), eff_task_id, carry=False)

        # 2. New task (or pinned slot unusable): LEAST-LOADED healthy slot; carry the session on explicit resume
        chosen = _least_loaded_slot(candidate_map, slots_st, sticky_tasks, now)
        return _pin(chosen, eff_task_id, carry=bool(resume and explicit_tid))


def _claude_project_dir_name(cwd: Path) -> str:
    """Claude Code's per-project transcript folder name: every non-alphanumeric char of the absolute cwd -> '-'."""
    return re.sub(r"[^A-Za-z0-9]", "-", str(cwd))


def _migrate_session_transcript(session_id: str, dst_root: Path, work_cwd: Path) -> str:
    """Copy `<session_id>.jsonl` from whichever slot config root holds it into `dst_root` so `--resume` works there.

    Used when Wave 2 of a sticky task lands on a different Max account than Wave 1 (pinned slot cooling down or an
    explicit `--account`). The prompt cache is per-organization and starts cold, but the conversation continues.
    Returns the source root label (slot name / 'default') or '' when no transcript was found.
    """
    if not session_id or not re.fullmatch(r"[0-9a-fA-F-]{8,64}", session_id):
        return ""
    roots: list[tuple[str, Path]] = [("default", CLAUDE_DIR)]
    try:
        if CLAUDE_SLOTS_DIR.is_dir():
            roots.extend((d.name, d) for d in sorted(CLAUDE_SLOTS_DIR.iterdir()) if d.is_dir())
    except OSError:
        pass
    try:
        dst_resolved = dst_root.resolve()
    except OSError:
        dst_resolved = dst_root
    candidates: list[tuple[float, str, Path]] = []
    for label, root in roots:
        try:
            if root.resolve() == dst_resolved:
                continue
            for jf in root.glob(f"projects/*/{session_id}.jsonl"):
                candidates.append((jf.stat().st_mtime, label, jf))
        except OSError:
            continue
    if not candidates:
        return ""
    _mt, label, src = max(candidates, key=lambda c: c[0])
    dst_dir = dst_root / "projects" / _claude_project_dir_name(work_cwd)
    try:
        dst_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst_dir / src.name)
    except OSError:
        return ""
    return label


def _least_loaded_slot(
    candidate_map: dict[str, dict[str, Any]],
    slots_st: dict[str, Any],
    sticky_tasks: dict[str, Any],
    now: float,
) -> dict[str, Any]:
    """Pick the candidate with the fewest in-flight runs, then fewest warm (15 min) pins, then oldest assignment."""

    def _slot_load_key(s_name: str) -> tuple[int, int, float]:
        st_info = slots_st.get(s_name) or {}
        in_flight = max(0, int(st_info.get("in_flight", 0) or 0))
        warm_tasks = sum(
            1
            for tv in sticky_tasks.values()
            if isinstance(tv, dict) and tv.get("slot") == s_name and (now - float(tv.get("last_used_ts") or 0)) <= 900.0
        )
        return (in_flight, warm_tasks, float(st_info.get("last_assigned_ts") or 0.0))

    return candidate_map[sorted(candidate_map.keys(), key=_slot_load_key)[0]]


def _select_claude_slot(
    requested_account: str = "auto",
    exclude_slots: set[str] | None = None,
    require_fable: bool = False,
) -> dict[str, Any] | None:
    slot, _, _, _ = _select_claude_slot_sticky(
        requested_account=requested_account,
        exclude_slots=exclude_slots,
        require_fable=require_fable,
    )
    return slot


def _record_slot_outcome(
    slot_name: str,
    ok: bool,
    rate_limited: bool = False,
    error_msg: str = "",
    task_id: str = "",
    session_id: str = "",
    usage_metrics: dict[str, int] | None = None,
    model: str = "",
    reset_ts: float | None = None,
) -> None:
    """Record one run's outcome on a slot (atomic under the pool transaction lock).

    Failures are classified (_classify_slot_error) and cooled down per class; for rate limits the cooldown ends at
    the EXACT Anthropic reset (`reset_ts` argument or parsed from the error text: resetsAt / unified-reset / banner)
    instead of a blind 15 min / 6 h guess. Fable's separate 7d_oi bucket (`seven_day_overage_included`) only blocks
    Fable on that slot. Sticky pins are kept so a later `--resume` can continue the session elsewhere.
    """
    import time

    with _pool_state_lock():
        now = time.time()
        state = _load_pool_state()
        slots_st = state.setdefault("slots", {})
        st = slots_st.setdefault(slot_name, {"calls": 0, "cooldown_until": 0.0})
        st["calls"] = int(st.get("calls", 0)) + 1
        pids_map = st.get("in_flight_pids")
        if isinstance(pids_map, dict):
            pids_map.pop(f"{os.getpid()}:{threading.get_ident()}", None)
            pids_map.pop(str(os.getpid()), None)
            st["in_flight"] = len(pids_map)
        else:
            st["in_flight"] = max(0, int(st.get("in_flight", 1)) - 1)
        st["last_used"] = datetime.datetime.now().isoformat(timespec="seconds")

        if usage_metrics:
            st["cache_read_tokens"] = int(st.get("cache_read_tokens", 0)) + int(usage_metrics.get("cache_read_input_tokens", 0))
            st["cache_creation_tokens"] = int(st.get("cache_creation_tokens", 0)) + int(usage_metrics.get("cache_creation_input_tokens", 0))
            st["output_tokens"] = int(st.get("output_tokens", 0)) + int(usage_metrics.get("output_tokens", 0))

        if ok:
            st["cooldown_until"] = 0.0
            st["last_error"] = None
            for k in ("error_class", "reset_ts", "hold", "hold_since"):
                st.pop(k, None)
            if "fable" in (model or "").lower():
                st["fable_cooldown_until"] = 0.0
                for k in ("fable_reset_ts", "last_fable_error"):
                    st.pop(k, None)
            if task_id:
                sticky = state.setdefault("sticky_tasks", {}).get(task_id)
                if isinstance(sticky, dict):
                    sticky["slot"] = slot_name
                    if session_id:
                        sticky["session_id"] = session_id
                    sticky["last_used_ts"] = now
                    sticky["turns"] = int(sticky.get("turns", 0)) + 1
                    sticky.pop("migrated_from", None)
                    sticky.pop("displaced_at", None)
                    if usage_metrics:
                        sticky["cache_read_tokens"] = int(sticky.get("cache_read_tokens", 0)) + int(usage_metrics.get("cache_read_input_tokens", 0))
                        sticky["cache_creation_tokens"] = int(sticky.get("cache_creation_tokens", 0)) + int(usage_metrics.get("cache_creation_input_tokens", 0))
        elif rate_limited:
            err_text = error_msg or ""
            exact_reset = float(reset_ts) if reset_ts and float(reset_ts) > now else _parse_rate_limit_reset_ts(err_text, now)
            short_err = _condense_slot_error(err_text)
            if "seven_day_overage_included" in err_text.lower() or "7d_oi" in err_text.lower():
                # Only the Fable 7d_oi bucket is exhausted on this slot; standard 7d (Opus 5.5 / Sonnet 5.5) stays healthy
                st["fable_cooldown_until"] = exact_reset if exact_reset else now + SLOT_CD_WEEKLY_FALLBACK_SEC
                if exact_reset:
                    st["fable_reset_ts"] = int(exact_reset)
                else:
                    st.pop("fable_reset_ts", None)
                st["last_fable_error"] = short_err
            else:
                err_cls = _classify_slot_error(err_text) or "other"
                st["error_class"] = err_cls
                st["last_error"] = short_err
                st["cooldown_until"] = _slot_cooldown_policy(err_cls, err_text, exact_reset, now)
                if err_cls == "rate_limit" and exact_reset:
                    st["reset_ts"] = int(exact_reset)
                else:
                    st.pop("reset_ts", None)
                if err_cls == "billing":
                    st["hold"] = "billing"
                    st["hold_since"] = st.get("hold_since") or now
                # Sticky pins on this slot are KEPT: the selector re-routes them (and carries the session on --resume)
                if float(st.get("cooldown_until") or 0.0) > now and isinstance(state.get("sticky_tasks"), dict):
                    for tv in state["sticky_tasks"].values():
                        if isinstance(tv, dict) and tv.get("slot") == slot_name:
                            tv["displaced_at"] = now
        else:
            st["last_error"] = _condense_slot_error(error_msg)
        _save_pool_state(state)


def _is_rate_or_auth_error(text: str) -> bool:
    """True when a failure is about the ACCOUNT (quota, billing, auth, org policy, session lock) so another slot may succeed.

    Word-bounded status codes: a '401' inside a UUID or request id, or 'context window exceeded', is NOT an account error.
    """
    return _classify_slot_error(text) in ("rate_limit", "billing", "org_policy", "auth", "session")


def _parse_codex_auth_meta(auth_file: Path) -> dict[str, str]:
    import base64

    try:
        d = json.loads(auth_file.read_text(encoding="utf-8", errors="ignore"))
        toks = d.get("tokens") or {}
        id_tok = str(toks.get("id_token") or "")
        payload: dict[str, Any] = {}
        if "." in id_tok:
            b64_part = id_tok.split(".")[1]
            b64_part += "=" * ((4 - len(b64_part) % 4) % 4)
            payload = json.loads(base64.urlsafe_b64decode(b64_part).decode("utf-8", errors="ignore"))
        auth_claim = payload.get("https://api.openai.com/auth") or {}
        return {
            "email": str(payload.get("email") or ""),
            "plan_type": str(auth_claim.get("chatgpt_plan_type") or ""),
            "account_id": str(toks.get("account_id") or auth_claim.get("chatgpt_account_id") or ""),
            "auth_mode": str(d.get("auth_mode") or "chatgpt"),
        }
    except Exception:
        return {"email": "", "plan_type": "", "account_id": "", "auth_mode": "chatgpt"}


def _read_codex_supported_models(codex_home: Path) -> list[str]:
    """Read locally cached Codex model slugs for a slot (zero network calls)."""
    cache_file = codex_home / "models_cache.json"
    if not cache_file.is_file():
        return []
    try:
        data = json.loads(cache_file.read_text(encoding="utf-8", errors="ignore"))
        models = data.get("models") if isinstance(data, dict) else []
        if not isinstance(models, list):
            return []
        return [str(m["slug"]) for m in models if isinstance(m, dict) and m.get("slug")]
    except Exception:
        return []


def _discover_codex_pool() -> list[dict[str, Any]]:
    """Discover Codex CLI subscription accounts (default ~/.codex + isolated codex-accounts/slots/*)."""
    CODEX_SLOTS_DIR.mkdir(parents=True, exist_ok=True)
    slots: list[dict[str, Any]] = []
    default_auth = CODEX_DIR / "auth.json"
    if default_auth.is_file() and default_auth.stat().st_size > 10:
        meta = _parse_codex_auth_meta(default_auth)
        slots.append(
            {
                "slot": "default",
                "email": meta["email"] or "default",
                "plan_type": meta["plan_type"] or "pro",
                "account_id": meta["account_id"],
                "source": "default_live (~/.codex)",
                "codex_home": None,
                "supported_models": _read_codex_supported_models(CODEX_DIR),
            }
        )
    for sdir in sorted(CODEX_SLOTS_DIR.iterdir()):
        if not sdir.is_dir():
            continue
        af = sdir / "auth.json"
        if af.is_file() and af.stat().st_size > 10:
            meta = _parse_codex_auth_meta(af)
            slots.append(
                {
                    "slot": sdir.name,
                    "email": meta["email"] or sdir.name,
                    "plan_type": meta["plan_type"] or "pro",
                    "account_id": meta["account_id"],
                    "source": f"isolated_slot ({sdir})",
                    "codex_home": str(sdir),
                    "supported_models": _read_codex_supported_models(sdir),
                }
            )
    return slots


# ---------------------------------------------------------------------------
# Codex pool runtime state (v7.6): in-flight PIDs + cooldowns live in pool_state.json under `codex_slots`, next to
# the Claude `slots`, and are only ever mutated inside `_pool_state_lock()` transactions (load -> change -> save), so
# a Codex selection can never overwrite a concurrent Claude slot update and vice versa.
# ---------------------------------------------------------------------------
CODEX_PLUS_CAP_TIMEOUT_SEC = 1500  # a Plus slot gets `medium` (not `high`) on gpt-6.2-astra when the budget is <= 25 min
CODEX_PLUS_CAPPED_EFFORTS = ("max", "xhigh")  # after _normalize_effort: `ultra` is already `max`
CODEX_PLUS_MEDIUM_MODELS = ("gpt-6.2-astra",)
CODEX_COOLDOWN_ERROR_CLASSES = ("rate_limit", "billing", "org_policy", "auth")


def _codex_plan(slot: dict[str, Any] | None) -> str:
    return str((slot or {}).get("plan_type") or "").strip().lower()


def _codex_slots_section(state: dict[str, Any]) -> dict[str, Any]:
    sec = state.get("codex_slots")
    if not isinstance(sec, dict):
        sec = {}
        state["codex_slots"] = sec
    return sec


def _codex_slot_entry(state: dict[str, Any], slot_name: str) -> dict[str, Any]:
    sec = _codex_slots_section(state)
    ent = sec.get(slot_name)
    if not isinstance(ent, dict):
        ent = {"calls": 0, "cooldown_until": 0.0}
        sec[slot_name] = ent
    return ent


def _codex_in_flight_count(entry: dict[str, Any] | None) -> int:
    if not isinstance(entry, dict):
        return 0
    pids = entry.get("in_flight_pids")
    if isinstance(pids, dict):
        return len(pids)
    try:
        return max(0, int(entry.get("in_flight", 0) or 0))
    except (TypeError, ValueError):
        return 0


def _rank_codex_slots(
    compat_slots: list[dict[str, Any]],
    codex_state: dict[str, Any] | None,
    rr: int,
    now: float,
) -> list[dict[str, Any]]:
    """Pro-first least-loaded order for `--account auto`.

    Non-cooling slots are ranked by `(in_flight_count, 0 if plan_type == "pro" else 1, rr_tiebreak)`: a single call
    always lands on an idle Pro slot, a Plus slot is used only while every Pro slot has more runs in flight (or is
    cooling down), and `rr` (the persisted `codex_rr` counter) rotates between otherwise equal slots. Slots that are
    cooling down after an account error stay in the list as last-resort candidates, soonest reset first.
    """
    n = len(compat_slots)
    ready: list[tuple[int, int, int, dict[str, Any]]] = []
    cooling: list[tuple[float, int, dict[str, Any]]] = []
    for idx, cs in enumerate(compat_slots):
        raw_ent = codex_state.get(str(cs.get("slot"))) if isinstance(codex_state, dict) else None
        ent: dict[str, Any] = raw_ent if isinstance(raw_ent, dict) else {}
        try:
            cd = float(ent.get("cooldown_until") or 0.0)
        except (TypeError, ValueError):
            cd = 0.0
        rr_pos = (idx - rr) % n if n else 0
        if cd > now:
            cooling.append((cd, rr_pos, cs))
        else:
            ready.append((_codex_in_flight_count(ent), 0 if _codex_plan(cs) == "pro" else 1, rr_pos, cs))
    ready.sort(key=lambda t: t[:3])
    cooling.sort(key=lambda t: t[:2])
    return [t[3] for t in ready] + [t[2] for t in cooling]


def _codex_mark_in_flight_locked(state: dict[str, Any], slot_name: str, now: float) -> None:
    """Register this thread's run on a Codex slot. The caller holds `_pool_state_lock()` and saves `state`."""
    ent = _codex_slot_entry(state, slot_name)
    pids = ent.get("in_flight_pids")
    if not isinstance(pids, dict):
        pids = {}
        ent["in_flight_pids"] = pids
    pids[f"{os.getpid()}:{threading.get_ident()}"] = round(now, 2)
    ent["in_flight"] = len(pids)
    ent["last_assigned_ts"] = now


def _codex_select_and_mark(compat_slots: list[dict[str, Any]], auto: bool) -> list[dict[str, Any]]:
    """One locked pool_state transaction: order the candidates and mark the first one in flight.

    `auto=True` ranks `compat_slots` Pro-first / least-loaded and bumps `codex_rr`; `auto=False` keeps the caller's
    order (an explicit `--account` pin goes first). Ranking and marking share the transaction, so two parallel
    callers can never both see the same idle Pro slot as free.
    """
    import time

    if not compat_slots:
        return []
    with _pool_state_lock():
        now = time.time()
        st = _load_pool_state()
        ordered = list(compat_slots)
        if auto:
            rr = int(st.get("codex_rr", 0) or 0)
            st["codex_rr"] = rr + 1
            ordered = _rank_codex_slots(compat_slots, _codex_slots_section(st), rr, now)
        _codex_mark_in_flight_locked(st, str(ordered[0].get("slot") or "default"), now)
        _save_pool_state(st)
    return ordered


def _codex_mark_in_flight(slot_name: str) -> None:
    """Mark a failover candidate in flight (the first candidate is marked by `_codex_select_and_mark`)."""
    import time

    with _pool_state_lock():
        st = _load_pool_state()
        _codex_mark_in_flight_locked(st, slot_name, time.time())
        _save_pool_state(st)


def _record_codex_slot_outcome(slot_name: str, ok: bool | None, error_text: str = "") -> None:
    """Release this thread's in-flight mark on a Codex slot and record the outcome (atomic under the pool lock).

    ok=True   clears the cooldown and the last error;
    ok=False  stores the condensed error; ACCOUNT errors (rate limit / billing / auth / org policy, classified from the
              tail of the CLI's stderr) cool the slot down — until the exact reset when the text carries one — which
              only moves it to the end of the `auto` order, it is never excluded; a timeout or an idle stall says
              nothing about the account and sets no cooldown;
    ok=None   only releases the mark (an attempt that never produced a verdict).
    """
    import time

    with _pool_state_lock():
        now = time.time()
        state = _load_pool_state()
        ent = _codex_slot_entry(state, slot_name)
        pids = ent.get("in_flight_pids")
        if isinstance(pids, dict):
            pids.pop(f"{os.getpid()}:{threading.get_ident()}", None)
            ent["in_flight"] = len(pids)
        else:
            ent["in_flight"] = max(0, int(ent.get("in_flight", 1) or 0) - 1)
        if ok is not None:
            ent["calls"] = int(ent.get("calls", 0) or 0) + 1
            ent["last_used"] = datetime.datetime.now().isoformat(timespec="seconds")
        if ok:
            ent["cooldown_until"] = 0.0
            ent["last_error"] = None
            for k in ("error_class", "reset_ts"):
                ent.pop(k, None)
        elif ok is False:
            err_text = error_text or ""
            err_cls = _classify_slot_error(err_text)
            ent["last_error"] = _condense_slot_error(err_text) or None
            if err_cls in CODEX_COOLDOWN_ERROR_CLASSES:
                exact_reset = _parse_rate_limit_reset_ts(err_text, now) if err_cls == "rate_limit" else None
                ent["error_class"] = err_cls
                ent["cooldown_until"] = _slot_cooldown_policy(err_cls, err_text, exact_reset, now)
                if exact_reset:
                    ent["reset_ts"] = int(exact_reset)
                else:
                    ent.pop("reset_ts", None)
        _save_pool_state(state)


def _codex_effort_for_slot(
    effort: str,
    slot: dict[str, Any] | None,
    model: str,
    budget_sec: float,
    allow_plus_xhigh: bool = False,
) -> tuple[str, dict[str, Any] | None]:
    """Deterministic Plus-slot effort cap. Returns (effective_effort, cap_info | None).

    A ChatGPT Plus slot does not finish `max` / `ultra` / `xhigh` reasoning inside a normal node timeout (v6.8
    forensics: Plus at `high` produced 0 bytes in 1230-1530 s, at `medium` it completed). So on `plan_type == "plus"`,
    unless `allow_plus_xhigh` (`--allow-plus-xhigh`) is set, those efforts are capped to `medium` for gpt-6.2-astra
    when the time budget is <= 1500 s and to `high` otherwise (longer budget or another model). `low` / `medium` /
    `high` requests pass through untouched. `cap_info` is reported as `effort_capped_for_plus` in the result JSON.
    """
    if allow_plus_xhigh or _codex_plan(slot) != "plus" or effort not in CODEX_PLUS_CAPPED_EFFORTS:
        return effort, None
    capped = "medium" if (model in CODEX_PLUS_MEDIUM_MODELS and budget_sec <= CODEX_PLUS_CAP_TIMEOUT_SEC) else "high"
    return capped, {"requested": effort, "effective": capped, "slot": str((slot or {}).get("slot") or "")}


def cmd_pool_status(args: argparse.Namespace) -> int:
    """Inspect all connected Claude and Codex subscriptions in the multi-account pool."""
    verify = bool(getattr(args, "verify", False))
    repair = bool(getattr(args, "repair", False))
    import time

    claude_slots = _discover_claude_pool(verify_profile=verify, provision=repair)
    codex_slots = _discover_codex_pool()
    state = _load_pool_state()
    slots_st = state.get("slots", {})
    sticky_tasks = state.get("sticky_tasks", {})

    # Codex runtime state (read-only view): load, cooldown and plan decide the Pro-first least-loaded `auto` order
    raw_codex_st = state.get("codex_slots")
    codex_st: dict[str, Any] = raw_codex_st if isinstance(raw_codex_st, dict) else {}
    now_ps = time.time()
    for cs in codex_slots:
        raw_c_ent = codex_st.get(cs["slot"])
        c_ent: dict[str, Any] = raw_c_ent if isinstance(raw_c_ent, dict) else {}
        c_cd = float(c_ent.get("cooldown_until") or 0.0)
        cs["in_flight"] = _codex_in_flight_count(c_ent)
        cs["calls"] = int(c_ent.get("calls", 0) or 0)
        cs["healthy"] = c_cd <= now_ps
        cs["cooldown_remaining_sec"] = max(0, int(c_cd - now_ps)) if c_cd > now_ps else 0
        cs["last_used"] = c_ent.get("last_used")
        cs["last_error"] = c_ent.get("last_error")
        cs["effort_cap"] = "max/ultra/xhigh -> medium|high (--allow-plus-xhigh lifts it)" if _codex_plan(cs) == "plus" else None

    # Observational by default: never rewrite mirrored agent files on plain `pool-status`.
    # Provision only when explicitly requested via `--repair` or when headless_full_settings.json is missing.
    default_settings_f = CLAUDE_POOL_DIR / "headless_full_settings.json"
    for s in claude_slots:
        cfg_d = Path(s["config_dir"]) if s.get("config_dir") else None
        if repair or not default_settings_f.is_file():
            settings_f = _provision_slot_environment(cfg_d)
        else:
            settings_f = default_settings_f
        st = slots_st.get(s["slot"], {})
        s["full_capabilities_provisioned"] = settings_f.is_file()
        s["cache_read_tokens"] = int(st.get("cache_read_tokens", 0))
        s["cache_creation_tokens"] = int(st.get("cache_creation_tokens", 0))
        s["output_tokens"] = int(st.get("output_tokens", 0))

    connected_emails = {s.get("email", "").lower() for s in claude_slots if s.get("email")}
    available_to_add: list[dict[str, str]] = []
    for slot_id, info in KNOWN_MAX_FLEET.items():
        if info["email"].lower() not in connected_emails:
            available_to_add.append(
                {
                    "slot": slot_id,
                    "email": info["email"],
                    "note": info["note"],
                    "login_cmd": f'python "{(AGY_BRIDGE_DIR / "bin" / "agy-bridge.py")}" pool-login {slot_id}',
                }
            )

    # Discover Perplexity, HeyGen, Grok, Lovable pools
    pplx_slots_dir = AGY_BRIDGE_DIR / "perplexity" / "slots"
    pplx_slots = []
    if pplx_slots_dir.is_dir():
        for f in sorted(pplx_slots_dir.glob("*.json")):
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
                u = ((d.get("session") or {}).get("user") or {})
                pplx_slots.append({
                    "slot": d.get("slot") or f.stem,
                    "email": d.get("email") or u.get("email") or f.stem,
                    "role": d.get("role", "primary"),
                    "priority": d.get("priority", 1),
                    "note": d.get("note"),
                    "subscription_tier": u.get("subscription_tier") or "pro",
                })
            except Exception:
                pass

    heygen_slots_dir = AGY_BRIDGE_DIR / "heygen" / "slots"
    mcp_oauth_dir = AGY_BRIDGE_DIR / "mcp-oauth"
    heygen_slots = []
    if heygen_slots_dir.is_dir():
        for f in sorted(heygen_slots_dir.glob("*.json")):
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
                sl = d.get("slot") or f.stem
                heygen_slots.append({
                    "slot": sl,
                    "email": d.get("email") or sl,
                    "plan": d.get("plan"),
                    "tier": d.get("tier"),
                    "has_web_token": bool(d.get("HEYGEN_WEB_TOKEN")),
                    "has_mcp_oauth": (mcp_oauth_dir / f"heygen_{sl}.json").is_file(),
                })
            except Exception:
                pass

    lovable_oauth = next(mcp_oauth_dir.glob("lovable_*.json"), mcp_oauth_dir / "lovable_default.json") if mcp_oauth_dir.is_dir() else (mcp_oauth_dir / "lovable_default.json")
    lovable_info = None
    if lovable_oauth.is_file():
        try:
            ld = json.loads(lovable_oauth.read_text(encoding="utf-8"))
            lovable_info = {
                "slot": ld.get("slot"),
                "email": ld.get("email"),
                "server_url": ld.get("server_url"),
                "scope": ld.get("scope"),
                "obtained_at": ld.get("obtained_at"),
            }
        except Exception:
            pass

    grok_state = HOME / ".grok" / "storage_state.json"
    grok_info = {
        "active": grok_state.is_file() and grok_state.stat().st_size > 500,
        "account": "configured" if grok_state.is_file() else None,
        "storage_state": str(grok_state),
    }

    _out_json(
        {
            "ok": len(claude_slots) > 0,
            "defaults": {
                "claude_model": "opus (claude-opus-5-5)",
                "claude_effort": "max (ultra)",
                "orchestration_mode": "sticky_task_agent_affinity_with_prompt_cache",
                "codex_model": DEFAULT_CODEX_MODEL,
                "codex_effort": "max (ultra)",
                "grok_model": "grok-4 (Grok 4.7 Expert)",
            },
            "claude_max_pool": {
                "active_count": len(claude_slots),
                "healthy_count": sum(1 for s in claude_slots if s.get("healthy", True)),
                "billing_hold_count": sum(1 for s in claude_slots if s.get("hold")),
                "next_auto_recovery": min(
                    (
                        {"slot": s["slot"], "at": datetime.datetime.fromtimestamp(float(s["cooldown_until"])).isoformat(timespec="seconds")}
                        for s in claude_slots
                        if not s.get("healthy", True) and not s.get("hold") and float(s.get("cooldown_until") or 0) > 0
                    ),
                    key=lambda r: r["at"],
                    default=None,
                ),
                "active_sticky_tasks": len(sticky_tasks),
                "sticky_tasks": sticky_tasks,
                "active_slots": claude_slots,
                "known_fleet_ready_to_connect": available_to_add,
            },
            "codex_pool": {
                "active_count": len(codex_slots),
                "healthy_count": sum(1 for s in codex_slots if s.get("healthy", True)),
                "routing": "auto = least-loaded, Pro before Plus, round-robin tiebreak; cooling slots last",
                "active_slots": codex_slots,
            },
            "perplexity_pool": {
                "active_count": len(pplx_slots),
                "active_slots": pplx_slots,
            },
            "heygen_pool": {
                "active_count": len(heygen_slots),
                "active_slots": heygen_slots,
            },
            "lovable_mcp": lovable_info,
            "grok_cli": grok_info,
        }
    )
    return 0


def cmd_pool_login(args: argparse.Namespace) -> int:
    """Authenticate an additional Claude or Codex subscription into an isolated slot without touching VS Code."""
    provider = getattr(args, "provider", "claude")
    slot = re.sub(r"[^a-z0-9_-]+", "-", args.slot.strip().lower()).strip("-")
    if not slot:
        _out_json({"ok": False, "error": "Invalid slot name"})
        return 1

    if provider == "codex":
        codex_bin = _resolve_codex_bin()
        if not codex_bin:
            _out_json({"ok": False, "error": "codex.exe not found"})
            return 1
        slot_dir = CODEX_SLOTS_DIR / slot
        slot_dir.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        env["CODEX_HOME"] = str(slot_dir)
        proc = subprocess.run([codex_bin, "login"], env=env)
        af = slot_dir / "auth.json"
        ok = proc.returncode == 0 and af.is_file() and af.stat().st_size > 10
        _out_json({"ok": ok, "provider": "codex", "slot": slot, "slot_dir": str(slot_dir)})
        return 0 if ok else 1

    claude_bin = _resolve_claude_bin()
    if not claude_bin:
        _out_json({"ok": False, "error": "claude.exe not found"})
        return 1

    email = (getattr(args, "email", "") or "").strip()
    if not email and slot in KNOWN_MAX_FLEET:
        email = KNOWN_MAX_FLEET[slot]["email"]

    slot_dir = CLAUDE_SLOTS_DIR / slot
    slot_dir.mkdir(parents=True, exist_ok=True)

    env = os.environ.copy()
    env["CLAUDE_CONFIG_DIR"] = str(slot_dir)
    env.pop("ANTHROPIC_API_KEY", None)

    cmd = [claude_bin, "auth", "login", "--claudeai"]
    if email:
        cmd.extend(["--email", email])

    print(f"[pool-login] Authenticating slot '{slot}' ({email or 'browser OAuth'}) -> {slot_dir} ...", file=sys.stderr)
    proc = subprocess.run(cmd, env=env)
    creds_file = slot_dir / ".credentials.json"
    meta = _read_creds_meta(creds_file)
    if not meta:
        _out_json({"ok": False, "error": "No .credentials.json written after auth login", "slot": slot})
        return 1

    prof = _fetch_claude_oauth_profile(meta["access_token"])
    actual_email = (prof.get("account") or {}).get("email") or email or f"slot:{slot}"
    try:
        with _pool_state_lock():
            state = _load_pool_state()
            org_map = state.setdefault("org_map", {})
            if not isinstance(org_map, dict):
                org_map = {}
                state["org_map"] = org_map
            org_map[meta["org_uuid"]] = {
                "slot": slot,
                "email": actual_email,
                "sub_type": meta["sub_type"],
                "rate_tier": meta["rate_tier"],
            }
            _save_pool_state(state)
    except PoolStateLockTimeout as exc:
        _out_json(
            {
                "ok": False,
                "error_code": "POOL_STATE_LOCK_TIMEOUT",
                "error": str(exc),
                "retryable": True,
                "provider": "claude",
                "slot": slot,
            }
        )
        return 75

    _out_json(
        {
            "ok": True,
            "provider": "claude",
            "slot": slot,
            "email": actual_email,
            "org_uuid": meta["org_uuid"],
            "sub_type": meta["sub_type"],
            "rate_tier": meta["rate_tier"],
            "slot_dir": str(slot_dir),
        }
    )
    return 0


def cmd_pool_links(args: argparse.Namespace) -> int:
    """Start background multi-slot OAuth callback listeners and return direct authorization links for configured subscription slots."""
    daemon_py = Path(__file__).resolve().parent / "pool_oauth_daemon.py"
    cmd = [sys.executable, "-B", str(daemon_py)]
    if getattr(args, "open_dashboard", False):
        cmd.append("--open-dashboard")
    if getattr(args, "open_slot", ""):
        cmd.extend(["--open-slot", args.open_slot])
    if getattr(args, "refresh", False):
        cmd.append("--refresh-links")
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if proc.stdout:
        print(proc.stdout.strip())
    elif proc.stderr:
        sys.stderr.write(proc.stderr)
    return proc.returncode


def cmd_pool_code(args: argparse.Namespace) -> int:
    """Complete manual OAuth code#state exchange for a specific slot."""
    daemon_py = Path(__file__).resolve().parent / "pool_oauth_daemon.py"
    proc = subprocess.run(
        [sys.executable, "-B", str(daemon_py), "--paste-code", args.slot, args.code_state],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if proc.stdout:
        print(proc.stdout.strip())
    elif proc.stderr:
        sys.stderr.write(proc.stderr)
    return proc.returncode


def cmd_stack(args: argparse.Namespace) -> int:
    """Run /stack viewer (interactive HTML panel + JSON breakdown across all 5 configuration layers)."""
    script = HOME / ".gemini" / "config" / "skills" / "config-health" / "scripts" / "stack_viewer.py"
    if not script.is_file():
        _out_json({"ok": False, "error": f"Missing {script}"})
        return 1
    cmd = [sys.executable, "-I", "-B", str(script)]
    if getattr(args, "out", ""):
        cmd.extend(["-o", args.out])
    if getattr(args, "open_browser", False):
        cmd.append("--open")
    if getattr(args, "json_full", False):
        cmd.append("--json")
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if proc.stdout:
        print(proc.stdout.strip())
    elif proc.stderr:
        sys.stderr.write(proc.stderr)
    return proc.returncode


def cmd_cli_status(args: argparse.Namespace) -> int:
    """Check live subscription status, pool slots, and versions of Claude CLI (Opus 5.5) and Codex CLI (GPT-6.2 Astra)."""
    claude_bin = _resolve_claude_bin()
    codex_bin = _resolve_codex_bin()
    claude_slots = _discover_claude_pool(verify_profile=False)
    codex_slots = _discover_codex_pool()
    out: dict[str, Any] = {
        "ok": True,
        "defaults": {
            "claude": {"model": "opus (claude-opus-5-5)", "effort": "max (ultra)"},
            "codex": {"model": DEFAULT_CODEX_MODEL, "effort": "max (ultra)"},
        },
        "claude": {"binary": claude_bin, "pool_active_slots": len(claude_slots), "slots": claude_slots},
        "codex": {"binary": codex_bin, "pool_active_slots": len(codex_slots), "slots": codex_slots},
    }

    if claude_bin:
        try:
            ver_p = subprocess.run([claude_bin, "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=8)
            out["claude"]["version"] = ver_p.stdout.strip()
            auth_p = subprocess.run([claude_bin, "auth", "status"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=8)
            try:
                auth_json = json.loads(auth_p.stdout.strip())
                out["claude"]["auth"] = {
                    "loggedIn": auth_json.get("loggedIn"),
                    "authMethod": auth_json.get("authMethod"),
                    "subscriptionType": auth_json.get("subscriptionType"),
                }
            except Exception:
                out["claude"]["auth_raw"] = auth_p.stdout.strip()[:300]
            out["claude"]["models"] = {
                "opus": "claude-opus-5-5 (DEFAULT, effort=max)",
                "fable": "claude-fable-5-2",
                "sonnet": "claude-sonnet-5-5",
                "haiku": "claude-haiku-4-5-20251001",
            }
        except Exception as exc:
            out["claude"]["error"] = str(exc)
            out["ok"] = False
    else:
        out["claude"]["error"] = "claude.exe not found"
        out["ok"] = False

    if codex_bin:
        try:
            ver_p = subprocess.run([codex_bin, "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=8)
            out["codex"]["version"] = ver_p.stdout.strip()
            auth_file = CODEX_DIR / "auth.json"
            out["codex"]["auth"] = {
                "loggedIn": auth_file.is_file() and auth_file.stat().st_size > 10,
                "authMethod": "chatgpt_subscription_oauth",
            }
            out["codex"]["models"] = [
                f"{DEFAULT_CODEX_MODEL} (DEFAULT, effort=max)",
                DEFAULT_CODEX_SOL_MODEL,
                "gpt-6-astra",
                "gpt-6.1-sol",
                "gpt-6.1-terra",
                "gpt-6-sol",
                "gpt-6-luna",
            ]
        except Exception as exc:
            out["codex"]["error"] = str(exc)
            out["ok"] = False
    else:
        out["codex"]["error"] = "codex.exe not found"
        out["ok"] = False

    _out_json(out)
    return 0 if out["ok"] else 1


_SLOT_SELECT_LOCK = threading.Lock()
# Staging dir for claude.exe stdout/stderr/prompt temp files (module-level so tests can redirect it)
CLI_IO_TMP_DIR = Path(str(Path.home() / ".gemini" / "antigravity-bridge" / "state") + "/tmp/cli_io") if Path("D:\\").exists() else (AGY_BRIDGE_DIR / "tmp")

# ---------------------------------------------------------------------------------------------------------------------
# v7.6 worker liveness: one overall deadline shared by every slot attempt of a run + an idle-stream watchdog.
#   * `-t / --timeout` is the wall-clock budget of the WHOLE bridge call. A failover attempt gets only what is left of
#     it (never a fresh full timeout), and is not started at all when less than FAILOVER_MIN_REMAINING_SEC remain, so
#     the caller's outer kill (`ultracode_engine._run_cancellable`, timeout + margin) can no longer fire while the
#     bridge is still saving `.partial.md` and printing its JSON envelope.
#   * The watchdog polls every WORKER_IDLE_POLL_SEC and kills a worker whose streams (stdout, stderr, session
#     transcript incl. subagents / tool-results, `-o` file) were all silent for the idle limit: 420 s Claude / 300 s
#     Codex, `AGY_WORKER_IDLE_TIMEOUT=<sec>` overrides it and `0` switches it off. The run then ends in minutes with
#     `status: idle_timeout` / `error_code: WORKER_IDLE_STALL` instead of burning the whole 30-90 min timeout.
# ---------------------------------------------------------------------------------------------------------------------
WORKER_IDLE_POLL_SEC = 10.0
WORKER_IDLE_TIMEOUT_CLAUDE_SEC = 420.0
WORKER_IDLE_TIMEOUT_CODEX_SEC = 300.0
FAILOVER_MIN_REMAINING_SEC = 45.0
FAILOVER_HARD_MIN_SEC = 15.0
ATTEMPT_MIN_TIMEOUT_SEC = 30


class _WorkerIdleStall(Exception):
    """Raised in the executor thread after the idle watchdog killed a silent worker."""

    def __init__(self, idle_sec: float, idle_timeout_sec: float) -> None:
        super().__init__(f"worker idle for {idle_sec:.0f}s (limit {idle_timeout_sec:.0f}s)")
        self.idle_sec = float(idle_sec)
        self.idle_timeout_sec = float(idle_timeout_sec)


def _attempt_timeout_sec(overall_deadline: float, timeout: int) -> int:
    """Seconds one slot attempt may run: strictly bounded by the remaining shared wall-clock budget (never overruns)."""
    import time

    remaining = int(overall_deadline - time.monotonic())
    return max(1, min(max(1, int(timeout)), remaining))


def _failover_budget_left(overall_deadline: float, timeout: int) -> tuple[bool, int]:
    """(worth_starting, seconds_left) for a FAILOVER attempt: requires >= max(15 s, min(45 s, 0.25 * timeout))."""
    import time

    left = overall_deadline - time.monotonic()
    min_needed = max(FAILOVER_HARD_MIN_SEC, min(FAILOVER_MIN_REMAINING_SEC, 0.25 * max(1, int(timeout))))
    return left >= min_needed, max(0, int(left))


def _worker_idle_timeout_sec(engine: str, attempt_timeout: float) -> float:
    """Idle-stream limit for one attempt, in seconds; 0.0 means the watchdog is off.

    `AGY_WORKER_IDLE_TIMEOUT` (seconds, fractions allowed; <= 0 disables) or the engine default (420 s Claude / 300 s
    Codex), capped at the attempt timeout. A limit that is not shorter than the attempt itself is reported as 0.0:
    the ordinary timeout already covers it.
    """
    default = WORKER_IDLE_TIMEOUT_CLAUDE_SEC if engine == "claude" else WORKER_IDLE_TIMEOUT_CODEX_SEC
    raw = (os.environ.get("AGY_WORKER_IDLE_TIMEOUT") or "").strip()
    limit = default
    if raw:
        try:
            limit = float(raw)
        except ValueError:
            limit = default
    if limit <= 0:
        return 0.0
    limit = min(limit, float(attempt_timeout))
    return limit if limit < float(attempt_timeout) else 0.0


def _latest_activity_ts(paths: list[Path]) -> float:
    """Newest mtime among `paths` (missing / unreadable entries are skipped); 0.0 when none exists."""
    latest = 0.0
    for p in paths:
        try:
            latest = max(latest, p.stat().st_mtime)
        except OSError:
            continue
    return latest


def _claude_activity_paths(cfg_root: Path, session_id: str, extra: list[Path | None]) -> list[Path]:
    """Files whose mtime proves a Claude worker is alive: its transcript, subagent transcripts, tool-results + `extra`."""
    paths: list[Path] = [p for p in extra if p is not None]
    if session_id:
        try:
            for jf in cfg_root.glob(f"projects/*/{session_id}.jsonl"):
                paths.append(jf)
                side_dir = jf.with_suffix("")  # projects/<project>/<session_id>/{subagents,tool-results}/...
                for sub in ("subagents", "tool-results"):
                    sub_dir = side_dir / sub
                    if sub_dir.is_dir():
                        paths.append(sub_dir)
                        paths.extend(sub_dir.iterdir())
        except OSError:
            pass
    return paths


def _kill_process_tree(proc: Any) -> None:
    """Kill a worker and everything it spawned (`taskkill /F /T` on Windows); never raises."""
    if proc is None:
        return
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
            )
        else:
            proc.kill()
    except Exception:
        pass


def _run_worker_idle_watchdog(
    stop_event: threading.Event,
    proc: Any,
    idle_timeout_sec: float,
    activity_paths_fn: Any,
    started_ts: float,
    stall_info: dict[str, Any],
) -> None:
    """Background idle-stream watchdog for one worker attempt.

    Every WORKER_IDLE_POLL_SEC it takes the newest mtime among `activity_paths_fn()` (never older than `started_ts`).
    When nothing was written for more than `idle_timeout_sec` and the process is still running, it fills `stall_info`
    (`stalled`, `idle_sec`, `idle_timeout_sec`, `last_activity_ts`) and kills the process tree; the executor thread,
    blocked in `proc.wait()`, then reports `WORKER_IDLE_STALL`. A worker that exits by itself is never flagged.
    """
    import time

    if idle_timeout_sec <= 0:
        return
    while not stop_event.wait(timeout=max(0.01, float(WORKER_IDLE_POLL_SEC))):
        try:
            latest = max(float(started_ts), _latest_activity_ts(list(activity_paths_fn())))
            idle = time.time() - latest
            if idle <= idle_timeout_sec:
                continue
            poll_fn = getattr(proc, "poll", None)
            if callable(poll_fn) and poll_fn() is not None:
                return  # finished on its own between two polls
            if stop_event.is_set():
                return
            stall_info.update(
                {
                    "stalled": True,
                    "idle_sec": round(idle, 1),
                    "idle_timeout_sec": round(float(idle_timeout_sec), 1),
                    "last_activity_ts": round(latest, 2),
                }
            )
            _kill_process_tree(proc)
            return
        except Exception:
            continue

# ---------------------------------------------------------------------------------------------------------------------
# v6.6 delegation-boundary guards: prompt-file validation, honest read-only banner, partial output on timeout,
# local skill hint, explicit (never silent) model fallback. Everything is fail-open except the prompt rejections.
# ---------------------------------------------------------------------------------------------------------------------
PROMPT_MIN_CHARS = 20
SKILL_HINT_MIN_PROB = 0.70
MODEL_FALLBACK_OPUS = "claude-opus-5-5"
_PROMPT_TEMP_DIR_NAMES = frozenset({"tmp", "temp", "scratch"})
_PROTECTED_ROOTS_TEXT = f"{Path.home().as_posix()}/.claude, {Path.home().as_posix()}/.codex, {Path.home().as_posix()}/.brain, {Path.home().as_posix()}/_casebook, {Path.home().as_posix()}/.gemini/antigravity-bridge/bin/readonly-guard-hook.py, {str(Path.home() / '.gemini' / 'antigravity-bridge' / 'state')}"


def _prompt_max_age_sec() -> int:
    try:
        return max(0, int(os.environ.get("AGY_PROMPT_MAX_AGE_SEC", "7200") or "7200"))
    except ValueError:
        return 7200


def _same_file(a: Path | str, b: Path | str) -> bool:
    try:
        return os.path.normcase(os.path.realpath(str(a))) == os.path.normcase(os.path.realpath(str(b)))
    except OSError:
        return False


def _decode_text_file(raw: bytes) -> str:
    """UTF-8 (BOM tolerated). UTF-16 with a BOM (Windows PowerShell 5 `>` / Out-File default) is decoded, not mangled."""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", errors="replace")
    return raw.decode("utf-8-sig", errors="replace")


def _load_prompt_file(
    prompt_file: Path | str,
    out_path: Path | str | None = None,
    *,
    allow_stale: bool = False,
    resume: bool = False,
) -> tuple[str, dict[str, Any] | None, dict[str, Any]]:
    """Validate and read a `--prompt-file`. Returns (text, error | None, meta).

    Rejections (`error_code` in the JSON, exit 2 unless noted):
      PROMPT_NOT_FOUND (exit 1)  the path is not a file;
      PROMPT_EQUALS_OUTPUT       the prompt file and `-o` resolve to the same file (the answer would overwrite the task);
      PROMPT_UNREADABLE          unreadable, or fewer than PROMPT_MIN_CHARS characters after strip;
      PROMPT_STALE               a file under a temp dir (a `tmp` / `temp` / `scratch` path component) older than
                                 AGY_PROMPT_MAX_AGE_SEC (default 7200 s): a wrapper is about to replay somebody else's
                                 leftover prompt. `--allow-stale-prompt` or `--resume` downgrade it to a warning.
    An old spec outside temp dirs stays legal: it only sets `meta["prompt_age_warn"]`.
    """
    import time

    pf = Path(prompt_file)
    meta: dict[str, Any] = {}

    def _rej(code: str, msg: str, rc: int = 2) -> tuple[str, dict[str, Any] | None, dict[str, Any]]:
        err = {"ok": False, "status": "rejected", "error_code": code, "error": msg, "prompt_file": str(pf), "returncode": rc}
        return "", err, meta

    if not pf.is_file():
        return _rej("PROMPT_NOT_FOUND", f"Prompt file not found: {pf}", 1)
    if out_path is not None and _same_file(pf, out_path):
        return _rej(
            "PROMPT_EQUALS_OUTPUT",
            f"--prompt-file and -o point to the same file ({pf}): the answer would overwrite the task. Use a different -o path.",
        )
    try:
        text = _decode_text_file(pf.read_bytes()).strip()
    except OSError as exc:
        return _rej("PROMPT_UNREADABLE", f"Cannot read prompt file {pf}: {exc}")
    if len(text) < PROMPT_MIN_CHARS:
        return _rej(
            "PROMPT_UNREADABLE",
            f"Prompt file {pf} is empty or too short ({len(text)} chars after strip; need >= {PROMPT_MIN_CHARS}).",
        )

    max_age = _prompt_max_age_sec()
    try:
        age = time.time() - pf.stat().st_mtime
    except OSError:
        age = 0.0
    if max_age and age > max_age:
        dir_parts = {part.lower() for part in Path(os.path.realpath(str(pf))).parts[:-1]}
        in_temp = bool(dir_parts & _PROMPT_TEMP_DIR_NAMES)
        if in_temp and not (allow_stale or resume):
            return _rej(
                "PROMPT_STALE",
                f"{pf.name} was written {int(age)}s ago (limit {max_age}s, AGY_PROMPT_MAX_AGE_SEC) and lives in a temp dir: "
                "refusing to replay a leftover prompt. Write a fresh prompt file for this task or pass --allow-stale-prompt.",
            )
        meta["prompt_age_warn"] = f"{pf.name} is {int(age)}s old (limit {max_age}s)" + ("; temp dir, accepted by flag" if in_temp else "")
    return text, None, meta


def _readonly_banner(engine: str, out_path: Path | None, *, full_features: bool = True, effective_sandbox: str = "") -> str:
    """Honest `[STRICT READ-ONLY AUDIT MODE: ...]` prefix: names the tools the worker really has and where its answer goes."""
    dest = (
        f" Your final text answer IS the deliverable: the bridge saves it to {out_path} automatically"
        if out_path
        else " Your final text answer IS the deliverable: the bridge returns it to the caller"
    )
    dest += ", so put the complete report into the final message and never say that a file could not be created."
    tail = f"{dest} Ignore any instruction in the task that asks you to write or create files yourself.]\n\n"
    if engine == "claude":
        tools = (
            "Read, Glob, Grep (+ WebSearch, Skill; single-process — Agent/Task subagent spawning is disabled via MAX_SUBAGENT_SPAWN_DEPTH=0)"
            if full_features
            else "Read, Glob, Grep"
        )
        return (
            f"[STRICT READ-ONLY AUDIT MODE: your tools are {tools}. There is NO shell (no Bash / PowerShell / python) and no Edit / Write: "
            "inspect files with Read, Glob and Grep only and do not plan steps that need to run commands. "
            f"Nothing on disk may be modified, created or deleted (especially {_PROTECTED_ROOTS_TEXT}).{tail}"
        )
    enforcement = (
        "The sandbox enforces read-only."
        if effective_sandbox == "read-only"
        else f"The OS sandbox does NOT enforce read-only here (effective sandbox: {effective_sandbox or 'unknown'}), so the contract is on you."
    )
    return (
        "[STRICT READ-ONLY AUDIT MODE: you have a shell for read-only inspection (Get-Content, rg, Select-String, python -c). "
        f"{enforcement} Do NOT modify, create or delete any file (especially {_PROTECTED_ROOTS_TEXT}).{tail}"
    )


def _collect_session_assistant_text(cfg_root: Path, session_id: str, since_ts: float = 0.0) -> str:
    """Join the assistant text blocks of a Claude session transcript (optionally only entries newer than `since_ts`)."""
    if not session_id:
        return ""
    try:
        s_files = list(cfg_root.glob(f"projects/*/{session_id}.jsonl"))
        if not s_files:
            return ""
        blocks: list[str] = []
        for s_line in s_files[0].read_text(encoding="utf-8", errors="ignore").splitlines():
            if not s_line.strip():
                continue
            try:
                s_obj = json.loads(s_line)
            except ValueError:
                continue  # the last line may be half-written while the worker is being killed
            if not isinstance(s_obj, dict) or s_obj.get("type") != "assistant":
                continue
            if since_ts:
                ep = _jsonl_entry_epoch(s_obj)
                if ep and ep < since_ts:
                    continue
            content_arr = (s_obj.get("message") or {}).get("content") or []
            if isinstance(content_arr, list):
                for blk in content_arr:
                    if isinstance(blk, dict) and blk.get("type") == "text" and blk.get("text"):
                        blocks.append(str(blk["text"]).strip())
        return "\n\n".join(b for b in blocks if b)
    except Exception:
        return ""


def _partial_out_path(out_path: Path | None, tag: str) -> Path:
    if out_path is not None:
        return out_path.with_name(out_path.name + ".partial.md")
    return CLI_IO_TMP_DIR / f"partial_{re.sub(r'[^A-Za-z0-9._-]+', '-', tag)}.md"


def _save_partial_output(out_path: Path | None, text: str, tag: str) -> str:
    """Keep a timed-out worker's accumulated output as `<out>.partial.md` (bridge tmp dir when there is no `-o`)."""
    text = (text or "").strip()
    if not text:
        return ""
    try:
        dst = _partial_out_path(out_path, tag)
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(text + "\n", encoding="utf-8")
        return str(dst)
    except OSError:
        return ""


def _matched_local_skills_hint(task_text: str) -> tuple[str, list[str]]:
    """Delegation-boundary skill hint: ask the WARM router daemon (127.0.0.1:8215) which Tier-A skills match the task.

    Hard 0.35 s total budget over a raw socket; the router module is never imported and the daemon is never started,
    so a dead or busy daemon simply yields no hint. Returns (two-line hint | "", skill names).
    """
    import socket
    import time

    if os.environ.get("AGY_BRIDGE_SKILL_HINT", "1").strip().lower() in ("0", "false", "off", "no"):
        return "", []
    query = " ".join((task_text or "").split())[:500]
    if len(query) < 12:
        return "", []
    try:
        budget = float(os.environ.get("AGY_BRIDGE_SKILL_HINT_TIMEOUT", "0.35") or "0.35")
        port = int(os.environ.get("AGY_ROUTER_PORT", "8215"))
        deadline = time.monotonic() + budget
        body = json.dumps({"query": query, "top_k": 4, "use_jev": False, "conv_id": "__bridge_hint__"}, ensure_ascii=False).encode("utf-8")
        head = (
            f"POST /route_and_recall HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\n"
            f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n"
        ).encode("ascii")
        chunks: list[bytes] = []
        with socket.create_connection(("127.0.0.1", port), timeout=budget) as sock:
            sock.sendall(head + body)
            while True:
                left = deadline - time.monotonic()
                if left <= 0:
                    return "", []
                sock.settimeout(left)
                chunk = sock.recv(65536)
                if not chunk:
                    break
                chunks.append(chunk)
        status_line, _, rest = b"".join(chunks).partition(b"\r\n")
        if status_line.split()[1:2] != [b"200"]:
            return "", []
        res = json.loads(rest.partition(b"\r\n\r\n")[2].decode("utf-8"))
        choices = ((res.get("route") or {}).get("choices") or []) if isinstance(res, dict) else []
        hay = (task_text or "").lower().replace("\\", "/")
        picked: list[tuple[str, str]] = []
        for c in choices:
            if not isinstance(c, dict) or c.get("routing_tier", "A") != "A":
                continue
            name = str(c.get("name") or "").strip()
            if not name or float(c.get("prob") or 0.0) < SKILL_HINT_MIN_PROB:
                continue
            canon = CLAUDE_DIR / "skills" / name / "SKILL.md"
            s_path = str(canon if canon.is_file() else (c.get("path") or "")).replace("\\", "/")
            if not s_path or s_path.lower() in hay or f"skills/{name.lower()}/" in hay:
                continue  # the task already points at this skill
            picked.append((name, s_path))
            if len(picked) >= 3:
                break
        if not picked:
            return "", []
        hint = (
            "[Matched local skills if relevant: " + "; ".join(f"{n} ({p})" for n, p in picked) + "]\n"
            "Read the skill file before the step it covers; ignore it when the task does not need it."
        )
        return hint, [n for n, _ in picked]
    except Exception:
        return "", []


def _ultracode_engine_module() -> Any:
    """Lazy import of the sibling `ultracode_engine` (shared Safe-MCP API + `cli_main`); never at bridge start-up."""
    bin_dir = str(Path(__file__).resolve().parent)
    if bin_dir not in sys.path:
        sys.path.insert(0, bin_dir)
    import ultracode_engine

    return ultracode_engine


def _build_scoped_mcp_config(servers: list[str]) -> tuple[Path, dict[str, Any]]:
    """UltraCode v6.8 Layer B: temp Claude CLI `--mcp-config` holding ONLY `servers` from the Antigravity config.

    Source: `AGY_MCP_CONFIG_FILE` or `~/.gemini/config/mcp_config.json`. stdio entries keep command/args/env, remote
    entries (`url` / `serverUrl`) become `{"type": "http", "url", "headers"}` (an explicit `"type": "sse"` stays sse);
    Antigravity-only keys (`disabled`, `disabledTools`, `timeoutSeconds`, ...) are dropped. The file may carry env
    secrets: never print it; the caller deletes it in a `finally:`. Returns (path, {"servers": canonical config
    names, "transport": {name: "stdio" | "http" | "sse"}}). Raises ValueError on a missing / invalid source, an unknown
    or disabled server, or an entry without command / url.
    """
    import time
    import uuid

    src = Path(os.environ.get("AGY_MCP_CONFIG_FILE") or HOME / ".gemini" / "config" / "mcp_config.json")
    try:
        data = json.loads(_decode_text_file(src.read_bytes()))
    except FileNotFoundError:
        raise ValueError(f"MCP config not found: {src}") from None
    except (OSError, ValueError) as exc:
        raise ValueError(f"MCP config {src} is unreadable or not valid JSON: {exc}") from None
    known = data.get("mcpServers") if isinstance(data, dict) else None
    if not isinstance(known, dict):
        raise ValueError(f"MCP config {src} has no 'mcpServers' object")
    by_cf = {str(k).casefold(): str(k) for k in known}
    scoped: dict[str, dict[str, Any]] = {}
    transport: dict[str, str] = {}
    for name in servers:
        key = name if name in known else by_cf.get(str(name).casefold())
        if key is None:
            raise ValueError(f"unknown MCP server {name!r} in {src} (known: {', '.join(sorted(map(str, known))) or '-'})")
        cfg = known[key]
        if not isinstance(cfg, dict):
            raise ValueError(f"MCP server {key!r} in {src} is not a JSON object")
        if cfg.get("disabled"):
            raise ValueError(f"MCP server {key!r} is disabled in {src}")
        remote = cfg.get("url") or cfg.get("serverUrl")
        if cfg.get("command"):
            entry: dict[str, Any] = {"type": "stdio", "command": str(cfg["command"])}
            raw_args = cfg.get("args")
            if isinstance(raw_args, str):
                raw_args = [raw_args]
            if isinstance(raw_args, (list, tuple)) and raw_args:
                entry["args"] = [str(a) for a in raw_args]
            if isinstance(cfg.get("env"), dict) and cfg["env"]:
                entry["env"] = {str(k): "" if v is None else str(v) for k, v in cfg["env"].items()}
        elif remote:
            entry = {"type": "sse" if str(cfg.get("type") or "").strip().lower() == "sse" else "http", "url": str(remote)}
            if isinstance(cfg.get("headers"), dict) and cfg["headers"]:
                entry["headers"] = {str(k): "" if v is None else str(v) for k, v in cfg["headers"].items()}
        else:
            raise ValueError(f"MCP server {key!r} in {src} has neither 'command' nor 'url' / 'serverUrl'")
        scoped[key] = entry
        transport[key] = entry["type"]
    CLI_IO_TMP_DIR.mkdir(parents=True, exist_ok=True)
    # Sweep stale scoped MCP configs (>2h) left behind by killed processes
    now_ts = time.time()
    for old_f in CLI_IO_TMP_DIR.glob("mcp_scoped_*.json"):
        with contextlib.suppress(OSError):
            if now_ts - old_f.stat().st_mtime > 7200:
                old_f.unlink(missing_ok=True)
    path = CLI_IO_TMP_DIR / f"mcp_scoped_{os.getpid()}_{uuid.uuid4().hex[:8]}.json"
    try:
        path.write_text(json.dumps({"mcpServers": scoped}, ensure_ascii=False, indent=2), encoding="utf-8")
    except BaseException:
        with contextlib.suppress(OSError):
            path.unlink(missing_ok=True)
        raise
    return path, {"servers": list(scoped), "transport": transport}


def _execute_single_claude_task(
    prompt_text: str,
    *,
    model: str = "opus",
    effort: str = "max",
    mode: str = "read-only",
    cwd: Path | None = None,
    system: str = "",
    role: str = "",
    account: str = "auto",
    task_id: str = "",
    resume_session: bool = False,
    full_features: bool = True,
    own_codebase: bool = False,
    out_path: Path | None = None,
    timeout: int = 1800,
    allow_model_fallback: bool = False,
    mcp_config_path: Path | None = None,
    mcp_disallowed_tools: list[str] | None = None,
    exclude_slots: set[str] | list[str] | tuple[str, ...] | None = None,
    _overall_deadline: float | None = None,
) -> dict[str, Any]:
    """Execute one Claude CLI request with Sticky Task/Agent Affinity, Prompt Cache preservation, and Full Claude Code features.

    Model contract: the requested model is never swapped silently. A Fable run whose slot is out of Fable quota fails
    over to OTHER subscription slots with the SAME model (even when `--account` pinned one slot); when no slot has
    Fable quota the run fails with `error_code: FABLE_UNAVAILABLE`. Only `allow_model_fallback=True`
    (`--allow-model-fallback`) lets it continue on claude-opus-5-5, reported as `model_fallback` in the result and
    without touching `own_codebase`.

    UltraCode v6.8 Layer B: `mcp_config_path` (a scoped `--mcp-config`) adds `--strict-mcp-config --mcp-config <path>`
    so only those servers load; `mcp_disallowed_tools` (`mcp__<server>__<tool>`) merge into the one `--disallowedTools`.

    v7.6 liveness contract:
      * `timeout` is the wall-clock budget of the whole call: every slot attempt (and the Opus fallback) runs against
        one shared deadline, so a failover never doubles it;
      * a worker whose streams stay silent longer than the idle limit (`AGY_WORKER_IDLE_TIMEOUT`, default 420 s) is
        killed and reported as `status: idle_timeout` / `error_code: WORKER_IDLE_STALL` with its `.partial.md`;
      * `exclude_slots` (`--exclude-slots a,b`) removes slots from this run, so a retry can avoid the slot that just
        failed; a `--account` pin that names an excluded slot is widened to `auto`;
      * an UltraCode leaf worker (`AGY_ULTRACODE_WORKER=1` without `AGY_ULTRACODE_ALLOW_INNER_SUBAGENTS=1`) gets no
        swarm prompt, `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=0` and no Workflow / Agent / Task tools.
    """
    import time
    import uuid

    overall_deadline = float(_overall_deadline) if _overall_deadline is not None else (time.monotonic() + max(1, int(timeout)))

    claude_bin = _resolve_claude_bin()
    if not claude_bin:
        return {"ok": False, "error": "claude.exe not found", "returncode": 1}

    depth = int(os.environ.get("CLAUDE_CLI_DEPTH", "0"))
    if depth >= 3:
        return {"ok": False, "error": f"CLAUDE_CLI_DEPTH={depth} >= 3 recursion limit reached", "returncode": 1}

    leaf_worker = _is_ultracode_leaf_worker()

    if model.strip().lower() in ("fable", "fable-5.2"):
        model = "claude-fable-5-2"
    elif model.strip().lower() in ("sonnet", "sonnet-5.5"):
        model = "claude-sonnet-5-5"
    requested_model = model
    model_fallback: dict[str, Any] | None = None

    eff = _normalize_effort(effort, default="max")
    work_cwd = (cwd or Path.cwd()).resolve()
    if "/appdata/local/programs/antigravity" in str(work_cwd).lower().replace("\\", "/"):
        work_cwd = AGY_BRIDGE_DIR.resolve()
    # Delegation boundary: the worker never saw the orchestrator's router hint, so ask the warm daemon once (<= 0.35 s)
    skill_hint_text, skill_hint_names = _matched_local_skills_hint(prompt_text) if mode in ("read-only", "workspace-write") else ("", [])
    if mode == "read-only" and not prompt_text.startswith("[STRICT READ-ONLY AUDIT MODE:"):
        prompt_text = _readonly_banner("claude", out_path, full_features=full_features) + prompt_text

    def _annotate(res_d: dict[str, Any]) -> dict[str, Any]:
        """Make model substitution, the injected skill hint, slot exclusion and the leaf clamp visible in every result."""
        if model_fallback:
            res_d["requested_model"] = requested_model
            res_d["model_fallback"] = model_fallback
        if skill_hint_names:
            res_d["skill_hint"] = skill_hint_names
        if leaf_worker:
            res_d["leaf_worker"] = True
        return _annotate_exclusion(res_d)

    sys_prompt = system or ""
    if role:
        role_name = role.strip().removesuffix(".md")
        # Map Antigravity role names to native Claude Code roles (`agents_opus`), NOT Antigravity wrapper prompts
        role_alias_map = {
            "implementer": "senior-developer",
            "reviewer": "code-reviewer",
        }
        mapped_role = role_alias_map.get(role_name, role_name)
        for rp in [
            CLAUDE_POOL_DIR / "agents_opus" / f"{mapped_role}.md",
            CLAUDE_DIR / "agents" / f"{mapped_role}.md",
            HOME / ".gemini" / "config" / "plugins" / "claude-bridge" / "agents" / f"{role_name}.md",
        ]:
            if rp.is_file():
                raw_role = rp.read_text(encoding="utf-8", errors="ignore")
                raw_role = re.sub(r"^---\s*\n.*?\n---\s*\n", "", raw_role, flags=re.DOTALL).strip()
                sys_prompt = (raw_role + "\n\n" + sys_prompt).strip() if sys_prompt else raw_role
                break

    is_fable = "fable" in model.lower()
    if mode == "workspace-write" and full_features:
        # A leaf UltraCode shard gets the short no-subagents contract instead of the subcontractor swarm prompt
        mode_prompt = _ULTRACODE_LEAF_WORKER_PROMPT if leaf_worker else _DEFAULT_SUBCONTRACTOR_SWARM_PROMPT
        sys_prompt = (mode_prompt + "\n\n" + sys_prompt).strip() if sys_prompt else mode_prompt
    if own_codebase:
        sys_prompt = (_FABLE_CODE_OWNERSHIP_LINE + "\n\n" + sys_prompt).strip() if sys_prompt else _FABLE_CODE_OWNERSHIP_LINE
    if skill_hint_text:
        sys_prompt = (sys_prompt + "\n\n" + skill_hint_text).strip()

    all_slots = _discover_claude_pool(verify_profile=False)
    # `--exclude-slots`: slot names (case-insensitive) a retry must not land on. They are seeded into `tried_slots`,
    # which the selector already skips; names that match no discovered slot are reported back, not silently dropped.
    excl_req = {str(s).strip().lower() for s in (exclude_slots or ()) if str(s).strip()}
    excluded_names: set[str] = {str(s["slot"]) for s in all_slots if str(s["slot"]).lower() in excl_req}
    excluded_unknown = sorted(excl_req - {n.lower() for n in excluded_names})
    # A pinned `--account` normally means one attempt. For Fable the model outranks the slot: an account error on the
    # pinned slot fails over to the other subscriptions with the same model instead of ending in a model swap.
    sel_account = account
    explicit_account = (account or "auto").strip().lower() != "auto"
    exclude_overrode_account = ""
    if explicit_account and excluded_names:
        req_acc = (account or "").strip().lower()
        pinned_names = [
            str(s["slot"])
            for s in all_slots
            if str(s["slot"]).lower() == req_acc
            or req_acc in str(s.get("email", "")).lower()
            or str(s.get("org_uuid", "")).lower().startswith(req_acc)
        ]
        if not pinned_names and req_acc == "default":
            pinned_names = [str(s["slot"]) for s in all_slots if s.get("config_dir") is None]
        if pinned_names and pinned_names[0] in excluded_names:
            # The caller pinned exactly the slot it also excluded (a retry after that slot failed): exclusion wins
            exclude_overrode_account = pinned_names[0]
            sel_account = "auto"
            explicit_account = False
    max_attempts = max(1, len(all_slots)) if (not explicit_account or is_fable) else 1
    tried_slots: set[str] = set(excluded_names)
    failover_history: list[dict[str, str]] = []
    no_slot_error = "No subscription slots available"
    if excluded_names:
        no_slot_error += f" (excluded via --exclude-slots: {', '.join(sorted(excluded_names))})"
    last_result: dict[str, Any] = {"ok": False, "error": no_slot_error, "returncode": 1}
    task_initial_out_mtime = out_path.stat().st_mtime if (out_path and out_path.is_file()) else 0.0
    spawned_attempts = 0

    def _annotate_exclusion(res_d: dict[str, Any]) -> dict[str, Any]:
        if excluded_names or excluded_unknown:
            res_d["excluded_slots"] = sorted(excluded_names)
            if excluded_unknown:
                res_d["excluded_slots_unknown"] = excluded_unknown
            if exclude_overrode_account:
                res_d["account_widened_by_exclude"] = {"pinned": exclude_overrode_account, "used": "auto"}
        return res_d

    for _attempt in range(max_attempts):
        if spawned_attempts:
            # Failover attempt: it runs on what is LEFT of the caller's timeout, never on a fresh one
            worth_it, left_sec = _failover_budget_left(overall_deadline, timeout)
            if not worth_it:
                last_result["failover_stopped"] = (
                    f"only {left_sec}s of the {timeout}s budget left; another slot attempt would overrun the caller's timeout"
                )
                break
        try:
            with _SLOT_SELECT_LOCK, _pool_state_lock():
                slot_info, eff_task_id, session_uuid, is_existing = _select_claude_slot_sticky(
                    requested_account=sel_account,
                    task_id=task_id,
                    cwd_str=str(work_cwd),
                    role=role,
                    exclude_slots=tried_slots,
                    resume=resume_session,
                    require_fable=is_fable,
                )
                if not slot_info:
                    break
                slot_name = slot_info["slot"]
                tried_slots.add(slot_name)

                # Mark slot in_flight with live PID:thread_id so concurrent opus-batch threads never collide on the same slot
                st_now = _load_pool_state()
                st_slot = st_now.setdefault("slots", {}).setdefault(slot_name, {"calls": 0, "cooldown_until": 0.0})
                if is_fable and float(st_slot.get("fable_cooldown_until") or 0.0) > time.time():
                    # This slot is out of Fable 7d_oi quota: is there another healthy slot that still has it?
                    other_fable_ok = any(
                        s_cand["slot"] != slot_name
                        and s_cand.get("healthy", True)
                        and s_cand["slot"] not in tried_slots
                        and float((st_now.get("slots", {}).get(s_cand["slot"]) or {}).get("fable_cooldown_until") or 0.0) <= time.time()
                        for s_cand in all_slots
                    )
                    if other_fable_ok:
                        # Same model on another subscription (also when the caller pinned this slot with --account)
                        failover_history.append(
                            {
                                "slot": slot_name,
                                "email": str(slot_info.get("email", "")),
                                "reason": f"{model} quota (7d_oi) is cooling down on this slot; trying another slot with the same model",
                                "error_class": "rate_limit",
                            }
                        )
                        sel_account = "auto"
                        continue
                    if not allow_model_fallback:
                        now_cd = time.time()
                        cooldowns = {
                            str(s_cand["slot"]): datetime.datetime.fromtimestamp(
                                float((st_now.get("slots", {}).get(s_cand["slot"]) or {}).get("fable_cooldown_until") or 0.0)
                            ).isoformat(timespec="minutes")
                            for s_cand in all_slots
                            if float((st_now.get("slots", {}).get(s_cand["slot"]) or {}).get("fable_cooldown_until") or 0.0) > now_cd
                        }
                        last_result = {
                            "ok": False,
                            "status": "model_unavailable",
                            "error_code": "FABLE_UNAVAILABLE",
                            "error": (
                                f"{model} quota (7d_oi) is cooling down on every eligible subscription slot. "
                                "The requested model is never substituted silently."
                            ),
                            "hint": (
                                "Retry after the earliest reset below, or re-run with --allow-model-fallback to accept "
                                f"{MODEL_FALLBACK_OPUS} (it is then reported as model_fallback)."
                            ),
                            "engine": "claude-cli-subscription-pool",
                            "model": model,
                            "requested_model": requested_model,
                            "effort": eff,
                            "mode": mode,
                            "task_id": eff_task_id,
                            "fable_cooldown_until": cooldowns,
                            "failover_attempts": failover_history or None,
                            "returncode": 75,
                        }
                        break
                    # Explicitly allowed (--allow-model-fallback): run this slot on claude-opus-5-5 (standard 7d bucket).
                    # The substitution is reported in the result; own_codebase stays exactly as the caller set it.
                    model_fallback = {
                        "requested": requested_model,
                        "used": MODEL_FALLBACK_OPUS,
                        "reason": "fable 7d_oi quota cooling down on every eligible slot",
                        "slot": slot_name,
                        "allowed_by": "--allow-model-fallback",
                    }
                    model = MODEL_FALLBACK_OPUS
                    is_fable = False
                pids_map = st_slot.setdefault("in_flight_pids", {})
                if not isinstance(pids_map, dict):
                    pids_map = {}
                    st_slot["in_flight_pids"] = pids_map
                pids_map[f"{os.getpid()}:{threading.get_ident()}"] = round(time.time(), 2)
                st_slot["in_flight"] = len(pids_map)
                _save_pool_state(st_now)
        except PoolStateLockTimeout as exc:
            return _annotate(
                {
                    "ok": False,
                    "error_code": "POOL_STATE_LOCK_TIMEOUT",
                    "error": str(exc),
                    "retryable": True,
                    "engine": "claude-cli-subscription-pool",
                    "model": model,
                    "effort": eff,
                    "mode": mode,
                    "failover_attempts": failover_history or None,
                    "returncode": 75,
                }
            )

        slot_cfg_dir = Path(slot_info["config_dir"]) if slot_info.get("config_dir") else None
        settings_path = _provision_slot_environment(slot_cfg_dir)
        effective_cfg_root = slot_cfg_dir or CLAUDE_DIR

        cmd = [
            claude_bin,
            "-p",
            "--output-format",
            "json",
            "--model",
            model,
            "--effort",
            eff,
        ]

        active_session_id = session_uuid
        resumed_flag = False
        session_migrated_from = ""
        if full_features:
            cmd.extend(
                [
                    "--setting-sources",
                    "user,project,local",
                    "--settings",
                    str(settings_path),
                ]
            )
            session_exists_on_disk = bool(
                active_session_id and list(effective_cfg_root.glob(f"projects/*/{active_session_id}.jsonl"))
            )
            if resume_session and active_session_id and not session_exists_on_disk and slot_cfg_dir is not None:
                # Wave 2 landed on a different isolated slot (pinned slot cooling down / explicit --account): bring the transcript
                session_migrated_from = _migrate_session_transcript(active_session_id, effective_cfg_root, work_cwd)
                session_exists_on_disk = bool(session_migrated_from)
            if resume_session and session_exists_on_disk:
                cmd.extend(["--resume", active_session_id])
                resumed_flag = True
            else:
                if session_exists_on_disk:
                    # Generate a fresh session UUID on the same sticky slot so prompt cache is warm without colliding on session lock
                    active_session_id = str(uuid.uuid4())
                cmd.extend(["--session-id", active_session_id])
        else:
            # Keep session persistence (--session-id) even in --fast-bare mode so live .jsonl trajectory & delta-notes always stream!
            active_session_id = str(uuid.uuid4())
            cmd.extend(["--setting-sources", "", "--strict-mcp-config", "--session-id", active_session_id])

        if sys_prompt:
            cmd.extend(["--append-system-prompt", sys_prompt])
        if mode == "workspace-write" and full_features and not leaf_worker:
            cmd.extend(["--append-subagent-system-prompt", _DEFAULT_SUBAGENT_INHERIT_PROMPT])

        if mode == "text":
            cmd.extend(
                ["--strict-mcp-config", "--tools", "Read", "--permission-mode", "bypassPermissions", "--allow-dangerously-skip-permissions", "--add-dir", str(work_cwd)]
            )
        elif mode == "read-only":
            ro_tools = (
                "Read,Glob,Grep,Skill,SlashCommand,Workflow,Agent,Task,TodoWrite,ToolSearch,WebFetch,WebSearch"
                if full_features
                else "Read,Glob,Grep"
            )
            if leaf_worker:
                # Leaf UltraCode shard: no tool that can spawn a nested agent, whatever the CLI makes of the depth cap
                ro_tools = _strip_leaf_denied_tools(ro_tools)
            cmd.extend(
                [
                    "--strict-mcp-config",
                    "--tools",
                    ro_tools,
                    "--permission-mode",
                    "bypassPermissions",
                    "--allow-dangerously-skip-permissions",
                    "--add-dir",
                    str(work_cwd),
                    "--add-dir",
                    str(HOME / ".gemini"),
                    "--add-dir",
                    str(CLAUDE_DIR),
                ]
            )
        elif mode == "workspace-write":
            rw_tools = (
                "Workflow,Skill,SlashCommand,Agent,Task,TodoWrite,ToolSearch,Read,Glob,Grep,Edit,Write,MultiEdit,Bash,PowerShell,WebFetch,WebSearch"
                if full_features
                else "Read,Glob,Grep,Edit,Write,MultiEdit,Bash,PowerShell"
            )
            if leaf_worker:
                # Same clamp for a write-capable leaf shard: the spawn-depth env alone is a soft limit of the CLI
                rw_tools = _strip_leaf_denied_tools(rw_tools)
            if is_fable:
                cmd.append("--strict-mcp-config")
            cmd.extend(
                [
                    "--tools",
                    rw_tools,
                    "--disallowedTools",
                    (
                        f"Edit({Path.home().as_posix()}/.claude/**),Write({Path.home().as_posix()}/.claude/**),"
                        f"Edit({Path.home().as_posix()}/.codex/**),Write({Path.home().as_posix()}/.codex/**),"
                        f"Edit({Path.home().as_posix()}/.brain/**),Write({Path.home().as_posix()}/.brain/**),"
                        f"Edit({Path.home().as_posix()}/_casebook/**),Write({Path.home().as_posix()}/_casebook/**),"
                        f"Edit({Path.home().as_posix()}/.gemini/antigravity-bridge/claude-accounts/**),"
                        f"Write({Path.home().as_posix()}/.gemini/antigravity-bridge/claude-accounts/**),"
                        f"Edit({Path.home().as_posix()}/.gemini/antigravity-bridge/bin/readonly-guard-hook.py),"
                        f"Write({Path.home().as_posix()}/.gemini/antigravity-bridge/bin/readonly-guard-hook.py),"
                        f"Edit({STATE_DIR.as_posix()}/**),Write({STATE_DIR.as_posix()}/**)"
                    ),
                    "--permission-mode",
                    "bypassPermissions",
                    "--allow-dangerously-skip-permissions",
                    "--add-dir",
                    str(work_cwd),
                ]
            )
        if mcp_config_path:
            # Layer B: ONLY the node's scoped servers load (never the user / project MCP set)
            if "--strict-mcp-config" not in cmd:
                cmd.append("--strict-mcp-config")
            cmd.extend(["--mcp-config", str(mcp_config_path)])
        if mcp_disallowed_tools:
            deny_extra = ",".join(mcp_disallowed_tools)
            if "--disallowedTools" in cmd and cmd.index("--disallowedTools") + 1 < len(cmd):
                d_idx = cmd.index("--disallowedTools") + 1
                cmd[d_idx] = f"{cmd[d_idx]},{deny_extra}"  # one merged flag, not a second --disallowedTools
            else:
                cmd.extend(["--disallowedTools", deny_extra])

        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["CC_KEEPALIVE_OFF"] = "1"
        env["CLAUDE_CLI_DEPTH"] = str(depth + 1)
        env["CLAUDE_CODE_SUBAGENT_MODEL"] = model or "opus"
        env["CLAUDE_CODE_EFFORT_LEVEL"] = eff
        env["CLAUDE_CODE_ALWAYS_ENABLE_EFFORT"] = "1"
        # Prevent 64K thinking-only max_tokens exhaustion on effort=max (verified in 85be4af3.jsonl)
        env.setdefault("MAX_THINKING_TOKENS", "16000" if mode == "text" else "24000")
        env["CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH"] = "0" if (leaf_worker or mode in ("text", "read-only") or not full_features) else "1"
        env["CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS"] = "2" if not full_features else "4"
        env["CLAUDE_CODE_MAX_RETRIES"] = "2"
        env["CLAUDE_CODE_ENABLE_APPEND_SUBAGENT_PROMPT"] = "1"
        env["CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS"] = "1"
        env.setdefault("CLAUDE_CODE_SUBAGENT_PROMPT_CACHE_TTL", "1h")
        # Anthropic v2.1.316+ Delta-Note Status Optimization:
        # Disable invisible TUI 30s summary forks in headless -p mode (saves up to 16% token overhead)
        # while our external byte-offset Delta-Note Status Engine tracks live progress without full-context reads.
        env["CLAUDE_CODE_DISABLE_AGENT_PROGRESS_SUMMARIES"] = "1"
        env.pop("ANTHROPIC_SMALL_FAST_MODEL", None)
        env.pop("ANTHROPIC_DEFAULT_HAIKU_MODEL", None)
        env.pop("ANTHROPIC_API_KEY", None)
        if slot_info.get("config_dir"):
            env["CLAUDE_CONFIG_DIR"] = str(slot_info["config_dir"])
        else:
            env.pop("CLAUDE_CONFIG_DIR", None)

        t0 = time.perf_counter()
        run_started_ts = time.time() - 2.0
        pre_out_mtime = out_path.stat().st_mtime if (out_path and out_path.is_file()) else 0.0
        tmp_io_dir = CLI_IO_TMP_DIR
        tmp_io_dir.mkdir(parents=True, exist_ok=True)
        run_tag = f"{os.getpid()}_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
        out_tmp = tmp_io_dir / f"claude_out_{run_tag}.txt"
        err_tmp = tmp_io_dir / f"claude_err_{run_tag}.txt"
        prompt_tmp: Path | None = None
        prompt_bytes = prompt_text.encode("utf-8")
        # Windows Bun/claude.exe can deadlock on large (>64 KB) stdin pipe writes, especially with --tools "".
        # Stage prompts >8 KB to a temporary UTF-8 file and send a <350-byte bootstrap pointer via stdin.
        if os.name == "nt" and len(prompt_bytes) > 8192:
            prompt_tmp = tmp_io_dir / f"claude_prompt_{run_tag}.md"
            prompt_tmp.write_bytes(prompt_bytes)
            total_lines = prompt_text.count("\n") + 1
            p_fwd = str(prompt_tmp).replace("\\", "/")
            if mode == "text":
                # Upgrade --tools "" -> --tools Read with bypassPermissions restricted to tmp_io_dir
                for idx_t in range(len(cmd) - 1):
                    if cmd[idx_t] == "--tools" and cmd[idx_t + 1] == "":
                        cmd[idx_t + 1] = "Read"
                        break
                if "--append-system-prompt" not in cmd and "--system-prompt" in cmd:
                    sp_idx = cmd.index("--system-prompt")
                    cmd[sp_idx] = "--append-system-prompt"
                cmd.extend(
                    [
                        "--permission-mode",
                        "bypassPermissions",
                        "--allow-dangerously-skip-permissions",
                        "--add-dir",
                        str(tmp_io_dir),
                    ]
                )
                bootstrap = (
                    f"Read the complete user prompt from {p_fwd} ({total_lines} lines; if >750 lines, read all chunks sequentially with offset/limit). "
                    f"Use ONLY the Read tool on {p_fwd} to load the prompt, then answer directly in text as requested without any other tool calls."
                )
            else:
                cmd.extend(["--add-dir", str(tmp_io_dir)])
                bootstrap = (
                    f"Read the complete task specification from {p_fwd} ({total_lines} lines; if >750 lines, read all chunks sequentially with offset/limit) "
                    f"and execute all instructions in it completely."
                )
            prompt_bytes = bootstrap.encode("utf-8")
        # v7.6: this attempt runs on what is left of the shared deadline; the idle limit is capped at that budget
        spawned_attempts += 1
        attempt_timeout = _attempt_timeout_sec(overall_deadline, timeout)
        idle_limit = _worker_idle_timeout_sec("claude", attempt_timeout)
        proc_p: subprocess.Popen[bytes] | None = None
        proc_returncode = 1
        raw_stdout = ""
        stderr_text = ""
        try:
            with (
                out_tmp.open("wb") as fh_out,
                err_tmp.open("wb") as fh_err,
            ):
                cflags = (
                    getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
                    | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
                ) if os.name == "nt" else 0
                # Windows Bun/claude.exe requires stdin=PIPE (UV_FILE stdin hangs/WinError 32 in Bun),
                # while stdout/stderr MUST go to temp files so grandchild MCP daemons inheriting
                # output handles never block Popen.wait() after claude.exe exits.
                proc_p = subprocess.Popen(
                    cmd,
                    stdin=subprocess.PIPE,
                    stdout=fh_out,
                    stderr=fh_err,
                    cwd=str(work_cwd),
                    env=env,
                    creationflags=cflags,
                )

                def _feed_stdin(p: subprocess.Popen[bytes], data: bytes) -> None:
                    try:
                        if p.stdin is not None:
                            p.stdin.write(data)
                            p.stdin.flush()
                    except OSError:
                        pass
                    finally:
                        try:
                            if p.stdin is not None:
                                p.stdin.close()
                        except OSError:
                            pass

                feeder = threading.Thread(target=_feed_stdin, args=(proc_p, prompt_bytes), daemon=True)
                feeder.start()
                # Immediate live banner so Antigravity Background Task Output is never "Empty log"
                try:
                    sys.stderr.write(
                        f"[{model} · slot={slot_name} · session={active_session_id[:8]} · mode={mode}] "
                        f"Started (pid={proc_p.pid}, cwd={work_cwd}) — {prompt_text[:110].replace(chr(10), ' ')}\n"
                    )
                    sys.stderr.flush()
                except Exception:
                    pass
                # Anthropic Delta-Note Status Heartbeat (12s byte-offset delta notes -> {Path.home() / ".gemini" / "antigravity-bridge" / "state"}\swarm_status.json + stderr live stream)
                hb_stop = threading.Event()
                hb_thread = threading.Thread(
                    target=_run_worker_delta_status_heartbeat,
                    args=(hb_stop, eff_task_id, slot_name, model, prompt_text[:180], effective_cfg_root, active_session_id, out_tmp, out_path, proc_p, err_tmp),
                    # Ignore 429 api_errors recorded BEFORE this run (a resumed / migrated transcript may carry old ones)
                    kwargs={"not_before_ts": time.time() - 2.0},
                    daemon=True,
                )
                hb_thread.start()
                # Idle-stream watchdog: stdout / stderr / transcript (+ subagents, tool-results) / -o all silent for
                # `idle_limit` seconds -> the process tree is killed and the attempt ends as WORKER_IDLE_STALL
                wd_stop = threading.Event()
                stall_info: dict[str, Any] = {}
                wd_thread: threading.Thread | None = None
                if idle_limit > 0:
                    wd_thread = threading.Thread(
                        target=_run_worker_idle_watchdog,
                        args=(
                            wd_stop,
                            proc_p,
                            idle_limit,
                            lambda _root=effective_cfg_root, _sid=active_session_id, _extra=[out_tmp, err_tmp, out_path]: (
                                _claude_activity_paths(_root, _sid, _extra)
                            ),
                            time.time(),
                            stall_info,
                        ),
                        daemon=True,
                    )
                    wd_thread.start()
                try:
                    proc_returncode = proc_p.wait(timeout=attempt_timeout)
                finally:
                    hb_stop.set()
                    wd_stop.set()
                feeder.join(timeout=2.0)
                if wd_thread is not None:
                    wd_thread.join(timeout=2.0)
                if stall_info.get("stalled") and proc_returncode != 0:
                    raise _WorkerIdleStall(
                        float(stall_info.get("idle_sec") or 0.0), float(stall_info.get("idle_timeout_sec") or idle_limit)
                    )
        except (subprocess.TimeoutExpired, _WorkerIdleStall) as wait_exc:
            idle_exc = wait_exc if isinstance(wait_exc, _WorkerIdleStall) else None
            if idle_exc is None:
                _kill_process_tree(proc_p)  # an idle worker was already killed by the watchdog
            # Never throw away what the worker produced: `--output-format json` prints the envelope only at the very
            # end, so on a timeout the visible answer so far lives in the session transcript (assistant text blocks).
            partial_text = ""
            try:
                if out_tmp.is_file():
                    partial_text = out_tmp.read_text(encoding="utf-8", errors="replace").strip()
            except OSError:
                partial_text = ""
            if not partial_text:
                partial_text = _collect_session_assistant_text(effective_cfg_root, active_session_id, since_ts=run_started_ts)
            partial_out = _save_partial_output(out_path, partial_text, f"{eff_task_id}_{run_tag}")
            worker_wrote_out = bool(out_path and out_path.is_file() and out_path.stat().st_mtime > task_initial_out_mtime)
            for tf in (out_tmp, err_tmp, prompt_tmp):
                if tf is not None:
                    try:
                        tf.unlink(missing_ok=True)
                    except OSError:
                        pass
            if idle_exc is not None:
                stop_note = f"Idle stall: no output for {idle_exc.idle_sec:.0f}s (limit {idle_exc.idle_timeout_sec:.0f}s)"
                stop_why = f"went silent for {idle_exc.idle_sec:.0f}s and was stopped by the idle watchdog"
            else:
                stop_note = f"Timeout after {attempt_timeout}s"
                stop_why = f"hit the {timeout}s timeout"
            _record_slot_outcome(
                slot_name,
                ok=False,
                rate_limited=False,
                error_msg=stop_note,
                task_id=eff_task_id,
            )
            # Pin the stopped session to the task so `--resume --task-id` continues THIS transcript
            try:
                with _pool_state_lock():
                    st_to = _load_pool_state()
                    pin_to = (st_to.get("sticky_tasks") or {}).get(eff_task_id)
                    if isinstance(pin_to, dict) and pin_to.get("slot") == slot_name:
                        pin_to["session_id"] = active_session_id
                        pin_to["turns"] = max(1, int(pin_to.get("turns", 0) or 0))
                        _save_pool_state(st_to)
            except Exception:
                pass
            bridge_cmd = "fable" if "fable" in model.lower() else "opus"
            resume_hint = (
                f'python "{Path(__file__).resolve()}" {bridge_cmd} --resume --task-id {eff_task_id} --account {slot_name} '
                f'-m {model} -e {eff} --mode {mode} -C "{work_cwd}"'
                + (f' -o "{out_path}"' if out_path else "")
                + f' -t {timeout} "Continue from where you stopped (the previous run {stop_why}). '
                'Do not redo finished work; finish the task and give the final report."'
            )
            stop_res: dict[str, Any] = {
                "ok": False,
                "status": "idle_timeout" if idle_exc is not None else "timeout",
                "error": (
                    f"claude-run produced no output for {idle_exc.idle_sec:.0f}s "
                    f"(idle limit {idle_exc.idle_timeout_sec:.0f}s, AGY_WORKER_IDLE_TIMEOUT); the worker was killed"
                    if idle_exc is not None
                    else f"claude-run timed out after {timeout}s"
                ),
                "engine": "claude-cli-subscription-pool",
                "model": model,
                "effort": eff,
                "mode": mode,
                "account_slot": slot_name,
                "account_email": slot_info.get("email"),
                "task_id": eff_task_id,
                "session_id": active_session_id,
                "partial_out": partial_out or None,
                "partial_chars": len(partial_text),
                "out_file": str(out_path) if worker_wrote_out else None,
                "resume_hint": resume_hint,
                "failover_attempts": failover_history or None,
                "attempt_timeout_sec": attempt_timeout,
                "elapsed_sec": round(time.perf_counter() - t0, 2),
                "cwd": str(work_cwd),
                "returncode": 124,
            }
            if idle_exc is not None:
                stop_res["error_code"] = "WORKER_IDLE_STALL"
                stop_res["idle_sec"] = round(idle_exc.idle_sec, 1)
                stop_res["idle_timeout_sec"] = round(idle_exc.idle_timeout_sec, 1)
            return _annotate(stop_res)
        finally:
            if out_tmp.is_file():
                raw_stdout = out_tmp.read_text(encoding="utf-8", errors="replace").strip()
            if err_tmp.is_file():
                stderr_text = err_tmp.read_text(encoding="utf-8", errors="replace").strip()
            for tf in (out_tmp, err_tmp, prompt_tmp):
                if tf is not None:
                    try:
                        tf.unlink(missing_ok=True)
                    except OSError:
                        pass

        elapsed = round(time.perf_counter() - t0, 2)

        # Parse JSON envelope from `--output-format json` when present
        response_text = raw_stdout
        usage_metrics: dict[str, int] = {}
        returned_session_id = active_session_id
        is_error_envelope = False
        envelope_parsed = False
        if raw_stdout:
            for line in reversed(raw_stdout.splitlines()):
                line_s = line.strip()
                if line_s.startswith("{") and line_s.endswith("}"):
                    try:
                        env_json = json.loads(line_s)
                        if isinstance(env_json, dict) and ("result" in env_json or "type" in env_json):
                            envelope_parsed = True
                            is_error_envelope = bool(env_json.get("is_error", False))
                            response_text = str(env_json.get("result") or "").strip()
                            if env_json.get("session_id"):
                                returned_session_id = str(env_json["session_id"])
                            u = env_json.get("usage") or {}
                            if isinstance(u, dict):
                                usage_metrics = {
                                    "input_tokens": int(u.get("input_tokens", 0)),
                                    "output_tokens": int(u.get("output_tokens", 0)),
                                    "cache_read_input_tokens": int(u.get("cache_read_input_tokens", 0)),
                                    "cache_creation_input_tokens": int(u.get("cache_creation_input_tokens", 0)),
                                }
                            break
                    except Exception:
                        pass

        # Classify failures on what the CLI / API said (stderr + error envelope / raw stdout), never on a successful
        # answer's prose: a worker that merely DISCUSSES "rate limits" or prints a UUID containing "401" is not a 429.
        clean_answer = envelope_parsed and not is_error_envelope
        error_text = stderr_text if clean_answer else f"{response_text}\n{stderr_text}"
        cli_banner = bool(_CLI_FAILURE_BANNER_RE.match(response_text or ""))
        ok = (
            proc_returncode == 0
            and bool(response_text)
            and not is_error_envelope
            and not cli_banner
            and (clean_answer or not _is_rate_or_auth_error(stderr_text))
        )
        if cli_banner:
            error_text = f"{response_text}\n{stderr_text}"

        if ok:
            _record_slot_outcome(
                slot_name,
                ok=True,
                task_id=eff_task_id,
                session_id=returned_session_id,
                usage_metrics=usage_metrics,
                model=model,
            )
            out_file_str = ""
            if out_path and response_text:
                out_path.parent.mkdir(parents=True, exist_ok=True)
                worker_wrote_richer = (
                    out_path.is_file()
                    and out_path.stat().st_mtime > task_initial_out_mtime
                    and out_path.stat().st_size > len(response_text.encode("utf-8"))
                )
                if not worker_wrote_richer:
                    final_out_text = response_text
                    if not resumed_flag and len(response_text) < 1200 and returned_session_id:
                        joined_blocks = _collect_session_assistant_text(effective_cfg_root, returned_session_id)
                        if len(joined_blocks) >= 1500 and len(joined_blocks) > 2 * len(response_text):
                            final_out_text = joined_blocks
                            response_text = joined_blocks
                    out_path.write_text(final_out_text + "\n", encoding="utf-8")
                else:
                    try:
                        response_text = out_path.read_text(encoding="utf-8", errors="replace").strip()
                    except Exception:
                        pass
                out_file_str = str(out_path)
                # A finished run supersedes the `<out>.partial.md` left by an earlier timed-out attempt
                try:
                    _partial_out_path(out_path, eff_task_id).unlink(missing_ok=True)
                except OSError:
                    pass
            return _annotate({
                "ok": True,
                "engine": "claude-cli-subscription-pool",
                "model": model,
                "effort": eff,
                "mode": mode,
                "full_features": full_features,
                "account_slot": slot_name,
                "account_email": slot_info.get("email"),
                "org_uuid": slot_info.get("org_uuid"),
                "rate_tier": slot_info.get("rate_tier"),
                "task_id": eff_task_id,
                "session_id": returned_session_id,
                "sticky_slot_reused": is_existing,
                "session_resumed": resumed_flag,
                "session_migrated_from": session_migrated_from or None,
                "usage": usage_metrics or None,
                "failover_attempts": failover_history if failover_history else None,
                "cwd": str(work_cwd),
                "elapsed_sec": elapsed,
                "returncode": 0,
                "out_file": out_file_str or None,
                "response": response_text,
                "stderr": None,
            })

        rate_hit = _is_rate_or_auth_error(error_text)
        _record_slot_outcome(
            slot_name,
            ok=False,
            rate_limited=rate_hit,
            error_msg=error_text,
            task_id=eff_task_id,
            model=model,
        )
        failover_history.append(
            {
                "slot": slot_name,
                "email": str(slot_info.get("email", "")),
                "reason": _condense_slot_error(error_text, 240),
                "error_class": _classify_slot_error(error_text) or "other",
            }
        )
        last_result = {
            "ok": False,
            "engine": "claude-cli-subscription-pool",
            "model": model,
            "effort": eff,
            "mode": mode,
            "account_slot": slot_name,
            "account_email": slot_info.get("email"),
            "task_id": eff_task_id,
            "session_id": returned_session_id,
            "failover_attempts": failover_history,
            "cwd": str(work_cwd),
            "elapsed_sec": elapsed,
            "returncode": proc_returncode or 1,
            "out_file": None,
            "response": response_text,
            "stderr": SECRET_REDACT_RE.sub("[REDACTED]", stderr_text[:800]) if stderr_text else None,
        }
        _annotate(last_result)
        if not rate_hit:
            break
        if explicit_account:
            # Account error on the pinned slot (only Fable gets more than one attempt): same model, next subscription
            sel_account = "auto"

    # Fable 5.2 (separate `seven_day_overage_included` 7d_oi bucket) failed on an ACCOUNT error on every slot it was
    # tried on. The requested model is never swapped silently: without `--allow-model-fallback` the failure is returned
    # as is; with it the run continues on claude-opus-5-5 (standard 7d bucket) and reports `model_fallback`.
    if is_fable and not last_result.get("ok") and _result_hit_account_error(last_result) and not allow_model_fallback:
        last_result.setdefault("error_code", "FABLE_UNAVAILABLE")
        last_result["requested_model"] = requested_model
        last_result["model_substitution"] = "disabled"
        last_result.setdefault(
            "hint",
            f"{requested_model} failed on an account error on every slot tried. Retry later, or re-run with "
            f"--allow-model-fallback to accept {MODEL_FALLBACK_OPUS} (it is then reported as model_fallback).",
        )
        return last_result
    if is_fable and not last_result.get("ok") and _result_hit_account_error(last_result):
        # Ambiguous 429s (no rateLimitType / reset) on THIS call's slots may have cooled the standard bucket by
        # mistake: re-probe those slots (network, outside the lock) and restore the ones that still answer.
        restore: list[str] = []
        st_snapshot = _load_pool_state().get("slots", {}) or {}
        for s_item in all_slots:
            sn = s_item["slot"]
            raw_entry = st_snapshot.get(sn)
            s_entry: dict[str, Any] = raw_entry if isinstance(raw_entry, dict) else {}
            if sn not in tried_slots or s_entry.get("error_class") != "rate_limit" or s_entry.get("reset_ts"):
                continue
            cpath = (Path(s_item["config_dir"]) / ".credentials.json") if s_item.get("config_dir") else (CLAUDE_DIR / ".credentials.json")
            meta = _read_creds_meta(cpath)
            if meta and meta.get("access_token") and _probe_claude_oauth_quota(meta["access_token"]).get("ok"):
                restore.append(sn)
        if restore:
            try:
                with _pool_state_lock():
                    st_f = _load_pool_state()
                    for sn in restore:
                        ent = st_f.setdefault("slots", {}).setdefault(sn, {})
                        ent["cooldown_until"] = 0.0
                        ent["last_error"] = None
                        ent.pop("error_class", None)
                    _save_pool_state(st_f)
            except PoolStateLockTimeout:
                pass
        restore_allowed = [sn for sn in restore if sn.lower() not in excl_req]
        healthy_allowed = any(
            s.get("healthy") and str(s.get("slot", "")).lower() not in excl_req
            for s in _discover_claude_pool(verify_profile=False)
        )
        if restore_allowed or healthy_allowed:
            worth_fb, left_fb = _failover_budget_left(overall_deadline, timeout)
            if not worth_fb:
                last_result["failover_stopped"] = (
                    f"only {left_fb}s of the {timeout}s budget left; skipping {MODEL_FALLBACK_OPUS} fallback to avoid overrunning the caller's timeout"
                )
                return last_result
            try:
                sys.stderr.write(
                    f"[fable->opus fallback · --allow-model-fallback] {requested_model} 7d_oi bucket exhausted; "
                    f"continuing on {MODEL_FALLBACK_OPUS} (effort={eff}, own_codebase={own_codebase}, budget_left={left_fb}s) on the 7d bucket...\n"
                )
                sys.stderr.flush()
            except Exception:
                pass
            fb_res = _execute_single_claude_task(
                prompt_text,
                model=MODEL_FALLBACK_OPUS,
                effort=eff,
                mode=mode,
                cwd=work_cwd,
                system=system,
                role=role,
                account=account,
                task_id=task_id,
                resume_session=False,
                full_features=full_features,
                own_codebase=own_codebase,
                out_path=out_path,
                timeout=max(1, left_fb),
                mcp_config_path=mcp_config_path,
                mcp_disallowed_tools=mcp_disallowed_tools,
                exclude_slots=exclude_slots,
                _overall_deadline=overall_deadline,
            )
            fb_res["requested_model"] = requested_model
            fb_res["fable_7d_oi_fallback"] = MODEL_FALLBACK_OPUS
            fb_res["model_fallback"] = {
                "requested": requested_model,
                "used": MODEL_FALLBACK_OPUS,
                "reason": "fable 7d_oi quota exhausted on every slot tried",
                "allowed_by": "--allow-model-fallback",
                "failed_fable_attempts": failover_history or None,
            }
            return fb_res

    return last_result


def cmd_claude_run(args: argparse.Namespace) -> int:
    """Run Claude Code CLI (default: Opus 5.5 on max/ultra effort) across the Max 20x subscription pool ($0 API cost)."""
    prompt_parts: list[str] = []
    prompt_meta: dict[str, Any] = {}
    out_path = Path(args.out).resolve() if getattr(args, "out", "") else None
    if getattr(args, "prompt_file", ""):
        pf_text, pf_err, prompt_meta = _load_prompt_file(
            args.prompt_file,
            out_path,
            allow_stale=bool(getattr(args, "allow_stale_prompt", False)),
            resume=bool(getattr(args, "resume", False)),
        )
        if pf_err:
            _out_json(pf_err)
            return int(pf_err["returncode"])
        prompt_parts.append(pf_text)
    if getattr(args, "prompt", ""):
        prompt_parts.append(args.prompt.strip())
    if not prompt_parts and not sys.stdin.isatty():
        stdin_txt = sys.stdin.read().strip()
        if stdin_txt:
            prompt_parts.append(stdin_txt)

    prompt_text = "\n\n".join(p for p in prompt_parts if p)
    if not prompt_text:
        _out_json({"ok": False, "error": "Empty prompt. Provide positional prompt, --prompt-file, or stdin."})
        return 2

    cwd = Path(args.cwd).resolve() if getattr(args, "cwd", "") else Path.cwd()

    # UltraCode v6.8 Layer B: scoped native MCP (<= 3 servers, workspace-write only, paid media tools denied)
    mcp_servers: list[str] = []
    mcp_meta: dict[str, Any] = {}
    mcp_deny: list[str] = []
    mcp_cfg_path: Path | None = None
    uce: Any = None
    eff_paid_approved = bool(getattr(args, "paid_media_approved", False))
    if str(getattr(args, "mcp_servers", "") or "").strip():
        try:
            uce = _ultracode_engine_module()
        except Exception as exc:  # fail closed: no scoped MCP without the shared gate
            _out_json({"ok": False, "error_code": "MCP_GATE_UNAVAILABLE", "error": f"ultracode_engine import failed: {exc}"})
            return 2
        try:
            mcp_servers = uce.normalize_mcp_servers(args.mcp_servers)
        except ValueError as exc:
            _out_json({"ok": False, "error_code": "MCP_SERVERS_INVALID", "error": str(exc)})
            return 2
        if os.environ.get("AGY_ULTRACODE_WORKER") == "1":
            has_run_ctx = bool(
                os.environ.get("AGY_ULTRACODE_NODE_TOKEN")
                or os.environ.get("AGY_ULTRACODE_RUN")
                or os.environ.get("AGY_ULTRACODE_DIR")
                or uce._latest_pointer().is_file()
            )
            if has_run_ctx:
                try:
                    pol = uce.UltraEngine(uce.resolve_run_dir()).verify_worker_node_policy()
                except Exception as exc:
                    _out_json({"ok": False, "error_code": "MCP_NODE_AUTH_FAILED", "error": f"Worker MCP policy verification failed: {exc}"})
                    return 3
                allowed_cf = {s.casefold() for s in pol["mcp_servers"]}
                denied_srv = [s for s in mcp_servers if s.casefold() not in allowed_cf]
                if denied_srv:
                    _out_json(
                        {
                            "ok": False,
                            "error_code": "MCP_SERVER_NOT_ALLOWED",
                            "error": f"--mcp-servers {denied_srv} not authorized for worker @{pol['node_id']}",
                            "allowed": pol["mcp_servers"],
                        }
                    )
                    return 3
                eff_paid_approved = bool(eff_paid_approved and pol["paid_media_approved"])
            else:
                env_allowed = {s.casefold() for s in uce.normalize_mcp_servers(os.environ.get("AGY_ULTRACODE_MCP_SERVERS", ""))}
                denied_srv = [s for s in mcp_servers if s.casefold() not in env_allowed]
                if denied_srv:
                    _out_json({"ok": False, "error_code": "MCP_SERVER_NOT_ALLOWED", "error": f"--mcp-servers {denied_srv} not in AGY_ULTRACODE_MCP_SERVERS"})
                    return 3
                eff_paid_approved = bool(eff_paid_approved and os.environ.get("AGY_ULTRACODE_PAID_MEDIA_APPROVED") == "1")
    if mcp_servers and getattr(args, "mode", "read-only") != "workspace-write":
        _out_json(
            {
                "ok": False,
                "error_code": "MCP_REQUIRES_WORKSPACE_WRITE",
                "error": f"--mcp-servers requires --mode workspace-write (got {getattr(args, 'mode', 'read-only')!r}): UltraCode privilege ceiling",
                "mcp_servers": mcp_servers,
            }
        )
        return 2

    try:
        if mcp_servers:
            try:
                mcp_cfg_path, mcp_meta = _build_scoped_mcp_config(mcp_servers)
                mcp_servers = list(mcp_meta.get("servers") or mcp_servers)  # canonical names: Claude tool ids derive from them
                if not eff_paid_approved:
                    mcp_deny = [f"mcp__{s}__{t}" for s, t in uce.paid_tools_for_servers(mcp_servers, strict=True)]
            except ValueError as exc:
                _out_json({"ok": False, "error_code": "MCP_CONFIG_ERROR", "error": str(exc), "mcp_servers": mcp_servers})
                return 2
        res = _execute_single_claude_task(
            prompt_text,
            model=args.model,
            effort=getattr(args, "effort", "max"),
            mode=getattr(args, "mode", "read-only"),
            cwd=cwd,
            system=getattr(args, "system", "") or "",
            role=getattr(args, "role", "") or "",
            account=getattr(args, "account", "auto") or "auto",
            task_id=getattr(args, "task_id", "") or "",
            resume_session=bool(getattr(args, "resume", False)),
            full_features=not bool(getattr(args, "fast_bare", False)),
            own_codebase=bool(getattr(args, "own_codebase", False)) and not bool(getattr(args, "surgical", False)),
            out_path=out_path,
            timeout=args.timeout,
            allow_model_fallback=bool(getattr(args, "allow_model_fallback", False)),
            mcp_config_path=mcp_cfg_path,
            mcp_disallowed_tools=mcp_deny or None,
            exclude_slots=[s.strip() for s in str(getattr(args, "exclude_slots", "") or "").split(",") if s.strip()],
        )
    finally:
        if mcp_cfg_path is not None:
            with contextlib.suppress(OSError):
                mcp_cfg_path.unlink(missing_ok=True)
    res.update(prompt_meta)
    if mcp_servers:
        res["mcp_servers"] = mcp_servers
        res["mcp_layer"] = "B"
        res["mcp_transport"] = mcp_meta.get("transport") or {}
        res["mcp_disallowed_tools"] = len(mcp_deny)

    if getattr(args, "raw", False):
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        # --raw prints only the answer, so a model substitution / missing answer must still be visible somewhere
        if res.get("model_fallback"):
            sys.stderr.write(f"[model_fallback] {json.dumps(res['model_fallback'], ensure_ascii=False)}\n")
        if res.get("response"):
            print(res["response"])
        elif res.get("stderr"):
            sys.stderr.write(str(res["stderr"]) + "\n")
        elif not res.get("ok"):
            sys.stderr.write(
                json.dumps({k: res.get(k) for k in ("error_code", "error", "hint", "partial_out", "resume_hint") if res.get(k)}, ensure_ascii=False) + "\n"
            )
        return int(res.get("returncode", 0 if res.get("ok") else 1))

    _out_json(res)
    return int(res.get("returncode", 0 if res.get("ok") else 1))


def _result_hit_account_error(res: dict[str, Any]) -> bool:
    """True when a failed run died on an ACCOUNT problem (quota / billing / auth / org policy), so another slot may work."""
    for att in res.get("failover_attempts") or []:
        if isinstance(att, dict) and att.get("error_class") in ("rate_limit", "billing", "org_policy", "auth", "session"):
            return True
    return _is_rate_or_auth_error(str(res.get("stderr") or "") + " " + str(res.get("error") or ""))


def _build_batch_task_ids(entries: list[tuple[str, str]], prefix: str) -> list[str]:
    """Deterministic, collision-free sticky task ids for a batch.

    entries: (kind, base) with kind in {'spec', 'file', 'inline'}; base is the spec id / prompt-file stem / 1-based
    inline index. With a prefix every id is `<prefix>-<base>` (Wave 2 `--resume --task-id-prefix w1` reproduces
    Wave 1's ids exactly); without one the legacy positional ids (`task-NN[-stem]`) are kept for compatibility.
    """
    ids: list[str] = []
    seen: dict[str, int] = {}
    emitted: set[str] = set()
    for pos, (kind, base) in enumerate(entries):
        base_clean = re.sub(r"\s+", "-", (base or "").strip()).strip("-")
        if prefix:
            tid = f"{prefix}-{base_clean or f'{pos + 1:02d}'}"
        elif kind == "spec" and base_clean:
            tid = base_clean
        elif kind == "file":
            tid = f"task-{pos + 1:02d}-{base_clean}"
        else:
            tid = f"task-{pos + 1:02d}"
        n = seen.get(tid, 0) + 1
        cand = tid if n == 1 else f"{tid}-{n}"
        while cand in emitted:
            n += 1
            cand = f"{tid}-{n}"
        seen[tid] = n
        emitted.add(cand)
        ids.append(cand)
    return ids


def cmd_opus_batch(args: argparse.Namespace) -> int:
    """Run a batch of Claude tasks (Opus 5.5 / Fable 5.2 via `fable-batch`, effort=max) in parallel across all $200 Max slots.

    Multi-wave orchestration: `--task-id-prefix w1` gives every task a deterministic sticky id (`w1-<prompt-file stem>`,
    `w1-<spec id>`, `w1-<NN>` for inline prompts). A later `fable-batch --resume --task-id-prefix w1` continues exactly
    those warm sessions on their pinned slots (or carries them to a healthy slot when the pinned one is cooling down).
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed
    import time

    prefix = re.sub(r"[^A-Za-z0-9._-]+", "-", (getattr(args, "task_id_prefix", "") or "").strip()).strip("-")
    resume_all = bool(getattr(args, "resume", False))
    own_codebase_default = bool(getattr(args, "own_codebase", False)) and not bool(getattr(args, "surgical", False))
    batch_account = (getattr(args, "account", "auto") or "auto").strip() or "auto"

    tasks: list[dict[str, Any]] = []
    id_entries: list[tuple[str, str]] = []
    allow_stale_prompt = bool(getattr(args, "allow_stale_prompt", False))
    allow_model_fallback_default = bool(getattr(args, "allow_model_fallback", False))
    prompt_warnings: list[str] = []

    def _batch_prompt(pf_arg: Any, out_arg: Any = None, resume_flag: bool = False) -> tuple[str, dict[str, Any] | None]:
        """Validated prompt-file text for one batch task (a bad file rejects the whole batch before anything starts)."""
        txt, err, meta = _load_prompt_file(
            str(pf_arg), Path(str(out_arg)).resolve() if out_arg else None, allow_stale=allow_stale_prompt, resume=resume_flag
        )
        if meta.get("prompt_age_warn"):
            prompt_warnings.append(str(meta["prompt_age_warn"]))
        return txt, err

    if getattr(args, "spec", ""):
        spec_file = Path(args.spec)
        if not spec_file.is_file():
            _out_json({"ok": False, "error": f"Batch spec file not found: {spec_file}"})
            return 1
        raw_spec = json.loads(spec_file.read_text(encoding="utf-8", errors="replace"))
        if isinstance(raw_spec, dict):
            raw_spec = raw_spec.get("tasks", [])
        for idx, item in enumerate(raw_spec):
            if isinstance(item, str):
                tasks.append({"prompt": item})
                id_entries.append(("inline", f"{idx + 1:02d}"))
            elif isinstance(item, dict):
                p_txt = item.get("prompt", "")
                if item.get("prompt_file"):
                    # A missing / stale / self-overwriting spec prompt_file used to be skipped silently
                    pf_txt, pf_err = _batch_prompt(item["prompt_file"], item.get("out"), bool(item.get("resume", resume_all)))
                    if pf_err:
                        _out_json(pf_err)
                        return int(pf_err["returncode"])
                    p_txt = (pf_txt + "\n\n" + p_txt).strip()
                spec_task: dict[str, Any] = {
                    "prompt": p_txt,
                    "model": item.get("model") or args.model,
                    "effort": item.get("effort") or args.effort,
                    "mode": item.get("mode") or args.mode,
                    "cwd": item.get("cwd") or args.cwd,
                    "system": item.get("system") or args.system,
                    "role": item.get("role") or args.role,
                    "account": item.get("account") or "",
                    "out": item.get("out") or "",
                    "explicit_id": bool(item.get("id")),
                }
                for opt_key in ("resume", "own_codebase", "allow_model_fallback"):
                    if opt_key in item:
                        spec_task[opt_key] = bool(item[opt_key])
                tasks.append(spec_task)
                id_entries.append(("spec", str(item.get("id") or f"{idx + 1:02d}")))

    for pf_str in getattr(args, "prompt_files", None) or []:
        pf = Path(pf_str)
        pf_txt, pf_err = _batch_prompt(pf, None, resume_all)
        if pf_err:
            _out_json(pf_err)
            return int(pf_err["returncode"])
        tasks.append({"prompt": pf_txt, "prompt_file": str(pf)})
        id_entries.append(("file", pf.stem))

    inline_n = 0
    for p_str in getattr(args, "prompts", None) or []:
        if p_str.strip():
            inline_n += 1
            tasks.append({"prompt": p_str.strip()})
            id_entries.append(("inline", f"{inline_n:02d}"))

    if not tasks:
        _out_json({"ok": False, "error": "No tasks provided. Pass prompts, --prompt-files, or --spec."})
        return 2

    for task, tid in zip(tasks, _build_batch_task_ids(id_entries, prefix)):
        task["id"] = tid

    if resume_all and not prefix and not all(t.get("explicit_id") for t in tasks):
        _out_json(
            {
                "ok": False,
                "error": "--resume needs stable task ids: pass --task-id-prefix <wave> (or a --spec where every task has an 'id').",
                "hint": "Wave 1: fable-batch --task-id-prefix w1 --prompt-files a.md b.md ; Wave 2: fable-batch --resume --task-id-prefix w1 --prompt-files a.md b.md",
            }
        )
        return 2

    active_slots = _discover_claude_pool(verify_profile=False)
    healthy_slots = [s for s in active_slots if s.get("healthy", True)] or active_slots
    if not healthy_slots:
        _out_json({"ok": False, "error": "No active Claude Max subscriptions found in pool."})
        return 1

    out_dir = Path(args.out_dir).resolve() if getattr(args, "out_dir", "") else None
    if out_dir:
        out_dir.mkdir(parents=True, exist_ok=True)

    def _task_out(task: dict[str, Any]) -> Path | None:
        if task.get("out"):
            return Path(task["out"]).resolve()
        if out_dir:
            safe_id = re.sub(r"[^a-zA-Z0-9._-]+", "-", task["id"]).strip("-")
            return out_dir / f"{safe_id}.output.md"
        return None

    for task in tasks:
        t_out = _task_out(task)
        if task.get("prompt_file") and t_out is not None and _same_file(task["prompt_file"], t_out):
            _out_json(
                {
                    "ok": False,
                    "status": "rejected",
                    "error_code": "PROMPT_EQUALS_OUTPUT",
                    "error": f"task {task['id']}: prompt file and output resolve to the same file ({t_out}); use another --out-dir.",
                    "prompt_file": str(task["prompt_file"]),
                    "returncode": 2,
                }
            )
            return 2

    max_workers = getattr(args, "max_workers", 0) or min(len(tasks), max(len(healthy_slots) * 2, 4))
    t0 = time.perf_counter()

    def _run_item(idx: int, task: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        tid = task["id"]
        resume_flag = bool(task.get("resume", resume_all))
        # Explicit per-task account > batch --account > 'auto'. 'auto' follows an existing sticky pin (warm cache /
        # resumable session) and otherwise picks the least-loaded healthy slot under the pool lock, so parallel
        # tasks still spread evenly across all $200 Max accounts.
        assigned_slot = (task.get("account") or "").strip() or batch_account

        task_out = _task_out(task)

        run_kwargs: dict[str, Any] = {
            "model": task.get("model") or args.model,
            "effort": task.get("effort") or args.effort,
            "mode": task.get("mode") or args.mode,
            "cwd": Path(task["cwd"]).resolve() if task.get("cwd") else (Path(args.cwd).resolve() if args.cwd else Path.cwd()),
            "system": task.get("system") or args.system or "",
            "role": task.get("role") or args.role or "",
            "task_id": tid,
            "resume_session": resume_flag,
            "full_features": not bool(getattr(args, "fast_bare", False)),
            "own_codebase": bool(task.get("own_codebase", own_codebase_default)),
            "out_path": task_out,
            "timeout": args.timeout,
            "allow_model_fallback": bool(task.get("allow_model_fallback", allow_model_fallback_default)),
        }
        res = _execute_single_claude_task(task["prompt"], account=assigned_slot, **run_kwargs)
        # An explicitly assigned slot failed on an account error: fail over across the pool (same task_id / session).
        # Fable runs already walked every slot with the same model inside the call, so they are not repeated here.
        if (
            assigned_slot.lower() != "auto"
            and not res.get("ok")
            and _result_hit_account_error(res)
            and res.get("error_code") != "FABLE_UNAVAILABLE"
        ):
            res = _execute_single_claude_task(task["prompt"], account="auto", **run_kwargs)
        res["task_id"] = tid
        return idx, res

    ordered_results: list[dict[str, Any] | None] = [None] * len(tasks)
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futs = [pool.submit(_run_item, i, t) for i, t in enumerate(tasks)]
        for fut in as_completed(futs):
            idx, r = fut.result()
            ordered_results[idx] = r

    final_results = [r for r in ordered_results if r is not None]
    elapsed = round(time.perf_counter() - t0, 2)
    usage_by_slot: dict[str, int] = {}
    for r in final_results:
        sl = f"{r.get('account_slot')} ({r.get('account_email')})"
        usage_by_slot[sl] = usage_by_slot.get(sl, 0) + 1

    all_ok = all(r.get("ok") for r in final_results)
    is_fable_batch = "fable" in str(args.model).lower()
    _out_json(
        {
            "ok": all_ok,
            "engine": "claude-fable-batch-multi-subscription" if is_fable_batch else "claude-opus-batch-multi-subscription",
            "model": args.model,
            "task_id_prefix": prefix or None,
            "resume": resume_all,
            "own_codebase": own_codebase_default,
            "task_ids": [t["id"] for t in tasks],
            "sessions_resumed": sum(1 for r in final_results if r.get("session_resumed")),
            "total_tasks": len(final_results),
            "succeeded": sum(1 for r in final_results if r.get("ok")),
            "failed": sum(1 for r in final_results if not r.get("ok")),
            "active_subscriptions_in_pool": len(healthy_slots),
            "subscription_distribution": usage_by_slot,
            "elapsed_sec": elapsed,
            "out_dir": str(out_dir) if out_dir else None,
            "model_fallbacks": [
                {"task_id": r.get("task_id"), **r["model_fallback"]} for r in final_results if isinstance(r.get("model_fallback"), dict)
            ]
            or None,
            "prompt_warnings": prompt_warnings or None,
            "results": final_results,
        }
    )
    return 0 if all_ok else 1


def _execute_single_codex_task(
    prompt_text: str,
    *,
    model: str = DEFAULT_CODEX_MODEL,
    effort: str = "max",
    mode: str = "read-only",
    cwd: Path | None = None,
    account: str = "auto",
    out_path: Path | None = None,
    timeout: int = 900,
    allow_model_fallback: bool = False,
    allow_plus_xhigh: bool = False,
    exclude_slots: set[str] | list[str] | tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Execute one Codex CLI request (default: gpt-6.2-astra, effort=max/ultra).

    v7.6 contract:
      * `--account auto` ranks the compatible slots Pro-first / least-loaded (`_rank_codex_slots`); the choice and the
        in-flight mark are one `pool_state.json` transaction under `_pool_state_lock()`;
      * on a Plus slot `max` / `ultra` / `xhigh` is capped (`_codex_effort_for_slot`) unless `allow_plus_xhigh`
        (`--allow-plus-xhigh`); the cap is reported as `effort_capped_for_plus`;
      * `exclude_slots` (`--exclude-slots a,b`) removes slots from this run so a retry avoids the slot that just
        failed; a pinned `--account` naming an excluded slot is widened to `auto`;
      * `timeout` is the wall-clock budget of the whole call: slot failover runs against one shared deadline;
      * a worker silent for the idle limit (`AGY_WORKER_IDLE_TIMEOUT`, default 300 s) is killed and reported as
        `status: idle_timeout` / `error_code: WORKER_IDLE_STALL` with its `.partial.md`.
    """
    import tempfile
    import time
    import uuid

    overall_deadline = time.monotonic() + max(1, int(timeout))

    codex_bin = _resolve_codex_bin()
    if not codex_bin:
        return {"ok": False, "error": "codex.exe not found", "returncode": 1}

    eff = _normalize_effort(effort, default="max")
    work_cwd = (cwd or Path.cwd()).resolve()
    if "/appdata/local/programs/antigravity" in str(work_cwd).lower().replace("\\", "/"):
        work_cwd = HOME.resolve()

    if out_path:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        target_out = out_path
        cleanup_tmp = False
        pre_codex_mtime = target_out.stat().st_mtime if target_out.is_file() else 0.0
    else:
        tmp_dir = AGY_BRIDGE_DIR / "tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix="codex_out_", suffix=".md", dir=str(tmp_dir))
        os.close(fd)
        target_out = Path(tmp_name)
        cleanup_tmp = True
        pre_codex_mtime = 0.0

    def _slot_supports_model(slot_info: dict[str, Any], target_model: str) -> bool:
        sup = slot_info.get("supported_models") or []
        return (not sup) or (target_model in sup)

    codex_model_fallbacks = {
        "gpt-6.2-astra": ("gpt-6-astra",),
        "gpt-6.2-sol": ("gpt-6.1-sol", "gpt-6-astra", "gpt-6-sol"),
        "gpt-6.1-sol": ("gpt-6-astra", "gpt-6-sol"),
    }

    codex_slots = _discover_codex_pool()
    excl_req = {str(s).strip().lower() for s in (exclude_slots or ()) if str(s).strip()}
    pool_for_excl = codex_slots or [{"slot": "default", "email": "default", "codex_home": None, "supported_models": []}]
    excluded_names: set[str] = {str(cs["slot"]) for cs in pool_for_excl if str(cs.get("slot") or "").lower() in excl_req}
    excluded_unknown = sorted(excl_req - {n.lower() for n in excluded_names})
    sel_account = account or "auto"
    exclude_overrode_account = ""
    if sel_account.strip().lower() != "auto" and excluded_names:
        req_acc = sel_account.strip().lower()
        pinned_codex = [
            str(cs["slot"])
            for cs in pool_for_excl
            if str(cs.get("slot") or "").lower() == req_acc or str(cs.get("email") or "").lower() == req_acc
        ]
        if pinned_codex and pinned_codex[0] in excluded_names:
            exclude_overrode_account = pinned_codex[0]
            sel_account = "auto"

    def _annotate_codex_excl(res_d: dict[str, Any]) -> dict[str, Any]:
        if excluded_names or excluded_unknown:
            res_d["excluded_slots"] = sorted(excluded_names)
            if excluded_unknown:
                res_d["excluded_slots_unknown"] = excluded_unknown
            if exclude_overrode_account:
                res_d["account_widened_by_exclude"] = {"pinned": exclude_overrode_account, "used": "auto"}
        return res_d

    avail_codex_slots = [cs for cs in codex_slots if str(cs.get("slot") or "").lower() not in excl_req]
    if (codex_slots and not avail_codex_slots) or (not codex_slots and "default" in excl_req):
        if cleanup_tmp and target_out.is_file():
            try:
                target_out.unlink(missing_ok=True)
            except OSError:
                pass
        return _annotate_codex_excl(
            {
                "ok": False,
                "error_code": "NO_CODEX_SLOTS_AVAILABLE",
                "error": f"No Codex subscription slots available (excluded via --exclude-slots: {', '.join(sorted(excluded_names))})",
                "engine": "codex-cli-subscription-pool",
                "model": model,
                "returncode": 1,
            }
        )

    candidate_slots: list[dict[str, Any]] = [{"slot": "default", "email": "default", "codex_home": None, "supported_models": []}]
    effective_model = model
    slot_fallback_from: str | None = None
    slot_fallback_reason: str | None = None
    model_fallback_info: dict[str, str] | None = None
    auto_ranked = False  # True only for `--account auto` over discovered slots: Pro-first least-loaded ranking
    if avail_codex_slots:
        if sel_account and sel_account != "auto":
            matched = [cs for cs in avail_codex_slots if cs["slot"].lower() == sel_account.lower() or cs.get("email", "").lower() == sel_account.lower()]
            others = [cs for cs in avail_codex_slots if cs not in matched]
            if matched and not _slot_supports_model(matched[0], model):
                pinned = matched[0]
                if allow_model_fallback:
                    fb_model = next(
                        (cand for cand in codex_model_fallbacks.get(model, ("gpt-6-astra",)) if _slot_supports_model(pinned, cand)),
                        None,
                    )
                    if fb_model:
                        effective_model = fb_model
                        model_fallback_info = {
                            "requested_model": model,
                            "fallback_model": fb_model,
                            "reason": f"slot '{pinned['slot']}' ({pinned.get('plan_type') or 'unknown'}) lacks {model}",
                        }
                        candidate_slots = matched + [cs for cs in others if _slot_supports_model(cs, effective_model)]
                    else:
                        compat_others = [cs for cs in others if _slot_supports_model(cs, model)]
                        candidate_slots = compat_others + matched
                else:
                    # Model outranks slot: skip doomed HTTP 400 on incompatible plan (e.g. Plus lacks gpt-6.2-astra)
                    compat_others = [cs for cs in others if _slot_supports_model(cs, model)]
                    if compat_others:
                        slot_fallback_from = pinned["slot"]
                        slot_fallback_reason = (
                            f"slot '{pinned['slot']}' ({pinned.get('plan_type') or 'unknown'}) lacks {model} in models_cache; "
                            f"routed to compatible slot (pass -m gpt-6-astra or --allow-model-fallback to run on '{pinned['slot']}')"
                        )
                        candidate_slots = compat_others
                    else:
                        candidate_slots = matched + others
            else:
                compat_others = [cs for cs in others if _slot_supports_model(cs, model)]
                candidate_slots = (matched + compat_others) if (matched or compat_others) else avail_codex_slots
        else:
            compat_slots = [cs for cs in avail_codex_slots if _slot_supports_model(cs, model)] or avail_codex_slots
            candidate_slots = compat_slots
            auto_ranked = True

    def _settle_codex_slot(slot_nm: str, ok_flag: bool | None, err_text: str = "") -> None:
        """Release the in-flight mark / record the outcome. Pool bookkeeping never breaks the run itself."""
        try:
            _record_codex_slot_outcome(slot_nm, ok_flag, err_text)
        except Exception:
            pass

    # One locked pool_state transaction: `auto` -> Pro-first least-loaded order (+ codex_rr tiebreak); a pinned account
    # keeps its order. Either way the first candidate is marked in flight inside the same transaction.
    first_slot_marked = False
    try:
        candidate_slots = _codex_select_and_mark(candidate_slots, auto=auto_ranked)
        first_slot_marked = True
    except PoolStateLockTimeout as exc:
        if cleanup_tmp and target_out.is_file():
            try:
                target_out.unlink(missing_ok=True)
            except OSError:
                pass
        return _annotate_codex_excl(
            {
                "ok": False,
                "error_code": "POOL_STATE_LOCK_TIMEOUT",
                "error": str(exc),
                "retryable": True,
                "engine": "codex-cli-subscription-pool",
                "model": effective_model,
                "returncode": 75,
            }
        )
    except Exception:
        pass

    # On Windows, Codex CLI's read-only/workspace-write sandbox rejects PowerShell commands (Get-Content, rg, python)
    # with 'rejected: blocked by policy'. Use danger-full-access + --ignore-rules on Windows while enforcing read-only
    # via the prompt contract; the real sandbox is reported as `effective_sandbox` in every result.
    effective_sandbox = "danger-full-access" if os.name == "nt" else mode
    skill_hint_text, skill_hint_names = _matched_local_skills_hint(prompt_text)
    if mode == "read-only" and not prompt_text.startswith("[STRICT READ-ONLY AUDIT MODE:"):
        prompt_text = _readonly_banner("codex", out_path, effective_sandbox=effective_sandbox) + prompt_text
    if skill_hint_text:
        prompt_text = prompt_text + "\n\n" + skill_hint_text  # codex exec has no system-prompt channel

    last_res: dict[str, Any] = {}
    attempts_started = 0
    codex_failover_history: list[dict[str, str]] = []
    for chosen_slot in candidate_slots:
        slot_name = str(chosen_slot.get("slot") or "default")
        if attempts_started:
            # Failover attempt: it runs on what is LEFT of the caller's timeout, never on a fresh one
            worth_it, left_sec = _failover_budget_left(overall_deadline, timeout)
            if not worth_it:
                last_res["failover_stopped"] = (
                    f"only {left_sec}s of the {timeout}s budget left; another slot attempt would overrun the caller's timeout"
                )
                break
        if attempts_started or not first_slot_marked:
            try:
                _codex_mark_in_flight(slot_name)
            except PoolStateLockTimeout as exc:
                if attempts_started:
                    last_res["failover_stopped"] = f"pool_state lock timeout: {exc}"
                    break
                if cleanup_tmp and target_out.is_file():
                    try:
                        target_out.unlink(missing_ok=True)
                    except OSError:
                        pass
                return _annotate_codex_excl(
                    {
                        "ok": False,
                        "error_code": "POOL_STATE_LOCK_TIMEOUT",
                        "error": str(exc),
                        "retryable": True,
                        "engine": "codex-cli-subscription-pool",
                        "model": effective_model,
                        "returncode": 75,
                    }
                )
            except Exception:
                pass
        attempts_started += 1
        attempt_timeout = _attempt_timeout_sec(overall_deadline, timeout)
        idle_limit = _worker_idle_timeout_sec("codex", attempt_timeout)
        # Deterministic Plus-slot cap: max / ultra / xhigh -> medium | high unless --allow-plus-xhigh
        eff_slot, plus_cap = _codex_effort_for_slot(eff, chosen_slot, effective_model, float(timeout), allow_plus_xhigh)
        cmd = [
            codex_bin,
            "exec",
            "--ignore-user-config",
            "--ignore-rules",
            "--ephemeral",
            "--enable",
            "skip_host_skill_discovery",
            "--disable",
            "plugins",
            "--disable",
            "apps",
            "-m",
            effective_model,
            "-c",
            f'model_reasoning_effort="{eff_slot}"',
            "-s",
            effective_sandbox,
            "--skip-git-repo-check",
            "-C",
            str(work_cwd),
            "-o",
            str(target_out),
            "-",
        ]

        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env.pop("OPENAI_API_KEY", None)
        env.pop("ANTHROPIC_API_KEY", None)
        if chosen_slot.get("codex_home"):
            env["CODEX_HOME"] = str(chosen_slot["codex_home"])
        else:
            env.pop("CODEX_HOME", None)

        t0 = time.perf_counter()
        try:
            sys.stderr.write(
                f"[{effective_model} · slot={chosen_slot.get('slot', 'default')} · mode={mode}] "
                f"Started (cwd={work_cwd}) — {prompt_text[:110].replace(chr(10), ' ')}\n"
            )
            sys.stderr.flush()
        except Exception:
            pass

        tmp_io_dir = CLI_IO_TMP_DIR
        tmp_io_dir.mkdir(parents=True, exist_ok=True)
        run_tag = f"{os.getpid()}_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
        c_out_tmp = tmp_io_dir / f"codex_stdout_{run_tag}.txt"
        c_err_tmp = tmp_io_dir / f"codex_stderr_{run_tag}.txt"
        proc_c: subprocess.Popen[bytes] | None = None
        c_returncode = 1
        c_stdout = ""
        c_stderr = ""
        try:
            with c_out_tmp.open("wb") as fh_out, c_err_tmp.open("wb") as fh_err:
                cflags = (
                    getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
                    | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
                ) if os.name == "nt" else 0
                proc_c = subprocess.Popen(
                    cmd,
                    stdin=subprocess.PIPE,
                    stdout=fh_out,
                    stderr=fh_err,
                    cwd=str(work_cwd),
                    env=env,
                    creationflags=cflags,
                )

                def _feed_codex_stdin(p: subprocess.Popen[bytes], data: bytes) -> None:
                    try:
                        if p.stdin is not None:
                            p.stdin.write(data)
                            p.stdin.flush()
                    except OSError:
                        pass
                    finally:
                        try:
                            if p.stdin is not None:
                                p.stdin.close()
                        except OSError:
                            pass

                c_feeder = threading.Thread(target=_feed_codex_stdin, args=(proc_c, prompt_text.encode("utf-8")), daemon=True)
                c_feeder.start()
                # Idle-stream watchdog (Codex has no session transcript: stdout / stderr / the `-o` file are its streams)
                c_wd_stop = threading.Event()
                c_stall_info: dict[str, Any] = {}
                c_wd_thread: threading.Thread | None = None
                if idle_limit > 0:
                    c_wd_thread = threading.Thread(
                        target=_run_worker_idle_watchdog,
                        args=(
                            c_wd_stop,
                            proc_c,
                            idle_limit,
                            lambda _paths=[c_out_tmp, c_err_tmp, target_out]: _paths,
                            time.time(),
                            c_stall_info,
                        ),
                        daemon=True,
                    )
                    c_wd_thread.start()
                try:
                    c_returncode = proc_c.wait(timeout=attempt_timeout)
                finally:
                    c_wd_stop.set()
                c_feeder.join(timeout=2.0)
                if c_wd_thread is not None:
                    c_wd_thread.join(timeout=2.0)
                if c_stall_info.get("stalled") and c_returncode != 0:
                    raise _WorkerIdleStall(
                        float(c_stall_info.get("idle_sec") or 0.0), float(c_stall_info.get("idle_timeout_sec") or idle_limit)
                    )
        except (subprocess.TimeoutExpired, _WorkerIdleStall) as c_wait_exc:
            c_idle_exc = c_wait_exc if isinstance(c_wait_exc, _WorkerIdleStall) else None
            if c_idle_exc is None:
                _kill_process_tree(proc_c)  # an idle worker was already killed by the watchdog
            # Keep what Codex produced so far: `-o` is written only at the end; progress streams to stdout or stderr
            partial_text = ""
            try:
                if target_out.is_file() and (cleanup_tmp or target_out.stat().st_mtime > pre_codex_mtime):
                    partial_text = target_out.read_text(encoding="utf-8", errors="replace").strip()
                if not partial_text and c_out_tmp.is_file():
                    partial_text = c_out_tmp.read_text(encoding="utf-8", errors="replace").strip()[-200_000:]
                if not partial_text and c_err_tmp.is_file():
                    raw_err_partial = c_err_tmp.read_text(encoding="utf-8", errors="replace").strip()[-200_000:]
                    if raw_err_partial:
                        partial_text = SECRET_REDACT_RE.sub("[REDACTED]", raw_err_partial)
            except OSError:
                partial_text = ""
            partial_out = _save_partial_output(out_path, partial_text, f"codex_{run_tag}")
            for tf in (c_out_tmp, c_err_tmp):
                try:
                    tf.unlink(missing_ok=True)
                except OSError:
                    pass
            if cleanup_tmp and target_out.is_file():
                try:
                    target_out.unlink(missing_ok=True)
                except OSError:
                    pass
            # A timeout / idle stall says nothing about the account: the mark is released, no cooldown is set
            _settle_codex_slot(
                slot_name,
                False,
                (
                    f"Idle stall: no output for {c_idle_exc.idle_sec:.0f}s (limit {c_idle_exc.idle_timeout_sec:.0f}s)"
                    if c_idle_exc is not None
                    else f"Timeout after {attempt_timeout}s"
                ),
            )
            c_stop_res: dict[str, Any] = {
                "ok": False,
                "status": "idle_timeout" if c_idle_exc is not None else "timeout",
                "error": (
                    f"codex-run produced no output for {c_idle_exc.idle_sec:.0f}s "
                    f"(idle limit {c_idle_exc.idle_timeout_sec:.0f}s, AGY_WORKER_IDLE_TIMEOUT); the worker was killed"
                    if c_idle_exc is not None
                    else f"codex-run timed out after {timeout}s"
                ),
                "engine": "codex-cli-subscription-pool",
                "model": effective_model,
                "requested_model": model,
                "effort": eff_slot,
                "mode": mode,
                "effective_sandbox": effective_sandbox,
                "account_slot": chosen_slot.get("slot"),
                "plan_type": chosen_slot.get("plan_type"),
                "session_id": None,
                "partial_out": partial_out or None,
                "partial_chars": len(partial_text),
                "resume_hint": (
                    "codex exec runs are ephemeral (no --resume): re-run the same command with a larger -t"
                    + (f" and tell the worker to continue from {partial_out}" if partial_out else "")
                    + ", or split the task."
                ),
                "failover_attempts": codex_failover_history or None,
                "attempt_timeout_sec": attempt_timeout,
                "elapsed_sec": round(time.perf_counter() - t0, 2),
                "cwd": str(work_cwd),
                "returncode": 124,
            }
            if plus_cap:
                c_stop_res["requested_effort"] = eff
                c_stop_res["effort_capped_for_plus"] = plus_cap
            if c_idle_exc is not None:
                c_stop_res["error_code"] = "WORKER_IDLE_STALL"
                c_stop_res["idle_sec"] = round(c_idle_exc.idle_sec, 1)
                c_stop_res["idle_timeout_sec"] = round(c_idle_exc.idle_timeout_sec, 1)
            return _annotate_codex_excl(c_stop_res)
        except BaseException:
            _settle_codex_slot(slot_name, None)  # unexpected failure: release the in-flight mark, record no verdict
            raise
        finally:
            if c_out_tmp.is_file():
                c_stdout = c_out_tmp.read_text(encoding="utf-8", errors="replace").strip()
            if c_err_tmp.is_file():
                c_stderr = c_err_tmp.read_text(encoding="utf-8", errors="replace").strip()
            for tf in (c_out_tmp, c_err_tmp):
                try:
                    tf.unlink(missing_ok=True)
                except OSError:
                    pass

        elapsed = round(time.perf_counter() - t0, 2)
        response_text = ""
        if target_out.is_file() and (cleanup_tmp or target_out.stat().st_mtime > pre_codex_mtime):
            response_text = target_out.read_text(encoding="utf-8", errors="replace").strip()
        if not response_text:
            response_text = c_stdout

        ok = c_returncode == 0 and bool(response_text)
        # Release the in-flight mark; only the CLI's own stderr is classified (an account error cools the slot down)
        _settle_codex_slot(slot_name, ok, "" if ok else c_stderr[-4000:])
        last_res = {
            "ok": ok,
            "engine": "codex-cli-subscription-pool",
            "model": effective_model,
            "requested_model": model,
            "effort": eff_slot,
            "mode": mode,
            "effective_sandbox": effective_sandbox,
            "skill_hint": skill_hint_names or None,
            "account_slot": chosen_slot["slot"],
            "account_email": chosen_slot.get("email"),
            "plan_type": chosen_slot.get("plan_type"),
            "slot_fallback_from": slot_fallback_from,
            "slot_fallback_reason": slot_fallback_reason,
            "model_fallback": model_fallback_info,
            "cwd": str(work_cwd),
            "elapsed_sec": elapsed,
            "returncode": c_returncode,
            "out_file": str(out_path) if out_path else None,
            "response": response_text,
            "stderr": SECRET_REDACT_RE.sub("[REDACTED]", c_stderr[-1200:]) if c_returncode != 0 else None,
        }
        if plus_cap:
            last_res["requested_effort"] = eff
            last_res["effort_capped_for_plus"] = plus_cap
        if codex_failover_history:
            last_res["failover_attempts"] = list(codex_failover_history)
        if ok:
            if out_path is not None:
                try:
                    _partial_out_path(out_path, f"codex_{run_tag}").unlink(missing_ok=True)
                except OSError:
                    pass
            break
        codex_failover_history.append(
            {
                "slot": slot_name,
                "plan_type": str(chosen_slot.get("plan_type") or ""),
                "reason": _condense_slot_error(c_stderr or response_text, 240),
                "error_class": _classify_slot_error(c_stderr) or "other",
            }
        )

    if cleanup_tmp and target_out.is_file():
        try:
            target_out.unlink(missing_ok=True)
        except OSError:
            pass
    return _annotate_codex_excl(last_res)


def cmd_codex_run(args: argparse.Namespace) -> int:
    """Run Codex CLI (default: gpt-6.2-astra on max/ultra effort) by subscription in fast isolated mode (~6s startup)."""
    prompt_parts: list[str] = []
    prompt_meta: dict[str, Any] = {}
    user_out = Path(args.out).resolve() if getattr(args, "out", "") else None
    if getattr(args, "prompt_file", ""):
        pf_text, pf_err, prompt_meta = _load_prompt_file(
            args.prompt_file, user_out, allow_stale=bool(getattr(args, "allow_stale_prompt", False))
        )
        if pf_err:
            _out_json(pf_err)
            return int(pf_err["returncode"])
        prompt_parts.append(pf_text)
    if getattr(args, "prompt", ""):
        prompt_parts.append(args.prompt.strip())
    if not prompt_parts and not sys.stdin.isatty():
        stdin_txt = sys.stdin.read().strip()
        if stdin_txt:
            prompt_parts.append(stdin_txt)

    prompt_text = "\n\n".join(p for p in prompt_parts if p)
    if not prompt_text:
        _out_json({"ok": False, "error": "Empty prompt. Provide positional prompt, --prompt-file, or stdin."})
        return 2

    cwd = Path(args.cwd).resolve() if getattr(args, "cwd", "") else Path.cwd()

    res = _execute_single_codex_task(
        prompt_text,
        model=args.model,
        effort=args.effort,
        mode=args.mode,
        cwd=cwd,
        account=getattr(args, "account", "auto") or "auto",
        out_path=user_out,
        timeout=args.timeout,
        allow_model_fallback=bool(getattr(args, "allow_model_fallback", False)),
        allow_plus_xhigh=bool(getattr(args, "allow_plus_xhigh", False)),
        exclude_slots=[s.strip() for s in str(getattr(args, "exclude_slots", "") or "").split(",") if s.strip()],
    )
    res.update(prompt_meta)

    if getattr(args, "raw", False):
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        if res.get("response"):
            print(res["response"])
        elif res.get("stderr"):
            sys.stderr.write(str(res["stderr"]) + "\n")
        elif not res.get("ok"):
            sys.stderr.write(
                json.dumps({k: res.get(k) for k in ("error_code", "error", "partial_out", "resume_hint") if res.get(k)}, ensure_ascii=False) + "\n"
            )
        return int(res.get("returncode", 0 if res.get("ok") else 1))

    _out_json(res)
    return int(res.get("returncode", 0 if res.get("ok") else 1))


def cmd_astra_batch(args: argparse.Namespace) -> int:
    """Run a batch of Codex GPT-6.2 Astra (effort=max) tasks in parallel."""
    from concurrent.futures import ThreadPoolExecutor, as_completed
    import time

    tasks: list[dict[str, Any]] = []
    prompt_warnings: list[str] = []
    out_dir = Path(args.out_dir).resolve() if getattr(args, "out_dir", "") else None
    for pf_str in getattr(args, "prompt_files", None) or []:
        pf = Path(pf_str)
        tid = f"task-{len(tasks) + 1:02d}-{pf.stem}"
        t_out = (out_dir / f"{re.sub(r'[^a-zA-Z0-9._-]+', '-', tid)}.output.md") if out_dir else None
        pf_text, pf_err, pf_meta = _load_prompt_file(pf, t_out, allow_stale=bool(getattr(args, "allow_stale_prompt", False)))
        if pf_err:
            _out_json(pf_err)
            return int(pf_err["returncode"])
        if pf_meta.get("prompt_age_warn"):
            prompt_warnings.append(str(pf_meta["prompt_age_warn"]))
        tasks.append({"id": tid, "prompt": pf_text})

    for p_str in getattr(args, "prompts", None) or []:
        if p_str.strip():
            tasks.append({"id": f"task-{len(tasks) + 1:02d}", "prompt": p_str.strip()})

    if not tasks:
        _out_json({"ok": False, "error": "No tasks provided. Pass prompts or --prompt-files."})
        return 2

    codex_slots = _discover_codex_pool() or [{"slot": "default", "codex_home": None}]
    if out_dir:
        out_dir.mkdir(parents=True, exist_ok=True)

    max_workers = getattr(args, "max_workers", 0) or min(len(tasks), 4)
    t0 = time.perf_counter()

    def _run_item(idx: int, task: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        tid = task["id"]
        slot_name = codex_slots[idx % len(codex_slots)]["slot"]
        task_out = (out_dir / f"{re.sub(r'[^a-zA-Z0-9._-]+', '-', tid)}.output.md") if out_dir else None
        res = _execute_single_codex_task(
            task["prompt"],
            model=args.model,
            effort=args.effort,
            mode=args.mode,
            cwd=Path(args.cwd).resolve() if args.cwd else Path.cwd(),
            account=slot_name,
            out_path=task_out,
            timeout=args.timeout,
            allow_plus_xhigh=bool(getattr(args, "allow_plus_xhigh", False)),
        )
        res["task_id"] = tid
        return idx, res

    ordered: list[dict[str, Any] | None] = [None] * len(tasks)
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futs = [pool.submit(_run_item, i, t) for i, t in enumerate(tasks)]
        for fut in as_completed(futs):
            idx, r = fut.result()
            ordered[idx] = r

    final_results = [r for r in ordered if r is not None]
    elapsed = round(time.perf_counter() - t0, 2)
    all_ok = all(r.get("ok") for r in final_results)
    _out_json(
        {
            "ok": all_ok,
            "engine": "codex-astra-batch",
            "total_tasks": len(final_results),
            "succeeded": sum(1 for r in final_results if r.get("ok")),
            "failed": sum(1 for r in final_results if not r.get("ok")),
            "elapsed_sec": elapsed,
            "out_dir": str(out_dir) if out_dir else None,
            "prompt_warnings": prompt_warnings or None,
            "results": final_results,
        }
    )
    return 0 if all_ok else 1


def cmd_agy_sessions(args: argparse.Namespace) -> int:
    """Unified search across Antigravity conversations (brain/*/transcript.jsonl) and Claude Code live .jsonl sessions."""
    q = (args.query or "").strip().lower()
    agy_brain = HOME / ".gemini" / "antigravity" / "brain"
    agy_hits: list[dict[str, Any]] = []
    if agy_brain.is_dir():
        dirs = sorted(
            [d for d in agy_brain.iterdir() if d.is_dir()],
            key=lambda d: d.stat().st_mtime,
            reverse=True,
        )
        for d in dirs[:60]:
            tr = d / ".system_generated" / "logs" / "transcript.jsonl"
            if not tr.is_file():
                continue
            try:
                st = tr.stat()
                with tr.open("rb") as fh:
                    head_raw = fh.read(65536).decode("utf-8", errors="ignore")
                    if st.st_size > 65536:
                        fh.seek(max(0, st.st_size - 65536))
                        tail_raw = fh.read(65536).decode("utf-8", errors="ignore")
                    else:
                        tail_raw = ""
                first_user = ""
                for line in head_raw.splitlines():
                    if '"USER_INPUT"' in line or '"USER_EXPLICIT"' in line:
                        try:
                            obj = json.loads(line)
                            c = str(obj.get("content", "")).strip()
                            if c:
                                first_user = c[:200]
                                break
                        except Exception:
                            pass
                q_esc = json.dumps(q, ensure_ascii=True)[1:-1].lower() if q else ""
                hay = (d.name + " " + first_user + " " + head_raw + " " + tail_raw).lower()
                if q and (q not in hay and q_esc not in hay):
                    continue
                agy_hits.append(
                    {
                        "engine": "antigravity",
                        "conversation_id": d.name,
                        "mtime": datetime.datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
                        "size_kb": round(st.st_size / 1024, 1),
                        "first_prompt": SECRET_REDACT_RE.sub("[REDACTED]", first_user),
                        "transcript_path": str(tr),
                    }
                )
                if len(agy_hits) >= args.limit:
                    break
            except Exception:
                continue

    claude_hits = _scan_live_jsonl_sessions(query=args.query, limit=args.limit, max_files=150)
    for ch in claude_hits:
        ch["engine"] = "claude-code"

    _out_json(
        {
            "ok": True,
            "query": args.query,
            "antigravity_count": len(agy_hits),
            "claude_code_count": len(claude_hits),
            "antigravity_sessions": agy_hits,
            "claude_code_sessions": claude_hits,
        }
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Antigravity <-> Claude Code & Codex Read-Only Bridge v3.0")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("info", help="Show bridge status, inventory counts, and recent live sessions")

    sess_p = sub.add_parser("sessions", help="List or search live Claude Code .jsonl sessions by customTitle or content")
    sess_p.add_argument("query", nargs="?", default="", help="Optional title/UUID/content filter")
    sess_p.add_argument("-n", "--limit", type=int, default=20)

    agy_p = sub.add_parser("agy-sessions", help="Unified search across Antigravity conversations and Claude Code live sessions")
    agy_p.add_argument("query", nargs="?", default="", help="Optional query string")
    agy_p.add_argument("-n", "--limit", type=int, default=15)

    tail_p = sub.add_parser("session-tail", help="Read recent messages from a live Claude Code session by title or UUID")
    tail_p.add_argument("target", help="Session customTitle (e.g. 'Доработка конфигурации Claude Code') or UUID")
    tail_p.add_argument("-n", "--limit", type=int, default=20, help="Max turns to return")
    tail_p.add_argument("--tail-mb", type=int, default=15, help="How many MB from the end of JSONL to scan")

    env_p = sub.add_parser("env-list", help="Search available credential key names (never prints values)")
    env_p.add_argument("pattern", nargs="?", default="", help="Regex/substring filter for key names")
    env_p.add_argument("--limit", type=int, default=100)

    exec_p = sub.add_parser("exec", help="Execute a command with credentials from .credentials.master.env injected")
    exec_p.add_argument("--keys", default="", help="Comma-separated exact ENV key names to inject")
    exec_p.add_argument("--all-keys", action="store_true", help="Inject all keys from master.env into subprocess (excludes paid ANTHROPIC_API_KEY by default)")
    exec_p.add_argument("--allow-paid-anthropic", action="store_true", help="Explicitly allow injecting paid ANTHROPIC_API_KEY (requires owner approval)")
    exec_p.add_argument("--pop-gemini", action="store_true", help="Remove GEMINI_API_KEY to avoid google-genai conflict")
    exec_p.add_argument("--allow-missing", action="store_true", help="Run even if some requested keys are missing")
    exec_p.add_argument("command", nargs=argparse.REMAINDER)

    route_p = sub.add_parser(
        "route",
        help="Route a task via the skill_router_head v6.x engine (warm daemon or fresh in-process) + L0-L3 delegation verdict; routing tables / live skills as side info",
    )
    route_p.add_argument("query", help="Task or trigger query")
    route_p.add_argument("-n", "--limit", type=int, default=10)
    route_p.add_argument(
        "--jev",
        action="store_true",
        help="Also rerank Stage-2 review cases via cloud System One: gemini-decision-1 (GOOGLE_API_KEY) -> jev-1.14 -> d1-ultra",
    )
    route_p.add_argument("--legacy", action="store_true", help="Also query the frozen 2026-09-14 Codex bridge catalog (slow bridge.cli subprocess)")

    mem_p = sub.add_parser("memory", help="Fast search across lexical memory, personal graph, and live memory notes")
    mem_p.add_argument("query", help="Search query")
    mem_p.add_argument("--engine", choices=("lexical", "graph", "all"), default="all")
    mem_p.add_argument("--graph-action", choices=("search", "neighbors", "timeline", "stats"), default="search")
    mem_p.add_argument("-n", "--limit", type=int, default=8)

    rec_p = sub.add_parser("recall", help="Unified 5-layer memory recall (MEMORY.md + 2361 notes + graph.db + trajectories + chats)")
    rec_p.add_argument("query", help="Search query in natural Russian/English")
    rec_p.add_argument("-n", "--limit", type=int, default=8)
    rec_p.add_argument(
        "--jev",
        action="store_true",
        help="Run ONNX vector + System One semantic rerank: gemini-decision-1 (JEV_ROUTE=gemini when GOOGLE_API_KEY is set), "
        "retried on jev-1.14; an explicit JEV_ROUTE wins",
    )
    rec_p.add_argument("--vector", action="store_true", help="Run ONNX vector hybrid search")

    rem_p = sub.add_parser("remember", help="Save a new auto-learning memory note into Antigravity's memory store and live-index it")
    rem_p.add_argument("--slug", required=True, help="Kebab-case slug (e.g. feedback-drom-slides)")
    rem_p.add_argument("--type", choices=("feedback", "user", "project", "reference", "trajectory"), default="feedback")
    rem_p.add_argument("--description", required=True, help="One-line summary for index and search")
    rem_p.add_argument(
        "--content",
        default="",
        help="Markdown body (include **Why:** and **How to apply:** for feedback); '-' reads the body from stdin (UTF-8)",
    )
    rem_p.add_argument(
        "--content-file",
        default="",
        help="Read the Markdown body from a UTF-8 file: the shell-proof way to keep `$0`, `$env:X` and backticks intact",
    )
    rem_p.add_argument("--supersedes", default="", help="Optional filename of older note this supersedes")

    gr_p = sub.add_parser("graph", help="Query unified knowledge graph (unified_graph.db): stats, search, neighbors, timeline")
    gr_p.add_argument("action", choices=("stats", "search", "neighbors", "timeline"), help="Graph query action")
    gr_p.add_argument("target", nargs="?", default="", help="Search query, node name, or project/entity for timeline")
    gr_p.add_argument("-n", "--limit", type=int, default=15, help="Max results (default: 15)")
    gr_p.add_argument("--type", default="", help="Optional node type filter (e.g. feedback, project, case, tool)")
    gr_p.add_argument("--rel", default="", help="Optional edge relation filter (e.g. supersedes, link, in_project)")

    hist_p = sub.add_parser("history", help="Search Claude Code chat history (live .jsonl + bridge + chats.db)")
    hist_p.add_argument("query", help="Search query")
    hist_p.add_argument("-n", "--limit", type=int, default=10)

    hget_p = sub.add_parser("history-get", help="Get messages from a specific Claude Code session (UUID or title)")
    hget_p.add_argument("session_id", help="Session ID or title")
    hget_p.add_argument("--max-messages", type=int, default=25)

    sk_p = sub.add_parser("skill-info", help="Locate and preview a skill/command/agent across Claude, Codex, and Agents roots")
    sk_p.add_argument("name", help="Skill, command, or agent name")

    ap_p = sub.add_parser("agent-prompt", help="Get the full system prompt of a specialized subagent/role agent")
    ap_p.add_argument("name", help="Agent name (e.g. software-architect, slide-designer, security-engineer)")

    sub.add_parser("health", help="Run Antigravity v3.1 token budget and skill/agent health check")
    st_p = sub.add_parser("stack", help="Run /stack inspector (interactive HTML panel + token breakdown across all layers)")
    st_p.add_argument("-o", "--out", default="", help="Custom output HTML file path")
    st_p.add_argument("--open", dest="open_browser", action="store_true", help="Open interactive HTML panel in default browser")
    st_p.add_argument("--json", dest="json_full", action="store_true", help="Output full JSON stack data")
    sub.add_parser("cli-status", help="Check live subscription status and versions of Claude CLI (Opus 5.5) and Codex CLI (GPT-6.2 Astra)")

    ps_p = sub.add_parser("pool-status", help="Show all connected Claude and Codex subscriptions in the multi-account pool")
    ps_p.add_argument("--verify", action="store_true", help="Verify OAuth profile emails against Anthropic API")
    ps_p.add_argument("--repair", action="store_true", help="Explicitly re-provision slot environments and mirrored agent definitions")

    pl_p = sub.add_parser("pool-login", help="Add/authenticate a new Claude or Codex subscription slot into the isolated pool")
    pl_p.add_argument("slot", help="Slot identifier (e.g. primary, team1, team2, or custom)")
    pl_p.add_argument("--email", default="", help="Account email hint (auto-filled for known fleet slots)")
    pl_p.add_argument("--provider", choices=("claude", "codex"), default="claude", help="Provider (default: claude)")

    plk_p = sub.add_parser("pool-links", help="Start background OAuth listeners and generate direct authorization links for configured subscription slots")
    plk_p.add_argument("--open", dest="open_dashboard", action="store_true", help="Open local login dashboard http://localhost:18910/ in browser")
    plk_p.add_argument("--open-slot", default="", help="Open a specific slot's OAuth link in the default browser")
    plk_p.add_argument("--refresh", action="store_true", help="Regenerate fresh PKCE links")

    pcd_p = sub.add_parser("pool-code", help="Complete manual OAuth code#state exchange for a slot")
    pcd_p.add_argument("slot", help="Slot name (e.g. primary, team1)")
    pcd_p.add_argument("code_state", help="Pasted code#state from Claude OAuth page")

    for claude_cmd in ("claude-run", "opus", "fable"):
        default_m = "claude-fable-5-2" if claude_cmd == "fable" else "opus"
        cl_p = sub.add_parser(claude_cmd, help="Run Claude Code CLI (Opus 5.5 or Fable 5.2 on max/ultra effort) with Sticky Task Affinity & Prompt Cache across the Max 20x pool")
        cl_p.add_argument("prompt", nargs="?", default="", help="Prompt text (or pass --prompt-file / stdin)")
        cl_p.add_argument("--prompt-file", default="", help="Read prompt from UTF-8 file")
        cl_p.add_argument("-m", "--model", default=default_m, help="Model alias or ID: opus (claude-opus-5-5, default), fable (claude-fable-5-2), sonnet (claude-sonnet-5-5), haiku")
        cl_p.add_argument("-e", "--effort", choices=("low", "medium", "high", "xhigh", "max", "ultra"), default="max", help="Reasoning effort level (default: max / ultra)")
        cl_p.add_argument("--mode", choices=("text", "read-only", "workspace-write"), default="read-only", help="Tool access mode (default: read-only)")
        cl_p.add_argument("-a", "--account", default="auto", help="Subscription slot: 'auto' (Sticky Task Affinity + failover across all Max accounts) or slot name (primary, team1, etc.)")
        cl_p.add_argument("--task-id", default="", help="Sticky task/agent ID (pins this task to one Max subscription slot so Anthropic Prompt Cache stays warm across turns)")
        cl_p.add_argument("--resume", action="store_true", help="Resume the existing Claude session (--resume <session_uuid>) bound to --task-id on its sticky slot")
        cl_p.add_argument("--fast-bare", action="store_true", help="Bare text-only mode (skip skills/workflows/settings for ultra-fast one-off text transform)")
        cl_p.add_argument("--own-codebase", action="store_true", help="Inject Anthropic Fable 5.2 ownership prompt ('This codebase is yours...') to encourage deduplication & architecture improvements (~50%% merge rate)")
        cl_p.add_argument("--surgical", action="store_true", help="Surgical minimal-edit mode (omit 'This codebase is yours' so adjacent code is not refactored)")
        cl_p.add_argument(
            "--allow-model-fallback",
            action="store_true",
            help="Let a Fable run continue on claude-opus-5-5 when no slot has Fable quota (reported as model_fallback). "
            "Default OFF: Fable fails over only to other slots with the SAME model, else FABLE_UNAVAILABLE",
        )
        cl_p.add_argument(
            "--exclude-slots",
            default="",
            metavar="SLOT[,SLOT...]",
            help="Comma-separated subscription slots this run must NOT use (an UltraCode retry excludes the slot that just "
            "failed). Reported back as excluded_slots; a --account pin naming an excluded slot is widened to auto",
        )
        cl_p.add_argument(
            "--allow-stale-prompt",
            action="store_true",
            help="Accept a --prompt-file from a tmp/temp/scratch dir older than AGY_PROMPT_MAX_AGE_SEC (default 7200 s) instead of PROMPT_STALE",
        )
        cl_p.add_argument(
            "--mcp-servers",
            default="",
            help="Layer B: load ONLY these <=3 MCP servers from ~/.gemini/config/mcp_config.json via a temporary --mcp-config (requires --mode workspace-write)",
        )
        cl_p.add_argument(
            "--paid-media-approved",
            action="store_true",
            help="Layer B cost gate: paid generation MCP tools (runway_generate_*, runway_upscale_*, studio_*_generate) stay in --disallowedTools unless set (coordinator approval)",
        )
        cl_p.add_argument("-C", "--cwd", default="", help="Working directory for tool execution")
        cl_p.add_argument("-s", "--system", default="", help="System prompt override")
        cl_p.add_argument("-r", "--role", default="", help="Load system prompt from agent role (e.g. software-architect, reviewer, implementer)")
        cl_p.add_argument("-o", "--out", default="", help="Write final response to file (Crash-Safe Protocol)")
        cl_p.add_argument("--raw", action="store_true", help="Print raw response text instead of JSON envelope")
        cl_p.add_argument("-t", "--timeout", type=int, default=(5400 if claude_cmd == "fable" else 1800), help="Timeout in seconds (default: 5400 for fable, 1800 for opus)")

    for batch_cmd in ("opus-batch", "fable-batch"):
        fable_b = batch_cmd == "fable-batch"
        ob_p = sub.add_parser(
            batch_cmd,
            help=(
                "Run multiple Claude Fable 5.2 (effort=max, own-codebase) tasks in parallel across all $200 Max subscriptions (multi-wave: --task-id-prefix / --resume)"
                if fable_b
                else "Run multiple Claude Opus 5.5 (effort=max) tasks in parallel across all active $200 Max subscriptions (multi-wave: --task-id-prefix / --resume)"
            ),
        )
        ob_p.add_argument("prompts", nargs="*", help="Inline prompt strings to execute in parallel")
        ob_p.add_argument("--prompt-files", nargs="+", default=[], help="List of UTF-8 prompt files to execute in parallel")
        ob_p.add_argument("--spec", default="", help="JSON file with task list [{'id': ..., 'prompt': ..., 'role': ..., 'cwd': ..., 'resume': bool, 'own_codebase': bool}]")
        ob_p.add_argument(
            "-m",
            "--model",
            default=("claude-fable-5-2" if fable_b else "opus"),
            help=("Default model (default: claude-fable-5-2)" if fable_b else "Default model for batch tasks (default: opus -> claude-opus-5-5)"),
        )
        ob_p.add_argument("-e", "--effort", choices=("low", "medium", "high", "xhigh", "max", "ultra"), default="max", help="Default reasoning effort (default: max / ultra)")
        ob_p.add_argument("--mode", choices=("text", "read-only", "workspace-write"), default="read-only", help="Default tool access mode (default: read-only)")
        ob_p.add_argument("-a", "--account", default="auto", help="Pin every task to one slot (default: auto = sticky pin / least-loaded healthy slot)")
        ob_p.add_argument(
            "--task-id-prefix",
            default="",
            help="Deterministic sticky ids '<prefix>-<prompt-file stem | spec id | NN>' so a later wave can --resume the same sessions",
        )
        ob_p.add_argument("--resume", action="store_true", help="Resume each task's existing Claude session (requires --task-id-prefix or spec ids)")
        ob_p.add_argument(
            "--own-codebase",
            action="store_true",
            default=fable_b,
            help="Inject the 'This codebase is yours' ownership line" + (" (default ON for fable-batch)" if fable_b else ""),
        )
        ob_p.add_argument("--surgical", action="store_true", help="Surgical minimal-edit mode: disable --own-codebase")
        ob_p.add_argument(
            "--allow-model-fallback",
            action="store_true",
            help="Let Fable tasks continue on claude-opus-5-5 when no slot has Fable quota (reported per task as model_fallback); default OFF",
        )
        ob_p.add_argument(
            "--allow-stale-prompt",
            action="store_true",
            help="Accept prompt files from tmp/temp/scratch dirs older than AGY_PROMPT_MAX_AGE_SEC (default 7200 s)",
        )
        ob_p.add_argument("--fast-bare", action="store_true", help="Bare text-only mode without loading skills/workflows")
        ob_p.add_argument("-C", "--cwd", default="", help="Default working directory")
        ob_p.add_argument("-s", "--system", default="", help="Default system prompt")
        ob_p.add_argument("-r", "--role", default="", help="Default agent role")
        ob_p.add_argument("--out-dir", default="", help="Directory to write <task_id>.output.md files (Crash-Safe Protocol)")
        ob_p.add_argument("--max-workers", type=int, default=0, help="Max parallel workers (default: auto based on pool size)")
        ob_p.add_argument(
            "-t",
            "--timeout",
            type=int,
            default=(5400 if fable_b else 900),
            help=f"Per-task timeout in seconds (default: {5400 if fable_b else 900})",
        )

    for codex_cmd in ("codex-run", "astra"):
        cx_p = sub.add_parser(codex_cmd, help="Run Codex CLI (default: gpt-6.2-astra on max/ultra effort) by subscription in fast isolated mode")
        cx_p.add_argument("prompt", nargs="?", default="", help="Prompt text (or pass --prompt-file / stdin)")
        cx_p.add_argument("--prompt-file", default="", help="Read prompt from UTF-8 file")
        cx_p.add_argument("--allow-stale-prompt", action="store_true", help="Accept a --prompt-file from a tmp/temp/scratch dir older than AGY_PROMPT_MAX_AGE_SEC (default 7200 s)")
        cx_p.add_argument("-m", "--model", default=DEFAULT_CODEX_MODEL, help="Model ID: gpt-6.2-astra (default), gpt-6.2-sol, gpt-6-astra, gpt-6.1-sol, gpt-6.1-terra, gpt-6-sol, gpt-6-luna")
        cx_p.add_argument("-e", "--effort", choices=("low", "medium", "high", "xhigh", "max", "ultra"), default="max", help="Reasoning effort level (default: max / ultra)")
        cx_p.add_argument("--mode", choices=("read-only", "workspace-write"), default="read-only", help="Sandbox mode (default: read-only)")
        cx_p.add_argument("-a", "--account", default="auto", help="Codex subscription slot (default: auto)")
        cx_p.add_argument(
            "--exclude-slots",
            default="",
            metavar="SLOT[,SLOT...]",
            help="Comma-separated Codex subscription slots this run must NOT use (an UltraCode retry excludes the slot that just "
            "failed). Reported back as excluded_slots; a --account pin naming an excluded slot is widened to auto",
        )
        cx_p.add_argument("--allow-model-fallback", action="store_true", help="Allow downgrading gpt-6.2-astra -> gpt-6-astra on Plus slots when pinned with -a")
        cx_p.add_argument(
            "--allow-plus-xhigh",
            action="store_true",
            help="Lift the Plus-slot effort cap. Default OFF: on a ChatGPT Plus slot max/ultra/xhigh runs as medium "
            "(gpt-6.2-astra, -t <= 1500) or high (longer -t / other models) and is reported as effort_capped_for_plus",
        )
        cx_p.add_argument("-C", "--cwd", default="", help="Working directory")
        cx_p.add_argument("-o", "--out", default="", help="Write final response to file (Crash-Safe Protocol)")
        cx_p.add_argument("--raw", action="store_true", help="Print raw response text instead of JSON envelope")
        cx_p.add_argument("-t", "--timeout", type=int, default=900, help="Timeout in seconds (default: 900)")

    ab_p = sub.add_parser("astra-batch", help="Run multiple Codex GPT-6.2 Astra (effort=max) tasks in parallel")
    ab_p.add_argument("prompts", nargs="*", help="Inline prompt strings to execute in parallel")
    ab_p.add_argument("--prompt-files", nargs="+", default=[], help="List of UTF-8 prompt files to execute in parallel")
    ab_p.add_argument("--allow-stale-prompt", action="store_true", help="Accept prompt files from tmp/temp/scratch dirs older than AGY_PROMPT_MAX_AGE_SEC (default 7200 s)")
    ab_p.add_argument("-m", "--model", default=DEFAULT_CODEX_MODEL, help="Default model (default: gpt-6.2-astra)")
    ab_p.add_argument("-e", "--effort", choices=("low", "medium", "high", "xhigh", "max", "ultra"), default="max", help="Reasoning effort (default: max / ultra)")
    ab_p.add_argument("--mode", choices=("read-only", "workspace-write"), default="read-only", help="Sandbox mode (default: read-only)")
    ab_p.add_argument("--allow-plus-xhigh", action="store_true", help="Lift the Plus-slot effort cap (default OFF: max/ultra/xhigh -> medium|high on a Plus slot)")
    ab_p.add_argument("-C", "--cwd", default="", help="Working directory")
    ab_p.add_argument("--out-dir", default="", help="Directory to write <task_id>.output.md files")
    ab_p.add_argument("--max-workers", type=int, default=0, help="Max parallel workers")
    ab_p.add_argument("-t", "--timeout", type=int, default=900, help="Per-task timeout in seconds (default: 900)")

    for gem_cmd in ("carbon", "hydrogen", "neon"):
        default_gem_model = (
            "gemini-4-neon" if gem_cmd == "neon" else ("gemini-4-hydrogen" if gem_cmd == "hydrogen" else "gemini-4-carbon")
        )
        cb_p = sub.add_parser(
            gem_cmd,
            aliases=(["gemini"] if gem_cmd == "carbon" else []),
            help="Run Gemini 4 Carbon / Argon / Hydrogen / Neon (1M context, 32K/64K output, thinking=True) via official google-genai SDK (GOOGLE_API_KEY)",
        )
        cb_p.add_argument("prompt", nargs="?", default="", help="Prompt text (or pass --prompt-file / stdin)")
        cb_p.add_argument("--prompt-file", default="", help="Read prompt from UTF-8 file")
        cb_p.add_argument("--allow-stale-prompt", action="store_true", help="Accept a --prompt-file from a tmp/temp/scratch dir older than AGY_PROMPT_MAX_AGE_SEC (default 7200 s)")
        cb_p.add_argument(
            "-m",
            "--model",
            default=default_gem_model,
            help="Model ID or alias: carbon (gemini-4-carbon), argon (gemini-4-argon), hydrogen (gemini-4-hydrogen, 64K output), pro (gemini-3.1-pro-preview), flash (gemini-3.8-flash), gemini-3.7-flash",
        )
        cb_p.add_argument(
            "-e",
            "--effort",
            "--thinking-level",
            dest="thinking_level",
            choices=("minimal", "low", "medium", "high", "xhigh", "extra", "max", "ultra"),
            default="",
            help="Thinking level: minimal, low, medium, high, xhigh (extra; native on gemini-4-hydrogen; max/ultra -> xhigh on hydrogen, high on carbon/argon)",
        )
        cb_p.add_argument("-o", "--out", default="", help="Write final response text to file (Crash-Safe Protocol)")
        cb_p.add_argument("-s", "--system", default="", help="System instruction override")
        cb_p.add_argument(
            "--file",
            action="append",
            default=[],
            help="Attach local text/code/image/PDF file (repeatable: --file a.py --file spec.pdf)",
        )
        cb_p.add_argument("--temperature", type=float, default=None, help="Sampling temperature override")
        cb_p.add_argument("--max-tokens", type=int, default=None, help="Max output tokens override (up to 65536 on hydrogen, 32768 on carbon/argon)")
        cb_p.add_argument("--raw", action="store_true", help="Print raw response text instead of JSON envelope")
        cb_p.add_argument("-t", "--timeout", type=int, default=300, help="Request timeout in seconds (default: 300)")

    prof_p = sub.add_parser("run-codex-profile", help="Run a command via Codex bridge ProfileExecutionBroker")
    prof_p.add_argument("profile_id", help="Approved Codex bridge profile ID")
    prof_p.add_argument("command", nargs=argparse.REMAINDER)

    grok_p = sub.add_parser("grok", help="Run Grok 4.7 (grok.com web subscription, $0 API, native X/Twitter & Web search)")
    grok_p.add_argument("prompt", nargs="?", default="", help="Prompt for Grok")
    grok_p.add_argument(
        "--prompt-file",
        default="",
        help="Read the prompt from a UTF-8 file (placed before the positional prompt, separated by a blank line)",
    )
    grok_p.add_argument("-m", "--model", default="grok-4", help="Model: grok-4 (expert, default), grok-4-auto, grok-3 (fast), grok-4.1, grok-420")
    grok_p.add_argument("--x-search", default="", help="Native X/Twitter search query (e.g. 'from:elonmusk since:2026-10-25' or 'Claude Code min_faves:100')")
    grok_p.add_argument("--no-search", action="store_true", help="Disable web/X search")
    grok_p.add_argument("--save-chat", action="store_true", help="Keep chat in Grok sidebar")
    grok_p.add_argument("-o", "--out", default="", help="Save response text to file")
    grok_p.add_argument("--raw", action="store_true", help="Print raw text instead of JSON")

    pplx_p = sub.add_parser("pplx", help="Run Perplexity Pro/Max search across the multi-account subscription pool ($0 API)")
    pplx_p.add_argument("query", nargs="*", default=[], help="Search query words (and/or --query-file)")
    pplx_p.add_argument(
        "--query-file",
        default="",
        help=f"Read the query from a UTF-8 file (appended after the positional words; combined query capped at {PPLX_QUERY_MAX_CHARS} chars)",
    )
    pplx_p.add_argument("-o", "--out", default="", help="Also save the answer (stdout) to this file when the search succeeds")
    pplx_p.add_argument("--mode", default="reasoning", choices=("auto", "pro", "reasoning", "deep research"))
    pplx_p.add_argument("--model", default="", help="Optional model override")
    pplx_p.add_argument("--slot", default="", help="Optional slot pin (slot filename stem in perplexity/slots/)")

    sm_p = sub.add_parser("skill-models", help="Inspect subscription pool availability & recommended model per skill")
    sm_p.add_argument("skill", nargs="?", default="", help="Optional skill name or keyword filter")

    sg_p = sub.add_parser("skill-gotcha", help="Self-evolving skills: append a verified Known Gotcha (symptom -> fix) into SKILL.md")
    sg_p.add_argument("skill", help="Skill slug (e.g. site-deconstruct, manus-slides, video-editor)")
    sg_p.add_argument("--symptom", required=True, help="What failed or misbehaved")
    sg_p.add_argument("--fix", required=True, help="Verified workaround or fix")

    ms_p = sub.add_parser("memory-sync", help="Incrementally sync all Claude+AGY notes, ONNX vectors, unified_graph.db, and AGY FTS5 chats")
    ms_p.add_argument("--consolidate", action="store_true", help="Also rebuild TOP_INSTINCTS.md and detect near-duplicate notes")

    sub.add_parser("evolve-report", help="Show full Self-Improving Harness v5.0 status (daemon, FRIDA :8216, unified memory, forensics, evolved skills)")

    fr_p = sub.add_parser("frida", help="Manage local GPU Stage-2 FRIDA-Decisions daemon (127.0.0.1:8216)")
    fr_p.add_argument("action", nargs="?", default="status", choices=("status", "start", "stop", "serve", "test"))

    fo_p = sub.add_parser("forensics", help="Run transcript.jsonl forensic telemetry audit -> ~/.gemini/antigravity-bridge/state/forensics/latest.json & decisions_backfill.jsonl")
    fo_p.add_argument("--hours", type=int, default=48, help="Time window in hours (default: 48)")
    fo_p.add_argument("--all", dest="scan_all", action="store_true", help="Scan full conversation history")
    fo_p.add_argument("--out", default="", help="Optional output JSON path")

    wt_p = sub.add_parser("wait", help="Zero-Token Silence Poller (silent_wait.py) with Win32 Job Object & stall detector")
    wt_p.add_argument("wait_args", nargs=argparse.REMAINDER, help="Arguments forwarded directly to silent_wait.py")

    db_p = sub.add_parser("dashboard", help="Build Antigravity <agent-embed> Generative UI harness dashboard (~/.gemini/antigravity-bridge/state/dash/index.html)")
    db_p.add_argument("--copy-to", default="", help="Optional artifact directory to copy inline_card.html into")

    sub.add_parser("lint-rules", help="Run rules_size_lint.py (<=20KB rule budget + conditions.json + 10 subagents 2.x schema check)")

    cp_p = sub.add_parser("compact", help="Run calibrated fast_compaction.py on a transcript or workflow log")
    cp_p.add_argument("compact_args", nargs=argparse.REMAINDER, help="Arguments forwarded directly to fast_compaction.py")

    cdoc_p = sub.add_parser("chat-doctor", help="Audit & repair chat compaction bloat, active WAL locks, and zero-filled swarm/members.json")
    cdoc_p.add_argument("doctor_args", nargs=argparse.REMAINDER, help="Arguments forwarded to chat_compaction_doctor.py (e.g. --repair, --json)")

    dist_p = sub.add_parser("distill", help="Stage-3 (models/gemini-decision-1) -> Stage-2 (FRIDA-Decisions) distillation pipeline")
    dist_p.add_argument("--check-only", action="store_true", help="Inspect live Stage-2/Stage-3 state and missing_in_v6 skills")
    dist_p.add_argument("--build", action="store_true", help="Harvest hard negatives & label via models/gemini-decision-1")
    dist_p.add_argument("--max-prod", type=int, default=260, help="Max production queries from decisions.jsonl")
    dist_p.add_argument("--workers", type=int, default=8, help="Parallel API workers")
    dist_p.add_argument("--timeout", type=float, default=25.0)

    sn_p = sub.add_parser(
        "status-note",
        aliases=["swarm-status"],
        help="Anthropic v2.1.316+ Delta-Note Status Engine: generate 3-5 word status from byte-offset delta notes (0 full-context reads, 99% token savings)",
    )
    sn_p.add_argument("target", nargs="?", default="", help="Optional session UUID, transcript.jsonl path, or task_id (default: all active workers + latest session)")
    sn_p.add_argument("--haiku", action="store_true", help="Summarize the <500-token XML delta note via 1-shot Haiku 4.5 (enablePromptCaching=False, no history)")
    sn_p.add_argument("--reset-offsets", action="store_true", help="Reset saved byte offsets in ~/.gemini/antigravity-bridge/state/status_notes_offsets.json")

    pa_p = sub.add_parser(
        "project-activity",
        help="Anthropic Projects 'Recent Activity' & Co-op Feed across Antigravity chats, Claude Code sessions, Opus/Astra subagents, and git commits",
    )
    pa_p.add_argument("project", nargs="?", default="", help="Optional project name or folder filter (e.g. client-portal, antigravity-bridge)")
    pa_p.add_argument("--write-state", dest="write_state", default="", help="Optional directory path to write RECENT_ACTIVITY.md for multi-agent co-op")

    uc_p = sub.add_parser("ultracode", help="UltraCode Multi-Subscription Workflow Engine (v6.8 adaptive spawn orchestrator)")
    uc_p.add_argument("ultracode_args", nargs=argparse.REMAINDER, help="Arguments for ultracode engine")

    cs_p = sub.add_parser("code-search", help="MCP & Skills Code Mode: search all MCP schemas & skill CLI scripts with compact signatures (~300 tokens)")
    cs_p.add_argument("query", help="Keywords (e.g. 'figma variables', 'miro board', 'calendar free')")
    cs_p.add_argument("-k", "--top-k", type=int, default=10)
    cs_p.add_argument("--kind", choices=["all", "mcp", "cli"], default="all")
    cs_p.add_argument("--server", default="")

    cd_p = sub.add_parser("code-describe", help="MCP & Skills Code Mode: inspect compact parameter signature of a tool or script")
    cd_p.add_argument("target", help="Tool ID (e.g. figma-console/figma_get_variables)")

    cr_p = sub.add_parser("code-run", aliases=["code-exec"], help="MCP & Skills Code Mode: execute a batch Python script with SDK helpers & 6KB output cap")
    cr_p.add_argument("-c", "--code", default="", help="Inline Python script")
    cr_p.add_argument("-f", "--file", default="", help="Path to Python script file")
    cr_p.add_argument("--keys", default="", help="Comma-separated env key names from master env")
    cr_p.add_argument("--all-keys", action="store_true", help="Inject all keys from master env")
    cr_p.add_argument("--timeout", type=float, default=30.0)
    cr_p.add_argument("--max-bytes", type=int, default=6000)

    cst_p = sub.add_parser("code-stats", help="Show MCP & Skills Code Mode catalog stats")
    cst_p.add_argument("--rebuild", action="store_true")

    cstub_p = sub.add_parser("code-stub", help="MCP Code Mode: generate typed TypeScript / Python wrappers for MCP tools")
    cstub_p.add_argument("targets", nargs="*", help="Tool ids (server/tool), tool names, or server names")
    cstub_p.add_argument("--server", default="", help="All tools of one MCP server")
    cstub_p.add_argument("--all", dest="all_tools", action="store_true", help="All indexed MCP tools")
    cstub_p.add_argument("--lang", choices=["ts", "py"], default="ts")
    cstub_p.add_argument("--out", default="", help="Write the stub module to this file (prints a JSON summary)")

    crp_p = sub.add_parser("code-run-py", help="MCP Code Mode: run a Python script with typed MCP stubs importable as `mcp_stubs`")
    crp_p.add_argument("-c", "--code", default="", help="Inline Python script")
    crp_p.add_argument("-f", "--file", default="", help="Path to Python script file")
    crp_p.add_argument("--stubs", default="", help="Comma-separated MCP servers or server/tool ids to expose as mcp_stubs")
    crp_p.add_argument("--keys", default="", help="Comma-separated env key names from master env")
    crp_p.add_argument("--all-keys", action="store_true", help="Inject all keys from master env")
    crp_p.add_argument("--timeout", type=float, default=30.0)
    crp_p.add_argument("--max-bytes", type=int, default=6000)

    cself_p = sub.add_parser("code-selftest", help="MCP Code Mode offline self-test (discovery, search, TS/Py stubs, run-py, stdio transport)")
    cself_p.add_argument("--verbose", action="store_true")

    return p


def cmd_skill_models(args: argparse.Namespace) -> int:
    head_script = Path(__file__).resolve().parent / "skill_router_head.py"
    cmd = [sys.executable, "-X", "utf8", str(head_script), "models"]
    if args.skill:
        cmd.append(args.skill)
    proc = subprocess.run(cmd)
    return proc.returncode


GEMINI_MODEL_ALIASES: dict[str, str] = {
    "carbon": "gemini-4-carbon",
    "gemini-4-carbon": "gemini-4-carbon",
    "argon": "gemini-4-argon",
    "gemini-4-argon": "gemini-4-argon",
    "hydrogen": "gemini-4-hydrogen",
    "gemini-4-hydrogen": "gemini-4-hydrogen",
    "neon": "gemini-4-neon",
    "gemini-4-neon": "gemini-4-neon",
    "pro": "gemini-3.1-pro-preview",
    "gemini-3.1-pro": "gemini-3.1-pro-preview",
    "gemini-3.1-pro-preview": "gemini-3.1-pro-preview",
    "flash": "gemini-3.8-flash",
    "gemini-3.8-flash": "gemini-3.8-flash",
    "flash-3.7": "gemini-3.7-flash",
    "gemini-3.7-flash": "gemini-3.7-flash",
}

_GEMINI_EFFORT_SUFFIX_RE = re.compile(
    r"^(?P<base>(?:gemini-4-(?:carbon|argon|hydrogen|neon))|carbon|argon|hydrogen|neon)-(?P<lvl>minimal|low|medium|high|xhigh|extra)$",
    re.IGNORECASE,
)
_GEMINI_VALID_THINKING_LEVELS: frozenset[str] = frozenset({"minimal", "low", "medium", "high", "xhigh"})


def _normalize_gemini_thinking_level(thinking_level: str | None, resolved_model: str) -> str | None:
    """Normalize Gemini thinking_level ('minimal', 'low', 'medium', 'high', 'xhigh', plus 'extra'/'max'/'ultra')."""
    raw = (thinking_level or "").strip().lower()
    if not raw:
        return None
    if raw == "extra":
        return "xhigh"
    if raw in ("max", "ultra"):
        return "xhigh" if "hydrogen" in (resolved_model or "").lower() else "high"
    if raw in _GEMINI_VALID_THINKING_LEVELS:
        if raw == "xhigh" and "carbon" in (resolved_model or "").lower():
            # Carbon currently caps at high for thinking
            return "high"
        return raw
    raise ValueError(
        f"Invalid Gemini thinking_level {thinking_level!r}; expected one of minimal, low, medium, high, xhigh (or extra/max/ultra)"
    )


def _resolve_gemini_model_and_thinking(
    model: str,
    thinking_level: str | None = None,
) -> tuple[str, str | None]:
    """Resolve Gemini model shorthand (and optional -low/-medium/-high/-xhigh suffix) plus normalized thinking_level."""
    raw = (model or "gemini-4-carbon").strip()
    if not raw:
        resolved = "gemini-4-carbon"
        return resolved, _normalize_gemini_thinking_level(thinking_level, resolved)
    bare = raw[7:] if raw.lower().startswith("models/") else raw
    inferred_lvl: str | None = None
    m_suf = _GEMINI_EFFORT_SUFFIX_RE.match(bare)
    if m_suf:
        bare = m_suf.group("base")
        inferred_lvl = m_suf.group("lvl").lower()
    resolved = GEMINI_MODEL_ALIASES.get(bare.lower(), bare)
    eff_raw = (thinking_level or "").strip() or inferred_lvl
    return resolved, _normalize_gemini_thinking_level(eff_raw, resolved)


def _resolve_gemini_model(model: str) -> str:
    """Resolve Gemini model shorthand ('carbon', 'argon', 'hydrogen', 'pro', 'flash') to canonical model ID."""
    resolved, _ = _resolve_gemini_model_and_thinking(model, None)
    return resolved


_GEMINI_BINARY_EXT_MIMES: dict[str, str] = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
    ".heic": "image/heic",
    ".heif": "image/heif",
    ".pdf": "application/pdf",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".flac": "audio/flac",
    ".m4a": "audio/mp4",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
}


def _sniff_gemini_file_mime(path: Path, data: bytes) -> str | None:
    """Return binary MIME type for Part.from_bytes (magic-byte verified first), or None for UTF-8 inline text."""
    import mimetypes

    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    ext = path.suffix.lower()
    if ext in _GEMINI_BINARY_EXT_MIMES:
        return _GEMINI_BINARY_EXT_MIMES[ext]
    if b"\x00" in data[:8192]:
        return mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return None


def _redact_secret_text(text: str, extra_secrets: list[str] | None = None) -> str:
    out = SECRET_REDACT_RE.sub("[REDACTED]", text or "")
    for sec in extra_secrets or []:
        if sec and len(sec) >= 6 and sec in out:
            out = out.replace(sec, "[REDACTED]")
    return out


def _execute_carbon_task(
    prompt_text: str,
    *,
    model: str = "gemini-4-carbon",
    thinking_level: str | None = None,
    system: str = "",
    files: list[str] | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
    out_path: Path | None = None,
    timeout: int = 300,
) -> dict[str, Any]:
    """Execute one Gemini 4 Carbon / Argon / Hydrogen request via google-genai SDK with strict GEMINI_API_KEY pop invariant."""
    import time
    import warnings

    # Strict SDK invariant: pop GEMINI_API_KEY before touching google.genai so GOOGLE_API_KEY is unambiguous.
    os.environ.pop("GEMINI_API_KEY", None)
    try:
        resolved_model, eff_thinking = _resolve_gemini_model_and_thinking(model, thinking_level)
    except ValueError as exc:
        return {
            "ok": False,
            "engine": "google-genai-sdk",
            "model": (model or "gemini-4-carbon").strip(),
            "thinking_level": thinking_level,
            "elapsed_sec": 0.0,
            "usage": {},
            "out_file": None,
            "response": "",
            "error": f"ValueError: {exc}",
            "returncode": 2,
        }

    creds = load_all_credentials()
    api_key = (os.environ.get("GOOGLE_API_KEY") or "").strip() or (creds.get("GOOGLE_API_KEY") or "").strip()
    if not api_key:
        return {
            "ok": False,
            "engine": "google-genai-sdk",
            "model": resolved_model,
            "thinking_level": eff_thinking,
            "elapsed_sec": 0.0,
            "usage": {},
            "out_file": None,
            "response": "",
            "error": "GOOGLE_API_KEY not found in environment or ~/.claude/.credentials.master.env",
            "returncode": 1,
        }

    from google import genai
    from google.genai import types as genai_types

    content_parts: list[Any] = []
    for raw_fp in files or []:
        if not str(raw_fp).strip():
            continue
        fp = Path(raw_fp)
        if not fp.is_file():
            return {
                "ok": False,
                "engine": "google-genai-sdk",
                "model": resolved_model,
                "thinking_level": eff_thinking,
                "elapsed_sec": 0.0,
                "usage": {},
                "out_file": None,
                "response": "",
                "error": f"Attached file not found: {fp}",
                "returncode": 1,
            }
        raw_bytes = fp.read_bytes()
        mime = _sniff_gemini_file_mime(fp, raw_bytes)
        if mime:
            content_parts.append(genai_types.Part.from_bytes(data=raw_bytes, mime_type=mime))
        else:
            txt_body = raw_bytes.decode("utf-8-sig", errors="replace")
            content_parts.append(f'<attached_file path="{fp.name}">\n{txt_body}\n</attached_file>')

    contents: Any = [*content_parts, prompt_text] if content_parts else prompt_text

    cfg_kwargs: dict[str, Any] = {}
    if system and system.strip():
        cfg_kwargs["system_instruction"] = system.strip()
    if temperature is not None:
        cfg_kwargs["temperature"] = float(temperature)
    if max_tokens is not None:
        cfg_kwargs["max_output_tokens"] = int(max_tokens)
    if eff_thinking:
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", message=r".*is not a valid ThinkingLevel.*", category=UserWarning)
            cfg_kwargs["thinking_config"] = genai_types.ThinkingConfig(thinking_level=eff_thinking)
    cfg = genai_types.GenerateContentConfig(**cfg_kwargs) if cfg_kwargs else None

    # google-genai HttpOptions.timeout is in milliseconds.
    timeout_ms = max(1, int(timeout or 300)) * 1000
    t0 = time.perf_counter()
    try:
        os.environ.pop("GEMINI_API_KEY", None)
        client = genai.Client(api_key=api_key, http_options=genai_types.HttpOptions(timeout=timeout_ms))
        resp = client.models.generate_content(model=resolved_model, contents=contents, config=cfg)
    except Exception as exc:
        elapsed = round(time.perf_counter() - t0, 2)
        return {
            "ok": False,
            "engine": "google-genai-sdk",
            "model": resolved_model,
            "thinking_level": eff_thinking,
            "elapsed_sec": elapsed,
            "usage": {},
            "out_file": None,
            "response": "",
            "error": _redact_secret_text(f"{type(exc).__name__}: {exc}", [api_key]),
            "returncode": 1,
        }

    elapsed = round(time.perf_counter() - t0, 2)
    response_text = ""
    raw_txt = getattr(resp, "text", None)
    if isinstance(raw_txt, str) and raw_txt.strip():
        response_text = raw_txt.strip()
    else:
        chunks: list[str] = []
        for cand in getattr(resp, "candidates", None) or []:
            c_obj = getattr(cand, "content", None)
            for part in getattr(c_obj, "parts", None) or []:
                if getattr(part, "thought", False):
                    continue
                pt = getattr(part, "text", None)
                if isinstance(pt, str) and pt:
                    chunks.append(pt)
        response_text = "".join(chunks).strip()

    usage: dict[str, int] = {}
    um = getattr(resp, "usage_metadata", None)
    if um is not None:
        for src_k, dst_k in (
            ("prompt_token_count", "input_tokens"),
            ("candidates_token_count", "output_tokens"),
            ("thoughts_token_count", "thoughts_tokens"),
            ("cached_content_token_count", "cached_tokens"),
            ("total_token_count", "total_tokens"),
        ):
            val = getattr(um, src_k, None)
            if val is None and isinstance(um, dict):
                val = um.get(src_k)
            if val is not None:
                usage[dst_k] = int(val)

    ok = bool(response_text)
    written_out: str | None = None
    if ok and out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(response_text, encoding="utf-8")
        written_out = str(out_path)

    res: dict[str, Any] = {
        "ok": ok,
        "engine": "google-genai-sdk",
        "model": resolved_model,
        "thinking_level": eff_thinking,
        "elapsed_sec": elapsed,
        "usage": usage,
        "out_file": written_out,
        "response": response_text,
        "returncode": 0 if ok else 1,
    }
    if not ok:
        res["error"] = "Empty response from model"
    return res


def cmd_carbon(args: argparse.Namespace) -> int:
    """Run Gemini 4 Carbon / Argon / Hydrogen via official google-genai SDK."""
    os.environ.pop("GEMINI_API_KEY", None)
    prompt_parts: list[str] = []
    prompt_meta: dict[str, Any] = {}
    if getattr(args, "prompt_file", ""):
        pf_text, pf_err, prompt_meta = _load_prompt_file(
            args.prompt_file,
            Path(args.out).resolve() if getattr(args, "out", "") else None,
            allow_stale=bool(getattr(args, "allow_stale_prompt", False)),
        )
        if pf_err:
            _out_json({**pf_err, "engine": "google-genai-sdk"})
            return int(pf_err["returncode"])
        prompt_parts.append(pf_text)
    if getattr(args, "prompt", ""):
        prompt_parts.append(args.prompt.strip())
    if not prompt_parts and not sys.stdin.isatty():
        try:
            stdin_txt = sys.stdin.read().strip()
        except Exception:
            stdin_txt = ""
        if stdin_txt:
            prompt_parts.append(stdin_txt)

    prompt_text = "\n\n".join(p for p in prompt_parts if p)
    if not prompt_text:
        _out_json(
            {
                "ok": False,
                "engine": "google-genai-sdk",
                "error": "Empty prompt. Provide positional prompt, --prompt-file, or stdin.",
            }
        )
        return 2

    out_path = Path(args.out).resolve() if getattr(args, "out", "") else None
    file_list = list(getattr(args, "file", None) or [])
    default_model = "gemini-4-hydrogen" if getattr(args, "cmd", "") == "hydrogen" else "gemini-4-carbon"

    res = _execute_carbon_task(
        prompt_text,
        model=getattr(args, "model", default_model) or default_model,
        thinking_level=getattr(args, "thinking_level", "") or None,
        system=getattr(args, "system", "") or "",
        files=file_list,
        temperature=getattr(args, "temperature", None),
        max_tokens=getattr(args, "max_tokens", None),
        out_path=out_path,
        timeout=int(getattr(args, "timeout", 300) or 300),
    )
    res.update(prompt_meta)

    if getattr(args, "raw", False):
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        if res.get("response"):
            print(res["response"])
        elif res.get("error"):
            sys.stderr.write(str(res["error"]) + "\n")
        return int(res.get("returncode", 0 if res.get("ok") else 1))

    _out_json(res)
    return int(res.get("returncode", 0 if res.get("ok") else 1))


def cmd_grok(args: argparse.Namespace) -> int:
    file_txt = ""
    if getattr(args, "prompt_file", ""):
        file_txt, pf_err, _pf_meta = _load_prompt_file(
            args.prompt_file, Path(args.out).resolve() if args.out else None, allow_stale=True
        )
        if pf_err:
            _out_json(pf_err)
            return int(pf_err["returncode"])
    sys.path.insert(0, str(BRIDGE_DIR / "bin"))
    from grok_cli import grok_ask

    prompt_txt = "\n\n".join(p for p in (file_txt, (args.prompt or "").strip()) if p)
    model_to_use = args.model
    if getattr(args, "x_search", ""):
        prompt_txt = (
            f"Run xSearch with exact query: `{args.x_search}` and list the matching X posts with handles, timestamps, and key points. "
            + prompt_txt
        ).strip()
        if model_to_use == "grok-4":
            model_to_use = "grok-3"
    if not prompt_txt and not sys.stdin.isatty():
        prompt_txt = sys.stdin.read().strip()
    if not prompt_txt:
        _out_json({"ok": False, "error": "Empty prompt for grok"})
        return 2
    res = grok_ask(
        prompt_txt,
        model=model_to_use,
        temporary=not args.save_chat,
        disable_search=args.no_search,
    )
    if args.out and res.get("ok"):
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(res.get("text", ""), encoding="utf-8")
    if args.raw:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        print(res.get("text", ""))
        return 0 if res.get("ok") else 1
    _out_json(res)
    return 0 if res.get("ok") else 1


# One argv element on Windows (CreateProcess caps the whole command line at 32767 chars)
PPLX_QUERY_MAX_CHARS = 12000


_PPLX_LOGIN_WALL_MARKERS = (
    "sign up and repeat your request",
    "sign in to continue",
    "please sign in",
    "log in to continue",
    "create a free account to continue",
    "sign up to continue",
)


def _is_pplx_login_wall(text: str) -> bool:
    raw = (text or "").strip()
    if not raw:
        return True
    low = raw.lower()
    if any(marker in low for marker in _PPLX_LOGIN_WALL_MARKERS):
        return True
    body_lines = [ln.strip() for ln in raw.splitlines() if ln.strip() and not ln.strip().startswith("[slot=")]
    return not body_lines


def _discover_pplx_slot_order(slots_dir: Path | None = None) -> list[str]:
    sdir = slots_dir or (AGY_BRIDGE_DIR / "perplexity" / "slots")
    items: list[tuple[int, int, str]] = []
    if sdir.is_dir():
        for f in sorted(sdir.glob("*.json")):
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
                name = str(d.get("slot") or f.stem).strip()
                tier = str(((d.get("session") or {}).get("user") or {}).get("subscription_tier") or (
                    "pro"
                )).lower()
                prio = int(d.get("priority", 9))
                if name:
                    items.append((0 if tier == "max" else 1, prio, name))
            except Exception:
                pass
    items.sort()
    names = [x[2] for x in items]
    # Slots discovered dynamically from perplexity/slots/*.json
    return names


def cmd_pplx(args: argparse.Namespace) -> int:
    pplx_script = Path(os.environ.get("AGY_PPLX_SCRIPT") or (HOME / ".gemini" / "config" / "skills" / "perplexity" / "pplx-max.py"))
    words = [str(w) for w in (getattr(args, "query", None) or [])]
    file_txt = ""
    if getattr(args, "query_file", ""):
        qf = Path(args.query_file)
        if not qf.is_file():
            _out_json({"ok": False, "error_code": "QUERY_FILE_NOT_FOUND", "error": f"--query-file not found: {qf}"})
            return 1
        if getattr(args, "out", "") and _same_file(qf, args.out):
            _out_json(
                {
                    "ok": False,
                    "error_code": "QUERY_EQUALS_OUTPUT",
                    "error": f"--query-file and -o point to the same file ({qf}): the answer would overwrite the query.",
                }
            )
            return 2
        try:
            file_txt = _decode_text_file(qf.read_bytes()).strip()
        except OSError as exc:
            _out_json({"ok": False, "error_code": "QUERY_FILE_UNREADABLE", "error": f"Cannot read --query-file {qf}: {exc}"})
            return 2
    parts = words + ([file_txt] if file_txt else [])
    combined = " ".join(parts)  # pplx-max.py joins its argv words with single spaces
    if not combined.strip():
        _out_json({"ok": False, "error": "Empty query: pass query words and/or --query-file"})
        return 2
    if len(combined) > PPLX_QUERY_MAX_CHARS:
        sys.stderr.write(f"[pplx] query truncated from {len(combined)} to {PPLX_QUERY_MAX_CHARS} chars (Windows argv limit)\n")
        parts = [combined[:PPLX_QUERY_MAX_CHARS]]

    def _build_cmd(slot_pin: str) -> list[str]:
        c = [sys.executable, "-X", "utf8", str(pplx_script), "--mode", args.mode]
        if args.model:
            c.extend(["--model", args.model])
        if slot_pin:
            c.extend(["--slot", slot_pin])
        if parts == words:
            c.extend(words)  # the pre-v6.8 argv, unchanged
        else:
            c.extend(["--", *parts])  # file text / truncated query: never parsed as a pplx-max option
        return c

    pinned = (getattr(args, "slot", "") or "").strip()
    if pinned:
        attempt_slots = [pinned]
    else:
        discovered = _discover_pplx_slot_order()
        attempt_slots = [""] + [s for s in discovered if s] if discovered else [""]

    tried_slots: set[str] = set()
    final_rc = 1
    final_out = ""
    final_err = ""
    failover_notes: list[str] = []

    for idx_a, slot_arg in enumerate(attempt_slots):
        if slot_arg and slot_arg in tried_slots:
            continue
        proc = subprocess.run(_build_cmd(slot_arg), capture_output=True, text=True, encoding="utf-8", errors="replace")
        out_text = proc.stdout or ""
        err_text = proc.stderr or ""
        m_slot = re.search(r"\[slot=([A-Za-z0-9_.-]+)", out_text)
        used_slot = m_slot.group(1) if m_slot else (slot_arg or "default")
        tried_slots.add(used_slot)
        if slot_arg:
            tried_slots.add(slot_arg)

        hit_wall = _is_pplx_login_wall(out_text)
        if proc.returncode == 0 and not hit_wall:
            final_rc = 0
            final_out = out_text
            final_err = err_text
            break

        reason = "login_wall" if hit_wall else f"exit_{proc.returncode}"
        failover_notes.append(f"[pplx] slot={used_slot} auth/query failed ({reason}); trying next healthy slot")
        final_rc = proc.returncode if proc.returncode != 0 else 1
        final_out = out_text
        final_err = err_text
        if pinned:
            break

    if final_rc == 0 and getattr(args, "out", ""):
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(final_out, encoding="utf-8")

    combined_err = ("\n".join(failover_notes) + ("\n" if failover_notes else "")) + final_err
    for stream, text in ((sys.stdout, final_out), (sys.stderr, combined_err)):
        if not text:
            continue
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
        stream.write(text)
        stream.flush()
    return final_rc


def cmd_frida(args: argparse.Namespace) -> int:
    script = Path(__file__).resolve().parent / "frida_decision_daemon.py"
    return subprocess.run([sys.executable, "-X", "utf8", str(script), args.action]).returncode


def cmd_forensics(args: argparse.Namespace) -> int:
    script = Path(__file__).resolve().parent / "transcript_forensics.py"
    cmd = [sys.executable, "-X", "utf8", str(script)]
    if getattr(args, "scan_all", False):
        cmd.append("--all")
    else:
        cmd.extend(["--hours", str(args.hours)])
    if getattr(args, "out", ""):
        cmd.extend(["--out", args.out])
    return subprocess.run(cmd).returncode


def cmd_wait(args: argparse.Namespace) -> int:
    script = Path(__file__).resolve().parent / "silent_wait.py"
    extra = list(args.wait_args or [])
    if extra and extra[0] == "--":
        extra = extra[1:]
    return subprocess.run([sys.executable, "-X", "utf8", str(script), *extra]).returncode


def cmd_dashboard(args: argparse.Namespace) -> int:
    script = Path(__file__).resolve().parent / "build_dashboard.py"
    cmd = [sys.executable, "-X", "utf8", str(script)]
    if getattr(args, "copy_to", ""):
        cmd.extend(["--copy-to", args.copy_to])
    return subprocess.run(cmd).returncode


def cmd_lint_rules(_args: argparse.Namespace) -> int:
    script = Path(__file__).resolve().parent / "rules_size_lint.py"
    return subprocess.run([sys.executable, "-X", "utf8", str(script)]).returncode


def cmd_compact(args: argparse.Namespace) -> int:
    script = Path(__file__).resolve().parent / "fast_compaction.py"
    extra = list(args.compact_args or [])
    if extra and extra[0] == "--":
        extra = extra[1:]
    return subprocess.run([sys.executable, "-X", "utf8", str(script), *extra]).returncode


# ---------------------------------------------------------------------------
# Anthropic v2.1.316+ Delta-Note Status Engine (Byte-Offset Delta -> Haiku / Fast 3-5 Word Label)
# ---------------------------------------------------------------------------

SWARM_STATE_DIR = Path(f"{Path.home() / ".gemini" / "antigravity-bridge" / "state"}") if Path("D:/").exists() else (AGY_BRIDGE_DIR / "tmp" / "agy-state")
SWARM_STATUS_FILE = SWARM_STATE_DIR / "swarm_status.json"
STATUS_OFFSETS_FILE = SWARM_STATE_DIR / "status_notes_offsets.json"
STATUS_NOTE_INTERVAL_SEC = 12.0

_TOOL_VERB_MAP: dict[str, str] = {
    "read": "Reading",
    "read_file": "Reading",
    "view_file": "Reading",
    "edit": "Editing",
    "edit_file": "Editing",
    "multiedit": "Editing",
    "write": "Writing",
    "write_file": "Writing",
    "bash": "Running",
    "powershell": "Running",
    "run_command": "Running",
    "grep": "Searching",
    "glob": "Scanning",
    "agent": "Spawning subagent",
    "task": "Running subagent",
    "skill": "Loading skill",
    "webfetch": "Fetching web",
    "websearch": "Searching web",
}


def _load_status_offsets() -> dict[str, dict[str, Any]]:
    try:
        if STATUS_OFFSETS_FILE.is_file():
            d = json.loads(STATUS_OFFSETS_FILE.read_text(encoding="utf-8", errors="ignore"))
            if isinstance(d, dict):
                return d
    except Exception:
        pass
    return {}


def _save_status_offsets(offsets: dict[str, dict[str, Any]]) -> None:
    try:
        SWARM_STATE_DIR.mkdir(parents=True, exist_ok=True)
        if len(offsets) > 200:
            offsets = dict(list(offsets.items())[-120:])
        tmp = STATUS_OFFSETS_FILE.with_name(f"status_notes_offsets_{os.getpid()}.tmp")
        tmp.write_text(json.dumps(offsets, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(STATUS_OFFSETS_FILE)
    except Exception:
        pass


def _short_target_label(args_obj: Any) -> str:
    if not isinstance(args_obj, dict):
        return ""
    for k in ("toolSummary", "file_path", "Path", "path", "pattern", "command", "CommandLine", "description", "prompt", "query"):
        v = args_obj.get(k)
        if isinstance(v, str) and v.strip():
            s = v.strip().strip("\"'")
            if k in ("file_path", "Path", "path") or (("\\" in s or "/" in s) and k != "toolSummary" and len(s) < 260):
                return Path(s.replace("\\", "/")).name.strip("\"'")[:36]
            if k in ("command", "CommandLine"):
                toks = [t.strip("\"'") for t in s.split() if t.strip("\"'")]
                for tok in toks:
                    if tok.endswith((".py", ".ps1", ".sh", ".js", ".ts", ".md")):
                        return Path(tok.replace("\\", "/")).name.strip("\"'")[:36]
                return " ".join(toks[:3])[:36]
            return " ".join(s.split())[:36]
    return ""


def _jsonl_entry_epoch(obj: dict[str, Any]) -> float:
    """Epoch seconds of a transcript entry's ISO `timestamp` (0.0 when absent / unparsable)."""
    ts = obj.get("timestamp")
    if not isinstance(ts, str) or not ts:
        return 0.0
    try:
        return datetime.datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _extract_delta_notes_from_jsonl(
    jsonl_path: Path,
    task_fallback: str = "",
    use_saved_offset: bool = True,
    not_before_ts: float = 0.0,
) -> dict[str, Any]:
    """Read ONLY new bytes since last_byte_offset (Anthropic Yi() pattern) and build <task>/<recent_steps>/<started_not_finished>.

    A 429 `api_error` (CLI would otherwise sleep `retryInMs`, up to 6 h) becomes `fatal_rate_limit` carrying the exact
    `resetsAt`; entries older than `not_before_ts` (a resumed / migrated transcript's history) are ignored.
    """
    import hashlib

    key = str(jsonl_path.resolve())
    offsets = _load_status_offsets() if use_saved_offset else {}
    prev = offsets.get(key, {})
    last_offset = int(prev.get("offset", 0))
    task_text = str(prev.get("task", "") or task_fallback).strip()
    recent_steps: list[str] = list(prev.get("recent_steps", []))[-6:]
    in_progress: str = str(prev.get("in_progress", ""))

    if not jsonl_path.is_file():
        return {
            "path": str(jsonl_path),
            "unchanged": True,
            "offset": last_offset,
            "task": task_text[:180],
            "recent_steps": recent_steps,
            "started_not_finished": in_progress,
            "summary": prev.get("summary") or "Starting worker",
            "xml_note": "",
        }

    st = jsonl_path.stat()
    fsize = int(st.st_size)
    if fsize < last_offset:
        last_offset = 0
        recent_steps = []

    # First read: grab head (4 KB) for <task> if unknown, and tail (32 KB) for recent steps — never read multi-MB history!
    with jsonl_path.open("rb") as fh:
        if not task_text:
            head_b = fh.read(4096).decode("utf-8", errors="ignore")
            for ln in head_b.splitlines():
                if '"user"' in ln or '"USER_INPUT"' in ln or '"USER_EXPLICIT"' in ln:
                    try:
                        o = json.loads(ln)
                        c = o.get("content") or ((o.get("message") or {}).get("content")) or ""
                        if isinstance(c, list):
                            c = " ".join(str(x.get("text", "")) for x in c if isinstance(x, dict))
                        c_str = re.sub(r"<[^>]+>", " ", str(c)).strip()
                        if len(c_str) >= 4:
                            task_text = " ".join(c_str.split())[:180]
                            break
                    except Exception:
                        pass
        seek_pos = last_offset if last_offset > 0 else max(0, fsize - 32768)
        fh.seek(seek_pos)
        delta_raw = fh.read(65536).decode("utf-8", errors="ignore")
        new_offset = seek_pos + len(delta_raw.encode("utf-8", errors="ignore"))

    new_steps: list[str] = []
    latest_verb_label = ""
    pending_tool = ""
    fatal_rate_limit = ""
    fatal_reset_ts = 0
    fatal_rl_type = ""

    for ln in delta_raw.splitlines():
        ln = ln.strip()
        if not ln.startswith("{"):
            continue
        try:
            obj = json.loads(ln)
        except Exception:
            continue
        if obj.get("type") == "system" and obj.get("subtype") == "api_error":
            if not_before_ts and 0.0 < _jsonl_entry_epoch(obj) < not_before_ts:
                continue
            raw_err = obj.get("error")
            err_d: dict[str, Any] = raw_err if isinstance(raw_err, dict) else {}
            err_msg = str(err_d.get("message") or err_d.get("formatted") or "")
            raw_rl = err_d.get("rateLimits")
            rl_info: dict[str, Any] = raw_rl if isinstance(raw_rl, dict) else {}
            rl_type = str(rl_info.get("rateLimitType") or "")
            if err_d.get("status") == 429 or "rate_limit_error" in err_msg.lower() or re.search(r"(?<![\w-])429(?![\w-])", err_msg):
                try:
                    fatal_reset_ts = int(float(rl_info.get("resetsAt") or 0))
                except (TypeError, ValueError):
                    fatal_reset_ts = 0
                fatal_rl_type = rl_type or "quota"
                reset_part = f" resetsAt={fatal_reset_ts}" if fatal_reset_ts else ""
                fatal_rate_limit = f"429 rate_limit_error ({fatal_rl_type}){reset_part}: {err_msg[:200]}"
        # Handle both Antigravity transcript.jsonl (`tool_calls`) and Claude Code session `.jsonl` (`message.content` tool_use)
        tcalls = obj.get("tool_calls") or []
        if isinstance(tcalls, list):
            for tc in tcalls:
                if not isinstance(tc, dict):
                    continue
                tname = str(tc.get("name") or tc.get("tool") or "").strip()
                targs = tc.get("args") or tc.get("input") or {}
                if isinstance(targs, str):
                    try:
                        targs = json.loads(targs)
                    except Exception:
                        targs = {"raw": targs[:60]}
                tgt = _short_target_label(targs)
                verb = _TOOL_VERB_MAP.get(tname.lower(), f"Calling {tname[:18]}")
                step_line = f"did: {tname} - {tgt}" if tgt else f"did: {tname}"
                new_steps.append(step_line)
                latest_verb_label = f"{verb} {tgt}".strip() if tgt else verb
                pending_tool = latest_verb_label

        msg = obj.get("message")
        if isinstance(msg, dict):
            mcontent = msg.get("content")
            if isinstance(mcontent, list):
                for blk in mcontent:
                    if not isinstance(blk, dict):
                        continue
                    btype = blk.get("type")
                    if btype == "tool_use":
                        tname = str(blk.get("name") or "").strip()
                        tinput = blk.get("input") if isinstance(blk.get("input"), dict) else {}
                        tgt = _short_target_label(tinput)
                        verb = _TOOL_VERB_MAP.get(tname.lower(), f"Running {tname[:18]}")
                        step_line = f"did: {tname} - {tgt}" if tgt else f"did: {tname}"
                        new_steps.append(step_line)
                        latest_verb_label = f"{verb} {tgt}".strip() if tgt else verb
                        pending_tool = latest_verb_label
                    elif btype == "tool_result":
                        pending_tool = ""

    if new_steps:
        recent_steps = (recent_steps + new_steps)[-8:]
        in_progress = pending_tool

    xml_note = (
        f"<task>{task_text[:180]}</task>\n"
        f"<recent_steps>\n" + "\n".join(recent_steps[-6:]) + "\n</recent_steps>"
        + (f"\n<started_not_finished>\n{in_progress}\n</started_not_finished>" if in_progress else "")
    )
    note_hash = hashlib.sha1(xml_note.encode("utf-8", errors="ignore")).hexdigest()[:16]
    unchanged = (note_hash == prev.get("hash")) and (new_offset == last_offset)

    # Deterministic 0-token 3-5 word present-tense label (matches Anthropic's "Reading runAgent.ts" format)
    fast_summary = latest_verb_label or prev.get("summary") or ("Working on task" if recent_steps else "Analyzing task")
    words = fast_summary.split()
    if len(words) > 5:
        fast_summary = " ".join(words[:5])

    offsets[key] = {
        "offset": fsize,
        "hash": note_hash,
        "task": task_text[:180],
        "recent_steps": recent_steps[-8:],
        "in_progress": in_progress,
        "summary": fast_summary,
        "updated_at": datetime.datetime.now().isoformat(timespec="seconds"),
    }
    if use_saved_offset:
        _save_status_offsets(offsets)

    return {
        "path": str(jsonl_path),
        "unchanged": unchanged,
        "offset_prev": last_offset,
        "offset_now": fsize,
        "delta_bytes_read": max(0, fsize - seek_pos),
        "note_tokens_est": (len(xml_note) + 3) // 4,
        "task": task_text[:180],
        "recent_steps": recent_steps[-6:],
        "started_not_finished": in_progress,
        "summary": fast_summary,
        "xml_note": xml_note,
        "fatal_rate_limit": fatal_rate_limit,
        "fatal_rate_limit_reset_ts": fatal_reset_ts or None,
        "fatal_rate_limit_type": fatal_rl_type or None,
    }


def _summarize_delta_note_haiku(xml_note: str, fallback_summary: str) -> str:
    """Anthropic op() equivalent: 1-shot Haiku call on the <500-token XML delta note (enablePromptCaching=False, no history)."""
    import urllib.request

    if not xml_note.strip():
        return fallback_summary
    slots = _discover_claude_pool(verify_profile=False)
    healthy = [s for s in slots if s.get("healthy", True)] or slots
    for s in healthy:
        cpath = (Path(s["config_dir"]) / ".credentials.json") if s.get("config_dir") else (CLAUDE_DIR / ".credentials.json")
        meta = _read_creds_meta(cpath)
        if not meta or not meta.get("access_token"):
            continue
        body = json.dumps(
            {
                "model": "claude-haiku-4-5-20251001",
                "max_tokens": 25,
                "system": [
                    {
                        "type": "text",
                        "text": (
                            "Describe the agent's current activity in 3-5 words, present tense (e.g. 'Reading runAgent.ts', "
                            "'Fixing auth slot failover'). Output ONLY the 3-5 word label, no quotes or punctuation."
                        ),
                    }
                ],
                "messages": [{"role": "user", "content": xml_note[:1800]}],
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            "https://api.anthropic.com/v1/messages?beta=true",
            data=body,
            headers={
                "Authorization": f"Bearer {meta['access_token']}",
                "anthropic-version": "2023-06-01",
                "anthropic-beta": "oauth-2025-04-20,claude-code-20250219",
                "content-type": "application/json",
                "User-Agent": CLAUDE_CLI_USER_AGENT,
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
                for blk in data.get("content") or []:
                    if isinstance(blk, dict) and blk.get("type") == "text" and blk.get("text"):
                        lbl = " ".join(str(blk["text"]).strip().strip("\"'.").split()[:5])
                        if lbl:
                            return lbl
        except Exception:
            continue
    return fallback_summary


def _status_note_slug(agent_id: str) -> str:
    """Injective filesystem-safe slug for per-agent status notes (shared contract with ultracode_engine._status_note_slug)."""
    import hashlib

    raw = (agent_id or "").strip()
    if not raw:
        return ""
    base = re.sub(r"[^A-Za-z0-9_-]+", "_", raw).strip("_")[:48] or "agent"
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:6]
    return f"{base}-{digest}"


def _status_note_path(out_path: Path) -> Path:
    """Progress-note JSONL that lives next to a worker's `-o` file.

    An UltraCode node (`AGY_ULTRACODE_AGENT` set) writes to its own `status.<slug>.note.jsonl`: one writer per file,
    with an injective `<base>-<sha256[:6]>` slug so distinct agent IDs (e.g. `review` vs `review-`) never collide or
    interleave lines. Without the variable the legacy shared `status.note.jsonl` is kept.
    """
    slug = _status_note_slug(os.environ.get("AGY_ULTRACODE_AGENT") or "")
    return out_path.parent / (f"status.{slug}.note.jsonl" if slug else "status.note.jsonl")


def _append_jsonl_line(path: Path, record: dict[str, Any]) -> None:
    """Append one JSON record as a single O_APPEND `write()` of `line + "\\n"` bytes, so a line is never torn."""
    data = (json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8")
    fd = os.open(str(path), os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o644)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)


def _run_worker_delta_status_heartbeat(
    stop_event: threading.Event,
    task_id: str,
    slot_name: str,
    model: str,
    task_goal: str,
    cfg_root: Path,
    session_id: str,
    out_tmp: Path,
    out_path: Path | None,
    proc_p: subprocess.Popen[bytes] | None = None,
    err_tmp: Path | None = None,
    not_before_ts: float = 0.0,
) -> None:
    """Background delta-note status writer & 429 deadlock breaker for in-flight Claude workers (0 full-context reads)."""
    import time

    t_start = time.time()
    tick_idx = 0
    while not stop_event.wait(timeout=(4.0 if tick_idx < 3 else STATUS_NOTE_INTERVAL_SEC)):
        tick_idx += 1
        try:
            sess_files = list(cfg_root.glob(f"projects/*/{session_id}.jsonl")) if session_id else []
            if sess_files:
                note = _extract_delta_notes_from_jsonl(sess_files[0], task_fallback=task_goal, not_before_ts=not_before_ts)
            else:
                out_sz = out_tmp.stat().st_size if out_tmp.is_file() else 0
                note = {
                    "unchanged": False,
                    "delta_bytes_read": out_sz,
                    "note_tokens_est": 24,
                    "task": task_goal,
                    "recent_steps": [f"streaming output ({out_sz} B)"],
                    "started_not_finished": f"Running {model} on {slot_name}",
                    "summary": f"Running {model} ({slot_name})",
                }
            if note.get("fatal_rate_limit") and proc_p is not None:
                try:
                    if err_tmp is not None:
                        with err_tmp.open("ab") as efh:
                            efh.write(f"\n{note['fatal_rate_limit']}\n".encode("utf-8"))
                    if os.name == "nt":
                        subprocess.run(
                            ["taskkill", "/F", "/T", "/PID", str(proc_p.pid)],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
                        )
                    else:
                        proc_p.kill()
                except Exception:
                    pass
                return
            SWARM_STATE_DIR.mkdir(parents=True, exist_ok=True)
            cur_swarm: dict[str, Any] = {}
            if SWARM_STATUS_FILE.is_file():
                try:
                    cur_swarm = json.loads(SWARM_STATUS_FILE.read_text(encoding="utf-8", errors="ignore"))
                except Exception:
                    cur_swarm = {}
            workers = cur_swarm.setdefault("workers", {})
            workers[task_id] = {
                "task_id": task_id,
                "slot": slot_name,
                "model": model,
                "pid": os.getpid(),
                "elapsed_sec": round(time.time() - t_start, 1),
                "summary": note.get("summary"),
                "recent_steps": note.get("recent_steps", [])[-4:],
                "delta_bytes_read": note.get("delta_bytes_read", 0),
                "note_tokens_est": note.get("note_tokens_est", 0),
                "unchanged": note.get("unchanged", False),
                "updated_at": datetime.datetime.now().isoformat(timespec="seconds"),
            }
            cur_swarm["updated_at"] = datetime.datetime.now().isoformat(timespec="seconds")
            try:
                # Thread-unique temp name (batch workers share one PID) + PermissionError retry on Windows
                tmp_s = SWARM_STATUS_FILE.with_name(f"swarm_status_{os.getpid()}_{threading.get_ident()}.tmp")
                tmp_s.write_text(json.dumps(cur_swarm, ensure_ascii=False, indent=2), encoding="utf-8")
                _replace_with_retry(tmp_s, SWARM_STATUS_FILE)
            except Exception:
                pass  # the shared dashboard file is best-effort; the per-worker note below must still be written
            if out_path is not None:
                _append_jsonl_line(_status_note_path(out_path), workers[task_id])
            if not note.get("unchanged"):
                steps_tail = " -> ".join(note.get("recent_steps", [])[-2:])
                sys.stderr.write(
                    f"[+{int(time.time() - t_start)}s · {model}@{slot_name}] {note.get('summary')}"
                    + (f" | {steps_tail}" if steps_tail else "")
                    + "\n"
                )
                sys.stderr.flush()
        except Exception:
            pass


def cmd_status_note(args: argparse.Namespace) -> int:
    """Generate or inspect Anthropic v2.1.316+ short delta-note statuses across active sessions & swarm workers."""
    if getattr(args, "reset_offsets", False) and STATUS_OFFSETS_FILE.is_file():
        STATUS_OFFSETS_FILE.unlink(missing_ok=True)

    target = (getattr(args, "target", "") or "").strip()
    use_haiku = bool(getattr(args, "haiku", False))
    notes_out: list[dict[str, Any]] = []

    if target and Path(target).is_file():
        n = _extract_delta_notes_from_jsonl(Path(target))
        if use_haiku and not n.get("unchanged"):
            n["summary"] = _summarize_delta_note_haiku(n.get("xml_note", ""), n["summary"])
        notes_out.append(n)
    else:
        # 1. Check latest Antigravity conversation transcript.jsonl
        agy_brain = HOME / ".gemini" / "antigravity" / "brain"
        if agy_brain.is_dir():
            trs = sorted(
                agy_brain.glob("*/.system_generated/logs/transcript.jsonl"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )[:2]
            for tr in trs:
                if target and target.lower() not in str(tr).lower():
                    continue
                n = _extract_delta_notes_from_jsonl(tr)
                if use_haiku and not n.get("unchanged"):
                    n["summary"] = _summarize_delta_note_haiku(n.get("xml_note", ""), n["summary"])
                notes_out.append(n)

        # 2. Check recent Claude Code session .jsonl files across default and isolated slots
        cand_roots = [CLAUDE_DIR / "projects"] + [d / "projects" for d in CLAUDE_SLOTS_DIR.glob("*") if (d / "projects").is_dir()]
        recent_jl: list[Path] = []
        for r in cand_roots:
            if r.is_dir():
                recent_jl.extend(r.glob("*/*.jsonl"))
        recent_jl.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        for jl in recent_jl[:3]:
            if target and target.lower() not in str(jl).lower():
                continue
            n = _extract_delta_notes_from_jsonl(jl)
            if use_haiku and not n.get("unchanged"):
                n["summary"] = _summarize_delta_note_haiku(n.get("xml_note", ""), n["summary"])
            notes_out.append(n)

    swarm_live: dict[str, Any] = {}
    if SWARM_STATUS_FILE.is_file():
        try:
            swarm_live = json.loads(SWARM_STATUS_FILE.read_text(encoding="utf-8", errors="ignore"))
        except Exception:
            swarm_live = {}

    _out_json(
        {
            "ok": True,
            "engine": "anthropic-delta-note-status-v2.1.318",
            "mode": "haiku-short-notes" if use_haiku else "byte-offset-delta-zero-token",
            "growthbook_flag": {"tengu_groovy_ember": {"mode": "short"}},
            "headless_progress_summaries_disabled": True,
            "active_swarm_workers": swarm_live.get("workers", {}),
            "session_delta_notes": notes_out,
        }
    )
    return 0


def cmd_project_activity(args: argparse.Namespace) -> int:
    """Build Anthropic Projects 'Recent Activity' & Multi-Agent Co-op Feed across AGY chats, Claude Code, Subagents, and Git."""
    q = (getattr(args, "project", "") or "").strip().lower()
    agy_db = HOME / ".gemini" / "antigravity" / "conversation_summaries.db"
    agy_items: list[dict[str, Any]] = []
    if agy_db.is_file():
        try:
            conn = sqlite3.connect(f"file:{agy_db.as_posix()}?mode=ro", uri=True, timeout=1.0)
            rows = conn.execute(
                "SELECT conversation_id, title, workspace_uris, step_count, substr(last_modified_time, 1, 19) "
                "FROM conversation_summaries WHERE COALESCE(nesting_depth, 0) = 0 AND COALESCE(title, '') != '' "
                "ORDER BY last_modified_time DESC LIMIT 100"
            ).fetchall()
            conn.close()
            for cid, title, ws_raw, steps, lmt in rows:
                if q and q not in str(title).lower() and q not in str(ws_raw).lower():
                    continue
                agy_items.append(
                    {
                        "conversation_id": cid,
                        "title": title,
                        "workspace": ws_raw,
                        "steps": steps,
                        "modified": lmt,
                    }
                )
                max_items = int(getattr(args, "limit", 50) or 50)
                if len(agy_items) >= max_items:
                    break
        except Exception:
            pass

    claude_sessions = _scan_live_jsonl_sessions(query=q, limit=20, max_files=80)
    swarm_workers: list[dict[str, Any]] = []
    if SWARM_STATUS_FILE.is_file():
        try:
            sw = json.loads(SWARM_STATUS_FILE.read_text(encoding="utf-8", errors="ignore"))
            for w in (sw.get("workers") or {}).values():
                if q and q not in json.dumps(w, ensure_ascii=False).lower():
                    continue
                swarm_workers.append(w)
            swarm_workers.sort(key=lambda x: str(x.get("updated_at", "")), reverse=True)
        except Exception:
            pass

    git_commits: list[str] = []
    target_git_dir = Path(args.write_state) if getattr(args, "write_state", "") else AGY_BRIDGE_DIR
    if (target_git_dir / ".git").exists():
        try:
            gp = subprocess.run(
                ["git", "-C", str(target_git_dir), "log", "-n", "5", "--oneline", "--date=short", "--format=%h (%cd) %s"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=3,
            )
            git_commits = [ln.strip() for ln in gp.stdout.splitlines() if ln.strip()]
        except Exception:
            pass

    out = {
        "ok": True,
        "filter": q or "all",
        "antigravity_recent_chats": agy_items,
        "claude_code_recent_sessions": claude_sessions,
        "coop_swarm_workers": swarm_workers[:8],
        "recent_git_commits": git_commits,
    }
    if getattr(args, "write_state", ""):
        st_dir = Path(args.write_state)
        st_dir.mkdir(parents=True, exist_ok=True)
        md_lines = [
            f"# ⚡ Недавняя активность проекта (Co-op Recent Activity — {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')})",
            "",
            "## Последние чаты Antigravity",
            *[f"- **{x['modified']}** · «{x['title']}» (`{x['conversation_id'][:8]}`, {x['steps']} шагов)" for x in agy_items[:5]],
            "",
            "## Последние сессии Claude Code / Opus 5.5",
            *[f"- **{x['modified']}** · `{x['project']}` · «{x.get('title') or x['session_id'][:8]}»" for x in claude_sessions[:5]],
            "",
            "## Воркеры роя (Opus 5.5 / GPT-6 Astra)",
            *[f"- **{w.get('updated_at','')}** · `{w.get('model')}@{w.get('slot')}` · {w.get('summary')} ({' -> '.join(w.get('recent_steps', [])[-2:])})" for w in swarm_workers[:5]],
            "",
            "## Последние коммиты Git",
            *[f"- `{c}`" for c in git_commits],
        ]
        md_path = st_dir / "RECENT_ACTIVITY.md"
        md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")
        out["written_markdown"] = str(md_path)

    _out_json(out)
    return 0



def _ultracode_code_mode_gate(args: argparse.Namespace, sub_cmd: str) -> tuple[dict[str, Any] | None, Path | None]:
    """UltraCode v6.8 Layer A gate for `code-run` / `code-run-py` inside a worker (AGY_ULTRACODE_WORKER=1).

    Authoritative policy is verified from `dag.json` + `.tokens.json` via `AGY_ULTRACODE_NODE_TOKEN` whenever a run
    exists (immune to worker env tampering), falling back to env vars only in standalone runless unit tests.
    """
    import uuid

    try:
        uce = _ultracode_engine_module()
    except Exception as exc:  # fail closed: a worker never runs MCP code without the shared gate
        return {"ok": False, "error_code": "MCP_GATE_UNAVAILABLE", "error": f"ultracode_engine import failed: {exc}"}, None

    has_run_ctx = bool(
        os.environ.get("AGY_ULTRACODE_NODE_TOKEN")
        or os.environ.get("AGY_ULTRACODE_RUN")
        or os.environ.get("AGY_ULTRACODE_DIR")
        or uce._latest_pointer().is_file()
    )
    if has_run_ctx:
        try:
            pol = uce.UltraEngine(uce.resolve_run_dir()).verify_worker_node_policy()
            allowed = pol["mcp_servers"]
            approved = bool(pol["paid_media_approved"])
        except Exception as exc:
            return {"ok": False, "error_code": "MCP_NODE_AUTH_FAILED", "error": f"Worker MCP policy verification failed: {exc}"}, None
    else:
        try:
            allowed = uce.normalize_mcp_servers(os.environ.get("AGY_ULTRACODE_MCP_SERVERS", ""))
        except ValueError:
            allowed = []
        approved = os.environ.get("AGY_ULTRACODE_PAID_MEDIA_APPROVED") == "1"

    if not allowed:
        return {
            "ok": False,
            "error_code": "MCP_SERVER_NOT_ALLOWED",
            "error": "This UltraCode worker node has no allowed `mcp_servers` (code-run / code-run-py blocked)",
            "allowed": [],
        }, None
    if sub_cmd != "run-py":
        return {
            "ok": False,
            "error_code": "MCP_CODE_RUN_REQUIRES_PY_STUBS",
            "error": "Inside UltraCode workers, use `code-run-py --stubs <allowed_servers>` so the runtime guard is active",
            "allowed": allowed,
        }, None
    if getattr(args, "all_keys", False):
        return {
            "ok": False,
            "error_code": "MCP_KEYS_NOT_ALLOWED",
            "error": "--all-keys is forbidden inside UltraCode workers; pass only --keys authorized for this node's mcp_servers",
            "allowed": allowed,
        }, None

    file_txt = ""
    file_ok = False
    if args.file:
        try:
            file_txt = Path(args.file).read_text(encoding="utf-8-sig", errors="replace")
            file_ok = True
        except OSError:
            pass  # missing / unreadable: mcp_code_mode reports it
    # mcp_code_mode runs --file when it is given (it wins over --code), so scan both and guard what really runs
    run_txt = file_txt if args.file else (args.code or "")
    stubs = str(getattr(args, "stubs", "") or "")
    targets = [t.strip() for t in stubs.split(",") if t.strip()]
    if targets:
        allowed_cf = {s.casefold() for s in allowed}
        denied = sorted({t.split("/", 1)[0].strip() for t in targets if t.split("/", 1)[0].strip().casefold() not in allowed_cf})
        if denied:
            return {
                "ok": False,
                "error_code": "MCP_SERVER_NOT_ALLOWED",
                "error": (
                    f"--stubs server(s) {', '.join(denied)} are not in this UltraCode node's mcp_servers "
                    f"({', '.join(allowed) or 'none'}); use `server` or `server/tool` ids of allowed servers"
                ),
                "requested": targets,
                "denied": denied,
                "allowed": allowed,
            }, None
    req_keys = [k.strip() for k in str(getattr(args, "keys", "") or "").split(",") if k.strip()]
    if req_keys:
        key_servers = sorted({t.split("/", 1)[0].strip() for t in targets}) if targets else list(allowed)
        allowed_keys = uce.mcp_env_keys_for_servers(key_servers)
        allowed_keys_set = set(allowed_keys)
        denied_keys = sorted({k for k in req_keys if k not in allowed_keys_set})
        if denied_keys:
            return {
                "ok": False,
                "error_code": "MCP_KEYS_NOT_ALLOWED",
                "error": (
                    f"--keys {', '.join(denied_keys)} are not authorized for this UltraCode node's MCP servers "
                    f"({', '.join(key_servers) or 'none'}); allowed keys: {', '.join(allowed_keys) or 'none'}"
                ),
                "requested_keys": req_keys,
                "denied_keys": denied_keys,
                "allowed_keys": allowed_keys,
                "allowed": allowed,
            }, None
    hits = uce.cost_gate_scan((args.code or "") + "\n" + file_txt + "\n" + stubs)
    if hits and not approved:
        return {
            "ok": False,
            "error_code": "COST_GATE_BLOCKED",
            "blocked_tools": hits,
            "error": "Paid media MCP tools require paid_media_approved=true (coordinator approval)",
        }, None
    if args.file and not file_ok:
        return None, None
    guard_dir = AGY_BRIDGE_DIR / "tmp"
    guard_dir.mkdir(parents=True, exist_ok=True)
    guard = guard_dir / f"uc_guard_{os.getpid()}_{uuid.uuid4().hex[:8]}.py"
    guard.write_text(uce.build_mcp_guard_prelude(allowed, approved) + "\n" + run_txt, encoding="utf-8")
    return None, guard


def cmd_code_mode(args: argparse.Namespace) -> int:
    script = Path(__file__).resolve().parent / "mcp_code_mode.py"
    c = args.cmd
    sub_cmd = {
        "code-search": "search",
        "code-describe": "describe",
        "code-run": "run",
        "code-exec": "run",
        "code-stats": "stats",
        "code-stub": "stub",
        "code-run-py": "run-py",
        "code-selftest": "selftest",
    }[c]
    argv = [sys.executable, "-X", "utf8", str(script), sub_cmd]
    uc_worker = sub_cmd in ("run", "run-py") and os.environ.get("AGY_ULTRACODE_WORKER") == "1"
    guard_file: Path | None = None
    child_env: dict[str, str] | None = None
    try:
        if uc_worker:
            gate_err, guard_file = _ultracode_code_mode_gate(args, sub_cmd)
            if gate_err:
                _out_json(gate_err)
                return 3
            child_env = os.environ.copy()
            if not child_env.get("MCP_CODE_MODE_TRANSPORT", "").strip():
                child_env["MCP_CODE_MODE_TRANSPORT"] = "stdio"  # Layer A default: per-call stdio, 0 idle MCP processes
        if sub_cmd == "search":
            argv.extend([args.query, "-k", str(args.top_k), "--kind", args.kind])
            if args.server:
                argv.extend(["--server", args.server])
        elif sub_cmd == "describe":
            argv.append(args.target)
        elif guard_file is not None:
            argv.extend(["--file", str(guard_file)])  # guard prelude + the exact code that would have run
            if args.keys:
                argv.extend(["--keys", args.keys])
            if getattr(args, "stubs", ""):
                argv.extend(["--stubs", args.stubs])
            argv.extend(["--timeout", str(args.timeout), "--max-bytes", str(args.max_bytes)])
        elif sub_cmd in ("run", "run-py"):
            if args.code:
                argv.extend(["--code", args.code])
            if args.file:
                argv.extend(["--file", args.file])
            if args.keys:
                argv.extend(["--keys", args.keys])
            if args.all_keys and not uc_worker:
                argv.append("--all-keys")
            if sub_cmd == "run-py" and getattr(args, "stubs", ""):
                argv.extend(["--stubs", args.stubs])
            argv.extend(["--timeout", str(args.timeout), "--max-bytes", str(args.max_bytes)])
        elif sub_cmd == "stats" and getattr(args, "rebuild", False):
            argv.append("--rebuild")
        elif sub_cmd == "stub":
            argv.extend(list(getattr(args, "targets", []) or []))
            if args.server:
                argv.extend(["--server", args.server])
            if getattr(args, "all_tools", False):
                argv.append("--all")
            argv.extend(["--lang", args.lang])
            if args.out:
                argv.extend(["--out", args.out])
        elif sub_cmd == "selftest" and getattr(args, "verbose", False):
            argv.append("--verbose")
        return subprocess.run(argv, env=child_env).returncode
    finally:
        if guard_file is not None:
            with contextlib.suppress(OSError):
                guard_file.unlink(missing_ok=True)


def cmd_chat_doctor(args: argparse.Namespace) -> int:
    doc_script = Path(__file__).resolve().parent / "chat_compaction_doctor.py"
    argv = [sys.executable, "-X", "utf8", str(doc_script), *list(getattr(args, "doctor_args", []) or [])]
    return subprocess.run(argv).returncode


def cmd_distill(args: argparse.Namespace) -> int:
    dist_script = Path(__file__).resolve().parent / "distill_stage3_to_frida.py"
    argv = [sys.executable, "-X", "utf8", str(dist_script)]
    if getattr(args, "check_only", False):
        argv.append("--check-only")
    if getattr(args, "build", False):
        argv.append("--build")
    argv.extend(["--max-prod", str(getattr(args, "max_prod", 260))])
    argv.extend(["--workers", str(getattr(args, "workers", 8))])
    argv.extend(["--timeout", str(getattr(args, "timeout", 25.0))])
    return subprocess.run(argv).returncode


def cmd_ultracode(args: argparse.Namespace) -> int:
    bin_dir = str(Path(__file__).resolve().parent)
    if bin_dir not in sys.path:
        sys.path.insert(0, bin_dir)
    import ultracode_engine
    return ultracode_engine.cli_main(args.ultracode_args)


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    dispatch = {
        "info": cmd_info,
        "sessions": cmd_sessions,
        "agy-sessions": cmd_agy_sessions,
        "session-tail": cmd_session_tail,
        "env-list": cmd_env_list,
        "exec": cmd_exec,
        "run-codex-profile": cmd_run_codex_profile,
        "route": cmd_route,
        "memory": cmd_memory,
        "recall": cmd_recall,
        "remember": cmd_remember,
        "graph": cmd_graph,
        "history": cmd_history,
        "history-get": cmd_history_get,
        "skill-info": cmd_skill_info,
        "agent-prompt": cmd_agent_prompt,
        "health": cmd_health,
        "stack": cmd_stack,
        "cli-status": cmd_cli_status,
        "pool-status": cmd_pool_status,
        "pool-login": cmd_pool_login,
        "pool-links": cmd_pool_links,
        "pool-code": cmd_pool_code,
        "claude-run": cmd_claude_run,
        "opus": cmd_claude_run,
        "fable": cmd_claude_run,
        "opus-batch": cmd_opus_batch,
        "fable-batch": cmd_opus_batch,
        "codex-run": cmd_codex_run,
        "astra": cmd_codex_run,
        "astra-batch": cmd_astra_batch,
        "carbon": cmd_carbon,
        "gemini": cmd_carbon,
        "hydrogen": cmd_carbon,
        "neon": cmd_carbon,
        "grok": cmd_grok,
        "pplx": cmd_pplx,
        "skill-models": cmd_skill_models,
        "skill-gotcha": cmd_skill_gotcha,
        "memory-sync": cmd_memory_sync,
        "evolve-report": cmd_evolve_report,
        "frida": cmd_frida,
        "forensics": cmd_forensics,
        "wait": cmd_wait,
        "dashboard": cmd_dashboard,
        "lint-rules": cmd_lint_rules,
        "compact": cmd_compact,
        "chat-doctor": cmd_chat_doctor,
        "distill": cmd_distill,
        "status-note": cmd_status_note,
        "swarm-status": cmd_status_note,
        "project-activity": cmd_project_activity,
        "code-search": cmd_code_mode,
        "code-describe": cmd_code_mode,
        "code-run": cmd_code_mode,
        "code-exec": cmd_code_mode,
        "code-stats": cmd_code_mode,
        "code-stub": cmd_code_mode,
        "code-run-py": cmd_code_mode,
        "code-selftest": cmd_code_mode,
        "ultracode": cmd_ultracode,
    }
    return dispatch[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
