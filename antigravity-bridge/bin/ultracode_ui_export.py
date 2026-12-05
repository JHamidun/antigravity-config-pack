#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""UltraCode v6.8 Generative UI Exporter (Inline `<agent-embed>` Widget & Standalone Dashboard).

v6.8 renders the adaptive event-driven spawn orchestrator: 13 providers grouped by family, `held` / `pruned` /
`cancelled` nodes, conditional `when` branches (dashed, labelled), `spawned` children (dotted), node chips
(`HANDOFF`, `❓` decision request, `MCP:<server>`, `⏸ hold`) and a coordinator timeline of adaptive events.

Follows Antigravity `generative_ui/SKILL.md` invariants strictly:
- Only allowlisted Tailwind script (`https://www.gstatic.com/antigravity/web/dev/tailwindcss.min.js`)
- Semantic host theme tokens (`var(--background)`, `var(--card)`, `var(--card-border)`, `var(--foreground)`, etc.)
- Zero local color-variable overrides, zero editor-theme tokens, zero viewport-height units on inline embeds
- Minimum `12px` typography across all HTML and SVG labels
- Inline widget capped cleanly under `420px` total height (`max-h-[250px] overflow-auto` on canvas, feeds <= 260px)
- Every agent / user string is escaped (`esc()` in JS, `html.escape` in Python, `_safe_json_for_script` for JSON)
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import pathlib
import sys
from typing import Any

UI_VERSION = "6.8"

# provider -> family + color (host chart tokens with fallbacks); one family = one hue, so families stay distinct
PROVIDER_PALETTE: dict[str, dict[str, str]] = {
    "fable": {"family": "Claude Max", "color": "var(--chart-1, #f59e0b)"},
    "opus": {"family": "Claude Max", "color": "var(--chart-2, #8b5cf6)"},
    "sonnet": {"family": "Claude Max", "color": "var(--chart-2, #a78bfa)"},
    "haiku": {"family": "Claude Max", "color": "var(--chart-2, #c4b5fd)"},
    "astra": {"family": "Codex", "color": "var(--chart-3, #16a34a)"},
    "sol": {"family": "Codex", "color": "var(--chart-3, #34d399)"},
    "pplx": {"family": "Поиск", "color": "var(--chart-5, #06b6d4)"},
    "grok": {"family": "Поиск", "color": "var(--chart-5, #22d3ee)"},
    "carbon": {"family": "Gemini API", "color": "var(--chart-4, #3b82f6)"},
    "argon": {"family": "Gemini API", "color": "var(--chart-4, #60a5fa)"},
    "hydrogen": {"family": "Gemini API", "color": "var(--chart-4, #93c5fd)"},
    "jev": {"family": "Решение (Jev)", "color": "var(--chart-6, #ec4899)"},
    "mcp": {"family": "MCP-узел", "color": "var(--primary, #6366f1)"},
    "mock": {"family": "Тест", "color": "var(--muted-foreground, #9ca3af)"},
}
API_PROVIDERS = frozenset({"carbon", "argon", "hydrogen"})

# node status -> dot color, glyph, border dash, card opacity, Russian hint for the inspector
STATUS_STYLE: dict[str, dict[str, str]] = {
    "queued": {"color": "var(--muted-foreground, #9ca3af)", "glyph": "", "dash": "", "opacity": "1", "hint": "в очереди"},
    "held": {"color": "var(--warning, #f59e0b)", "glyph": "⏸", "dash": "5 3", "opacity": "1", "hint": "чекпойнт координатора: ждёт release / replan"},
    "running": {"color": "var(--warning, #f59e0b)", "glyph": "●", "dash": "", "opacity": "1", "hint": "работает"},
    "completed": {"color": "var(--success, #16a34a)", "glyph": "✓", "dash": "", "opacity": "1", "hint": "готово"},
    "failed": {"color": "var(--error, #ef4444)", "glyph": "!", "dash": "", "opacity": "1", "hint": "ошибка"},
    "skipped": {"color": "var(--muted-foreground, #9ca3af)", "glyph": "skip", "dash": "2 3", "opacity": "0.6", "hint": "пропущен из-за упавшей зависимости"},
    "pruned": {"color": "var(--muted-foreground, #9ca3af)", "glyph": "pruned", "dash": "5 3", "opacity": "0.45", "hint": "ветка when ложна — узел отсечён без затрат (не ошибка)"},
    "cancelled": {"color": "var(--muted-foreground, #9ca3af)", "glyph": "✕", "dash": "", "opacity": "0.6", "hint": "отменён координатором"},
}

# events shown in the coordinator timeline (the decisions and turns of an adaptive run)
ADAPTIVE_EVENTS: tuple[str, ...] = (
    "checkpoint_reached",
    "decision_needed",
    "coordinator_replanned",
    "child_spawned",
    "node_pruned",
    "node_cancelled",
    "node_updated",
    "node_held",
    "node_released",
    "node_failed",
    "run_completed",
)


