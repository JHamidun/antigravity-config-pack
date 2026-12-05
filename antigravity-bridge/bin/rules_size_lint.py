#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
rules_size_lint.py — Gate for Antigravity always-on rule budgets, combined Global+Workspace token cap,
conditional domain rules, hooks.json, Tier-1 skill descriptions, and the claude-bridge subagent tool schema.

1. Rule files (`os.path.getsize`): <= 20,000 B hard gate (fail), <= 24,000 B platform cap (Antigravity
   silently truncates past it), <= 19,500 B target (reported; warn only).
2. Combined Global + Umbrella Workspace Rules Token Budget (`ceil(min(bytes, 24000) / 3)` per file):
   <= 20,000 tokens total across Global rules + optional workspace hubs (via `AGY_WORKSPACES` env var),
   plus zero root `AGENTS.md`/`GEMINI.md`/`CLAUDE.md`/`.agents` leaks inside umbrella hub roots.
3. `antigravity-bridge/config/conditions.json`: valid JSON, non-empty `conditions` list; every item has a
   unique non-empty `id`, non-empty `keywords`, a non-empty `rule`, and a compilable `regex` when non-null.
4. `claude-bridge/agents/*.md`: frontmatter with `name`, `description`, `tools`; only 2.x tools; zero
   legacy 1.x tool names anywhere in the file; intact read-only boundaries (`FORBIDDEN_TOOLS`).

Prints a human summary plus a one-line JSON summary; `--json` prints the full JSON report only.
Exit 0 = every check passes (warnings allowed), 1 = any failure.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

try:
    import yaml
except ImportError:
    sys.stderr.write("rules_size_lint: PyYAML is required (pip install pyyaml)\n")
    sys.exit(1)

CONFIG_DIR = Path.home() / ".gemini" / "config"
RULE_FILES = [
    CONFIG_DIR / "GEMINI.md",
    CONFIG_DIR / "plugins" / "claude-bridge" / "rules" / "AGENTS.md",
    CONFIG_DIR / "plugins" / "claude-memory" / "rules" / "AGENTS.md",
]
CONDITIONS_FILE = Path.home() / ".gemini" / "antigravity-bridge" / "config" / "conditions.json"
AGENTS_DIR = CONFIG_DIR / "plugins" / "claude-bridge" / "agents"
HOOKS_JSON_FILE = CONFIG_DIR / "plugins" / "claude-bridge" / "hooks.json"
SKILLS_DIR = CONFIG_DIR / "skills"
MCP_DIR = Path.home() / ".gemini" / "antigravity" / "mcp"

TARGET_BYTES = 19_500
HARD_GATE_BYTES = 20_000
PLATFORM_CAP_BYTES = 24_000
EXPECTED_AGENTS = 11
TIER1_DESC_HARD_BYTES = 26_000  # ~150 Russian chars * 109 Tier-1 skills (~24.3 KB UTF-8; keeps remainingCustomizationBudget > 5,000 tok)
MCP_INSTRUCTIONS_MAX_CHARS = 2_048
MCP_INSTRUCTIONS_WARN_CHARS = 1_850
TOTAL_RULES_TOKEN_CAP = 20_000
TOTAL_RULES_TOKEN_WARN = 17_500
CUSTOMIZATION_REM_WARN_TOKENS = 3_500
WORKSPACE_HUB_DIRS = [
    # optional workspace hubs loaded via AGY_WORKSPACES
    
]

LEGACY_TOOLS = ("view_file", "write_to_file", "replace_file_content", "multi_replace_file_content")
VALID_V2_TOOLS = frozenset({
    "read_file", "write_file", "edit_file", "run_command", "manage_task", "search_web",
    "send_message", "schedule", "invoke_subagent", "manage_subagents", "call_mcp_tool",
    "list_resources", "read_resource", "read_url_content",
})
FORBIDDEN_TOOLS = {
    "reviewer": frozenset({"write_file", "edit_file"}),
    "roast-seat": frozenset({"edit_file"}),
    "security-engineer": frozenset({"edit_file"}),
    "verifier": frozenset({"edit_file"}),
}

LEGACY_RE = re.compile(r"(?<![A-Za-z0-9_])(" + "|".join(sorted(LEGACY_TOOLS, key=len, reverse=True)) + r")(?![A-Za-z0-9_])")


def status_of(errors: list[str], warnings: list[str]) -> str:
    return "fail" if errors else "warn" if warnings else "pass"


