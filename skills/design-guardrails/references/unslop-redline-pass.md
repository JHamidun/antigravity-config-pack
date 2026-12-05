# Unslop 9-Pass Redline UI Review & Iterative Polish (`heydamir/unslop`)

> **Attribution**: Adapted from **unslop** by Damir Sokolovsky (`@heydamir`, `https://github.com/heydamir/unslop`), licensed under **CC-BY-4.0**.

When a user says **"убери слоп"**, **"redline pass"**, **"пройдись редлайном по UI"**, or when polishing an existing/newly built landing page or app UI, execute this structured **9-pass iterative Redline loop** rather than attempting a chaotic single-shot rewrite.

---

## 1. Two Entry Modes: Redline vs. Build

| Mode | When to Use | Workflow |
|---|---|---|
| **Mode A — Redline (Audit & Fix Existing Page)** | Existing HTML/React/Next.js page has generic AI aesthetics, flat rhythm, or broken hierarchy | 1. Open live page in headless browser (Playwright `1440×900` + `375×812`).<br>2. Write the **5-line Direction Block**.<br>3. Run passes `1 -> 9` sequentially, verifying in browser after each structural pass. |
| **Mode B — Build from Scratch** | Building a new high-craft landing page or product marketing surface | 1. Write the **5-line Direction Block**.<br>2. Build a working skeleton (`Nav -> Hero -> Story Video/Interactive Demo -> Proof -> Features -> CTA -> Footer`).<br>3. Switch to **Mode A** and run the 9-pass Redline loop until every pass is clean. |

---

## 2. Mandatory 5-Line Direction Block (Before Touching Code)

Before writing or editing a single line of CSS/JSX, declare the page's aesthetic contract in 5 lines:

```markdown
1. Audience & Job: [Who is landing here and what single action/belief must change in 10 seconds]
2. Theme & Neutral Ramp: [Warm Paper #FAF8F5 | Graphite Dark #0B0C0E | Cool Editorial #F6F8FA] + 1 accent hex
3. Typography Pair: [Display/Heading font + tracking/weight] + [Body/UI font] + [Mono font for metrics]
4. Signature Visual Hook: [Interactive UI sandbox | 4-scene CSS story video | Procedural 3D canvas | Real product telemetry]
5. Anti-Slop Vetoes: [3 specific clichés banned on this page, e.g., no 3-column Lucide cards, no purple glow, no fake avatars]
```

---

## 3. Neutral Color Ramps & Token Discipline

Never mix warm and cool grays on the same page. Pick **one** neutral family and derive all surfaces, borders, and muted text from it:

| Ramp Name | Background (`bg-0`) | Elevated (`bg-1`) | Card/Surface (`bg-2`) | Hairline Border | Primary Text | Secondary Text | Muted Text |
|---|---|---|---|---|---|---|---|
| **Warm Editorial (Light)** | `#FAF8F5` | `#F3EFEA` | `#FFFFFF` | `rgba(24, 22, 19, 0.08)` | `#141311` | `#57534E` | `#8A847C` |
| **Cool Technical (Light)** | `#F8FAFC` | `#F1F5F9` | `#FFFFFF` | `rgba(15, 23, 42, 0.08)` | `#0F172A` | `#475569` | `#94A3B8` |
| **Graphite Studio (Dark)** | `#0A0B0D` | `#111317` | `#171A20` | `rgba(255, 255, 255, 0.08)` | `#F3F4F6` | `#9CA3AF` | `#6B7280` |
| **Warm Obsidian (Dark)** | `#0D0C0B` | `#151311` | `#1D1B18` | `rgba(255, 248, 235, 0.08)` | `#F5F2EB` | `#A8A29E` | `#78716C` |

- **Accent restraint**: One primary brand accent (`--accent`) used on `< 8%` of visible surface area (primary CTA, active state indicator, key metric callout).

---

## 4. The 9-Pass Sequential Redline Protocol

Execute each pass in order. Do not skip ahead.

### Pass 1 — Spacing & Vertical Rhythm (`spacing`)
- **Section cadence**: Major sections use generous vertical breathing room (`96px–140px` desktop, `64px–80px` mobile).
- **Internal grouping (Law of Proximity)**: Inner padding of cards (`24px–32px`) must be larger than the gap between cards (`16px–24px`). Label-to-value gap (`4px–6px`) must be `< 1/3` of group-to-group gap (`24px`).
- **Container discipline**: Content max-width `1120px–1280px` with `24px–48px` horizontal padding; prose paragraphs capped at `60ch–68ch`.

