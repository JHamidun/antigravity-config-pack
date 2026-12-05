// ukiyoe/scenes.js — style test «Укиё-э» (10 s, 16:9): a woodblock print is printed before your eyes.
// Story (same for every style test, no voice):
//   0-2.4  the key block of a seascape with Mt Fuji is already on the washi (= the cover frame); the title «МУЛЬТИК КОДОМ»
//          is printed in a vertical cartouche by the baren (rows top -> bottom), then the colour blocks follow pass by pass
//          — Prussian blue (sky bokashi, sea lines), indigo (sea, Fuji) — an aizuri-e: blue and sumi only, quiet and cold;
//          the cartouche shrinks into the top-left corner (the series title of the print, as on Hokusai's sheets);
//   2.4-4.4 a votive plaque (ema) drops on its cord where the hero will stand; `hero.wave()` is carved into it letter by
//          letter (wood clicks); kabuki clappers (kizami) speed up, the sea draws back, a wave rises in the corner;
//   4.4    THE TURN = Enter: the Great Wave crashes in, its claws sweep the plaque away, spray; the print turns from
//          aizuri-e into nishiki-e (brocade print): vermilion sun, ochre dawn and shore. The hero is printed on the spot:
//          paper silhouette + key block, then ochre -> Prussian blue -> vermilion -> indigo blocks, each landing slightly
//          off register and settling; he waves; the cartouche «УКИЁ-Э», the signature slip and the red seal are printed;
//          the hero freezes in a kabuki mie pose;
//   7.0-10 the finished print holds still (only the 1 px registration slop of the colour blocks lives on twos).
// Rules kept: everything from tt = K.twos(t); randomness only K.rngOf; times from TIMING.scenes (K.firstTick) + drawings;
// events compared by drawing number; cues on the twos grid; text cap height >= 48 px and above the 85 % line (y < 378).
'use strict';
const { lerp, inv, E, clamp } = K;
let pen;
const CUES = [];
window.CUES = CUES;
// the sound lands on the first drawing that shows the event: on twos that is ceil(t*12)/12 (pitfalls No 66, 129)
const cue = (t, k, g = 1, extra) => CUES.push(Object.assign({ t: +(Math.ceil(t * 12 - 1e-6) / 12).toFixed(3), k, g }, extra || {}));
const D = n => n / 12;
const dOf = tt => Math.round(tt * 12);
const at = (tt, t0) => dOf(tt) >= dOf(t0);          // events by DRAWING index, never by float seconds (pitfalls No 130)
const kOf = (tt, t0) => dOf(tt) - dOf(t0);          // drawings since t0 (negative before)

// ---------- timing anchors (drawing grid from TIMING.scenes) ----------
const T_S2 = K.firstTick('s2_code'), T_TURN = K.firstTick('s3_turn'), T_S4 = K.firstTick('s4_poster');   // d29, d53, d84
const TITLE0 = D(-3), TITLE1 = D(9);                   // the title letters: baren rows top -> bottom (started before 0)
const BERO0 = D(9), BERO1 = D(17);                     // pass 2: Prussian blue (sky, sea lines, cartouche ground)
const AI0 = D(17), AI1 = D(24);                        // pass 3: indigo (sea, Fuji)
const SHRINK0 = T_S2 - D(5), SHRINK1 = T_S2 - D(1);    // the cartouche shrinks into the series title
const EMA0 = T_S2;                                     // the plaque drops in
const TYPE0 = T_S2 + D(4);
const TYPE_AT = [0, 1, 2, 3, 5, 6, 7, 8, 9, 11, 12];   // drawings after TYPE0, one per character (a carver's rhythm)
const CODE = 'hero.wave()';
const KIZAMI = [-7, -5, -3, -2, -1].map(n => T_TURN + D(n));   // clappers speeding up into the turn
const RISE = T_TURN - D(4);                            // the wave starts to rise in the corner
const HERO_KEY = T_TURN + D(2);                        // paper silhouette + key block of the hero
const PASS = { odo: T_TURN + D(5), bero: T_TURN + D(8), shu: T_TURN + D(11), ai: T_TURN + D(14) };   // one block / 0.25 s
const LANDV = { odo: [-9, 6], bero: [8, -6], shu: [-6, -7], ai: [7, 7] };
const CART0 = T_TURN + D(9), CART_REV1 = T_TURN + D(19);       // poster cartouche: slip lands, letters by the baren
const SIG0 = T_TURN + D(20), SIG_REV1 = T_TURN + D(24);        // signature slip
const WAVE0 = T_TURN + D(15), WAVE1 = T_TURN + D(26);          // the hero waves
const MIE = T_S4 - D(4);                                       // kabuki pose (tsuke clacks)
const HANKO = T_S4 - D(2);                                     // the red seal

// ---------- layout (16:9; world px at zoom 1, origin at the frame centre; text above y = 378) ----------
const IMG = { x0: -920, y0: -505, x1: 920, y1: 505 };          // the printed image; around it the washi margin
const HORIZON = 178;
const FUJI_X = -95;
const HERO = { x: 285, y: 405, s: 1.6 };
const EMA = { x: 265, y: -40, w: 560, h: 230, roof: 74 };       // body centre; the plaque hangs from above the frame
const SUN = { x: 485, y: -300, r: 84 };
const SER = { x0: -872, y0: -472, size: 84, gap: 16, col: 104, k1: 0.62 };   // series cartouche (big in S1, small after)
const POST = { cx: 776, y0: -476, size: 96, gap: 12 };                       // «УКИЁ-Э»
const SIG = { x0: -884, y0: 224, y1: 376, size: 66 };                        // signature slip (bottom left, over the wave's foot)
const SEAL = { x: 776, y: 262, s: 104 };                                     // the red seal under the title