def agy_rule_tokens(size_bytes: int) -> int:
    """Exact Antigravity UI token formula for rule files: ceil(min(bytes, 24000) / 3)."""
    capped = min(size_bytes, PLATFORM_CAP_BYTES)
    return (capped + 2) // 3


def check_rule_file(path: Path) -> dict:
    res = {"path": str(path), "exists": path.is_file(), "bytes": None, "tokens": None, "target_19500": None,
           "hard_gate_20000": None, "platform_cap_24000": None, "errors": [], "warnings": [], "note": ""}
    if not res["exists"]:
        res["errors"].append("file is missing")
    else:
        size = os.path.getsize(path)
        tok = agy_rule_tokens(size)
        res.update(bytes=size, tokens=tok, target_19500=size <= TARGET_BYTES, hard_gate_20000=size <= HARD_GATE_BYTES,
                   platform_cap_24000=size <= PLATFORM_CAP_BYTES)
        if size > PLATFORM_CAP_BYTES:
            res["errors"].append(f"over the {PLATFORM_CAP_BYTES:,} B platform cap by {size - PLATFORM_CAP_BYTES:,} B "
                                 f"(Antigravity silently truncates the tail)")
        elif size > HARD_GATE_BYTES:
            res["errors"].append(f"over the {HARD_GATE_BYTES:,} B hard gate by {size - HARD_GATE_BYTES:,} B "
                                 f"({PLATFORM_CAP_BYTES - size:,} B left to the platform cap)")
        elif size > TARGET_BYTES:
            res["warnings"].append(f"target {TARGET_BYTES:,} B not met (+{size - TARGET_BYTES:,} B); "
                                   f"{HARD_GATE_BYTES - size:,} B headroom to the hard gate")
        else:
            res["note"] = f"target met ({tok:,} tok); {HARD_GATE_BYTES - size:,} B headroom to the hard gate"
    res["status"] = status_of(res["errors"], res["warnings"])
    return res


def check_combined_rules_budget(rule_files: list[Path]) -> dict:
    global_tokens = 0
    per_file = []
    errors: list[str] = []
    warnings: list[str] = []

    for p in rule_files:
        if p.is_file():
            sz = os.path.getsize(p)
            tok = agy_rule_tokens(sz)
            global_tokens += tok
            per_file.append({"path": str(p), "bytes": sz, "tokens": tok})

    hub_leaks = []
    hub_extra_tokens = 0
    for hub in WORKSPACE_HUB_DIRS:
        if not hub.is_dir():
            continue
        for rname in ("AGENTS.md", "GEMINI.md", "CLAUDE.md"):
            rf = hub / rname
            if rf.is_file():
                sz = os.path.getsize(rf)
                tok = agy_rule_tokens(sz)
                hub_leaks.append({"path": str(rf), "bytes": sz, "tokens": tok})
                if rname in ("AGENTS.md", "GEMINI.md"):
                    hub_extra_tokens += tok
        ag_dir = hub / ".agents"
        if ag_dir.is_dir():
            for md in ag_dir.rglob("*.md"):
                sz = os.path.getsize(md)
                hub_leaks.append({"path": str(md), "bytes": sz, "tokens": agy_rule_tokens(sz)})

    combined_tokens = global_tokens + hub_extra_tokens
    if hub_leaks:
        leaked_paths = ", ".join(f"{x['path']} ({x['tokens']} tok)" for x in hub_leaks)
        errors.append(
            f"umbrella workspace hub contains root rule/skill files that inflate project customizations: {leaked_paths}"
        )
    if combined_tokens > TOTAL_RULES_TOKEN_CAP:
        errors.append(
            f"combined rules token budget exceeded: {combined_tokens:,} / {TOTAL_RULES_TOKEN_CAP:,} tokens "
            f"({combined_tokens * 100 / TOTAL_RULES_TOKEN_CAP:.1f}%) — Antigravity demotes rules above 20,000 tokens"
        )
    elif combined_tokens > TOTAL_RULES_TOKEN_WARN:
        warnings.append(
            f"combined rules tokens {combined_tokens:,} / {TOTAL_RULES_TOKEN_CAP:,} "
            f"leave < {TOTAL_RULES_TOKEN_CAP - TOTAL_RULES_TOKEN_WARN:,} tokens headroom for subproject AGENTS.md"
        )

    res = {
        "global_tokens": global_tokens,
        "hub_extra_tokens": hub_extra_tokens,
        "combined_tokens": combined_tokens,
        "token_cap": TOTAL_RULES_TOKEN_CAP,
        "headroom_tokens": TOTAL_RULES_TOKEN_CAP - combined_tokens,
        "per_file": per_file,
        "hub_leaks": hub_leaks,
        "errors": errors,
        "warnings": warnings,
    }
    res["status"] = status_of(errors, warnings)
    return res


