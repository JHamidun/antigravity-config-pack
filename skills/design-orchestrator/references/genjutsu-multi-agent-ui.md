# Genjutsu Multi-Agent UI Direction: `cast`, `paint`, and `bunshin` Parallel Clones (`AThevon/genjutsu`)

> **Source**: Adapted from **genjutsu** (`AThevon/genjutsu`, MIT — multi-agent design orchestration and parallel page-builder protocol).

When `design-orchestrator` handles complex multi-screen products or high-stakes landing pages, choose one of the **3 Genjutsu Execution Modes** based on scope:

---

## 1. The 3 Genjutsu Modes

| Mode | Trigger / Scope | Architecture |
|---|---|---|
| **Mode 1 — `cast` (Single Screen / Micro-Interaction)** | 1 component, 1 modal, or 1 focused landing page (`Level 0 / Level 1`) | Single designer-implementer pass: write Direction Block -> build -> run `impeccable_ui_audit.py` + browser screenshot QA. |
| **Mode 2 — `paint` (Multi-Screen Product System)** | 2–4 connected screens (e.g., Marketing Hero + Pricing + Onboarding + Dashboard) | Lock `DESIGN.md` / `MASTER.md` tokens first -> sequential or 2-worker build sharing the exact primitive library. |
| **Mode 3 — `bunshin` (Shadow Clone Parallel Swarm)** | 4+ independent pages/screens or 3 competing visual directions for a flagship launch (`Level 2 / Level 3`) | **Phase 1**: Art Director locks `MASTER.md` + shared shell.<br>**Phase 2**: Parallel `page-builder` clones build screens simultaneously.<br>**Phase 3**: 5 Review Lenses + Cold-Eyes Verdict unify the output. |

---

## 2. Mode 3 (`bunshin`) Step-by-Step Swarm Protocol

### Phase 1 — Art Director (`art-director` Locks `MASTER.md`)
Parallel UI workers fail when each subagent invents its own navbar, font sizes, border radii, and button variants. Before spawning any `page-builder` clone, the lead agent **must write `MASTER.md` + the shared CSS/component shell** on disk:
1. **Exact CSS Custom Properties (`globals.css`)**: `--bg-0`, `--bg-1`, `--bg-2`, `--text-primary`, `--text-secondary`, `--text-muted`, `--accent`, `--border-hairline`, `--radius-card`, `--radius-pill`, `--font-display`, `--font-sans`, `--font-mono`.
2. **Shared Chrome Components**: Write `<Navbar />`, `<Footer />`, `<Button />`, `<Badge />`, and `<SectionHeader />` once. **Clone workers are forbidden from editing shared chrome.**
3. **Page Contract per Clone**: Assign each `page-builder` clone an isolated route/file path, its exact section sequence, and its unique visual centerpiece (so two clones do not produce identical 3-card grids).

### Phase 2 — Parallel `page-builder` Clones
Each clone receives:
- Path to `MASTER.md` and `globals.css` (read-only).
- Its assigned route file (e.g., `app/pricing/page.tsx` or `sections/security-bento.html`).
- Hard Craft Floor: zero raw hex literals outside `MASTER.md` tokens, zero `transition-all`, zero emoji in headings, concentric border radii.

### Phase 3 — The 5 Parallel Review Lenses + `cold-eyes` Verdict
Once all clones finish building their screens, run a cross-screen verification pass across **5 specialized lenses**:

| Lens | What It Inspects Across All Screens |
|---|---|
| **Lens 1 — Seam & Token Consistency (`seams`)** | Do all screens use the exact same navbar height, section padding cadence, border hairline opacity, and button radius? Fix any clone drift. |
| **Lens 2 — Typography & Copy Voice (`typography-copy`)** | Are H1/H2 scales consistent? Purge any AI buzzwords (*"Seamless"*, *"Unleash"*), add `text-wrap: balance`, enforce `tabular-nums` on all metrics. |
| **Lens 3 — Motion & Interaction Physics (`motion`)** | Are hover/press transitions (`150ms–220ms`, `cubic-bezier(0.22, 1, 0.36, 1)`) uniform across screens? Verify `prefers-reduced-motion` safety. |
| **Lens 4 — Responsive & Overflow Stress (`responsive`)** | Render at `1440×900` and `375×812`. Check `document.documentElement.scrollWidth <= window.innerWidth`, touch targets `>= 44×44px`, and long text wrapping. |
| **Lens 5 — Cold-Eyes Art Director Verdict (`cold-eyes`)** | Fresh-context visual inspection of the rendered full-page PNGs: *"Does this look like one cohesive $50M design studio shipped it, or 4 stitched AI templates?"* |
