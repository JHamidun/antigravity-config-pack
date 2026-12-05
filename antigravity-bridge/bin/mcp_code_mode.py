#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Antigravity MCP & Skills Code Mode (v1.0) — Cloudflare / Anthropic Code Mode Pattern.

Solves the two fundamental bottlenecks of classic MCP tool calling:
1. Context Window Bloat (Schema Overload):
   Instead of loading 200+ raw MCP JSON tool schemas (~40,000–70,000 tokens) into context,
   `search` and `describe` expose compact TypeScript/Python signatures (~200–400 tokens) across:
     - All MCP server schemas in `~/.gemini/antigravity/mcp/<server>\\<tool>.json`
     - All 396+ skill CLI scripts in `~/.gemini/config/skills/<skill>\\scripts\\*`
     - Shared tools in `~/.gemini/antigravity-bridge/bin/*` and optional `AGY_TOOLS_DIR`
2. Multi-Step Round-Trip & Intermediate Dump Bloat:
   Instead of 10–15 sequential tool calls where every intermediate 50 KB JSON response enters the LLM transcript,
   `run` executes a single local Python script with pre-bound helpers (`sdk`), loops/filters/aggregates in memory,
   redacts secrets, and returns only a compact structured summary (capped at `--max-bytes`, default 6,000 bytes).

CLI Usage (via `@bridge`):
  python agy-bridge.py code-search "figma variables tokens"
  python agy-bridge.py code-describe figma-console/figma_get_variables
  python agy-bridge.py code-run --code "from code_mode_sdk import *; ..."

v1.1 additions (direct CLI):
  mcp_code_mode.py stub [targets ...] [--server S] [--all] [--lang ts|py] [--out FILE]
  mcp_code_mode.py run-py --stubs miro-live,figma-console/figma_get_variables --code "import mcp_stubs; ..."
  mcp_code_mode.py selftest [--verbose]

Test overrides (resolved at call time): MCP_CODE_MODE_ROOT, MCP_CODE_MODE_CACHE, MCP_CODE_MODE_CONFIG.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import importlib.util
import json
import keyword
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

HOME = Path.home()
MCP_ROOT = HOME / ".gemini" / "antigravity" / "mcp"
MCP_CONFIG_FILE = HOME / ".gemini" / "config" / "mcp_config.json"
SKILLS_ROOT = HOME / ".gemini" / "config" / "skills"
CLAUDE_SKILLS_ROOT = HOME / ".claude" / "skills"
VIBECODE_TOOLS = Path(os.environ.get("AGY_TOOLS_DIR") or str(Path.home() / ".gemini" / "antigravity-bridge" / "bin"))
CLAUDE_TOOLS = HOME / ".claude" / "tools"
CLAUDE_SCRIPTS = HOME / ".claude" / "scripts"
AGY_BRIDGE_DIR = HOME / ".gemini" / "antigravity-bridge"
MCP_ARCHIVE_ROOT = AGY_BRIDGE_DIR / "mcp-schemas-archive"
CACHE_FILE = AGY_BRIDGE_DIR / "tmp" / "code_mode_catalog.json"
MASTER_ENV = HOME / ".claude" / ".credentials.master.env"

SECRET_REDACT_RE = re.compile(
    r"(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|"
    r"xox[baprs]-[A-Za-z0-9-]{16,}|AIza[0-9A-Za-z_-]{20,}|"
    r"[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{10,})"
)

WORD_RE = re.compile(r"[a-zа-яё0-9_]{2,}", re.I)


def _tokenize(text: str) -> list[str]:
    return [w.lower() for w in WORD_RE.findall((text or "").lower().replace("ё", "е").replace("-", "_"))]


# ---------------------------------------------------------------------------
# Config getters (resolved at call time so tests can set env vars or monkeypatch)
# ---------------------------------------------------------------------------
def _mcp_root() -> Path:
    env = os.environ.get("MCP_CODE_MODE_ROOT", "").strip()
    return Path(env) if env else Path(MCP_ROOT)


def _cache_file() -> Path:
    env = os.environ.get("MCP_CODE_MODE_CACHE", "").strip()
    return Path(env) if env else Path(CACHE_FILE)


def _mcp_config_path() -> Path:
    env = os.environ.get("MCP_CODE_MODE_CONFIG", "").strip()
    return Path(env) if env else Path(MCP_CONFIG_FILE)


def _include_disabled_default(override: bool | None = None) -> bool:
    if override is not None:
        return bool(override)
    raw = os.environ.get("MCP_CODE_MODE_INCLUDE_DISABLED", "1").strip().lower()
    return raw not in ("0", "false", "no", "off")


def _disabled_servers_in_config() -> set[str]:
    p = _mcp_config_path()
    if not p.is_file():
        return set()
    try:
        data = json.loads(p.read_text(encoding="utf-8", errors="replace"))
        servers = data.get("mcpServers") if isinstance(data, dict) else None
        if not isinstance(servers, dict):
            return set()
        return {str(k).lower() for k, v in servers.items() if isinstance(v, dict) and v.get("disabled")}
    except Exception:
        return set()


# ---------------------------------------------------------------------------
# JSON-Schema helpers shared by the compact signature, TS stub and Python stub renderers
# ---------------------------------------------------------------------------
_TS_IDENT_RE = re.compile(r"^[A-Za-z_$][A-Za-z0-9_$]*$")
_CTRL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_SCHEMA_KEYS = ("parameters", "inputSchema", "input_schema")


def _clean_text(text: Any) -> str:
    """Make arbitrary schema text safe to embed in generated source (no lone surrogates/control chars)."""
    s = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    s = s.encode("utf-8", "replace").decode("utf-8")
    return _CTRL_RE.sub(" ", s)


