// scenes.js — «Одна красная нить»: the whole 10 s story is ONE continuous red thread pulled by a needle.
// Beats (brief): 0-2.4 the thread writes «Мультик кодом» in one cursive line (first frame already has thread on the sheet);
// 2.4-4.4 the same thread draws a terminal card and underlines `hero.wave()` while it is typed (graphite type);
// 4.4 THE TURN: the thread pulls tight (slack snaps straight, a pulse runs along the whole line), the needle shoots off and
// draws the egg-Socrates in one sweep; the arm (a piece of the thread) waves on twos until 7.0 while the thread runs on
// from the hand and writes «Красная нить»; 7.0-10.0 static poster (wide shot: the whole story on one line).
// Mechanics: the path is a list of segments resampled to one step; draw-on = visible REST length L(tt) (each segment owns
// a time window); deformations (snap, wave, rope ripple) move already-drawn points but never change the parametrisation.
// Everything is a function of tt = K.twos(t) (12 drawings/s); boil seeds from pen.d; no Math.random.
'use strict';
const { clamp, lerp, inv, E, tw } = K;
let pen;
const CUES = [];
window.CUES = CUES;
// on twos an event at t is seen at ceil(t*12)/12: the sound goes there too (pitfalls 66)
const cue = (t, k, g = 1, extra) => CUES.push(Object.assign({ t: +(Math.ceil(t * 12 - 1e-6) / 12).toFixed(3), k, g }, extra || {}));

const PALT = { name: 'thread', paper: '#F4EEE2', line: '#34302C', guide: '#B8B0A4' };
const GRAPH = '#34302C';
const TURN = TIMING.turn.t, POSTER = TIMING.duration - TIMING.tail;      // 4.4, 7.0
const STEP = 3;                                                         // resample step of the thread, world units

// ---------- layout (world units; 16:9) ----------
const H1 = 72, TITLE = { x: -900, y: -470 };
const CARD = { x: -900, y: -250, w: 800, h: 210, r: 26 };
const CODE = { str: 'hero.wave()', size: 100, x: -812, y: -96 };
const HERO = { x: 280, y: 480, s: 1.75 };
const H2 = 85, POST = { x: 770, y: 110 };
const CREDIT = { str: 'code-cartoon · ExampleProduct', size: 64 };

// ---------- time windows ----------
const T = {
  title: [-1.0, 2.28], c1: [2.28, 2.58], card: [2.58, 3.10], chev: [3.10, 3.26], under: [3.30, 4.14],
  knot: [4.14, 4.30], ant: [4.20, TURN], pulse: [TURN, TURN + 0.18], sweep: [4.56, 4.66], hero: [4.66, 5.34], arm: [5.34, 5.48],
  rope: [5.50, 5.62], poster: [5.62, 6.64], tail: [6.64, 6.90], credit: [6.36, 6.86], wave: [5.44, 6.62],
};