def check_conditions(path: Path) -> dict:
    res = {"path": str(path), "count": 0, "ids": [], "errors": [], "warnings": []}
    errors, warnings = res["errors"], res["warnings"]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        errors.append("file is missing")
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        errors.append(f"not valid UTF-8 JSON: {exc}")
    else:
        conditions = data.get("conditions") if isinstance(data, dict) else None
        if not isinstance(conditions, list) or not conditions:
            errors.append("top level must be an object with a non-empty 'conditions' list")
            conditions = []
        res["count"] = len(conditions)
        for i, item in enumerate(conditions):
            where = f"conditions[{i}]"
            if not isinstance(item, dict):
                errors.append(f"{where}: must be an object")
                continue
            cid = item.get("id")
            if not isinstance(cid, str) or not cid.strip():
                errors.append(f"{where}: 'id' must be a non-empty string")
            else:
                where = f"{where} '{cid}'"
                if cid in res["ids"]:
                    errors.append(f"{where}: duplicate id")
                res["ids"].append(cid)
            keywords = item.get("keywords")
            if not isinstance(keywords, list) or not keywords:
                errors.append(f"{where}: 'keywords' must be a non-empty list")
            else:
                for kw in keywords:
                    if not isinstance(kw, str) or not kw.strip():
                        errors.append(f"{where}: keyword {kw!r} is empty or not a string (would match every prompt)")
                    elif kw != kw.lower():
                        warnings.append(f"{where}: keyword {kw!r} is not lowercase; the router matches intent_text.lower()")
            rule = item.get("rule")
            if not isinstance(rule, str) or not rule.strip():
                errors.append(f"{where}: 'rule' must be a non-empty string")
            regex = item.get("regex")
            if regex is not None:
                if not isinstance(regex, str) or not regex:
                    errors.append(f"{where}: 'regex' must be null or a non-empty string")
                else:
                    try:
                        if re.compile(regex).search("") is not None:
                            errors.append(f"{where}: regex {regex!r} matches the empty string (would fire on every prompt)")
                    except re.error as exc:
                        errors.append(f"{where}: regex {regex!r} does not compile: {exc}")
    res["status"] = status_of(errors, warnings)
    return res


def check_agent(path: Path) -> dict:
    res = {"file": path.name, "name": None, "tools": [], "boundary": None, "errors": [], "warnings": []}
    errors, warnings = res["errors"], res["warnings"]
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        errors.append(f"unreadable as UTF-8: {exc}")
        res["status"] = "fail"
        return res
    if text.startswith("\ufeff"):
        warnings.append("file starts with a UTF-8 BOM")
        text = text[1:]

    lines = text.splitlines()
    end = next((k for k in range(1, len(lines)) if lines[k].rstrip() == "---"), None)
    fm = None
    if not lines or lines[0].rstrip() != "---" or end is None:
        errors.append("missing or unterminated '---' YAML frontmatter")
    else:
        try:
            fm = yaml.safe_load("\n".join(lines[1:end]))
        except yaml.YAMLError as exc:
            errors.append(f"frontmatter is not valid YAML: {exc}")
        if fm is not None and not isinstance(fm, dict):
            errors.append("frontmatter is not a YAML mapping")
            fm = None

    if fm is not None:
        for key in ("name", "description"):
            if not isinstance(fm.get(key), str) or not fm[key].strip():
                errors.append(f"frontmatter '{key}' must be a non-empty string")
        if isinstance(fm.get("name"), str):
            res["name"] = fm["name"]
            if fm["name"] != path.stem:
                warnings.append(f"name '{fm['name']}' differs from file stem '{path.stem}'")
        tools = fm.get("tools")
        if not isinstance(tools, list) or not tools or not all(isinstance(t, str) for t in tools):
            errors.append("frontmatter 'tools' must be a non-empty YAML list of strings (an absent list may grant every tool)")
            tools = [t for t in tools if isinstance(t, str)] if isinstance(tools, list) else []
        res["tools"] = tools

        legacy = [t for t in tools if t in LEGACY_TOOLS]
        if legacy:
            errors.append(f"legacy 1.x tools in 'tools:': {legacy}")
        unknown = [t for t in tools if t not in VALID_V2_TOOLS and t not in LEGACY_TOOLS]
        if unknown:
            errors.append(f"not valid 2.x tools: {unknown}")
        duplicates = sorted({t for t in tools if tools.count(t) > 1})
        if duplicates:
            warnings.append(f"duplicate tools: {duplicates}")

        agent_ids = {path.stem} | ({res["name"]} if res["name"] else set())
        for agent_id in sorted(agent_ids & FORBIDDEN_TOOLS.keys()):
            forbidden = FORBIDDEN_TOOLS[agent_id]
            res["boundary"] = f"{agent_id}: no {'/'.join(sorted(forbidden))}"
            leaked = sorted(set(tools) & forbidden)
            if leaked:
                errors.append(f"read-only boundary broken: {agent_id} must not have {leaked}")

    hits = [f"{m.group(1)}@L{n}" for n, line in enumerate(lines, 1) for m in LEGACY_RE.finditer(line)]
    if hits:
        errors.append(f"unmigrated legacy tool names in the file: {', '.join(hits)}")
    res["status"] = status_of(errors, warnings)
    return res


