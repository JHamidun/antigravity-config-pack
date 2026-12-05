// retro/scenes.js — style test «Ретро-растр» (10 s, 16:9): a vintage comic cover is printed before your eyes.
// Story (same for every style test, no voice):
//   0-2.4  the title «Мультик кодом»: the cyan plate is already on the sheet (= the cover frame), the black plate slams on
//          word by word, then the title shrinks into the cover's masthead;
//   2.4-4.4 a speech balloon pops out of an EMPTY spot and `hero.wave()` types itself (typewriter), bell, tremble;
//   4.4    THE TURN: «БАХ!» — a starburst explodes on the empty spot, the press goes from 2 inks to 4, the hero is printed
//          as progressive proofs: paper silhouette -> cyan -> + magenta -> + yellow -> + black keyline (each plate lands
//          misregistered and settles, a press clunk each), then he waves; meanwhile the issue title «РЕТРО-РАСТР» and the
//          publisher strip are stamped;
//   7.0-10 the finished cover holds still (only the 1 px print jitter of the plates).
// One continuous sheet: every element persists, so the beats are chained by construction (title -> masthead,
// balloon tail -> the spot of the burst -> the hero, burst -> backdrop of the poster).
// Rules kept: everything from tt = K.twos(t); randomness only K.rngOf with seeds; times from TIMING.scenes; sound cues on
// the twos grid; every text has cap height >= 48 px and stays above the 85 % line (y < 378).
'use strict';
const { lerp, inv, E } = K;
let pen;
const CUES = [];
window.CUES = CUES;
// the sound lands on the first drawing that shows the event: on twos that is ceil(t*12)/12, not t (pitfalls.md No 66)
const cue = (t, k, g = 1, extra) => CUES.push(Object.assign({ t: +(Math.ceil(t * 12 - 1e-6) / 12).toFixed(3), k, g }, extra || {}));
const D = n => n / 12;                     // n drawings -> seconds
const dOf = tt => Math.round(tt * 12);     // drawing index of a tick
// gate events by DRAWING INDEX, never by seconds: in float 53/12 + 2/12 < 55/12, so `tt >= T_TURN + D(2)` is false on the
// very drawing it should fire on (the cyan and black plates of the hero did not show at their landing drawing)
const at = (tt, t0) => dOf(tt) >= dOf(t0);

// ---------- timing anchors: every time comes from TIMING.scenes ----------
const T_S2 = K.firstTick('s2_code'), T_TURN = K.firstTick('s3_pow'), T_S4 = K.firstTick('s4_poster');
const STAMP1 = D(3), STAMP2 = D(7);                          // the black plate of «МУЛЬТИК», of «КОДОМ» slams on
const MOVE0 = T_S2 - D(5), MOVE1 = T_S2 - D(1);              // the title shrinks into the masthead
const BALLOON = T_S2;
const TYPE0 = T_S2 + D(3);
const TYPE_AT = [0, 1, 2, 3, 5, 6, 7, 8, 9, 11, 12];         // drawings after TYPE0, one per character (a typist's rhythm)
const CODE = 'hero.wave()';
const BELL = T_TURN - D(3), TREMBLE = T_TURN - D(2);
const SIL = T_TURN + D(1);                                   // the paper silhouette of the hero is punched into the burst
// progressive proofs, 3 drawings apart = eighth notes of a 120 bpm bar anchored on the turn (sound/synth.py BPM = 120):
// the press clunks fall on the music grid, and each proof stage holds 0.25 s — long enough to be read
const LAND = { c: T_TURN + D(3), m: T_TURN + D(6), y: T_TURN + D(9), k: T_TURN + D(12) };
const LANDV = { c: [-64, -34], m: [60, -40], y: [8, 62], k: [-12, -52] };                  // where each plate comes from
const WAVE0 = LAND.k + D(1), WAVE1 = T_S4 - D(3);            // the wave; the arm is down again by T_S4
const BAH_UP = T_TURN, BAH_OUT = T_S4 - D(12);              // «БАХ!» clears the spot while the silhouette is punched in
const TITLE1 = T_S4 - D(10), TITLE2 = T_S4 - D(7), STRIP = T_S4 - D(4);   // also on the eighth-note grid of the turn
const BLINKS = [LAND.k + D(5)];                              // one blink while waving (none on the poster)