// ---------- the egg-Socrates outline (SVG 512 box of engine/hero_egg.js; origin between the feet) ----------
const D_OUTER = 'M 150 200 Q 130 175 145 145 Q 158 122 188 110 Q 215 100 245 105 Q 275 100 305 108 Q 332 117 350 138 Q 365 158 360 188 Q 372 215 365 240 Q 372 280 360 320 Q 345 360 320 385 Q 290 405 256 405 Q 222 405 195 388 Q 168 368 155 335 Q 142 305 148 270 Q 138 240 150 200 Z';
const HW = ([x, y]) => [HERO.x + (x - 256) * HERO.s, HERO.y + (y - 430) * HERO.s];
let BOUNCE = 0;                                                       // set per frame: vertical squash of the hero about its feet
const BNC = p => [p[0], HERO.y + (p[1] - HERO.y) * (1 + BOUNCE)];
const ring = (cx, cy, r, a0, turns, n) => { const P = []; for (let i = 0; i <= n; i++) { const a = a0 + turns * 2 * Math.PI * i / n; P.push([cx + Math.cos(a) * r, cy + Math.sin(a) * r]); } return P; };
function joinTo(out, ctrl, step = 1.2) { const C = [out[out.length - 1]].concat(ctrl); CURSIVE.crc(C, step).slice(1).forEach(p => out.push(p)); }
// One-line order (no stroke crosses the face): outline -> overlap up the left edge -> left temple -> left lens (1.5 turns)
// -> pupil on its right side -> bridge -> right lens -> pupil on its right side (both look right, at the slogan) ->
// right temple -> overlap up the right edge -> laurel of leaf-lenses right to left -> overlap down the left edge ->
// a wide smile from cheek to cheek -> overlap down the right edge -> the arm. Overlaps retrace the outline: one-line
// drawers hide connections inside lines that already exist.
function heroLocal() {
  const out = [], wt = [];
  const outer = PEN.svgPts(D_OUTER, 1.5), N = outer.length - 1;
  const near = (x, y, from = 0, to = N) => { let b = from, bd = 1e9; for (let i = from; i <= to; i++) { const d = Math.hypot(outer[i][0] - x, outer[i][1] - y); if (d < bd) { bd = d; b = i; } } return b; };
  const W = (k) => { while (wt.length < out.length) wt.push(k); };
  const run = (a, b) => { W(1); if (a <= b) for (let i = a + 1; i <= b; i++) out.push(outer[i]); else for (let i = a - 1; i >= b; i--) out.push(outer[i]); W(0.3); };
  const half = Math.round(N / 2);
  const iLt = near(142, 187, 0, half), iRtop = near(358, 152, 0, N), iRt = near(360, 188, 0, N), iRsh = near(362, 300, 0, N);
  const iLtop = near(146, 152, 0, half);
  // 1) the egg counter-clockwise from the left temple point: down the left side, bottom, up the right, over the top
  out.push(outer[iLt]); run(iLt, 0); run(N, iLt); wt.fill(1);
  joinTo(out, [[160, 190], [181, 195]]);                                                  // 2) left temple
  ring(213, 195, 32, Math.PI, 1.5, 120).slice(1).forEach(p => out.push(p));             // left lens, ends at its right point
  joinTo(out, [[236, 197], [229, 203]]);
  ring(225, 200, 6.5, 0, 1, 24).slice(1).forEach(p => out.push(p));                     // pupil on the right side (looks right)
  // 3) bridge -> nose down -> a laughing «D» mouth -> back up the nose -> bridge
  joinTo(out, [[240, 194], [245, 191], [256, 187], [255, 204], [251, 228], [250, 240], [258, 246], [244, 252], [228, 260], [236, 280], [256, 290], [276, 280], [284, 260],
    [268, 253], [257, 247], [252, 230], [255, 205], [258, 188], [267, 191]]);
  ring(299, 195, 32, Math.PI, 1.5, 120).slice(1).forEach(p => out.push(p));             // 4) right lens
  joinTo(out, [[322, 197], [315, 203]]);
  ring(311, 200, 6.5, 0, 1, 24).slice(1).forEach(p => out.push(p));                     // pupil
  joinTo(out, [[326, 194], [331, 191], [346, 189], outer[iRt]]);                         // right temple -> the edge
  run(iRt, iRtop);                                                                        // overlap up the right edge
  // 5) laurel: out along the arc with leaves outward, back along it with leaves inward (a double-row wreath)
  const A0 = outer[iRtop], A1 = outer[iLtop], CTL = [256, 52];
  const q = u => [(1 - u) * (1 - u) * A0[0] + 2 * (1 - u) * u * CTL[0] + u * u * A1[0], (1 - u) * (1 - u) * A0[1] + 2 * (1 - u) * u * CTL[1] + u * u * A1[1]];
  const leafRow = (n, inward, rev) => {
    const ctl = [];
    for (let j = 0; j < n; j++) {
      const k = rev ? n - 1 - j : j, u = (k + 0.5) / n, b = q(u), b2 = q(u + 0.01), b1 = q(u - 0.01);
      let tx = b2[0] - b1[0], ty = b2[1] - b1[1]; const tl = Math.hypot(tx, ty); tx /= tl; ty /= tl;
      let nx = -ty, ny = tx; if ((nx * (b[0] - 256) + ny * (b[1] - 260) < 0) !== inward) { nx = -nx; ny = -ny; }
      const tilt = (u - 0.5) * (inward ? -0.7 : 0.9), dx = nx * Math.cos(tilt) - ny * Math.sin(tilt), dy = nx * Math.sin(tilt) + ny * Math.cos(tilt);
      const len = (inward ? 17 : 25) + 4 * Math.sin(k * 2.1), wd = inward ? 5 : 6.5, px = -dy, py = dx;
      const pre = q(u + (rev ? 1 : -1) * 0.5 / n * 0.55);
      ctl.push(pre, [b[0] + dx * len * 0.45 + px * wd, b[1] + dy * len * 0.45 + py * wd], [b[0] + dx * len, b[1] + dy * len], [b[0] + dx * len * 0.45 - px * wd, b[1] + dy * len * 0.45 - py * wd], b);
    }
    return ctl;
  };
  joinTo(out, leafRow(7, false, false).concat([A1]), 1.0);
  joinTo(out, leafRow(5, true, true).concat([A0]), 1.0);
  run(iRtop, iRsh);                                                                       // 6) overlap down to the shoulder
  W(1); out.wt = wt;
  return out;
}
// the arm: a piece of the thread from the shoulder; pose = {sh, el} in radians; ends with a hand loop (1.5 turns)
const SHOULDER = [362, 300];
function armLocal(pose) {
  const l1 = 80, l2 = 72, r = 15;
  const S = SHOULDER, el = [S[0] + Math.cos(pose.sh) * l1, S[1] + Math.sin(pose.sh) * l1];
  const a2 = pose.sh + pose.el, wr = [el[0] + Math.cos(a2) * l2, el[1] + Math.sin(a2) * l2];
  const pts = CURSIVE.crc([S, [lerp(S[0], el[0], 0.5) - Math.sin(pose.sh) * 3, lerp(S[1], el[1], 0.5) + Math.cos(pose.sh) * 3], el, [lerp(el[0], wr[0], 0.5), lerp(el[1], wr[1], 0.5)], wr], 1.2);
  const cx = wr[0] + Math.cos(a2) * r, cy = wr[1] + Math.sin(a2) * r, a0 = a2 + Math.PI;
  ring(cx, cy, r, a0, 1.5, 60).slice(1).forEach(p => pts.push(p));
  pts.hand = [cx, cy];
  return pts;
}
// exactly n points along a polyline by arc-length fraction (dynamic pieces keep their point count)
function toN(pts, n) { const R = THREAD.resample(pts, Math.max(0.2, PEN.polyLen(pts) / (n - 1) * 0.999)); const P = R.P.slice(0, n); while (P.length < n) P.push(P[P.length - 1].slice()); return P; }