function SETUP() {
  pen = new PEN.Pen(ctx, CW, CH, { name: 'washi', paper: MK.PAPER, line: '#000', guide: '#000' });
  MK.init(CW, CH, [
    ['top', { odo: { ga: 0.2, ua: 0.1 }, shu: { ga: 0.05, sa: 0.42, ua: 0.22 }, bero: { ga: 0.22 }, sumi: { ga: 0.03, sa: 0.04, ua: 0.04 } }],
    ['hero', { odo: { ga: 0.14 }, bero: { ga: 0.1 }, shu: { ga: 0.08 }, ai: { ga: 0.1 }, sumi: { ga: 0.02, sa: 0.04, ua: 0.04 } }],
    ['wave', { bero: { ga: 0.13, ua: 0.16 }, ai: { ga: 0.12 }, sumi: { ga: 0.02, sa: 0.04, ua: 0.04 } }],
    ['ema', { ai: { ga: 0.5, ua: 0.1 }, bero: { ga: 0.12 }, odo: { ga: 0.4 }, sumi: { ga: 0.02, sa: 0.04, ua: 0.04 } }],
    ['page', { bero: { ga: 0.24, ua: 0.2 }, ai: { ga: 0.26, ua: 0.15 }, odo: { ga: 0.2, ua: 0.15 }, shu: { ga: 0.1, sa: 0.18 }, sumi: { ga: 0.02, sa: 0.04, ua: 0.04 } }],
  ]);
  prepWave();
  // ---- the cue sheet: effects and the koto / shamisen score, all on story events ----
  const N = { E3: 164.81, F3: 174.61, A3: 220.0, B3: 246.94, C4: 261.63, E4: 329.63, F4: 349.23, A4: 440.0, B4: 493.88, C5: 523.25, E5: 659.26, F5: 698.46, A5: 880.0 };
  cue(0, 'baren', 0.75, { d: 0.75, v: 1 });
  [[0, 'A4', 0.9], [0, 'E3', 0.7], [3, 'B4', 0.75], [6, 'C5', 0.75], [9, 'E5', 0.85], [9, 'A3', 0.55], [13, 'C5', 0.7], [17, 'B4', 0.8], [17, 'E3', 0.6], [20, 'A4', 0.7], [24, 'F4', 0.65], [27, 'E4', 0.7]]
    .forEach(([n, p, g]) => cue(D(n), 'koto', g, { p: N[p] }));
  cue(BERO0, 'tok', 0.7, { p: 520 }); cue(BERO0, 'baren', 0.8, { d: (BERO1 - BERO0), v: 2 });
  cue(AI0, 'tok', 0.7, { p: 470 }); cue(AI0, 'baren', 0.8, { d: (AI1 - AI0), v: 3 });
  cue(SHRINK0, 'whoosh', 0.5);
  cue(EMA0, 'swing', 0.85); cue(EMA0 + D(2), 'tok', 0.8, { p: 300 });
  [[0, 'E3', 0.8], [4, 'E3', 0.65], [8, 'B3', 0.7], [12, 'E3', 0.65], [16, 'F3', 0.75]].forEach(([n, p, g]) => cue(T_S2 + D(n), 'shami', g, { p: N[p] }));
  TYPE_AT.forEach((k, i) => cue(TYPE0 + D(k), 'carve', 0.8 + 0.2 * ((i * 7) % 3) / 2, { v: i }));
  KIZAMI.forEach((t, i) => cue(t, 'hyoshigi', 0.75 + 0.05 * i, { v: i }));
  cue(RISE, 'rumble', 0.7, { d: T_TURN - RISE });
  cue(T_TURN, 'click', 1.0); cue(T_TURN, 'taiko', 1.0); cue(T_TURN, 'wave', 1.0); cue(T_TURN, 'gliss', 0.8);
  cue(T_TURN + D(1), 'spray', 0.7);
  cue(HERO_KEY, 'tok', 1.6, { p: 600 }); cue(HERO_KEY, 'koto', 0.75, { p: N.E4 });
  [['odo', 'A4'], ['bero', 'B4'], ['shu', 'C5'], ['ai', 'E5']].forEach(([pg, n], i) => { cue(PASS[pg], 'tok', i ? 0.8 : 1.15, { p: 560 + 40 * i }); cue(PASS[pg], 'baren', 0.45, { d: 0.22, v: 10 + i }); cue(PASS[pg], 'koto', 0.7, { p: N[n] }); });
  cue(CART0, 'paper', 0.8); cue(CART0, 'tok', 0.75, { p: 420 }); cue(CART0 + D(1), 'baren', 0.65, { d: CART_REV1 - CART0 - D(1), v: 20 });
  cue(SIG0, 'paper', 0.75); cue(SIG0, 'tok', 0.7, { p: 380 }); cue(SIG0, 'baren', 0.5, { d: SIG_REV1 - SIG0, v: 21 });
  [[0, 'A3'], [3, 'E4'], [6, 'A3'], [9, 'B3']].forEach(([n, p]) => cue(WAVE0 + D(n), 'shami', 0.55, { p: N[p] }));
  cue(MIE - D(1), 'tsuke', 0.8); cue(MIE, 'tsuke', 1.0);
  cue(MIE, 'shami', 0.8, { p: N.E3 }); cue(MIE, 'shami', 0.6, { p: N.E4 });
  cue(HANKO, 'stamp', 1.0);
  [['A3', 0], ['E4', 0.045], ['A4', 0.09], ['B4', 0.135], ['E5', 0.18]].forEach(([n, dt]) => cue(HANKO, 'koto', 0.62, { p: N[n], dt, long: 1 }));
  cue(HANKO, 'rin', 0.7);
}