def build_snapshot(run_dir: str | pathlib.Path) -> dict[str, Any]:
    rdir = pathlib.Path(run_dir).resolve()
    bin_dir = str(pathlib.Path(__file__).resolve().parent)
    if bin_dir not in sys.path:
        sys.path.insert(0, bin_dir)
    try:
        import ultracode_engine

        return ultracode_engine.UltraEngine(rdir).snapshot()
    except Exception:
        pass

    dag_path = rdir / "dag.json"
    members_path = rdir / "members.json"
    board_path = rdir / "board.jsonl"
    events_path = rdir / "events.jsonl"

    dag: dict[str, Any] = {
        "schema": "agy-ultracode-dag/v1",
        "revision": 0,
        "run_id": rdir.name,
        "status": "unknown",
        "meta": {"name": rdir.name, "phases": []},
        "pool_summary": {"slots_used": [], "billing_mode": "subscription ($0)", "api_cost_usd": 0.0, "cache_read_tokens": 0, "output_tokens": 0},
        "nodes": [],
        "edges": [],
    }
    members: dict[str, Any] = {"members": {}}
    messages: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []

    if dag_path.is_file():
        try:
            dag = json.loads(dag_path.read_text(encoding="utf-8"))
        except Exception:
            pass
    if members_path.is_file():
        try:
            members = json.loads(members_path.read_text(encoding="utf-8"))
        except Exception:
            pass
    if board_path.is_file():
        for ln in board_path.read_text(encoding="utf-8", errors="replace").split("\n"):
            if ln.strip():
                try:
                    messages.append(json.loads(ln.rstrip("\r")))
                except Exception:
                    pass
    if events_path.is_file():
        for ln in events_path.read_text(encoding="utf-8", errors="replace").split("\n")[-60:]:
            if ln.strip():
                try:
                    events.append(json.loads(ln.rstrip("\r")))
                except Exception:
                    pass

    sig = hashlib.sha1(
        json.dumps(
            {
                "rev": dag.get("revision", 0),
                "s": dag.get("status"),
                "n": [(n.get("id"), n.get("status"), n.get("turns")) for n in dag.get("nodes", [])],
                "m": len(messages),
                "ev": len(events),
            }
        ).encode("utf-8")
    ).hexdigest()[:12]
    return {
        "ok": True,
        "run_id": dag.get("run_id", rdir.name),
        "run_dir": str(rdir),
        "dag": dag,
        "members": members,
        "messages": messages,
        "events_tail": events,
        "etag": sig,
    }


def _safe_json_for_script(data: Any) -> str:
    raw = json.dumps(data, ensure_ascii=False)
    return raw.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def _ui_config() -> dict[str, Any]:
    return {
        "version": UI_VERSION,
        "palette": PROVIDER_PALETTE,
        "status": STATUS_STYLE,
        "adaptive_events": list(ADAPTIVE_EVENTS),
    }