// ---------- layout (16:9; world = px at zoom 1, origin at the frame centre; text above y = 378) ----------
const PANEL = { x0: -900, y0: -480, x1: 900, y1: 480 };      // the trimmed cover; the margin around it is the press sheet
const HERO = { x: -470, y: 418, s: 1.85 };                   // feet; ~630 px tall
const HUB = [-470, 70];                                      // centre of the sunburst and of the «БАХ!» starburst
const BAL = { x: 130, y: -232, rx: 300, ry: 116, rot: -0.03, a0: 2.2, a1: 1.86, tip: [-262, 24] };
const CAP = { Poster: 0.7905, Heavy: 0.716, CodeB: 0.73, Cond: 0.6665 };
const BIG = { size: 250, y1: -16, y2: 226 };                 // S1: two centred lines, cap 198 px
const MAST = { x: -862, y: -382, size: 92 };                 // masthead, one line, cap 73 px
const ISSUE = { x: 866, y1: 76, y2: 252, size: 190 };        // «РЕТРО-» / «РАСТР», right-aligned, cap 150 px
const BRAND = { text: 'code-cartoon · ExampleProduct', font: 'Cond', size: 74, x1: 892, y0: 284, y1: 360 };
const STAINS = (() => { const r = K.rngOf('stains'), out = []; for (let i = 0; i < 6; i++) out.push([lerp(-960, 960, r()), lerp(-540, 540, r()), 140 + r() * 260, 0.05 + r() * 0.06]); return out; })();

// lettering styles: face = paper + ink, extrusion = solid inks, shadow = black dots, keyline = black
// the series logo keeps its cool two-ink identity from the cover frame to the poster; the issue title is the warm payoff
const MAST_STYLE = { font: 'Poster', ls: 0.02, bounce: 1, face: { grad: ['c', 0.0, 0.62] }, ext: { inks: { c: 1 }, depth: 0.075, dir: [0.5, 0.86] }, shadow: { cov: 0.5, dx: 0.1, dy: 0.13 }, kw: 0.045 };
const ISSUE_STYLE = { font: 'Poster', ls: 0.02, bounce: 1, face: { solid: { y: 1 }, grad: ['m', 0.0, 0.58] }, ext: { inks: { m: 1, y: 1 }, depth: 0.08, dir: [0.5, 0.86] }, shadow: { cov: 0.55, dx: 0.11, dy: 0.14 }, kw: 0.043 };
// rays turn slowly (alive), the speed eases to zero before the poster: angle = integral of the speed
const RAY_V = 0.035, RAY_SLOW0 = T_S4 - D(10), RAY_SLOW = D(10);
const rayAngle = tt => { const a = Math.min(tt, RAY_SLOW0), b = K.clamp(tt - RAY_SLOW0, 0, RAY_SLOW); return RAY_V * (a + b - b * b / (2 * RAY_SLOW)); };

function SETUP() {
  pen = new PEN.Pen(ctx, CW, CH, { name: 'print', paper: PR.PAPER, line: '#000', guide: '#000' });
  PR.init(CW, CH, pen);
  cue(0, 'rustle', 0.8);
  cue(STAMP1, 'press', 1.0); cue(STAMP2, 'press', 0.9);
  cue(MOVE0, 'whoosh', 0.45);
  cue(BALLOON, 'pop', 0.9);
  TYPE_AT.forEach((k, i) => cue(TYPE0 + D(k), 'type', 0.75 + 0.25 * ((i * 5) % 3) / 2));
  cue(BELL, 'bell', 0.8);
  cue(T_TURN, 'click', 0.5); cue(T_TURN, 'pow', 1.0);
  for (const ink of PR.INKS) cue(LAND[ink], 'press', ink === 'k' ? 1.0 : 0.7);
  for (let k = 0; k < 3; k++) cue(WAVE0 + D(2 + k * 6), 'swish', 0.4);
  cue(BAH_OUT, 'pop', 0.45);
  cue(TITLE1, 'press', 0.95); cue(TITLE2, 'press', 0.95); cue(STRIP, 'slide', 0.7);
  cue(T_S4, 'chime', 0.9);
}