// ---------- helpers ----------
const SET = [1, 0.45, 0.16, 0.04];
const settle = (t0, tt) => { const k = kOf(tt, t0); return k < 0 ? null : k < SET.length ? SET[k] : 0; };
const SHAKE = [1, -0.6, 0.3, -0.1];
// [time, amplitude px, drawings]: the seal's shake is cut to 2 drawings so it ends before the poster (7.0 s, pitfalls No 153)
const IMPACTS = [[T_TURN, 14, 4], [HERO_KEY, 3, 4], [MIE, 3, 4], [HANKO, 4, 2]].concat(KIZAMI.map(t => [t, 2, 2]));
function camAt(tt) {
  let x = 0, y = 0;
  IMPACTS.forEach(([t0, a, n], i) => { const k = kOf(tt, t0); if (k >= 0 && k < Math.min(n, SHAKE.length)) { const an = K.rngOf('shake', i)() * 6.2832; x += Math.cos(an) * a * SHAKE[k]; y += Math.sin(an) * a * SHAKE[k]; } });
  return { x: Math.round(x), y: Math.round(y), zoom: 1 };
}
const R = (x0, y0, x1, y1) => [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
const ell = (cx, cy, rx, ry, rot = 0, n = 0) => PEN.ellipse(cx, cy, rx, ry, rot, 0, Math.PI * 2, n);
const wave01 = (x, f, ph) => Math.sin(x * f + ph);
// polygon offset along normals (closed or open polyline), positive = left of the walking direction
function offsetLine(P, dist) {
  const out = [];
  for (let i = 0; i < P.length; i++) {
    const a = P[Math.max(0, i - 1)], b = P[Math.min(P.length - 1, i + 1)];
    let tx = b[0] - a[0], ty = b[1] - a[1]; const tl = Math.hypot(tx, ty) || 1; tx /= tl; ty /= tl;
    const d = typeof dist === 'function' ? dist(i / (P.length - 1)) : dist;
    out.push([P[i][0] - ty * d, P[i][1] + tx * d]);
  }
  return out;
}

// ---------- the landscape (page layer) ----------
function fujiPts() {
  const x = FUJI_X, b = HORIZON;
  return [[x - 160, b], [x - 118, b - 26], [x - 78, b - 60], [x - 44, b - 96], [x - 24, b - 116], [x - 14, b - 121], [x - 6, b - 116], [x + 2, b - 122],
    [x + 10, b - 117], [x + 18, b - 121], [x + 28, b - 113], [x + 50, b - 92], [x + 84, b - 58], [x + 124, b - 24], [x + 170, b]];
}
function snowPts() {
  const x = FUJI_X, b = HORIZON, top = fujiPts().slice(3, 12);
  const low = [[x + 50, b - 92], [x + 40, b - 76], [x + 30, b - 84], [x + 20, b - 64], [x + 10, b - 80], [x - 2, b - 60], [x - 12, b - 82], [x - 24, b - 70], [x - 34, b - 86], [x - 44, b - 96]];
  return top.concat(low);
}
const SHORE = [[16, 520], [70, 470], [150, 430], [250, 411], [360, 404], [480, 400], [620, 394], [780, 388], [940, 384], [940, 520]];
// kasumi (mist bands): long rounded bands with a softly waved edge
function bandPts(x0, x1, yc, h, seed) {
  const r = K.rngOf('band', seed), f1 = 0.012 + r() * 0.01, ph = r() * 6.28, top = [], bot = [];
  // rounded ends (a semicircle of radius ~h), a softly waved top edge
  for (let x = x0; x <= x1; x += 8) { const e = Math.min(x - x0, x1 - x) / (h * 0.75), env = e >= 1 ? 1 : Math.sqrt(Math.max(0, 1 - (1 - e) * (1 - e))); top.push([x, yc - h / 2 * env - 5 * env * wave01(x, f1, ph)]); bot.push([x, yc + h / 2 * env - 3 * env * wave01(x, f1 * 1.7, ph + 1)]); }
  return top.concat(bot.reverse());
}
const BANDS = [[120, 960, -222, 52, 'a'], [-940, -270, 132, 38, 'b'], [150, 960, 140, 34, 'c']];

function seaRows(tt) {
  // the sea draws back into the rising wave before the turn (rows slide left, faster and faster)
  const k = kOf(tt, RISE - D(2)), pull = k <= 0 || at(tt, T_TURN) ? 0 : [0, 4, 10, 18, 30, 46][Math.min(k, 5)];
  const rows = [];
  for (let j = 1; j <= 12; j++) {
    const u = j / 12, y = HORIZON + 330 * Math.pow(u, 1.35), dx = 34 + 86 * u, rr = K.rngOf('sea', j), ph = rr() * dx;
    const items = [];
    for (let x = IMG.x0 - dx + ph - pull * (0.4 + u); x < IMG.x1 + dx; x += dx * (0.85 + 0.3 * rr())) items.push([x, y + (rr() - 0.5) * 4 * u, dx * (0.55 + 0.25 * rr()), 3 + 9 * u]);
    rows.push([u, items]);
  }
  return rows;
}
function page(tt) {
  const warm = at(tt, T_TURN);
  const all = R(IMG.x0 - 30, IMG.y0 - 30, IMG.x1 + 30, IMG.y1 + 30);
  const sweepBero = MK.baren([IMG.x0 - 20, IMG.y0 - 20, IMG.x1 + 20, IMG.y1 + 20], inv(BERO0, BERO1, tt), { dir: 'right', sh: 300, ov: 0.62 });
  const sweepAi = MK.baren([IMG.x0 - 20, IMG.y0 - 20, IMG.x1 + 20, IMG.y1 + 20], inv(AI0, AI1, tt), { dir: 'down', sh: 260, ov: 0.62 });
  // a pass prints one block: paint it whole, then limit the block to the baren path once (MK.revealBlock below)
  const bero = at(tt, BERO0), ai = at(tt, AI0);
  // sky: ichimonji bokashi of Prussian blue, dark at the top, wiped away toward the horizon
  if (bero) MK.bokashi(R(IMG.x0 - 30, IMG.y0 - 30, IMG.x1 + 30, HORIZON + 2), 'bero', 0, IMG.y0, 0, 0, HORIZON, 0, [[0, 0.95], [0.22, 0.62], [0.45, 0.22], [0.62, 0.05], [0.75, 0]]);
  // dawn after the turn: ochre + a breath of vermilion rising from the horizon
  if (warm) {
    MK.bokashi(R(IMG.x0 - 30, -200, IMG.x1 + 30, HORIZON + 2), 'odo', 0, -200, 0, 0, HORIZON, 0, [[0, 0], [0.5, 0.16], [1, 0.5]]);
    MK.bokashi(R(IMG.x0 - 30, -60, IMG.x1 + 30, HORIZON + 2), 'shu', 0, -60, 0, 0, HORIZON, 0, [[0, 0], [0.6, 0.06], [1, 0.2]]);
    const sun = ell(SUN.x, SUN.y, SUN.r, SUN.r, 0, 96);
    MK.knock(sun); MK.radial(sun, 'shu', SUN.x - 20, SUN.y - 22, 8, 0.86, SUN.r, 1.0);
  }
  // mist bands: paper, with a pale blue bokashi along the lower edge
  for (const [x0, x1, yc, h, s] of BANDS) {
    const b = bandPts(x0, x1, yc, h, s);
    MK.knock(b);
    if (bero) MK.bokashi(b, 'bero', 0, yc - h / 2, 0, 0, yc + h / 2, 0.2);
    MK.carveShape(b, { w: 1.5, id: 'band' + s, wob: 0.05 });
  }
  // Fuji: indigo slopes (bokashi, dark at the top), paper snow with gullies, key block outline
  const fj = fujiPts(), snow = snowPts();
  MK.knock(fj);
  if (ai) MK.bokashi(fj, 'ai', 0, HORIZON - 122, 0.9, 0, HORIZON, 0.35);
  if (bero) MK.bokashi(fj, 'bero', FUJI_X - 160, 0, 0.1, FUJI_X + 170, 0, 0.45);
  MK.knock(snow);
  if (bero) MK.bokashi(snow, 'bero', 0, HORIZON - 122, 0.0, 0, HORIZON - 60, 0.14);
  MK.carve(fj, { w: 2.8, id: 'fuji', taper: [0.08, 0.08], tip: 0.4 });
  MK.carve(snow.slice(8), { w: 1.6, id: 'snow', taper: [0.1, 0.1] });
  // sea: indigo with bokashi, rows of small breaking waves (Prussian blue lines with paper crests)
  const sea = R(IMG.x0 - 30, HORIZON, IMG.x1 + 30, IMG.y1 + 30);
  MK.knock(sea);
  if (ai) MK.bokashi(sea, 'ai', 0, HORIZON, 0.42, 0, IMG.y1, 0.78);
  if (bero) MK.bokashi(sea, 'bero', 0, HORIZON, 0.32, 0, IMG.y1, 0.1);
  // rows of small waves: the arcs of a row go into one path (one paint per row), the paper crest flecks into one knock
  for (const [u, items] of seaRows(tt)) {
    const arcs = new Path2D(), flecks = new Path2D(); let y0 = 1e9, y1 = -1e9;
    for (const [x, y, w, h] of items) {
      const arc = []; for (let k = 0; k <= 10; k++) { const a = Math.PI + k / 10 * Math.PI; arc.push([x + Math.cos(a) * w / 2, y + Math.sin(a) * h]); }
      const rb = MK.ribbon(arc, { w: 1.3 + 1.6 * u, id: 'sw' + Math.round(x) + '_' + Math.round(y), taper: [0.3, 0.3], tip: 0.1, wob: 0.02 });
      if (rb) arcs.addPath(MK.path(rb.poly));
      flecks.moveTo(x - w * 0.12, y - h - 1.5); flecks.quadraticCurveTo(x, y - h - 3.5, x + w * 0.14, y - h - 1.5);
      y0 = Math.min(y0, y - h - 8); y1 = Math.max(y1, y + 4);
    }
    const box = [IMG.x0 - 200, y0, IMG.x1 + 200, y1];
    if (bero) MK.paint('bero', 0.95, c => c.fill(arcs), box);
    if (u > 0.3) MK.knock(c => { c.lineWidth = 1 + 1.4 * u; c.lineCap = 'round'; c.stroke(flecks); }, box);
  }
  MK.carve([[IMG.x0 - 10, HORIZON], [IMG.x1 + 10, HORIZON]], { w: 2.0, id: 'horizon', taper: false, wob: 0.15 });
  // shore: paper before the turn, ochre sand after; a foam line where the sea meets it; pebble ticks
  MK.knock(SHORE);
  if (warm) { MK.fill(SHORE, { odo: 0.62 }); MK.bokashi(SHORE, 'odo', 0, 390, 0.0, 0, 505, 0.3); }
  const edge = SHORE.slice(0, 9);
  MK.carve(edge, { w: 3.0, id: 'shore', taper: [0.05, 0], tip: 0.4 });
  const foam = offsetLine(edge, 9);
  MK.carve(foam, { w: 1.4, id: 'shoreFoam', taper: [0.1, 0.1] });
  if (bero && !at(tt, BERO1)) MK.revealBlock('bero', sweepBero);
  if (ai && !at(tt, AI1)) MK.revealBlock('ai', sweepAi);
  const rr = K.rngOf('pebbles');
  for (let i = 0; i < 26; i++) {
    const x = 120 + rr() * 800, y = 432 + rr() * 64, l = 8 + rr() * 14;
    if (y < 395 + (x < 250 ? (250 - x) * 0.25 : 0) + 16) continue;
    MK.carve([[x, y], [x + l, y - 1.5]], { w: 2.2, id: 'pb' + i, taper: [0.3, 0.4], tip: 0.2 });
  }
}

// ---------- the votive plaque (ema layer) ----------
function emaPts() {
  const { x, y, w, h, roof } = EMA, x0 = x - w / 2, x1 = x + w / 2, y0 = y - h / 2, y1 = y + h / 2;
  return { body: [[x0, y0], [x, y0 - roof], [x1, y0], [x1, y1], [x0, y1]], apex: [x, y0 - roof], x0, x1, y0, y1 };
}
const HIT = [EMA.x - 150, EMA.y + 6];                  // where the claws strike the plaque; the cracks start here
const SHARDS = (() => {                                // wedges from the strike point: the plaque splits along them
  const r = K.rngOf('shards'), n = 7, out = [];
  let a = -Math.PI * 0.62;
  for (let i = 0; i < n; i++) {
    const span = (Math.PI * 1.24) / n * (0.75 + r() * 0.5), a1 = i === n - 1 ? Math.PI * 0.62 : a + span, R0 = 900;
    out.push({ a0: a, a1, mid: (a + a1) / 2, spin: (r() - 0.5) * 1.4, v: 0.8 + r() * 0.5,
      wedge: [HIT, [HIT[0] + Math.cos(a) * R0, HIT[1] + Math.sin(a) * R0], [HIT[0] + Math.cos((a + a1) / 2) * R0 * 1.2, HIT[1] + Math.sin((a + a1) / 2) * R0 * 1.2], [HIT[0] + Math.cos(a1) * R0, HIT[1] + Math.sin(a1) * R0]] });
    a = a1;
  }
  out.push({ a0: Math.PI * 0.62, a1: Math.PI * 1.38, mid: Math.PI, spin: -0.5, v: 0.6,
    wedge: [HIT, [HIT[0] + Math.cos(Math.PI * 0.62) * 900, HIT[1] + Math.sin(Math.PI * 0.62) * 900], [HIT[0] - 1100, HIT[1]], [HIT[0] + Math.cos(Math.PI * 1.38) * 900, HIT[1] + Math.sin(Math.PI * 1.38) * 900]] });
  return out;
})();
function plaque(tt, whole) {
  const P = emaPts();
  MK.knock(P.body);
  MK.fill(P.body, { ai: 0.26 });
  MK.bokashi(P.body, 'ai', P.x0, P.y0, 0.0, P.x1, P.y1, 0.16);
  const roofL = [[P.x0, P.y0], [EMA.x, P.y0 - EMA.roof], [EMA.x, P.y0 - EMA.roof + 26], [P.x0 + 4, P.y0 + 22]];
  const roofR = [[P.x1, P.y0], [EMA.x, P.y0 - EMA.roof], [EMA.x, P.y0 - EMA.roof + 26], [P.x1 - 4, P.y0 + 22]];
  MK.fill(roofL, { ai: 0.55 }); MK.fill(roofR, { ai: 0.55 });
  MK.carveShape(P.body, { w: 3.6, id: 'emaO', wob: 0.05 });
  MK.carve([[P.x0 + 4, P.y0 + 22], [EMA.x, P.y0 - EMA.roof + 26], [P.x1 - 4, P.y0 + 22]], { w: 2.2, id: 'emaR', taper: false });
  MK.knock(ell(P.apex[0], P.apex[1] + 13, 5, 5));
  MK.carveShape(ell(P.apex[0], P.apex[1] + 13, 5.5, 5.5), { w: 1.6, id: 'hole' });
  // the code: carved letter by letter (sumi; the method name in Prussian blue), cursor = an indigo block
  if (!at(tt, TYPE0)) return;
  const n = TYPE_AT.filter(q => at(tt, TYPE0 + D(q))).length, size = 72, adv = MK.measure('0', size, "'CodeB'");
  const xs = EMA.x - adv * CODE.length / 2, yb = EMA.y + 22 + 0.73 * size / 2 - 4;
  for (let i = 0; i < n; i++) MK.text(CODE[i], xs + i * adv, yb, { size, font: "'CodeB'", pig: i >= 5 && i <= 8 ? 'bero' : 'sumi' });
  if (!whole) return;
  const typing = n < CODE.length, on = typing || (kOf(tt, TYPE0 + D(12)) % 6) < 3;
  if (on) MK.fill(R(xs + n * adv + 4, yb - size * 0.74, xs + n * adv + 4 + adv * 0.58, yb + 6), { ai: 0.85 });
  // chips of wood fly off the letter just carved (2 drawings)
  TYPE_AT.forEach((q, i) => {
    const kk = kOf(tt, TYPE0 + D(q)); if (kk < 0 || kk > 1) return;
    const r = K.rngOf('chip', i), cx = xs + (i + 0.5) * adv, cy = yb - size * 0.5;
    for (let j = 0; j < 5; j++) {
      const a = -Math.PI / 2 + (r() - 0.5) * 2.2, v = 24 + r() * 34, s = 3 + r() * 3, d = (kk + 1) * v;
      const px = cx + Math.cos(a) * d, py = cy + Math.sin(a) * d - 8 * kk, rot = r() * 6;
      const tri = [[px + Math.cos(rot) * s, py + Math.sin(rot) * s], [px + Math.cos(rot + 2.3) * s * 0.6, py + Math.sin(rot + 2.3) * s * 0.6], [px + Math.cos(rot + 4) * s * 0.7, py + Math.sin(rot + 4) * s * 0.7]];
      MK.knock(tri); MK.fill(tri, { ai: 0.18 }); MK.carveShape(tri, { w: 1, id: 'chip' + i + j, wob: 0 });
    }
  });
}
function ema(tt) {
  if (!at(tt, EMA0)) return;
  const kt = kOf(tt, T_TURN);
  if (kt > 2) return;
  const k = kOf(tt, EMA0);
  const drop = k < 5 ? [-460, -150, 24, -9, 3][k] : 0;
  let rot = k < 5 || kt >= 0 ? 0 : 0.035 * Math.exp(-(k - 5) / 4) * Math.cos((k - 5) * 1.3);
  KIZAMI.forEach((t, i) => { const q = kOf(tt, t); if (q === 0) rot += (i % 2 ? -1 : 1) * 0.012 * (1 + i * 0.4); });
  const P = emaPts(), pivot = [EMA.x, IMG.y0 - 40];
  MK.save(); MK.translate(pivot[0], pivot[1]); MK.rotate(rot); MK.translate(-pivot[0], -pivot[1]); MK.translate(0, drop);
  // cord from above the frame to the apex (twisted Prussian blue with sumi ticks); on the strike it snaps and flies up
  const cTop = [EMA.x, IMG.y0 - 60 - drop], cBot = [P.apex[0], kt < 0 ? P.apex[1] + 6 : P.apex[1] - [60, 170, 290][kt]];
  if (cBot[1] > cTop[1] + 10) {
    MK.carve([cTop, cBot], { w: 7, pig: 'bero', d: 0.95, id: 'cord', taper: kt < 0 ? false : [0, 0.25], tip: 0.3, wob: 0.02 });
    for (let yy = cTop[1] + 6; yy < cBot[1] - 4; yy += 11) MK.carve([[EMA.x - 3, yy], [EMA.x + 3, yy + 6]], { w: 1.3, id: 'ct' + Math.round(yy), taper: false });
  }
  if (kt < 0) plaque(tt, true);
  else SHARDS.forEach((s, i) => {          // the plaque bursts along the cracks: shards fly off and fall
    const d = [10, 78, 170][kt] * s.v, fall = [0, 16, 70][kt], sp = [0.04, 0.3, 0.75][kt] * s.spin;
    MK.save();
    MK.translate(Math.cos(s.mid) * d, Math.sin(s.mid) * d + fall);
    MK.translate(HIT[0], HIT[1]); MK.rotate(sp); MK.scale([1, 0.96, 0.86][kt]); MK.translate(-HIT[0], -HIT[1]);
    MK.pushClip(s.wedge); plaque(tt, false); MK.popClip();
    MK.restore();
  });
  MK.restore();
}

// ---------- the Great Wave (wave layer) ----------
// Final pose in world px, Hokusai's composition: the wave rises on the left, its hood overhangs to the right, claws of
// foam reach down toward the small Fuji in the trough. Before the turn it grows from the bottom-left corner (scale about
// W_ANCHOR); on the turn it lands oversized (1.13) and settles, the claws shoot out and settle, three long claws lunge
// at the plaque on the impact drawing.
const W_ANCHOR = [-940, 540];
let WAVE = null;
// a polyline resampled to n points at equal arc length
function evenPts(P, n) {
  const L = [0]; for (let i = 1; i < P.length; i++) L.push(L[i - 1] + Math.hypot(P[i][0] - P[i - 1][0], P[i][1] - P[i - 1][1]));
  const out = [], T = L[L.length - 1]; let j = 0;
  for (let i = 0; i < n; i++) {
    const s = T * i / (n - 1); while (j < L.length - 2 && L[j + 1] < s) j++;
    const k = (s - L[j]) / ((L[j + 1] - L[j]) || 1); out.push([K.lerp(P[j][0], P[j + 1][0], k), K.lerp(P[j][1], P[j + 1][1], k)]);
  }
  return out;
}
function prepWave() {
  const back = [[-960, 400], [-890, 270], [-815, 135], [-738, 2], [-655, -128], [-568, -238], [-478, -318], [-392, -358]];
  const top = [[-392, -358], [-312, -356], [-246, -330], [-196, -286], [-166, -232], [-160, -180], [-176, -138], [-212, -112]];
  const front = [[-212, -112], [-252, -104], [-300, -82], [-350, -40], [-392, 22], [-420, 96], [-430, 176], [-424, 260], [-404, 344], [-378, 430], [-352, 560]];
  const outer = PEN.spline(back.concat(top.slice(1)), 10);          // back + hood, bottom-left -> lip tip
  const inner = PEN.spline(front, 10);                              // the face under the hood, lip tip -> bottom
  const body = outer.concat(inner.slice(1)).concat([[-352, 580], [-980, 580]]);
  const nO = outer.length;
  // foam crest along the outer contour (from the back's middle to the lip tip), 16 -> 64 px INTO the body, the inner
  // edge scalloped like boiling foam (offsetLine: positive = into the body for this walking direction)
  const crest = MK.resample(outer.slice(Math.round(nO * 0.3)), 6);
  const inEdge = offsetLine(crest, u => (16 + 48 * Math.pow(u, 1.3)) * (1 + 0.34 * Math.abs(Math.sin(u * 46))));
  const foam = crest.concat(inEdge.slice().reverse());
  // body lines: blends between the outer contour (foot -> crest -> lip) and the front face (bottom -> lip): they rise
  // from the foot and wrap over into the curl, converging at the lip, as the lines of the Great Wave do
  const M = 160, Op = evenPts(outer, M), Fp = evenPts(inner.slice().reverse(), M), flow = [];
  for (const kk of [0.1, 0.19, 0.28, 0.38, 0.48, 0.58, 0.68, 0.78, 0.88]) {
    const line = [];
    for (let i = Math.round(M * 0.03); i < Math.round(M * 0.94); i++) {
      const u = i / (M - 1), wv = 6 * Math.sin(u * 19 + kk * 11);
      line.push([K.lerp(Op[i][0], Fp[i][0], kk) + wv * 0.4, K.lerp(Op[i][1], Fp[i][1], kk) + wv]);
    }
    flow.push(line);
  }
  // claws hanging from the hood: from pointing up-right at the crest to pointing down-left at the lip; each a long shaft
  // with a hooked tip (clockwise) and talons on its convex side
  const lip = MK.resample(PEN.spline(top, 12), 4), nL = lip.length, claws = [];
  [[0.05, -0.7, 96, 2.0], [0.16, -0.38, 128, 2.1], [0.28, -0.05, 160, 2.2], [0.4, 0.3, 182, 2.3], [0.52, 0.66, 190, 2.4],
    [0.63, 1.0, 178, 2.4], [0.74, 1.32, 156, 2.3], [0.85, 1.66, 128, 2.2], [0.95, 2.02, 100, 2.1]]
    .forEach(([u, a0, len, turn], i) => claws.push({ b: lip[Math.round(u * (nL - 1))], a0, len, turn, w0: 30 - i * 0.9, sub: 3 }));
  // small fingers boiling over the back crest
  const nC = crest.length;
  for (let i = 0; i < 10; i++) {
    const j = Math.round((0.05 + i * 0.058) * (nC - 1)), b = crest[j], pa = crest[Math.max(0, j - 2)], pb = crest[Math.min(nC - 1, j + 2)];
    const tang = Math.atan2(pb[1] - pa[1], pb[0] - pa[0]);
    claws.push({ b, a0: tang - 1.2, len: 34 + 16 * (i % 3), turn: 1.9, w0: 13, sub: 1, small: true });
  }
  const r = K.rngOf('spray'), spray = [];
  for (let i = 0; i < 110; i++) {
    const a = -1.5 + r() * 3.1, dist = 60 + Math.pow(r(), 0.8) * 320, rad = 1.8 + Math.pow(r(), 2.4) * 5.2;
    spray.push({ x: -212 + Math.cos(a) * dist * 1.05, y: -150 + Math.sin(a) * dist * 0.8, r: rad, v: 0.5 + r() * 0.9, keep: r() < 0.5, ph: r() * 6.28 });
  }
  WAVE = { outer, inner, body, foam, crest, claws, spray, flow, nO, lipTip: top[top.length - 1] };
}
// one claw: the turn is spent mostly near the tip (cumulative turn ~ u^3.2) -> a straight shaft and a hooked end;
// width tapers; talons (sub-claws) grow from the convex side
function clawPolys(c, lenK, out) {
  if (lenK <= 0.02) return;
  const L = c.len * lenK, n = 24, pts = [], T = c.turn == null ? 2.2 : c.turn, cum = u => Math.pow(u, 3.2);
  let x = c.b[0], y = c.b[1], a = c.a0;
  for (let i = 0; i <= n; i++) { pts.push([x, y, a]); const s = L / n; a += T * (cum((i + 1) / n) - cum(i / n)); x += Math.cos(a) * s; y += Math.sin(a) * s; }
  const lft = [], rgt = [];
  for (let i = 0; i <= n; i++) {
    const u = i / n, ta = pts[i][2], tx = Math.cos(ta), ty = Math.sin(ta);
    const w = c.w0 * Math.pow(1 - u, 0.75) * (1 + 0.18 * Math.sin(u * Math.PI)) / 2 + 0.7;
    lft.push([pts[i][0] - ty * w, pts[i][1] + tx * w]); rgt.push([pts[i][0] + ty * w, pts[i][1] - tx * w]);
  }
  out.push(lft.concat(rgt.reverse()));
  if (c.sub) for (let k = 0; k < c.sub; k++) {
    const i = Math.round(n * (0.4 + k * 0.17)), p = pts[i];
    clawPolys({ b: [p[0], p[1]], a0: p[2] - 0.95, len: c.len * (0.36 - k * 0.07), turn: T * 1.05, w0: c.w0 * 0.42, sub: 0 }, lenK, out);
  }
}
function waveGrowth(tt) {
  const k = kOf(tt, T_TURN);
  if (k < -4) return null;
  if (k < 0) return { g: [0.16, 0.26, 0.38, 0.52][k + 4], c: 0, k };
  return { g: [1.13, 0.95, 1.03][k] || 1, c: [1.18, 0.92, 1.04][k] || 1, k };
}
// foam outline trick: stroke every shape thick on the key block, then knock all interiors -> only the outline of the
// union stays (no seams where a claw grows out of the foam band)
function foamShapes(shapes, w, id) {
  shapes.forEach((s, i) => MK.carveShape(s, { w, id: id + i, wob: 0.03 }));
  for (const s of shapes) MK.knock(s);
}
function wave(tt) {
  const G = waveGrowth(tt); if (!G) return;
  const W0 = WAVE;
  MK.save(); MK.translate(W_ANCHOR[0], W_ANCHOR[1]); MK.scale(G.g); MK.translate(-W_ANCHOR[0], -W_ANCHOR[1]);
  const bodyPath = MK.path(W0.body), bb = MK.boxOf(W0.body, 4);
  MK.knock(W0.body);
  MK.bokashi(W0.body, 'bero', -900, 440, 0.5, -440, -260, 1.0);
  // stripes between the body lines alternate in depth (indigo overprint), and the hollow under the hood is dark
  for (let k = 0; k + 1 < W0.flow.length; k += 2) {
    const band = W0.flow[k].concat(W0.flow[k + 1].slice().reverse());
    MK.paint('ai', 0.3 + 0.03 * k, c => { c.save(); c.clip(bodyPath); c.fill(MK.path(band)); c.restore(); }, bb);
  }
  MK.bokashi(W0.body, 'ai', -240, -120, 0.66, -440, 120, 0.0);
  // body lines: paper veins + a sumi hairline beside each, fading toward the foot
  W0.flow.forEach((f, i) => {
    MK.knock(c => { c.save(); c.clip(bodyPath); c.lineCap = 'round'; c.lineJoin = 'round'; for (let j = 1; j < f.length; j++) { const u = j / f.length; c.lineWidth = (0.6 + 2.8 * Math.min(1, u * 1.6)) * (1 - 0.04 * i); c.beginPath(); c.moveTo(f[j - 1][0], f[j - 1][1]); c.lineTo(f[j][0], f[j][1]); c.stroke(); } c.restore(); }, bb);
    const hair = offsetLine(f, 4.2);
    MK.paint('sumi', 0.8, c => { c.save(); c.clip(bodyPath); c.lineWidth = 1.2; c.lineJoin = 'round'; c.beginPath(); c.moveTo(hair[0][0], hair[0][1]); for (const q of hair) c.lineTo(q[0], q[1]); c.stroke(); c.restore(); }, bb);
  });
  MK.carve(W0.inner.slice(0, Math.round(W0.inner.length * 0.85)), { w: 3.4, id: 'face', taper: [0.04, 0.3], tip: 0.25 });
  // foam + claws (+ the lunge at the plaque on the impact drawings)
  const shapes = [W0.foam];
  for (const c of W0.claws) clawPolys(c, c.small ? Math.min(1, 0.45 + G.c) : G.c, shapes);
  if (G.k >= 0 && G.k <= 1) {
    const g = G.g, tgt = [W_ANCHOR[0] + (HIT[0] - W_ANCHOR[0]) / g, W_ANCHOR[1] + (HIT[1] - W_ANCHOR[1]) / g], lt = W0.lipTip;
    const dist = Math.hypot(tgt[0] - lt[0], tgt[1] - lt[1]), ang = Math.atan2(tgt[1] - lt[1], tgt[0] - lt[0]);
    [[-0.17, 0.92, -26], [0.0, 1.04, 0], [0.19, 0.88, 22]].forEach(([da, lk, off]) => clawPolys({ b: [lt[0] + Math.sin(ang) * off * 0.4, lt[1] - Math.cos(ang) * off * 0.4 + 18], a0: ang + da - 0.12, len: dist * lk * (G.k ? 0.55 : 1), turn: 0.9, w0: 38, sub: 3 }, 1, shapes));
  }
  foamShapes(shapes, 5.4, 'fo');
  MK.paint('bero', 1, c => { const g = c.createLinearGradient(-620, -200, -330, -60); g.addColorStop(0, 'rgba(0,0,0,0)'); g.addColorStop(1, 'rgba(0,0,0,0.2)'); c.fillStyle = g; c.fill(MK.path(W0.foam)); }, MK.boxOf(W0.foam, 2));
  MK.carve(W0.outer.slice(0, Math.round(W0.nO * 0.32)), { w: 3.6, id: 'back', taper: [0.04, 0.1] });
  MK.restore();
  // spray: paper drops with a sumi rim; on the impact they fly out, the kept ones freeze in mid-air (the print's spray);
  // a burst of drops at the plaque on the strike
  if (at(tt, T_TURN)) {
    const k = kOf(tt, T_TURN), dots = [];
    for (const s of W0.spray) {
      if (!s.keep && k > 5) continue;
      const fly = s.keep ? 1 - Math.exp(-k / 1.5) : k / 3;
      const dx = (s.x + 212) * 0.4 * fly * s.v, dy = (s.y + 150) * 0.4 * fly * s.v + (s.keep ? 0 : 12 * k * k);
      const rr = s.r * (s.keep ? 1 : Math.max(0, 1 - k / 6)) * (k === 0 ? 1.3 : 1);
      if (rr >= 1) dots.push(ell(s.x + dx, s.y + dy, rr, rr * 0.9, s.ph, 18));
    }
    if (k <= 3) {
      const rb = K.rngOf('burst');
      for (let i = 0; i < 42; i++) {
        const a = rb() * 6.2832, v = 60 + rb() * 260, rad = (2 + rb() * 6) * (1 - k * 0.22);
        dots.push(ell(HIT[0] + Math.cos(a) * v * (0.35 + k * 0.42), HIT[1] + Math.sin(a) * v * 0.7 * (0.35 + k * 0.42) + 9 * k * k, rad, rad * 0.9, a, 18));
      }
    }
    foamShapes(dots, 2.6, 'sp');
  }
}

// ---------- the hero (hero layer) ----------
function heroPose(tt) {
  const k = kOf(tt, WAVE0), waving = at(tt, WAVE0) && !at(tt, MIE);
  const up = E.outBack(inv(WAVE0, WAVE0 + D(2), tt));
  const swing = waving ? Math.sin(k / 6 * Math.PI * 2) * 0.35 : 0;
  const blink = [PASS.ai + D(4), WAVE0 + D(7)].some(b => Math.abs(kOf(tt, b)) === 0) ? 1 : 0;
  if (at(tt, MIE)) {
    const sq = settle(MIE, tt);
    return { x: HERO.x, y: HERO.y, s: HERO.s, id: 'hero', armR: { sh: -1.05, el: -0.65 }, armL: { sh: -2.55, el: 0.5 }, spatAng: 0.34,
      shape: 'grin', mouth: 0.35, brow: 0.85, look: [0, 0.05], squash: sq == null ? 0 : -0.06 * sq, lean: 0.03 };
  }
  const alive = at(tt, PASS.ai);
  return {
    x: HERO.x, y: HERO.y, s: HERO.s, id: 'hero', blink,
    armR: { sh: lerp(-0.25, -1.0, up) + swing, el: lerp(-0.3, -0.5, up) - swing * 0.5 }, spatAng: 0.12 + swing * 0.5,
    shape: alive ? 'grin' : 'smile', mouth: alive ? 0.22 : 0, look: alive ? [0.25, -0.05] : [0, 0], brow: alive ? 0.5 : 0.2,
  };
}
function hero(tt) {
  if (!at(tt, HERO_KEY)) return;
  HERO_U.draw(heroPose(tt));
}

// ---------- cartouches, signature, seal (top layer) ----------
function seriesBox(kk) {
  const s = lerp(1, SER.k1, kk), size = SER.size * s, gap = SER.gap * s, col = SER.col * s, pad = 34 * s, side = 22 * s;
  const h1 = BF.colHeight('МУЛЬТИК', size, gap);
  const x0 = SER.x0, y0 = SER.y0, x1 = x0 + 2 * col + 2 * side + 10 * s, y1 = y0 + h1 + 2 * pad;
  return { s, size, gap, col, pad, side, x0, y0, x1, y1 };
}
function frameLines(x0, y0, x1, y1, s, id) {
  MK.carveShape(R(x0, y0, x1, y1), { w: 4.6 * Math.max(0.75, s), id: id + 'o', taper: false, wob: 0.04 });
  const i = 9 * Math.max(0.7, s);
  MK.carveShape(R(x0 + i, y0 + i, x1 - i, y1 - i), { w: 1.7, id: id + 'i', taper: false, wob: 0.06 });
}
function seriesCartouche(tt) {
  const kk = E.ioC(inv(SHRINK0, SHRINK1, tt)), B = seriesBox(kk);
  const box = R(B.x0, B.y0, B.x1, B.y1);
  MK.knock(box);
  // ground: pale Prussian blue (printed with the blue pass); the series keeps its cool aizuri identity to the end
  if (at(tt, BERO0)) {
    MK.fill(box, { bero: 0.17 });
    if (!at(tt, BERO1)) MK.revealBlock('bero', MK.baren([IMG.x0 - 20, IMG.y0 - 20, IMG.x1 + 20, IMG.y1 + 20], inv(BERO0, BERO1, tt), { dir: 'right', sh: 300, ov: 0.62 }));
  }
  frameLines(B.x0, B.y0, B.x1, B.y1, B.s, 'ser');
  const cx1 = B.x0 + B.side + B.col / 2 + 2 * B.s, cx2 = cx1 + B.col + 6 * B.s;
  MK.carve([[cx1 + B.col / 2 + 3 * B.s, B.y0 + B.pad * 0.6], [cx1 + B.col / 2 + 3 * B.s, B.y1 - B.pad * 0.6]], { w: 1.5, id: 'serdiv', taper: false });
  const revealT = at(tt, TITLE1) ? null : MK.baren([B.x0, B.y0, B.x1, B.y1], inv(TITLE0, TITLE1, tt), { dir: 'down', sh: 96 * B.s, ov: 0.62 });
  const letters = new Path2D();
  for (const [str, cx] of [['МУЛЬТИК', cx1], ['КОДОМ', cx2]]) for (const g of BF.column(str, cx, B.y0 + B.pad, B.size, B.gap, 'ser' + str)) for (const p of g.polys) letters.addPath(MK.path(p));
  MK.paint('sumi', 1, c => c.fill(letters), [B.x0, B.y0, B.x1, B.y1], revealT);
}
function postCartouche(tt) {
  if (!at(tt, CART0)) return;
  const f = settle(CART0, tt) || 0, size = POST.size, gap = POST.gap, h = BF.colHeight('УКИЁ-Э', size, gap);
  const w = 104 * size / 100 + 64, x0 = POST.cx - w / 2, x1 = POST.cx + w / 2, y0 = POST.y0, y1 = y0 + h + 72;
  MK.save(); MK.translate(-10 * f, -14 * f);
  const box = R(x0, y0, x1, y1);
  MK.knock(box);
  MK.fill(box, { odo: 0.42 });
  MK.bokashi(box, 'odo', 0, y0, 0.0, 0, y1, 0.22);
  frameLines(x0, y0, x1, y1, 1, 'post');
  const rev = at(tt, CART_REV1) ? null : MK.baren([x0, y0, x1, y1], inv(CART0 + D(1), CART_REV1, tt), { dir: 'down', sh: 110, ov: 0.62 });
  if (at(tt, CART0 + D(1))) {
    const letters = new Path2D();
    for (const g of BF.column('УКИЁ-Э', POST.cx, y0 + 36, size, gap, 'post')) for (const p of g.polys) letters.addPath(MK.path(p));
    MK.paint('sumi', 1, c => c.fill(letters), [x0, y0, x1, y1], rev);
  }
  MK.restore();
}
function signature(tt) {
  if (!at(tt, SIG0)) return;
  const f = settle(SIG0, tt) || 0, l1 = 'code-cartoon', l2 = 'ExampleProduct', size = SIG.size;
  const wmax = Math.max(MK.measure(l1, size, "'Sig'"), MK.measure(l2, size, "'Sig'"));
  const x0 = SIG.x0, x1 = x0 + wmax + 70, y0 = SIG.y0, y1 = SIG.y1;
  MK.save(); MK.translate(-12 * f, -10 * f);
  const box = R(x0, y0, x1, y1);
  MK.knock(box);
  MK.fill(box, { odo: 0.16 });
  frameLines(x0, y0, x1, y1, 0.8, 'sig');
  const rev = at(tt, SIG_REV1) ? null : MK.baren([x0, y0, x1, y1], inv(SIG0, SIG_REV1, tt), { dir: 'right', sh: 120, ov: 0.62 });
  MK.paint('sumi', 1, c => { c.font = size + "px 'Sig'"; c.textBaseline = 'alphabetic'; c.fillText(l1, x0 + 35, y0 + 22 + 0.77 * size); c.fillText(l2, x0 + 35, y1 - 24); }, [x0, y0, x1, y1], rev);
  MK.restore();
}
function seal(tt) {
  if (!at(tt, HANKO)) return;
  const k = kOf(tt, HANKO), sc = [1.32, 0.96][k] || 1, s = SEAL.s;
  MK.save(); MK.translate(SEAL.x, SEAL.y); MK.rotate(-0.045); MK.scale(sc);
  const r = K.rngOf('seal'), edge = [];
  for (let i = 0; i < 64; i++) {             // a hand-cut square with a slightly bitten edge
    const side = Math.floor(i / 16), u = (i % 16) / 16, h = s / 2, j = (r() - 0.5) * 3.2;
    const pts = [[-h + u * s, -h + j], [h + j, -h + u * s], [h - u * s, h + j], [-h + j, h - u * s]];
    edge.push(pts[side]);
  }
  MK.knock(edge);
  MK.fill(edge, { shu: 1 });
  // white letters cut into the seal (shiro-moji): «V» over «A», blocky seal-script strokes
  const st = (pts, w) => MK.knock(c => { c.lineWidth = w; c.lineCap = 'square'; c.lineJoin = 'miter'; c.beginPath(); c.moveTo(pts[0][0], pts[0][1]); for (const q of pts) c.lineTo(q[0], q[1]); c.stroke(); }, [-s, -s, s, s]);
  st([[-40, -32], [-22, 32], [-4, -32]], 10);                                   // V
  st([[4, 32], [22, -32], [40, 32]], 10); st([[12, 10], [32, 10]], 8);            // A
  MK.knock(c => { c.lineWidth = 4; c.strokeRect(-s / 2 + 8, -s / 2 + 8, s - 16, s - 16); }, [-s, -s, s, s]);
  MK.restore();
}
function topLayer(tt) {
  // margin: the washi around the image is blank (knocked first: it hides every layer below, not the top items)
  MK.knock(c => { const p = new Path2D(); p.rect(-1100, -700, 2200, 1400); p.rect(IMG.x0, IMG.y0, IMG.x1 - IMG.x0, IMG.y1 - IMG.y0); c.fill(p, 'evenodd'); });
  MK.carveShape(R(IMG.x0, IMG.y0, IMG.x1, IMG.y1), { w: 4.2, id: 'border', taper: false, wob: 0.05 });
  seriesCartouche(tt);
  postCartouche(tt);
  signature(tt);
  seal(tt);
}

// ---------- the frame ----------
function regOf(tt, d) {
  const amp = at(tt, T_S4) ? 0.72 : 1.3;
  return (layer, pig) => {
    if (pig === 'sumi') return [0, 0];
    let [dx, dy] = MK.reg(layer, pig, d, amp);
    if (layer === 'hero' && PASS[pig] != null) { const f = settle(PASS[pig], tt); if (f) { dx += LANDV[pig][0] * f; dy += LANDV[pig][1] * f; } }
    if (layer === 'page' && (pig === 'odo' || pig === 'shu')) { const f = settle(T_TURN, tt); if (f) { dx += (pig === 'odo' ? 10 : -9) * f; dy += (pig === 'odo' ? -7 : 6) * f; } }
    return [dx, dy];
  };
}
function showOf(tt) {
  return (layer, pig) => {
    if (layer === 'hero' && PASS[pig] != null) return at(tt, PASS[pig]);
    return true;
  };
}
function frame(tt, d) {
  MK.begin(camAt(tt));
  MK.layer('page'); page(tt);
  MK.layer('ema'); ema(tt);
  MK.layer('wave'); wave(tt);
  MK.layer('hero'); hero(tt);
  MK.layer('top'); topLayer(tt);
  MK.composite(ctx, { reg: regOf(tt, d), show: showOf(tt) });
}

// ---------- scene table: names must match TIMING.scenes; one continuous sheet, so all four draw the same frame ----------
const SCENES = { s1_title: frame, s2_code: frame, s3_turn: frame, s4_poster: frame };
let LAST_D = null;
window.frameKey = t => Math.floor(t * 12 + 1e-6);       // the picture changes only on drawings (on twos)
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