_SHARED_CLIENT_JS = r"""
(function() {
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const rawEl = document.getElementById('uc-snapshot-data');
  if (!rawEl) return;
  const SNAP = JSON.parse(rawEl.textContent || '{}');
  const cfgEl = document.getElementById('uc-ui-config');
  const CFG = cfgEl ? JSON.parse(cfgEl.textContent || '{}') : {};
  const PALETTE = CFG.palette || {};
  const STATUS = CFG.status || {};
  const ADAPTIVE = new Set(CFG.adaptive_events || []);
  const DAG = SNAP.dag || {};
  const NODES = DAG.nodes || [];
  const EDGES = DAG.edges || [];
  const MSGS = SNAP.messages || [];
  const EVENTS = SNAP.events_tail || [];
  let selectedNode = null;
  let selectedPhase = '';
  let searchQuery = '';
  let activeTab = 'dag';

  function provColor(prov) {
    const p = PALETTE[String(prov || '').toLowerCase()];
    return p ? p.color : 'var(--muted-foreground, #9ca3af)';
  }

  function statusStyle(st) {
    return STATUS[st] || STATUS.queued || {color: 'var(--muted-foreground, #9ca3af)', glyph: '', dash: '', opacity: '1', hint: ''};
  }

  function whenLabel(w) {
    if (!w || typeof w !== 'object') return '';
    const field = String(w.field || 'value');
    const ops = [['equals', '='], ['not_equals', '≠'], ['in', '∈'], ['not_in', '∉'], ['contains', '∋'], ['gte', '≥'], ['lte', '≤'], ['gt', '>'], ['lt', '<']];
    for (const [k, sym] of ops) {
      if (Object.prototype.hasOwnProperty.call(w, k)) {
        const v = Array.isArray(w[k]) ? w[k].join('|') : (typeof w[k] === 'object' ? JSON.stringify(w[k]) : String(w[k]));
        return field + sym + v;
      }
    }
    if (Object.prototype.hasOwnProperty.call(w, 'exists')) return field + (w.exists ? ' есть' : ' нет');
    return field;
  }

  function chipsOf(n) {
    const out = [];
    if (n.hold) out.push('⏸ hold');
    if (n.handoff) out.push('HANDOFF');
    if (n.needs_decision) out.push('❓ решение');
    const servers = Array.isArray(n.mcp_servers) ? n.mcp_servers.slice(0, 3) : [];
    for (const s of servers) out.push('MCP:' + String(s));
    return out;
  }

  function conditionalPairs(L) {
    // node.when wins (supports canonical list of condition objects or single object/string), explicit `conditional` edges add the rest
    const pairs = {};
    for (const n of NODES) {
      const wList = Array.isArray(n.when) ? n.when : (n.when ? [n.when] : []);
      for (const w of wList) {
        if (!w || typeof w !== 'object' || !w.node) continue;
        if (!L.pos[w.node] || !L.pos[n.id]) continue;
        pairs[w.node + '->' + n.id] = {from: w.node, to: n.id, label: whenLabel(w)};
      }
    }
    for (const e of EDGES) {
      if (e.kind !== 'conditional' || !L.pos[e.from] || !L.pos[e.to]) continue;
      const k = e.from + '->' + e.to;
      if (!pairs[k]) pairs[k] = {from: e.from, to: e.to, label: String(e.label || 'when')};
    }
    return pairs;
  }

  function computeLayout() {
    const rawPhases = (DAG.meta && Array.isArray(DAG.meta.phases) && DAG.meta.phases.length)
      ? DAG.meta.phases
      : [{id: 'Default', title: 'Execution'}];
    const phaseIds = rawPhases.map(p => typeof p === 'string' ? p : p.id);
    for (const n of NODES) {
      if (n.phase && !phaseIds.includes(n.phase)) phaseIds.push(n.phase);
    }
    const visiblePhaseIds = selectedPhase ? phaseIds.filter(pid => pid === selectedPhase) : phaseIds;
    const cols = visiblePhaseIds.map((pid, idx) => {
      const pObj = rawPhases.find(p => (typeof p === 'string' ? p : p.id) === pid);
      const title = typeof pObj === 'object' && pObj ? (pObj.title || pid) : pid;
      const items = NODES.filter(n => (n.phase || phaseIds[0]) === pid);
      return { id: pid, title, idx, items };
    }).filter(c => c.items.length > 0 || visiblePhaseIds.length <= 3);

    const colW = 248, gapX = 60, cardH = 92, gapY = 18, padX = 16, padY = 36;
    const maxRows = Math.max(1, ...cols.map(c => c.items.length));
    const width = Math.max(540, padX * 2 + cols.length * colW + Math.max(0, cols.length - 1) * gapX);
    const height = Math.max(176, padY + maxRows * cardH + Math.max(0, maxRows - 1) * gapY + 20);
    const pos = {};
    cols.forEach((col, ci) => {
      const x = padX + ci * (colW + gapX);
      col.x = x;
      col.items.forEach((n, ri) => {
        const y = padY + ri * (cardH + gapY);
        pos[n.id] = { x, y, w: colW, h: cardH, cx: x + colW / 2, cy: y + cardH / 2, node: n };
      });
    });
    return { cols, pos, width, height };
  }

  function renderSlotLoad() {
    const el = document.getElementById('uc-slot-load');
    if (!el) return;
    const counts = {};
    for (const n of NODES) {
      const sl = n.slot || n.provider || 'auto';
      counts[sl] = (counts[sl] || 0) + 1;
    }
    const entries = Object.entries(counts);
    if (!entries.length) {
      el.innerHTML = `<span class="text-xs text-[var(--muted-foreground)]">Ожидание назначения слотов…</span>`;
      return;
    }
    el.innerHTML = entries.map(([sl, cnt]) =>
      `<span class="px-2 py-0.5 rounded border border-[var(--card-border)] bg-[var(--background)] text-xs font-mono">${esc(sl)}: <strong>${cnt}</strong></span>`
    ).join(' ');
  }

  function renderLegend() {
    const el = document.getElementById('uc-legend');
    if (!el) return;
    const fams = {};
    for (const [prov, meta] of Object.entries(PALETTE)) {
      if (prov === 'mock') continue;
      const f = meta.family || prov;
      (fams[f] = fams[f] || {color: meta.color, provs: []}).provs.push(prov);
    }
    el.innerHTML = Object.entries(fams).map(([fam, v]) =>
      `<span class="inline-flex items-center gap-1 text-xs"><span style="display:inline-block;width:10px;height:10px;border-radius:2px;background:${esc(v.color)}"></span>${esc(fam)}: <span class="font-mono">${esc(v.provs.join(' · '))}</span></span>`
    ).join('');
  }

  function drawSvgGraph() {
    const host = document.getElementById('uc-graph-canvas');
    if (!host) return;
    const L = computeLayout();
    const cond = conditionalPairs(L);
    let svg = `<svg viewBox="0 0 ${L.width} ${L.height}" width="100%" style="max-width:${L.width}px;height:auto;display:block" xmlns="http://www.w3.org/2000/svg">`;
    svg += `<style>
      @keyframes ucDashFlow { to { stroke-dashoffset: -14; } }
      .uc-anim-arc { animation: ucDashFlow 0.9s linear infinite; }
    </style>`;
    svg += `<defs>
      <marker id="uc-arr-dep" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--muted-foreground, #888)" />
      </marker>
      <marker id="uc-arr-msg" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--primary, #f59e0b)" />
      </marker>
      <marker id="uc-arr-cond" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--chart-6, #ec4899)" />
      </marker>
    </defs>`;

    for (const c of L.cols) {
      svg += `<text x="${c.x + 4}" y="22" font-size="12" font-weight="600" fill="var(--muted-foreground)">${esc(c.title)}</text>`;
    }

    const bez = (a, b) => {
      const x1 = a.x + a.w, y1 = a.cy, x2 = b.x, y2 = b.cy;
      const dx = Math.max(28, Math.abs(x2 - x1) * 0.48);
      return {d: `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`, mx: (x1 + x2) / 2, my: (y1 + y2) / 2};
    };

    // structural edges: depends_on (solid), spawned (dotted); a depends_on pair that is also a `when` branch is drawn once, as conditional
    for (const e of EDGES) {
      if (e.kind === 'mention' || e.kind === 'relay' || e.kind === 'conditional') continue;
      const a = L.pos[e.from], b = L.pos[e.to];
      if (!a || !b) continue;
      if (cond[e.from + '->' + e.to] && e.kind !== 'spawned') continue;
      const g = bez(a, b);
      if (e.kind === 'spawned') {
        svg += `<path d="${g.d}" fill="none" stroke="var(--muted-foreground, #888)" stroke-width="1.5" stroke-dasharray="2 3" marker-end="url(#uc-arr-dep)" opacity="0.9" />`;
        svg += `<text x="${g.mx}" y="${g.my - 4}" text-anchor="middle" font-size="12" font-family="monospace" fill="var(--muted-foreground)">spawn</text>`;
      } else {
        svg += `<path d="${g.d}" fill="none" stroke="var(--border, #666)" stroke-width="1.7" marker-end="url(#uc-arr-dep)" opacity="0.88" />`;
      }
    }

    // conditional `when` branches: dashed + predicate label
    for (const k of Object.keys(cond)) {
      const c = cond[k];
      const g = bez(L.pos[c.from], L.pos[c.to]);
      svg += `<path class="uc-cond-edge" d="${g.d}" fill="none" stroke="var(--chart-6, #ec4899)" stroke-width="1.7" stroke-dasharray="6 4" marker-end="url(#uc-arr-cond)" />`;
      if (c.label) {
        svg += `<text x="${g.mx}" y="${g.my - 5}" text-anchor="middle" font-size="12" font-family="monospace" font-weight="700" fill="var(--chart-6, #ec4899)">${esc(String(c.label).slice(0, 28))}</text>`;
      }
    }

    const seenPairs = {};
    for (const e of EDGES.filter(x => x.kind === 'mention' || x.kind === 'relay').slice(-24)) {
      const a = L.pos[e.from], b = L.pos[e.to];
      if (!a || !b) continue;
      const pk = `${e.from}->${e.to}`;
      seenPairs[pk] = (seenPairs[pk] || 0) + 1;
      const offset = -18 - (seenPairs[pk] - 1) * 14;
      const x1 = a.cx, y1 = a.y, x2 = b.cx, y2 = b.y;
      const mx = (x1 + x2) / 2, my = Math.min(y1, y2) + offset;
      const d = `M ${x1} ${y1 + 4} Q ${mx} ${my}, ${x2} ${y2 + 4}`;
      svg += `<path class="uc-anim-arc" d="${d}" fill="none" stroke="var(--primary, #f59e0b)" stroke-width="1.6" stroke-dasharray="4 3" marker-end="url(#uc-arr-msg)" />`;
      if (e.label) {
        svg += `<text x="${mx}" y="${my + 8}" text-anchor="middle" font-size="12" font-family="monospace" font-weight="700" fill="var(--primary, #f59e0b)">${esc(e.label)}</text>`;
      }
    }

    for (const nid of Object.keys(L.pos)) {
      const p = L.pos[nid];
      const n = p.node;
      const sel = selectedNode === nid;
      const accent = esc(provColor(n.provider));
      const st = statusStyle(n.status);
      const dur = n.duration_sec ? `${Number(n.duration_sec).toFixed(1)}s` : String(n.status || '');
      const slotShort = String(n.slot || n.provider || 'auto').slice(0, 17);
      const modelShort = String(n.actual_model || n.requested_model || n.provider || '').replace('claude-', '').slice(0, 14);
      const dashAttr = st.dash ? ` stroke-dasharray="${esc(st.dash)}"` : '';
      const strokeCol = sel ? 'var(--primary)' : (st.dash ? st.color : 'var(--card-border)');
      svg += `<g class="uc-node uc-st-${esc(n.status || 'queued')}" data-node="${esc(nid)}" opacity="${esc(st.opacity || '1')}" style="cursor:pointer">
        <rect x="${p.x}" y="${p.y}" width="${p.w}" height="${p.h}" rx="8"
          fill="var(--card)" stroke="${strokeCol}" stroke-width="${sel ? '2.2' : '1.2'}"${dashAttr} />
        <rect x="${p.x}" y="${p.y}" width="4" height="${p.h}" rx="2" fill="${accent}" />
        <circle cx="${p.x + p.w - 13}" cy="${p.y + 16}" r="4.5" fill="${st.color}" />
        <text x="${p.x + 12}" y="${p.y + 20}" font-size="12" font-weight="700" fill="var(--foreground)">@${esc(String(nid).slice(0, 24))}</text>
        <text x="${p.x + p.w - 22}" y="${p.y + 20}" text-anchor="end" font-size="12" font-family="monospace" fill="${st.color}">${esc(st.glyph || '')}</text>
        <text x="${p.x + 12}" y="${p.y + 40}" font-size="12" fill="var(--muted-foreground)">${esc(String(n.role || n.label || '').slice(0, 26))}</text>
        <text x="${p.x + 12}" y="${p.y + 60}" font-size="12" font-family="monospace" fill="${accent}">${esc(String(n.provider || ''))}·${esc(modelShort)}·${esc(slotShort)}</text>
        <text x="${p.x + p.w - 10}" y="${p.y + 60}" text-anchor="end" font-size="12" font-family="monospace" fill="var(--muted-foreground)">${esc(dur)}</text>`;
      let cx = p.x + 12;
      for (const chip of chipsOf(n)) {
        const label = String(chip).slice(0, 18);
        const cw = 10 + label.length * 7.4;
        if (cx + cw > p.x + p.w - 6) break;
        svg += `<rect x="${cx}" y="${p.y + 68}" width="${cw}" height="18" rx="4" fill="var(--background)" stroke="${accent}" stroke-width="1" />
        <text x="${cx + 5}" y="${p.y + 81}" font-size="12" font-family="monospace" fill="var(--foreground)">${esc(label)}</text>`;
        cx += cw + 6;
      }
      svg += `</g>`;
    }
    svg += `</svg>`;
    host.innerHTML = svg;
    host.querySelectorAll('.uc-node').forEach(el => {
      el.addEventListener('click', () => {
        const id = el.getAttribute('data-node');
        selectedNode = (selectedNode === id) ? null : id;
        drawSvgGraph();
        renderInspectorAndBoard();
      });
    });
  }

  function inspectorDetails(n) {
    const rows = [];
    const st = statusStyle(n.status);
    if (st.hint) rows.push(`Статус: <strong>${esc(n.status || '')}</strong> — ${esc(st.hint)}`);
    if (n.when) {
      const wList = Array.isArray(n.when) ? n.when : [n.when];
      for (const w of wList) {
        if (w && typeof w === 'object') {
          rows.push(`Условная ветка: от <code>@${esc(w.node || '?')}</code> · <code>${esc(whenLabel(w))}</code>`);
        }
      }
    }
    if (n.hold) rows.push(`Чекпойнт координатора (<code>hold</code>)`);
    if (n.parent_node) rows.push(`Родитель: <code>@${esc(n.parent_node)}</code>`);
    if (Array.isArray(n.mcp_servers) && n.mcp_servers.length) rows.push(`MCP-серверы: <code>${esc(n.mcp_servers.join(', '))}</code> (mode=${esc(n.mode || '')})`);
    if (n.needs_decision) rows.push(`❓ Решение координатора: ${esc(String(n.needs_decision).slice(0, 400))}`);
    if (n.error) rows.push(`Ошибка: <span class="text-[var(--error)]">${esc(String(n.error).slice(0, 400))}</span>`);
    if (n.reactive_error) rows.push(`Ошибка реактивного хода: ${esc(String(n.reactive_error).slice(0, 300))}`);
    let html = rows.map(r => `<div class="mt-1 text-xs">${r}</div>`).join('');
    if (n.handoff) {
      let ho = '';
      try { ho = JSON.stringify(n.handoff, null, 2); } catch (e) { ho = String(n.handoff); }
      if (ho.length > 600) ho = ho.slice(0, 600) + '…';
      html += `<div class="mt-1 text-xs">HANDOFF:</div><pre class="mt-0.5 p-2 rounded border border-[var(--card-border)] bg-[var(--background)] text-xs whitespace-pre-wrap">${esc(ho)}</pre>`;
    }
    return html;
  }

  function renderInspectorAndBoard() {
    const insp = document.getElementById('uc-inspector');
    if (insp) {
      if (!selectedNode) {
        insp.innerHTML = `<span class="text-[var(--muted-foreground)]">Нажми на узел схемы, чтобы увидеть его подписку, HANDOFF, условие when и сообщения шины <code>board.jsonl</code>.</span>`;
      } else {
        const n = NODES.find(x => x.id === selectedNode) || {};
        insp.innerHTML = `<div class="flex flex-wrap items-center justify-between gap-2">
          <div><strong>@${esc(n.id)}</strong> · <span class="text-[var(--muted-foreground)]">${esc(n.role || '')}</span> · <code>${esc(n.actual_model || n.provider)}</code> на слоте <code>${esc(n.slot || 'auto')}</code> (turns=${esc(n.turns || 0)}, reactive=${esc(n.reactive_turns || 0)})</div>
          <button id="uc-clear-sel" class="underline text-xs text-[var(--link,var(--primary))]">Сбросить фильтр</button>
        </div>
        ${n.summary ? `<div class="mt-1 text-xs text-[var(--foreground)]">${esc(n.summary)}</div>` : ''}
        ${inspectorDetails(n)}`;
        const btn = document.getElementById('uc-clear-sel');
        if (btn) btn.onclick = () => { selectedNode = null; drawSvgGraph(); renderInspectorAndBoard(); };
      }
    }

    const feed = document.getElementById('uc-board-feed');
    if (feed) {
      const q = searchQuery.trim().toLowerCase();
      const rows = MSGS.filter(m => {
        if (selectedNode && m.sender !== selectedNode && !(Array.isArray(m.mentions) && m.mentions.includes(selectedNode))) return false;
        if (!q) return true;
        return String(m.text || '').toLowerCase().includes(q)
          || String(m.sender || '').toLowerCase().includes(q)
          || (`#${m.seq}`) === q;
      });
      if (!rows.length) {
        feed.innerHTML = `<div class="text-xs text-[var(--muted-foreground)] py-2">Сообщений по фильтру нет.</div>`;
      } else {
        feed.innerHTML = rows.map(m => `<div class="py-1.5 border-b border-[var(--card-border)] last:border-b-0">
          <div class="flex items-center justify-between gap-2 text-xs text-[var(--muted-foreground)] font-mono">
            <span><strong>#${esc(m.seq)}</strong> · @${esc(m.sender)} <span class="opacity-75">[${esc(m.slot || m.kind || '')}]</span></span>
            <span>${esc(String(m.ts || '').slice(11, 19))}</span>
          </div>
          <div class="text-xs text-[var(--foreground)] mt-0.5 whitespace-pre-wrap">${esc(m.text)}</div>
        </div>`).join('');
      }
    }
    renderCoordinatorFeed();
  }

  function renderCoordinatorFeed() {
    const el = document.getElementById('uc-coord-feed');
    if (!el) return;
    const rows = EVENTS.filter(e => ADAPTIVE.has(String(e.event || '')))
      .filter(e => !selectedNode || e.node_id === selectedNode);
    if (!rows.length) {
      el.innerHTML = `<div class="text-xs text-[var(--muted-foreground)] py-2">Решений координатора пока нет: чекпойнты, replan, спавны и отсечения веток появятся здесь.</div>`;
      return;
    }
    el.innerHTML = rows.slice(-60).map(e => {
      let det = '';
      try { det = JSON.stringify(e.detail || {}); } catch (x) { det = ''; }
      if (det === '{}') det = '';
      if (det.length > 140) det = det.slice(0, 140) + '…';
      return `<div class="uc-coord-row py-1.5 border-b border-[var(--card-border)] last:border-b-0 text-xs">
        <div class="flex items-center justify-between gap-2 font-mono text-[var(--muted-foreground)]">
          <span><strong>#${esc(e.seq)}</strong> · <span class="text-[var(--foreground)]">${esc(e.event)}</span>${e.node_id ? ` · @${esc(e.node_id)}` : ''}</span>
          <span>${esc(String(e.ts || '').slice(11, 19))}</span>
        </div>
        ${det ? `<div class="mt-0.5 font-mono text-[var(--muted-foreground)] whitespace-pre-wrap">${esc(det)}</div>` : ''}
      </div>`;
    }).join('');
  }

  const searchIn = document.getElementById('uc-board-search');
  if (searchIn) {
    searchIn.addEventListener('input', e => {
      searchQuery = e.target.value || '';
      renderInspectorAndBoard();
    });
  }

  const phaseSel = document.getElementById('uc-phase-filter');
  if (phaseSel) {
    const rawPhases = (DAG.meta && Array.isArray(DAG.meta.phases)) ? DAG.meta.phases : [];
    for (const p of rawPhases) {
      const pid = typeof p === 'string' ? p : p.id;
      const ptitle = typeof p === 'object' && p ? (p.title || pid) : pid;
      const opt = document.createElement('option');
      opt.value = pid;
      opt.textContent = ptitle;
      phaseSel.appendChild(opt);
    }
    phaseSel.addEventListener('change', e => {
      selectedPhase = e.target.value || '';
      drawSvgGraph();
    });
  }

  document.querySelectorAll('[data-uc-tab]').forEach(btn => {
    btn.addEventListener('click', () => {
      activeTab = btn.getAttribute('data-uc-tab');
      document.querySelectorAll('[data-uc-panel]').forEach(p => {
        p.style.display = (p.getAttribute('data-uc-panel') === activeTab) ? 'block' : 'none';
      });
      document.querySelectorAll('[data-uc-tab]').forEach(b => {
        const on = b.getAttribute('data-uc-tab') === activeTab;
        b.style.borderBottom = on ? '2px solid var(--primary)' : '2px solid transparent';
        b.style.opacity = on ? '1' : '0.65';
      });
    });
  });

  window.addEventListener('themechange', () => { drawSvgGraph(); });
  renderSlotLoad();
  renderLegend();
  drawSvgGraph();
  renderInspectorAndBoard();
})();
"""


