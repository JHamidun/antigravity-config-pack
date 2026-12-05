---
origin: Motionsites-AI/claude-skill
license: MIT
---

# MotionSites Award-Level Cinematic Landing Page Methodology & 58 Code Recipes

> Source: **Motionsites-AI/claude-skill** (MIT, 1,091★). Distilled workflow, taste parameters, 58 tested code techniques, public CloudFront/Mux media shelf, and the Playwright self-screenshot Visual QA loop.

## 1. Core Workflow (Why AI Websites Fail & How to Fix It)

Average AI websites fail for three reasons: a vague plan, no real media, and nobody looking at the rendered result. Follow this 6-step loop on every award-level build:

1. **Settle 5 Decisions First (Don't Interrogate)**:
   - **What & Who**: Product/person and the visitor being persuaded.
   - **Mood in 3 words**: e.g., `"calm, expensive, nocturnal"`.
   - **The Signature**: **One** memorable idea per page (a real 3D object, a cursor-scrubbed film, a giant word behind a cut-out, or a pinned cinematic stage) + **2–4 quiet supporting techniques** (blur-rise entrance, liquid-glass material, italic-serif accent, section reveal). Never stack 5+ heavy effects in one viewport.
   - **Output**: Single-file `index.html` (default, CDN pinned) or React/Vite/Tailwind (`website-creation` Mode B).
   - **Scope**: Hero (default when unspecified) or full landing page.
2. **Source Media First (Before Layout)**:
   - Priority: (1) User's own assets → (2) AI-generated keyframe (`gemini-3.1-flash-image-preview` or `gpt-image-2.5-sunburst`) animated via `veo-3.1-generate-preview` → (3) Public MotionSites Media Shelf (see §4) → (4) Type-led monochrome + grain + giant `14–28vw` display word (never grey placeholder boxes or random stock).
3. **Write a Numeric Build Spec**:
   - Every element gets exact values: hex/HSL tokens, `clamp()` sizes, letter-spacing, cubic-bezier easings, z-index layers, and real brand copy (3–9 word headline over 2–3 lines, verb-first 2–3 word CTA).
4. **Build with Tested Recipes**:
   - First CSS rule sets `html, body { background: ... }` so there is zero white flash before media loads.
   - Respect `prefers-reduced-motion: reduce` and keep rest states visible if JS fails.
5. **Mandatory Screenshot-and-Fix Loop (Playwright QA)**:
   - Capture `desktop.png` (`1440×900`), `mobile.png` (`390×844`), and `desktop-early.png` (`350ms` after DOMContentLoaded).
   - Score 1–10 across 10 rubric axes (see §5). Fix the 3 weakest areas with concrete numeric edits and re-shoot until average ≥ 8.0 and no axis < 7.0.

---

## 2. Gallery-Grade Craft Numbers (Typography, Color, Surfaces, Motion)

### Typography Scale & Pairing Archetypes
- **4 Pairing Archetypes**:
  1. *Editorial serif display + neutral grotesk*: High-contrast italic serif (`Instrument Serif`, `Playfair Display`, `Newsreader`) for H1 or 1–3 accent words inside a sans headline (`Inter`, `Plus Jakarta Sans`, `Outfit`).
  2. *Single grotesk system*: Weight `400–500` (never bold), tight tracking (`-0.03em` to `-0.05em`), scale contrast (`5–6×` body size) does the work.
  3. *Heavy condensed mega type*: Uppercase `14–28vw`, line-height `0.75–0.88`, weight `800–900` (`Anton`, `Kanit`, `Unbounded`).
  4. *Mono micro-label system*: `10–12px`, uppercase, `+0.15em` to `+0.30em` tracking, `40–60%` opacity (`JetBrains Mono`, `Geist Mono`) for indices (`01 / 05`, `// Capabilities`).

| Role | Desktop / Fluid Size | Line-Height | Tracking | Weight |
|---|---|---|---|---|
| **Display / H1** | `clamp(36px, 6.2vw, 88px)` | `0.90 – 1.05` (`0.95` sweet spot) | `-0.025em` to `-0.05em` | `300 – 500` |
| **Mega Wordmark** | `14vw – 28vw` | `0.75 – 0.88` | `-0.04em` to `-0.08em` | `800 – 900` |
| **Section H2** | `clamp(24px, 4vw, 52px)` | `1.05 – 1.12` | `-0.02em` to `-0.035em` | `400 – 500` |
| **Lede / Subhead** | `15.5px – 18px` (`max-w: 28–42rem`) | `1.45 – 1.60` | `-0.01em` | `300 – 400` |
| **Nav & Buttons** | `13px – 15px` | `1.0 – 1.2` | `-0.01em` | `500` |
| **Micro-Labels** | `10px – 13px` | `1.0 – 1.3` | `+0.15em` to `+0.30em` | `500 – 600` |

### Color & Surface Rules
- **Page background equals media edge color**: `#000000`, `#050505`, `#0a0a0a` on dark; `#fcfcfc`, `#f7f5f0`, `#f0f0ee` on light.
- **Hierarchy from opacity, not extra hues**: Define HSL triplets (`--fg: 0 0% 100%`) and step text through `100% → 80% → 60% → 40%`. Borders use `hsl(var(--fg) / 0.12)`.
- **Text protection over video**: Use directional bottom scrims (`linear-gradient(to top, var(--bg) 0%, transparent 45%)`) or soft text-shadows (`0 2px 18px rgba(0,0,0,0.42)` for body, `0 16px 38px rgba(0,0,0,0.32)` for display), never a flat 50% black wash over the whole video.
- **Film grain**: Fixed SVG `feTurbulence` fractalNoise overlay at `0.04–0.12` opacity with `pointer-events: none` to unify video and UI and eliminate gradient banding.

### Motion Choreography Tokens
- **Entrance Sequence**: `nav (0.0s) → eyebrow (0.1s) → H1 (0.2s) → sub (0.35s) → CTA (0.5s) → secondary strip (0.65s)`. Total sequence finishes by `~1.5s`.
- **Easings**:
  - Entrances: `cubic-bezier(0.22, 1, 0.36, 1)` or `cubic-bezier(0.16, 1, 0.3, 1)`
  - State changes: `cubic-bezier(0.4, 0, 0.2, 1)`
  - Spring overshoot (chips/checks): `cubic-bezier(0.34, 1.56, 0.64, 1)`
  - Bottom sheets / drawers: `cubic-bezier(0.32, 0.72, 0, 1)`
- **Lerp factors**: `0.10` cursor spotlight, `0.12` pointer parallax & video scrub, `0.14` pinned scroll stages.

---

## 3. Catalog of 58 Tested Cinematic Techniques (7 Categories)

Pick **1 signature** (medium/heavy) + **2–4 quiet supporting techniques** (light):

### Category A: Video & Media (9 Techniques)
1. **Cinematic background video layer (`medium`)**: `position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover` with `autoplay muted loop playsinline preload="auto"`. Starts at `opacity: 0; transform: scale(1.06)` and transitions to `opacity: 1; transform: scale(1)` over `1.8s` on `loadeddata`.
2. **Seamless video loop with rAF opacity fades (`light`)**: Monitors `video.currentTime` and `video.duration` inside `requestAnimationFrame`, fading opacity out over the last `0.5s` and fading back in over the first `0.5s` to hide hard loop cuts.
3. **Background-video framing & art direction (`light`)**: Uses `object-position: 70% center` or `115%` oversizing so the video subject occupies the right third while copy sits cleanly in the left negative space; switches to portrait crop or stacked `4:5` container on `<768px`.
4. **Edge-blend scrims & text protection (`light`)**: Multi-stop `linear-gradient` melting the hero video edges directly into the solid `--bg` color of the next section.
5. **Progressive bottom blur (`medium`)**: Stacked `backdrop-filter: blur(2px → 8px → 20px)` strips with `mask-image: linear-gradient(to bottom, transparent, black)` behind bottom-anchored hero typography.
6. **Cursor-scrubbed video (`medium`)**: Maps pointer X (`clientX / innerWidth`) to `video.currentTime` via a `0.12` lerp factor, guarded by `if (!video.seeking)` so a turntable or head-turn video behaves like an interactive 3D object on desktop.
7. **Scroll-scrubbed video with canvas frame cache (`heavy`)**: Pre-extracts frames into an offscreen `<canvas>` bitmap array (`60–120` frames) and draws `frames[Math.round(scrollProgress * (N - 1))]` on scroll for zero-decode-lag scrubbing.
8. **Boomerang (ping-pong) video loop (`light`)**: Pre-rendered forward+reverse FFmpeg clip (`xfade`) for non-looping smoke/bloom footage.
9. **Crossfading multi-video scene switcher (`heavy`)**: 3–5 mood pills crossfading stacked `<video>` layers (`opacity: 0 ↔ 1` over `900ms`).

### Category B: Surfaces & Buttons (8 Techniques)
10. **Liquid-glass surface (`light`)**: Specular rim + chromatic refraction approximation:
    ```css
    .liquid-glass {
      background: linear-gradient(135deg, rgba(255,255,255,0.14) 0%, rgba(255,255,255,0.04) 100%);
      backdrop-filter: blur(20px) saturate(180%);
      -webkit-backdrop-filter: blur(20px) saturate(180%);
      border: 1px solid rgba(255,255,255,0.18);
      box-shadow: 0 8px 32px rgba(0,0,0,0.28), inset 0 1px 0 rgba(255,255,255,0.35), inset 0 -1px 0 rgba(255,255,255,0.08);
    }
    ```
11. **Frosted glass UI kit (`light`)**: Chips, announcement badges, numbered panels (`01 //`), and floating contact cards over video.
12. **Premium button finishes (`light`)**: Liquid metal (multi-stop specular gradient + inner highlight), halo glow (`radial-gradient` hover bloom), and jewel pills.
13. **Text-roll button with rotating arrow chip (`light`)**: Dual stacked label spans sliding `translateY(-100%)` on hover (`500ms cubic-bezier(0.22,1,0.36,1)`) while a circular arrow disc rotates `-45deg`.
14. **Sliding-fill buttons + hard offset shadow (`light`)**: Editorial colour-wipe hover from bottom/left.
15. **Animated gradient border ring (`light`)**: Conic-gradient rotating border mask (`@property --angle`, `3s linear infinite`) around a primary CTA pill.
16. **Media card hover (`light`)**: `16:9` or `4:3` rounded-3xl container where media scales `1.05` over `700ms` and an icon disc expands into a `"View case ↗"` pill.
17. **Texture overlays (`light`)**: SVG fractal grain, halftone dot matrix, and `5%` architectural grid lines (`1px rgba(255,255,255,0.08)`).

### Category C: Typography & Text Motion (13 Techniques)
18. **Staggered blur-rise load choreography (`light`)**: `opacity: 0 → 1`, `translateY(24px → 0)`, `filter: blur(10px → 0)` over `800ms`.
19. **Fail-safe entrance system (`light`)**: CSS animation with a JS `setTimeout(..., 1600)` fallback that forces `.is-visible` so no element ever stays invisible.
20. **Word-by-word blur-in headline (`light`)**: Splits headline into word spans with `80–100ms` stagger; preserves `0.28em` margin-right so negative tracking doesn't collapse spaces.
21. **Split-text masked line/char entrances (`light`)**: Words/lines rise from `translateY(110%)` inside `overflow: clip` wrappers.
22. **Serif-italic accent words (`light`)**: 1–3 key words in `Instrument Serif` italic at `1.08em` scale and muted/tinted hue inside a clean grotesk H1.
23. **Gradient-clipped metallic text (`light`)**: Vertical silver/champagne `background-clip: text` with subtle shine sweep.
24. **Scramble / decode text (`light`)**: Monospace glyph cycling (`01/#*+`) resolving left-to-right over `600ms` on load or hover.
25. **Typewriter with zero-reflow caret (`light`)**: Pre-measured container height + blinking caret for AI/persona headlines.
26. **Rotating word slot (`light`)**: Vertical reel cycling 3–4 verbs/roles inside an inline-grid slot.
27. **Scroll-linked word/char opacity reveal (`medium`)**: Manifesto paragraph stepping word opacity from `0.18` to `1.0` as the section scrolls through the viewport.
28. **Giant display type as architecture (`light`)**: `18–26vw` ghost word behind a foreground PNG cut-out (`z-index: 1` text, `z-index: 2` cut-out, `z-index: 3` CTA).
29. **Geometric SVG wordmark assembly (`light`)**: Stroke-dashoffset + polygon slide-in for brand headers.
30. **Count-up stats & counter preloader (`light`)**: `requestAnimationFrame` eased number counter with `tabular-nums`.

### Category D: Depth & Pointer Interaction (8 Techniques)
31. **Depth carousel with role slots + colour crossfade (`medium`)**: 3–6 items rotating through `[left, center, right, hidden]` transforms while the page backdrop crossfades to each item's signature hex.
32. **Magnetic hover (`light`)**: Translates button/subject `(dx * 0.25, dy * 0.25)` toward pointer within `120px` radius, springing back on `pointerleave`.
33. **Pointer parallax depth layers (`light`)**: Background (`-12px`), mid subject (`+18px`), foreground badge (`+32px`) driven by lerped pointer coordinates.
34. **Cursor-following spotlight reveal mask (`medium`)**: Two pixel-aligned images (e.g., wireframe vs render, day vs night) where top layer uses `mask-image: radial-gradient(240px circle at var(--mx) var(--my), black 0%, transparent 100%)`.
35. **Cursor image trail (`medium`)**: Spawns decaying portfolio thumbnail stamps along pointer trajectory when velocity exceeds threshold.
36. **Exclusion-blend overlay UI & custom cursor (`light`)**: Fixed nav/cursor with `mix-blend-mode: exclusion` so white UI stays legible across dark video and white sections.
37. **Orbit rings with counter-rotating avatars (`medium`)**: Concentric SVG/CSS rings (`180px`, `260px`, `340px`) with counter-rotating avatar nodes (`--rotate` inverse) so avatars stay upright.
38. **Sand-dissolve / noise image transition (`heavy`)**: SVG `feDisplacementMap` + `feTurbulence` transition between chapter visuals.

### Category E: Scroll Choreography (7 Techniques)
39. **Viewport-triggered staggered reveal + corner decor (`light`)**: `IntersectionObserver` (`threshold: 0.15`, once) triggering `y: 28px → 0` + architectural `+` corner marks.
40. **Sticky cinematic stage with CSS-variable choreography (`heavy`)**: `300vh` outer track with `position: sticky; top: 0; height: 100dvh` stage writing `--scroll-p: 0..1` to drive multi-layer transforms.
41. **Panel slide-over + scattered gallery (`medium`)**: Next section slides over the sticky hero with `border-radius: 48px 48px 0 0; margin-top: -48px; z-index: 10`.
42. **Pinned heading with counter-drifting parallax columns (`medium`)**: Sticky center title while left/right image columns drift at `1.0x` and `1.35x` scroll speed.
43. **Sticky stacking cards that scale down (`medium`)**: Process/case-study cards with `position: sticky; top: calc(80px + var(--i) * 24px)` scaling to `0.94` as the next card covers them.
44. **Scroll-linked opposing marquee rows (`medium`)**: Dual horizontal rails shifting `translateX` in opposite directions proportional to scroll velocity.
45. **3D tilted text crawl (`medium`)**: `perspective(900px) rotateX(22deg)` scroll-linked manifesto.

### Category F: Layout & UI Components (11 Techniques)
46. **Hero composition patterns (`light`)**: (a) Centred stack, (b) Bottom-anchored split (H1 bottom-left, sub+CTA bottom-right), (c) Left column over right-third video subject, (d) Editorial four-corners.
47. **Viewport-locked single-frame poster hero (`light`)**: `height: 100dvh; overflow: clip` grid with `max-height: 820px` laptop media queries so the CTA never clips below the fold.
48. **Floating pill navigation (`light`)**: Split glass pills (44px logo disc + center links pill + right solid inverse CTA pill).
49. **Expanding glass capsule menu (`light`)**: Compact pill morphing width/height on click.
50. **Mobile menu (`light`)**: 2-line burger morphing to `×` + full-screen frosted drawer with body scroll lock and `Esc` close.
51. **Overlapping avatar trust cluster (`light`)**: `3 × 32px` avatars with `-8px` margin overlap and `2px` page-bg ring + 1-line social proof.
52. **Selectable chip group with spring check (`light`)**: Interactive inquiry form chips (budget, scope) with spring scale-in checkmark.
53. **In-page product UI mockup (`light`)**: Authentic glass/dark app window with real tabular data and interactive tabs instead of fake div rectangles.
54. **Desktop grid → mobile scroll-snap rail (`light`)**: `grid-cols-3` on desktop collapsing to `flex overflow-x-auto snap-x snap-mandatory` on `<768px`.
55. **Seamless infinite marquee (`light`)**: Duplicated track `translateX(-50%)` with `mask-image: linear-gradient(90deg, transparent, black 12%, black 88%, transparent)`.
56. **Infinite looping card slider (`light`)**: Drag/button carousel with velocity snap.

### Category G: 3D & WebGL (2 Techniques)
57. **Real 3D model hero (`heavy`)**: Three.js (`three@0.170.0`) + `GLTFLoader` / `DRACOLoader` or procedural geometry (`code-cartoon/references/procedural-threejs-img2threejs.md`), rim lighting, HDRI environment, and gentle pointer tilt.
58. **Animated shader backdrop (`heavy`)**: Custom WebGL fragment shader (domain-warped simplex swirl, chroma blob, or fluted glass refraction) running at `devicePixelRatio: Math.min(window.devicePixelRatio, 1.5)`.

---

## 4. Public MotionSites Media Shelf (Ready-to-Use URLs)

When the user does not supply footage and you need an instant, zero-cost, CORS-enabled cinematic video loop or alpha cut-out for a hero prototype, pick from these verified public CloudFront/Mux assets (always inform the user which stand-in asset was used):

### Ambient & Abstract Dark Hero Loops (MP4 / HLS)
- **Aethera dark atmospheric flow**: `https://d8j0ntlcm91z4.cloudfront.net/user_38xzZboKViGWJOttwIXH07lWA1P/hf_20260328_083109_283f3553-e28f-428b-a723-d639c617eb2b.mp4`
- **Bloom AI glowing organic dark loop**: `https://d8j0ntlcm91z4.cloudfront.net/user_38xzZboKViGWJOttwIXH07lWA1P/hf_20260315_073750_51473149-4350-4920-ae24-c8214286f323.mp4`
- **Bold Studio architectural dark motion**: `https://d8j0ntlcm91z4.cloudfront.net/user_38xzZboKViGWJOttwIXH07lWA1P/hf_20260606_154941_df1a96e1-a06f-450c-bd02-d863414cc1a0.mp4`
- **Cybernetic / AI Runtime dark loop**: `https://d8j0ntlcm91z4.cloudfront.net/user_38xzZboKViGWJOttwIXH07lWA1P/hf_20260809_012548_ef22562c-c0ae-4816-ad9d-f8922af4e6a7.mp4`
- **Equilibrium minimal liquid metal loop**: `https://d8j0ntlcm91z4.cloudfront.net/user_38xzZboKViGWJOttwIXH07lWA1P/hf_20260511_230229_7c9bc431-46cf-489a-948d-e8144d8eb5d4.mp4`
- **Portal Hero surreal silhouette loop**: `https://d8j0ntlcm91z4.cloudfront.net/user_38xzZboKViGWJOttwIXH07lWA1P/hf_20260406_094145_4a271a6c-3869-4f1c-8aa7-aeb0cb227994.mp4`
- **Cosmic Portfolio HLS stream**: `https://stream.mux.com/Aa02T7oM1wH5Mk5EEVDYhbZ1ChcdhRsS2m1NYyx4Ua1g.m3u8`

### Interactive / Scrubbable & Nature Mood Videos
- **Neon Logic mouse-scrubbed hero object**: `https://d8j0ntlcm91z4.cloudfront.net/user_38xzZboKViGWJOttwIXH07lWA1P/hf_20260622_083515_290e5a10-0b95-41af-a5e2-32b6389baa4d.mp4`
- **Intelligent Operations scroll-scrubbed clip**: `https://d8j0ntlcm91z4.cloudfront.net/user_38xzZboKViGWJOttwIXH07lWA1P/hf_20260729_102822_0e6c87e8-c141-4744-bf32-ad30db296371.mp4`
- **Immersive Ocean slow aerial waves**: `https://d8j0ntlcm91z4.cloudfront.net/user_38xzZboKViGWJOttwIXH07lWA1P/hf_20260622_204221_5339e40b-e73d-4ab0-9c65-79c18c66fd50.mp4`
- **Stillmind multi-scene nature pack (4 moods)**:
  - Scene 1: `https://d8j0ntlcm91z4.cloudfront.net/user_38xzZboKViGWJOttwIXH07lWA1P/hf_20260702_081127_0992a171-d3c6-4978-8213-0ec5df8b6d63.mp4`
  - Scene 2: `https://d8j0ntlcm91z4.cloudfront.net/user_38xzZboKViGWJOttwIXH07lWA1P/hf_20260702_092026_dd05b805-ea0f-40b2-8c52-332b88502592.mp4`

### Paired Spotlight Reveal Stills (`2688×1520`)
- **Base image (`BG_IMAGE_1`)**: `https://d8j0ntlcm91z4.cloudfront.net/user_38xzZboKViGWJOttwIXH07lWA1P/hf_20260609_195923_b0ba8ace-1d1d-4f2c-9a28-1ab84b330680.png`
- **Reveal image (`BG_IMAGE_2`)**: `https://d8j0ntlcm91z4.cloudfront.net/user_38xzZboKViGWJOttwIXH07lWA1P/hf_20260609_201152_bba90a12-bf12-459f-91f0-51f237dbaf3b.png`

---

## 5. Playwright Self-Screenshot Visual QA Loop

Never deliver a cinematic landing page without visually inspecting the rendered screenshots at desktop (`1440×900`), mobile (`390×844`), and early paint (`350ms`):

1. **Blocking Failures (Immediate Fix)**:
   - Any `console.error`, failed network request (`HTTP >= 400`), or `brokenImages` (`naturalWidth === 0`).
   - Mobile or desktop horizontal overflow (`document.documentElement.scrollWidth > clientWidth + 1`).
   - White flash in `desktop-early.png` on a dark theme.
   - Display font missing from `document.fonts` (falling back to system sans).
   - Unreadable copy colliding with bright video regions or clipped below a `100dvh` hero.
2. **10-Point Jury Rubric (Bar: Average ≥ 8.0, No Axis < 7)**:
   - `1. First glance (3-second test)` · `2. Signature idea` · `3. Typography scale & tracking` · `4. Composition & negative space` · `5. Colour & light` · `6. Media integration` · `7. Motion choreography` · `8. Mobile adaptation` · `9. Sharp brand copy` · `10. Surface polish`.
3. **Iterative Fix Rule**: Write down the 3 lowest-scoring axes with concrete numeric changes (e.g., `"increase H1 from 56px to clamp(52px, 6.5vw, 88px) with -0.04em tracking"`, `"add 45% bottom gradient scrim over video"`), apply them, and re-capture (up to 3 rounds).
