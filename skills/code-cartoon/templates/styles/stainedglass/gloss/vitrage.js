// vitrage.js — «Витраж» (stained glass): the 10 s style test of code-cartoon.
// A tall leaded window in a dark stone wall, seen from inside. Before the turn the sky behind it is cold and overcast:
// the blue mosaic glows faintly, the title «Мультик кодом» lights up piece by piece in pale cold glass. The camera
// cranes down to a glass banderole where `hero.wave()` is scratched out of dark grisaille paint letter by letter.
// Enter (4.417 s) = the sun comes out behind the window: the border ignites ruby and gold from the cursor outward, the
// egg-Socrates insert lights up from the feet, coloured shafts of light fall to the stone floor and the patches sweep as
// the sun moves; the hero waves (his arm swaps between pane sets on twos); «Витраж» lights up letter by letter, the
// inscription band is scratched open; from 7.0 s everything holds still.
// Rules kept from the skill: renderAt(t) is a pure function of t (2D canvases are drawn once per page and cached by
// content key), everything animates on twos (tt = K.twos(t)), no Math.random, the cue sheet comes from the same constants.
import * as THREE from 'three';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';
import opentype from 'three/addons/libs/opentype.module.js';
import * as G from '../engine/glass2d.js';
import { drawHero } from '../engine/hero_glass.js';

// ---------------- fonts ----------------
const FACES = ['CodeB', 'SansM', 'Book'];
await document.fonts.ready;
await Promise.all(FACES.map(f => document.fonts.load(`40px '${f}'`, 'АБВабв{}#>()')
  .then(l => { if (!l.length) console.error(`font not loaded: ${f} (check ../fonts/)`); })
  .catch(() => console.error(`font not loaded: ${f} (check ../fonts/)`))));
const bookResp = await fetch('../fonts/BookmanOldStyle-Bold.ttf');
if (!bookResp.ok) console.error('font not loaded: ../fonts/BookmanOldStyle-Bold.ttf (glass letters)');
const BOOK = opentype.parse(await bookResp.arrayBuffer());
const TM = [['fonts', performance.now()]];   // load-time markers (window.__stats.load)
const BOOK_CAP = 0.681, MAN_CAP = 0.720, JBM_CAP = 0.730;

const { clamp, lerp, inv, E } = K;
const QS = window.QS;
const SC = n => K.scene(n);
const T_CODE = SC('s2_code').start, T_TURN = SC('s3_hero').start, T_POST = SC('s4_poster').start, DUR = TIMING.duration;
const CLICK = K.dAt(T_TURN) / 12;                 // 4.4167: the first drawing at or after the scene boundary
const q25 = t => Math.round(t * 25) / 25;         // light-on times live in the info texture in 1/25 s steps

// ======================= layout (world units = px at zoom 1; y grows DOWN, the wall is the plane z = 0) =======================
const WX0 = -800, WX1 = 800, WYB = 392, WYS = -900, WYA = -1190;     // opening: sill, springing line, apex of the segmental arch
const BORDER = 50, FX0 = WX0 + BORDER, FX1 = WX1 - BORDER, FYB = WYB - BORDER;
const ARCH = (() => { const hw = WX1, rise = WYS - WYA, r = (hw * hw + rise * rise) / (2 * rise); return { r, yc: WYA + r }; })();
const archY = (x, inset = 0) => ARCH.yc - Math.sqrt(Math.max(0, (ARCH.r - inset) ** 2 - x * x));
const TEX_S = 1.5;                                // texels per world unit of the window maps
const YF = 420;                                   // floor plane y
const FOCAL = 2400;                               // camera distance to the wall at zoom 1 = focal length in px
const CAM_A = { x: 0, y: -560, zoom: 1.0 }, CAM_B = { x: 0, y: 30, zoom: 1.0 };
const PED0 = 2.05, PED1 = 3.30;                   // the crane move down to the banderole

// title (pale cold glass, two lines)
const TITLE = [{ text: 'Мультик', base: -712, cap: 150 }, { text: 'кодом', base: -538, cap: 150 }];
// code banderole
const CODE = 'hero.wave()', CODE_SIZE = 88, CODE_ADV = 0.6 * CODE_SIZE;
const BAND = { x0: -706, x1: 22, yc: -355, h: 112 };
const CODE_X0 = Math.round(BAND.x0 + (BAND.x1 - BAND.x0 - CODE.length * CODE_ADV) / 2), CODE_BASE = BAND.yc + Math.round(CODE_SIZE * JBM_CAP / 2);
// poster title
const VIT = { text: 'Витраж', x0: -744, base: 5, capMax: 158, wMax: 800 };
// inscription band (brand)
const BRAND = { text: 'code-cartoon · ExampleProduct', y0: 262, y1: FYB, size: 70 };
// hero insert
const HERO = { x: 452, y: 252, s: 1.48, rect: [96, -560, 790, 290] };

// ======================= timeline (all from TIMING) =======================
const TITLE0 = -0.62, TITLE_STEP = 0.16;          // four letters already lit at t = 0: the first frame is a picture (ink >= 1 %)
const BAND0 = T_CODE, BAND_STEP = 0.07;           // the banderole lights up left to right
const TYPE0 = T_CODE + 0.35, TYPE_STEP = 0.125;   // one character per 1.5 drawings
const TYPE_END = TYPE0 + (CODE.length - 1) * TYPE_STEP;
const SUN0 = CLICK;                                // THE TURN
const HERO_ON = CLICK + 0.06, HERO_SPAN = 0.40;   // the insert lights up from the feet
const WAVE0 = CLICK + 0.50, WAVE1 = T_POST - 0.12;
const BLINK0 = 6.25;
const VIT0 = 5.62, VIT_STEP = 0.12;
const BRAND0 = 6.30, BRAND1 = 6.86;
const FREEZE = T_POST;                             // nothing moves after this
const SWEEP1 = T_POST - 0.12;                      // the sun stops moving

const POSES = {
  rest: { armR: { sh: -0.20, el: -0.60 }, spatAng: 0.20 },
  p0: { armR: { sh: -0.30, el: -0.95 }, spatAng: 0.12 },
  p1: { armR: { sh: -0.35, el: -1.20 }, spatAng: -0.05 },
  p2: { armR: { sh: -0.40, el: -1.42 }, spatAng: -0.16 },
};
function poseAt(tt) {
  if (QS.get('pose')) return { key: QS.get('pose'), pose: POSES[QS.get('pose')], blink: 0 };
  let p = 'rest';
  if (K.at(tt, WAVE1)) p = 'p1';
  else if (K.at(tt, WAVE0)) { const d = K.dOf(tt) - K.dAt(WAVE0); p = ['p0', 'p1', 'p2', 'p1'][Math.floor(d / 2) % 4]; }
  const blink = K.at(tt, BLINK0) && !K.at(tt, BLINK0, 2) ? 1 : 0;
  return { key: p + (blink ? 'b' : ''), pose: POSES[p], blink };
}

// ======================= the cue sheet (sound from the same constants) =======================
const CUES = []; window.CUES = CUES;
const cue = (t, k, g = 1, extra) => CUES.push(Object.assign({ t: +(Math.ceil(t * 12 - 1e-6) / 12).toFixed(3), k, g }, extra || {}));
const PENTA = [523.25, 587.33, 659.25, 783.99, 880.0, 1046.5, 1174.66, 1318.51, 1567.98, 1760.0, 2093.0, 2349.32];

// ======================= the window maps (2D, software canvases, once per page) =======================
const rngOf = K.rngOf;
const L = new G.Layers({ x0: WX0, y0: WYA, x1: WX1, y1: WYB, S: TEX_S, name: 'window' });
const openingPts = (() => {
  const P = [[WX0, WYB], [WX0, WYS]];
  const a0 = Math.atan2(WYS - ARCH.yc, WX0), a1 = Math.atan2(WYS - ARCH.yc, WX1);
  for (let k = 1; k < 64; k++) { const a = a0 + (a1 - a0 + (a1 < a0 ? Math.PI * 2 : 0)) * k / 64; P.push([Math.cos(a) * ARCH.r, ARCH.yc + Math.sin(a) * ARCH.r]); }
  P.push([WX1, WYS], [WX1, WYB]);
  return P;
})();
const fieldPts = (() => {
  const P = [[FX0, FYB]], r = ARCH.r - BORDER;
  const ys = ARCH.yc - Math.sqrt(r * r - FX0 * FX0);
  P.push([FX0, ys]);
  const a0 = Math.atan2(ys - ARCH.yc, FX0), a1 = Math.atan2(ys - ARCH.yc, FX1);
  for (let k = 1; k < 64; k++) { const a = a0 + (a1 - a0) * k / 64; P.push([Math.cos(a) * r, ARCH.yc + Math.sin(a) * r]); }
  P.push([FX1, ys], [FX1, FYB]);
  return P;
})();
const fieldPath = G.polyPath(fieldPts), openingPath = G.polyPath(openingPts);
const figures = [];                               // contours of every figure on the mosaic (for solder T-joints)