def _billing_label(psum: dict[str, Any], nodes: list[dict[str, Any]]) -> str:
    bm = str(psum.get("billing_mode") or "")
    if bm:
        return bm
    has_api = any(str(n.get("provider") or "").lower() in API_PROVIDERS for n in nodes)
    return "mixed (subscription + API)" if has_api else "subscription ($0)"


def _adaptive_count(snapshot: dict[str, Any]) -> int:
    return sum(1 for e in (snapshot.get("events_tail") or []) if isinstance(e, dict) and e.get("event") in ADAPTIVE_EVENTS)


def _data_scripts(snapshot: dict[str, Any]) -> str:
    return (
        f'<script id="uc-snapshot-data" type="application/json">{_safe_json_for_script(snapshot)}</script>\n'
        f'  <script id="uc-ui-config" type="application/json">{_safe_json_for_script(_ui_config())}</script>'
    )


def render_inline_widget_html(snapshot: dict[str, Any]) -> str:
    """Compact flush inline `<agent-embed>` widget (`<= 420px` tall, `>= 12px` text, no outer card, no viewport units)."""
    dag = snapshot.get("dag") or {}
    meta = dag.get("meta") or {}
    nodes = dag.get("nodes") or []
    msgs = snapshot.get("messages") or []
    psum = dag.get("pool_summary") or {}
    slots_used = psum.get("slots_used") or []

    name = html.escape(str(meta.get("name") or snapshot.get("run_id") or "ultracode"))
    status = html.escape(str(dag.get("status") or "running"))
    done_cnt = sum(1 for n in nodes if n.get("status") == "completed")
    billing = html.escape(_billing_label(psum, nodes))
    slots_label = html.escape(", ".join(str(s) for s in slots_used) if slots_used else billing)
    coord_cnt = _adaptive_count(snapshot)

    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
  <meta charset="UTF-8">
  <script src="https://www.gstatic.com/antigravity/web/dev/tailwindcss.min.js"></script>