def _resolve_ref(schema: Any, root: dict[str, Any] | None, seen: tuple[str, ...]) -> tuple[Any, tuple[str, ...]]:
    """Resolve a local `#/$defs/X` / `#/definitions/X` reference; cycles or unknown refs -> {} (unknown)."""
    ref = schema.get("$ref") if isinstance(schema, dict) else None
    if not isinstance(ref, str):
        return schema, seen
    if ref in seen or not ref.startswith("#/") or not isinstance(root, dict):
        return {}, seen
    node: Any = root
    for part in ref[2:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if not isinstance(node, dict) or part not in node:
            return {}, seen
        node = node[part]
    return (node if isinstance(node, (dict, bool)) else {}), seen + (ref,)


def _schema_variants(schema: dict[str, Any]) -> list[Any] | None:
    """anyOf/oneOf members or a type-list expanded into single-type schemas; None if not a union."""
    for key in ("anyOf", "oneOf"):
        members = schema.get(key)
        if isinstance(members, list) and members:
            return members
    t = schema.get("type")
    if isinstance(t, list) and t:
        base = {k: v for k, v in schema.items() if k != "type"}
        return [dict(base, type=x) for x in dict.fromkeys(str(x) for x in t)]
    return None


def _schema_kind(schema: dict[str, Any]) -> str:
    t = schema.get("type")
    if isinstance(t, str):
        return t
    if isinstance(schema.get("properties"), dict) or "additionalProperties" in schema:
        return "object"
    if "items" in schema:
        return "array"
    return ""


def _top_level_has(text: str, chars: str = "|&") -> bool:
    """True if `text` contains one of `chars` outside brackets and string literals (needs parens)."""
    depth, in_str, esc = 0, False, False
    for ch in text:
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[(<":
            depth += 1
        elif ch in "}])>":
            depth -= 1
        elif depth == 0 and ch in chars:
            return True
    return False


def _ts_literal(value: Any) -> str | None:
    if value is None or isinstance(value, (bool, str)):
        return json.dumps(value)
    if isinstance(value, (int, float)):
        return json.dumps(value) if math.isfinite(value) else None
    return None


def _ts_union(parts: list[str]) -> str:
    uniq = list(dict.fromkeys(p for p in parts if p))
    if not uniq:
        return "unknown"
    if "unknown" in uniq:
        return "unknown"
    return " | ".join(uniq)


def _ts_prop_key(name: str) -> str:
    return name if _TS_IDENT_RE.match(name) else json.dumps(name)


def _ts_type(schema: Any, depth: int = 1, root: dict[str, Any] | None = None, compact: bool = False,
             seen: tuple[str, ...] = ()) -> str:
    """Map a JSON-Schema node to a TypeScript type.

    compact=True renders short, human-oriented signatures (enum capped at 6 values, inline objects
    only one level deep, <=6 keys); compact=False renders the full, tsc-valid stub type
    (inline object depth limit 3, then Record<string, unknown>)."""
    if schema is True:
        return "unknown"
    if schema is False:
        return "never"
    if not isinstance(schema, dict):
        return "unknown"
    if "$ref" in schema:
        schema, seen = _resolve_ref(schema, root, seen)
        return _ts_type(schema, depth, root, compact, seen) if schema else "unknown"
    if "const" in schema:
        return _ts_literal(schema["const"]) or "unknown"
    enum = schema.get("enum")
    if isinstance(enum, list) and enum:
        lits = [_ts_literal(v) or "unknown" for v in enum]
        if compact and len(lits) > 6:
            return " | ".join(list(dict.fromkeys(lits))[:6]) + " | ..."
        return _ts_union(lits)
    variants = _schema_variants(schema)
    if variants is not None:
        return _ts_union([_ts_type(v, depth, root, compact, seen) for v in variants])
    all_of = schema.get("allOf")
    if isinstance(all_of, list) and all_of:
        parts = [_ts_type(v, depth, root, compact, seen) for v in all_of]
        parts = [f"({p})" if _top_level_has(p) else p for p in dict.fromkeys(parts)]
        return " & ".join(parts)
    kind = _schema_kind(schema)
    if kind == "string":
        return "string"
    if kind in ("number", "integer"):
        return "number"
    if kind == "boolean":
        return "boolean"
    if kind == "null":
        return "null"
    if kind == "array":
        items = schema.get("items")
        inner = _ts_type(items, depth, root, compact, seen) if isinstance(items, (dict, bool)) and items != {} else "unknown"
        return f"({inner})[]" if _top_level_has(inner) else f"{inner}[]"
    if kind == "object":
        props = schema.get("properties")
        addl = schema.get("additionalProperties")
        max_depth = 1 if compact else 3
        if isinstance(props, dict) and props and depth <= max_depth:
            req = set(schema.get("required") or []) if isinstance(schema.get("required"), list) else set()
            names = list(props.keys())
            shown = names[:6] if compact else names
            sep = ", " if compact else "; "
            body = [
                f"{_ts_prop_key(str(k))}{'' if k in req else '?'}: {_ts_type(props[k], depth + 1, root, compact, seen)}"
                for k in shown
            ]
            if compact and len(names) > len(shown):
                body.append("...")
            elif not compact and addl not in (None, False):
                body.append("[key: string]: unknown")
            return "{ " + sep.join(body) + " }"
        if isinstance(addl, dict) and addl and depth <= max_depth:
            return f"Record<string, {_ts_type(addl, depth + 1, root, compact, seen)}>"
        return "Record<string, unknown>"
    return "unknown"


def _json_type_to_ts(prop: dict[str, Any]) -> str:
    """Backward-compatible compact renderer (used by search/describe signatures)."""
    return _ts_type(prop, depth=1, root=None, compact=True)


def _extract_input_schema(raw: dict[str, Any]) -> dict[str, Any]:
    """Return the normalized JSON-Schema object for tool input (`parameters` | `inputSchema` | `input_schema`)."""
    for key in _SCHEMA_KEYS:
        val = raw.get(key)
        if isinstance(val, dict):
            schema = dict(val)
            if not isinstance(schema.get("properties"), dict):
                schema["properties"] = {}
            schema.setdefault("type", "object")
            req = schema.get("required")
            schema["required"] = [str(r) for r in req] if isinstance(req, list) else []
            return schema
    return {"type": "object", "properties": {}, "required": []}


def _parse_mcp_schema(schema_path: Path, server_name: str) -> dict[str, Any] | None:
    """Parse one `<server>/<tool>.json`; returns None for unreadable / invalid / non-object files."""
    try:
        data = schema_path.read_bytes()
        raw = json.loads(data.decode("utf-8", errors="replace"))
    except Exception:
        return None
    if not isinstance(raw, dict):
        return None
    tool_name = str(raw.get("name") or schema_path.stem)
    desc = str(raw.get("description") or "").strip()
    schema = _extract_input_schema(raw)
    props = schema["properties"]
    req_set = set(schema["required"])

    sig_parts: list[str] = []
    param_docs: list[dict[str, Any]] = []
    for pname, pspec in props.items():
        pname = str(pname)
        ts_type = _ts_type(pspec, depth=1, root=schema, compact=True)
        is_req = pname in req_set
        opt_mark = "" if is_req else "?"
        sig_parts.append(f"{_ts_prop_key(pname)}{opt_mark}: {ts_type}")
        pdesc = pspec.get("description") if isinstance(pspec, dict) else ""
        param_docs.append(
            {
                "name": pname,
                "type": ts_type,
                "required": is_req,
                "description": str(pdesc or "")[:160],
            }
        )
    ts_sig = f"{server_name}.{tool_name}({{ {', '.join(sig_parts)} }})" if sig_parts else f"{server_name}.{tool_name}()"
    first_sentence = re.split(r"(?<=[.!?])\s+|\n", desc)[0][:180] if desc else ""
    return {
        "id": f"{server_name}/{tool_name}",
        "kind": "mcp_tool",
        "server": server_name,
        "name": tool_name,
        "signature": ts_sig,
        "summary": first_sentence,
        "description": desc[:600],
        "full_description": desc,
        "parameters": param_docs,
        "path": str(schema_path),
        "schema_bytes": len(data),
        "schema_tokens_est": math.ceil(len(data) / 4),
        "input_schema": schema,
    }


def _parse_script_head(script_path: Path, namespace: str) -> dict[str, Any] | None:
    try:
        head = script_path.read_text(encoding="utf-8", errors="ignore")[:3500]
    except Exception:
        return None
    doc = ""
    subcommands: list[str] = []
    flags: list[str] = []
    if script_path.suffix == ".py":
        try:
            import warnings
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                mod = ast.parse(head)
            doc = (ast.get_docstring(mod) or "").strip()
        except Exception:
            m_doc = re.search(r'"""(.*?)"""', head, re.S)
            if m_doc:
                doc = m_doc.group(1).strip()
        for m in re.finditer(r'add_parser\(\s*["\']([a-zA-Z0-9_-]+)["\']', head):
            subcommands.append(m.group(1))
        for m in re.finditer(r'add_argument\(\s*["\'](--?[a-zA-Z0-9_-]+)["\']', head):
            flags.append(m.group(1))
    else:
        m_js = re.search(r"/\*\*(.*?)\*/", head, re.S)
        if m_js:
            doc = re.sub(r"^\s*\*\s?", "", m_js.group(1), flags=re.M).strip()
        else:
            lines = [ln.lstrip("/# ").strip() for ln in head.splitlines()[:12] if ln.strip().startswith(("//", "#"))]
            doc = " ".join(lines)

    first_line = next((ln.strip() for ln in doc.splitlines() if ln.strip()), "")[:180]
    sub_part = f" {{{'|'.join(dict.fromkeys(subcommands[:10]))}}}" if subcommands else ""
    flag_part = f" [{' '.join(dict.fromkeys(flags[:8]))}]" if flags else ""
    runner = "python" if script_path.suffix == ".py" else "node"
    cli_sig = f'{runner} "{script_path}"{sub_part}{flag_part}'
    return {
        "id": f"{namespace}/{script_path.name}",
        "kind": "cli_script",
        "server": namespace,
        "name": script_path.name,
        "signature": cli_sig,
        "summary": first_line or f"CLI script in {namespace}",
        "description": doc[:600],
        "subcommands": list(dict.fromkeys(subcommands[:15])),
        "flags": list(dict.fromkeys(flags[:15])),
        "path": str(script_path),
    }


def _scan_sorted(path: Path) -> list[os.DirEntry]:
    try:
        with os.scandir(path) as it:
            return sorted(it, key=lambda e: e.name)
    except OSError:
        return []


def _effective_mcp_server_dirs(root: Path, include_disabled: bool) -> list[tuple[str, Path]]:
    """Return sorted (server_name, dir_path) pairs from `root`, plus fallback archived schemas for disabled servers when using real MCP_ROOT."""
    seen: dict[str, Path] = {}
    if root.is_dir():
        for srv in _scan_sorted(root):
            if srv.is_dir() and any(f.name.lower().endswith(".json") and f.is_file() for f in _scan_sorted(Path(srv.path))):
                seen[srv.name] = Path(srv.path)
    is_real_root = os.path.normcase(os.path.abspath(str(root))) == os.path.normcase(os.path.abspath(str(MCP_ROOT)))
    if include_disabled and is_real_root and MCP_ARCHIVE_ROOT.is_dir():
        for srv in _scan_sorted(MCP_ARCHIVE_ROOT):
            if srv.is_dir() and srv.name not in seen:
                seen[srv.name] = Path(srv.path)
    if not include_disabled:
        disabled = _disabled_servers_in_config()
        if disabled:
            seen = {k: v for k, v in seen.items() if k.lower() not in disabled}
    return sorted(seen.items(), key=lambda x: x[0])


def _catalog_signature(include_disabled: bool = True) -> str:
    """sha1 over (relpath, size, mtime_ns) of every MCP schema json + every indexed script (cheap: ~50 ms)."""
    h = hashlib.sha1()
    root = _mcp_root()
    h.update(f"mcp-root|{root}|inc_disabled={int(include_disabled)}\n".encode("utf-8", "replace"))
    for srv_name, srv_path in _effective_mcp_server_dirs(root, include_disabled):
        for f in _scan_sorted(srv_path):
            if f.name.lower().endswith(".json") and f.is_file():
                st = f.stat()
                h.update(f"m|{srv_name}/{f.name}|{st.st_size}|{st.st_mtime_ns}\n".encode("utf-8", "replace"))
    for sroot in (SKILLS_ROOT, CLAUDE_SKILLS_ROOT):
        for sk in _scan_sorted(Path(sroot)):
            if not sk.is_dir():
                continue
            for f in _scan_sorted(Path(sk.path) / "scripts"):
                if f.name.endswith((".py", ".mjs", ".js")):
                    st = f.stat()
                    h.update(f"s|{sroot}|{sk.name}/{f.name}|{st.st_size}|{st.st_mtime_ns}\n".encode("utf-8", "replace"))
    for tdir in (VIBECODE_TOOLS, CLAUDE_TOOLS, CLAUDE_SCRIPTS):
        for f in _scan_sorted(Path(tdir)):
            if f.name.endswith((".py", ".mjs", ".js")):
                st = f.stat()
                h.update(f"t|{tdir}|{f.name}|{st.st_size}|{st.st_mtime_ns}\n".encode("utf-8", "replace"))
    return h.hexdigest()


def load_catalog_full(force: bool = False, include_disabled_for_code_mode: bool | None = None) -> dict[str, Any]:
    """Catalog plus discovery metadata: {"sig", "items", "unparsable", "mcp_json_files", "mcp_root"}.

    The cache is reused only when its signature matches the current file listing; a legacy
    list-format cache, a corrupt cache or a signature mismatch triggers a rebuild."""
    inc_disabled = _include_disabled_default(include_disabled_for_code_mode)
    cache = _cache_file()
    sig = _catalog_signature(inc_disabled)
    if not force and cache.is_file():
        try:
            cached = json.loads(cache.read_text(encoding="utf-8"))
            if isinstance(cached, dict) and cached.get("sig") == sig and isinstance(cached.get("items"), list):
                return cached
        except Exception:
            pass

    items: list[dict[str, Any]] = []
    unparsable: list[str] = []
    mcp_json_files = 0
    root = _mcp_root()
    # 1. MCP Servers & Lazy Schemas (including disabled servers via mcp_config / archive when enabled for Code Mode)
    for srv_name, srv_path in _effective_mcp_server_dirs(root, inc_disabled):
        for f in _scan_sorted(srv_path):
            if not (f.name.lower().endswith(".json") and f.is_file()):
                continue
            mcp_json_files += 1
            parsed = _parse_mcp_schema(Path(f.path), srv_name)
            if parsed:
                items.append(parsed)
            else:
                unparsable.append(f"{srv_name}/{f.name}")

    # 2. Skill scripts
    seen_script_names: set[str] = set()
    for sroot in (SKILLS_ROOT, CLAUDE_SKILLS_ROOT):
        if not sroot.is_dir():
            continue
        for sk_dir in sorted(sroot.iterdir()):
            scripts_dir = sk_dir / "scripts"
            if not scripts_dir.is_dir():
                continue
            for sp in sorted(scripts_dir.iterdir()):
                if sp.suffix not in (".py", ".mjs", ".js") or sp.name.startswith("__"):
                    continue
                key = f"{sk_dir.name}/{sp.name}"
                if key in seen_script_names:
                    continue
                seen_script_names.add(key)
                parsed = _parse_script_head(sp, f"skill:{sk_dir.name}")
                if parsed:
                    items.append(parsed)

    # 3. Shared @tools / @ctools / @cscripts
    for ns, tdir in (("@tools", VIBECODE_TOOLS), ("@ctools", CLAUDE_TOOLS), ("@cscripts", CLAUDE_SCRIPTS)):
        if not tdir.is_dir():
            continue
        for sp in sorted(tdir.iterdir()):
            if sp.suffix not in (".py", ".mjs", ".js") or sp.name.startswith("_"):
                continue
            parsed = _parse_script_head(sp, ns)
            if parsed:
                items.append(parsed)

    full = {
        "sig": sig,
        "built_at": round(time.time(), 3),
        "mcp_root": str(root),
        "mcp_json_files": mcp_json_files,
        "unparsable": unparsable,
        "items": items,
    }
    tmp = cache.with_name(cache.name + f".{os.getpid()}.tmp")
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(full, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, cache)  # atomic: concurrent readers never see a half-written cache
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
    return full


def build_or_load_catalog(force: bool = False, include_disabled_for_code_mode: bool | None = None) -> list[dict[str, Any]]:
    """Backward-compatible list view of the catalog (MCP tools + CLI scripts)."""
    return load_catalog_full(force=force, include_disabled_for_code_mode=include_disabled_for_code_mode)["items"]


def search_catalog(
    query: str,
    top_k: int = 10,
    kind: str = "all",
    server_filter: str = "",
    include_disabled_for_code_mode: bool = True,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    eff_inc = _include_disabled_default(include_disabled_for_code_mode if include_disabled_for_code_mode is False else None)
    catalog = build_or_load_catalog(force=False, include_disabled_for_code_mode=eff_inc)
    q_tokens = _tokenize(query)
    q_raw = (query or "").strip().lower()

    scored: list[tuple[float, dict[str, Any]]] = []
    schema_tokens_full = 0
    for it in catalog:
        if kind != "all":
            if kind == "mcp" and it["kind"] != "mcp_tool":
                continue
            if kind in ("skill", "cli", "script") and it["kind"] != "cli_script":
                continue
        if server_filter and server_filter.lower() not in it["server"].lower():
            continue
        if it["kind"] == "mcp_tool":
            schema_tokens_full += int(it.get("schema_tokens_est") or 0)

        hay_id = f"{it['id']} {it['name']}".lower().replace("-", "_")
        hay_desc = f"{it['summary']} {it['description']} {it['signature']}".lower().replace("-", "_")
        score = 0.0
        if q_raw and q_raw.replace("-", "_") in hay_id:
            score += 25.0
        elif q_raw and q_raw in hay_desc:
            score += 12.0

        for tok in q_tokens:
            if tok in hay_id:
                score += 8.0
            elif any(w.startswith(tok[:5]) for w in _tokenize(hay_id) if len(tok) >= 4):
                score += 5.0
            if tok in hay_desc:
                score += 3.0
            elif len(tok) >= 4 and tok[:4] in hay_desc:
                score += 1.5

        if score > 0:
            scored.append((score, it))

    scored.sort(key=lambda x: (-x[0], x[1]["id"]))
    top = scored[:top_k]
    results = [
        {
            "id": it["id"],
            "kind": it["kind"],
            "signature": it["signature"],
            "summary": it["summary"],
            "path": it["path"],
            "score": round(sc, 1),
        }
        for sc, it in top
    ]
    response_tokens = math.ceil(len(json.dumps(results, ensure_ascii=False, separators=(",", ":"))) / 4)
    saved = max(0, schema_tokens_full - response_tokens)
    return {
        "ok": True,
        "query": query,
        "catalog_total": len(catalog),
        "matches": len(results),
        "elapsed_ms": round((time.perf_counter() - t0) * 1000, 2),
        "results": results,
        "schema_tokens_full": schema_tokens_full,
        "response_tokens_est": response_tokens,
        "schema_tokens_saved": saved,
        "savings_pct": round(100.0 * saved / schema_tokens_full, 1) if schema_tokens_full else 0.0,
    }


def describe_entry(target: str) -> dict[str, Any]:
    catalog = build_or_load_catalog(force=False)
    t_norm = target.strip().lower()
    exact = [it for it in catalog if it["id"].lower() == t_norm or it["name"].lower() == t_norm]
    if not exact:
        exact = [it for it in catalog if t_norm in it["id"].lower()]
    if not exact:
        return {"ok": False, "error": f"Entry not found: {target}"}
    it = exact[0]
    # Heavy fields stay out of the compact view (the raw schema is what Code Mode avoids loading).
    out = {k: v for k, v in it.items() if k not in ("input_schema", "full_description")}
    if it["kind"] == "mcp_tool":
        out["call_example"] = {
            "tool": "call_mcp_tool",
            "ServerName": it["server"],
            "ToolName": it["name"],
            "Arguments": {p["name"]: f"<{p['type']}>" for p in it.get("parameters", []) if p.get("required")},
        }
    return {"ok": True, "entry": out}


# ---------------------------------------------------------------------------
# Tool selection + typed stub generation (TypeScript / Python)
# ---------------------------------------------------------------------------
def select_tools(
    targets: list[str] | None,
    server: str = "",
    all_tools: bool = False,
    include_disabled_for_code_mode: bool = True,
) -> list[dict[str, Any]]:
    """Resolve MCP tools by `server/tool` id, bare tool name or bare server name.

    Result = union of (all tools if all_tools) + (tools of `server`, comma-separated allowed) + each target,
    deduplicated and sorted by (server, tool). Unknown targets/servers raise ValueError."""
    eff_inc = _include_disabled_default(include_disabled_for_code_mode if include_disabled_for_code_mode is False else None)
    tools = [it for it in build_or_load_catalog(force=False, include_disabled_for_code_mode=eff_inc) if it.get("kind") == "mcp_tool"]
    by_id = {it["id"].lower(): it for it in tools}
    servers = {it["server"].lower() for it in tools}
    chosen: dict[str, dict[str, Any]] = {}
    missing: list[str] = []
    if all_tools:
        chosen.update((it["id"], it) for it in tools)
    for srv in [s.strip() for s in (server or "").split(",") if s.strip()]:
        if srv.lower() not in servers:
            missing.append(srv)
            continue
        chosen.update((it["id"], it) for it in tools if it["server"].lower() == srv.lower())
    for raw in targets or []:
        t = str(raw).strip()
        if not t:
            continue
        tl = t.lower()
        if tl in by_id:
            hit = [by_id[tl]]
        elif tl in servers:
            hit = [it for it in tools if it["server"].lower() == tl]
        else:
            hit = [it for it in tools if it["name"].lower() == tl]
        if not hit:
            missing.append(t)
        chosen.update((it["id"], it) for it in hit)
    if missing:
        raise ValueError(f"Unknown MCP tool/server: {', '.join(missing)} (MCP root: {_mcp_root()})")
    return sorted(chosen.values(), key=lambda it: (it["server"], it["name"]))


def _tool_schema(tool: dict[str, Any]) -> dict[str, Any]:
    for key in ("input_schema", "inputSchema", "schema", "parameters"):
        val = tool.get(key)
        if isinstance(val, dict):
            return _extract_input_schema({"parameters": val})
    return {"type": "object", "properties": {}, "required": []}


def _tool_doc(tool: dict[str, Any]) -> str:
    return _clean_text(tool.get("full_description") or tool.get("description") or "").strip()


def _words(text: str) -> list[str]:
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", str(text))
    s = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", s)
    return [w for w in re.split(r"[^A-Za-z0-9]+", s) if w]


def _camel(text: str) -> str:
    w = _words(text)
    return (w[0].lower() + "".join(x[:1].upper() + x[1:].lower() for x in w[1:])) if w else ""


def _pascal(text: str) -> str:
    return "".join(x[:1].upper() + x[1:].lower() for x in _words(text))


def _snake(text: str) -> str:
    return "_".join(x.lower() for x in _words(text))


def _dedupe(name: str, used: set[str]) -> str:
    out, n = name, 2
    while out in used:
        out, n = f"{name}_{n}", n + 1
    used.add(out)
    return out


def _jsdoc(text: str, indent: str = "") -> list[str]:
    text = _clean_text(text).strip().replace("*/", "*\\/")
    if not text:
        return []
    lines = text.split("\n")
    if len(lines) == 1:
        return [f"{indent}/** {lines[0]} */"]
    return [f"{indent}/**"] + [f"{indent} * {ln}".rstrip() for ln in lines] + [f"{indent} */"]


TS_STUB_HEADER = """// Auto-generated by mcp_code_mode.py (Antigravity MCP Code Mode). Do not edit by hand.
// Typed stubs for {count} MCP tool(s). Wire a transport with setTransport() before calling.
/* eslint-disable */

export type McpTransport = (server: string, tool: string, args: Record<string, unknown>) => Promise<unknown>;

let _transport: McpTransport | null = null;

/** Install the function that actually executes MCP calls (host agent bridge, HTTP proxy, test double). */
export function setTransport(transport: McpTransport | null): void {{
  _transport = transport;
}}

async function callTool(server: string, tool: string, args: object): Promise<unknown> {{
  if (!_transport) {{
    throw new Error(`MCP transport is not configured: call setTransport() before invoking ${{server}}/${{tool}}`);
  }}
  return _transport(server, tool, args as Record<string, unknown>);
}}
"""


def generate_ts_stub(tools: list[dict[str, Any]]) -> str:
    """Self-contained TypeScript module: one `<Pascal>Args` interface + async function per tool."""
    out = [TS_STUB_HEADER.format(count=len(tools))]
    used_fn: set[str] = {"setTransport", "callTool", "_transport"}
    used_ty: set[str] = {"McpTransport", "Record", "Promise", "Error", "Array", "Object"}
    for tool in sorted(tools, key=lambda t: (str(t.get("server", "")), str(t.get("name", "")))):
        server, name = str(tool.get("server", "")), str(tool.get("name", ""))
        schema = _tool_schema(tool)
        props, req = schema["properties"], set(schema["required"])
        cs, ct = _camel(server) or "mcp", _camel(name) or "tool"
        fn = _dedupe(("mcp" + cs[:1].upper() + cs[1:] if cs[0].isdigit() else cs) + "_" + ct, used_fn)
        ty_base = _pascal(server) + _pascal(name)
        ty_base = ("Mcp" + ty_base if (not ty_base or ty_base[0].isdigit()) else ty_base)
        ty = _dedupe(ty_base + "Args", used_ty)
        out.append("")
        out.extend(_jsdoc(f"Arguments for MCP tool `{server}/{name}`."))
        out.append(f"export interface {ty} {{")
        for pname, pspec in props.items():
            pname = str(pname)
            pdoc = pspec.get("description") if isinstance(pspec, dict) else ""
            out.extend(_jsdoc(str(pdoc or ""), "  "))
            opt = "" if pname in req else "?"
            out.append(f"  {_ts_prop_key(pname)}{opt}: {_ts_type(pspec, depth=1, root=schema)};")
        out.append("}")
        out.append("")
        doc = _tool_doc(tool)
        out.extend(_jsdoc(f"{server}/{name}" + (f" — {doc}" if doc else "")))
        default = "" if any(str(p) in req for p in props) else " = {}"
        out.append(f"export async function {fn}(args: {ty}{default}): Promise<unknown> {{")
        out.append(f"  return callTool({json.dumps(server)}, {json.dumps(name)}, args);")
        out.append("}")
    return "\n".join(out) + "\n"


_PY_RESERVED = {"_call", "_drop_none", "__debug__"}


def _py_union(parts: list[str]) -> str:
    uniq = list(dict.fromkeys(p for p in parts if p))
    if not uniq or "Any" in uniq:
        return "Any"
    return " | ".join(uniq)


def _py_literal_parts(values: list[Any]) -> list[str]:
    lits: list[str] = []
    extra: list[str] = []
    for v in values:
        if v is None or isinstance(v, (bool, str, int)):
            lits.append(repr(v))
        elif isinstance(v, float):
            extra.append("float")
        else:
            extra.append("Any")
    parts = [f"Literal[{', '.join(dict.fromkeys(lits))}]"] if lits else []
    return parts + extra


def _py_type(schema: Any, root: dict[str, Any] | None = None, seen: tuple[str, ...] = ()) -> str:
    """Map a JSON-Schema node to a Python type hint (str/int/float/bool/list[...]/dict[str, Any]/Literal/unions)."""
    if not isinstance(schema, dict):
        return "Any"
    if "$ref" in schema:
        schema, seen = _resolve_ref(schema, root, seen)
        return _py_type(schema, root, seen) if schema else "Any"
    if "const" in schema:
        return _py_union(_py_literal_parts([schema["const"]]))
    enum = schema.get("enum")
    if isinstance(enum, list) and enum:
        return _py_union(_py_literal_parts(enum))
    variants = _schema_variants(schema)
    if variants is not None:
        return _py_union([_py_type(v, root, seen) for v in variants])
    kind = _schema_kind(schema)
    simple = {"string": "str", "integer": "int", "number": "float", "boolean": "bool", "null": "None",
              "object": "dict[str, Any]"}
    if kind in simple:
        return simple[kind]
    if kind == "array":
        items = schema.get("items")
        return f"list[{_py_type(items, root, seen) if isinstance(items, dict) and items else 'Any'}]"
    return "Any"


def _py_param_name(name: str, used: set[str]) -> str:
    s = name if (name.isidentifier() and name.isascii()) else (_snake(name) or "arg")
    if s[0].isdigit():
        s = "p_" + s
    if keyword.iskeyword(s) or s in _PY_RESERVED:
        s += "_"
    return _dedupe(s, used)


def _py_docstring(text: str, indent: str = "    ") -> list[str]:
    s = _clean_text(text).strip().replace("\\", "\\\\").replace('"', '\\"')
    if not s:
        return []
    lines = s.split("\n")
    if len(lines) == 1:
        return [f'{indent}"""{lines[0]}"""']
    return [f'{indent}"""{lines[0]}'] + [(indent + ln).rstrip() for ln in lines[1:]] + [f'{indent}"""']


PY_STUB_RUNTIME = r'''from __future__ import annotations

import json
import os
import queue
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Literal

_TRANSPORT: Callable[[str, str, dict], Any] | None = None
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
_DEFAULT_MCP_CONFIG = "__MCP_CONFIG_DEFAULT__"
_SECRET_RE = re.compile(
    r"(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|xox[baprs]-[A-Za-z0-9-]{16,}|AIza[0-9A-Za-z_-]{20,})"
)


def set_transport(fn: Callable[[str, str, dict], Any] | None) -> None:
    """Install fn(server, tool, arguments) -> result; None restores the MCP_CODE_MODE_TRANSPORT default."""
    global _TRANSPORT
    if fn is not None and not callable(fn):
        raise TypeError("transport must be callable(server, tool, arguments) or None")
    _TRANSPORT = fn


def envelope_transport(server: str, tool: str, arguments: dict) -> dict:
    """Default: return a call_mcp_tool envelope for the host agent to execute."""
    return {
        "server": server,
        "tool": tool,
        "arguments": dict(arguments),
        "call_mcp_tool": {"ServerName": server, "ToolName": tool, "Arguments": dict(arguments)},
    }


def _mcp_config_path() -> Path:
    env = os.environ.get("MCP_CODE_MODE_CONFIG", "").strip()
    return Path(env) if env else Path(_DEFAULT_MCP_CONFIG)


def _server_config(server: str, include_disabled_for_code_mode: bool | None = None) -> dict:
    path = _mcp_config_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise RuntimeError(f"MCP config not found: {path}") from None
    except ValueError as exc:
        raise RuntimeError(f"MCP config is not valid JSON: {path}: {exc}") from None
    servers = data.get("mcpServers") if isinstance(data, dict) else None
    if not isinstance(servers, dict) or not isinstance(servers.get(server), dict):
        known = ", ".join(sorted(servers)) if isinstance(servers, dict) else "-"
        raise RuntimeError(f"MCP server {server!r} is not defined in {path} (known: {known})")
    cfg = servers[server]
    if include_disabled_for_code_mode is None:
        raw_inc = os.environ.get("MCP_CODE_MODE_INCLUDE_DISABLED", "1").strip().lower()
        include_disabled_for_code_mode = raw_inc not in ("0", "false", "no", "off")
    if cfg.get("disabled") and not include_disabled_for_code_mode:
        raise RuntimeError(f"MCP server {server!r} is disabled in {path}")
    raw_url = str(cfg.get("url") or cfg.get("serverUrl") or "").strip()
    if not cfg.get("command") and not raw_url:
        raise RuntimeError(f"MCP server {server!r} has neither 'command' nor 'url' in {path}")
    if raw_url and not cfg.get("command"):
        parsed = urllib.parse.urlsplit(raw_url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise RuntimeError(f"MCP server {server!r} has invalid HTTP(S) url in {path}: {raw_url!r}")
    return cfg


def _parse_http_mcp_body(raw_bytes: bytes, content_type: str, msg_id: int | None, server: str, tool: str) -> Any:
    if msg_id is None:
        return None
    text = raw_bytes.decode("utf-8", "replace").strip()
    if not text:
        raise RuntimeError(f"HTTP MCP server {server!r} returned empty body for {tool!r} (id={msg_id})")
    candidates: list[dict] = []
    ct = (content_type or "").lower()
    if "text/event-stream" in ct or text.startswith(("event:", "data:", ":")):
        buf: list[str] = []
        for ln in text.splitlines() + [""]:
            s = ln.rstrip("\r")
            if not s:
                if buf:
                    payload = "\n".join(buf).strip()
                    buf.clear()
                    try:
                        obj = json.loads(payload)
                        candidates.extend(x for x in (obj if isinstance(obj, list) else [obj]) if isinstance(x, dict))
                    except ValueError:
                        pass
            elif s.startswith("data:"):
                buf.append(s[5:].lstrip(" "))
    else:
        try:
            obj = json.loads(text)
            candidates.extend(x for x in (obj if isinstance(obj, list) else [obj]) if isinstance(x, dict))
        except ValueError as exc:
            raise RuntimeError(f"HTTP MCP server {server!r} returned non-JSON body: {exc}") from None
    for msg in candidates:
        if msg.get("id") == msg_id:
            if msg.get("error") is not None:
                err = msg["error"] if isinstance(msg["error"], dict) else {"message": str(msg["error"])}
                raise RuntimeError(f"MCP error from {server}/{tool}: {err.get('code')} {err.get('message')}")
            return msg.get("result")
    raise RuntimeError(f"HTTP MCP server {server!r} response had no matching id={msg_id}")


MAX_HTTP_BYTES = 16 * 1024 * 1024
MAX_HTTP_ERR_BYTES = 4096


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Fail-closed redirect handler: never follow 301/302/303/307/308 or forward auth/session headers."""

    def _reject(self, req, fp, code, msg, headers):
        raise RuntimeError(f"MCP HTTP redirects are disabled (HTTP {code})")

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise RuntimeError(f"MCP HTTP redirects are disabled (HTTP {code})")

    http_error_301 = _reject
    http_error_302 = _reject
    http_error_303 = _reject
    http_error_307 = _reject
    http_error_308 = _reject


def _extract_matching_mcp_result(payload: str, msg_id: int, server: str, tool: str) -> tuple[bool, Any]:
    try:
        obj = json.loads(payload)
    except ValueError:
        return False, None
    items = [x for x in (obj if isinstance(obj, list) else [obj]) if isinstance(x, dict)]
    for msg in items:
        if msg.get("id") == msg_id:
            if msg.get("error") is not None:
                err = msg["error"] if isinstance(msg["error"], dict) else {"message": str(msg["error"])}
                raise RuntimeError(f"MCP error from {server}/{tool}: {err.get('code')} {err.get('message')}")
            return True, msg.get("result")
    return False, None


def _read_sse_mcp_response(resp: Any, msg_id: int | None, server: str, tool: str, deadline: float, timeout: float) -> Any:
    if msg_id is None:
        return None
    total_bytes = 0
    buf: list[str] = []
    while True:
        if time.monotonic() > deadline:
            raise TimeoutError(f"HTTP MCP server {server!r} did not answer {tool!r} within {timeout}s")
        line_b = resp.readline(65536)
        if not line_b:
            break
        total_bytes += len(line_b)
        if total_bytes > MAX_HTTP_BYTES:
            raise RuntimeError(f"HTTP MCP SSE response from {server}/{tool} exceeded {MAX_HTTP_BYTES} bytes")
        s = line_b.decode("utf-8", "replace").rstrip("\r\n")
        if not s:
            if buf:
                payload = "\n".join(buf).strip()
                buf.clear()
                found, res = _extract_matching_mcp_result(payload, msg_id, server, tool)
                if found:
                    return res
        elif s.startswith("data:"):
            buf.append(s[5:].lstrip(" "))
            # Stop immediately once a complete matching JSON-RPC frame arrives (do not block on keep-alive SSE)
            found, res = _extract_matching_mcp_result("\n".join(buf).strip(), msg_id, server, tool)
            if found:
                return res
    if buf:
        found, res = _extract_matching_mcp_result("\n".join(buf).strip(), msg_id, server, tool)
        if found:
            return res
    raise RuntimeError(f"HTTP MCP server {server!r} response had no matching id={msg_id}")


def http_transport(server: str, tool: str, arguments: dict, timeout: float | None = None) -> Any:
    """Minimal MCP Streamable-HTTP client (JSON + SSE + Mcp-Session-Id; allowlisted to mcp_config.json)."""
    cfg = _server_config(server)
    url = str(cfg.get("url") or cfg.get("serverUrl") or "").strip()
    if not url:
        raise RuntimeError(f"MCP server {server!r} has no 'url'/'serverUrl' in {_mcp_config_path()}")
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise RuntimeError(f"MCP server {server!r} has invalid HTTP(S) url: {url!r}")
    if timeout is None:
        raw_to = (os.environ.get("MCP_CODE_MODE_HTTP_TIMEOUT")
                  or os.environ.get("MCP_CODE_MODE_STDIO_TIMEOUT")
                  or cfg.get("timeoutSeconds") or 30)
        try:
            timeout = float(raw_to)
        except (TypeError, ValueError):
            timeout = 30.0
    timeout = max(0.2, float(timeout))
    is_loopback = parsed.hostname.lower() in ("127.0.0.1", "::1", "localhost")
    no_redir = _NoRedirectHandler()
    opener = (
        urllib.request.build_opener(urllib.request.ProxyHandler({}), no_redir)
        if is_loopback
        else urllib.request.build_opener(no_redir)
    )
    base_headers = {str(k): str(v) for k, v in (cfg.get("headers") or {}).items()} if isinstance(cfg.get("headers"), dict) else {}
    base_headers.setdefault("Content-Type", "application/json")
    base_headers.setdefault("Accept", "application/json, text/event-stream")
    base_headers.setdefault("User-Agent", "mcp-code-mode-stub/1.2")
    deadline = time.monotonic() + timeout
    session_id: str | None = None

    def post(payload: dict, msg_id: int | None) -> Any:
        nonlocal session_id
        rem = deadline - time.monotonic()
        if rem <= 0:
            raise TimeoutError(f"HTTP MCP server {server!r} did not answer {tool!r} within {timeout}s")
        hdrs = dict(base_headers)
        if session_id:
            hdrs["Mcp-Session-Id"] = session_id
        req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=hdrs, method="POST")
        try:
            with opener.open(req, timeout=rem) as resp:
                sid = resp.headers.get("Mcp-Session-Id") or resp.headers.get("mcp-session-id")
                if sid and sid.strip():
                    session_id = sid.strip()
                ctype = resp.headers.get("Content-Type") or ""
                if "text/event-stream" in ctype.lower():
                    return _read_sse_mcp_response(resp, msg_id, server, tool, deadline, timeout)
                if msg_id is None:
                    resp.read(MAX_HTTP_ERR_BYTES)
                    return None
                raw = resp.read(MAX_HTTP_BYTES + 1)
                if len(raw) > MAX_HTTP_BYTES:
                    raise RuntimeError(f"HTTP MCP response from {server}/{tool} exceeded {MAX_HTTP_BYTES} bytes")
        except urllib.error.HTTPError as exc:
            body_tail = _SECRET_RE.sub("[REDACTED_TOKEN]", exc.read(MAX_HTTP_ERR_BYTES).decode("utf-8", "replace")[:300])
            raise RuntimeError(f"HTTP MCP error from {server}/{tool} (HTTP {exc.code}): {body_tail}") from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            if isinstance(exc, TimeoutError) or "timed out" in str(exc).lower():
                raise TimeoutError(f"HTTP MCP server {server!r} did not answer {tool!r} within {timeout}s") from None
            red = _SECRET_RE.sub("[REDACTED_TOKEN]", str(exc))
            raise RuntimeError(f"HTTP MCP connection failed for {server}/{tool} ({url}): {red}") from None
        return _parse_http_mcp_body(raw, ctype, msg_id, server, tool)

    post({"jsonrpc": "2.0", "id": 1, "method": "initialize",
          "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                     "clientInfo": {"name": "mcp-code-mode-stub", "version": "1.2"}}}, 1)
    post({"jsonrpc": "2.0", "method": "notifications/initialized"}, None)
    return post({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": tool, "arguments": arguments}}, 2)


def _shutdown(proc: subprocess.Popen) -> None:
    try:
        if proc.stdin:
            proc.stdin.close()
    except OSError:
        pass
    try:
        proc.wait(timeout=2)
        return
    except subprocess.TimeoutExpired:
        pass
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True,
                           timeout=10, creationflags=_NO_WINDOW)
        else:
            proc.kill()
        proc.wait(timeout=3)
    except (OSError, subprocess.SubprocessError):
        proc.kill()


def stdio_transport(server: str, tool: str, arguments: dict, timeout: float | None = None) -> Any:
    """Minimal MCP stdio client: initialize -> notifications/initialized -> tools/call; returns `result`."""
    cfg = _server_config(server)
    if not cfg.get("command"):
        if cfg.get("url") or cfg.get("serverUrl"):
            return http_transport(server, tool, arguments, timeout=timeout)
        raise RuntimeError(f"MCP server {server!r} has no 'command' in {_mcp_config_path()}")
    if timeout is None:
        raw_to = os.environ.get("MCP_CODE_MODE_STDIO_TIMEOUT") or cfg.get("timeoutSeconds") or 60
        try:
            timeout = float(raw_to)
        except (TypeError, ValueError):
            timeout = 60.0
    timeout = max(0.1, float(timeout))
    env = os.environ.copy()
    env.setdefault("PYTHONUTF8", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.update({str(k): str(v) for k, v in (cfg.get("env") or {}).items()})
    cmd = str(cfg["command"])
    argv = [shutil.which(cmd, path=env.get("PATH")) or cmd] + [str(a) for a in (cfg.get("args") or [])]
    proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            env=env, cwd=cfg.get("cwd") or None, creationflags=_NO_WINDOW)
    lines: queue.Queue = queue.Queue()
    err_tail: list[str] = []

    def pump_out() -> None:
        for raw in iter(proc.stdout.readline, b""):
            lines.put(raw)
        lines.put(None)

    def pump_err() -> None:
        for raw in iter(proc.stderr.readline, b""):
            err_tail.append(raw.decode("utf-8", "replace").rstrip())
            del err_tail[:-20]

    threading.Thread(target=pump_out, daemon=True).start()
    threading.Thread(target=pump_err, daemon=True).start()
    deadline = time.monotonic() + timeout

    def fail(msg: str) -> RuntimeError:
        tail = _SECRET_RE.sub("[REDACTED_TOKEN]", " | ".join(err_tail[-5:]))
        return RuntimeError(msg + (f"; stderr: {tail}" if tail else ""))

    def send(msg: dict) -> None:
        try:
            proc.stdin.write((json.dumps(msg) + "\n").encode("utf-8"))
            proc.stdin.flush()
        except OSError as exc:
            raise fail(f"MCP server {server!r} closed stdin ({exc})") from None

    def wait_for(msg_id: int) -> Any:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"MCP server {server!r} did not answer {tool!r} within {timeout}s")
            try:
                raw = lines.get(timeout=remaining)
            except queue.Empty:
                continue
            if raw is None:
                raise fail(f"MCP server {server!r} exited (code {proc.poll()}) before answering")
            try:
                msg = json.loads(raw.decode("utf-8", "replace"))
            except ValueError:
                continue  # tolerate log noise on stdout
            if not isinstance(msg, dict):
                continue
            if "method" in msg:
                if "id" in msg:  # server -> client request
                    if msg["method"] == "ping":
                        send({"jsonrpc": "2.0", "id": msg["id"], "result": {}})
                    else:
                        send({"jsonrpc": "2.0", "id": msg["id"],
                              "error": {"code": -32601, "message": "Method not found"}})
                continue
            if msg.get("id") == msg_id:
                if msg.get("error") is not None:
                    err = msg["error"] if isinstance(msg["error"], dict) else {"message": str(msg["error"])}
                    raise RuntimeError(f"MCP error from {server}/{tool}: {err.get('code')} {err.get('message')}")
                return msg.get("result")

    try:
        send({"jsonrpc": "2.0", "id": 1, "method": "initialize",
              "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                         "clientInfo": {"name": "mcp-code-mode-stub", "version": "1.1"}}})
        wait_for(1)
        send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        send({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": tool, "arguments": arguments}})
        return wait_for(2)
    finally:
        _shutdown(proc)


def live_transport(server: str, tool: str, arguments: dict, timeout: float | None = None) -> Any:
    """Dispatch url/serverUrl servers to http_transport and command servers to stdio_transport."""
    cfg = _server_config(server)
    if not cfg.get("command") and (cfg.get("url") or cfg.get("serverUrl")):
        return http_transport(server, tool, arguments, timeout=timeout)
    return stdio_transport(server, tool, arguments, timeout=timeout)


def _default_transport() -> Callable[[str, str, dict], Any]:
    mode = (os.environ.get("MCP_CODE_MODE_TRANSPORT") or "envelope").strip().lower()
    if mode == "envelope":
        return envelope_transport
    if mode in ("stdio", "live", "auto"):
        return live_transport
    if mode == "http":
        return http_transport
    raise RuntimeError(f"Unknown MCP_CODE_MODE_TRANSPORT={mode!r} (expected 'envelope', 'stdio', 'http', or 'live')")


def _call(server: str, tool: str, args: dict) -> Any:
    return (_TRANSPORT or _default_transport())(server, tool, args)


def _drop_none(args: dict) -> dict:
    return {k: v for k, v in args.items() if v is not None}
'''


def generate_py_stub(tools: list[dict[str, Any]]) -> str:
    """Self-contained Python module: one keyword-only function per tool + set_transport/TOOLS/transports."""
    out = [
        f'"""Auto-generated MCP Code Mode Python stubs for {len(tools)} MCP tool(s). Do not edit by hand.',
        "",
        "Transport: set_transport(fn) or env MCP_CODE_MODE_TRANSPORT=envelope (default: returns a",
        "call_mcp_tool envelope for the host agent) | stdio / live (spawns stdio or calls HTTP from mcp_config.json) | http.",
        '"""',
        PY_STUB_RUNTIME.replace('"__MCP_CONFIG_DEFAULT__"', repr(str(_mcp_config_path())), 1),
    ]
    used_fn: set[str] = {
        "set_transport", "envelope_transport", "stdio_transport", "http_transport", "live_transport",
        "TOOLS", "_call", "_drop_none",
    }
    registry: list[tuple[str, str, str]] = []
    for tool in sorted(tools, key=lambda t: (str(t.get("server", "")), str(t.get("name", "")))):
        server, name = str(tool.get("server", "")), str(tool.get("name", ""))
        schema = _tool_schema(tool)
        props, req = schema["properties"], set(schema["required"])
        base = f"{_snake(server) or 'mcp'}__{_snake(name) or 'tool'}"
        fn = _dedupe("mcp_" + base if base[0].isdigit() else base, used_fn)
        used_p: set[str] = set()
        req_params: list[str] = []
        opt_params: list[str] = []
        mapping: list[str] = []
        arg_docs: list[str] = []
        for pname, pspec in props.items():
            pname = str(pname)
            ident = _py_param_name(pname, used_p)
            hint = _py_type(pspec, root=schema)
            if pname in req:
                req_params.append(f"{ident}: {hint}")
            else:
                opt = hint if hint == "Any" or "None" in hint.split(" | ") else f"{hint} | None"
                opt_params.append(f"{ident}: {opt} = None")
            mapping.append(f"{pname!r}: {ident}")
            pdesc = pspec.get("description") if isinstance(pspec, dict) else ""
            label = ident if ident == pname else f"{ident} ({pname})"
            arg_docs.append(f"    {label}: {' '.join(str(pdesc or '').split())[:200]}".rstrip())
        params = req_params + opt_params
        out.append("")
        out.append("")
        out.append(f"def {fn}(*, {', '.join(params)}) -> Any:" if params else f"def {fn}() -> Any:")
        doc = f"{server}/{name}"
        if _tool_doc(tool):
            doc += " - " + _tool_doc(tool)
        if arg_docs:
            doc += "\n\nArgs:\n" + "\n".join(arg_docs)
        out.extend(_py_docstring(doc))
        out.append(f"    return _call({server!r}, {name!r}, _drop_none({{{', '.join(mapping)}}}))")
        registry.append((server, name, fn))
    out.append("")
    out.append("")
    out.append("TOOLS: list[dict[str, str]] = [")
    out.extend(f"    {{'server': {s!r}, 'tool': {t!r}, 'function': {f!r}}}," for s, t, f in registry)
    out.append("]")
    out.append('__all__ = ["set_transport", "envelope_transport", "stdio_transport", "http_transport", "live_transport", "TOOLS"] + '
               '[t["function"] for t in TOOLS]')
    return "\n".join(out) + "\n"


def _load_master_env() -> dict[str, str]:
    env_vars: dict[str, str] = {}
    if not MASTER_ENV.is_file():
        return env_vars
    try:
        for ln in MASTER_ENV.read_text(encoding="utf-8", errors="ignore").splitlines():
            s = ln.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            if s.startswith("export "):
                s = s[7:].strip()
            k, v = s.split("=", 1)
            k = k.strip()
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
                v = v[1:-1]
            if k:
                env_vars[k] = v
    except Exception:
        pass
    return env_vars


def _redact(text: str, secret_vals: list[str]) -> str:
    out = SECRET_REDACT_RE.sub("[REDACTED_TOKEN]", text or "")
    for sv in secret_vals:
        if len(sv) >= 8 and sv in out:
            out = out.replace(sv, "[REDACTED_ENV]")
    return out


_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


def _kill_process_tree(proc: subprocess.Popen[Any]) -> None:
    """Terminate proc and any surviving child processes on Windows so inherited pipes close promptly."""
    if os.name == "nt" and getattr(proc, "pid", None):
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True,
                timeout=5,
                creationflags=_NO_WINDOW,
            )
        except Exception:
            pass
    try:
        proc.kill()
    except Exception:
        pass
    try:
        proc.wait(timeout=2)
    except Exception:
        pass
    for stream in (proc.stdout, proc.stderr, proc.stdin):
        if stream is not None:
            try:
                stream.close()
            except Exception:
                pass


SDK_PRELUDE = r'''# Auto-injected Antigravity Code Mode SDK helpers
import json, os, subprocess, sys, urllib.request
from pathlib import Path

HOME = Path.home()
TOOLS_DIR = Path(os.environ.get("AGY_TOOLS_DIR") or str(Path.home() / ".gemini" / "antigravity-bridge" / "bin"))
CTOOLS_DIR = HOME / ".claude" / "tools"
CSCRIPTS_DIR = HOME / ".claude" / "scripts"
SKILLS_DIR = HOME / ".gemini" / "config" / "skills"
MCP_DIR = Path(os.environ.get("MCP_CODE_MODE_ROOT") or (HOME / ".gemini" / "antigravity" / "mcp"))
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0

for _p in (str(TOOLS_DIR), str(CTOOLS_DIR), str(CSCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

def run_cli(cmd, timeout=25):
    """Run a CLI tool or skill script and return parsed JSON (if valid) or stdout text."""
    if isinstance(cmd, str):
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, creationflags=_NO_WINDOW)
    else:
        p = subprocess.run([str(x) for x in cmd], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, creationflags=_NO_WINDOW)
    out = (p.stdout or "").strip()
    try:
        return json.loads(out)
    except Exception:
        return {"returncode": p.returncode, "stdout": out, "stderr": (p.stderr or "").strip()[:800]}

def mcp_schema(server: str, tool: str) -> dict:
    """Read an MCP tool schema locally without loading all schemas into LLM context."""
    for base in (MCP_DIR, HOME / ".gemini" / "antigravity-bridge" / "mcp-schemas-archive"):
        p = base / server / f"{tool}.json"
        if p.is_file():
            return json.loads(p.read_text(encoding="utf-8"))
    return {}

def emit(data):
    """Emit structured JSON output back to the agent."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(json.dumps(data, ensure_ascii=False, indent=2))
'''


def run_code_mode(
    code: str = "",
    file_path: str = "",
    keys: list[str] | None = None,
    all_keys: bool = False,
    timeout: float = 30.0,
    max_bytes: int = 6000,
    stubs: list[str] | str | None = None,
    include_disabled_for_code_mode: bool = True,
) -> dict[str, Any]:
    """Run a Python script with the SDK prelude in a private temp run dir; output capped and redacted.

    stubs (run-py): servers or server/tool ids; a typed Python stub is written next to the script as
    module `mcp_stubs` (importable from the user script)."""
    t0 = time.perf_counter()
    eff_inc = _include_disabled_default(include_disabled_for_code_mode if include_disabled_for_code_mode is False else None)
    if file_path:
        fp = Path(file_path)
        if not fp.is_file():
            return {"ok": False, "error": f"Script file not found: {file_path}"}
        code = fp.read_text(encoding="utf-8-sig", errors="replace")
    code = (code or "").lstrip("\ufeff")
    if not code.strip():
        return {"ok": False, "error": "Empty code provided"}
    try:
        eff_timeout = max(0.2, float(timeout))
    except (TypeError, ValueError):
        eff_timeout = 30.0
    stub_src = ""
    stub_tools = 0
    if stubs:
        targets = [s.strip() for s in (stubs.split(",") if isinstance(stubs, str) else stubs) if str(s).strip()]
        try:
            selected = select_tools(targets, include_disabled_for_code_mode=eff_inc)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        stub_src = generate_py_stub(selected)
        stub_tools = len(selected)

    master = _load_master_env()
    allow_paid_anthropic = os.environ.get("AGY_ALLOW_PAID_ANTHROPIC", "").strip() == "1"
    if not allow_paid_anthropic and keys and "ANTHROPIC_API_KEY" in keys:
        return {
            "ok": False,
            "error_code": "PAID_ANTHROPIC_KEY_BLOCKED",
            "error": "Direct ANTHROPIC_API_KEY (pay-per-token API) is blocked in Code Mode; use configured subscription CLI or explicitly enable paid API.",
        }
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env.setdefault("MCP_CODE_MODE_INCLUDE_DISABLED", "1" if eff_inc else "0")
    injected_vals: list[str] = []
    if all_keys:
        for k, v in master.items():
            if not allow_paid_anthropic and k == "ANTHROPIC_API_KEY":
                if len(v) >= 8:
                    injected_vals.append(v)
                continue
            env[k] = v
            if len(v) >= 8:
                injected_vals.append(v)
        if not allow_paid_anthropic:
            env.pop("ANTHROPIC_API_KEY", None)
    elif keys:
        for k in keys:
            if k in master:
                env[k] = master[k]
                if len(master[k]) >= 8:
                    injected_vals.append(master[k])
        if not allow_paid_anthropic and "ANTHROPIC_API_KEY" not in keys:
            env.pop("ANTHROPIC_API_KEY", None)
    elif not allow_paid_anthropic:
        env.pop("ANTHROPIC_API_KEY", None)

    full_script = SDK_PRELUDE + "\n# --- User Code Mode Script ---\n" + code
    tmp_dir = AGY_BRIDGE_DIR / "tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix="codemode_", dir=str(tmp_dir)))
    tmp_path = run_dir / "main_codemode.py"
    tmp_path.write_text(full_script, encoding="utf-8")
    if stub_src:
        (run_dir / "mcp_stubs.py").write_text(stub_src, encoding="utf-8")

    proc: subprocess.Popen[bytes] | None = None
    try:
        proc = subprocess.Popen(
            [sys.executable, "-X", "utf8", "-B", str(tmp_path)],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=_NO_WINDOW,
        )
        out_b, err_b = proc.communicate(timeout=eff_timeout)
        stdout = _redact((out_b or b"").decode("utf-8", errors="replace"), injected_vals)
        stderr = _redact((err_b or b"").decode("utf-8", errors="replace"), injected_vals)
        truncated = False
        if len(stdout.encode("utf-8")) > max_bytes:
            stdout = stdout.encode("utf-8")[:max_bytes].decode("utf-8", errors="ignore") + f"\n...[TRUNCATED to {max_bytes} bytes by Code Mode]"
            truncated = True
        res = {
            "ok": proc.returncode == 0,
            "returncode": proc.returncode,
            "truncated": truncated,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000, 2),
            "stdout": stdout.strip(),
            "stderr": stderr.strip()[:1200] if stderr.strip() else "",
        }
        if stub_src:
            res["stubs"] = {"module": "mcp_stubs", "tools": stub_tools}
        return res
    except subprocess.TimeoutExpired:
        if proc is not None:
            _kill_process_tree(proc)
        return {"ok": False, "error": f"Code Mode execution timed out after {timeout}s"}
    finally:
        shutil.rmtree(run_dir, ignore_errors=True)


# ---------------------------------------------------------------------------
# Offline self-test (temp dirs only, no network)
# ---------------------------------------------------------------------------

_FIXTURE_NASTY_DESC = 'Nasty */ description with """triple""" quotes,\nC:\\path\\to\\file backslashes and a trailing quote"'


def _fixture_files() -> dict[str, dict[str, Any]]:
    """server -> {filename: json-able object | raw str}; covers the naming/schema edge cases."""
    nasty = {
        "name": "nasty-tool",
        "description": _FIXTURE_NASTY_DESC,
        "parameters": {
            "$schema": "http://json-schema.org/draft-07/schema#",
            "type": "object",
            "properties": {
                "from": {"type": "string", "description": "python keyword; doc with */ inside"},
                "x-api-key": {"type": "string", "description": "non-identifier key"},
                "x_api_key": {"type": "string", "description": "collides with x-api-key after sanitising"},
                "_call": {"type": "boolean", "description": "reserved stub helper name"},
                "__debug__": {"type": "boolean", "description": "python builtin constant incapable of assignment"},
                "mode": {"anyOf": [{"type": "string"}, {"type": "number"},
                                   {"type": "object", "properties": {"x": {"type": "number"}}, "required": ["x"]}]},
                "value": {"type": ["string", "number", "boolean", "null"]},
                "color": {"type": "string", "enum": ['say "hi"', "it's", "back\\slash", "*/", "tab\there"]},
                "config": {"type": "object", "additionalProperties": True, "properties": {"l1": {"type": "object", "properties": {
                    "l2": {"type": "object", "properties": {"l3": {"type": "object", "properties": {
                        "l4": {"type": "object", "properties": {"deep": {"type": "string"}}}}}}}}}}},
                "items": {"type": "array", "items": {"type": "object", "required": ["id"], "properties": {
                    "id": {"type": "integer"}, "tags": {"type": "array"}}}},
                "tags": {"type": "array"},
                "map": {"type": "object", "additionalProperties": {"type": ["string", "number"]}},
                "count": {"type": "integer", "default": 3, "minimum": 0},
                "point": {"$ref": "#/$defs/Point"},
            },
            "required": ["from", "mode"],
            "$defs": {"Point": {"type": "object", "required": ["x", "y"],
                                "properties": {"x": {"type": "number"}, "y": {"type": "number"}}}},
        },
    }
    return {
        "fixture-srv_x": {
            "nasty-tool.json": nasty,
            "empty.json": {"name": "empty", "description": 'No params; ends with a quote"',
                           "parameters": {"type": "object", "properties": {}}},
            "class.json": {"name": "class", "description": "Keyword-named tool using inputSchema",
                           "inputSchema": {"type": "object", "required": ["lambda"], "properties": {
                               "lambda": {"type": "integer"}, "2fa": {"type": "boolean"}}}},
            "broken.json": "{not valid json",
            "list.json": [1, 2, 3],
            "instructions.md": "# ignored (not json)",
        },
        "fixture-srv": {"dup.json": {"name": "dup", "description": "collides with fixture_srv/dup",
                                     "parameters": {"type": "object", "properties": {"a": {"type": "string"}}}}},
        "fixture_srv": {"dup.json": {"name": "dup", "description": "collides with fixture-srv/dup",
                                     "parameters": {"type": "object", "properties": {"a": {"type": "string"}}}}},
    }


_FAKE_MCP_SERVER = r'''import json, sys
seen = []
sys.stderr.write("fake mcp server starting\n"); sys.stderr.flush()
sys.stdout.write("log noise that is not json-rpc\n"); sys.stdout.flush()
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    msg = json.loads(line)
    method, mid = msg.get("method"), msg.get("id")
    seen.append(method)
    if method == "initialize":
        res = {"protocolVersion": msg["params"].get("protocolVersion"), "capabilities": {"tools": {}},
               "serverInfo": {"name": "fake", "version": "0"}}
    elif method == "tools/list":
        res = {"tools": [{"name": "nasty-tool", "inputSchema": {"type": "object"}}]}
    elif method == "tools/call":
        p = msg.get("params") or {}
        res = {"content": [{"type": "text", "text": json.dumps({"tool": p.get("name"), "arguments": p.get("arguments"),
                                                                "seen": seen})}], "isError": False}
    elif mid is None:
        continue
    else:
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "nope"}}) + "\n")
        sys.stdout.flush()
        continue
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": mid, "result": res}) + "\n")
    sys.stdout.flush()
'''


def _write_fixture(root: Path) -> int:
    count = 0
    for server, files in _fixture_files().items():
        (root / server).mkdir(parents=True, exist_ok=True)
        for fname, content in files.items():
            text = content if isinstance(content, str) else json.dumps(content, indent=2)
            (root / server / fname).write_text(text, encoding="utf-8")
            count += fname.endswith(".json")
    return count


def _ts_structural_check(src: str, n_tools: int) -> tuple[bool, str]:
    """Fallback validator: balanced brackets outside comments/strings, unique names, function count."""
    body = src
    stack: list[str] = []
    pairs = {"}": "{", ")": "(", "]": "["}
    i, n, bad = 0, len(body), ""
    while i < n and not bad:
        ch = body[i]
        if body.startswith("/*", i):
            j = body.find("*/", i + 2)
            if j < 0:
                bad = "unterminated block comment"
            i = j + 2 if j >= 0 else n
            continue
        if body.startswith("//", i):
            j = body.find("\n", i)
            i = j if j >= 0 else n
            continue
        if ch in "\"'`":
            j = i + 1
            while j < n and body[j] != ch:
                j += 2 if body[j] == "\\" else 1
            i = j + 1
            continue
        if ch in "{([":
            stack.append(ch)
        elif ch in "})]":
            if not stack or stack.pop() != pairs[ch]:
                bad = f"unbalanced {ch!r} at offset {i}"
        i += 1
    fns = re.findall(r"^export async function (\w+)\(", src, re.M)
    tys = re.findall(r"^export interface (\w+) \{", src, re.M)
    problems = [bad] if bad else []
    if stack:
        problems.append(f"{len(stack)} unclosed bracket(s)")
    if len(fns) != n_tools or len(set(fns)) != len(fns):
        problems.append(f"functions {len(fns)} (unique {len(set(fns))}) != tools {n_tools}")
    if len(set(tys)) != len(tys) or len(tys) != n_tools:
        problems.append(f"interfaces {len(tys)} (unique {len(set(tys))}) != tools {n_tools}")
    return (not problems), ("; ".join(problems) or f"{len(fns)} functions, {len(tys)} interfaces, brackets balanced")


def _import_path(path: Path, mod_name: str) -> Any:
    spec = importlib.util.spec_from_file_location(mod_name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


def run_selftest(verbose: bool = False) -> dict[str, Any]:
    """Offline, deterministic self-test (checks a-g). Uses temp dirs only; restores env afterwards."""
    import traceback

    t_start = time.perf_counter()
    env_keys = ("MCP_CODE_MODE_ROOT", "MCP_CODE_MODE_CACHE", "MCP_CODE_MODE_CONFIG", "MCP_CODE_MODE_TRANSPORT", "MCP_CODE_MODE_INCLUDE_DISABLED")
    saved_env = {k: os.environ.get(k) for k in env_keys}
    real_root = _mcp_root()
    work = Path(tempfile.mkdtemp(prefix="mcp_code_mode_selftest_"))
    fix_root = work / "mcp_fixture"
    ctx: dict[str, Any] = {"real_tools": [], "fixture_tools": [], "validator": "none"}
    checks: list[dict[str, Any]] = []

    def use(root: Path, cache_name: str) -> None:
        os.environ["MCP_CODE_MODE_ROOT"] = str(root)
        os.environ["MCP_CODE_MODE_CACHE"] = str(work / cache_name)

    def check(name: str, fn: Any) -> None:
        t0 = time.perf_counter()
        try:
            ok, detail = fn()
        except Exception as exc:  # a crashing check is a failed check, never a crashed selftest
            ok, detail = False, f"{type(exc).__name__}: {exc}"
            if verbose:
                detail += " | " + traceback.format_exc()[-1500:]
        entry = {"name": name, "ok": bool(ok), "detail": detail}
        if verbose:
            entry["elapsed_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        checks.append(entry)

    def chk_real_discovery() -> tuple[bool, str]:
        if not real_root.is_dir():
            return True, f"skipped: MCP root not present ({real_root})"
        json_files = [p for _, srv_path in _effective_mcp_server_dirs(real_root, True) for p in srv_path.iterdir()
                      if p.is_file() and p.name.lower().endswith(".json")]
        use(real_root, "real_cache.json")
        full = load_catalog_full(force=True, include_disabled_for_code_mode=True)
        tools = [it for it in full["items"] if it["kind"] == "mcp_tool"]
        ctx["real_tools"] = tools
        servers = {it["server"] for it in tools}
        accounted = len(tools) + len(full["unparsable"])
        fields_ok = all(isinstance(it.get("input_schema"), dict) and it.get("schema_tokens_est") == math.ceil(
            it["schema_bytes"] / 4) for it in tools)
        cached = load_catalog_full(force=False)
        ok = accounted == len(json_files) and len(servers) >= 1 and fields_ok and cached.get("sig") == full["sig"]
        return ok, (f"{len(json_files)} json -> {len(tools)} parsed + {len(full['unparsable'])} unparsable "
                    f"{full['unparsable'][:5]}; {len(servers)} servers; fields_ok={fields_ok}; cache_reuse="
                    f"{cached.get('sig') == full['sig']}")

    def chk_fixture_discovery() -> tuple[bool, str]:
        n_json = _write_fixture(fix_root)
        use(fix_root, "fixture_cache.json")
        legacy = work / "fixture_cache.json"
        legacy.write_text("[]", encoding="utf-8")  # legacy list-format cache must trigger a rebuild
        full = load_catalog_full(force=False)
        tools = [it for it in full["items"] if it["kind"] == "mcp_tool"]
        ctx["fixture_tools"] = tools
        by_id = {it["id"]: it for it in tools}
        nasty = by_id.get("fixture-srv_x/nasty-tool", {})
        sig = nasty.get("signature", "")
        cls = by_id.get("fixture-srv_x/class", {})
        problems = []
        if Path(full.get("mcp_root", "")) != fix_root:
            problems.append(f"mcp_root mismatch: {full.get('mcp_root')!r} != {str(fix_root)!r}")
        if len(tools) != 5 or sorted(full["unparsable"]) != ["fixture-srv_x/broken.json", "fixture-srv_x/list.json"]:
            problems.append(f"parsed {sorted(by_id)} unparsable {full['unparsable']} (json files {n_json})")
        if "mode: string | number | { x: number }" not in sig or "value?: string | number | boolean | null" not in sig:
            problems.append(f"union rendering wrong: {sig[:300]}")
        if '"x-api-key"?: string' not in sig or "point?: { x: number, y: number }" not in sig:
            problems.append("non-identifier key quoting or $ref resolution wrong")
        if [p["name"] for p in cls.get("parameters", [])] != ["lambda", "2fa"]:
            problems.append("inputSchema alias not parsed")
        if len(select_tools(["fixture-srv_x"])) != 3 or len(select_tools(["dup"])) != 2 \
                or [t["id"] for t in select_tools(["fixture-srv/dup"])] != ["fixture-srv/dup"]:
            problems.append("select_tools resolution wrong")
        try:
            select_tools(["no-such-tool-xyz"])
            problems.append("unknown target did not raise")
        except ValueError:
            pass
        return not problems, "; ".join(problems) or f"5 tools + 2 unparsable reported; signature: {sig[:160]}..."

    def chk_search() -> tuple[bool, str]:
        if ctx["real_tools"]:
            use(real_root, "real_cache.json")
            q, pool = "figma variables", ctx["real_tools"]
        else:
            use(fix_root, "fixture_cache.json")
            q, pool = "nasty tool", ctx["fixture_tools"]
        res = search_catalog(q, top_k=5)
        need = {"ok", "query", "catalog_total", "matches", "elapsed_ms", "results", "schema_tokens_full",
                "response_tokens_est", "schema_tokens_saved", "savings_pct"}
        missing = sorted(need - set(res))
        srv = next((r["id"].split("/")[0] for r in res.get("results", []) if r["kind"] == "mcp_tool"), "")
        scoped = search_catalog(q, top_k=5, kind="mcp", server_filter=srv)
        expect = sum(it["schema_tokens_est"] for it in pool if srv.lower() in it["server"].lower())
        cli = search_catalog(q, top_k=5, kind="cli")
        ok = (not missing and res["matches"] >= 1 and res["schema_tokens_saved"] > 0 and bool(srv)
              and scoped["schema_tokens_full"] == expect and cli["schema_tokens_full"] == 0)
        return ok, (f"q={q!r} matches={res.get('matches')} full={res.get('schema_tokens_full')} "
                    f"resp={res.get('response_tokens_est')} saved={res.get('schema_tokens_saved')} "
                    f"({res.get('savings_pct')}%); scoped[{srv}]={scoped['schema_tokens_full']}/{expect}; "
                    f"cli_full={cli['schema_tokens_full']}; missing={missing}")

    def chk_ts() -> tuple[bool, str]:
        tools = ctx["real_tools"] + ctx["fixture_tools"]
        src = generate_ts_stub(tools)
        path = work / "stubs_all.ts"
        path.write_text(src, encoding="utf-8", newline="\n")
        s_ok, s_detail = _ts_structural_check(src, len(tools))
        tsc = shutil.which("tsc")
        if not tsc:
            ctx["validator"] = "structural"
            return s_ok, f"validator=structural (tsc not found); {len(tools)} tools, {len(src)} bytes; {s_detail}"
        flags = ["--noEmit", "--strict", "--target", "es2022", "--lib", "es2022", "--module", "es2022", "--skipLibCheck"]
        bad = work / "calibrate_bad.ts"
        bad.write_text('export const x: number = "not a number";\n', encoding="utf-8")
        cal = subprocess.run([tsc, *flags, str(bad)], capture_output=True, text=True, encoding="utf-8",
                             errors="replace", timeout=180, creationflags=_NO_WINDOW)
        t0 = time.perf_counter()
        p = subprocess.run([tsc, *flags, str(path)], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=180, creationflags=_NO_WINDOW)
        out = ((p.stdout or "") + (p.stderr or "")).strip()
        ctx["validator"] = f"tsc ({tsc})"
        ok = p.returncode == 0 and cal.returncode != 0 and s_ok
        detail = (f"validator=tsc ({tsc}) strict; {len(tools)} tools, {len(src)} bytes, exit={p.returncode} in "
                  f"{time.perf_counter() - t0:.1f}s; calibration(bad file) exit={cal.returncode}; structural: {s_detail}")
        if out:
            detail += " | tsc: " + _redact(out, [])[: 4000 if verbose else 800]
        return ok, detail

    def chk_py() -> tuple[bool, str]:
        import typing

        os.environ["MCP_CODE_MODE_TRANSPORT"] = "envelope"
        tools = ctx["real_tools"] + ctx["fixture_tools"]
        src = generate_py_stub(tools)
        path = work / "stubs_all.py"
        path.write_text(src, encoding="utf-8")
        compile(src, str(path), "exec")
        mod = _import_path(path, "mcp_code_mode_selftest_stubs_all")
        fns = [t["function"] for t in mod.TOOLS]
        problems = []
        if len(fns) != len(tools) or len(set(fns)) != len(fns) or not all(callable(getattr(mod, f, None)) for f in fns):
            problems.append(f"functions {len(fns)} unique {len(set(fns))} vs tools {len(tools)}")
        hint_fail = []
        for f in fns:
            try:
                typing.get_type_hints(getattr(mod, f))
            except Exception as exc:
                hint_fail.append(f"{f}: {exc}")
        if hint_fail:
            problems.append(f"get_type_hints failed for {len(hint_fail)}: {hint_fail[:3]}")
        nasty = mod.fixture_srv_x__nasty_tool
        env = nasty(from_="a", mode=1, x_api_key="k", x_api_key_2="k2", _call_=True, __debug___=False, value=None)
        want_args = {"from": "a", "x-api-key": "k", "x_api_key": "k2", "_call": True, "__debug__": False, "mode": 1}
        want = {"server": "fixture-srv_x", "tool": "nasty-tool", "arguments": want_args,
                "call_mcp_tool": {"ServerName": "fixture-srv_x", "ToolName": "nasty-tool", "Arguments": want_args}}
        if env != want:
            problems.append(f"envelope mismatch: {env}")
        for bad_call, label in ((lambda: nasty(mode=1), "missing required"), (lambda: nasty("a", 1), "positional")):
            try:
                bad_call()
                problems.append(f"{label} call did not raise TypeError")
            except TypeError:
                pass
        if '"""triple"""' not in (nasty.__doc__ or "") or "C:\\path\\to\\file" not in (nasty.__doc__ or ""):
            problems.append("docstring escaping lost content")
        if not hasattr(mod, "fixture_srv__dup") or not hasattr(mod, "fixture_srv__dup_2"):
            problems.append("python name collision not deduplicated")
        mod.set_transport(lambda s, t, a: ("custom", s, t, a))
        custom = mod.fixture_srv_x__class(lambda_=5)
        mod.set_transport(None)
        if custom != ("custom", "fixture-srv_x", "class", {"lambda": 5}) or mod.fixture_srv_x__empty()["tool"] != "empty":
            problems.append(f"custom transport / zero-arg tool wrong: {custom}")
        return not problems, "; ".join(problems) or (
            f"{len(fns)} functions compiled+imported ({len(src)} bytes); envelope shape ok; TypeError on missing "
            f"required/positional; dedupe ok; get_type_hints ok")

    def chk_run_py() -> tuple[bool, str]:
        use(fix_root, "fixture_cache.json")
        os.environ["MCP_CODE_MODE_TRANSPORT"] = "envelope"
        script = ("import mcp_stubs\n"
                  "env = mcp_stubs.fixture_srv_x__nasty_tool(from_='a', mode='m')\n"
                  "emit({'n': len(mcp_stubs.TOOLS), 'envelope': env})\n")
        r1 = run_code_mode(code=script, stubs="fixture-srv_x", timeout=60)
        data = json.loads(r1.get("stdout") or "null") if r1.get("ok") else None
        fake = "sk-" + "SELFTEST" + "x" * 24
        noisy = (f"import sys\nprint('token=' + {fake!r})\nsys.stderr.write('err ' + {fake!r} + '\\n')\n"
                 "print('A' * 5000)\n")
        r2 = run_code_mode(code=noisy, timeout=60, max_bytes=300)
        r3 = run_code_mode(code="emit({'a': 1})", timeout=60)
        bom_file = work / "bom_script.py"
        bom_file.write_text("emit({'bom': 'ok', 'utf8': 'привет'})\n", encoding="utf-8-sig")
        r_bom = run_code_mode(file_path=str(bom_file), timeout=60)
        problems = []
        if not data or data.get("n") != 3 or data["envelope"]["call_mcp_tool"]["ToolName"] != "nasty-tool" \
                or data["envelope"]["arguments"] != {"from": "a", "mode": "m"} or r1.get("stubs", {}).get("tools") != 3:
            problems.append(f"run-py stub import failed: {str(r1)[:400]}")
        if not r2.get("truncated") or fake in r2.get("stdout", "") + r2.get("stderr", "") \
                or "[REDACTED_TOKEN]" not in r2.get("stdout", "") or "[REDACTED_TOKEN]" not in r2.get("stderr", ""):
            problems.append(f"truncation/redaction failed: truncated={r2.get('truncated')} out={r2.get('stdout', '')[:120]!r}")
        if not r3.get("ok") or json.loads(r3.get("stdout") or "null") != {"a": 1}:
            problems.append(f"plain run broken: {str(r3)[:200]}")
        if not r_bom.get("ok") or json.loads(r_bom.get("stdout") or "null") != {"bom": "ok", "utf8": "привет"}:
            problems.append(f"utf-8-sig BOM file run broken: {str(r_bom)[:200]}")
        bad = run_code_mode(code="pass", stubs="no-such-server-xyz")
        if bad.get("ok") or "Unknown MCP tool/server" not in bad.get("error", ""):
            problems.append("unknown --stubs target not reported")
        return not problems, "; ".join(problems) or (
            f"mcp_stubs imported (3 tools), envelope ok; truncated at 300 bytes; sk- token redacted in stdout+stderr; "
            f"plain run ok ({r1.get('elapsed_ms')} ms)")

    def chk_stdio() -> tuple[bool, str]:
        server_py = work / "fake_mcp_server.py"
        server_py.write_text(_FAKE_MCP_SERVER, encoding="utf-8")
        cfg = {"mcpServers": {
            "fixture-srv_x": {"command": sys.executable, "args": ["-u", str(server_py)], "env": {"FAKE_MCP": "1"}},
            "fixture-srv": {"url": "http://127.0.0.1:9/mcp"},
            "fixture_srv": {"command": sys.executable, "args": ["-u", str(server_py)], "disabled": True},
        }}
        cfg_path = work / "mcp_config.json"
        cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
        stub = work / "stubs_fixture.py"
        stub.write_text(generate_py_stub(ctx["fixture_tools"]), encoding="utf-8")
        mod = _import_path(stub, "mcp_code_mode_selftest_stubs_fixture")
        os.environ["MCP_CODE_MODE_TRANSPORT"] = "stdio"
        os.environ["MCP_CODE_MODE_CONFIG"] = str(cfg_path)
        os.environ["MCP_CODE_MODE_INCLUDE_DISABLED"] = "1"
        res = mod.fixture_srv_x__nasty_tool(from_="a", mode=2)
        echo = json.loads(res["content"][0]["text"])
        problems = []
        if echo != {"tool": "nasty-tool", "arguments": {"from": "a", "mode": 2},
                    "seen": ["initialize", "notifications/initialized", "tools/call"]}:
            problems.append(f"unexpected echo: {echo}")
        res_dis = mod.fixture_srv__dup_2(a="ondemand")
        echo_dis = json.loads(res_dis["content"][0]["text"])
        if echo_dis.get("tool") != "dup" or echo_dis.get("arguments") != {"a": "ondemand"}:
            problems.append(f"disabled server failed under include_disabled=1: {echo_dis}")
        os.environ["MCP_CODE_MODE_INCLUDE_DISABLED"] = "0"
        for fn, needle in ((mod.fixture_srv__dup, "HTTP MCP"), (mod.fixture_srv__dup_2, "disabled")):
            try:
                fn(a="x")
                problems.append(f"{needle} server did not raise")
            except RuntimeError as exc:
                if needle not in str(exc):
                    problems.append(f"unclear error for {needle} server: {exc}")
        os.environ["MCP_CODE_MODE_INCLUDE_DISABLED"] = "1"
        return not problems, "; ".join(problems) or (
            "stdio JSON-RPC initialize -> notifications/initialized -> tools/call echoed; disabled servers "
            "run on-demand under include_disabled=1 and raise when MCP_CODE_MODE_INCLUDE_DISABLED=0")

    def chk_http() -> tuple[bool, str]:
        import http.server
        import threading

        seen_log: list[tuple[str, str, str | None]] = []

        class _FakeHttpMcpHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: Any) -> None:
                pass

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                method, mid = body.get("method"), body.get("id")
                sid_in = self.headers.get("Mcp-Session-Id")
                seen_log.append((self.path, str(method), sid_in))
                sse_mode = self.path.startswith("/sse")
                if method == "initialize":
                    res = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
                           "serverInfo": {"name": "fake-http", "version": "1.0"}}
                elif method == "notifications/initialized":
                    self.send_response(202)
                    if sse_mode:
                        self.send_header("Mcp-Session-Id", "sess-selftest-42")
                    self.end_headers()
                    return
                elif method == "tools/call":
                    p = body.get("params") or {}
                    res = {"content": [{"type": "text", "text": json.dumps({
                        "tool": p.get("name"), "arguments": p.get("arguments"), "sid": sid_in, "mode": "sse" if sse_mode else "json"
                    })}], "isError": False}
                else:
                    res = {}
                pkt = json.dumps({"jsonrpc": "2.0", "id": mid, "result": res})
                self.send_response(200)
                if sse_mode:
                    self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                    self.send_header("Mcp-Session-Id", "sess-selftest-42")
                    raw = f": keepalive\nevent: message\ndata: {pkt}\n\n".encode("utf-8")
                else:
                    self.send_header("Content-Type", "application/json")
                    raw = pkt.encode("utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _FakeHttpMcpHandler)
        port = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        prev_proxy = os.environ.get("HTTP_PROXY")
        try:
            cfg = {"mcpServers": {
                "fixture-srv_x": {"url": f"http://127.0.0.1:{port}/json", "disabled": True},
                "fixture-srv": {"url": f"http://127.0.0.1:{port}/sse"},
                "fixture_srv": {"url": "file:///C:/Windows/win.ini"},
            }}
            cfg_path = work / "mcp_http_config.json"
            cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
            stub = work / "stubs_http_fixture.py"
            stub.write_text(generate_py_stub(ctx["fixture_tools"]), encoding="utf-8")
            mod = _import_path(stub, "mcp_code_mode_selftest_stubs_http")
            os.environ["MCP_CODE_MODE_CONFIG"] = str(cfg_path)
            os.environ["MCP_CODE_MODE_INCLUDE_DISABLED"] = "1"
            os.environ["HTTP_PROXY"] = "http://127.0.0.1:9"  # must be bypassed on loopback via ProxyHandler({})
            problems = []

            # 1. JSON mode via MCP_CODE_MODE_TRANSPORT=http (disabled server on-demand + loopback proxy bypass)
            os.environ["MCP_CODE_MODE_TRANSPORT"] = "http"
            r_json = mod.fixture_srv_x__nasty_tool(from_="u", mode=7)
            echo_j = json.loads(r_json["content"][0]["text"])
            if echo_j != {"tool": "nasty-tool", "arguments": {"from": "u", "mode": 7}, "sid": None, "mode": "json"}:
                problems.append(f"JSON HTTP echo mismatch: {echo_j}")

            # 2. SSE + Mcp-Session-Id round-trip via MCP_CODE_MODE_TRANSPORT=stdio auto-dispatch
            os.environ["MCP_CODE_MODE_TRANSPORT"] = "stdio"
            r_sse = mod.fixture_srv__dup(a="stream")
            echo_s = json.loads(r_sse["content"][0]["text"])
            if echo_s != {"tool": "dup", "arguments": {"a": "stream"}, "sid": "sess-selftest-42", "mode": "sse"}:
                problems.append(f"SSE HTTP echo mismatch: {echo_s}")

            # 3. Reject non-http(s) URL scheme & disabled=0
            try:
                mod.fixture_srv__dup_2(a="bad")
                problems.append("file:// URL did not raise RuntimeError")
            except RuntimeError as exc:
                if "invalid HTTP(S) url" not in str(exc):
                    problems.append(f"unexpected file:// error: {exc}")
            os.environ["MCP_CODE_MODE_INCLUDE_DISABLED"] = "0"
            try:
                mod.fixture_srv_x__nasty_tool(from_="u", mode=1)
                problems.append("disabled HTTP server did not raise when include_disabled=0")
            except RuntimeError as exc:
                if "disabled" not in str(exc):
                    problems.append(f"unexpected disabled HTTP error: {exc}")
            os.environ["MCP_CODE_MODE_INCLUDE_DISABLED"] = "1"
            return not problems, "; ".join(problems) or (
                f"HTTP JSON + SSE + Mcp-Session-Id round-trip ok ({len(seen_log)} POSTs); loopback ProxyHandler({{}}) "
                "bypass ok; file:// scheme & disabled=0 rejected")
        finally:
            if prev_proxy is None:
                os.environ.pop("HTTP_PROXY", None)
            else:
                os.environ["HTTP_PROXY"] = prev_proxy
            sys.modules.pop("mcp_code_mode_selftest_stubs_http", None)
            httpd.shutdown()
            httpd.server_close()

    try:
        check("a_discovery_real_mcp_root", chk_real_discovery)
        check("b_fixture_discovery_edge_cases", chk_fixture_discovery)
        check("c_search_token_metrics", chk_search)
        check("d_ts_stub_typecheck", chk_ts)
        check("e_py_stub_compile_import", chk_py)
        check("f_run_py_stubs_cap_redaction", chk_run_py)
        check("g_stdio_transport_fake_server", chk_stdio)
        check("h_http_transport_json_and_sse", chk_http)
    finally:
        for k, v in saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        for name in ("mcp_code_mode_selftest_stubs_all", "mcp_code_mode_selftest_stubs_fixture"):
            sys.modules.pop(name, None)
        shutil.rmtree(work, ignore_errors=True)
    passed = sum(1 for c in checks if c["ok"])
    return {
        "ok": passed == len(checks),
        "passed": passed,
        "failed": len(checks) - passed,
        "ts_validator": ctx["validator"],
        "elapsed_ms": round((time.perf_counter() - t_start) * 1000, 1),
        "checks": checks,
    }


def main() -> int:
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Antigravity MCP & Skills Code Mode (search / describe / run)")
    sub = ap.add_subparsers(dest="cmd")

    p_search = sub.add_parser("search", help="Search MCP tools & skill CLI scripts with compact signatures")
    p_search.add_argument("query", help="Keywords to search (e.g. 'figma variables', 'miro board', 'calendar free')")
    p_search.add_argument("-k", "--top-k", type=int, default=10)
    p_search.add_argument("--kind", choices=["all", "mcp", "cli"], default="all")
    p_search.add_argument("--server", default="", help="Filter by MCP server or skill namespace")

    p_desc = sub.add_parser("describe", help="Show compact signature & parameter docs for an MCP tool or CLI script")
    p_desc.add_argument("target", help="Tool ID (e.g. figma-console/figma_get_variables or skill:google-workspace/gcal_client.py)")

    def _run_flags(p: argparse.ArgumentParser) -> None:
        p.add_argument("-c", "--code", default="", help="Inline Python script")
        p.add_argument("-f", "--file", default="", help="Path to Python script file")
        p.add_argument("--keys", default="", help="Comma-separated env key names from .credentials.master.env")
        p.add_argument("--all-keys", action="store_true", help="Inject all keys from .credentials.master.env")
        p.add_argument("--timeout", type=float, default=30.0)
        p.add_argument("--max-bytes", type=int, default=6000)

    p_run = sub.add_parser("run", help="Execute a batch Python script with Code Mode SDK helpers and capped output")
    _run_flags(p_run)

    p_runpy = sub.add_parser("run-py", help="Like run, plus typed MCP stubs importable as module `mcp_stubs`")
    _run_flags(p_runpy)
    p_runpy.add_argument("--stubs", default="", help="Comma-separated MCP servers or server/tool ids for mcp_stubs")

    p_stub = sub.add_parser("stub", help="Generate typed TypeScript/Python stubs for MCP tools")
    p_stub.add_argument("targets", nargs="*", help="server/tool ids, bare tool names or bare server names")
    p_stub.add_argument("--server", default="", help="All tools of this server (comma-separated allowed)")
    p_stub.add_argument("--all", action="store_true", help="All MCP tools")
    p_stub.add_argument("--lang", choices=["ts", "py"], default="ts")
    p_stub.add_argument("--out", default="", help="Write to file and print a JSON summary instead of the code")

    p_stats = sub.add_parser("stats", help="Show Code Mode catalog statistics and token savings")
    p_stats.add_argument("--rebuild", action="store_true")

    p_self = sub.add_parser("selftest", help="Offline self-test: discovery, search metrics, TS/Python stubs, run-py, stdio")
    p_self.add_argument("--verbose", action="store_true")

    args = ap.parse_args()
    if args.cmd == "search":
        res = search_catalog(args.query, top_k=args.top_k, kind=args.kind, server_filter=args.server)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "describe":
        res = describe_entry(args.target)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1
    if args.cmd in ("run", "run-py"):
        klist = [k.strip() for k in args.keys.split(",") if k.strip()] if args.keys else []
        res = run_code_mode(
            code=args.code,
            file_path=args.file,
            keys=klist,
            all_keys=args.all_keys,
            timeout=args.timeout,
            max_bytes=args.max_bytes,
            stubs=getattr(args, "stubs", "") or None,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1
    if args.cmd == "stub":
        if not (args.targets or args.server or args.all):
            print(json.dumps({"ok": False, "error": "Nothing selected: pass targets, --server or --all"}))
            return 1
        try:
            tools = select_tools(args.targets, server=args.server, all_tools=args.all)
        except ValueError as exc:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
            return 1
        code = generate_ts_stub(tools) if args.lang == "ts" else generate_py_stub(tools)
        if not args.out:
            sys.stdout.write(code)
            return 0
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(code, encoding="utf-8", newline="\n")
        print(json.dumps({"ok": True, "lang": args.lang, "tools": len(tools),
                          "bytes": len(code.encode("utf-8")), "path": str(out.resolve())}, ensure_ascii=False))
        return 0
    if args.cmd == "selftest":
        res = run_selftest(verbose=args.verbose)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1
    if args.cmd == "stats":
        full = load_catalog_full(force=args.rebuild)
        cat = full["items"]
        mcp_tools = [x for x in cat if x["kind"] == "mcp_tool"]
        cli_scripts = [x for x in cat if x["kind"] == "cli_script"]
        servers: dict[str, int] = {}
        for x in mcp_tools:
            servers[x["server"]] = servers.get(x["server"], 0) + 1
        schema_bytes = sum(int(x.get("schema_bytes") or 0) for x in mcp_tools)
        print(
            json.dumps(
                {
                    "ok": True,
                    "total_indexed": len(cat),
                    "mcp_tools": len(mcp_tools),
                    "cli_scripts": len(cli_scripts),
                    "mcp_servers": servers,
                    "mcp_json_files": full.get("mcp_json_files", len(mcp_tools)),
                    "mcp_unparsable": len(full.get("unparsable") or []),
                    "unparsable": full.get("unparsable") or [],
                    "schema_bytes_total": schema_bytes,
                    "schema_tokens_total": sum(int(x.get("schema_tokens_est") or 0) for x in mcp_tools),
                    "catalog_sig": full.get("sig", ""),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