// ---------- helpers ----------
const SET = [1, 0.42, -0.14, 0.05];                          // landing: share of the offset on drawings 0..3 after contact
const settle = (t0, tt) => { const k = dOf(tt) - dOf(t0); return k < 0 ? null : k < SET.length ? SET[k] : 0; };
const IMPACTS = [[STAMP1, 9], [STAMP2, 9], [T_TURN, 16], [LAND.c, 3], [LAND.m, 3], [LAND.y, 3], [LAND.k, 6], [TITLE1, 6], [TITLE2, 6]];
const SHAKE = [1, -0.6, 0.3, -0.1];
function camAt(tt) {                                         // static camera + shakes on impacts (whole px, on twos)
  const d = dOf(tt); let x = 0, y = 0;
  IMPACTS.forEach(([t0, a], i) => {
    const k = d - dOf(t0);
    if (k >= 0 && k < SHAKE.length) { const an = K.rngOf('shake', i)() * 6.2832; x += Math.cos(an) * a * SHAKE[k]; y += Math.sin(an) * a * SHAKE[k]; }
  });
  return { x: Math.round(x), y: Math.round(y), zoom: 1 };
}
const blinkAt = tt => { for (const b of BLINKS) { const k = Math.abs(dOf(tt) - dOf(b)); if (k === 0) return 1; if (k === 1) return 0.5; } return 0; };
const MEAS = document.createElement('canvas').getContext('2d');
function measure(str, font, size, ls = 0) {
  MEAS.font = `${size}px '${font}'`;
  let w = 0; for (const ch of Array.from(str)) w += MEAS.measureText(ch).width + ls * size;
  return w - ls * size;
}