</head>
<body class="bg-transparent text-[var(--foreground)] antialiased p-0 m-0 text-xs">
  <div class="py-2 space-y-2">
    <div class="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-[var(--card-border)] text-xs">
      <div class="flex items-center gap-3">
        <button data-uc-tab="dag" style="border-bottom:2px solid var(--primary)" class="pb-1 font-semibold text-xs">Схема DAG ({done_cnt}/{len(nodes)})</button>
        <button data-uc-tab="board" style="border-bottom:2px solid transparent;opacity:0.65" class="pb-1 font-semibold text-xs">Шина #seq ({len(msgs)})</button>
        <button data-uc-tab="coord" style="border-bottom:2px solid transparent;opacity:0.65" class="pb-1 font-semibold text-xs">Координатор ({coord_cnt})</button>
      </div>
      <div class="font-mono text-xs text-[var(--muted-foreground)]">
        <span>UltraCode v{UI_VERSION}</span> · <span>{name}</span> · <strong>{status}</strong> · <span>{slots_label}</span>
      </div>
    </div>

    <div data-uc-panel="dag" class="space-y-2">
      <div id="uc-graph-canvas" class="w-full max-h-[250px] overflow-auto py-1"></div>
      <div id="uc-inspector" class="pt-1.5 border-t border-[var(--card-border)] text-xs max-h-[120px] overflow-y-auto"></div>
      <div id="uc-legend" class="flex flex-wrap gap-x-3 gap-y-1 text-xs text-[var(--muted-foreground)]"></div>
    </div>

    <div data-uc-panel="board" style="display:none">
      <div id="uc-board-feed" class="max-h-[260px] overflow-y-auto pr-1"></div>
    </div>

    <div data-uc-panel="coord" style="display:none">
      <div id="uc-coord-feed" class="max-h-[260px] overflow-y-auto pr-1"></div>
    </div>
  </div>
  {_data_scripts(snapshot)}
  <script>{_SHARED_CLIENT_JS}</script>