def check_agents(agents_dir: Path) -> dict:
    files = sorted(agents_dir.glob("*.md")) if agents_dir.is_dir() else []
    res = {"dir": str(agents_dir), "count": len(files), "expected": EXPECTED_AGENTS,
           "agents": [check_agent(p) for p in files], "errors": [], "warnings": []}
    if not files:
        res["errors"].append("no agent *.md files found")
    elif len(files) != EXPECTED_AGENTS:
        res["warnings"].append(f"found {len(files)} agent files, expected {EXPECTED_AGENTS}")
    present = {p.stem for p in files} | {a["name"] for a in res["agents"] if a["name"]}
    for agent_id in sorted(FORBIDDEN_TOOLS.keys() - present):
        res["errors"].append(f"boundary agent '{agent_id}' not found, its read-only boundary cannot be verified")
    res["status"] = status_of(res["errors"], res["warnings"])
    return res


def check_hooks_json(path: Path) -> dict:
    import shlex

    res = {"path": str(path), "events": [], "errors": [], "warnings": []}
    if not path.is_file():
        res["errors"].append("hooks.json is missing")
        res["status"] = "fail"
        return res
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        hooks = (data.get("hooks") if isinstance(data.get("hooks"), dict) else data) if isinstance(data, dict) else None
        if not isinstance(hooks, dict) or not hooks:
            res["errors"].append("hooks.json must contain a non-empty 'hooks' object")
        else:
            for ev, entries in hooks.items():
                res["events"].append(ev)
                if not isinstance(entries, list):
                    continue
                for ent in entries:
                    for h in (ent.get("hooks") or []) if isinstance(ent, dict) else []:
                        cmd = h.get("command", "") if isinstance(h, dict) else ""
                        if not cmd:
                            continue
                        tokens = shlex.split(cmd, posix=False)
                        for tok in tokens:
                            clean_t = tok.strip('"').strip("'")
                            if clean_t.endswith((".exe", ".py")) and (":" in clean_t or "\\" in clean_t):
                                if not Path(clean_t).is_file():
                                    res["errors"].append(f"{ev}: missing path in hook command: {clean_t}")
    except Exception as exc:
        res["errors"].append(f"invalid hooks.json: {exc}")
    res["status"] = status_of(res["errors"], res["warnings"])
    return res