// ---------- path assembly ----------
let SEG = [], ALLP = [], ALLS = [], GRP = [], SEGOF = [];
const segBy = {};
function addSeg(name, pts, win, grp, kind = 'static', ease = E.lin) {
  const prev = SEG[SEG.length - 1];
  const wt0 = pts.wt;
  if (prev) pts = [ALLP[ALLP.length - 1].slice()].concat(pts.slice(1));     // the end of one beat IS the start of the next
  if (wt0) pts.wt = wt0;
  const R = THREAD.resample(pts, STEP);
  const S0 = prev ? prev.S0 + prev.len : 0, i0 = prev ? ALLP.length - 1 : 0;
  const g = { name, i0, i1: i0 + R.P.length - 1, S0, len: R.S[R.S.length - 1], t0: win[0], t1: win[1], grp, kind, ease, rest: R.P };
  if (pts.wt) {                                    // speed weights: effective length E(s) = integral of w ds (retraces run faster)
    const cs = [0], ce = [0];
    for (let i = 1; i < pts.length; i++) { const d = Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]); cs.push(cs[i - 1] + d); ce.push(ce[i - 1] + d * (pts.wt[i] == null ? 1 : pts.wt[i])); }
    let j = 0; g.E = R.S.map(sv => { while (j < cs.length - 2 && cs[j + 1] < sv) j++; const f = cs[j + 1] > cs[j] ? (sv - cs[j]) / (cs[j + 1] - cs[j]) : 0; return ce[j] + (ce[j + 1] - ce[j]) * clamp(f); });
    g.Etot = g.E[g.E.length - 1]; g.RS = R.S;
  }
  R.P.forEach((p, k) => { if (prev && k === 0) return; ALLP.push(p); ALLS.push(S0 + R.S[k]); GRP.push(grp); SEGOF.push(SEG.length); });
  SEG.push(g); segBy[name] = g;
  return g;
}
const visLen = tt => {
  let L = 0;
  for (const g of SEG) {
    if (tt >= g.t1) { L = g.S0 + g.len; continue; }
    if (tt <= g.t0) return L;
    const f = g.ease(inv(g.t0, g.t1, tt));
    if (!g.E) return g.S0 + g.len * f;
    const e = f * g.Etot; let k = 0; while (k < g.E.length - 2 && g.E[k + 1] < e) k++;
    const u = g.E[k + 1] > g.E[k] ? (e - g.E[k]) / (g.E[k + 1] - g.E[k]) : 0;
    return g.S0 + g.RS[k] + (g.RS[k + 1] - g.RS[k]) * clamp(u);
  }
  return L;
};
const timeAtLen = L => { let a = -1, b = TIMING.duration; for (let k = 0; k < 40; k++) { const m = (a + b) / 2; if (visLen(m) < L) a = m; else b = m; } return b; };
const timeAtPoint = (name, k) => timeAtLen(segBy[name].S0 + (k == null ? segBy[name].len : k));