</body>
</html>
"""


def render_standalone_dashboard_html(snapshot: dict[str, Any]) -> str:
    """Full side-pane / browser dashboard: search, phase filter, animated arcs, slot load, legend, coordinator timeline."""
    dag = snapshot.get("dag") or {}
    meta = dag.get("meta") or {}
    nodes = dag.get("nodes") or []
    msgs = snapshot.get("messages") or []
    psum = dag.get("pool_summary") or {}

    name = html.escape(str(meta.get("name") or snapshot.get("run_id") or "ultracode"))
    desc = html.escape(str(meta.get("description") or ""))
    run_id = html.escape(str(snapshot.get("run_id") or ""))
    status = html.escape(str(dag.get("status") or "running"))
    billing = html.escape(_billing_label(psum, nodes))
    cache_tok = int(psum.get("cache_read_tokens", 0) or 0)
    out_tok = int(psum.get("output_tokens", 0) or 0)
    coord_cnt = _adaptive_count(snapshot)
    held = sum(1 for n in nodes if n.get("status") == "held")
    pruned = sum(1 for n in nodes if n.get("status") == "pruned")
    cancelled = sum(1 for n in nodes if n.get("status") == "cancelled")
    paid_media = "разрешены владельцем" if meta.get("paid_media_approved") else "закрыты (cost gate)"

    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
  <meta charset="UTF-8">
  <title>UltraCode Workflow — {name}</title>
  <script src="https://www.gstatic.com/antigravity/web/dev/tailwindcss.min.js"></script>
</head>
<body class="bg-[var(--background)] text-[var(--foreground)] antialiased p-5 space-y-4 text-xs">
  <header class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-4 flex flex-wrap items-center justify-between gap-4">
    <div class="space-y-1">
      <div class="flex items-center gap-2">
        <span class="px-2 py-0.5 rounded text-xs font-mono font-semibold border border-[var(--card-border)]">UltraCode v{UI_VERSION}</span>
        <h1 class="text-base font-bold">{name}</h1>
        <span class="px-2 py-0.5 rounded text-xs font-mono border border-[var(--card-border)]">{status}</span>
      </div>
      <p class="text-xs text-[var(--muted-foreground)]">{desc} · Run <code>{run_id}</code></p>
      <div id="uc-slot-load" class="pt-1 flex flex-wrap items-center gap-1.5"></div>
      <div id="uc-legend" class="pt-1 flex flex-wrap gap-x-3 gap-y-1 text-xs text-[var(--muted-foreground)]"></div>
    </div>
    <div class="text-xs font-mono space-y-1 text-right">
      <div>Режим тарификации: <strong>{billing}</strong> · платные медиа: {paid_media}</div>
      <div class="text-[var(--muted-foreground)]">Узлов: {len(nodes)} (held {held} · pruned {pruned} · cancelled {cancelled}) · Сообщений #seq: {len(msgs)} · Cache read: {cache_tok:,} tok · Out: {out_tok:,} tok</div>
    </div>
  </header>

  <div class="grid grid-cols-1 lg:grid-cols-12 gap-4">
    <section class="lg:col-span-7 bg-[var(--card)] border border-[var(--border)] rounded-xl p-4 space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <h2 class="text-sm font-semibold">Живая схема воркфлоу (DAG, ветки when, спавны, дуги @mention / #seq)</h2>
        <select id="uc-phase-filter" class="bg-[var(--background)] border border-[var(--card-border)] px-2.5 py-1 rounded text-xs">
          <option value="">Все фазы</option>
        </select>
      </div>
      <div id="uc-graph-canvas" class="w-full overflow-x-auto"></div>
      <div id="uc-inspector" class="pt-2 border-t border-[var(--card-border)] text-xs"></div>
    </section>

    <section class="lg:col-span-5 bg-[var(--card)] border border-[var(--border)] rounded-xl p-4 space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <h2 class="text-sm font-semibold">Общее пространство <code>board.jsonl</code> ({len(msgs)})</h2>
        <input id="uc-board-search" type="search" placeholder="Поиск по #seq, @агенту или тексту…" class="bg-[var(--background)] border border-[var(--card-border)] px-2.5 py-1 rounded text-xs w-56" />
      </div>
      <div id="uc-board-feed" class="max-h-[520px] overflow-y-auto pr-1"></div>
    </section>
  </div>

  <section class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-4 space-y-2">
    <h2 class="text-sm font-semibold">Лента координатора ({coord_cnt}): чекпойнты, replan, спавны, отсечения веток</h2>
    <div id="uc-coord-feed" class="max-h-[320px] overflow-y-auto pr-1"></div>
  </section>

  {_data_scripts(snapshot)}
  <script>{_SHARED_CLIENT_JS}</script>
</body>
</html>
"""