// --- 1. background mosaic: irregular pieces of blue (Voronoi of a jittered grid) ---
{
  const rng = rngOf('mosaic'), seeds = [], SP = 86;
  for (let y = WYA - SP; y < WYB + SP; y += SP * 0.88) for (let x = WX0 - SP; x < WX1 + SP; x += SP) {
    const r1 = rng(), r2 = rng();
    seeds.push([x + (r1 - 0.5) * SP * 0.8 + (Math.round(y / SP) % 2) * SP * 0.5, y + (r2 - 0.5) * SP * 0.7]);
  }
  const cells = G.voronoi(seeds, [WX0 - 120, WYA - 120, WX1 + 120, WYB + 120], SP * 2.6);
  const BLUES = ['#1D3C9C', '#24479F', '#1A3486', '#2C52B5', '#17307C', '#2348A8'];
  const cut = new Path2D();
  L.mosaic = cells;
  for (const c of cells) {
    if (c.poly.length < 3) continue;
    const r = rng(), r2 = rng();
    const hex = r < 0.07 ? '#3A2D8F' : r < 0.12 ? '#1B5E8C' : BLUES[Math.floor(r2 * BLUES.length)];
    L.piece(G.polyPath(c.poly), G.jitter(hex, rng(), 0.07), { rnd: rng(), type: r2 < 0.3 ? G.TYPE.seedy : G.TYPE.cathedral, clip: fieldPath, bleed: 2 });
    c.poly.forEach((p, i) => { const q = c.poly[(i + 1) % c.poly.length]; cut.moveTo(p[0], p[1]); cut.lineTo(q[0], q[1]); });
  }
  L.came(cut, 6, { clip: fieldPath });
}

TM.push(['mosaic', performance.now()]);
// --- 2. the border: an inner fillet of pale glass + ruby and gold jewels; lights up at the turn from the cursor outward ---
const CURSOR_PT = [CODE_X0 + CODE.length * CODE_ADV, BAND.yc];
{
  const rng = rngOf('border');
  // the band as two offset outlines sampled at the same parameters
  const outerAt = [], innerAt = [], filAt = [];
  const along = (inset) => {
    const P = [];
    const r = ARCH.r - inset, ys = ARCH.yc - Math.sqrt(r * r - (WX0 + inset) ** 2);
    const yb = WYB - inset;
    const seg = (a, b, n) => { for (let k = 0; k < n; k++) P.push([a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n]); };
    seg([WX0 + inset, yb], [WX0 + inset, ys], 18);
    const a0 = Math.atan2(ys - ARCH.yc, WX0 + inset), a1 = Math.atan2(ys - ARCH.yc, WX1 - inset);
    for (let k = 0; k < 26; k++) { const a = a0 + (a1 - a0) * k / 26; P.push([Math.cos(a) * r, ARCH.yc + Math.sin(a) * r]); }
    seg([WX1 - inset, ys], [WX1 - inset, yb], 18);
    seg([WX1 - inset, yb], [WX0 + inset, yb], 22);
    return P;
  };
  const O = along(0), M = along(BORDER - 14), I = along(BORDER);
  const n = O.length, BOTTOM_MID = 18 + 26 + 18 + 11;   // index of the bottom centre (left 18, arch 26, right 18, bottom 22 segments)
  const cut = new Path2D();
  for (let k = 0; k < n; k++) {
    const k2 = (k + 1) % n;
    const quad = [O[k], O[k2], M[k2], M[k]], fil = [M[k], M[k2], I[k2], I[k]];
    const dk = Math.min(Math.abs(k - BOTTOM_MID), n - Math.abs(k - BOTTOM_MID)), on = q25(SUN0 + 0.10 + dk * 0.028);
    // alternating: long ruby, short gold jewel (split the quad 70/30)
    const sp = (a, b, f) => [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f];
    const qa = [O[k], sp(O[k], O[k2], 0.68), sp(M[k], M[k2], 0.68), M[k]], qb = [sp(O[k], O[k2], 0.68), O[k2], M[k2], sp(M[k], M[k2], 0.68)];
    L.clearLead(G.polyPath(quad));
    L.piece(G.polyPath(qa), G.jitter(k % 2 ? '#B0142E' : '#9C1A3C', rng(), 0.06), { on, rnd: rng(), type: G.TYPE.streaky, bleed: 2 });
    L.piece(G.polyPath(qb), G.jitter('#E6A91F', rng(), 0.06), { on, rnd: rng(), type: G.TYPE.cathedral, bleed: 2 });
    L.clearLead(G.polyPath(fil));
    L.piece(G.polyPath(fil), G.jitter('#E9E6D2', rng(), 0.03), { on, rnd: rng(), type: G.TYPE.opal, bleed: 2 });
    for (const [a, b] of [[O[k], M[k]], [sp(O[k], O[k2], 0.68), sp(M[k], M[k2], 0.68)]]) { cut.moveTo(...a); cut.lineTo(...b); }
    if (k % 3 === 0) { cut.moveTo(...M[k]); cut.lineTo(...I[k]); L.addJunction(...I[k], 6.5); }
    L.addJunction(...M[k], 7); L.addJunction(...sp(M[k], M[k2], 0.68), 7);
  }
  L.came(cut, 7, { clip: openingPath });
  L.came(G.polyPath(M), 7);
  L.came(G.polyPath(I), 9);
  L.came(G.polyPath(O), 14);
}

// --- 3. glass letters: title (cold, glowing in the dark) ---
const titleRng = rngOf('title');
const TITLE_COLS = ['#9FE6E2', '#B8D3F7', '#E3F1F3', '#8FD1EE', '#C7B8F0'];
const titleCues = [];
let letterIx = 0;
for (const line of TITLE) {
  const size = line.cap / BOOK_CAP;
  const w = BOOK.getAdvanceWidth(line.text, size, { kerning: true });
  const letters = G.glassText(BOOK, line.text, -w / 2, line.base, size, { pieceArea: 4300, minPieces: 2, maxPieces: 5, seedInset: 8 });
  for (const gl of letters) {
    const li = letterIx++;
    const t0 = TITLE0 + li * TITLE_STEP;
    const order = gl.cells.map((c, k) => [k, c.centroid[1] * 0.6 + c.centroid[0] * 0.4]).sort((a, b) => a[1] - b[1]).map(a => a[0]);
    const onOf = k => q25(t0 + order.indexOf(k) / 12);
    G.drawGlassLetter(L, gl, { rng: titleRng, glow: true, type: G.TYPE.cathedral, onOf, outlineW: 10, cutW: 7,
      pick: (k, r) => G.jitter(TITLE_COLS[(li * 2 + k) % TITLE_COLS.length], r, 0.06) });
    figures.push(gl.contours);
    gl.cells.forEach((c, k) => titleCues.push({ t: onOf(k), li, first: order.indexOf(k) === 0 }));
  }
}