def check_tier1_descriptions(skills_dir: Path) -> dict:
    res = {"dir": str(skills_dir), "tier1_count": 0, "total_desc_bytes": 0, "over_220_chars": [], "errors": [], "warnings": []}
    if not skills_dir.is_dir():
        res["errors"].append("skills_dir is missing")
        res["status"] = "fail"
        return res
    for sk_md in sorted(skills_dir.glob("*/SKILL.md")):
        try:
            raw = sk_md.read_text(encoding="utf-8", errors="ignore")
            lines = raw.splitlines()
            end = next((k for k in range(1, len(lines)) if lines[k].rstrip() == "---"), None)
            if lines and lines[0].rstrip() == "---" and end is not None:
                fm = yaml.safe_load("\n".join(lines[1:end]))
                if isinstance(fm, dict):
                    desc = str(fm.get("description") or "").strip()
                    res["tier1_count"] += 1
                    res["total_desc_bytes"] += len(desc.encode("utf-8"))
                    if len(desc) > 220:
                        res["over_220_chars"].append(f"{sk_md.parent.name} ({len(desc)} chars)")
        except Exception as exc:
            res["errors"].append(f"{sk_md.parent.name}: invalid SKILL.md YAML ({exc})")
    if res["total_desc_bytes"] > TIER1_DESC_HARD_BYTES:
        res["errors"].append(f"Tier-1 descriptions total {res['total_desc_bytes']:,} B > {TIER1_DESC_HARD_BYTES:,} B cap")
    if res["over_220_chars"]:
        res["warnings"].append(f"Tier-1 skills with description > 220 chars: {', '.join(res['over_220_chars'])}")
    res["status"] = status_of(res["errors"], res["warnings"])
    return res


VENDOR_CLOSED_BINARY_MCPS = {"nvidia-broadcast"}


def check_mcp_instructions(mcp_dir: Path) -> dict:
    """Kaeru audit rule: MCP client instructions silently truncate at 2,048 chars. Enforce <= 2,048 chars & bytes."""
    res = {
        "dir": str(mcp_dir),
        "max_chars": MCP_INSTRUCTIONS_MAX_CHARS,
        "files": [],
        "errors": [],
        "warnings": [],
    }
    if not mcp_dir.is_dir():
        res["status"] = "pass"
        return res
    for inst in sorted(mcp_dir.glob("*/instructions.md")):
        try:
            txt = inst.read_text(encoding="utf-8", errors="replace")
            n_chars = len(txt)
            n_bytes = os.path.getsize(inst)
            srv = inst.parent.name
            res["files"].append({"server": srv, "chars": n_chars, "bytes": n_bytes})
            if n_chars > MCP_INSTRUCTIONS_MAX_CHARS or n_bytes > MCP_INSTRUCTIONS_MAX_CHARS:
                if srv in VENDOR_CLOSED_BINARY_MCPS:
                    res["warnings"].append(
                        f"vendor closed-binary MCP {srv}/instructions.md regenerated at {n_chars} chars > {MCP_INSTRUCTIONS_MAX_CHARS} cap"
                    )
                else:
                    res["errors"].append(
                        f"{srv}/instructions.md is {n_chars} chars ({n_bytes} B) > {MCP_INSTRUCTIONS_MAX_CHARS} cap "
                        f"(clients silently truncate MCP instructions after 2,048 chars)"
                    )
            elif n_chars > MCP_INSTRUCTIONS_WARN_CHARS:
                res["warnings"].append(
                    f"{srv}/instructions.md is {n_chars} chars (close to {MCP_INSTRUCTIONS_MAX_CHARS} char truncation limit)"
                )
        except Exception as exc:
            res["errors"].append(f"{inst.parent.name}/instructions.md: {exc}")
    res["status"] = status_of(res["errors"], res["warnings"])
    return res


def check_orphan_backups(config_dir: Path) -> dict:
    """Fail if any *.bak*, *~, *.orig, or *.tmp files pollute rules/ or agents/ directories."""
    res = {"dir": str(config_dir), "orphans": [], "errors": [], "warnings": []}
    scan_dirs = [
        config_dir,
        config_dir / "plugins" / "claude-bridge" / "rules",
        config_dir / "plugins" / "claude-memory" / "rules",
        config_dir / "plugins" / "claude-bridge" / "agents",
    ]
    bad_patterns = ("*.bak*", "*~", "*.orig", "*.tmp")
    seen: set[str] = set()
    for d in scan_dirs:
        if not d.is_dir():
            continue
        for pat in bad_patterns:
            for hit in sorted(d.glob(pat)):
                if hit.is_file() and str(hit) not in seen:
                    seen.add(str(hit))
                    res["orphans"].append(str(hit))
    if res["orphans"]:
        res["errors"].append(f"orphan backup/temp files in customization dirs: {', '.join(res['orphans'])}")
    res["status"] = status_of(res["errors"], res["warnings"])
    return res


TOKEN_GROUP_KEYS = {
    "TOKEN_TYPE_RULES": "rules",
    "TOKEN_TYPE_SKILLS": "skills",
    "TOKEN_TYPE_SUBAGENTS": "subagents",
    "TOKEN_TYPE_MCP_TOOLS": "mcp_tools",
}


