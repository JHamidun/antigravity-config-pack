# Linear & Vercel UI Physics and Optical Polish (`emilkowalski/skills` + `jakubkrehel/make-interfaces-feel-better`)

> **Sources**: Synthesized from **Emil Kowalski** (`emilkowalski/skills`, Design Engineering at Linear/Vercel, MIT) and **Jakub Krehel** (`jakubkrehel/make-interfaces-feel-better`, MIT).

Use this reference whenever designing or auditing micro-interactions, modals, popovers, buttons, cards, and typography in product interfaces (`design-taste`, `frontend-design`, `website-creation`).

---

## Part 1 — Emil Kowalski's 8-Category Animation & Interaction Audit

### 1. Purpose & Frequency Matrix (Should It Animate at All?)
- **High-frequency actions (`100+ times/day`)**: Keyboard navigation (`j/k`), command palette (`⌘K`) switching, tab toggling, and menu hover highlights in operational tools **must have zero or near-instant (`< 100ms`) animation**. Delayed animations on high-frequency actions feel like lag.
- **Medium-frequency actions**: Dropdowns, popovers, drawers, toast notifications, and button press states benefit from crisp `140ms–200ms` transitions that explain spatial origin.
- **Low-frequency / high-delight moments**: First-run onboarding, checkout confirmation, or marketing hero reveals can use `350ms–600ms` choreographed spring/stagger sequences.

### 2. Easing & Duration Discipline (`< 300ms` UI Rule)
- **Standard UI transitions**: Keep between **`150ms` and `250ms`**. Anything over `300ms` in product UI feels sluggish.
- **Easing selection by motion type**:
  - **Entering / Appearing on screen**: Use **`ease-out`** (`cubic-bezier(0.215, 0.61, 0.355, 1)` or strong expo-out `cubic-bezier(0.16, 1, 0.3, 1)`). Fast initial velocity makes the UI feel immediately responsive; gentle deceleration settles the element naturally.
  - **Moving / Morphing on screen**: Use **`ease-in-out`** (`cubic-bezier(0.645, 0.045, 0.355, 1)`) or a physical spring (`stiffness: 400, damping: 30`).
  - **Never use `ease-in` or `linear`** for UI entry/exit (linear is reserved only for continuous progress bars, marquees, or time-based spinners).

### 3. Physicality & Spatial Origin (`scale(0.95)` Rule)
- **Never animate popovers/modals from `scale(0)`**: Real-world objects do not materialize from a zero-dimensional point. Start entering overlays at **`scale(0.95)` or `scale(0.97)`** combined with opacity transition (`0 -> 1`) and a subtle `4px–6px` directional translate.
- **Anchor-aware `transform-origin`**: Set `transform-origin` to match the trigger button's position (`top left`, `bottom center`, or Radix `--radix-popover-content-transform-origin`) so the menu unfolds directly out of the control that spawned it.
- **Tactile button press**: Apply `transform: scale(0.97)` on `:active` (`100ms ease-out`) so buttons feel physically depressible.

### 4. Interruptibility (Transitions & Springs > CSS Keyframes)
- Prefer **CSS transitions** or **spring physics** (`motion/react` / Framer Motion) over `@keyframes` for interactive states (hover, toggle, drawer open/close).
- Why: If a user clicks open and immediately closes a drawer `80ms` later, a CSS transition or spring smoothly reverses from its current velocity and mid-flight position, whereas `@keyframes` snaps jarring back to `0%`.

### 5. Compositor Performance (`transform` & `opacity` Only)
- Animate **only** `transform` (`translate3d`, `scale`, `rotate`) and `opacity`.
- Never animate `height`, `width`, `top`, `left`, `margin`, `padding`, or `border-width` directly on every frame (triggers Layout + Paint thrashing). For smooth accordion/height transitions, use CSS Grid `grid-template-rows: 0fr -> 1fr` or FLIP transforms.
- Apply `will-change: transform` sparingly (only during active drag/gesture or on persistent hero layers).

### 6. Accessibility & Input Device Guards
- **Hover Gate**: Wrap hover-only visual shifts in `@media (hover: hover) and (pointer: fine)` so touch devices do not get stuck in sticky fake-hover states after a tap.
- **Reduced Motion**: Under `@media (prefers-reduced-motion: reduce)`, replace spatial translations/zooms with simple `150ms` opacity crossfades rather than breaking state transitions entirely.

### 7. Cohesion & Tokenization
- Define shared motion tokens in `:root` so every component speaks the same physical language:
  ```css
  :root {
    --ease-out-quart: cubic-bezier(0.165, 0.84, 0.44, 1);
    --ease-out-expo: cubic-bezier(0.16, 1, 0.3, 1);
    --ease-in-out-cubic: cubic-bezier(0.645, 0.045, 0.355, 1);
    --duration-fast: 140ms;
    --duration-normal: 200ms;
    --duration-slow: 320ms;
  }
  ```

### 8. High-Leverage Micro-Interactions (Missed Opportunities)
- **Contextual Icon Swap (Copy -> Checkmark)**: When swapping a Copy icon to a Checkmark on click, crossfade both icons using `transform: scale(0.25 -> 1)` + `filter: blur(4px -> 0px)` over `180ms var(--ease-out-quart)`.
- **Sliding Active Pill**: In segmented controls and tab bars, animate a shared background indicator across tabs rather than blinking background colors on/off.

