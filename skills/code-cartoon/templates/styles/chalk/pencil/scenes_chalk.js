// scenes_chalk.js — «Мел»: the 10 s style test of code-cartoon, chalk on a school blackboard.
// Story (the same for every style): 0-2.4 the title is written; 2.4-4.4 «hero.wave()» is typed in a terminal; 4.4 the click:
// the hero appears and waves until 7.0; 7.0-10 static poster «Мел» + «code-cartoon · ExampleProduct».
// Chalk version: a chalk stick held by an invisible hand writes the title, draws the terminal and taps the code in. On the
// click it strikes Enter and SNAPS; the code bursts into chalk dust that flies over the board and lands exactly where the
// hero's lines are being drawn (the dust becomes the drawing). A felt eraser wipes the board, the broken stick writes «Мел».
// One master function draws the whole film from tt (the scenes are chained: the stick, then the dust, then the hero carry
// every cut). Everything from tt = K.twos(t); randomness only from K.rngOf; every event also writes its cue.
'use strict';
const { clamp, lerp, inv, E, tw } = K;
const GEO = CHALK.GEO;
let pen, set, dust, SW = [];
const CUES = [];                       // sound cue sheet {t, k, g}: render.py dumps it, sound/synth.py plays it
window.CUES = CUES;
const tick = t => Math.ceil(t * 12 - 1e-6) / 12;                      // the first drawing at or after t (the event shows there)
const cue = (t, k, g = 1, extra) => CUES.push(Object.assign({ t: +tick(t).toFixed(3), k, g }, extra || {}));
const D = k => k / 12;                                                  // drawing k -> seconds

// ---------- timeline (12 drawings a second; D(k) = drawing k) ----------
const TITLE = { str: 'Мультик кодом', x: -800, y: -330, size: 128, font: 'handb' };
const T_DUR = [0.196, 0.15, 0.15, 0.15, 0.16, 0.15, 0.16, 0.08, 0.16, 0.15, 0.16, 0.15, 0.196];  // М у л ь т и к _ к о д о м
// writing started before the film: the cover frame already shows «Мул» and the stick at work
const T_CUM = T_DUR.reduce((a, d) => (a.push(a[a.length - 1] + d), a), [-0.62]);  // char i is written in [T_CUM[i], T_CUM[i+1]]
const TITLE_END = T_CUM[T_CUM.length - 1];                              // 1.69 s
const CARD = { x: -800, y: -200, w: 860, h: 330, r: 26 };
const FLY0 = D(21), FLY1 = D(26);                                       // the stick flies from the title to the card corner
const OUT0 = D(26), OUT1 = D(31);                                       // card outline
const BAR0 = D(31), BAR1 = D(32) + 0.04;                                // title bar line
const DOTS = [D(33), D(34), D(35)];                                     // three window dots, one tap each
const CODE = { str: '> hero.wave()', x: -756, y: 52, size: 80, font: 'code' };
const TYPE0 = 36;                                                       // char i appears on drawing TYPE0 + i (3.0 .. 4.0 s)
const WIND0 = D(49), WIND1 = D(52);                                     // wind-up before the strike
const TURN = D(53);                                                     // 4.417 s: the strike = first drawing of s3_turn
const REV0 = 4.55, REVD = 0.6;                                          // the hero is drawn on by the landing dust
const HERO_AT = { x: 550, y: 352, s: 1.72 };
const WAVE0 = 5.2, WAVE1 = 6.95;
const HOVER = [262, -210];                                              // where the broken stick waits
const ER_HOME = [-470, 433];
const ER_UP0 = D(62), ER_UP1 = D(65), WIPE0 = D(65), WIPE1 = D(74), ER_BACK1 = D(77);
const WIPE = [[-850, -362], [215, -352], [-835, -128], [118, -118], [-822, 72], [128, 82]];
const ER_HW = 106;                                                      // half width of the wiped band
const MEL = { str: 'Мел', x: -350, y: 34, size: 360, font: 'handb' };
const M_DUR = [0.25, 0.17, 0.17];
const M_CUM = M_DUR.reduce((a, d) => (a.push(a[a.length - 1] + d), a), [D(74)]);   // 6.167 .. 6.757
const SUB = { str: 'code-cartoon · ExampleProduct', x: -350, y: 198, size: 64, font: 'handb' };
const SUB0 = D(77), SUB1 = D(83);                                       // 6.417 - 6.917
const UND0 = D(80), UND1 = D(82);                                       // double underline under «Мел»
const DROP0 = D(81), DROP1 = D(83);                                     // the stick is put down into the tray
const STICK_REST = [-232, 422];
const TIP0 = { v: [250, -520], g: 2000, spin: 15 };                     // the snapped tip flies off
let TL, CL, ML, OUTLINE, OUT_CUM, STRIKE, TIP_LAND;                     // layouts and paths (SETUP)

