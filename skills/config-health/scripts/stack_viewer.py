#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Antigravity & Claude Code Full Stack Viewer (/stack — ui/stack-viewer adaptation).

Inspects everything installed inside your AI agent across all 5 configuration layers:
  1. Kernel & System Rules (GEMINI.md, CLAUDE.md, rules/*.md, MEMORY.md)
  2. Skills (Tier 1 Inline, Tier 2 Routed, Name-Only, Hidden, Local-Only)
  3. Plugins (Antigravity plugins + Claude Code enabled/disabled plugins)
  4. Subagents & Slash Commands (Antigravity subagents + Claude Code agents & commands)
  5. MCP Servers, Hooks & Subscription Pools (Eager/Lazy MCPs, Pre/PostToolUse hooks, subscription pools)

Generates both a structured JSON summary and a self-contained interactive HTML panel
(`stack_report.html`) with live search, layer/status filters, and token weight breakdown.

Usage:
  python stack_viewer.py [--out stack_report.html] [--open] [--json]
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sys
import webbrowser
from pathlib import Path
from typing import Any

HOME = Path.home()
GEMINI_CONFIG = HOME / ".gemini" / "config"
AGY_DIR = HOME / ".gemini" / "antigravity"
AGY_BRIDGE = HOME / ".gemini" / "antigravity-bridge"
CLAUDE_DIR = HOME / ".claude"
CODEX_DIR = HOME / ".codex"
def _detect_memory_dir() -> Path:
    env_dir = os.environ.get("CLAUDE_MEMORY_DIR")
    if env_dir:
        return Path(env_dir)
    proj_root = CLAUDE_DIR / "projects"
    if proj_root.is_dir():
        for cand in sorted(proj_root.glob("*/memory")):
            if (cand / "MEMORY.md").is_file():
                return cand
    return proj_root / "default" / "memory"


MEMORY_DIR = _detect_memory_dir()


def _make_token_counter():
    try:
        import tiktoken

        enc = tiktoken.get_encoding("o200k_base")
        return (lambda s: len(enc.encode(s, disallowed_special=()))), "tiktoken (o200k_base)"
    except Exception:
        return (lambda s: int(len(s) / 3.1)), "char-estimate (/3.1)"


COUNT_TOK, TOK_METHOD = _make_token_counter()


def _read_text(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def _parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    if end < 0:
        return {}, text
    head = text[3:end]
    body = text[end + 4 :]
    meta: dict[str, str] = {}
    for line in head.splitlines():
        m = re.match(r"^([a-zA-Z0-9_-]+):\s*(.*)$", line)
        if m:
            meta[m.group(1).strip()] = m.group(2).strip().strip("\"'")
    return meta, body


def collect_stack_data() -> dict[str, Any]:
    now_iso = datetime.datetime.now().isoformat(timespec="seconds")

    # 1. Load Claude settings.json & .claude.json (Read-Only)
    claude_settings: dict[str, Any] = {}
    try:
        claude_settings = json.loads(_read_text(CLAUDE_DIR / "settings.json") or "{}")
    except Exception:
        pass
    skill_overrides: dict[str, str] = claude_settings.get("skillOverrides") or {}
    enabled_plugins_map: dict[str, bool] = claude_settings.get("enabledPlugins") or {}

    # 2. Rules & Kernel Layer (Prompt Weight Breakdown)
    rules_items: list[dict[str, Any]] = []
    agy_rules_tokens = 0
    claude_rules_tokens = 0

    gemini_md = GEMINI_CONFIG / "GEMINI.md"
    if gemini_md.is_file():
        t = _read_text(gemini_md)
        tok = COUNT_TOK(t)
        agy_rules_tokens += tok
        rules_items.append(
            {
                "name": "GEMINI.md (Global Kernel)",
                "layer": "User (Antigravity)",
                "status": "Active (Always Loaded)",
                "tokens": tok,
                "lines": len(t.splitlines()),
                "path": str(gemini_md),
            }
        )

    for plug_rule in sorted((GEMINI_CONFIG / "plugins").glob("*/rules/*.md")):
        t = _read_text(plug_rule)
        tok = COUNT_TOK(t)
        agy_rules_tokens += tok
        rules_items.append(
            {
                "name": f"{plug_rule.parent.parent.name}/rules/{plug_rule.name}",
                "layer": "Plugin (Antigravity)",
                "status": "Active (Always Loaded)",
                "tokens": tok,
                "lines": len(t.splitlines()),
                "path": str(plug_rule),
            }
        )

    claude_md = HOME / "CLAUDE.md"
    if claude_md.is_file():
        t = _read_text(claude_md)
        tok = COUNT_TOK(t)
        claude_rules_tokens += tok
        rules_items.append(
            {
                "name": "~/CLAUDE.md",
                "layer": "User (Claude Code)",
                "status": "Active (Claude CLI)",
                "tokens": tok,
                "lines": len(t.splitlines()),
                "path": str(claude_md),
            }
        )

    for cr in sorted((CLAUDE_DIR / "rules").glob("*.md")):
        t = _read_text(cr)
        tok = COUNT_TOK(t)
        claude_rules_tokens += tok
        rules_items.append(
            {
                "name": f".claude/rules/{cr.name}",
                "layer": "User (Claude Code)",
                "status": "Active (Claude CLI)",
                "tokens": tok,
                "lines": len(t.splitlines()),
                "path": str(cr),
            }
        )

    mem_md = MEMORY_DIR / "MEMORY.md"
    if mem_md.is_file():
        t = _read_text(mem_md)
        lines = t.splitlines()
        tok = COUNT_TOK("\n".join(lines[:200]))
        rules_items.append(
            {
                "name": "MEMORY.md (Layer 1 Hot Index)",
                "layer": "Memory (SessionStart)",
                "status": f"Active ({len(lines)}/200 lines)",
                "tokens": tok,
                "lines": len(lines),
                "path": str(mem_md),
            }
        )

    # 3. Skills across Antigravity (Tier 1 Inline + Tier 2 Routed) & Built-in & Plugins
    skills_list: list[dict[str, Any]] = []
    tier1_prompt_tokens = 0

    def _scan_skill_dir(sdir: Path, tier_label: str, layer_label: str, inline_in_agy: bool):
        nonlocal tier1_prompt_tokens
        sk_md = sdir / "SKILL.md"
        if not sk_md.is_file():
            return
        raw = _read_text(sk_md)
        meta, body = _parse_frontmatter(raw)
        name = meta.get("name") or sdir.name
        desc = meta.get("description") or ""
        is_private = (
            meta.get("publish", "").lower() == "false"
            or meta.get("private", "").lower() == "true"
        )
        is_hidden = meta.get("disable-model-invocation", "").lower() == "true"
        override = skill_overrides.get(name, "")

        desc_tokens = COUNT_TOK(f"- {name}: {desc}\n") if inline_in_agy and not is_hidden else 0
        body_tokens = COUNT_TOK(raw)
        if inline_in_agy and not is_hidden:
            tier1_prompt_tokens += desc_tokens

        scripts_dir = sdir / "scripts"
        refs_dir = sdir / "references"
        n_scripts = len(list(scripts_dir.glob("*"))) if scripts_dir.is_dir() else 0
        n_refs = len(list(refs_dir.glob("*"))) if refs_dir.is_dir() else 0

        status_badges = [tier_label]
        if override == "name-only":
            status_badges.append("Name-Only (CC Override)")
        if is_hidden:
            status_badges.append("Hidden (disable-model-invocation)")
        if is_private:
            status_badges.append("Local-Only (private)")

        skills_list.append(
            {
                "name": name,
                "description": desc,
                "layer": layer_label,
                "tier": tier_label,
                "status": " · ".join(status_badges),
                "private": is_private,
                "override": override or None,
                "prompt_tokens": desc_tokens,
                "body_tokens": body_tokens,
                "scripts_count": n_scripts,
                "refs_count": n_refs,
                "path": str(sk_md),
            }
        )

    seen_tier1: set[str] = set()
    if (GEMINI_CONFIG / "skills").is_dir():
        for d in sorted((GEMINI_CONFIG / "skills").iterdir()):
            if d.is_dir() and (d / "SKILL.md").is_file():
                seen_tier1.add(d.name)
                _scan_skill_dir(d, "Tier 1 (Inline)", "User (Antigravity + CC)", True)

    seen_routed: set[str] = set()
    for routed_root in (AGY_BRIDGE / "skills", AGY_BRIDGE / "skills-routed", GEMINI_CONFIG / "skills-routed"):
        if routed_root.is_dir():
            for d in sorted(routed_root.iterdir()):
                if d.is_dir() and d.name not in seen_tier1 and d.name not in seen_routed:
                    seen_routed.add(d.name)
                    _scan_skill_dir(d, "Tier 2 (Routed @bridge)", "User (Routed @bridge)", False)

    for pdir in sorted((GEMINI_CONFIG / "plugins").glob("*/skills/*")):
        if pdir.is_dir():
            _scan_skill_dir(pdir, "Plugin Skill (Inline)", f"Plugin ({pdir.parent.parent.name})", True)

    for bdir in sorted((AGY_DIR / "builtin" / "skills").glob("*")):
        if bdir.is_dir():
            _scan_skill_dir(bdir, "Built-in (AGY)", "Enterprise / Built-in", True)

    # 4. Subagents & Slash Commands
    agents_list: list[dict[str, Any]] = []
    subagents_tokens = 0
    for ag_md in sorted((GEMINI_CONFIG / "plugins" / "claude-bridge" / "agents").glob("*.md")):
        raw = _read_text(ag_md)
        meta, _ = _parse_frontmatter(raw)
        desc = meta.get("description") or ""
        dtok = COUNT_TOK(desc) + 12
        subagents_tokens += dtok
        agents_list.append(
            {
                "name": meta.get("name") or ag_md.stem,
                "kind": "Subagent (Antigravity + CC)",
                "layer": "Plugin (claude-bridge)",
                "status": "Active",
                "model": meta.get("model") or "inherit",
                "tokens": COUNT_TOK(raw),
                "description": desc,
                "path": str(ag_md),
            }
        )

    agy_agent_names = {a["name"] for a in agents_list}
    for cc_ag in sorted((CLAUDE_DIR / "agents").glob("*.md")):
        if cc_ag.stem in agy_agent_names:
            continue
        raw = _read_text(cc_ag)
        meta, _ = _parse_frontmatter(raw)
        agents_list.append(
            {
                "name": cc_ag.stem,
                "kind": "Agent (Claude Code)",
                "layer": "User (Claude Code)",
                "status": "Available via @bridge agent-prompt",
                "model": meta.get("model") or "default",
                "tokens": COUNT_TOK(raw),
                "description": meta.get("description") or "",
                "path": str(cc_ag),
            }
        )

    commands_list: list[dict[str, Any]] = []
    for cmd_md in sorted((CLAUDE_DIR / "commands").glob("*.md")):
        raw = _read_text(cmd_md)
        meta, body = _parse_frontmatter(raw)
        first_line = next((ln.strip("# ").strip() for ln in body.splitlines() if ln.strip()), "")
        commands_list.append(
            {
                "name": f"/{cmd_md.stem}",
                "layer": "User (Claude Code)",
                "tokens": COUNT_TOK(raw),
                "description": meta.get("description") or first_line[:140],
                "path": str(cmd_md),
            }
        )

    # 5. MCP Servers & Plugins
    mcp_list: list[dict[str, Any]] = []
    mcp_root = AGY_DIR / "mcp"
    if mcp_root.is_dir():
        for mdir in sorted(mcp_root.iterdir()):
            if not mdir.is_dir():
                continue
            tools = sorted(p.stem for p in mdir.glob("*.json"))
            mcp_list.append(
                {
                    "name": mdir.name,
                    "layer": "Antigravity MCP",
                    "mode": "Lazy (On-Demand Schema)",
                    "tools_count": len(tools),
                    "sample_tools": ", ".join(tools[:8]) + (f" (+{len(tools)-8} more)" if len(tools) > 8 else ""),
                    "path": str(mdir),
                }
            )

    plugins_list: list[dict[str, Any]] = []
    for pdir in sorted((GEMINI_CONFIG / "plugins").glob("*")):
        if pdir.is_dir():
            plugins_list.append(
                {
                    "name": pdir.name,
                    "layer": "Antigravity Plugin",
                    "status": "Enabled",
                    "path": str(pdir),
                }
            )
    for pkey, is_on in sorted(enabled_plugins_map.items()):
        plugins_list.append(
            {
                "name": pkey,
                "layer": "Claude Code Plugin (settings.json)",
                "status": "Enabled" if is_on else "Disabled (Overridden -> false)",
                "path": str(CLAUDE_DIR / "settings.json"),
            }
        )

    # 6. Hooks (from ~/.claude/settings.json)
    hooks_list: list[dict[str, Any]] = []
    hooks_cfg = claude_settings.get("hooks") or {}
    for event_name, entries in hooks_cfg.items():
        if not isinstance(entries, list):
            continue
        for entry in entries:
            matcher = entry.get("matcher", "*") if isinstance(entry, dict) else "*"
            for h in (entry.get("hooks") or []) if isinstance(entry, dict) else []:
                cmd_str = h.get("command", "") if isinstance(h, dict) else str(h)
                hooks_list.append(
                    {
                        "event": event_name,
                        "matcher": matcher,
                        "layer": "User (Claude Code Hook)",
                        "command": cmd_str,
                    }
                )

    # 7. Subscription Pools (Claude Max 20x $200 & Codex GPT-6 Astra)
    pool_state_file = AGY_BRIDGE / "claude-accounts" / "pool_state.json"
    slots_dir = AGY_BRIDGE / "claude-accounts" / "slots"
    pool_slots: list[dict[str, Any]] = []
    org_map: dict[str, Any] = {}
    slot_stats: dict[str, Any] = {}
    if pool_state_file.is_file():
        try:
            ps = json.loads(_read_text(pool_state_file))
            org_map = ps.get("org_map") or {}
            slot_stats = ps.get("slots") or {}
        except Exception:
            pass

    seen_slots: set[str] = set()
    if slots_dir.is_dir():
        for sdir in sorted(slots_dir.iterdir()):
            if not sdir.is_dir():
                continue
            cfile = sdir / ".credentials.json"
            if not cfile.is_file():
                continue
            try:
                cdata = json.loads(_read_text(cfile)).get("claudeAiOauth") or {}
            except Exception:
                cdata = {}
            org_uuid = cdata.get("organizationUuid", "")
            om = org_map.get(org_uuid) or {}
            sname = sdir.name
            seen_slots.add(sname)
            email = om.get("email") or sname
            st_info = slot_stats.get(sname) or {}
            valid_until = "unlimited"
            pool_slots.append(
                {
                    "slot": sname,
                    "provider": f"Anthropic Claude ({cdata.get('subscriptionType', 'max')} · {cdata.get('rateLimitTier', '20x')})",
                    "email": "(configured)",
                    "status": "active",
                    "enabled": True,
                    "valid_until": valid_until,
                    "notes": f"Calls: {st_info.get('calls', 0)} · Org: {org_uuid[:8]}",
                }
            )
    if (CODEX_DIR / "auth.json").is_file():
        pool_slots.append(
            {
                "slot": "codex-default",
                "provider": "OpenAI Codex Pro",
                "email": "(configured via codex auth)",
                "status": "active",
                "enabled": True,
                "valid_until": "unlimited",
                "notes": "Codex CLI active",
            }
        )

    return {
        "generated_at": now_iso,
        "token_method": TOK_METHOD,
        "budgets": {
            "agy_rules_budget": 20000,
            "agy_rules_used": agy_rules_tokens,
            "agy_rules_remaining": max(0, 20000 - agy_rules_tokens),
            "agy_custom_budget": 20000,
            "agy_custom_used": tier1_prompt_tokens + subagents_tokens,
            "agy_custom_remaining": max(0, 20000 - (tier1_prompt_tokens + subagents_tokens)),
            "claude_rules_used": claude_rules_tokens,
        },
        "counts": {
            "rules": len(rules_items),
            "skills_total": len(skills_list),
            "skills_tier1": sum(1 for s in skills_list if "Tier 1" in s["tier"]),
            "skills_tier2": sum(1 for s in skills_list if "Tier 2" in s["tier"]),
            "skills_private": sum(1 for s in skills_list if s["private"]),
            "agents": len(agents_list),
            "commands": len(commands_list),
            "mcp_servers": len(mcp_list),
            "mcp_tools_total": sum(m["tools_count"] for m in mcp_list),
            "plugins": len(plugins_list),
            "hooks": len(hooks_list),
            "pool_active": sum(1 for p in pool_slots if p["enabled"]),
            "pool_total": len(pool_slots),
        },
        "rules": rules_items,
        "skills": skills_list,
        "agents": agents_list,
        "commands": commands_list,
        "mcp_servers": mcp_list,
        "plugins": plugins_list,
        "hooks": hooks_list,
        "subscription_pool": pool_slots,
    }


def render_html(data: dict[str, Any]) -> str:
    b = data["budgets"]
    c = data["counts"]
    data_json = json.dumps(data, ensure_ascii=False)

    rules_pct = min(100, round(b["agy_rules_used"] / 200.0, 1))
    cust_pct = min(100, round(b["agy_custom_used"] / 200.0, 1))

    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<title>Antigravity + Claude Code + Codex — /stack Inspector</title>
<style>
  :root {{
    --bg: #090d16;
    --panel: #111827;
    --card: #1e293b;
    --border: #334155;
    --text: #f8fafc;
    --muted: #94a3b8;
    --accent: #facc15;
    --green: #4ade80;
    --blue: #38bdf8;
    --red: #f87171;
    --purple: #c084fc;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; padding: 28px 36px;
    background: var(--bg); color: var(--text);
    font-family: system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif;
  }}
  .header {{
    display: flex; justify-content: space-between; align-items: flex-start;
    border-bottom: 1px solid var(--border); padding-bottom: 20px; margin-bottom: 24px;
    flex-wrap: wrap; gap: 16px;
  }}
  h1 {{ margin: 0 0 6px 0; font-size: 26px; display: flex; align-items: center; gap: 10px; }}
  .sub {{ color: var(--muted); font-size: 13px; }}
  .kpi-grid {{
    display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
    gap: 12px; margin-bottom: 22px;
  }}
  .kpi {{
    background: var(--panel); border: 1px solid var(--border);
    border-radius: 12px; padding: 14px 16px;
  }}
  .kpi .val {{ font-size: 24px; font-weight: 800; color: var(--accent); }}
  .kpi .lbl {{ font-size: 12px; color: var(--muted); margin-top: 4px; }}
  .budgets {{
    display: grid; grid-template-columns: 1fr 1fr; gap: 16px; margin-bottom: 24px;
  }}
  .budget-card {{
    background: var(--panel); border: 1px solid var(--border);
    border-radius: 12px; padding: 16px 20px;
  }}
  .bar-bg {{
    height: 10px; background: #0f172a; border-radius: 99px; overflow: hidden; margin-top: 10px;
  }}
  .bar-fill {{ height: 100%; background: linear-gradient(90deg, #22c55e, #facc15); }}
  .tabs {{
    display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 16px;
  }}
  .tab-btn {{
    background: var(--panel); color: var(--muted); border: 1px solid var(--border);
    padding: 9px 16px; border-radius: 8px; cursor: pointer; font-weight: 600; font-size: 13px;
  }}
  .tab-btn.active {{
    background: var(--accent); color: #000; border-color: var(--accent);
  }}
  .toolbar {{
    display: flex; gap: 12px; margin-bottom: 16px; flex-wrap: wrap;
  }}
  .toolbar input, .toolbar select {{
    background: var(--panel); border: 1px solid var(--border); color: var(--text);
    padding: 9px 14px; border-radius: 8px; font-size: 14px;
  }}
  .toolbar input {{ flex: 1; min-width: 260px; }}
  table {{
    width: 100%; border-collapse: collapse; background: var(--panel);
    border: 1px solid var(--border); border-radius: 12px; overflow: hidden;
  }}
  th, td {{
    text-align: left; padding: 10px 14px; border-bottom: 1px solid #1e293b; font-size: 13px;
  }}
  th {{ background: #0f172a; color: var(--muted); font-weight: 600; }}
  tr:hover td {{ background: rgba(255,255,255,0.03); }}
  .badge {{
    display: inline-block; padding: 2px 8px; border-radius: 99px; font-size: 11px; font-weight: 700;
    margin-right: 4px;
  }}
  .b-tier1 {{ background: #1e3a8a; color: #93c5fd; }}
  .b-tier2 {{ background: #312e81; color: #c7d2fe; }}
  .b-priv {{ background: #7f1d1d; color: #fca5a5; }}
  .b-ok {{ background: #14532d; color: #86efac; }}
  .b-off {{ background: #334155; color: #cbd5e1; }}
  .mono {{ font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 12px; }}
</style>
</head>
<body>
  <div class="header">
    <div>
      <h1>⚡ Unified AI Agent Stack Viewer <span style="font-size:14px;background:#1e293b;color:#facc15;padding:4px 10px;border-radius:8px;">/stack v3.1</span></h1>
      <div class="sub">Слои: Enterprise/Built-in · Antigravity Global (<code>~/.gemini/config</code>) · Claude Code (<code>~/.claude</code>) · Plugins · Subscription Pools · Сгенерировано: {data['generated_at']} ({data['token_method']})</div>
    </div>
  </div>

  <div class="kpi-grid">
    <div class="kpi"><div class="val">{c['skills_total']}</div><div class="lbl">Всего скиллов ({c['skills_tier1']} Tier 1 · {c['skills_tier2']} Tier 2)</div></div>
    <div class="kpi"><div class="val" style="color:var(--red);">{c['skills_private']}</div><div class="lbl">Локальных скиллов (publish: false)</div></div>
    <div class="kpi"><div class="val" style="color:var(--blue);">{c['agents']}</div><div class="lbl">Субагентов и ролей</div></div>
    <div class="kpi"><div class="val" style="color:var(--purple);">{c['commands']}</div><div class="lbl">Slash-команд</div></div>
    <div class="kpi"><div class="val" style="color:var(--green);">{c['mcp_servers']} ({c['mcp_tools_total']})</div><div class="lbl">MCP-серверов (инструментов)</div></div>
    <div class="kpi"><div class="val">{c['hooks']}</div><div class="lbl">Активных хуков</div></div>
  </div>

  <div class="budgets">
    <div class="budget-card">
      <div style="display:flex;justify-content:space-between;font-size:14px;font-weight:700;">
        <span>Rules Budget (GEMINI.md + Always-On Plugin Rules)</span>
        <span>{b['agy_rules_used']:,} / 20,000 tok ({rules_pct}% · запас {b['agy_rules_remaining']:,})</span>
      </div>
      <div class="bar-bg"><div class="bar-fill" style="width:{rules_pct}%;"></div></div>
    </div>
    <div class="budget-card">
      <div style="display:flex;justify-content:space-between;font-size:14px;font-weight:700;">
        <span>Customization Budget (Tier 1 Skill Descriptions + Subagents)</span>
        <span>{b['agy_custom_used']:,} / 20,000 tok ({cust_pct}% · запас {b['agy_custom_remaining']:,})</span>
      </div>
      <div class="bar-bg"><div class="bar-fill" style="width:{cust_pct}%;"></div></div>
    </div>
  </div>

  <div class="tabs">
    <button class="tab-btn active" onclick="setTab('skills')">Скиллы ({c['skills_total']})</button>
    <button class="tab-btn" onclick="setTab('rules')">Правила и Память ({c['rules']})</button>
    <button class="tab-btn" onclick="setTab('agents')">Субагенты ({c['agents']})</button>
    <button class="tab-btn" onclick="setTab('mcp')">MCP-серверы ({c['mcp_servers']})</button>
    <button class="tab-btn" onclick="setTab('plugins')">Плагины ({c['plugins']})</button>
    <button class="tab-btn" onclick="setTab('hooks')">Хуки ({c['hooks']})</button>
    <button class="tab-btn" onclick="setTab('commands')">Команды ({c['commands']})</button>
    <button class="tab-btn" onclick="setTab('pool')">Пул подписок ({c['pool_active']}/{c['pool_total']})</button>
  </div>

  <div class="toolbar">
    <input type="text" id="q" placeholder="Поиск по имени, описанию, слою или тегу (например: video, research, tier 1)..." oninput="renderTable()">
    <select id="filterStatus" onchange="renderTable()">
      <option value="">Все статусы и уровни</option>
      <option value="Tier 1">Только Tier 1 (Inline)</option>
      <option value="Tier 2">Только Tier 2 (Routed)</option>
      <option value="Local-Only">Только локальные (private)</option>
      <option value="Name-Only">Name-Only (Overridden)</option>
      <option value="Plugin">Только Плагины</option>
    </select>
  </div>

  <div id="tableWrap"></div>

<script>
const STACK = {data_json};
let curTab = 'skills';

function setTab(t) {{
  curTab = t;
  document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
  event.target.classList.add('active');
  renderTable();
}}

function badgeHtml(st) {{
  let out = '';
  if (st.includes('Tier 1')) out += '<span class="badge b-tier1">Tier 1 Inline</span>';
  if (st.includes('Tier 2')) out += '<span class="badge b-tier2">Tier 2 Routed</span>';
  if (st.includes('Built-in')) out += '<span class="badge b-ok">Built-in</span>';
  if (st.includes('Local-Only')) out += '<span class="badge b-priv">LOCAL-ONLY</span>';
  if (st.includes('Name-Only') || st.includes('Disabled')) out += '<span class="badge b-off">' + st + '</span>';
  return out || '<span class="badge b-ok">' + st + '</span>';
}}

function renderTable() {{
  const q = (document.getElementById('q').value || '').toLowerCase();
  const fs = document.getElementById('filterStatus').value;
  const wrap = document.getElementById('tableWrap');

  if (curTab === 'skills') {{
    const rows = STACK.skills.filter(s => {{
      const hay = (s.name + ' ' + s.description + ' ' + s.layer + ' ' + s.status).toLowerCase();
      if (q && !hay.includes(q)) return false;
      if (fs && !s.status.includes(fs) && !s.layer.includes(fs)) return false;
      return true;
    }});
    wrap.innerHTML = `<table><thead><tr><th>Скилл</th><th>Уровень</th><th>Статус</th><th>Токены (Prompt / Body)</th><th>Скрипты / Refs</th><th>Описание</th></tr></thead><tbody>` +
      rows.map(s => `<tr>
        <td class="mono"><b>${{s.name}}</b></td>
        <td>${{s.layer}}</td>
        <td>${{badgeHtml(s.status)}}</td>
        <td class="mono">${{s.prompt_tokens}} / ${{s.body_tokens}}</td>
        <td class="mono">${{s.scripts_count}} scr · ${{s.refs_count}} ref</td>
        <td>${{s.description}}</td>
      </tr>`).join('') + `</tbody></table>`;
  }} else if (curTab === 'rules') {{
    wrap.innerHTML = `<table><thead><tr><th>Файл правила</th><th>Уровень</th><th>Статус</th><th>Токены</th><th>Строк</th><th>Путь</th></tr></thead><tbody>` +
      STACK.rules.map(r => `<tr>
        <td class="mono"><b>${{r.name}}</b></td>
        <td>${{r.layer}}</td>
        <td><span class="badge b-ok">${{r.status}}</span></td>
        <td class="mono"><b>${{r.tokens.toLocaleString()}}</b></td>
        <td class="mono">${{r.lines}}</td>
        <td class="mono" style="color:var(--muted);">${{r.path}}</td>
      </tr>`).join('') + `</tbody></table>`;
  }} else if (curTab === 'agents') {{
    wrap.innerHTML = `<table><thead><tr><th>Агент</th><th>Тип</th><th>Уровень</th><th>Модель</th><th>Токены</th><th>Описание</th></tr></thead><tbody>` +
      STACK.agents.filter(a => !q || (a.name+a.description).toLowerCase().includes(q)).map(a => `<tr>
        <td class="mono"><b>${{a.name}}</b></td>
        <td>${{a.kind}}</td>
        <td>${{a.layer}}</td>
        <td class="mono">${{a.model}}</td>
        <td class="mono">${{a.tokens}}</td>
        <td>${{a.description}}</td>
      </tr>`).join('') + `</tbody></table>`;
  }} else if (curTab === 'mcp') {{
    wrap.innerHTML = `<table><thead><tr><th>MCP Сервер</th><th>Уровень</th><th>Режим</th><th>Инструментов</th><th>Примеры инструментов</th></tr></thead><tbody>` +
      STACK.mcp_servers.map(m => `<tr>
        <td class="mono"><b>${{m.name}}</b></td>
        <td>${{m.layer}}</td>
        <td><span class="badge b-tier1">${{m.mode}}</span></td>
        <td class="mono"><b>${{m.tools_count}}</b></td>
        <td class="mono" style="color:var(--muted);">${{m.sample_tools}}</td>
      </tr>`).join('') + `</tbody></table>`;
  }} else if (curTab === 'plugins') {{
    wrap.innerHTML = `<table><thead><tr><th>Плагин</th><th>Уровень</th><th>Статус</th><th>Источник</th></tr></thead><tbody>` +
      STACK.plugins.map(p => `<tr>
        <td class="mono"><b>${{p.name}}</b></td>
        <td>${{p.layer}}</td>
        <td>${{badgeHtml(p.status)}}</td>
        <td class="mono" style="color:var(--muted);">${{p.path}}</td>
      </tr>`).join('') + `</tbody></table>`;
  }} else if (curTab === 'hooks') {{
    wrap.innerHTML = `<table><thead><tr><th>Событие</th><th>Matcher</th><th>Уровень</th><th>Команда</th></tr></thead><tbody>` +
      STACK.hooks.map(h => `<tr>
        <td class="mono"><b>${{h.event}}</b></td>
        <td class="mono">${{h.matcher}}</td>
        <td>${{h.layer}}</td>
        <td class="mono" style="color:var(--muted);">${{h.command}}</td>
      </tr>`).join('') + `</tbody></table>`;
  }} else if (curTab === 'commands') {{
    wrap.innerHTML = `<table><thead><tr><th>Команда</th><th>Уровень</th><th>Токены</th><th>Описание</th></tr></thead><tbody>` +
      STACK.commands.filter(c => !q || (c.name+c.description).toLowerCase().includes(q)).map(c => `<tr>
        <td class="mono"><b>${{c.name}}</b></td>
        <td>${{c.layer}}</td>
        <td class="mono">${{c.tokens}}</td>
        <td>${{c.description}}</td>
      </tr>`).join('') + `</tbody></table>`;
  }} else if (curTab === 'pool') {{
    wrap.innerHTML = `<table><thead><tr><th>Слот</th><th>Провайдер</th><th>Email</th><th>Статус</th><th>Доступен до</th><th>Заметки</th></tr></thead><tbody>` +
      STACK.subscription_pool.map(p => `<tr>
        <td class="mono"><b>${{p.slot}}</b></td>
        <td>${{p.provider}}</td>
        <td class="mono">${{p.email}}</td>
        <td><span class="badge ${{p.enabled ? 'b-ok' : 'b-off'}}">${{p.status}}</span></td>
        <td class="mono">${{p.valid_until}}</td>
        <td style="color:var(--muted);">${{p.notes}}</td>
      </tr>`).join('') + `</tbody></table>`;
  }}
}}
renderTable();
</script>
</body>
</html>"""


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    ap = argparse.ArgumentParser(description="Antigravity + Claude Code + Codex Full Stack Viewer (/stack)")
    ap.add_argument("-o", "--out", default=str(AGY_BRIDGE / "stack_report.html"), help="Output HTML path")
    ap.add_argument("--open", action="store_true", help="Open the interactive HTML report in the default browser")
    ap.add_argument("--json", action="store_true", help="Print full JSON stack data instead of summary")
    args = ap.parse_args()

    data = collect_stack_data()
    out_path = Path(args.out).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(render_html(data), encoding="utf-8")

    if args.open:
        webbrowser.open(out_path.as_uri())

    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        summary = {
            "ok": True,
            "html_report": str(out_path),
            "token_method": data["token_method"],
            "budgets": data["budgets"],
            "counts": data["counts"],
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