---

## Part 2 — Jakub Krehel's 19 Optical Polish & Surface Rules

| # | Rule | Exact Implementation Recipe |
|---|---|---|
| 1 | **Concentric Border Radius** | When nesting a rounded element inside a rounded container, calculate `R_outer = R_inner + padding` (e.g., `R_inner = 12px`, `padding = 8px` -> `R_outer = 20px`). Equal radii create awkward pinched corners. |
| 2 | **Optical Alignment > Geometric Center** | Play triangles (`▶`) and right chevrons (`›`) have visual mass shifted left; nudge them `1px–2px` right inside circular buttons. Uppercase badges inside pills often need `padding-top` `1px` larger than `padding-bottom`. |
| 3 | **Shadows vs. Hairline Borders** | In **Light Mode**, multi-layered subtle box-shadows + `1px solid rgba(0,0,0,0.06)` create crisp depth: `0 1px 2px rgba(0,0,0,0.04), 0 4px 12px rgba(0,0,0,0.03)`. In **Dark Mode**, drop shadows disappear — use `1px solid rgba(255,255,255,0.08)` + `inset 0 1px 0 rgba(255,255,255,0.06)`. |
| 4 | **Subtle Image Outlines** | User avatars, screenshots, and product thumbnails that have white/dark edges blend into the page background. Always add `outline: 1px solid oklch(0 0 0 / 0.08)` (`outline-offset: -1px`) on light mode or `oklch(1 0 0 / 0.1)` on dark mode. |
| 5 | **Minimum `44×44px` Hit Area** | Small `24×24px` icon buttons (close `×`, copy, info) must expand their invisible hit target via `position: relative` + `::after { content: ""; position: absolute; inset: -10px; }`. |
| 6 | **Tabular Numbers (`tabular-nums`)** | Apply `font-variant-numeric: tabular-nums` to all live counters, timers, financial tables, and pricing toggles so digits never jitter horizontally when updating. |
| 7 | **Text Wrap `balance` & `pretty`** | Set `text-wrap: balance` on headings (`h1–h4`, max 6 lines) and `text-wrap: pretty` on paragraphs and card descriptions to eliminate single-word orphans on the last line. |
| 8 | **Font Smoothing on Dark Surfaces** | White text on dark backgrounds looks artificially bold due to subpixel rendering. Apply `-webkit-font-smoothing: antialiased; -moz-osx-font-smoothing: grayscale;` on dark roots. |
| 9 | **Scrollbars & Layout Shift (`scrollbar-gutter`)** | Opening a modal or accordion that triggers vertical overflow shifts the layout by `15px`. Use `scrollbar-gutter: stable` on the scroll container. |
| 10 | **Input Zoom Prevention on iOS (`>= 16px`)** | Mobile Safari forcefully zooms the viewport if `<input>` or `<textarea>` has `font-size < 16px`. Always keep form inputs at `16px` (`1rem`) on mobile viewports (or scale down visually via `transform` if compact UI is required). |
| 11 | **Selection Highlight Polish** | Customize `::selection` with brand-tinted background (`background: color-mix(in oklch, var(--accent) 22%, transparent)`) so text selection feels intentional. |
| 12 | **Prevent Layout Shift on Bold Hover** | Never change `font-weight: 400 -> 600` on nav links on hover (widens text and shifts siblings). Either pre-allocate the bold width using a collapsed `::after` `attr(data-text)` pseudo-element or change color/opacity on hover instead. |
| 13 | **Mask Fade on Horizontal Scroll / Marquee** | Apply edge fade masks on horizontal scroll strips: `mask-image: linear-gradient(to right, transparent, black 24px, black calc(100% - 24px), transparent)`. |
| 14 | **Dialog Backdrop Blur + Scale** | Pair modal entry (`scale(0.96 -> 1)`) with a subtle backdrop transition (`background: rgba(0,0,0,0.45); backdrop-filter: blur(4px)`). |
| 15 | **Disabled State Clarity** | Never rely on `opacity: 0.3` alone (fails legibility). Use muted surface tokens + `cursor: not-allowed` + tooltip explaining *why* the action is disabled. |
| 16 | **Skeleton Shimmer Matching Geometry** | Skeleton loaders must mirror the exact heights, radii, and line counts of the loaded component so the swap causes `0px` vertical jump. |
| 17 | **SVG `vector-effect: non-scaling-stroke`** | When scaling decorative SVG frames or charts, keep stroke thickness constant with `vector-effect="non-scaling-stroke"`. |
| 18 | **Subgrid Alignment for Card Rows** | In multi-column card grids where cards have 1-line vs 3-line descriptions, use `grid-template-rows: subgrid; grid-row: span 3;` so headers, bodies, and footer CTAs align horizontally across the row. |
| 19 | **Keyboard Shortcut KBD Styling** | Style `<kbd>` hints (`⌘K`, `Esc`) with `font-family: var(--font-mono)`, `font-size: 11px`, `padding: 2px 5px`, `border-radius: 5px`, and a `1px` bottom bevel (`box-shadow: 0 1px 0 rgba(0,0,0,0.15)`). |