// comic logo lettering, letter by letter: black dot shadow -> extrusion (solid inks) + its back outline ->
// per letter: paper face, face ink, black keyline (a later letter hides an earlier one where they overlap).
// o: font, size, align, ls (letter spacing, em), bounce, seed, rot (whole word), face {solid, grad: [ink, top, bottom], tone},
//    ext {inks, depth (em), dir}, shadow {cov | solid, dx, dy (em)}, kw (keyline, em),
//    k / col: false hides the black / colour parts, kT / cT: {dx, dy, s} transform of those parts about the word centre.
function wordArt(str, x, y, o) {
  const font = o.font || 'Poster', size = o.size, cap = size * CAP[font], ls = o.ls || 0, fs = `${size}px '${font}'`;
  MEAS.font = fs;
  const L = []; let ax = 0;
  for (const ch of Array.from(str)) { const w = MEAS.measureText(ch).width; L.push({ ch, x: ax, w }); ax += w + ls * size; }
  const w = ax - ls * size;
  const x0 = o.align === 'center' ? x - w / 2 : o.align === 'right' ? x - w : x;
  const cx = x0 + w / 2, cy = y - cap / 2;
  const r = K.rngOf('bounce', o.seed || str), b = o.bounce || 0;
  for (const l of L) { l.rot = (r() * 2 - 1) * b * 0.055; l.dy = (r() * 2 - 1) * b * 0.045 * cap; }
  const kw = (o.kw || 0.045) * size, showK = o.k !== false, showC = o.col !== false;
  const open = (l, T) => {
    PR.save();
    if (o.rot) { PR.translate(cx, cy); PR.rotate(o.rot); PR.translate(-cx, -cy); }
    if (T) { PR.translate(cx + (T.dx || 0), cy + (T.dy || 0)); PR.scale(T.s || 1); PR.translate(-cx, -cy); }
    PR.translate(x0 + l.x + l.w / 2, y + l.dy); PR.rotate(l.rot); PR.translate(-l.w / 2, 0);
  };
  if (showK && o.shadow) {
    const sdx = o.shadow.dx * size, sdy = o.shadow.dy * size;
    for (const l of L) { open(l, o.kT); PR.paint(o.shadow.solid ? 'solid' : 'fine', 'k', o.shadow.solid ? 1 : o.shadow.cov, c => { c.font = fs; c.fillText(l.ch, sdx, sdy); }); PR.restore(); }
  }
  if (o.ext) {
    const depth = o.ext.depth * size, [ex, ey] = o.ext.dir || [0.5, 0.86], n = Math.max(2, Math.ceil(depth / 1.25));
    if (showC) for (const ink of Object.keys(o.ext.inks)) for (const l of L) {
      open(l, o.cT); PR.paint('solid', ink, 1, c => { c.font = fs; for (let k = 1; k <= n; k++) c.fillText(l.ch, ex * depth * k / n, ey * depth * k / n); }); PR.restore();
    }
    if (showK) for (const l of L) { open(l, o.kT); PR.paint('solid', 'k', 1, c => { c.font = fs; c.lineWidth = kw * 0.75; c.lineJoin = 'round'; c.strokeText(l.ch, ex * depth, ey * depth); }); PR.restore(); }
  }
  for (const l of L) {
    open(l, o.cT);
    PR.knock(c => { c.font = fs; c.fillText(l.ch, 0, 0); });
    if (showC && o.face) faceInk(l.ch, fs, cap, o.face);
    PR.restore();
    if (showK) { open(l, o.kT); PR.paint('solid', 'k', 1, c => { c.font = fs; c.lineWidth = kw; c.lineJoin = 'round'; c.strokeText(l.ch, 0, 0); }); PR.restore(); }
  }
  return { x0, x1: x0 + w, w, cap, cx, cy };
}
function faceInk(ch, fs, cap, f) {
  if (f.solid) for (const ink of Object.keys(f.solid)) PR.paint('solid', ink, 1, c => { c.font = fs; c.fillText(ch, 0, 0); });
  if (f.grad) {
    const [ink, a, b] = f.grad;
    PR.paint('fine', ink, 1, c => { const g = c.createLinearGradient(0, -cap, 0, 0); g.addColorStop(0, `rgba(0,0,0,${a})`); g.addColorStop(1, `rgba(0,0,0,${b})`); c.fillStyle = g; c.font = fs; c.fillText(ch, 0, 0); });
  }
  if (f.tone) for (const ink of Object.keys(f.tone)) PR.paint('fine', ink, f.tone[ink], c => { c.font = fs; c.fillText(ch, 0, 0); });
}
// comic impact lines around a box (k = drawings since the hit: 0, 1), only in the half given by side (-1 up, 1 down, 0 all)
function impact(cx, cy, rx, ry, k, id, side = 0) {
  if (k == null || k < 0 || k > 1) return;
  const r = K.rngOf('imp', id), n = 16;
  for (let i = 0; i < n; i++) {
    const a = i / n * Math.PI * 2 + (r() - 0.5) * 0.18, l0 = 1.04 + r() * 0.08, l1 = l0 + 0.16 + r() * 0.2;
    const sa = Math.sin(a);
    if (side && sa * side < 0.25) continue;
    const g = k === 0 ? 1 : 1.18;
    PR.line('k', [[cx + Math.cos(a) * rx * l0 * g, cy + sa * ry * l0 * g], [cx + Math.cos(a) * rx * l1 * g, cy + sa * ry * l1 * g]], { w: k === 0 ? 5.5 : 3.2, id: id + i, boil: 0.4 });
  }
}
function starPts(cx, cy, ro, ri, n, seed, rot = 0) {     // jagged starburst outline
  const r = K.rngOf('star', seed), P = [];
  for (let k = 0; k < n * 2; k++) {
    const a = rot + k / (n * 2) * Math.PI * 2 + (r() - 0.5) * 0.12;
    const rad = k % 2 ? ri * (0.9 + r() * 0.18) : ro * (0.8 + r() * 0.36);
    P.push([cx + Math.cos(a) * rad, cy + Math.sin(a) * rad]);
  }
  P.push(P[0]);
  return P;
}