let WAVE_POSE0, MAPCAM, HEROCAM, CREDITPOS, TEXTW, FIB, ULY;
function SETUP() {
  pen = new PEN.Pen(ctx, CW, CH, PALT);
  pen.paperPat = ctx.createPattern(pen.paperTile, 'repeat');
  FIB = ctx.createPattern(makeFibres(), 'repeat');
  TEXTW = pen.textW(CODE.str, CODE.size, 'code');
  // 1) title: lead-in (slack) from the left edge, then the cursive line
  const tw1 = CURSIVE.wordCtrl('Мультик кодом', TITLE.x, TITLE.y, H1);
  const titleP = CURSIVE.crc(tw1.C, 2.2);
  // cover frame: at t = 0 the needle sits on the exit stroke of «ь», heading right («Муль» already on the sheet)
  { const ce = tw1.C[tw1.marks[3].i1]; let bi = 0, bd = 1e9; titleP.forEach((q, i) => { const d = Math.hypot(q[0] - ce[0], q[1] - ce[1]); if (d < bd) { bd = d; bi = i; } });
    const f = PEN.polyLen(titleP.slice(0, bi + 1)) / PEN.polyLen(titleP); T.title[0] = -T.title[1] * f / (1 - f); }
  const t0 = titleP[0], LD = (dx, dy) => [t0[0] + dx, t0[1] + dy];
  // lead-in from off-frame with a loop: on the snap the loop is pulled out straight
  addSeg('lead', CURSIVE.crc([LD(-640, 250), LD(-470, 215), LD(-330, 130), LD(-235, 40), LD(-238, -40), LD(-300, -52), LD(-318, 6), LD(-250, 58), LD(-140, 62), LD(-55, 30), t0], 2), [-1, 0], 'A', 'slack');
  addSeg('title', titleP, T.title, 'A');
  // 2) code card: swash under the title (slack) -> frame clockwise from the top-left (corner plucks) -> prompt chevron ->
  //    underline (typing) -> knot
  const tEnd = titleP[titleP.length - 1], X0 = CARD.x, Y0 = CARD.y, X1 = CARD.x + CARD.w, Y1 = CARD.y + CARD.h, r = CARD.r;
  ULY = CODE.y + 26;
  const cy0 = CODE.y - 76, CYS = cy0 - 30, ctip = [X0 + 84, (CYS + ULY) / 2];
  addSeg('c1', CURSIVE.crc([tEnd, [tEnd[0] + 34, tEnd[1] + 30], [tEnd[0] - 30, TITLE.y + 82], [-420, TITLE.y + 96], [-760, TITLE.y + 104], [X0 - 60, Y0 - 50], [X0 - 6, Y0 + 20], [X0, CYS]], 2), T.c1, 'B', 'slack');
  const frame = [[X0, CYS]];
  const arc = (cx, cy, a0, a1) => { for (let i = 1; i <= 10; i++) { const a = a0 + (a1 - a0) * i / 10; frame.push([cx + Math.cos(a) * r, cy + Math.sin(a) * r]); } };
  frame.push([X0, Y1 - r]); arc(X0 + r, Y1 - r, Math.PI, Math.PI / 2); frame.push([X1 - r, Y1]); arc(X1 - r, Y1 - r, Math.PI / 2, 0);
  frame.push([X1, Y0 + r]); arc(X1 - r, Y0 + r, 0, -Math.PI / 2); frame.push([X0 + r, Y0]); arc(X0 + r, Y0 + r, -Math.PI / 2, -Math.PI);
  frame.push([X0, CYS]);                                                                  // closes on the left edge
  addSeg('card', frame, T.card, 'B');
  // prompt «>»: the upper arm leaves the frame's edge, the lower arm runs straight into the underline
  addSeg('chev', CURSIVE.crc([[X0, CYS], [X0 + 40, CYS + 32], [ctip[0] - 7, ctip[1] - 5], ctip, [ctip[0] - 7, ctip[1] + 5], [X0 + 40, ULY - 26], [X0 + 26, ULY - 4], [X0 + 46, ULY], [CODE.x, ULY]], 1.5), T.chev, 'B');
  addSeg('under', [[CODE.x, ULY], [CODE.x + TEXTW, ULY]], T.under, 'B');
  const kx = CODE.x + TEXTW;
  addSeg('knot', CURSIVE.crc([[kx, ULY], [kx + 26, ULY - 4], [kx + 44, ULY - 28], [kx + 30, ULY - 50], [kx + 12, ULY - 34], [kx + 26, ULY - 6], [kx + 52, ULY + 6]], 1.5), T.knot, 'B');
  // 3) the sweep into the hero, the hero in one line, the arm (dynamic)
  const HL = heroLocal(), H = HL.map(HW); H.wt = HL.wt;
  addSeg('sweep', CURSIVE.crc([[kx + 52, ULY + 6], [kx + 120, ULY - 10], [H[0][0] - 40, H[0][1] - 110], [H[0][0] - 4, H[0][1] - 58], H[0]], 2), T.sweep, 'C');
  addSeg('hero', H, T.hero, 'C', 'static', k => 1 - Math.pow(1 - k, 1.7));
  WAVE_POSE0 = poseAt(T.wave[0]);
  addSeg('arm', toN(armLocal(WAVE_POSE0).map(HW), 80), T.arm, 'C', 'arm');
  // 4) the rope from the hand into «Красная нить», the cursive line, the underline flourish
  const pw = CURSIVE.wordCtrl('Красная нить', POST.x, POST.y, H2);
  const postP = CURSIVE.crc(pw.C, 2.2);
  addSeg('rope', ropeRest(segBy.arm.rest[segBy.arm.rest.length - 1], postP[0]), T.rope, 'D', 'rope');
  addSeg('poster', postP, T.poster, 'E');
  const pe = postP[postP.length - 1], uy = POST.y + 0.95 * H2;
  const handF = HW(armLocal(WAVE_POSE0).hand);
  addSeg('tail', CURSIVE.crc([pe, [pe[0] + 46, pe[1] + 6], [pe[0] + 60, uy - 30], [pe[0] + 20, uy], [pe[0] - 200, uy + 4], [POST.x + 260, uy + 2], [POST.x - 10, uy - 2], [handF[0] + 80, uy - 30], [handF[0] + 16, handF[1] + 80], [handF[0] + 2, handF[1] + 24], handF], 2.5), T.tail, 'E');
  CREDITPOS = { x: POST.x + pw.w * 0.5, y: uy + 102 };
  // cameras from the content
  const armF = armLocal(poseAt(TIMING.duration)).map(HW), cw = pen.textW(CREDIT.str, CREDIT.size, 'hand');
  const fin = H.concat(armF, postP, segBy.tail.rest, [[CREDITPOS.x - cw / 2, CREDITPOS.y - CREDIT.size * 0.8], [CREDITPOS.x + cw / 2, CREDITPOS.y + CREDIT.size * 0.3]]);
  const bb = PEN.bbox(fin), m = 100;
  MAPCAM = { x: bb.x + bb.w / 2, y: bb.y + bb.h / 2, zoom: Math.min(1920 / (bb.w + 2 * m), 1080 / (bb.h + 2 * m)) };   // the poster
  const hb = PEN.bbox(H.concat(armF));
  HEROCAM = { x: hb.x + hb.w / 2 + 40, y: hb.y + hb.h / 2 - 10, zoom: 1080 / (hb.h * 1.38) };
  buildCues();
}