TM.push(['border+title', performance.now()]);
// --- 4. the code banderole: three pieces (syntax colours) under dark grisaille paint, letters scratched out later ---
const bandPts = (() => {
  const P = [], Q = [], n = 40;
  for (let k = 0; k <= n; k++) { const x = BAND.x0 + (BAND.x1 - BAND.x0) * k / n, wv = Math.sin(k / n * Math.PI * 2) * 5; P.push([x, BAND.yc - BAND.h / 2 + wv]); Q.push([x, BAND.yc + BAND.h / 2 + wv]); }
  return P.concat(Q.reverse());
})();
const bandPath = G.polyPath(bandPts);
{
  const rng = rngOf('band');
  // tails: the ribbon folds back at both ends (darker «back side» glass) + a small curl
  const y0 = BAND.yc - BAND.h / 2, y1 = BAND.yc + BAND.h / 2;
  const tailL = [[BAND.x0, y0 + 10], [BAND.x0 - 58, y0 + 34], [BAND.x0 - 30, BAND.yc + 4], [BAND.x0 - 62, y1 + 20], [BAND.x0, y1 - 6]];
  const tailR = [[BAND.x1, y0 + 4], [BAND.x1 + 60, y0 - 18], [BAND.x1 + 34, BAND.yc - 6], [BAND.x1 + 64, y1 - 2], [BAND.x1, y1 - 12]];
  const pieces = [];
  pieces.push({ path: G.polyPath(tailL), hex: '#B98A2A', x: BAND.x0 - 40, poly: tailL });
  const xs = [BAND.x0 - 2, CODE_X0 + 4 * CODE_ADV + 2, CODE_X0 + 9 * CODE_ADV + 3, BAND.x1 + 2];
  const hexes = ['#F5D682', '#8FE3E8', '#F2F2EA'];
  for (let k = 0; k < 3; k++) {
    const clip = G.polyPath([[xs[k], y0 - 30], [xs[k + 1], y0 - 30], [xs[k + 1], y1 + 30], [xs[k], y1 + 30]]);
    pieces.push({ path: bandPath, clip, hex: hexes[k], x: (xs[k] + xs[k + 1]) / 2 });
  }
  pieces.push({ path: G.polyPath(tailR), hex: '#2E9DA6', x: BAND.x1 + 40, poly: tailR });
  pieces.forEach((p, k) => {
    const on = q25(BAND0 + k * BAND_STEP);
    L.clearLead(p.path, { clip: p.clip });
    L.piece(p.path, G.jitter(p.hex, rng(), 0.04), { on, rnd: rng(), type: k === 0 || k === 4 ? G.TYPE.streaky : G.TYPE.seedy, clip: p.clip, bleed: 2, glow: true });
    p.on = on;
  });
  L.bandPieces = pieces;
  const cut = new Path2D();
  for (const x of xs.slice(1, 3)) { cut.moveTo(x, y0 - 20); cut.lineTo(x, y1 + 20); }
  L.came(cut, 7, { clip: bandPath });
  for (const p of [pieces[0], pieces[4]]) L.came(p.path, 9);
  L.came(bandPath, 10);
  for (const x of xs.slice(1, 3)) { L.addJunction(x, y0 + 5 * Math.sin((x - BAND.x0) / (BAND.x1 - BAND.x0) * Math.PI * 2), 8); L.addJunction(x, y1 + 5 * Math.sin((x - BAND.x0) / (BAND.x1 - BAND.x0) * Math.PI * 2), 8); }
  figures.push([bandPts], [tailL], [tailR]);
  // paint: the body under grisaille (opacity 0.93), letters as holes of the CODE group
  L.paint(bandPath, 0.975, G.GROUP.CODE);
  const pc = L.cx.paint;
  pc.save(); pc.font = `${CODE_SIZE}px 'CodeB'`; pc.fillStyle = `rgb(0,${G.GROUP.CODE},0)`; pc.textBaseline = 'alphabetic';
  [...CODE].forEach((ch, i) => pc.fillText(ch, CODE_X0 + i * CODE_ADV, CODE_BASE));
  pc.restore();
}

// --- 5. «Витраж»: warm glass letters, dark until they light up one by one after the turn ---
const vitCues = [];
{
  const rng = rngOf('vit');
  let size = VIT.capMax / BOOK_CAP;
  const w0 = BOOK.getAdvanceWidth(VIT.text, size, { kerning: true });
  if (w0 > VIT.wMax) size *= VIT.wMax / w0;
  VIT.size = size; VIT.cap = size * BOOK_CAP;
  const letters = G.glassText(BOOK, VIT.text, VIT.x0, VIT.base, size, { pieceArea: 4600, minPieces: 2, maxPieces: 5, seedInset: 8 });
  const WARM = ['#C8102E', '#F0AE1C', '#E2641A', '#B5122B', '#F2C230', '#E8862A'];
  letters.forEach((gl, li) => {
    const t0 = VIT0 + li * VIT_STEP;
    const order = gl.cells.map((c, k) => [k, -c.centroid[1]]).sort((a, b) => a[1] - b[1]).map(a => a[0]);
    const onOf = k => q25(t0 + order.indexOf(k) / 12);
    G.drawGlassLetter(L, gl, { rng, type: G.TYPE.cathedral, onOf, outlineW: 10, cutW: 7, pick: (k, r) => G.jitter(WARM[(li + k * 2) % WARM.length], r, 0.05) });
    figures.push(gl.contours);
    gl.cells.forEach((c, k) => vitCues.push({ t: onOf(k), li, first: order.indexOf(k) === 0 }));
  });
}

// --- 6. inscription band: pale amber under paint, «code-cartoon · ExampleProduct» scratched open by a wipe ---
const BRAND_W = (() => { const c = G.makeCanvas(4, 4)[1]; c.font = `${BRAND.size}px 'SansM'`; return c.measureText(BRAND.text).width; })();
const BRAND_X0 = -BRAND_W / 2, BRAND_BASE = Math.round((BRAND.y0 + BRAND.y1) / 2 + BRAND.size * MAN_CAP / 2);
{
  const rng = rngOf('brand');
  const band = [[FX0, BRAND.y0], [FX1, BRAND.y0], [FX1, BRAND.y1], [FX0, BRAND.y1]];
  const bp = G.polyPath(band);
  // cut between words: at the two gaps around «·»
  const c = G.makeCanvas(4, 4)[1]; c.font = `${BRAND.size}px 'SansM'`;
  const xa = BRAND_X0 + c.measureText('code-cartoon ').width - c.measureText(' ').width * 0.5;
  const xb = BRAND_X0 + c.measureText('code-cartoon · ').width - c.measureText(' ').width * 0.5;
  const xs = [FX0, xa, xb, FX1];
  L.clearLead(bp);
  for (let k = 0; k < 3; k++) {
    const pp = G.polyPath([[xs[k], BRAND.y0], [xs[k + 1], BRAND.y0], [xs[k + 1], BRAND.y1], [xs[k], BRAND.y1]]);
    L.piece(pp, G.jitter(k === 1 ? '#F0B23A' : '#F4D27E', rng(), 0.04), { rnd: rng(), type: G.TYPE.streaky, bleed: 2 });
  }
  const cut = new Path2D(); for (const x of [xa, xb]) { cut.moveTo(x, BRAND.y0); cut.lineTo(x, BRAND.y1); L.addJunction(x, BRAND.y0, 8); L.addJunction(x, BRAND.y1, 8); }
  L.came(cut, 7);
  L.came(bp, 10);
  figures.push([band]);
  L.paint(bp, 0.975, G.GROUP.BRAND);
  const pc = L.cx.paint;
  pc.save(); pc.font = `${BRAND.size}px 'SansM'`; pc.fillStyle = `rgb(0,${G.GROUP.BRAND},0)`; pc.fillText(BRAND.text, BRAND_X0, BRAND_BASE); pc.restore();
}