// ---------- small helpers ----------
const camKeys = (t, keys, ease = E.ioQ) => {
  if (t <= keys[0][0]) return keys[0][1];
  for (let i = 1; i < keys.length; i++) if (t <= keys[i][0]) return K.lerpCam(keys[i - 1][1], keys[i][1], ease(inv(keys[i - 1][0], keys[i][0], t)));
  return keys[keys.length - 1][1];
};
function camAt(tt) {
  // opens on a close-up of the board corner (the first letter, the stick, the frame), pulls back while the title is written
  let c = camKeys(tt, [[0, { x: -380, y: -250, zoom: 1.42 }], [1.9, { x: -60, y: -30, zoom: 1.05 }], [2.2, { x: -50, y: -22, zoom: 1.045 }], [4.0, { x: -96, y: 0, zoom: 1.07 }],
    [D(52), { x: -110, y: 4, zoom: 1.085 }], [5.1, { x: 20, y: -10, zoom: 1.06 }], [5.6, { x: 10, y: -6, zoom: 1.05 }], [6.3, { x: 0, y: 0, zoom: 1.0 }]]);
  if (tt >= TURN) c = Object.assign({}, c, { zoom: c.zoom * (1 + 0.04 * Math.exp(-(tt - TURN) / 0.11)) });   // the kick
  return c;
}
function camera(c) {
  K.applyCamera(ctx, CW, CH, c, CW / (FMT === 'port' ? 1080 : 1920));
  pen.camM = ctx.getTransform();
  CHALK.drawSet(pen, set);
}
// chars written (float) on a per-char schedule
function charsAt(tt, cum) {
  if (tt <= cum[0]) return 0;
  for (let i = 0; i < cum.length - 1; i++) if (tt < cum[i + 1]) return i + (tt - cum[i]) / (cum[i + 1] - cum[i]);
  return cum.length - 1;
}
// the write head inside glyph i at fraction u: the stick goes up and down as if tracing the letter
function headIn(L, base, size, chars, salt) {
  const n = L.chars.length, i = Math.min(n - 1, Math.floor(chars)), u = chars >= n ? 1 : chars - i;
  const x = L.x0 + L.xs[i] + (L.xs[i + 1] - L.xs[i]) * u;
  const sp = L.chars[i] === ' ';
  const y = base - size * (sp ? 0.22 : 0.16 + 0.44 * (0.5 + 0.5 * Math.sin(u * Math.PI * 3 + i * 1.7 + salt)));
  return [x, y];
}
// rounded rect as one stroke starting at the top-left corner, clockwise
function roundRectFrom(x, y, w, h, r) {
  const P = [], arc = (cx, cy, a0) => { for (let i = 0; i <= 6; i++) { const a = a0 + i / 6 * Math.PI / 2; P.push([cx + Math.cos(a) * r, cy + Math.sin(a) * r]); } };
  arc(x + r, y + r, Math.PI); arc(x + w - r, y + r, -Math.PI / 2); arc(x + w - r, y + h - r, 0); arc(x + r, y + h - r, Math.PI / 2); P.push(P[0]);
  return P;
}
function cumLen(P) { const c = [0]; for (let i = 1; i < P.length; i++) c.push(c[i - 1] + Math.hypot(P[i][0] - P[i - 1][0], P[i][1] - P[i - 1][1])); return c; }
function pointAt(P, cum, f) {
  const target = clamp(f) * cum[cum.length - 1];
  let q = 1; while (q < cum.length - 1 && cum[q] < target) q++;
  const k = (target - cum[q - 1]) / Math.max(1e-6, cum[q] - cum[q - 1]);
  return [P[q - 1][0] + (P[q][0] - P[q - 1][0]) * k, P[q - 1][1] + (P[q][1] - P[q - 1][1]) * k];
}
const typedAt = tt => clamp(Math.floor(tt * 12 + 1e-6) - TYPE0 + 1, 0, CODE.str.length);
const dissolveAt = i => TURN + (12 - i) * 0.022;                        // code letters go to dust right to left

// ---------- the eraser: zigzag over the left half ----------
const WSEG = (() => { const out = []; let acc = 0; for (let j = 1; j < WIPE.length; j++) { const l = Math.hypot(WIPE[j][0] - WIPE[j - 1][0], WIPE[j][1] - WIPE[j - 1][1]); out.push({ a: WIPE[j - 1], b: WIPE[j], l, c0: acc }); acc += l; } out.total = acc; return out; })();
function wipeAt(tt) {                                                   // -> { pts (wiped path so far), pos, ang }
  const k = inv(WIPE0, WIPE1, tt) * WSEG.total, pts = [WIPE[0]];
  let pos = WIPE[0], ang = Math.PI / 2;
  for (const s of WSEG) {
    const dirA = Math.atan2(s.b[1] - s.a[1], s.b[0] - s.a[0]);
    if (k >= s.c0 + s.l) { pts.push(s.b); pos = s.b; ang = dirA + Math.PI / 2; continue; }
    if (k > s.c0) { const f = E.ioQ((k - s.c0) / s.l); pos = [lerp(s.a[0], s.b[0], f), lerp(s.a[1], s.b[1], f)]; pts.push(pos); ang = dirA + Math.PI / 2; }
    break;
  }
  return { pts, pos, ang };
}
// the wiped band as one region: quads along the path + round joins, all wound the same way (nonzero fill / clip)
function bandPath(pts, hw) {
  const path = new Path2D();
  for (let j = 1; j < pts.length; j++) {
    const a = pts[j - 1], b = pts[j]; let dx = b[0] - a[0], dy = b[1] - a[1]; const l = Math.hypot(dx, dy); if (l < 0.5) continue; dx /= l; dy /= l;
    const nx = -dy * hw, ny = dx * hw;
    path.moveTo(a[0] + nx, a[1] + ny); path.lineTo(b[0] + nx, b[1] + ny); path.lineTo(b[0] - nx, b[1] - ny); path.lineTo(a[0] - nx, a[1] - ny); path.closePath();
  }
  for (const p of pts) { path.moveTo(p[0] + hw, p[1]); path.arc(p[0], p[1], hw, 0, Math.PI * 2, true); }
  return path;
}