// ---------- dynamics ----------
function poseAt(tt) {
  const env = K.smooth(inv(T.wave[0], T.wave[0] + 0.15, tt)) * (1 - K.smooth(inv(T.wave[1] - 0.35, T.wave[1], tt)));
  const ph = 2 * Math.PI * 2.2 * (tt - T.wave[0]);
  return { sh: -0.85 + 0.1 * Math.sin(ph - 0.7) * env, el: -0.5 + 0.1 * env + 0.45 * Math.sin(ph) * env, env, ph };
}
function ropeRest(a, b) {
  return CURSIVE.crc([a, [a[0] + 40, a[1] + 60], [b[0] - 70, b[1] + 40], b], 2);
}
// slack -> taut: anticipation before the turn, snap with a decaying standing wave after it
function snapK(tt) {
  if (tt < T.ant[0]) return { k: 0, v: 0 };
  if (tt < TURN) return { k: 0.14 * E.ioQ(inv(T.ant[0], TURN, tt)), v: 0 };
  const tau = tt - TURN;
  return { k: 1, v: Math.exp(-7 * tau) * Math.cos(2 * Math.PI * 4.2 * tau) };
}
const strengthOf = (grp, tt) => ({
  A: lerp(1, 0.5, K.smooth(inv(2.7, 3.8, tt))), B: lerp(1, 0.45, K.smooth(inv(4.75, 5.8, tt))),
  C: lerp(1, 0.9, K.smooth(inv(6.3, 6.95, tt))), D: lerp(1, 0.72, K.smooth(inv(6.5, 6.95, tt))), E: 1,
})[grp];