TM.push(['band+vit+brand', performance.now()]);
// --- 7. solder: mosaic vertices outside figures, mosaic edges meeting figure outlines (T-joints), the hero body outline ---
{
  const heroOutline = (() => {
    const D = 'M 150 200 Q 130 175 145 145 Q 158 122 188 110 Q 215 100 245 105 Q 275 100 305 108 Q 332 117 350 138 Q 365 158 360 188 Q 372 215 365 240 Q 372 280 360 320 Q 345 360 320 385 Q 290 405 256 405 Q 222 405 195 388 Q 168 368 155 335 Q 142 305 148 270 Q 138 240 150 200 Z';
    return G.flatten(G.svgCmds(D), 4)[0].map(([x, y]) => [HERO.x + HERO.s * (x - 256), HERO.y + HERO.s * (y - 430)]);
  })();
  const figs = figures.concat([[heroOutline]]);
  const figBB = figs.map(cs => G.bboxOf(cs.flat()));
  const inFig = (x, y) => figs.some((cs, i) => { const b = figBB[i]; return x > b[0] - 2 && x < b[2] + 2 && y > b[1] - 2 && y < b[3] + 2 && G.inside(cs, x, y); });
  const inField = (x, y) => G.inside([fieldPts], x, y) && G.distToContours([fieldPts], x, y) > 5;
  for (const c of L.mosaic) {
    for (let i = 0; i < c.poly.length; i++) {
      const a = c.poly[i], b = c.poly[(i + 1) % c.poly.length];
      if (inField(a[0], a[1]) && !inFig(a[0], a[1])) L.addJunction(a[0], a[1], 6.2);
      figs.forEach((cs, fi) => {
        const bb = figBB[fi];
        if (Math.max(a[0], b[0]) < bb[0] || Math.min(a[0], b[0]) > bb[2] || Math.max(a[1], b[1]) < bb[1] || Math.min(a[1], b[1]) > bb[3]) return;
        for (const P of cs) for (let k = 0; k < P.length; k++) { const X = G.segX(a, b, P[k], P[(k + 1) % P.length]); if (X && inField(X[0], X[1])) L.addJunction(X[0], X[1], 7.5); }
      });
      // where mosaic edges reach the field outline (the border fillet)
      for (let k = 0; k < fieldPts.length; k++) { const X = G.segX(a, b, fieldPts[k], fieldPts[(k + 1) % fieldPts.length]); if (X) L.addJunction(X[0], X[1], 7.5); }
    }
  }
  L.joints = L.drawJunctions(7);
}

TM.push(['solder', performance.now()]);
// ======================= hero insert (one Layers per pose, built on demand, cached by key) =======================
const heroCache = new Map();
function heroLayers(key, pose, blink) {
  if (heroCache.has(key)) return heroCache.get(key);
  const [x0, y0, x1, y1] = HERO.rect;
  const H = new G.Layers({ x0, y0, x1, y1, S: TEX_S, transparent: true, name: 'hero-' + key });
  const info = drawHero(H, { x: HERO.x, y: HERO.y, s: HERO.s, armR: pose.armR, spatAng: pose.spatAng, blink, on: q25(HERO_ON), onSpan: HERO_SPAN, rng: rngOf('hero-glass') });
  const tex = mkTextures(H);
  const v = { H, tex, info };
  heroCache.set(key, v);
  return v;
}

// ======================= WebGL: renderer, passes =======================
const cv = document.getElementById('cv');
const renderer = new THREE.WebGLRenderer({ canvas: cv, antialias: false, preserveDrawingBuffer: true, powerPreference: 'high-performance' });
renderer.setPixelRatio(1); renderer.setSize(CW, CH, false);
renderer.toneMapping = THREE.NeutralToneMapping; renderer.toneMappingExposure = 1.0;
renderer.outputColorSpace = THREE.SRGBColorSpace;
const MAXANISO = renderer.capabilities.getMaxAnisotropy();

function canvasTex(c, mip) {
  const t = new THREE.CanvasTexture(c);
  t.flipY = false; t.colorSpace = THREE.NoColorSpace;
  t.generateMipmaps = !!mip; t.minFilter = mip ? THREE.LinearMipmapLinearFilter : THREE.LinearFilter; t.magFilter = THREE.LinearFilter;
  t.anisotropy = mip ? Math.min(8, MAXANISO) : 1; t.wrapS = t.wrapT = THREE.ClampToEdgeWrapping;
  t.premultiplyAlpha = false; t.needsUpdate = true;
  return t;
}
function mkTextures(Ls) { return { pane: canvasTex(Ls.cv.pane, true), info: canvasTex(Ls.cv.info, false), lead: canvasTex(Ls.cv.lead, true), paint: canvasTex(Ls.cv.paint, true) }; }
const WTEX = mkTextures(L);

// window transmission (linear, window uv space) -> light shafts + floor patches
const rtTrans = new THREE.WebGLRenderTarget(1024, 1024, { type: THREE.HalfFloatType, generateMipmaps: true, minFilter: THREE.LinearMipmapLinearFilter, magFilter: THREE.LinearFilter, depthBuffer: false });
const SW = CW / 2, SH = CH / 2;
const rtScat = new THREE.WebGLRenderTarget(SW, SH, { type: THREE.HalfFloatType, depthBuffer: false, minFilter: THREE.LinearFilter, magFilter: THREE.LinearFilter });
const rtScat2 = new THREE.WebGLRenderTarget(SW, SH, { type: THREE.HalfFloatType, depthBuffer: false, minFilter: THREE.LinearFilter, magFilter: THREE.LinearFilter });
const quadCam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
const quadGeo = new THREE.PlaneGeometry(2, 2);

const GLSL_COMMON = /* glsl */`
float h12(vec2 p){ vec3 p3 = fract(vec3(p.xyx) * .1031); p3 += dot(p3, p3.yzx + 33.33); return fract((p3.x + p3.y) * p3.z); }
vec2 h22(vec2 p){ vec3 p3 = fract(vec3(p.xyx) * vec3(.1031, .1030, .0973)); p3 += dot(p3, p3.yzx + 33.33); return fract((p3.xx + p3.yz) * p3.zy); }
float vnoise(vec2 p){ vec2 i = floor(p), f = fract(p); vec2 u = f * f * (3. - 2. * f);
  return mix(mix(h12(i), h12(i + vec2(1, 0)), u.x), mix(h12(i + vec2(0, 1)), h12(i + vec2(1, 1)), u.x), u.y); }
float fbm(vec2 p){ float s = 0., a = .5; for (int i = 0; i < 4; i++){ s += a * vnoise(p); p = p * 2.03 + vec2(17.1, 9.3); a *= .5; } return s; }
vec3 srgb2lin(vec3 c){ return mix(c / 12.92, pow((c + .055) / 1.055, vec3(2.4)), step(.04045, c)); }
uniform vec4 uWin;            // window rect (world): x0, y0 (apex), x1, y1 (sill)
uniform vec4 uHero;           // hero insert rect (world)
uniform vec4 uArch;           // yc, r, fieldX0, fieldX1
uniform sampler2D tPane, tInfo, tLead, tPaint, tHPane, tHInfo, tHLead, tHPaint;
uniform float uT;             // time on twos
uniform vec4 uCode;           // x0, advance, typed count, cursor on
uniform vec4 uCodeBox;        // cursor box y0, y1, flash (enter), unused
uniform float uBrandX;        // brand wipe threshold (world x)
bool inOpening(vec2 xy){ return xy.x > uWin.x && xy.x < uWin.z && xy.y < uWin.w && xy.y > uArch.x - sqrt(max(0., uArch.y * uArch.y - xy.x * xy.x)); }
struct Win { vec3 col; vec4 info; vec4 lead; float paint; float grp; float hero; vec2 uv; };
Win sampleWin(vec2 xy){
  Win w; vec2 uv = (xy - uWin.xy) / (uWin.zw - uWin.xy); w.uv = uv;
  w.col = texture(tPane, uv).rgb; w.info = texture(tInfo, uv); w.lead = texture(tLead, uv);
  vec4 pt = texture(tPaint, uv); w.paint = pt.r; w.grp = floor(pt.g * 255. + .5); w.hero = 0.;
  vec2 hu = (xy - uHero.xy) / (uHero.zw - uHero.xy);
  if (hu.x > 0. && hu.y > 0. && hu.x < 1. && hu.y < 1.){
    vec4 hp = texture(tHPane, hu), hl = texture(tHLead, hu);
    float m = hp.a, hc = hl.r * hl.a;
    if (m > 0.002 || hc > 0.002){
      w.hero = m;
      w.col = mix(w.col, hp.rgb, m);
      if (m > 0.5) w.info = texture(tHInfo, hu);
      w.lead.r = max(w.lead.r * (1. - m), hc);
      w.lead.g = hc > 0.002 ? hl.g : w.lead.g * (1. - m);
      w.lead.b = max(w.lead.b * (1. - m), hl.b * hl.a);
      vec4 hpp = texture(tHPaint, hu);
      w.paint = mix(w.paint, hpp.r * hpp.a, m); if (m > 0.5) w.grp = 0.;
    }
  }
  return w;
}
// on factor (dark 0.05 -> lit 1) and the flash of a piece that just lit up (exactly 0 after 0.33 s)
vec2 onFlash(vec4 info){
  float code = floor(info.r * 255. + .5);
  if (code < .5) return vec2(1., 0.);
  float ton = (code - 1.) / 25., lit = step(ton - 1e-4, uT), dt = uT - ton;
  return vec2(mix(0.02, 1., lit), lit * pow(max(0., 1. - dt / 0.33), 3.));
}
// grisaille paint with the timeline's reveal: code letters typed so far, the cursor, the brand wipe
float paintAt(Win w, vec2 xy){
  float pa = w.paint;
  if (abs(w.grp - 100.) < 20.){
    float k = floor((xy.x - uCode.x) / uCode.y);
    if (k >= uCode.z) pa = max(pa, 0.975);
    float cx0 = uCode.x + uCode.z * uCode.y + 0.10 * uCode.y, cx1 = cx0 + 0.52 * uCode.y;
    if (uCode.w > .5 && xy.x > cx0 && xy.x < cx1 && xy.y > uCodeBox.x && xy.y < uCodeBox.y) pa = 0.;
  } else if (abs(w.grp - 200.) < 20.){
    if (xy.x > uBrandX) pa = max(pa, 0.975);
  }
  return pa;
}
// glass body: colour raised to a varying density (streaks, mottling), seeds; type 0 cathedral, 1 opal, 2 seedy, 3 streaky
vec3 glassT(Win w, vec2 xy, out float bubble){
  vec3 C = srgb2lin(w.col);
  float r = w.info.g, tB = floor(w.info.b * 255. + .5), tp = floor(tB / 64.);
  float ang = r * 6.2832; vec2 dr = vec2(cos(ang), sin(ang));
  vec2 pr = vec2(dot(xy, dr), dot(xy, vec2(-dr.y, dr.x)));
  float streak = fbm(vec2(pr.x * 0.011, pr.y * 0.13) + r * 37.);
  float mott = fbm(xy * 0.017 + r * 11.);
  float dens = 1.0 + (streak - .5) * (tp > 2.5 ? 1.0 : 0.55) + (mott - .5) * 0.40 + (r - .5) * 0.22;
  if (tp > .5 && tp < 1.5) dens = 0.88 + (mott - .5) * 0.22;
  vec3 T = pow(max(C, vec3(1e-4)), vec3(max(0.35, dens)));
  if (tp > .5 && tp < 1.5) T = mix(T, vec3(dot(T, vec3(.299, .587, .114))), 0.12) * 0.55;   // opal: milky, transmits about half
  // seeds: small bubbles — bright lens core, dark rim
  float seed = tp > 1.5 && tp < 2.5 ? 0.42 : tp > 2.5 ? 0.08 : tp > .5 ? 0.0 : 0.14;
  bubble = 1.;
  vec2 cell = floor(xy / 15.);
  for (int j = -1; j <= 1; j++) for (int i = -1; i <= 1; i++){
    vec2 c = cell + vec2(i, j);
    if (h12(c + 3.1) > seed) continue;
    vec2 p = (c + h22(c)) * 15.;
    float rad = mix(0.8, 2.9, h12(c + 7.7)), d = length(xy - p);
    bubble *= 1. + 0.9 * pow(max(0., 1. - d / rad), 2.) - 0.45 * smoothstep(rad + 0.6, rad, d) * smoothstep(rad - 1.0, rad, d);
  }
  return T;
}
`;

