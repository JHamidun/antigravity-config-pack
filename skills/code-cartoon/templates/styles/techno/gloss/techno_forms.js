// techno_forms.js — builds every particle target once at load: the cloud, the title, the terminal, the hero (+ ring),
// the poster. All random numbers are seeded (K.rngOf); the result is a pure function of the layout constants.
import * as THREE from 'three';
import { sampleCanvas, textCanvas, partsCanvas, rankAssign, makeArmParams } from './techno_lib.js';
import { X, Y, TITLE, TERM, CODE, HERO, HERO_C, POSTER, T, TYPE_T } from './techno_layout.js';
const K = window.K;

// linear-space colour with an HDR gain (bloom picks up values above ~1)
const C = (hex, gain = 1) => { const c = new THREE.Color(hex); return [c.r * gain, c.g * gain, c.b * gain]; };
export const PALETTE = {
  cool: [C('#2EC8FF'), C('#4C7DFF'), C('#8FF1FF')],
  title0: C('#8BEAFF', 1.25), title1: C('#A7B5FF', 1.25),
  outline: C('#3BE6FF', 1.3), runner: C('#C8FAFF', 1.9), panel: C('#2D6CFF', 0.9), glyph: C('#CFF8FF', 1.3),
  cursor: C('#9FEFFF', 1.2), line: C('#FFE6C2', 1.2), ring: C('#FFB13D', 1.5), ringHot: C('#FFE2A8', 2.6),
  poster: C('#FFD49A', 1.35), amb: C('#3A78FF', 0.9),
};
// a drawing colour (sRGB bytes) -> emissive particle colour: more saturated, mid-light, linear
function neon(r, g, b, gain) {
  const c = new THREE.Color().setRGB(r / 255, g / 255, b / 255, THREE.SRGBColorSpace), hsl = {};
  c.getHSL(hsl);
  if (hsl.s < 0.14 && hsl.l > 0.8) return C('#FFF1DA', gain * 0.62);            // paper / egg white: pale warm
  c.setHSL(hsl.h, Math.min(1, hsl.s * 1.6 + 0.12), 0.38 + 0.26 * hsl.l);
  return [c.r * gain, c.g * gain, c.b * gain];
}

// rounded-rect perimeter point, s in [0,1): starts top-left after the corner, clockwise (layout px)
export function perimeter(s, cx, cy, w, h, r) {
  const L = 2 * (w - 2 * r) + 2 * (h - 2 * r) + 2 * Math.PI * r;
  let d = ((s % 1) + 1) % 1 * L;
  const segs = [[w - 2 * r, 'top'], [Math.PI * r / 2, 'c1'], [h - 2 * r, 'right'], [Math.PI * r / 2, 'c2'],
    [w - 2 * r, 'bottom'], [Math.PI * r / 2, 'c3'], [h - 2 * r, 'left'], [Math.PI * r / 2, 'c4']];
  const x0 = cx - w / 2, y0 = cy - h / 2, x1 = cx + w / 2, y1 = cy + h / 2;
  for (const [len, k] of segs) {
    if (d <= len) {
      const q = d / len;
      if (k === 'top') return [x0 + r + d, y0];
      if (k === 'right') return [x1, y0 + r + d];
      if (k === 'bottom') return [x1 - r - d, y1];
      if (k === 'left') return [x0, y1 - r - d];
      const a = { c1: -Math.PI / 2, c2: 0, c3: Math.PI / 2, c4: Math.PI }[k] + q * Math.PI / 2;
      const ccx = { c1: x1 - r, c2: x1 - r, c3: x0 + r, c4: x0 + r }[k], ccy = { c1: y0 + r, c2: y1 - r, c3: y1 - r, c4: y0 + r }[k];
      return [ccx + Math.cos(a) * r, ccy + Math.sin(a) * r];
    }
    d -= len;
  }
  return [x0 + r, y0];
}