def _int_or_none(value: object) -> int | None:
    try:
        return int(value)  # protojson may send int64 as a string
    except (TypeError, ValueError):
        return None


def token_base_groups(tb: dict) -> dict:
    """Per-group numbers from GetTokenBase `customizationTokenBase.groups`: {key: {name, type, tokens, items}}."""
    base = tb.get("customizationTokenBase")
    groups = base.get("groups") if isinstance(base, dict) else None
    out: dict = {}
    for g in groups if isinstance(groups, list) else []:
        if not isinstance(g, dict):
            continue
        gtype = str(g.get("type") or "")
        key = TOKEN_GROUP_KEYS.get(gtype) or gtype.replace("TOKEN_TYPE_", "").lower() or str(g.get("name") or "unknown")
        children = g.get("children")
        out[key] = {
            "name": g.get("name"),
            "type": gtype,
            "tokens": _int_or_none(g.get("numTokens")) or 0,
            "items": len(children) if isinstance(children, list) else 0,
        }
    return out


def check_live_token_base(agents_dir: Path = AGENTS_DIR, mcp_dir: Path = MCP_DIR) -> dict:
    """Query live language_server GetTokenBase (when running) to ensure customizationBudget never overflows or evicts subagents."""
    res: dict = {"connected": False, "remaining_rules": None, "remaining_customization": None, "rules_budget": None,
                 "customization_budget": None, "groups": {}, "errors": [], "warnings": []}
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import check_token_base  # type: ignore

        tb = check_token_base.fetch_token_base()
        if isinstance(tb, dict) and "remainingBudget" in tb:
            rem_rules = int(tb.get("remainingRulesBudget", 0))
            rem_cust = int(tb.get("remainingBudget", 0))
            res.update(connected=True, remaining_rules=rem_rules, remaining_customization=rem_cust,
                       rules_budget=_int_or_none(tb.get("rulesBudget")),
                       customization_budget=_int_or_none(tb.get("customizationBudget")))
            if rem_rules < 0:
                res["errors"].append(f"live GetTokenBase remainingRulesBudget={rem_rules} < 0")
            elif rem_rules < CUSTOMIZATION_REM_WARN_TOKENS:
                res["warnings"].append(
                    f"live GetTokenBase remainingRulesBudget={rem_rules:,} tok < {CUSTOMIZATION_REM_WARN_TOKENS:,} tok safety margin"
                )
            if rem_cust < 0:
                res["errors"].append(f"live GetTokenBase remainingBudget={rem_cust} < 0 (subagent eviction risk!)")
            elif rem_cust < CUSTOMIZATION_REM_WARN_TOKENS:
                res["warnings"].append(
                    f"live GetTokenBase remainingBudget={rem_cust:,} tok < {CUSTOMIZATION_REM_WARN_TOKENS:,} tok safety margin"
                )

            res["groups"] = token_base_groups(tb)
            if not res["groups"]:
                res["warnings"].append(
                    "live GetTokenBase has no customizationTokenBase.groups (per-group skills / subagents / MCP numbers unavailable)"
                )
            else:
                agent_files = len(list(agents_dir.glob("*.md"))) if agents_dir.is_dir() else 0
                mcp_servers = len([d for d in mcp_dir.iterdir() if d.is_dir()]) if mcp_dir.is_dir() else 0
                for key, label, on_disk, what in (
                    ("subagents", "subagents", agent_files, f"agent file(s) in {agents_dir}"),
                    ("mcp_tools", "MCP tools", mcp_servers, f"MCP server dir(s) in {mcp_dir}"),
                ):
                    tokens = (res["groups"].get(key) or {}).get("tokens", 0)
                    state = "is missing from GetTokenBase" if key not in res["groups"] else "reports 0 tokens"
                    if on_disk and tokens <= 0:
                        res["warnings"].append(
                            f"live GetTokenBase {label} group {state} while {on_disk} {what} exist (looks evicted from the customization budget)"
                        )
        else:
            res["warnings"].append("live GetTokenBase not reachable (language_server check skipped)")
    except Exception as exc:
        res["warnings"].append(f"live GetTokenBase check skipped ({exc})")
    res["status"] = status_of(res["errors"], res["warnings"])
    return res