const VS_QUAD = /* glsl */`out vec2 vUv; void main(){ vUv = uv; gl_Position = vec4(position.xy, 0., 1.); }`;

// --- pass 1: transmission of the window (what the sun pushes through it), in window uv space ---
const transMat = new THREE.ShaderMaterial({
  glslVersion: THREE.GLSL3, depthTest: false, depthWrite: false,
  uniforms: {},
  vertexShader: VS_QUAD,
  fragmentShader: /* glsl */`precision highp float; in vec2 vUv; out vec4 o;
${GLSL_COMMON}
void main(){
  vec2 wuv = vec2(vUv.x, 1. - vUv.y);
  vec2 xy = uWin.xy + wuv * (uWin.zw - uWin.xy);
  if (!inOpening(xy)) { o = vec4(0.); return; }
  Win w = sampleWin(xy);
  float bub; vec3 T = glassT(w, xy, bub);
  vec2 of = onFlash(w.info);
  float pa = paintAt(w, xy);
  o = vec4(T * of.x * (1. - pa) * (1. - w.lead.r), 1.);
}`,
});

// --- pass 2: light shafts (half resolution), screen space: from every pixel march TOWARD the sun's vanishing point; the
// window's transmitted light met on the way is what the dusty air in front of the window carries to this pixel (streaks
// start at the bright panes and run away from the sun: down and to the right). Angular stripes around the vanishing point
// (crepuscular streaks) rotate with the sun — the rays sweep. A 3D raymarch of the same light gave only a flat veil from
// this frontal view (round 0): the window is one huge beam that the camera looks straight through.
const scatMat = new THREE.ShaderMaterial({
  glslVersion: THREE.GLSL3, depthTest: false, depthWrite: false,
  uniforms: { tTrans: { value: rtTrans.texture }, uRes: { value: new THREE.Vector2(CW, CH) }, uCam: { value: new THREE.Vector3() },
    uSunPx: { value: new THREE.Vector2() }, uSunK: { value: 0 }, uWinR: { value: new THREE.Vector4(WX0, WYA, WX1, WYB) },
    uArchR: { value: new THREE.Vector2(ARCH.yc, ARCH.r) }, uLen: { value: 900 }, uDecay: { value: 0.976 }, uGain: { value: 1 }, uSunC: { value: new THREE.Color() },
    uFocal: { value: FOCAL }, uSunDir: { value: new THREE.Vector3() }, uYF: { value: YF } },
  vertexShader: VS_QUAD,
  fragmentShader: /* glsl */`precision highp float; in vec2 vUv; out vec4 o;
uniform sampler2D tTrans; uniform vec2 uRes; uniform vec3 uCam; uniform vec2 uSunPx; uniform float uSunK, uLen, uDecay, uGain; uniform vec3 uSunC;
uniform vec4 uWinR; uniform vec2 uArchR;
float h1(float p){ return fract(sin(p * 127.1) * 43758.5453); }
float vn1(float x){ float i = floor(x), f = fract(x); f = f * f * (3. - 2. * f); return mix(h1(i), h1(i + 1.), f); }
bool inOp(vec2 xy){ return xy.x > uWinR.x && xy.x < uWinR.z && xy.y < uWinR.w && xy.y > uArchR.x - sqrt(max(0., uArchR.y * uArchR.y - xy.x * xy.x)); }
void main(){
  if (uSunK < 1e-4) { o = vec4(0.); return; }
  vec2 px = vec2(vUv.x * uRes.x, (1. - vUv.y) * uRes.y);
  vec2 d = normalize(uSunPx - px);
  float jit = fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(0.06711056, 0.00583715))));
  const int N = 64;
  float stepL = uLen / float(N);
  vec3 acc = vec3(0.); float wsum = 0., w = 1.;
  for (int i = 0; i < N; i++){
    vec2 q = px + d * (float(i) + jit) * stepL;
    vec2 xy = uCam.xy + (q - uRes * .5) / uCam.z;
    if (inOp(xy)) { vec2 wuv = (xy - uWinR.xy) / (uWinR.zw - uWinR.xy); acc += textureLod(tTrans, vec2(wuv.x, 1. - wuv.y), 0.8).rgb * w; }
    wsum += w; w *= uDecay;
  }
  float ang = atan(px.y - uSunPx.y, px.x - uSunPx.x);
  float stripe = 0.42 + 0.58 * smoothstep(0.30, 0.78, vn1(ang * 140.)) * (0.6 + 0.4 * vn1(ang * 37. + 5.));
  vec2 xy0 = uCam.xy + (px - uRes * .5) / uCam.z;
  float inWin = inOp(xy0) ? 1. : 0.;
  o = vec4(acc / wsum * uGain * stripe * uSunK * uSunC * mix(1.0, 0.4, inWin), 1.);
}`,
});
const blurMat = new THREE.ShaderMaterial({
  glslVersion: THREE.GLSL3, depthTest: false, depthWrite: false,
  uniforms: { tSrc: { value: null }, uDir: { value: new THREE.Vector2(1, 0) } },
  vertexShader: VS_QUAD,
  fragmentShader: /* glsl */`precision highp float; in vec2 vUv; out vec4 o; uniform sampler2D tSrc; uniform vec2 uDir;
void main(){ vec2 px = uDir / vec2(textureSize(tSrc, 0)); vec3 s = texture(tSrc, vUv).rgb * 0.2270;
  s += (texture(tSrc, vUv + px * 1.3846).rgb + texture(tSrc, vUv - px * 1.3846).rgb) * 0.3162;
  s += (texture(tSrc, vUv + px * 3.2308).rgb + texture(tSrc, vUv - px * 3.2308).rgb) * 0.0703;
  o = vec4(s, 1.); }`,
});