export function buildForms(N, M) {
  const R = i => K.rngOf('p', i);
  const NB = Math.round(N * 0.62), NA = Math.round(N * 0.08), NR = N - NB - NA;
  const F = {
    N, M, NB, NA, NR, cls: new Uint8Array(N), rnd: new Float32Array(N * 6),
    f0: new Float32Array(N * 3), f1: new Float32Array(N * 3), f2: new Float32Array(N * 3), f3: new Float32Array(N * 3), f4: new Float32Array(N * 3),
    f2k: new Uint8Array(N), f2a: new Float32Array(N), f2b: new Float32Array(N), armIdx: new Int32Array(N).fill(-1),
    line3: new Uint8Array(N), hn: new Float32Array(N),
    col: [0, 1, 2, 3, 4].map(() => new Float32Array(N * 3)), al: [0, 1, 2, 3, 4].map(() => new Float32Array(N)),
    sz: [0, 1, 2, 3, 4].map(() => new Float32Array(N)),
    d01: new Float32Array(N), D01: new Float32Array(N), d12: new Float32Array(N), D12: new Float32Array(N),
    d23: new Float32Array(N), D23: new Float32Array(N), d34: new Float32Array(N), D34: new Float32Array(N),
    xn1: new Float32Array(N), amb: new Float32Array(M * 3), ambR: new Float32Array(M * 3),
  };
  const setC = (k, i, c, a, s) => { F.col[k].set(c, i * 3); F.al[k][i] = a; F.sz[k][i] = s; };
  for (let i = 0; i < N; i++) { const r = R(i); for (let j = 0; j < 6; j++) F.rnd[i * 6 + j] = r(); }
  const rv = (i, j) => F.rnd[i * 6 + j];

  // ---------- F0: the cloud (already in the air on frame 0): a slowly turning spiral «data galaxy» behind the title ----------
  // f0 = [radius, angle0, height] (world units); techno_eval.js turns it (inner arms faster) and tilts the disk
  for (let i = 0; i < N; i++) {
    const r = K.rngOf('cloud', i), halo = r() < 0.16;
    const arm = Math.floor(r() * 3), rad = halo ? 3 + 12 * r() : 0.3 + 10.5 * Math.pow(r(), 1.7);
    const th = halo ? r() * 6.2832 : arm * 2.0944 + 1.2 * Math.log(rad + 0.4) + (r() - 0.5) * (0.45 + 0.07 * rad);
    const h = halo ? (r() - 0.5) * 7 : (r() - 0.5) * (0.25 + 0.1 * rad);
    F.f0.set([rad, th, h], i * 3);
    const big = Math.pow(r(), 7), core = Math.exp(-rad / 2.6);
    setC(0, i, core > 0.55 ? PALETTE.cool[2] : PALETTE.cool[Math.floor(r() * 3)], (halo ? 0.25 : 0.3 + 0.3 * core) + 0.18 * r(), 1.9 + 5.0 * big + 0.4 * core);
  }

  // ---------- F1: the title «Мультик кодом» sampled from its glyphs (edges weighted) ----------
  const tc = textCanvas(TITLE.str, TITLE.font, TITLE.size);
  const ts = sampleCanvas(tc.cv, N, 'title', { thr: 120, edge: 2.5 });
  const tx0 = TITLE.cx - tc.width / 2;
  for (let i = 0; i < N; i++) {
    const lx = tx0 + ts.pts[i * 2] - tc.ox, ly = TITLE.base + ts.pts[i * 2 + 1] - tc.oy;
    F.f1.set([X(lx), Y(ly), (rv(i, 0) - 0.5) * 0.12], i * 3);
    const xn = (lx - tx0) / tc.width; F.xn1[i] = xn;
    const c = PALETTE.title0.map((v, j) => v + (PALETTE.title1[j] - v) * xn);
    setC(1, i, c, 0.95, 2.1 + 1.2 * Math.pow(rv(i, 1), 4));
    F.d01[i] = T.form0 + 0.5 * xn + 0.18 * rv(i, 2); F.D01[i] = 0.6 + 0.2 * rv(i, 3);
  }
  F.titleBox = { x0: tx0, x1: tx0 + tc.width, y0: TITLE.base - tc.asc, y1: TITLE.base + tc.dsc };

  // ---------- F2: the terminal: outline (sampled strokes), runners on the perimeter, a dim data panel, the code glyphs ----------
  const kinds = new Uint8Array(N);
  for (let i = 0; i < N; i++) { const a = rv(i, 4); kinds[i] = a < 0.28 ? 0 : a < 0.38 ? 1 : a < 0.76 ? 2 : 3; }
  const byKind = [0, 1, 2, 3].map(k => { const ids = []; for (let i = 0; i < N; i++) if (kinds[i] === k) ids.push(i); return ids; });
  // outline raster
  const oc = document.createElement('canvas'); oc.width = TERM.w + 40; oc.height = TERM.h + 40;
  { const x = oc.getContext('2d', { willReadFrequently: true }); x.strokeStyle = '#fff'; x.fillStyle = '#fff'; x.lineWidth = 3.2;
    x.beginPath(); x.roundRect(20, 20, TERM.w, TERM.h, TERM.r); x.stroke();
    x.beginPath(); x.moveTo(20, 20 + TERM.head); x.lineTo(20 + TERM.w, 20 + TERM.head); x.lineWidth = 2; x.stroke();
    [0, 1, 2].forEach(k => { x.beginPath(); x.arc(20 + 40 + k * 34, 20 + TERM.head / 2, 9, 0, Math.PI * 2); x.fill(); }); }
  const os = sampleCanvas(oc, byKind[0].length, 'outline', { thr: 90, edge: 0 });
  const tPts = [[], [], [], []];                       // per kind: target [x, y] layout px (+ extra)
  byKind[0].forEach((i, n) => tPts[0].push([TERM.cx - TERM.w / 2 - 20 + os.pts[n * 2], TERM.cy - TERM.h / 2 - 20 + os.pts[n * 2 + 1]]));
  byKind[1].forEach((i, n) => { const s0 = K.rngOf('run', n)(); tPts[1].push([...perimeter(s0, TERM.cx, TERM.cy, TERM.w, TERM.h, TERM.r), s0]); });
  { const gx0 = TERM.cx - TERM.w / 2 + 22, gx1 = TERM.cx + TERM.w / 2 - 22, gy0 = TERM.cy - TERM.h / 2 + TERM.head + 16, gy1 = TERM.cy + TERM.h / 2 - 16;
    const sp = 13, cols = Math.floor((gx1 - gx0) / sp), rows = Math.floor((gy1 - gy0) / sp);
    byKind[2].forEach((i, n) => { const r = K.rngOf('panel', n), c = Math.floor(r() * cols), w = Math.floor(r() * rows);
      tPts[2].push([gx0 + c * sp + (r() - 0.5) * 1.2, gy0 + w * sp + (r() - 0.5) * 1.2, c, w / rows]); }); }
  const cc = textCanvas(CODE.str, CODE.font, CODE.size), cpw = textCanvas(CODE.prompt, CODE.font, CODE.size).width;
  const gs = sampleCanvas(cc.cv, byKind[3].length, 'glyph', { thr: 120, edge: 2 });
  const mctx = document.createElement('canvas').getContext('2d'); mctx.font = `${CODE.size}px ${CODE.font}`;
  const pref = Array.from({ length: CODE.str.length + 1 }, (_, k) => mctx.measureText(CODE.str.slice(0, k)).width);
  F.codeX0 = CODE.x + cpw; F.codePref = pref;
  byKind[3].forEach((i, n) => { const px = gs.pts[n * 2] - cc.ox, py = gs.pts[n * 2 + 1] - cc.oy;
    let ch = 0; while (ch < CODE.str.length - 1 && px > pref[ch + 1]) ch++;
    tPts[3].push([F.codeX0 + px, CODE.base + py, ch]); });
  // rank by title x within each kind: the left of the title streams to the left of the terminal
  for (let k = 0; k < 4; k++) {
    const ids = byKind[k], pts = tPts[k];
    const perm = rankAssign(ids.map(i => F.f1[i * 3] + 0.25 * F.f1[i * 3 + 1] + 0.3 * F.rnd[i * 6 + 5]), pts.map(p => p[0] / 100 + 0.25 * -p[1] / 100));
    ids.forEach((i, n) => {
      const p = pts[perm[n]];
      F.f2k[i] = k; F.f2.set([X(p[0]), Y(p[1]), k === 2 ? -0.05 : 0.02], i * 3);
      if (k === 1) { F.f2a[i] = p[2]; F.f2b[i] = (0.05 + 0.07 * rv(i, 1)) * (rv(i, 2) < 0.5 ? 1 : -1); }
      if (k === 2) { F.f2a[i] = p[2]; F.f2b[i] = p[3]; }
      if (k === 3) F.f2a[i] = p[2];
      const c = k === 0 ? PALETTE.outline : k === 1 ? PALETTE.runner : k === 2 ? PALETTE.panel : PALETTE.glyph;
      setC(2, i, c, k === 0 ? 0.42 : k === 1 ? 0.9 : k === 2 ? 0.1 : 0.6, k === 0 ? 2.0 : k === 1 ? 2.8 : k === 2 ? 1.9 : 2.1);
      F.d12[i] = T.term0 + 0.32 * F.xn1[i] + 0.08 * rv(i, 3); F.D12[i] = (k === 3 ? 0.62 : 0.72) + 0.2 * rv(i, 0);
    });
  }

  // ---------- F3: the hero (raster of HERO.draw without the right arm) + the arm (parametric) + an orbit ring ----------
  const hc = document.createElement('canvas'); hc.width = 1000; hc.height = 1000;
  // willReadFrequently = a software canvas: the same raster on every launch (a GPU raster may differ by a level, and
  // the weighted sampling below would then move every particle; kit fix, see README)
  const pen = new PEN.Pen(hc.getContext('2d', { willReadFrequently: true }), 1000, 1000, window.PAL); pen.frame(0);
  window.HERO.draw(pen, { x: 500, y: 920, s: 2.0, hideArmR: true, color: 1, reveal: 1, look: [0.35, -0.25], brow: 0.35, blink: 0, mouth: 0, id: 'hero' });
  F.heroCanvas = hc;
  const lum = (r, g, b) => 0.299 * r + 0.587 * g + 0.114 * b;
  // carve SOLID dark areas (pupils) out of the raster: dark ink becomes light, so a glowing pupil read as a goggle;
  // a pixel is solid when the pixels 7 px left/right/up/down are dark too (the 12 px glasses ring fails that test)
  { const hx2 = hc.getContext('2d'), im = hx2.getImageData(0, 0, 1000, 1000), d = im.data, W = 1000, R = 7;
    const dark = new Uint8Array(W * W);
    // the pupil is a graphite-noise fill over the orange yolk: judge darkness on a 3x3 average, threshold 110
    const L1 = new Float32Array(W * W);
    for (let p = 0; p < W * W; p++) L1[p] = d[p * 4 + 3] > 110 ? lum(d[p * 4], d[p * 4 + 1], d[p * 4 + 2]) : 255;
    for (let y = 1; y < W - 1; y++) for (let x = 1; x < W - 1; x++) {
      const p = y * W + x; let s = 0;
      for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) s += L1[p + dy * W + dx];
      dark[p] = s / 9 < 110 ? 1 : 0;
    }
    let carved = 0;
    for (let y = R; y < W - R; y++) for (let x = R; x < W - R; x++) {
      const p = y * W + x;
      if (dark[p] && dark[p - R] && dark[p + R] && dark[p - R * W] && dark[p + R * W]) { d[p * 4 + 3] = 0; carved++; }
    }
    hx2.putImageData(im, 0, 0); F.carved = carved; }
  const hs = sampleCanvas(hc, NB, 'hero', { thr: 110, weight: (r, g, b, a) => (lum(r, g, b) < 78 ? 4.2 : 1.0) });
  const cls = new Uint8Array(N);
  { const ids = Array.from({ length: N }, (_, i) => i).sort((a, b) => rv(a, 5) - rv(b, 5) || a - b);
    ids.forEach((i, n) => (cls[i] = n < NB ? 0 : n < NB + NA ? 1 : 2)); }
  F.cls = cls;
  const groups = [0, 1, 2].map(c => { const ids = []; for (let i = 0; i < N; i++) if (cls[i] === c) ids.push(i); return ids; });
  // terminal -> hero: angle around the cursor (where the pulse starts) matched to the angle around the hero centre
  const CX = X(F.codeX0 + pref[pref.length - 1] + 30), CY = Y(CODE.base - 30);
  F.pulseC = [CX, CY];
  const angA = i => Math.atan2(F.f2[i * 3 + 1] - CY, F.f2[i * 3] - CX);
  const hx = n => (hs.pts[n * 2] - 500) / 2, hy = n => (hs.pts[n * 2 + 1] - 920) / 2;          // hero units
  { const ids = groups[0], perm = rankAssign(ids.map(angA), ids.map((_, n) => Math.atan2(-(hy(n) + 178), hx(n) + 5)));
    ids.forEach((i, n) => {
      const m = perm[n], ux = hx(m), uy = hy(m), r = hs.col[m * 4], g = hs.col[m * 4 + 1], b = hs.col[m * 4 + 2];
      const line = lum(r, g, b) < 78 ? 1 : 0, q = 1 - ((ux + 5) / 121) ** 2 - ((uy + 178) / 152) ** 2;
      const z = (q > 0 ? 0.55 * Math.sqrt(q) : 0.12) + (line ? 0.05 : 0);
      F.f3.set([X(HERO.x + ux * HERO.s), Y(HERO.y + uy * HERO.s), z], i * 3); F.line3[i] = line;
      const hsl = {}; new THREE.Color().setRGB(r / 255, g / 255, b / 255, THREE.SRGBColorSpace).getHSL(hsl);
      const vivid = hsl.s > 0.3 && hsl.l < 0.85;           // yolk, crust, badge, laurel: these carry the character's colours
      setC(3, i, line ? PALETTE.line : neon(r, g, b, vivid ? 1.2 : 0.85), line ? 0.82 : vivid ? 0.78 : 0.32, line ? 2.3 : vivid ? 2.3 : 1.9);
      F.hn[i] = Math.min(1, Math.max(0, -uy / 340));
    }); }
  F.arm = makeArmParams(NA, 'R');
  groups[1].forEach((i, n) => { F.armIdx[i] = n; F.line3[i] = F.arm.line[n]; F.hn[i] = 0.62 + 0.3 * F.arm.u[n] * (F.arm.part[n] >= 3 ? 1 : 0.4);
    const p = F.arm.part[n], col = F.arm.line[n] ? PALETTE.line : p <= 2 ? neon(201, 138, 60, 0.95) : p === 3 ? neon(122, 74, 34, 1.0) : neon(143, 149, 156, 1.05);
    setC(3, i, col, F.arm.line[n] ? 0.92 : 0.36, F.arm.line[n] ? 2.4 : 2.0); });
  // ring: theta0, radial and vertical jitter (orbit evaluated per frame)
  groups[2].forEach((i, n) => { const r = K.rngOf('ring', n), th = r() * Math.PI * 2, j1 = (r() + r() + r() - 1.5) / 1.5, j2 = (r() + r() - 1);
    F.f3.set([th, j1, j2], i * 3); setC(3, i, PALETTE.ring, 0.42, 2.1 + 1.4 * Math.pow(r(), 5)); F.hn[i] = 0.45 + 0.25 * Math.sin(th); });
  // the turn: departure when the pulse front reaches the particle; flight 0.5..0.95 s, longer for higher targets: the hero
  // assembles from the feet up
  for (let i = 0; i < N; i++) {
    const dx = (F.f2[i * 3] - CX) * 100, dy = (F.f2[i * 3 + 1] - CY) * 100;
    F.d23[i] = T.turn + Math.hypot(dx, dy) / T.pulseV + 0.03 * rv(i, 1); F.D23[i] = 0.42 + 0.26 * F.hn[i] + 0.1 * rv(i, 2);
  }

  // ---------- F4: the poster: ring particles unspool into «Техно-моушн» + the subtitle ----------
  const pc = textCanvas(POSTER.str, POSTER.font, POSTER.size), sc = partsCanvas(POSTER.sub, POSTER.subSize);
  F.subLayout = sc.layout;
  const NT = Math.round(NR * 0.84), NS = NR - NT;
  const ps = sampleCanvas(pc.cv, NT, 'poster', { thr: 120, edge: 2.5 }), ss = sampleCanvas(sc.cv, NS, 'sub', { thr: 120, edge: 1.5 });
  const ppts = [];
  for (let n = 0; n < NT; n++) ppts.push([POSTER.x + ps.pts[n * 2] - pc.ox, POSTER.base + ps.pts[n * 2 + 1] - pc.oy, 0]);
  for (let n = 0; n < NS; n++) ppts.push([POSTER.x + ss.pts[n * 2] - sc.ox, POSTER.subBase + ss.pts[n * 2 + 1] - sc.oy, 1]);
  F.posterBox = { x0: POSTER.x, x1: POSTER.x + Math.max(pc.width, sc.width), y0: POSTER.base - pc.asc, y1: POSTER.subBase + sc.dsc, w1: pc.width, w2: sc.width };
  { const ids = groups[2], perm = rankAssign(ids.map(i => F.f3[i * 3]), ppts.map(p => p[0] + p[2] * 100000));
    ids.forEach((i, n) => { const p = ppts[perm[n]];
      F.f4.set([X(p[0]), Y(p[1]), 0.02], i * 3);
      setC(4, i, PALETTE.poster, p[2] ? 0.3 : 0.38, p[2] ? 1.8 : 2.0);
      const xn = (p[0] - POSTER.x) / pc.width;
      F.d34[i] = T.ring0 + 0.4 * Math.min(1, Math.max(0, xn)) * (p[2] ? 0.6 : 1) + (p[2] ? 0.3 : 0) + 0.16 * rv(i, 3); F.D34[i] = 0.62 + 0.1 * rv(i, 4);
    }); }
  for (let i = 0; i < N; i++) if (cls[i] !== 2) { F.f4.set(F.f3.subarray(i * 3, i * 3 + 3), i * 3); setC(4, i, F.col[3].subarray(i * 3, i * 3 + 3), F.al[3][i], F.sz[3][i]); }

  // ---------- ambient dust: depth-spread, never forms anything ----------
  for (let j = 0; j < M; j++) { const r = K.rngOf('amb', j);
    F.amb.set([(r() * 2 - 1) * 17, (r() * 2 - 1) * 9.5, -34 + r() * 41], j * 3); F.ambR.set([r(), r(), r()], j * 3); }
  return F;
}
