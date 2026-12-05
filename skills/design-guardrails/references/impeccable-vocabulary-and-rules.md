# Impeccable Design Vocabulary: 23 Steering Commands & Deterministic Craft Floor (`pbakaus/impeccable`)

> **Source**: Adapted from **impeccable** (`pbakaus/impeccable`, Apache-2.0). Complements [impeccable-detector.md](file:///~/.gemini/config/skills/design-guardrails/references/impeccable-detector.md) and the automated scanner [impeccable_ui_audit.py](file:///~/.gemini/config/skills/design-guardrails/scripts/impeccable_ui_audit.py).

---

## 1. The 4 Surface Modes (Choose Before Designing)

Every screen belongs to one primary surface mode. Diagnose the mode first so typography, density, and motion match user intent:

| Surface Mode | Primary Goal | Density & Rhythm | Motion Budget | Examples |
|---|---|---|---|---|
| **1. Persuade** | Convert, build trust, explain value proposition | Low-to-medium density, dramatic scale contrast, generous whitespace (`96px+` sections) | Choreographed hero + scroll reveals, interactive product demo | Marketing landing page, pitch site, launch page |
| **2. Operate** | Execute high-frequency workflows with speed and zero friction | High information density, compact `4px/8px` grid, keyboard shortcuts, zero decorative fluff | Instant (`100ms–180ms`), zero scroll-jacking, optimistic UI feedback | SaaS dashboard, IDE, admin console, CRM table |
| **3. Read** | Sustained comprehension, scanning, and reference | `60ch–70ch` measure, `1.6–1.75` line-height, clear marginalia/TOC, warm/low-glare background | Near-zero motion; smooth anchor jumps only | Documentation, longform article, analytical report |
| **4. Experience** | Emotional immersion, storytelling, spatial exploration | Full-bleed viewport stages (`100dvh`), custom cursor/canvas, audio/WebGL optional | Physics-driven timelines, WebGL/Three.js, GSAP ScrollTrigger | Brand showcase, interactive scrollytelling, game UI |

---

## 2. The 23 Impeccable Steering Commands (+ `craft` Full Loop)

When the user invokes any of these steering verbs in Russian or English (e.g., `"impeccable critique"`, `"сделай quieter"`, `"прогони polish"`, `"overdrive"`), apply the exact transformation contract below:

| # | Command | Russian Triggers | Exact Transformation Contract |
|---|---|---|---|
| 1 | **`shape`** | «сформируй бриф», «shape UI» | Pre-code discovery: define surface mode (`Persuade/Operate/Read/Experience`), target persona, anti-goals, and layout architecture before writing UI code. |
| 2 | **`init`** | «инициализируй дизайн-контекст» | Create or update `.impeccable.md` / `DESIGN.md` in project root locking color tokens, font stack, spacing scale, and banned patterns. |
| 3 | **`craft`** *(alias)* | «сделай с нуля по канону» | Full end-to-end build pipeline: `shape` -> build working structure -> `audit` -> `polish`. |
| 4 | **`generate`** | «сгенерируй визуал» | Generate bespoke visual assets via canonical image/SVG tools (`gemini-3.1-flash-image-preview` or `gpt-image-2.5-sunburst`) matching the active palette. |
| 5 | **`critique`** | «разнеси дизайн», «дизайн-критика» | Holistic UX/Design Director review: evaluate hierarchy, emotional resonance, cognitive load, and brand distinctiveness; output prioritized Redline fixes. |
| 6 | **`audit`** | «аудит верстки», «технический UI аудит» | Run deterministic checks ([impeccable_ui_audit.py](file:///~/.gemini/config/skills/design-guardrails/scripts/impeccable_ui_audit.py)) across accessibility, contrast, DOM nesting, and anti-slop rules. |
| 7 | **`polish`** | «дополируй», «финальный лоск» | Fix 1px alignment offsets, optical icon centering, concentric border radii, `tabular-nums`, hover/focus states, and orphan words. |
| 8 | **`bolder`** | «сделай смелее», «добавь характера» | Amplify timid design: increase display type scale by `25–40%`, sharpen contrast, introduce asymmetric composition or a signature visual anchor. |
| 9 | **`quieter`** | «успокой дизайн», «сделай тише» | Dial back aggressive visuals: desaturate competing accents, remove redundant borders/shadows, increase whitespace by `30%`, soften secondary text. |
| 10 | **`distill`** | «убери лишнее», «дистиллируй» | Strip UI to its essence: remove every wrapper card, badge, divider, and paragraph that can be deleted without losing user comprehension. |
| 11 | **`harden`** | «закали UI», «краевые случаи» | Production resilience pass: long German/Russian string overflow (`truncate`/`line-clamp`), empty/error/loading/offline states, double-submit locks, i18n. |
| 12 | **`onboard`** | «пустые состояния», «онбординг» | Design zero-data states and first-run flows that teach by doing (starter templates, sample data toggle, 1-click first action) instead of dead "No items found". |
| 13 | **`animate`** | «оживи интерфейс», «добавь физику» | Add purposeful choreography: staggered entry (`40ms–60ms`), tactile press (`scale(0.97)`), layout FLIP transitions, and spring physics. |
| 14 | **`colorize`** | «добавь цвет со смыслом» | Introduce strategic semantic color to monochromatic UIs using OKLCH harmonies (`60-30-10` rule) without neon/rainbow clutter. |
| 15 | **`typeset`** | «поставь типографику» | Fix font pairings, modular scale, vertical rhythm, `ch` measure (`60–68ch`), `text-wrap: balance/pretty`, and OpenType features (`ss01`, `cv02`, `tabular-nums`). |
| 16 | **`layout`** | «почини сетку», «ритм и композиция» | Rebuild broken grids: replace uniform card walls with asymmetric splits, visual rhythm alternation, and proper proximity grouping. |
| 17 | **`delight`** | «добавь вау-детали», «микро-радость» | Add craft moments: contextual icon morphs, keyboard shortcut hints (`⌘K`), celebratory completion micro-feedback, tactile sound/haptic hooks. |
| 18 | **`overdrive`** | «выкрути на максимум», «шейдеры/60fps» | Push technical ceiling (for `Experience`/`Persuade` surfaces): custom GLSL shaders, spring-driven physics, View Transitions API, or Three.js depth. |
| 19 | **`clarify`** | «перепиши UX-тексты», «ясность копирайта» | Rewrite labels, error messages, tooltips, and CTAs for immediate human clarity; replace jargon and system error codes with actionable recovery steps. |
| 20 | **`adapt`** | «адаптируй под мобилку/экраны» | True multi-viewport adaptation (`320px` -> `1440px` -> `4K`): convert desktop hover-tables into touch-friendly cards/drawers, enforce `44×44px` touch targets. |
| 21 | **`optimize`** | «оптимизируй рендер и скорость» | Eliminate layout thrashing, replace heavy JS animations with compositor CSS, add `content-visibility: auto`, lazy-load below-fold media, fix CLS (`0.00`). |
| 22 | **`extract`** | «вытащи компоненты и токены» | Refactor ad-hoc styles into reusable design tokens (CSS custom properties / Tailwind theme) and composable primitive components. |
| 23 | **`document`** | «задокументируй дизайн-систему» | Write living component/token documentation with Do/Don't examples, usage states, and accessibility contracts. |
| 24 | **`live`** | «живое превью с ползунками» | Inject a temporary floating design-tuning panel (font size, tracking, border radius, contrast sliders) for real-time visual exploration with the user. |

---

## 3. Deterministic Craft Floor (Non-Negotiable Bans)

Every interface generated or reviewed must pass these hard constraints (enforced automatically by `scripts/impeccable_ui_audit.py`):

1. **Zero Neon/Purple AI Gradients**: No `from-purple-*`, `via-indigo-*`, `to-pink-*` or `#8B5CF6 -> #EC4899` glowing backgrounds unless explicitly requested by a brand book.
2. **Zero Raw Emoji in UI Chrome**: Never place `🚀`, `✨`, `🔥`, `💡`, `⚡`, `🎯` inside headings, buttons, nav items, or status badges. Use SVG icons (`lucide-react` / custom stroke SVG).
3. **Zero `transition: all` / `transition-all`**: Always specify exact properties (`transition-[transform,opacity,background-color]`).
4. **Zero Uncompensated `outline: none`**: Removing focus outlines (`outline-none` / `outline: 0`) without a `:focus-visible` ring (`focus-visible:ring-2`) is an accessibility blocker.
5. **Zero Side-Stripe Accent Borders**: Never use `border-left: 4px solid var(--accent)` (`border-l-4`) on feature cards or callouts — a classic LLM slop tell. Use subtle surface tinting or a status dot instead.
6. **Zero Nested Card-in-Card Boxes**: Never place a bordered/shadowed `.card` inside another bordered/shadowed `.card`. Use spacing, hairline dividers, or subtle background shifts (`bg-1` -> `bg-2`).
7. **Zero Bounce/Elastic Easing on Core UI**: Avoid `bounce`, `elastic`, or `ease-in` on dropdowns, modals, and buttons. Use `cubic-bezier(0.22, 1, 0.36, 1)` (expo-out).
8. **Zero Gradient Text on Multi-Line Headings**: `bg-clip-text text-transparent` breaks descenders, selection highlights, and readability on multi-line headings.