// --- pass 3: the frame: stone wall, window glass and cames, floor with light patches + shafts ---
const mainMat = new THREE.ShaderMaterial({
  glslVersion: THREE.GLSL3, depthTest: false, depthWrite: false,
  uniforms: {
    tTrans: { value: rtTrans.texture }, tScat: { value: rtScat.texture }, uRes: { value: new THREE.Vector2(CW, CH) }, uCam: { value: new THREE.Vector3() },
    uFocal: { value: FOCAL }, uSunDir: { value: new THREE.Vector3() }, uSunK: { value: 0 }, uPre: { value: 1 }, uYF: { value: YF },
    uSkyPre: { value: new THREE.Color() }, uSkyPost: { value: new THREE.Color() }, uSunCol: { value: new THREE.Color() }, uAmb: { value: new THREE.Color() },
    uGlowPre: { value: new THREE.Color() }, uWinGlow: { value: new THREE.Color() }, uSpark: { value: new THREE.Vector2() },
  },
  vertexShader: VS_QUAD,
  fragmentShader: /* glsl */`precision highp float; in vec2 vUv; out vec4 o;
${GLSL_COMMON}
uniform sampler2D tTrans, tScat; uniform vec2 uRes; uniform vec3 uCam; uniform float uFocal; uniform vec3 uSunDir;
uniform float uSunK, uPre, uYF; uniform vec3 uSkyPre, uSkyPost, uSunCol, uAmb, uGlowPre, uWinGlow; uniform vec2 uSpark;
// ashlar stone: courses of blocks, mortar joints, per-block tone, fine grain
vec3 ashlar(vec2 p){
  float row = floor(p.y / 104.), off = h12(vec2(row, 3.)) * 220.;
  float x = p.x + off, bw = 170. + 90. * h12(vec2(row, floor(x / 230.)));
  float col = floor(x / 230.);
  vec2 lp = vec2(mod(x, 230.), mod(p.y, 104.));
  float joint = min(min(lp.x, 230. - lp.x), min(lp.y, 104. - lp.y));
  float tone = 0.75 + 0.5 * h12(vec2(row, col) + 1.7);
  float grain = 0.82 + 0.36 * fbm(p * 0.045 + vec2(row, col)) + 0.12 * (vnoise(p * 0.6) - .5);
  vec3 alb = vec3(0.30, 0.28, 0.25) * tone * grain;
  float bevel = smoothstep(2.5, 12., joint);
  alb *= mix(0.42, 1., bevel);
  alb *= mix(0.55, 1., smoothstep(1., 3.5, joint));
  return alb;
}
vec3 flags(vec2 p){                         // floor flagstones (x, z)
  vec2 q = p / vec2(300., 260.); float row = floor(q.y); q.x += h12(vec2(row, 9.)) * 0.7;
  vec2 c = floor(q), f = fract(q) * vec2(300., 260.);
  float joint = min(min(f.x, 300. - f.x), min(f.y, 260. - f.y));
  float tone = 0.7 + 0.55 * h12(c + 4.2);
  float grain = 0.8 + 0.4 * fbm(p * 0.03 + c * 7.);
  return vec3(0.27, 0.25, 0.23) * tone * grain * mix(0.35, 1., smoothstep(1.5, 7., joint));
}
void main(){
  vec2 px = vec2(vUv.x * uRes.x, (1. - vUv.y) * uRes.y);
  float f = uFocal * uCam.z;
  vec3 dir = normalize(vec3((px.x - uRes.x * .5) / f, (px.y - uRes.y * .5) / f, 1.));
  vec3 C = vec3(uCam.xy, -uFocal);
  float sW = uFocal / dir.z, sF = dir.y > 0. ? (uYF - C.y) / dir.y : 1e9;
  vec3 col;
  vec3 room = uAmb;                                         // light in the room (dim cold before, warm bounce after)
  if (sF < sW){
    // ---------------- floor ----------------
    vec3 P = C + sF * dir;
    vec3 alb = flags(vec2(P.x, P.z));
    float t = -P.z / uSunDir.z; vec2 Q = P.xy + t * uSunDir.xy;
    vec3 spot = vec3(0.);
    if (inOpening(Q)){
      vec2 wuv = (Q - uWin.xy) / (uWin.zw - uWin.xy);
      float lod = clamp(3.2 + t * 0.003, 3.2, 6.5);
      spot = textureLod(tTrans, vec2(wuv.x, 1. - wuv.y), lod).rgb * uSunCol * uSunK * max(0., -uSunDir.y) * 1.9;
    }
    float near = exp(-max(0., -P.z) / 520.);              // the glow of the window falls on the floor near the wall
    col = alb * (room * 0.9 + spot + uWinGlow * 0.35 * near);
  } else {
    vec3 P = C + sW * dir; vec2 xy = P.xy;
    if (inOpening(xy)){
      // ---------------- window ----------------
      Win w = sampleWin(xy);
      float bub; vec3 T = glassT(w, xy, bub);
      vec2 of = onFlash(w.info);
      float pa = paintAt(w, xy);
      float tB = floor(w.info.b * 255. + .5), tp = floor(tB / 64.), glow = step(32., mod(tB, 64.));
      float sky = 1. + 0.45 * smoothstep(0.7, 0., w.uv.y);
      // sun through hammered glass: bright mottles that slide as the sun moves (the shimmer of the sweep)
      float spark = smoothstep(0.62, 0.92, fbm(xy * 0.055 + uSpark * 1.0)) * (tp > .5 && tp < 1.5 ? 0.35 : 1.);
      float cloud = fbm((xy + vec2(-74. * uT, -14. * uT)) * 0.0013 + vec2(3.7, 1.9));
      vec3 Ein = uSkyPre * sky * (0.62 + 0.75 * cloud) * uPre + uSkyPost * (1. - uPre) + uSunCol * uSunK * (0.62 + 1.25 * spark) + glow * uGlowPre * uPre;
      bub = mix(bub, 1., pa);                                                       // seeds do not shine through paint
      vec3 rad = T * Ein * of.x * bub + (T * 1.3 + 0.06) * of.y * mix(1.4, 1.8, 1. - uPre);
      if (abs(w.grp - 100.) < 20. && pa < 0.5) rad *= 1. + uCodeBox.z * 2.0;                // the code flashes on Enter
      rad = rad * (1. - pa) + pa * vec3(0.016, 0.011, 0.008) * room * 2.0;
      // came: rounded profile lit by the room, shinier solder joints
      vec2 tx = 1.0 / vec2(textureSize(tLead, 0));
      float hx = texture(tLead, w.uv + vec2(tx.x * 1.5, 0.)).g - texture(tLead, w.uv - vec2(tx.x * 1.5, 0.)).g;
      float hy = texture(tLead, w.uv + vec2(0., tx.y * 1.5)).g - texture(tLead, w.uv - vec2(0., tx.y * 1.5)).g;
      vec3 n = normalize(vec3(-hx * 2.2, -hy * 2.2, -1.));
      vec3 Li = normalize(vec3(-0.45, -0.6, -0.66));
      float dif = max(0., dot(n, Li)), spec = pow(max(0., dot(reflect(-Li, n), vec3(0., 0., -1.))), 26.);
      float sol = w.lead.b;
      vec3 roomL = room + uWinGlow * 0.55;
      vec3 leadC = roomL * (0.035 + 0.05 * sol) * (0.35 + 0.65 * dif) + roomL * spec * (0.20 + 0.40 * sol);
      leadC += w.lead.g * 0.006 * uWinGlow;                 // a hint of the bright glass on the came's crown
      col = mix(rad, leadC, clamp(w.lead.r * 1.05, 0., 1.));
    } else {
      // ---------------- stone wall, splayed reveal around the opening ----------------
      vec3 alb = ashlar(xy);
      float ay = uArch.x - sqrt(max(0., uArch.y * uArch.y - xy.x * xy.x));
      float dOut = max(max(uWin.x - xy.x, xy.x - uWin.z), max(xy.y - uWin.w, ay - xy.y));
      float reveal = 1. - smoothstep(0., 70., dOut);
      float spill = exp(-max(0., dOut) / 150.);
      col = alb * (room + uWinGlow * (0.22 * spill + 0.55 * reveal));
      col *= mix(1., 0.62, smoothstep(0., 8., dOut) * (1. - smoothstep(8., 30., dOut)) * 0.6);   // shadow line at the glass edge
    }
  }
  col += texture(tScat, vUv).rgb;
  o = vec4(col, 1.);
}`,
});