// ---------- the sheet, back to front ----------
function sunburst(tt, warm) {
  const N = 28, R = 2600, rays = new Path2D(), gaps = new Path2D(), rot = 0.08 + rayAngle(tt);
  for (let k = 0; k < N; k++) {
    const a0 = (k / N) * 2 * Math.PI + rot, a1 = ((k + 1) / N) * 2 * Math.PI + rot, p = k % 2 ? gaps : rays;
    p.moveTo(HUB[0], HUB[1]); p.lineTo(HUB[0] + Math.cos(a0) * R, HUB[1] + Math.sin(a0) * R); p.lineTo(HUB[0] + Math.cos(a1) * R, HUB[1] + Math.sin(a1) * R); p.closePath();
  }
  if (!warm) { PR.paint('coarse', 'c', 0.24, c => c.fill(rays)); return; }
  // after the turn: warm around the hero (yellow + red-orange rays), cooling toward the title side (pale magenta / cyan rays)
  const radial = (ink, path, stops) => PR.paint('coarse', ink, 1, c => {
    const g = c.createRadialGradient(HUB[0], HUB[1], 60, HUB[0], HUB[1], 1500);
    stops.forEach(([o, a]) => g.addColorStop(o, `rgba(0,0,0,${a})`)); c.fillStyle = g; c.fill(path);
  });
  const all = PEN.toPath(PEN.rect(-1400, -900, 2800, 1800));
  // three screens overlapping in the far field read as rosette mush: yellow fades out early, magenta thins, cyan takes over
  radial('y', all, [[0, 0.55], [0.38, 0.3], [0.66, 0], [1, 0]]);
  radial('m', rays, [[0, 0.62], [0.5, 0.24], [0.8, 0.07], [1, 0.05]]);
  radial('c', gaps, [[0, 0], [0.4, 0], [0.7, 0.14], [1, 0.22]]);
}
// comic explosion lines on the two impact drawings of the turn
function blastLines(tt) {
  const k = dOf(tt) - dOf(T_TURN);
  if (k < 0 || k > 1) return;
  const r = K.rngOf('blast'), n = 30;
  for (let i = 0; i < n; i++) {
    const a = i / n * Math.PI * 2 + (r() - 0.5) * 0.15, r0 = (470 + r() * 90) * (k ? 1.12 : 1), len = (120 + r() * 160) * (k ? 0.6 : 1);
    PR.line('k', [[HUB[0] + Math.cos(a) * r0, HUB[1] + Math.sin(a) * r0], [HUB[0] + Math.cos(a) * (r0 + len), HUB[1] + Math.sin(a) * (r0 + len)]], { w: k ? 4 : 7, id: 'blast' + i, boil: 0.4 });
  }
}
function burst(tt) {
  if (!at(tt, T_TURN)) return;
  const s = [1.32, 0.94, 1.03, 1][Math.min(dOf(tt) - dOf(T_TURN), 3)];
  PR.save(); PR.translate(HUB[0], HUB[1]); PR.scale(s); PR.translate(-HUB[0], -HUB[1]);
  const outer = starPts(HUB[0], HUB[1], 430, 300, 16, 'out'), innr = starPts(HUB[0], HUB[1], 300, 205, 13, 'in', 0.2);
  PR.knock(outer); PR.inks(outer, { y: 1 });
  PR.inks(innr, { m: 1 });                                                             // magenta on yellow = red
  PR.shape('k', outer, { w: 6, id: 'burstO', boil: 0.6 });
  PR.restore();
}
function margin(warm) {
  // the press sheet outside the trim is blank paper: knock everything the page put there (drawn LAST on the page, so title
  // stamps and the sliding strip are trimmed at the border too); +5 px keeps the outer half of the border line
  const g = 5;
  PR.knock(c => { const p = PEN.toPath(PEN.rect(-1400, -900, 2800, 1800)); p.addPath(PEN.toPath(PEN.rect(PANEL.x0 - g, PANEL.y0 - g, PANEL.x1 - PANEL.x0 + 2 * g, PANEL.y1 - PANEL.y0 + 2 * g))); c.fill(p, 'evenodd'); });
  // registration marks, one per ink at the same spot: misregistration shows as coloured fringes
  const marks = [[0, -510], [0, 510], [-930, 0], [930, 0]];
  for (const ink of (warm ? PR.INKS : ['c', 'k'])) PR.paint('solid', ink, 1, c => {
    c.lineWidth = 2.2; c.beginPath();
    for (const [x, y] of marks) { c.moveTo(x + 12, y); c.arc(x, y, 12, 0, 6.2832); c.moveTo(x - 24, y); c.lineTo(x + 24, y); c.moveTo(x, y - 24); c.lineTo(x, y + 24); }
    c.stroke();
  });
  PR.paint('solid', 'k', 1, c => {                                                     // crop marks at the trim corners
    c.lineWidth = 2; c.beginPath();
    for (const sx of [-1, 1]) for (const sy of [-1, 1]) {
      const x = sx > 0 ? PANEL.x1 : PANEL.x0, y = sy > 0 ? PANEL.y1 : PANEL.y0;
      c.moveTo(x + sx * 12, y); c.lineTo(x + sx * 50, y); c.moveTo(x, y + sy * 12); c.lineTo(x, y + sy * 50);
    }
    c.stroke();
  });
  // colour control bar: only the inks on the press are printed
  const bar = [{ c: 1 }, { m: 1 }, { y: 1 }, { k: 1 }, { m: 1, y: 1 }, { c: 1, y: 1 }, { c: 1, m: 1 }, { k: 0.5 }, { c: 0.5 }, { m: 0.5 }, { y: 0.5 }];
  bar.forEach((sp, i) => {
    const spec = {}; for (const ink of Object.keys(sp)) if (warm || ink === 'c' || ink === 'k') spec[ink] = sp[ink];
    if (Object.keys(spec).length) PR.inks(PEN.rect(-880 + i * 30, 498, 24, 24), spec);
  });
}
function border() {
  PR.shape('k', PEN.rect(PANEL.x0, PANEL.y0, PANEL.x1 - PANEL.x0, PANEL.y1 - PANEL.y0), { w: 5.5, id: 'border', boil: 0.25, taper: false, over: false });
}
function ellPt(a) {
  const c = Math.cos(BAL.rot), s = Math.sin(BAL.rot), x = Math.cos(a) * BAL.rx, y = Math.sin(a) * BAL.ry;
  return [BAL.x + x * c - y * s, BAL.y + x * s + y * c];
}
function balloon(tt) {
  if (!at(tt, BALLOON)) return;
  const s = [0.3, 1.13, 0.95, 1][Math.min(dOf(tt) - dOf(BALLOON), 3)];
  let jx = 0, jy = 0;
  if (at(tt, TREMBLE) && !at(tt, T_TURN)) { const r = K.rngOf('tremble', pen.d); jx = (r() - 0.5) * 9; jy = (r() - 0.5) * 7; }
  PR.save(); PR.translate(BAL.tip[0] + jx, BAL.tip[1] + jy); PR.scale(s); PR.translate(-BAL.tip[0], -BAL.tip[1]);
  const body = PEN.ellipse(BAL.x, BAL.y, BAL.rx, BAL.ry, BAL.rot);
  const b0 = ellPt(BAL.a0), b1 = ellPt(BAL.a1), tip = BAL.tip;
  const e0 = PEN.spline([b0, [lerp(b0[0], tip[0], 0.5) + 6, lerp(b0[1], tip[1], 0.5) - 22], tip], 8);
  const e1 = PEN.spline([tip, [lerp(b1[0], tip[0], 0.5) + 28, lerp(b1[1], tip[1], 0.5) - 4], b1], 8);
  const tail = e0.concat(e1.slice(1));
  PR.save(); PR.translate(14, 16); PR.inks(body, { k: 0.3 }); PR.inks(tail, { k: 0.3 }); PR.restore();   // dot shadow
  PR.knock(body); PR.knock(tail);
  PR.shape('k', body, { w: 4.4, id: 'balloon', boil: 0.5 });
  PR.knock(tail);                                                                      // open the junction
  PR.line('k', e0, { w: 4.4, id: 'tail0', boil: 0.5 }); PR.line('k', e1, { w: 4.4, id: 'tail1', boil: 0.5 });
  codeText(tt);
  PR.restore();
}
function codeText(tt) {
  if (!at(tt, TYPE0)) return;
  const n = TYPE_AT.filter(k => at(tt, TYPE0 + D(k))).length;
  const size = 78, fs = `${size}px 'CodeB'`, adv = measure('0', 'CodeB', size);
  const xs = BAL.x - adv * CODE.length / 2, y = BAL.y + size * CAP.CodeB / 2 - 2;
  for (let i = 0; i < n; i++) {
    const ink = i >= 5 && i <= 8 ? 'c' : 'k';
    PR.paint('solid', ink, 1, c => { c.font = fs; c.fillText(CODE[i], xs + i * adv, y); });
  }
  const typing = n < CODE.length, on = typing || ((dOf(tt) - dOf(TYPE0 + D(12))) % 6) < 3;
  if (!at(tt, T_TURN) && on) PR.inks(PEN.rect(xs + n * adv + 5, y - size * 0.74, adv * 0.6, size * 0.86), { k: 1 });
}
function titleWords(tt) {
  const k = E.ioC(inv(MOVE0, MOVE1, tt));
  const size = Math.exp(lerp(Math.log(BIG.size), Math.log(MAST.size), k));
  // dots do not scale (fixed 9 px screen): on a small masthead the dot shadow and the dotted face turn into noise, so both go
  // as the title shrinks (paper face + cyan extrusion + black keyline stays a clean two-ink logo)
  const st = Object.assign({}, MAST_STYLE, size < 160 ? { shadow: null, face: null } : {});
  const w1A = measure('МУЛЬТИК', 'Poster', BIG.size, st.ls), w2A = measure('КОДОМ', 'Poster', BIG.size, st.ls), w1B = measure('МУЛЬТИК', 'Poster', MAST.size, st.ls);
  const x1 = lerp(-w1A / 2, MAST.x, k), y1 = lerp(BIG.y1, MAST.y, k);
  const x2 = lerp(-w2A / 2, MAST.x + w1B + 0.3 * MAST.size, k), y2 = lerp(BIG.y2, MAST.y, k);
  const kT = t0 => { const f = settle(t0, tt); return f == null ? null : { dx: -30 * f, dy: -22 * f, s: 1 + 0.16 * f }; };
  const a = wordArt('МУЛЬТИК', x1, y1, Object.assign({}, st, { size, seed: 't1', k: at(tt, STAMP1), kT: kT(STAMP1) }));
  const b = wordArt('КОДОМ', x2, y2, Object.assign({}, st, { size, seed: 't2', k: at(tt, STAMP2), kT: kT(STAMP2) }));
  impact(a.cx, a.cy, a.w / 2 + 40, a.cap / 2 + 60, dOf(tt) - dOf(STAMP1), 'imp1', -1);
  impact(b.cx, b.cy, b.w / 2 + 40, b.cap / 2 + 60, dOf(tt) - dOf(STAMP2), 'imp2', 1);
}
function bah(tt) {
  if (!at(tt, T_TURN) || at(tt, BAH_OUT + D(2))) return;
  // a one-drawing jump to the top: an in-between would sit inside the hero's paper silhouette and be knocked out with it
  const k = dOf(tt) - dOf(BAH_UP), up = k >= 1 ? 1 : 0;
  const out = at(tt, BAH_OUT) ? [0.55, 0.2][dOf(tt) - dOf(BAH_OUT)] : 1, pop = [1.45, 1.16, 0.95, 1][Math.min(k, 3)];
  const x = lerp(HUB[0] + 10, -500, up), y = lerp(HUB[1] + 70, -262, up), size = lerp(200, 116, up) * pop * out;
  wordArt('БАХ!', x, y, { font: 'Heavy', size, align: 'center', bounce: 1.3, seed: 'bah', rot: -0.1, face: null, shadow: { solid: true, dx: 0.05, dy: 0.06 }, kw: 0.05 });
}
function issueTitle(tt) {
  for (const [str, t0, y, seed] of [['РЕТРО-', TITLE1, ISSUE.y1, 'i1'], ['РАСТР', TITLE2, ISSUE.y2, 'i2']]) {
    if (!at(tt, t0)) continue;
    const f = settle(t0, tt);
    wordArt(str, ISSUE.x, y, Object.assign({}, ISSUE_STYLE, { size: ISSUE.size, align: 'right', seed,
      kT: { dx: -24 * f, dy: -18 * f, s: 1 + 0.26 * f }, cT: { dx: 20 * f, dy: 12 * f, s: 1 + 0.26 * f } }));
  }
}
function brandStrip(tt) {
  if (!at(tt, STRIP)) return;
  const dx = [520, 90, -14, 0][Math.min(dOf(tt) - dOf(STRIP), 3)];
  const tw = measure(BRAND.text, BRAND.font, BRAND.size), x1 = BRAND.x1, x0 = x1 - tw - 90, { y0, y1 } = BRAND, sk = 16;
  PR.save(); PR.translate(dx, 0);
  const band = [[x0 + sk, y0], [x1 + sk, y0], [x1 - sk, y1], [x0 - sk, y1], [x0 + sk, y0]];
  PR.knock(band); PR.inks(band, { k: 1 });
  PR.knock(c => { c.font = `${BRAND.size}px '${BRAND.font}'`; c.textAlign = 'center'; c.fillText(BRAND.text, (x0 + x1) / 2, y1 - 20); c.textAlign = 'left'; });
  PR.restore();
}