// displayed thread at tt: visible points with all deformations; returns { P, S, str, hot, tipDir }
function threadAt(tt) {
  const pz = poseAt(tt); BOUNCE = 0.022 * pz.env * Math.sin(2 * pz.ph + 0.6);   // two bounces per wave
  const Lv = visLen(tt);
  let iv = 0; while (iv < ALLS.length - 1 && ALLS[iv + 1] <= Lv) iv++;
  const n = iv + 1, P = new Array(n), S = ALLS.slice(0, n);
  for (let i = 0; i < n; i++) P[i] = ALLP[i];
  const snap = snapK(tt);
  for (const g of SEG) {
    if (g.i0 >= n) break;
    const top = Math.min(g.i1, n - 1);
    if (g.kind === 'slack' && snap.k > 0) {
      const a = g.rest[0], b = g.rest[g.rest.length - 1], nx = -(b[1] - a[1]) / Math.hypot(b[0] - a[0], b[1] - a[1]), ny = (b[0] - a[0]) / Math.hypot(b[0] - a[0], b[1] - a[1]);
      const sag = 0.26 * Math.hypot(b[0] - a[0], b[1] - a[1]) * 0.2;
      for (let i = g.i0; i <= top; i++) {
        const u = (ALLS[i] - g.S0) / g.len, rp = ALLP[i];
        const tx = lerp(a[0], b[0], u), ty = lerp(a[1], b[1], u), vib = snap.v * sag * Math.sin(Math.PI * u);
        P[i] = [lerp(rp[0], tx, snap.k) + nx * vib, lerp(rp[1], ty, snap.k) + ny * vib];
      }
    } else if (g.name === 'knot' && snap.k > 0) {                          // the knot pulls tight
      const c = [CODE.x + TEXTW + 28, ULY - 26];
      for (let i = g.i0 + 1; i < top; i++) { const rp = ALLP[i], u = (ALLS[i] - g.S0) / g.len, f = 1 - 0.42 * snap.k * Math.sin(Math.PI * u); P[i] = [c[0] + (rp[0] - c[0]) * f, c[1] + (rp[1] - c[1]) * f]; }
    } else if (g.name === 'hero' && BOUNCE) {
      for (let i = g.i0 + 1; i <= top; i++) P[i] = BNC(ALLP[i]);
    } else if (g.kind === 'arm') {
      const A = toN(armLocal(poseAt(tt)).map(HW).map(BNC), g.i1 - g.i0 + 1);
      for (let i = g.i0; i <= top; i++) P[i] = A[i - g.i0];
    } else if (g.kind === 'rope') {
      const ps = poseAt(tt), hand = toN(armLocal(ps).map(HW).map(BNC), 80)[79];
      const R = toN(ropeRest(hand, ALLP[g.i1]), g.i1 - g.i0 + 1), Nn = THREAD.normals(R);
      for (let i = g.i0; i <= top; i++) {
        const u = (i - g.i0) / (g.i1 - g.i0), k = i - g.i0, off = 22 * ps.env * Math.sin(ps.ph - u * 5.5) * Math.sin(Math.PI * u);
        P[i] = [R[k][0] + Nn[k][0] * off, R[k][1] + Nn[k][1] * off];
      }
    }
  }
  if (n >= 2 && Lv > ALLS[iv] + 1e-6 && iv + 1 < ALLP.length) {           // partial last step: the exact tip
    const f = (Lv - ALLS[iv]) / (ALLS[iv + 1] - ALLS[iv]), q = ALLP[iv + 1], p = ALLP[iv], d = [P[iv][0] - p[0], P[iv][1] - p[1]];
    P.push([lerp(p[0], q[0], f) + d[0], lerp(p[1], q[1], f) + d[1]]); S.push(Lv);
  }
  const str = new Array(P.length), hot = new Array(P.length);
  const sp = tt >= T.pulse[0] && tt < T.pulse[1] + 0.12 ? lerp(-200, Lv + 200, E.ioQ(inv(T.pulse[0], T.pulse[1], tt))) : null;
  if (sp != null) {                                                       // the pulse is a travelling wave: a bump runs along the line
    const Nn = THREAD.normals(P);
    for (let i = 0; i < P.length; i++) { const b = 17 * Math.exp(-Math.pow((S[i] - sp) / 85, 2)); if (b > 0.05) P[i] = [P[i][0] + Nn[i][0] * b, P[i][1] + Nn[i][1] * b]; }
  }
  const sm = {}; for (const gg of ['A', 'B', 'C', 'D', 'E']) sm[gg] = strengthOf(gg, tt);
  for (let i = 0; i < P.length; i++) {
    str[i] = sm[GRP[Math.min(i, GRP.length - 1)]];
    hot[i] = sp == null ? 0 : Math.exp(-Math.pow((S[i] - sp) / 230, 2));
  }
  return { P, S, str, hot };
}