def build_report(rule_files: list[Path], conditions_file: Path, agents_dir: Path) -> dict:
    report = {
        "tool": "rules_size_lint",
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "thresholds": {
            "target": TARGET_BYTES,
            "hard_gate": HARD_GATE_BYTES,
            "platform_cap": PLATFORM_CAP_BYTES,
            "total_rules_token_cap": TOTAL_RULES_TOKEN_CAP,
            "mcp_instructions_max_chars": MCP_INSTRUCTIONS_MAX_CHARS,
            "tier1_desc_hard_bytes": TIER1_DESC_HARD_BYTES,
        },
        "rule_files": [check_rule_file(p) for p in rule_files],
        "combined_rules_budget": check_combined_rules_budget(rule_files),
        "conditions": check_conditions(conditions_file),
        "agents": check_agents(agents_dir),
        "hooks_json": check_hooks_json(HOOKS_JSON_FILE),
        "tier1_descriptions": check_tier1_descriptions(SKILLS_DIR),
        "mcp_instructions": check_mcp_instructions(MCP_DIR),
        "orphan_backups": check_orphan_backups(CONFIG_DIR),
        "live_token_base": check_live_token_base(agents_dir, MCP_DIR),
    }
    checks = [(f"rule_size {r['path']}", r) for r in report["rule_files"]]
    checks.append(("combined_rules_budget", report["combined_rules_budget"]))
    checks.append((f"conditions {conditions_file}", report["conditions"]))
    checks.append((f"agents_set {agents_dir}", report["agents"]))
    checks += [(f"agent {a['file']}", a) for a in report["agents"]["agents"]]
    checks.append(("hooks_json", report["hooks_json"]))
    checks.append(("tier1_descriptions", report["tier1_descriptions"]))
    checks.append(("mcp_instructions", report["mcp_instructions"]))
    checks.append(("orphan_backups", report["orphan_backups"]))
    checks.append(("live_token_base", report["live_token_base"]))
    counts = {s: sum(1 for _, r in checks if r["status"] == s) for s in ("pass", "warn", "fail")}
    report["summary"] = {
        "ok": counts["fail"] == 0,
        "checks": len(checks),
        **counts,
        "failures": [f"{label}: {msg}" for label, r in checks for msg in r["errors"]],
        "warnings": [f"{label}: {msg}" for label, r in checks for msg in r["warnings"]],
    }
    return report


def _print_section(title: str, res: dict, numbers: str) -> None:
    """One status line with the key numbers, then every FAIL / WARN message of the check."""
    print(title)
    print(f"  {res['status'].upper():<4}  {numbers}")
    for msg in res["errors"]:
        print(f"  FAIL  {msg}")
    for msg in res["warnings"]:
        print(f"  WARN  {msg}")


def _fmt_tok(value: object) -> str:
    return f"{value:,}" if isinstance(value, int) else "n/a"