// --- dust motes in the shafts (points, additive, lit by what the window lets through at their position) ---
const NM = 1500;
const motePos = new Float32Array(NM * 3), moteSeed = new Float32Array(NM * 2);
{
  const r = rngOf('motes');
  for (let i = 0; i < NM; i++) {
    const a = r(), b = r(), c = r(), d = r(), e = r();
    motePos[i * 3] = -900 + a * 2300; motePos[i * 3 + 1] = -560 + b * (YF - 20 + 560); motePos[i * 3 + 2] = -1500 + c * 1440;
    moteSeed[i * 2] = d; moteSeed[i * 2 + 1] = e;
  }
}
const moteGeo = new THREE.BufferGeometry();
moteGeo.setAttribute('position', new THREE.BufferAttribute(motePos, 3));
moteGeo.setAttribute('aSeed', new THREE.BufferAttribute(moteSeed, 2));
const moteMat = new THREE.ShaderMaterial({
  glslVersion: THREE.GLSL3, depthTest: false, depthWrite: false, transparent: true, blending: THREE.AdditiveBlending,
  uniforms: { tTrans: { value: rtTrans.texture }, uRes: { value: new THREE.Vector2(CW, CH) }, uCam: { value: new THREE.Vector3() }, uFocal: { value: FOCAL },
    uSunDir: { value: new THREE.Vector3() }, uSunK: { value: 0 }, uTm: { value: 0 }, uSunPx: { value: new THREE.Vector2() }, uWinR: { value: new THREE.Vector4(WX0, WYA, WX1, WYB) }, uArchR: { value: new THREE.Vector2(ARCH.yc, ARCH.r) } },
  vertexShader: /* glsl */`in vec2 aSeed; out vec3 vCol;
uniform sampler2D tTrans; uniform vec2 uRes; uniform vec3 uCam; uniform float uFocal, uSunK, uTm; uniform vec3 uSunDir; uniform vec4 uWinR; uniform vec2 uArchR; uniform vec2 uSunPx;
float h1(float p){ return fract(sin(p * 127.1) * 43758.5453); }
float vn1(float x){ float i = floor(x), f = fract(x); f = f * f * (3. - 2. * f); return mix(h1(i), h1(i + 1.), f); }
bool inOp(vec2 xy){ return xy.x > uWinR.x && xy.x < uWinR.z && xy.y < uWinR.w && xy.y > uArchR.x - sqrt(max(0., uArchR.y * uArchR.y - xy.x * xy.x)); }
void main(){
  vec3 P = position + vec3(sin(uTm * 0.41 + aSeed.x * 6.283) * 16., sin(uTm * 0.29 + aSeed.y * 6.283) * 11. - uTm * 6., cos(uTm * 0.33 + aSeed.x * 9.1) * 10.);
  float zc = P.z + uFocal;
  vec2 sc = (P.xy - uCam.xy) * (uFocal * uCam.z) / zc;
  gl_Position = vec4(sc.x / (uRes.x * .5), -sc.y / (uRes.y * .5), 0., 1.);
  float t = -P.z / uSunDir.z; vec2 Q = P.xy + t * uSunDir.xy;
  vec3 tr = vec3(0.);
  if (inOp(Q) && P.y < 452.) { vec2 wuv = (Q - uWinR.xy) / (uWinR.zw - uWinR.xy); tr = textureLod(tTrans, vec2(wuv.x, 1. - wuv.y), 2.0).rgb; }
  float tw = 0.55 + 0.45 * sin(aSeed.y * 40.);
  vec2 spx = vec2(sc.x + uRes.x * .5, sc.y + uRes.y * .5);
  float ang = atan(spx.y - uSunPx.y, spx.x - uSunPx.x);
  float stripe = 0.25 + 0.75 * smoothstep(0.30, 0.78, vn1(ang * 140.));
  vCol = tr * uSunK * tw * stripe * 4.6;
  gl_PointSize = mix(2.0, 5.2, aSeed.x * aSeed.x) * uFocal / zc;
}`,
  fragmentShader: /* glsl */`precision highp float; in vec3 vCol; out vec4 o;
void main(){ vec2 d = gl_PointCoord - .5; float a = exp(-dot(d, d) * 14.); o = vec4(vCol * a, 1.); }`,
});

const transScene = new THREE.Scene(); transScene.add(new THREE.Mesh(quadGeo, transMat));
const scatScene = new THREE.Scene(); scatScene.add(new THREE.Mesh(quadGeo, scatMat));
const blurScene = new THREE.Scene(); blurScene.add(new THREE.Mesh(quadGeo, blurMat));
const mainScene = new THREE.Scene();
const mainQuad = new THREE.Mesh(quadGeo, mainMat); mainQuad.frustumCulled = false; mainScene.add(mainQuad);
const motes = new THREE.Points(moteGeo, moteMat); motes.frustumCulled = false; motes.renderOrder = 2;
if (!QS.has('nomotes')) mainScene.add(motes);

// shared uniforms of the window maps (by reference into all three materials)
const WU = {
  uWin: { value: new THREE.Vector4(WX0, WYA, WX1, WYB) }, uHero: { value: new THREE.Vector4(HERO.rect[0], HERO.rect[1], HERO.rect[2], HERO.rect[3]) },
  uArch: { value: new THREE.Vector4(ARCH.yc, ARCH.r, FX0, FX1) },
  tPane: { value: WTEX.pane }, tInfo: { value: WTEX.info }, tLead: { value: WTEX.lead }, tPaint: { value: WTEX.paint },
  tHPane: { value: null }, tHInfo: { value: null }, tHLead: { value: null }, tHPaint: { value: null },
  uT: { value: 0 }, uCode: { value: new THREE.Vector4(CODE_X0, CODE_ADV, 0, 0) }, uCodeBox: { value: new THREE.Vector4(CODE_BASE - CODE_SIZE * JBM_CAP - 6, CODE_BASE + 8, 0, 0) },
  uBrandX: { value: -1e4 },
};
for (const m of [transMat, mainMat]) Object.assign(m.uniforms, WU);

const composer = new EffectComposer(renderer, new THREE.WebGLRenderTarget(CW, CH, { type: THREE.HalfFloatType }));
composer.addPass(new RenderPass(mainScene, quadCam));
const bloom = new UnrealBloomPass(new THREE.Vector2(CW, CH), 0.42, 0.5, 1.05);
if (!QS.has('nobloom')) composer.addPass(bloom);
composer.addPass(new OutputPass());