// ---------- camera ----------
function camAt(tt) {
  const keys = [
    [0.00, { x: -585, y: -505, zoom: 1.42 }, E.lin],
    [2.28, { x: -462, y: -505, zoom: 1.40 }, E.lin],
    [2.86, { x: -500, y: -150, zoom: 1.30 }, E.ioC],
    [4.14, { x: -470, y: -150, zoom: 1.33 }, E.lin],
    [4.40, { x: -470, y: -300, zoom: 1.06 }, E.ioC],
    [4.50, { x: -470, y: -300, zoom: 1.06 }, E.lin],
    [4.88, HEROCAM, E.ioC],
    [5.46, HEROCAM, E.lin],
    [6.44, MAPCAM, E.ioC],
  ];
  let c = keys[keys.length - 1][1];
  if (tt <= keys[0][0]) c = keys[0][1];
  else for (let i = 1; i < keys.length; i++) if (tt <= keys[i][0]) { c = K.lerpCam(keys[i - 1][1], keys[i][1], keys[i][2](inv(keys[i - 1][0], keys[i][0], tt))); break; }
  if (tt >= TURN && tt < TURN + 0.5) { const tau = tt - TURN; c = Object.assign({}, c, { zoom: c.zoom * (1 + 0.045 * Math.exp(-9 * tau) * Math.cos(2 * Math.PI * 3 * tau)) }); }
  return c;
}
function makeFibres() {
  const S = 1024, c = document.createElement('canvas'); c.width = c.height = S;
  const x = c.getContext('2d'), r = K.rngOf('fibres', 'thread');
  x.lineCap = 'round';
  for (let i = 0; i < 260; i++) {
    const x0 = r() * S, y0 = r() * S, a = r() * 6.283, l = 10 + r() * 70, bend = (r() - 0.5) * 22, kind = r(), lw = 0.5 + r() * 0.9;
    x.strokeStyle = kind < 0.05 ? 'rgba(205,72,52,0.20)' : kind < 0.62 ? 'rgba(120,98,70,0.09)' : 'rgba(255,255,255,0.40)'; x.lineWidth = lw;
    for (const [ox, oy] of [[0, 0], [-S, 0], [S, 0], [0, -S], [0, S]]) {
      const ax = x0 + ox, ay = y0 + oy, bx = ax + Math.cos(a) * l, by = ay + Math.sin(a) * l;
      x.beginPath(); x.moveTo(ax, ay); x.quadraticCurveTo((ax + bx) / 2 - Math.sin(a) * bend, (ay + by) / 2 + Math.cos(a) * bend, bx, by); x.stroke();
    }
  }
  return c;
}
function camera(c) {
  K.applyCamera(ctx, CW, CH, c, CW / 1920);
  const hw = CW / 2 / c.zoom + 40, hh = CH / 2 / c.zoom + 40, x0 = c.x - hw, y0 = c.y - hh;
  ctx.fillStyle = pen.paperPat; ctx.fillRect(x0, y0, hw * 2, hh * 2);
  ctx.globalAlpha = 0.10; ctx.fillStyle = '#F3D9B0'; ctx.fillRect(x0, y0, hw * 2, hh * 2); ctx.globalAlpha = 1;
  ctx.fillStyle = FIB; ctx.fillRect(x0, y0, hw * 2, hh * 2);
}
function vignette() {
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  const g = ctx.createRadialGradient(CW / 2, CH / 2, Math.min(CW, CH) * 0.45, CW / 2, CH / 2, Math.hypot(CW, CH) * 0.62);
  g.addColorStop(0, 'rgba(70,40,20,0)'); g.addColorStop(1, 'rgba(70,40,20,0.15)');
  ctx.fillStyle = g; ctx.fillRect(0, 0, CW, CH);
}

// ---------- cues: every sound from the same constants as the picture ----------
function buildCues() {
  cue(0, 'stretch', 0.8, { d: 2.3, p: 196 });
  cue(Math.max(0.04, timeAtPoint('title', 0) + 0.02), 'pluck', 0.5, { p: 392 });
  cue(timeAtPoint('c1'), 'pluck', 0.6, { p: 440 });
  cue(T.card[0], 'stretch', 0.6, { d: 0.5, p: 247 });
  const g = segBy.card, corners = [];
  for (let i = g.i0 + 1; i < g.i1 - 1; i++) {                               // corners: where the frame turns most
    const a = ALLP[Math.max(g.i0, i - 6)], b = ALLP[i], c = ALLP[Math.min(g.i1, i + 6)];
    const t1 = Math.atan2(b[1] - a[1], b[0] - a[0]), t2 = Math.atan2(c[1] - b[1], c[0] - b[0]);
    let d = Math.abs(t2 - t1); if (d > Math.PI) d = 2 * Math.PI - d;
    if (d > 0.5 && (!corners.length || ALLS[i] - corners[corners.length - 1] > 120)) corners.push(ALLS[i]);
  }
  corners.slice(0, 5).forEach((L, i) => cue(timeAtLen(L), 'pluck', 0.5, { p: [523, 466, 415, 392, 349][i] }));
  cue(timeAtLen(segBy.chev.S0 + segBy.chev.len * 0.45), 'pluck', 0.55, { p: 587 });
  const keyT = new Set();                                                 // one key sound per drawing (two letters can share one)
  for (let i = 0; i < CODE.str.length; i++) { const kt = Math.ceil(lerp(T.under[0], T.under[1], i / CODE.str.length) * 12 - 1e-6); if (!keyT.has(kt)) { keyT.add(kt); cue(kt / 12, 'key', 0.7); } }
  cue(T.knot[0] + 0.08, 'pluck', 0.6, { p: 659 });
  cue(T.ant[0], 'creak', 0.6, { d: TURN - T.ant[0] });
  cue(TURN, 'click', 1.0); cue(TURN, 'twang', 1.0); cue(TURN + 0.02, 'zip', 0.7, { d: 0.22 });
  cue(T.sweep[0], 'whoosh', 0.8); cue(T.sweep[0], 'stretch', 0.9, { d: T.arm[1] - T.sweep[0], p: 262 });
  for (let k = 0; k < 2; k++) cue(T.wave[0] + (0.25 + k) / 2.0, 'pluck', 0.35, { p: 784 });
  cue(T.rope[0], 'stretch', 0.8, { d: T.tail[1] - T.rope[0], p: 294 });
  cue(T.poster[0], 'pluck', 0.6, { p: 440 });
  cue(T.tail[0], 'whoosh', 0.45);
  cue(T.tail[1], 'pluck', 0.8, { p: 523 }); cue(T.tail[1] + 0.05, 'chime', 0.7);
}