def render_run_artifacts(
    run_dir: str | pathlib.Path,
    out_inline: str | pathlib.Path | None = None,
    out_full: str | pathlib.Path | None = None,
) -> dict[str, str]:
    rdir = pathlib.Path(run_dir).resolve()
    snapshot = build_snapshot(rdir)
    res: dict[str, str] = {}
    if out_inline is not None:
        p_in = pathlib.Path(out_inline)
        p_in.parent.mkdir(parents=True, exist_ok=True)
        p_in.write_text(render_inline_widget_html(snapshot), encoding="utf-8")
        res["inline"] = str(p_in)
    if out_full is not None:
        p_fl = pathlib.Path(out_full)
        p_fl.parent.mkdir(parents=True, exist_ok=True)
        p_fl.write_text(render_standalone_dashboard_html(snapshot), encoding="utf-8")
        res["full"] = str(p_fl)
    return res


def main() -> int:
    parser = argparse.ArgumentParser(description=f"Render UltraCode v{UI_VERSION} Generative UI HTML artifacts")
    parser.add_argument("--run", required=True, help="Run directory path")
    parser.add_argument("--out-inline", default="", help="Output path for flush inline <agent-embed> widget")
    parser.add_argument("--out-full", default="", help="Output path for standalone dashboard HTML")
    args = parser.parse_args()

    rdir = pathlib.Path(args.run)
    in_path = pathlib.Path(args.out_inline) if args.out_inline else (rdir / "ultracode_inline.html")
    fl_path = pathlib.Path(args.out_full) if args.out_full else (rdir / "ultracode_dashboard.html")
    outputs = render_run_artifacts(rdir, out_inline=in_path, out_full=fl_path)
    print(json.dumps({"ok": True, "outputs": outputs}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