// ---------- the stick ----------
function stickAt(tt) {
  const A = -0.95;                                                      // held up-right
  if (tt < TITLE_END + 0.02) { const h = headIn(TL, TITLE.y, TITLE.size, charsAt(tt, T_CUM), 0); const sp = TL.chars[Math.min(12, Math.floor(charsAt(tt, T_CUM)))] === ' '; return { tip: h, ang: A, len: 98, lift: sp ? 0.25 : 0.03 }; }
  const tEnd = headIn(TL, TITLE.y, TITLE.size, 13, 0);
  if (tt < FLY0) return { tip: [tEnd[0] + 10, tEnd[1] - 16], ang: A, len: 98, lift: 0.22 };
  if (tt < FLY1) {                                                      // arc down to the card corner
    const f = E.ioQ(inv(FLY0, FLY1, tt)), a = [tEnd[0] + 10, tEnd[1] - 16], b = OUTLINE[0];
    return { tip: [lerp(a[0], b[0], f), lerp(a[1], b[1], f) - Math.sin(Math.PI * f) * 120], ang: A + 0.25 * Math.sin(Math.PI * f), len: 98, lift: 0.22 + 0.5 * Math.sin(Math.PI * f) };
  }
  if (tt < OUT1) return { tip: pointAt(OUTLINE, OUT_CUM, inv(OUT0, OUT1, tt)), ang: A, len: 98, lift: 0.03 };
  if (tt < BAR1) return { tip: [lerp(CARD.x, CARD.x + CARD.w, inv(BAR0, BAR1, tt)), CARD.y + 72], ang: A, len: 98, lift: 0.03 };
  if (tt < DOTS[0]) return { tip: [CARD.x + CARD.w - 30, CARD.y + 40], ang: A, len: 98, lift: 0.3 };
  if (tt < D(TYPE0)) { const j = Math.min(2, Math.floor((tt - DOTS[0]) * 12 + 1e-6)); return { tip: [CARD.x + 44 + j * 40, CARD.y + 38], ang: A, len: 98, lift: 0 }; }
  if (tt < WIND0) {                                                     // tapping the code in, one char per drawing
    const n = typedAt(tt), i = Math.max(0, n - 1), k = Math.floor(tt * 12 + 1e-6);
    const x = CL.x0 + (CL.xs[i] + CL.xs[i + 1]) / 2;
    return { tip: [x + 4, CODE.y - CODE.size * 0.3 - (k % 2 ? 7 : 0)], ang: A + (k % 2 ? -0.06 : 0.04), len: 98, lift: k % 2 ? 0.12 : 0 };
  }
  if (tt < TURN) {                                                      // wind-up: rise and hang
    const f = E.outC(inv(WIND0, WIND1, tt));
    return { tip: [STRIKE[0] + 30 * f, STRIKE[1] - 130 * f], ang: A - 0.3 * f, len: 98, lift: 0.9 * f };
  }
  // after the strike: the stick is 62 long
  if (tt < D(55)) { const f = E.outQ(inv(TURN, D(55), tt)); return { tip: [STRIKE[0] + 80 * f, STRIKE[1] - 120 * f], ang: A + 0.55 * f, len: 62, lift: 0.6 * f }; }
  const bob = Math.sin(tt * 5.2) * 5;
  if (tt < D(60)) { const f = E.ioQ(inv(D(55), D(60), tt)); return { tip: [lerp(STRIKE[0] + 80, HOVER[0], f), lerp(STRIKE[1] - 120, HOVER[1], f) + bob], ang: A + 0.55 - 0.45 * f, len: 62, lift: 0.6 }; }
  const m0 = headIn(ML, MEL.y, MEL.size, 0, 2);
  if (tt < M_CUM[0] - 0.12) return { tip: [HOVER[0], HOVER[1] + bob], ang: A + 0.1, len: 62, lift: 0.6 };
  if (tt < M_CUM[0]) { const f = E.ioQ(inv(M_CUM[0] - 0.12, M_CUM[0], tt)); return { tip: [lerp(HOVER[0], m0[0], f), lerp(HOVER[1], m0[1], f)], ang: A, len: 62, lift: lerp(0.6, 0.03, f) }; }
  if (tt < DROP0) return { tip: headIn(ML, MEL.y, MEL.size, charsAt(tt, M_CUM), 2), ang: A, len: 62, lift: 0.03 };
  if (tt < DROP1) { const f = E.inQ(inv(DROP0, DROP1, tt)), a = headIn(ML, MEL.y, MEL.size, 3, 2); return { tip: [lerp(a[0], STRIKE_REST_TIP()[0], f), lerp(a[1], STICK_REST[1], f)], ang: lerp(A, 0.04, f), len: 62, lift: 0.5 * (1 - f) }; }
  return { tip: STRIKE_REST_TIP(), ang: 0.04, len: 62, lift: 0, lying: true };
}
const STRIKE_REST_TIP = () => STICK_REST;
function tipAt(tt) {                                                    // the snapped-off tip: ballistic, then bounces on the tray
  if (tt < TURN) return null;
  const dt = tt - TURN, s0 = [STRIKE[0] + 2, STRIKE[1] - 4];
  const tl = TIP_LAND.t;
  if (dt < tl) return { tip: [s0[0] + TIP0.v[0] * dt, s0[1] + TIP0.v[1] * dt + 0.5 * TIP0.g * dt * dt], ang: -0.95 + TIP0.spin * dt, lift: 0.4 };
  const b = dt - tl;                                                    // one small bounce, then lying
  if (b < 0.18) return { tip: [TIP_LAND.x + 60 * b, GEO.floor[0] + 8 - Math.sin(Math.PI * b / 0.18) * 26], ang: -0.95 + TIP0.spin * tl + 6 * b, lift: 0.2 };
  return { tip: [TIP_LAND.x + 11, GEO.floor[0] + 10], ang: 0.22, lift: 0, lying: true };
}