// graphite vibration marks at the snap: two short lines each side of the snapped connector + ticks around the needle
function twangMarks(tt, D) {
  const k = inv(TURN, TURN + 0.42, tt);
  if (k <= 0 || k >= 1) return;
  const g = segBy.c1, a = g.rest[0], b = g.rest[g.rest.length - 1], L = Math.hypot(b[0] - a[0], b[1] - a[1]);
  const ux = (b[0] - a[0]) / L, uy = (b[1] - a[1]) / L, nx = -uy, ny = ux, al = 0.85 * (1 - k);
  for (const fu of [0.35, 0.62]) for (const sd of [-1, 1]) for (let j = 0; j < 2; j++) {
    const mx = a[0] + (b[0] - a[0]) * fu + nx * sd * (20 + 13 * j), my = a[1] + (b[1] - a[1]) * fu + ny * sd * (20 + 13 * j), hl = 34 - 10 * j;
    pen.line([[mx - ux * hl, my - uy * hl], [mx + ux * hl, my + uy * hl]], { w: 2, color: GRAPH, alpha: al, id: 'tw' + fu + sd + j, gaps: 0, passes: 1, boil: 1.2 });
  }
  const kt = CODE.x + TEXTW + 28, kc = [kt, ULY - 26];
  for (let j = 0; j < 5; j++) {
    const an = -2.4 + j * 0.62, r0 = 40, r1 = 62 + 8 * (j % 2);
    pen.line([[kc[0] + Math.cos(an) * r0, kc[1] + Math.sin(an) * r0], [kc[0] + Math.cos(an) * r1, kc[1] + Math.sin(an) * r1]], { w: 2.4, color: GRAPH, alpha: al, id: 'tk' + j, gaps: 0, passes: 1 });
  }
}

// ---------- one function for the whole film (the scenes are beats of one line) ----------
function renderAt(t) {
  pen.frame(t);
  const tt = K.twos(t);
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  const cam = camAt(tt);
  camera(cam);
  // copybook ruling under the title (construction lines: there on the first frame, gone when the card starts)
  const gk = 1 - tw(tt, 2.2, 0.6, E.lin);
  if (gk > 0) {
    const xa = TITLE.x - 60, xb = TITLE.x + 840;
    pen.guides([[[xa, TITLE.y], [xb, TITLE.y]], [[xa, TITLE.y - H1], [xb, TITLE.y - H1]], [[xa, TITLE.y - 1.7 * H1], [xb, TITLE.y - 1.7 * H1]]], gk * 0.55, 'tg');
  }
  // graphite code, typed exactly where the thread (the caret) is
  const up = inv(T.under[0], T.under[1], tt);
  if (up > 0) pen.text(CODE.str, CODE.x, CODE.y, { size: CODE.size, font: 'code', color: GRAPH, p: up, id: 'code', boil: 0.5, alpha: 0.92 });
  // the thread
  const D = threadAt(tt);
  const w = 6.8 / Math.pow(cam.zoom, 0.55);
  THREAD.draw(pen, D, { w, zoom: cam.zoom, id: 'thread', boil: 0.6 });
  // the needle at the thread end, pointing along the last stretch of the line
  const n = D.P.length, tip = D.P[n - 1], back = D.P[Math.max(0, n - 18)];
  let dx = tip[0] - back[0], dy = tip[1] - back[1]; const dl = Math.hypot(dx, dy) || 1; dx /= dl; dy /= dl;
  if (dl < 1) { dx = 1; dy = 0; }
  THREAD.needle(pen, tip, [dx, dy], { s: 1.3 / Math.pow(cam.zoom, 0.35), id: 'needle' });
  twangMarks(tt, D);
  // graphite credit under the poster
  const cp = tw(tt, T.credit[0], T.credit[1] - T.credit[0], E.lin);
  if (cp > 0) pen.text(CREDIT.str, CREDITPOS.x, CREDITPOS.y, { size: CREDIT.size, font: 'hand', color: GRAPH, align: 'center', p: cp, id: 'credit', boil: 0.6, alpha: 0.72 });
  vignette();
}