def print_human(report: dict) -> None:
    t = report["thresholds"]
    cb = report["combined_rules_budget"]
    print(f"rules_size_lint @ {report['generated_at']}")
    print(f"[1/9] Rule file budgets (hard gate <= {t['hard_gate']:,} B | platform cap <= {t['platform_cap']:,} B | "
          f"target <= {t['target']:,} B)")
    for r in report["rule_files"]:
        size = f"{r['bytes']:,} B" if r["bytes"] is not None else "missing"
        detail = "; ".join(r["errors"] + r["warnings"]) or r["note"]
        print(f"  {r['status'].upper():<4}  {size:>9}  {r['path']}  -- {detail}")

    print(f"[2/9] Combined Global + Workspace Hub Token Budget (cap <= {cb['token_cap']:,} tok)")
    print(f"  {cb['status'].upper():<4}  {cb['combined_tokens']:,} / {cb['token_cap']:,} tok "
          f"({cb['combined_tokens'] * 100 / cb['token_cap']:.1f}%, headroom {cb['headroom_tokens']:,} tok, "
          f"hub leaks: {len(cb['hub_leaks'])})")
    for msg in cb["errors"]:
        print(f"  FAIL  {msg}")
    for msg in cb["warnings"]:
        print(f"  WARN  {msg}")

    c = report["conditions"]
    print(f"[3/9] Conditional domain rules ({c['path']})")
    if c["status"] == "pass":
        print(f"  PASS  {c['count']} conditions, unique ids: {', '.join(c['ids'])}")
    for msg in c["errors"]:
        print(f"  FAIL  {msg}")
    for msg in c["warnings"]:
        print(f"  WARN  {msg}")

    ag = report["agents"]
    print(f"[4/9] Subagents ({ag['dir']}, {ag['count']}/{ag['expected']} files)")
    for msg in ag["errors"]:
        print(f"  FAIL  {msg}")
    for msg in ag["warnings"]:
        print(f"  WARN  {msg}")
    for a in ag["agents"]:
        boundary = f"  [boundary {a['boundary']}]" if a["boundary"] else ""
        print(f"  {a['status'].upper():<4}  {a['file']:<22} ({len(a['tools'])}) {', '.join(a['tools'])}{boundary}")
        for msg in a["errors"]:
            print(f"          FAIL: {msg}")
        for msg in a["warnings"]:
            print(f"          WARN: {msg}")

    hk = report["hooks_json"]
    _print_section(f"[5/9] hooks.json ({hk['path']})", hk,
                   f"{len(hk['events'])} hook group(s): {', '.join(hk['events']) or 'none'}")

    t1 = report["tier1_descriptions"]
    cap = t["tier1_desc_hard_bytes"]
    _print_section(
        f"[6/9] Tier-1 skill descriptions ({t1['dir']})", t1,
        f"{t1['tier1_count']} Tier-1 skills, descriptions total {t1['total_desc_bytes']:,} B / {cap:,} B cap "
        f"({t1['total_desc_bytes'] * 100 / cap:.1f}%, headroom {cap - t1['total_desc_bytes']:,} B), "
        f"{len(t1['over_220_chars'])} over 220 chars",
    )

    mcp = report["mcp_instructions"]
    sizes = ", ".join(f"{f['server']}={f['chars']:,} ch/{f['bytes']:,} B" for f in mcp["files"]) or "no instructions.md files"
    _print_section(f"[7/9] MCP instructions ({mcp['dir']}, cap <= {mcp['max_chars']:,} chars)", mcp,
                   f"{len(mcp['files'])} server(s): {sizes}")

    ob = report["orphan_backups"]
    _print_section(f"[8/9] Orphan backup/temp files ({ob['dir']})", ob, f"{len(ob['orphans'])} orphan file(s)")

    lt = report["live_token_base"]
    if lt["connected"]:
        groups = lt.get("groups") or {}
        group_txt = ", ".join(
            f"{label}={_fmt_tok(groups[key]['tokens'])} tok ({groups[key]['items']} items)" if key in groups else f"{label}=missing"
            for key, label in (("skills", "skills"), ("subagents", "subagents"), ("mcp_tools", "MCP tools"))
        )
        numbers = (
            f"remainingRulesBudget={_fmt_tok(lt['remaining_rules'])} / {_fmt_tok(lt.get('rules_budget'))} tok, "
            f"remainingBudget (customization)={_fmt_tok(lt['remaining_customization'])} / "
            f"{_fmt_tok(lt.get('customization_budget'))} tok; groups: {group_txt}"
        )
    else:
        numbers = "language_server not reachable -- live budgets were NOT checked"
    _print_section("[9/9] Live GetTokenBase (language_server)", lt, numbers)

    s = report["summary"]
    verdict = "PASS" if s["ok"] else "FAIL"
    print(f"RESULT: {verdict} -- {s['checks']} checks: {s['pass']} pass, {s['warn']} warn, {s['fail']} fail")
    for msg in s["failures"]:
        print(f"  - {msg}")
    for msg in s["warnings"]:
        print(f"  ~ WARN {msg}")


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    ap = argparse.ArgumentParser(description="Lint Antigravity rule budgets, conditions.json and claude-bridge subagent tools.")
    ap.add_argument("--json", action="store_true", help="print only the full JSON report")
    ap.add_argument("--rule-files", nargs="+", type=Path, default=RULE_FILES, metavar="PATH", help="override the rule files to size-check")
    ap.add_argument("--conditions", type=Path, default=CONDITIONS_FILE, metavar="PATH", help=f"default: {CONDITIONS_FILE}")
    ap.add_argument("--agents-dir", type=Path, default=AGENTS_DIR, metavar="DIR", help=f"default: {AGENTS_DIR}")
    args = ap.parse_args(argv)

    report = build_report(args.rule_files, args.conditions, args.agents_dir)
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=True))
    else:
        print_human(report)
        s = report["summary"]
        print("JSON: " + json.dumps({k: s[k] for k in ("ok", "checks", "pass", "warn", "fail", "failures", "warnings")},
                                    ensure_ascii=True))
    return 0 if report["summary"]["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