// ---------- board drawings ----------
function ghosts(x, tooth, r) {                                          // an old lesson, faint, then rubbed with felt
  x.save(); x.fillStyle = tooth; x.strokeStyle = tooth; x.lineCap = 'round'; x.lineJoin = 'round';
  const gt = (str, X, Y, size, a, ra) => { x.save(); x.translate(X, Y); x.rotate(ra || 0); x.globalAlpha = a; x.font = `${size}px 'Hand'`; x.fillText(str, 0, 0); x.globalAlpha = a * 0.5; x.fillText(str, 1.5, 1); x.restore(); };
  gt('a² + b² = c²', 300, -398, 66, 0.16, -0.03);
  gt('S = πr²', 640, -260, 56, 0.12, 0.02);
  gt('2x + 3 = 11', -440, 340, 46, 0.10, -0.01);
  const ln = (pts, a) => { x.globalAlpha = a; x.lineWidth = 4; x.beginPath(); x.moveTo(pts[0][0], pts[0][1]); for (const p of pts) x.lineTo(p[0], p[1]); x.stroke(); };
  ln([[680, -40], [880, -40], [680, -210], [680, -40]], 0.12);
  ln([[718, -40], [718, -76], [680, -76]], 0.1);
  ln([[560, 330], [890, 330]], 0.1); ln([[600, 362], [600, 120]], 0.1);
  const par = []; for (let i = 0; i <= 30; i++) { const u = i / 30; par.push([610 + u * 260, 320 - Math.pow((u - 0.5) * 2, 2) * 170]); }
  ln(par, 0.1);
  x.restore();
  x.save(); x.lineCap = 'round';
  for (let i = 0; i < 16; i++) {
    const cx = -900 + r() * 1800, cy = -480 + r() * 860, ang = (r() - 0.5) * 0.9, L = 200 + r() * 500;
    x.globalAlpha = 0.25 + r() * 0.35; x.strokeStyle = PAL.paper; x.lineWidth = 50 + r() * 90;
    x.beginPath(); x.moveTo(cx - Math.cos(ang) * L / 2, cy - Math.sin(ang) * L / 2); x.lineTo(cx + Math.cos(ang) * L / 2, cy + Math.sin(ang) * L / 2); x.stroke();
  }
  x.restore();
}
function drawTitle(tt) {
  const n = charsAt(tt, T_CUM);
  if (n > 0) pen.text(TITLE.str, TITLE.x, TITLE.y, { size: TITLE.size, font: TITLE.font, id: 'title', p: n / TITLE.str.length });
}
function drawCard(tt, ghost) {
  const op = ghost ? 1 : inv(OUT0, OUT1, tt);
  if (op <= 0) return;
  pen.line(OUTLINE, { w: 3.2, id: 'card', p: op, gaps: 1 });
  const bp = ghost ? 1 : inv(BAR0, BAR1, tt);
  if (bp > 0) pen.line([[CARD.x + 6, CARD.y + 72], [CARD.x + CARD.w - 6, CARD.y + 72]], { w: 2.6, id: 'bar', p: bp, gaps: 0 });
  const cols = [PAL.accent3, PAL.warm, PAL.accent2];
  DOTS.forEach((t0, i) => {
    if (!ghost && tt < t0) return;
    const dot = PEN.ellipse(CARD.x + 44 + i * 40, CARD.y + 38, 11, 11);
    if (tt >= TURN) {                                                   // the program ran: the dots light up
      const fl = tt < D(55) ? 1 : 0;
      const f = () => pen.hatch(PEN.toPath(dot), PEN.bbox(dot), { color: cols[i], alpha: 0.95, gap: 2.4, w: 2.6, id: 'dotf' + i, len: 14, haze: 0.35, cross: true });
      if (fl) LIB.glow(pen, f, cols[i], 16); else f();
    }
    pen.shape(dot, { w: 2.4, id: 'dot' + i, gaps: 0, color: tt >= TURN ? cols[i] : null });
  });
  const n = ghost ? CODE.str.length : typedAt(tt);
  if (n > 0) {
    const hold = i => { if (i < 2) return 1; const t0 = dissolveAt(i); return tt < t0 ? 1 : 0.1; };
    pen.text('>', CL.x0, CODE.y, { size: CODE.size, font: CODE.font, id: 'prompt' });
    const shown = CODE.str.slice(2, Math.max(2, n));
    if (shown.length) pen.text(shown, CL.x0 + CL.xs[2], CODE.y, { size: CODE.size, font: CODE.font, id: 'code', color: PAL.accent1, hold: i => hold(i + 2) });
  }
  // blinking cursor while waiting for Enter
  if (!ghost && n >= CODE.str.length && tt < TURN && Math.floor(tt * 12 + 1e-6) % 3 !== 2) {
    const cx = CL.x0 + CL.xs[CL.chars.length] + 10;
    pen.line([[cx, CODE.y + 8], [cx + 40, CODE.y + 8]], { w: 5, id: 'cursor', gaps: 0, taper: false });
  }
}
function drawWipe(tt) {
  if (tt < WIPE0) return;
  const w = wipeAt(tt), band = bandPath(w.pts, ER_HW), ctx = pen.ctx;
  pen.paper(band);                                                      // the felt takes the chalk off ...
  ctx.save(); ctx.clip(band);                                           // ... but leaves smeared ghosts of it
  const am = pen.alphaMul;
  for (const [ox, oy, a] of [[16, 5, 0.02], [8, 2, 0.028], [0, 0, 0.024], [-7, -2, 0.02], [-14, -5, 0.014]]) { ctx.save(); ctx.translate(ox, oy); pen.alphaMul = a; drawTitle(99); drawCard(99, true); ctx.restore(); }
  pen.alphaMul = am;
  pen.haze(band, 0.085);
  ctx.restore();
  ctx.save(); ctx.clip(band); ctx.lineCap = 'round';                    // felt streaks along each pass
  for (let j = 1; j < w.pts.length; j++) {
    const a = w.pts[j - 1], b = w.pts[j]; let dx = b[0] - a[0], dy = b[1] - a[1]; const l = Math.hypot(dx, dy); if (l < 1) continue; dx /= l; dy /= l;
    const r = K.rngOf('felt', j);
    for (let s = 0; s < 9; s++) {
      const o = (r() - 0.5) * ER_HW * 1.9, lw = 2 + r() * 9, al = 0.04 + r() * 0.08;
      ctx.globalAlpha = al; ctx.strokeStyle = pen.pattern('dust|' + PAL.line); ctx.lineWidth = lw;
      ctx.beginPath(); ctx.moveTo(a[0] - dy * o, a[1] + dx * o); ctx.lineTo(b[0] - dy * o, b[1] + dx * o); ctx.stroke();
    }
  }
  ctx.restore();
}
function drawPoster(tt) {
  const n = charsAt(tt, M_CUM);
  if (n > 0) pen.text(MEL.str, MEL.x, MEL.y, { size: MEL.size, font: MEL.font, align: 'center', id: 'mel', p: n / 3, big: true });
  const up = inv(UND0, UND1, tt);
  if (up > 0) {
    const x0 = ML.x0 - 10, x1 = ML.x0 + ML.total + 14, glowK = tt < UND1 + 0.2 ? 1 : 0;
    const f = () => {
      pen.line([[x0, MEL.y + 46], [lerp(x0, x1, 0.5), MEL.y + 39], [x1, MEL.y + 44]], { w: 6.5, color: PAL.warm, id: 'und1', p: inv(0, 0.6, up), gaps: 0 });
      pen.line([[x0 + 46, MEL.y + 70], [lerp(x0, x1, 0.55), MEL.y + 65], [x1 - 34, MEL.y + 69]], { w: 4.8, color: PAL.warm, id: 'und2', p: inv(0.4, 1, up), gaps: 0 });
    };
    if (glowK) LIB.glow(pen, f, PAL.warm, 18); else f();
  }
  const sp = inv(SUB0, SUB1, tt);
  if (sp > 0) pen.text(SUB.str, SUB.x, SUB.y, { size: SUB.size, font: SUB.font, align: 'center', id: 'sub', color: PAL.accent1, p: sp });
}
// the hero: drawn on by the dust, then waves; static from 7.0 (poster)
const BLINKS = [5.92, 6.62];
const blinkAt = t => { for (const b of BLINKS) { const d = Math.abs(t - b); if (d < 0.13) return 1 - d / 0.13; } return 0; };
function heroCfg(tt) {
  const up = E.outBack(inv(WAVE0, WAVE0 + 0.3, tt)), amp = 0.32 * (1 - E.ioQ(inv(6.5, WAVE1, tt)));
  const wave = Math.sin((tt - WAVE0) * 13) * amp * up;
  const settle = inv(REV0 + REVD - 0.05, REV0 + REVD + 0.3, tt), squash = 0.11 * Math.sin(Math.PI * settle) * (1 - settle);
  const lookEr = E.ioQ(inv(5.3, 5.5, tt)) * (1 - E.ioQ(inv(6.1, 6.3, tt)));
  return {
    x: HERO_AT.x, y: HERO_AT.y, s: HERO_AT.s, id: 'hero', color: 1, reveal: E.lin(inv(REV0, REV0 + REVD, tt)), squash,
    armR: { sh: lerp(-0.25, -1.15, up) + wave, el: lerp(-0.3, -0.5, up) - wave * 0.5 }, armL: { sh: 2.45, el: -0.55 },
    look: [lerp(0, -0.9, lookEr), lerp(0.05, -0.15, lookEr)], blink: tt < 7 ? blinkAt(tt) : 0, brow: tt < 5.4 ? 0.6 : 0.2,
    shape: tt < REV0 + REVD ? 'smile' : 'grin', mouth: 0.32,
  };
}
function drawHero(tt) {
  if (tt < REV0) return;
  const cfg = heroCfg(tt), gk = 1 - inv(REV0 + REVD, REV0 + REVD + 0.35, tt);
  if (gk > 0) LIB.glow(pen, () => HERO.draw(pen, cfg), '#FFFFFF', 12 * gk); else HERO.draw(pen, cfg);
  if (tt >= REV0 + REVD - 0.04) {                                        // yellow sparkles once he is complete (they stay)
    [[-210, -520, 26], [205, -470, 22], [-250, -330, 18], [250, -250, 20]].forEach(([dx, dy, r], i) => {
      const p = tw(tt, REV0 + REVD + i * 0.06, 0.12, E.lin);
      if (p > 0) LIB.sparkle(pen, HERO_AT.x + dx, HERO_AT.y + dy, r, p, 'hsp' + i, PAL.warm);
    });
  }
}
// the click: yellow burst lines around the strike (two drawings)
function drawImpact(tt) {
  const k = Math.round((tt - TURN) * 12);
  if (tt < TURN || k > 1) return;
  const r0 = k === 0 ? 24 : 54, r1 = k === 0 ? 74 : 112, c = STRIKE;
  LIB.glow(pen, () => {
    for (let j = 0; j < 9; j++) {
      const a = j / 9 * Math.PI * 2 + 0.35;
      pen.line([[c[0] + Math.cos(a) * r0, c[1] + Math.sin(a) * r0], [c[0] + Math.cos(a) * r1, c[1] + Math.sin(a) * r1]], { w: k === 0 ? 5.5 : 3.5, color: PAL.warm, id: 'imp' + j, gaps: 0, alpha: k === 0 ? 1 : 0.7 });
    }
  }, PAL.warm, 16);
}
// the code dust flying to the hero
function buildSwarm() {
  const L = CL, first = 2, N = 900;
  const W = Math.ceil(L.total) + 40, H = Math.ceil(CODE.size * 1.6), by = Math.round(CODE.size * 1.2);
  const c = document.createElement('canvas'); c.width = W; c.height = H; const g = c.getContext('2d');
  g.font = `${CODE.size}px 'Code'`; g.textBaseline = 'alphabetic'; g.fillStyle = '#fff';
  const lists = [];
  for (let i = first; i < L.chars.length; i++) {
    g.clearRect(0, 0, W, H); g.fillText(L.chars[i], 20 + L.xs[i], by);
    const d = g.getImageData(0, 0, W, H).data, pts = [];
    for (let y = 0; y < H; y += 2) for (let x = 0; x < W; x += 2) if (d[(y * W + x) * 4 + 3] > 140) pts.push([L.x0 + x - 20, CODE.y + y - by]);
    lists.push({ i, pts });
  }
  const totalPx = lists.reduce((s, l) => s + l.pts.length, 0), parts = [];
  lists.forEach(l => { const n = Math.max(6, Math.round(N * l.pts.length / totalPx)), r = K.rngOf('swarmpick', l.i); for (let k = 0; k < n; k++) { const p = l.pts[Math.floor(r() * l.pts.length)]; parts.push({ s: p, td: dissolveAt(l.i) + r() * 0.03 }); } });
  const hp = HERO.parts(heroCfg(REV0 + REVD - 0.06));
  const wts = { outer: 1.5, inner: 0.5, toga: 1.0, yolk213: 0.8, yolk299: 0.8, glass213: 1, glass299: 1, larc: 0.7, armL: 0.8, armR: 0.8 };
  const lens = hp.map(pp => PEN.polyLen(pp.pts) * (wts[pp.name] || 0.5)), sum = lens.reduce((a, b) => a + b, 0), tg = [];
  hp.forEach((pp, j) => {
    const n = Math.max(4, Math.round(parts.length * lens[j] / sum)), cum = cumLen(pp.pts);
    for (let k = 0; k < n; k++) { const u = (k + 0.5) / n; tg.push({ e: pointAt(pp.pts, cum, u), r: pp.r0 + (pp.r1 - pp.r0) * u }); }
  });
  tg.sort((a, b) => a.r - b.r);
  parts.sort((a, b) => a.td - b.td || a.s[0] - b.s[0]);
  // one coherent ribbon: every path bends through the same «throat» above the gap between the card and the hero
  const throat = [(CARD.x + CARD.w + HERO_AT.x) / 2 - 40, -330];
  return parts.map((p, k) => {
    const t = tg[Math.min(tg.length - 1, Math.floor(k * tg.length / parts.length))], r = K.rngOf('swarm', k);
    const ta = Math.max(p.td + 0.14, REV0 + t.r * REVD);
    return { s: p.s, e: t.e, td: p.td, ta, c: [throat[0] + (r() - 0.5) * 130, throat[1] + (r() - 0.5) * 110], ph: r() * 6.28, sw: 5 + r() * 13, sz: 1.4 + r() * 2.8 };
  });
}
function drawSwarm(tt) {
  if (tt < TURN || tt > REV0 + REVD + 0.25) return;
  const ctx = pen.ctx, heads = new Path2D(), trail = new Path2D(), lands = new Path2D(), puffs = new Path2D();
  const at = (P, u) => { const a = (1 - u) * (1 - u), b = 2 * u * (1 - u), c = u * u, w = Math.sin(Math.PI * u) * P.sw * Math.sin(u * 7 + P.ph); return [a * P.s[0] + b * P.c[0] + c * P.e[0] + w * 0.6, a * P.s[1] + b * P.c[1] + c * P.e[1] + w]; };
  SW.forEach((P, k) => {
    if (tt < P.td) return;
    if (tt >= P.ta) { if (tt < P.ta + 0.09) lands.rect(P.e[0] - 1.3, P.e[1] - 1.3, 2.6, 2.6); return; }
    const u = E.ioQ(inv(P.td, P.ta, tt)), p = at(P, u);
    heads.rect(p[0] - P.sz / 2, p[1] - P.sz / 2, P.sz, P.sz);
    for (const [du, f] of [[0.03, 0.7], [0.06, 0.45]]) { if (u - du <= 0) continue; const q = at(P, u - du), s = P.sz * f; trail.rect(q[0] - s / 2, q[1] - s / 2, s, s); }
    if (k % 6 === 0) { const rr = 9 + (k % 5) * 3 + u * 10; puffs.moveTo(p[0] + rr, p[1]); puffs.arc(p[0], p[1], rr, 0, Math.PI * 2); }
  });
  ctx.save();
  ctx.fillStyle = pen.pattern('dust|' + PAL.line); ctx.globalAlpha = 0.2; ctx.fill(puffs);      // the stream has volume
  ctx.fillStyle = '#EEF1EA'; ctx.globalAlpha = 0.42; ctx.fill(trail);
  ctx.shadowColor = '#FFFFFF'; ctx.shadowBlur = 8 * PAL.glow;
  ctx.fillStyle = '#F7F7F0'; ctx.globalAlpha = 0.95; ctx.fill(heads);
  ctx.globalAlpha = 0.7; ctx.fill(lands);
  ctx.restore();
}
// coloured sticks and a crumb lying in the tray (the set; the moving stick, the snapped tip and the eraser are separate)
const TRAY_STICKS = [[-822, 421, 0.05, 86, 'white'], [-728, 423, -0.08, 58, 'yellow'], [652, 421, 0.06, 70, 'pink'], [742, 424, -0.04, 52, 'blue'], [806, 425, 0.3, 22, 'white']];
function drawTray() { TRAY_STICKS.forEach(([x, y, a, l, kind], i) => CHALK.stick(pen, [x, y], a, l, kind, 0, 'tray' + i, { lying: true, flat: true })); }