### Pass 2 — Color & Contrast (`color`)
- Replace pure `#000000` on light or pure `#FFFFFF` backgrounds where they create harsh halation; use the chosen ramp (`#FAF8F5` or `#0A0B0D`).
- Strip all multi-stop purple/indigo/cyan AI gradients (`from-indigo-500 via-purple-500 to-pink-500`).
- Ensure WCAG AA contrast (`>= 4.5:1` body text, `>= 3.0:1` large headings and UI controls).
- Replace thick `2px` solid gray borders with `1px` low-alpha hairlines (`rgba(255,255,255,0.08)` on dark, `rgba(0,0,0,0.08)` on light).

### Pass 3 — Icons & Badges (`icons`)
- **Delete decorative icon-in-colored-circle badges** above feature titles unless the icon communicates unique spatial/status semantics.
- Unify stroke weight across all SVG icons (`1.5px` or `1.75px` consistent `stroke-width`, matching `currentColor`).
- Never use raw emoji (`🚀`, `✨`, `💡`, `🔥`) as section bullets, feature icons, or badge prefixes.

### Pass 4 — Copy & Microcopy (`copy`)
- Purge AI filler phrases: *"Unleash the power of"*, *"Supercharge your workflow"*, *"Seamless integration"*, *"Next-generation platform"*, *"Built for modern teams"*, *"Elevate your experience"*.
- **Headline rule**: State the concrete mechanism or outcome in `6–10` words (`"Cut cloud Postgres spend by 42% without downtime"` instead of `"The Future of Intelligent Database Optimization"`).
- **CTA specificity**: Replace vague `"Get Started"` / `"Learn More"` with concrete action + object (`"Run free schema audit"`, `"Book 15-min architecture review"`).

### Pass 5 — Typography & Hierarchy (`typography`)
- **3-level contrast**: Display/H1 (`clamp(2.5rem, 4.5vw, 4.25rem)`, `line-height: 1.04–1.10`, `letter-spacing: -0.03em`) must clearly dominate H2 (`clamp(1.75rem, 3vw, 2.5rem)`) and body (`1rem–1.125rem`, `line-height: 1.55–1.65`).
- Apply `text-wrap: balance` on headings and `text-wrap: pretty` on body copy.
- Apply `font-variant-numeric: tabular-nums` on all prices, counters, tables, and timestamps.

### Pass 6 — Layout & Grid (`layout`)
- **Break the 3-equal-card monotony**: Never stack two `3-column equal card grids` back-to-back. Alternate between:
  1. Asymmetric `7/5` or `8/4` feature split with live UI preview.
  2. Editorial typographic comparison table or numbered manifesto strip.
  3. Bento grid (`2-col` + `1-col` tall span) where each cell contains an interactive or visual artifact, not just text.
- Verify concentric border radii: `R_outer = R_inner + padding` (e.g., outer card `20px` radius with `8px` padding -> inner image/panel `12px` radius).

### Pass 7 — Fine Details & Surface Polish (`details`)
- Add subtle inner top highlight (`box-shadow: inset 0 1px 0 0 rgba(255,255,255,0.08)`) on dark-mode elevated cards.
- Ensure interactive controls have explicit `:hover`, `:active` (`transform: scale(0.97)`), and `:focus-visible` states.
- Check alignment of baselines in navbars, badge pills, and pricing rows (`align-items: baseline` for price + `/mo` suffix).

### Pass 8 — Visuals & Story Video (`visuals`)
- Every hero or primary feature section must show **the product in action**, not an abstract stock photo or floating 3D blob.
- **4-Scene CSS Story Video Pattern (`.s1` .. `.s4`)**: When recording or embedding a product walkthrough without external MP4 assets, build a self-running 4-scene CSS/JS state machine (`10–14s` loop with clickable scene progress tabs):
  - **Scene 1 (`.s1` — Trigger/Input)**: User inputs a real query, command, or file (typewriter cursor + realistic payload).
  - **Scene 2 (`.s2` — Processing/Graph)**: System parses and routes the input (animated progress steps, latency badges in `ms`).
  - **Scene 3 (`.s3` — Diff/Artifact)**: Concrete output renders on screen (code diff, generated deck, financial reconciliation table).
  - **Scene 4 (`.s4` — Outcome/Metric)**: Verified result badge + one-click export/deploy confirmation.

### Pass 9 — Motion & Scroll Choreography (`motion`)
- Restrict CSS transitions to composite properties (`transform`, `opacity`). Never use `transition: all`.
- Use crisp exponential-out easing (`cubic-bezier(0.22, 1, 0.36, 1)` or `cubic-bezier(0.16, 1, 0.3, 1)`), durations `150ms–240ms` for micro-interactions and `450ms–650ms` for section reveals.
- Respect `@media (prefers-reduced-motion: reduce)` by disabling scroll transforms and auto-advancing carousels.