// ======================= state at time tt =======================
const lin = (r, g, b) => new THREE.Color().setRGB(r, g, b);
const SKY_PRE = lin(0.13, 0.175, 0.30), SKY_POST = lin(0.62, 0.58, 0.52), SUN_COL = lin(1.0, 0.82, 0.58);
const GLOW_PRE = lin(0.62, 0.80, 1.15);
const AMB_PRE = lin(0.020, 0.026, 0.040), AMB_POST = lin(0.085, 0.068, 0.050);
function camAt(tt) {
  const k = E.ioQ(inv(PED0, PED1, tt));
  return { x: lerp(CAM_A.x, CAM_B.x, k), y: lerp(CAM_A.y, CAM_B.y, k), zoom: lerp(CAM_A.zoom, CAM_B.zoom, k) };
}
function sunAt(tt) {
  if (!K.at(tt, SUN0)) return { k: 0, az: -44, el: 37 };
  const dt = tt - SUN0;
  const k = 1 + 0.9 * Math.exp(-dt / 0.15);                         // a burst on the first drawing, then the steady sun
  const s = E.outC(inv(SUN0, SWEEP1, tt));
  return { k, az: lerp(-44, -21, s), el: lerp(37, 44, s) };
}
// the sun's vanishing point on screen (px, y down): where parallel sun rays seem to come from
function sunPx(st) {
  const f = FOCAL * st.cam.zoom;
  return new THREE.Vector2(CW / 2 + st.S.x / st.S.z * f, CH / 2 + st.S.y / st.S.z * f);
}
function stateAt(tt) {
  const sun = sunAt(tt);
  const az = sun.az * Math.PI / 180, el = sun.el * Math.PI / 180;
  // toward the sun: behind the wall (+z), up (-y), to the left (-x) when az < 0
  const S = new THREE.Vector3(Math.sin(az) * Math.cos(el), -Math.sin(el), Math.cos(az) * Math.cos(el)).normalize();
  let typed = 0;
  for (let i = 0; i < CODE.length; i++) if (K.at(tt, TYPE0 + i * TYPE_STEP)) typed = i + 1;
  const bandLit = K.at(tt, BAND0 + 2 * BAND_STEP);
  let cursor = 0;
  if (bandLit && !K.at(tt, SUN0)) {
    if (typed > 0 && typed < CODE.length) cursor = 1;                         // solid while typing
    else cursor = (Math.floor((K.dOf(tt) - K.dAt(BAND0)) / 3) % 2 === 0) ? 1 : 0;   // blink: 3 drawings on, 3 off
  }
  const enter = K.at(tt, SUN0) && !K.at(tt, SUN0, 3) ? [1, 0.6, 0.25][K.dOf(tt) - K.dAt(SUN0)] : 0;
  const bk = E.lin(inv(BRAND0, BRAND1, tt));
  const brandX = K.at(tt, BRAND0) ? lerp(BRAND_X0 - 10, BRAND_X0 + BRAND_W + 20, bk) : -1e4;
  return { cam: camAt(tt), sun, S, typed, cursor, enter, brandX, pose: poseAt(tt) };
}

// ======================= renderAt =======================
let lastKey = null;
function renderAt(t) {
  const tt = K.twos(Math.min(t, DUR - 1e-6));
  const st = stateAt(tt);
  const hv = heroLayers(st.pose.key, st.pose.pose, st.pose.blink);
  WU.tHPane.value = hv.tex.pane; WU.tHInfo.value = hv.tex.info; WU.tHLead.value = hv.tex.lead; WU.tHPaint.value = hv.tex.paint;
  WU.uT.value = tt;
  WU.uCode.value.set(CODE_X0, CODE_ADV, st.typed, st.cursor);
  WU.uCodeBox.value.z = st.enter;
  WU.uBrandX.value = st.brandX;
  const preK = st.sun.k > 0 ? 0 : 1;
  const camV = new THREE.Vector3(st.cam.x, st.cam.y, st.cam.zoom);
  for (const m of [scatMat, mainMat, moteMat]) { m.uniforms.uCam.value.copy(camV); m.uniforms.uSunDir.value.copy(st.S); m.uniforms.uSunK.value = st.sun.k; }
  const sk = Math.min(1, st.sun.k);
  scatMat.uniforms.uSunC.value.copy(SUN_COL).multiplyScalar(1.9);
  scatMat.uniforms.uGain.value = 0.78 * (1 + 0.8 * Math.max(0, st.sun.k - 1));
  scatMat.uniforms.uSunPx.value.copy(sunPx(st));
  mainMat.uniforms.uPre.value = preK;
  mainMat.uniforms.uSkyPre.value.copy(SKY_PRE); mainMat.uniforms.uSkyPost.value.copy(SKY_POST).multiplyScalar(0.55 + 0.45 * sk);
  mainMat.uniforms.uSunCol.value.copy(SUN_COL).multiplyScalar(1.9);
  scatMat.uniforms.uSunDir.value.copy(st.S);
  mainMat.uniforms.uGlowPre.value.copy(GLOW_PRE);
  mainMat.uniforms.uAmb.value.copy(AMB_PRE).lerp(AMB_POST, sk);
  mainMat.uniforms.uWinGlow.value.copy(lin(0.10, 0.13, 0.22)).lerp(lin(0.55, 0.45, 0.34), sk).multiplyScalar(1 + 0.5 * Math.max(0, st.sun.k - 1));
  mainMat.uniforms.uSpark.value.set(st.S.x * 140, st.S.y * 140);
  moteMat.uniforms.uTm.value = Math.min(tt, FREEZE);
  moteMat.uniforms.uSunPx.value.copy(scatMat.uniforms.uSunPx.value);
  // passes
  renderer.setRenderTarget(rtTrans); renderer.render(transScene, quadCam);
  renderer.setRenderTarget(rtScat); renderer.render(scatScene, quadCam);
  blurMat.uniforms.tSrc.value = rtScat.texture; blurMat.uniforms.uDir.value.set(1, 0);
  renderer.setRenderTarget(rtScat2); renderer.render(blurScene, quadCam);
  blurMat.uniforms.tSrc.value = rtScat2.texture; blurMat.uniforms.uDir.value.set(0, 1);
  renderer.setRenderTarget(rtScat); renderer.render(blurScene, quadCam);
  renderer.setRenderTarget(null);
  mainMat.uniforms.tScat.value = rtScat.texture;
  composer.render();
  lastKey = st.pose.key;
}
window.renderAt = renderAt;
window.frameKey = t => (t >= FREEZE ? 'P' : 'd' + K.dOf(t));

// ======================= cue sheet =======================
{
  // title: a clink per letter (rising pentatonic), a soft tink per further piece
  for (const c of titleCues) if (c.t > 0) cue(c.t, c.first ? 'clink' : 'tink', c.first ? 0.9 : 0.45, { p: PENTA[(c.li + (c.first ? 0 : 2)) % 9] });
  // banderole lights up, then scratching of each character
  L.bandPieces.forEach((p, k) => cue(p.on, 'tink', 0.5, { p: PENTA[3 + k] }));
  cue(BAND0, 'glide', 0.8);
  for (let i = 0; i < CODE.length; i++) cue(TYPE0 + i * TYPE_STEP, 'scratch', 1, { p: 1800 + (i % 3) * 260 });
  // the turn: Enter (anchor of the music), the sun bursts out, low swell
  cue(SUN0, 'click', 1);
  cue(SUN0, 'sunburst', 1);
  cue(SUN0, 'boom', 1);
  // the border and the hero catch the light: a run of tinks
  for (let k = 1; k <= 8; k++) cue((K.dAt(SUN0) + k) / 12, 'tink', 0.38, { p: PENTA[2 + k] });   // one per drawing: the border runs, the hero fills
  // the waving arm: a glassy swish on every swap to an extreme pose
  for (let d = K.dAt(WAVE0); d < K.dAt(WAVE1); d += 2) {
    const k = Math.floor((d - K.dAt(WAVE0)) / 2) % 4;
    if (k === 0 || k === 2) cue(d / 12, 'swish', 0.6, { p: k === 0 ? 1318.5 : 1567.98 });
  }
  // «Витраж»: a clink per letter (rising), tinks for the other pieces
  for (const c of vitCues) cue(c.t, c.first ? 'clink' : 'tink', c.first ? 1.0 : 0.4, { p: PENTA[(c.li + 3 + (c.first ? 0 : 3)) % 12] });
  cue(BRAND0, 'scrape', 0.9);
  cue(T_POST, 'chime', 1);
}

// warm up: the first frame (shader compile) + the hero poses, then ready
for (const k of Object.keys(POSES)) heroLayers(k, POSES[k], 0);
TM.push(['hero x4', performance.now()]);
renderAt(0);
TM.push(['first frame', performance.now()]);
window.__stats = { load: TM.map((m, i) => m[0] + ' ' + (i ? Math.round(m[1] - TM[i - 1][1]) : Math.round(m[1])) + ' ms').join(', '), joints: L.joints, heroJoints: heroCache.get('rest').info.joints, vitCap: VIT.cap, codeX0: CODE_X0, brandW: BRAND_W };
window.__ready = true;