// ---------- setup: layouts, dust emissions, the swarm, the cue sheet ----------
function SETUP() {
  const board = CHALK.makeBoard(PAL, GEO.board, 1.25, ghosts);
  pen = new CHALK.ChalkPen(ctx, CW, CH, PAL, board);
  set = CHALK.makeSet(ctx);
  TL = pen.layout(TITLE.str, TITLE.x, TITLE.size, TITLE.font, 'left');
  CL = pen.layout(CODE.str, CODE.x, CODE.size, CODE.font, 'left');
  ML = pen.layout(MEL.str, MEL.x, MEL.size, MEL.font, 'center');
  OUTLINE = roundRectFrom(CARD.x, CARD.y, CARD.w, CARD.h, CARD.r); OUT_CUM = cumLen(OUTLINE);
  STRIKE = [CL.x0 + CL.xs[CL.chars.length] + 26, CODE.y - 26];
  { const s0y = STRIKE[1] - 4, a = 0.5 * TIP0.g, b = TIP0.v[1], c = s0y - (GEO.floor[0] + 8); const t = (-b + Math.sqrt(b * b - 4 * a * c)) / (2 * a); TIP_LAND = { t, x: STRIKE[0] + 2 + TIP0.v[0] * t }; }
  SW = buildSwarm();
  // dust: crumbs fall and settle on the tray, fine powder drifts and fades
  dust = new CHALK.Dust();
  const em = (t, x, y, n, o) => dust.emit(t, x, y, n, o);
  for (let k = Math.ceil(T_CUM[0] * 12); k * 12 <= TITLE_END * 12; k++) { const tt = D(k), h = headIn(TL, TITLE.y, TITLE.size, charsAt(tt, T_CUM), 0); em(tt, h[0], h[1] + 4, 6, { id: 'tw' + k, vx: 50, vy: 25 }); }
  for (let k = 26; k <= 31; k++) { const h = pointAt(OUTLINE, OUT_CUM, inv(OUT0, OUT1, D(k))); em(D(k), h[0], h[1], 5, { id: 'ow' + k, vx: 40, vy: 20 }); }
  DOTS.forEach((t0, i) => em(t0, CARD.x + 44 + i * 40, CARD.y + 38, 7, { id: 'dt' + i, vx: 90, vy: 60 }));
  for (let i = 0; i < CODE.str.length; i++) { if (CODE.str[i] === ' ') continue; em(D(TYPE0 + i), CL.x0 + (CL.xs[i] + CL.xs[i + 1]) / 2, CODE.y - 20, 5, { id: 'ty' + i, vx: 80, vy: 50 }); }
  em(TURN, STRIKE[0], STRIKE[1], 70, { id: 'snap', vx: 460, vy: 420, dy: -60, size: 2.6, crumb: 0.5, k: 2.8 });
  em(TURN, STRIKE[0], STRIKE[1], 40, { id: 'snap2', vx: 140, vy: 90, rx: 40, ry: 30, crumb: 0.1, life: 1.4 });
  for (let i = 2; i < CODE.str.length; i++) em(dissolveAt(i), CL.x0 + (CL.xs[i] + CL.xs[i + 1]) / 2, CODE.y - 26, 6, { id: 'dis' + i, vx: 50, vy: 30, rx: 30, ry: 40, crumb: 0.35 });
  em(REV0 + REVD, HERO_AT.x, HERO_AT.y + 2, 26, { id: 'land', vx: 260, vy: 70, rx: 140, ry: 6, crumb: 0.3, life: 0.9 });
  em(TURN + TIP_LAND.t, TIP_LAND.x, GEO.floor[0] + 8, 14, { id: 'tipland', vx: 150, vy: 110, crumb: 0.5 });
  for (let k = 65; k <= 74; k++) {                                       // the eraser sheds powder along its trailing edge
    const w = wipeAt(D(k)), ca = Math.cos(w.ang), sa = Math.sin(w.ang);
    for (let j = 0; j < 4; j++) { const o = (j / 3 - 0.5) * 210; em(D(k), w.pos[0] + ca * o, w.pos[1] + sa * o, 5, { id: 'er' + k + '_' + j, vx: 60, vy: 15, crumb: 0.4, size: 2.2 }); }
  }
  for (let k = 74; k <= 81; k++) { const h = headIn(ML, MEL.y, MEL.size, charsAt(D(k), M_CUM), 2); em(D(k), h[0], h[1] + 6, 6, { id: 'mw' + k, vx: 60, vy: 30, crumb: 0, life: 0.8 }); }   // powder only: nothing fast falls into the poster
  em(DROP1, STICK_REST[0] + 30, STICK_REST[1], 8, { id: 'drop', vx: 90, vy: 25, crumb: 0.3, life: 0.6 });

  // cue sheet: every event that draws also sounds (times snap to the drawing where it shows)
  for (let i = 0; i < TITLE.str.length; i++) {
    if (TITLE.str[i] === ' ' || T_CUM[i + 1] <= 0) continue;            // letters written before the film started are silent
    cue(Math.max(0, T_CUM[i]), 'chalk_stroke', i === 8 ? 0.9 : 0.62 + 0.1 * ((i * 7) % 3), { d: T_CUM[i + 1] - Math.max(0, T_CUM[i]) });
  }
  cue(T_CUM[9], 'chalk_squeak', 0.35);
  cue(FLY0, 'swish', 0.35);
  cue(OUT0, 'chalk_line', 0.8, { d: OUT1 - OUT0 });
  cue(BAR0, 'chalk_stroke', 0.6, { d: 0.12 });
  DOTS.forEach(t0 => cue(t0, 'chalk_tap', 0.75));
  for (let i = 0; i < CODE.str.length; i++) if (CODE.str[i] !== ' ') cue(D(TYPE0 + i), 'chalk_type', 0.55 + 0.25 * ((i * 5) % 3) / 2);
  cue(WIND0, 'riser', 0.45);
  cue(TURN, 'click', 1.0); cue(TURN, 'chalk_snap', 1.0); cue(TURN, 'dust_burst', 0.8);
  cue(TURN + 0.04, 'swarm', 0.75);
  cue(REV0 + REVD, 'pop', 0.7); cue(REV0 + REVD + 0.05, 'sparkle', 0.55);
  cue(TURN + TIP_LAND.t, 'chalk_tap', 0.6); cue(TURN + TIP_LAND.t + 0.18, 'chalk_tap', 0.3);
  cue(ER_UP0, 'swish', 0.4);
  WSEG.forEach(s => cue(WIPE0 + (WIPE1 - WIPE0) * s.c0 / WSEG.total, 'eraser', 0.8, { d: (WIPE1 - WIPE0) * s.l / WSEG.total }));
  cue(ER_BACK1, 'chalk_tap', 0.5);
  for (let i = 0; i < 3; i++) cue(M_CUM[i], 'chalk_stroke', 0.85, { d: M_DUR[i] });
  cue(SUB0, 'chalk_line', 0.35, { d: SUB1 - SUB0 });
  cue(UND0, 'chalk_stroke', 0.6, { d: UND1 - UND0 }); cue(UND0, 'shine', 0.35);
  cue(DROP1, 'chalk_tap', 0.55);
  CUES.sort((a, b) => a.t - b.t);
}