// ---------- the hero ----------
function heroPose(tt) {
  const alive = at(tt, LAND.k);
  const up = E.outBack(inv(WAVE0, WAVE0 + D(2), tt)) * (1 - E.ioQ(inv(WAVE1, WAVE1 + D(3), tt)));
  const swing = at(tt, WAVE0) && !at(tt, WAVE1 + D(3)) ? Math.sin((dOf(tt) - dOf(WAVE0)) / 6 * Math.PI * 2) * 0.4 * up : 0;
  const sq = settle(LAND.k, tt);
  return {
    x: HERO.x, y: HERO.y, s: HERO.s, id: 'hero',
    armR: { sh: lerp(-0.25, -1.3, up) + swing, el: lerp(-0.3, -0.6, up) - swing * 0.5 }, spatAng: 0.1 + swing * 0.5,
    shape: alive ? 'grin' : 'o', mouth: alive ? 0.25 : 0.4, look: alive ? [0.3, -0.1] : [0, 0], brow: alive ? 0.6 : 0.3,
    blink: blinkAt(tt), squash: sq == null ? 0 : 0.1 * sq,
  };
}

// ---------- the frame ----------
function frame(tt, d) {
  const warm = at(tt, T_TURN);
  PR.begin(camAt(tt), 1);
  PR.layer('page');
  sunburst(tt, warm);
  burst(tt);
  blastLines(tt);
  border();
  balloon(tt);
  titleWords(tt);
  bah(tt);
  issueTitle(tt);
  brandStrip(tt);
  margin(warm);
  const heroOn = at(tt, SIL);
  if (heroOn) { PR.layer('hero'); HERO_R.draw(heroPose(tt)); PR.knockWith('page', 'hero', 8); }
  PR.paper(ctx);
  const reg = PR.reg('sheet', d, at(tt, T_S4) ? 1.0 : 1.6);
  PR.composite(ctx, 'page', { off: reg });
  if (heroOn) {
    const show = {}, off = {};
    for (const ink of PR.INKS) {
      show[ink] = at(tt, LAND[ink]);
      const f = settle(LAND[ink], tt) || 0;
      off[ink] = [reg[ink][0] + LANDV[ink][0] * f, reg[ink][1] + LANDV[ink][1] * f];
    }
    PR.composite(ctx, 'hero', { show, off });
  }
  PR.age(ctx, STAINS);
}

// ---------- scene table: names must match TIMING.scenes; one continuous sheet, so all four draw the same frame ----------
const SCENES = { s1_title: frame, s2_code: frame, s3_pow: frame, s4_poster: frame };
let LAST_D = null;
function renderAt(t) {
  const d = Math.floor(t * 12 + 1e-6);
  if (d === LAST_D) return;                 // on twos both frames of a drawing are identical: the canvas already holds it
  pen.frame(t);
  const tt = K.twos(t);
  const sc = TIMING.scenes.find(s => tt >= s.start - 1e-9 && tt < s.end) || TIMING.scenes[TIMING.scenes.length - 1];
  const fn = SCENES[sc.name];
  if (!fn) throw new Error('no scene function for «' + sc.name + '»');
  fn(tt, d);
  LAST_D = d;
}