// ---------- the film ----------
function film(tt) {
  camera(camAt(tt));
  drawTitle(tt);
  drawCard(tt, false);
  drawWipe(tt);
  drawPoster(tt);
  drawHero(tt);
  drawImpact(tt);
  drawSwarm(tt);
  drawTray();
  dust.draw(pen, tt);
  // props in front of the board
  const tp = tipAt(tt);
  if (tp) CHALK.stick(pen, tp.tip, tp.ang, 34, 'white', tp.lift, 'tip', { lying: tp.lying, flat: true });
  const s = stickAt(tt);
  CHALK.stick(pen, s.tip, s.ang, s.len, 'white', s.lift, 'stick', { lying: s.lying, flat: tt >= TURN });
  drawEraser(tt);
  if (tt < 0) return;
}
function drawEraser(tt) {
  if (tt < ER_UP0 + 1 / 24 || tt >= ER_BACK1) { CHALK.eraser(pen, ER_HOME[0], ER_HOME[1], 0, 1, 'eraser', { tray: true }); return; }
  if (tt < WIPE0) { const f = E.ioQ(inv(ER_UP0, ER_UP1, tt)); CHALK.eraser(pen, lerp(ER_HOME[0], WIPE[0][0], f), lerp(ER_HOME[1] - 40, WIPE[0][1], f) - Math.sin(Math.PI * f) * 80, lerp(0, Math.PI / 2, f), 1, 'eraser', { lift: 0.8 * (1 - f) + 0.1 }); return; }
  if (tt < WIPE1) { const w = wipeAt(tt); CHALK.eraser(pen, w.pos[0], w.pos[1], w.ang, 1, 'eraser', { lift: 0 }); return; }
  const f = E.ioQ(inv(WIPE1, ER_BACK1, tt)), a = WIPE[WIPE.length - 1];
  CHALK.eraser(pen, lerp(a[0], ER_HOME[0], f), lerp(a[1], ER_HOME[1] - 40, f), lerp(Math.PI / 2, 0, f), 1, 'eraser', { lift: 0.6 * Math.sin(Math.PI * f) + 0.1 });
}

// ---------- scene table: names must match TIMING.scenes; the scenes are one continuous film ----------
const SCENES = { s1_title: film, s2_code: film, s3_turn: film, s4_poster: film };
function renderAt(t) {
  pen.frame(t);
  const tt = K.twos(t);
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  const sc = TIMING.scenes.find(s => t >= s.start && t < s.end) || TIMING.scenes[TIMING.scenes.length - 1];
  const fn = SCENES[sc.name];
  if (!fn) throw new Error('no scene function for «' + sc.name + '»');
  fn(tt, t);
  LIB.vignette(ctx);
}
