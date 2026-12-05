// scenes_infographic.js — style test «Инфографика» (10 s, 24 fps, no voice): colored-pencil infographic on warm notebook paper.
// One continuous sheet in 4 phases (methodology p. 17: up to 15 s = one scene in 3-4 phases), beats chained by form:
//   p1 0.0-2.4  title «Мультик кодом» + counter 2 582 строки кода; the bar under it fills with the count (= the code)
//   p2 2.4-4.4  title and counter fly into the left column; code card types `hero.wave()`; the bar is CUT into 24 frames,
//               one pair per drawing (the cut rhythm itself is «on twos»), counters «N кадров» / «N рисунков»
//   p3 4.4-7.0  THE TURN (click): the 12 wave drawings pop into the pairs, the hero lands in the placeholder box; a playhead
//               runs the strip in real time (24 cells/s, moves EVERY frame) while the hero changes pose every 2nd frame —
//               the pose under the playhead IS the hero's pose (callout lines from the cell to the hero)
//   p4 7.0-10   poster: «Инфографика» + «code-cartoon · ExampleProduct»; nothing fast moves
// Every number on screen comes from the methodology «Мультики кодом» (page in DATA). No Math.random, no clocks.
'use strict';
const { clamp, lerp, inv, E, tw } = K;
let pen;
const CUES = [];
window.CUES = CUES;
// the sound lands on the first drawing that shows the event: on twos that is ceil(t*12)/12, not t (pitfalls #66)
const G12 = x => Math.ceil(x * 12 - 1e-6) / 12;
const cue = (t, k, g = 1, extra) => CUES.push(Object.assign({ t: +G12(t).toFixed(3), k, g }, extra || {}));

// ---------- data: every number from the methodology (page) ----------
const DATA = {
  lines: 2582,     // a 20-second pencil cartoon = 2 582 lines of code (p. 2)
  seconds: 20,     // (p. 2)
  frames: 24,      // video: 24 frames per second (p. 6)
  drawings: 12,    // the drawing changes 12 times a second (p. 6, 23)
  hold: 2,         // each drawing is held for 2 frames (p. 6)
};

// ---------- Russian plural + digit grouping ----------
// plural(1,'строка','строки','строк') = 'строка'; 2-4 -> few; 0, 5-20, 11-14 -> many; 21 -> one, 22 -> few, 2582 -> few
function plural(n, one, few, many) {
  const a = Math.abs(Math.round(n)) % 100, b = a % 10;
  if (a > 10 && a < 20) return many;
  if (b === 1) return one;
  if (b >= 2 && b <= 4) return few;
  return many;
}
const NNBSP = ' ';                                          // narrow no-break space: Russian thousands separator
const groupDigits = n => String(Math.round(n)).replace(/\B(?=(\d{3})+(?!\d))/g, NNBSP);

// tabular number: Manrope digits are proportional (measured: «1» 0.45 em, «0» 0.67 em), so a running counter would swim.
// Every digit sits centred in a fixed slot; the number is right-aligned inside a block sized for the FINAL value, so the
// block (and whatever follows it) never moves while the counter runs. Returns the block width.
const SLOT = 0.64, SEP = 0.17;                                    // em; max digit width 0.674 em («0»)
function numW(str, size) { let w = 0; for (const c of str) w += c === NNBSP ? SEP * size : SLOT * size; return w; }
function drawNumber(value, finalValue, x, y, size, o = {}) {
  const s = groupDigits(value), total = numW(groupDigits(finalValue), size);
  let cx = x + total - numW(s, size);
  const chars = Array.from(s);
  chars.forEach((c, i) => {
    if (c === NNBSP) { cx += SEP * size; return; }
    const slot = chars.length - 1 - i;                           // seed per slot from the right: stable while digits change
    pen.text(c, cx + SLOT * size / 2, y, { size, font: 'sans', align: 'center', color: o.color, id: (o.id || 'num') + slot, alpha: o.alpha });
    cx += SLOT * size;
  });
  return total;
}

// ---------- timing (s): fixed beats, all key events on the twos grid ----------
const TM = {
  COUNT0: -0.25, COUNT1: 1.35,                                   // the counter starts before 0: the cover frame is mid-count
  FLIP0: 2.40, FLIP1: 2.80,                                      // title + counter fly into the left column
  CARD0: 2.70, TYPE0: 2.833, TYPE1: 3.333,                        // the card is drawn only after the title has flown past
  STATOUT: 6.30,                                                 // the counter line and the card leave: the poster takes the column
  SETTLE: 6.30,                                                  // the kicker slides down to head the poster title block
  CUT0: 35 / 12,                                                 // pair k is cut at CUT0 + k/12: one pair per drawing
  TURN: G12(4.4),                                                // the click: 44 % of 10 s (methodology: 35-45 %, p. 17)
  PLAY0: 57 / 12,                                                // playhead start (on the grid: pairs = drawings)
  LOOPS: 2,                                                      // 2 sweeps of 1 s = real time
  TITLE0: 6.50, TITLE1: 6.90, CREDIT0: 6.68, CREDIT1: 6.98,      // the poster is written by 7.0 (after the card has left)
  POSTER: 7.0,
};
TM.CUT1 = TM.CUT0 + 12 / 12;                                     // all 12 pairs cut
TM.PLAY1 = TM.PLAY0 + TM.LOOPS;                                  // playhead stops (6.75)

// ---------- layout (world = px at zoom 1; origin = frame centre; notebook grid 48 px is the modular grid) ----------
const COL_L = -864;                                              // left edge of the content (2 grid cells margin)
const STRIP = { x0: -864, pitch: 72, n: 24, cw: 64, y: 128, h: 96, b0: 108, b1: 244 };   // cells y 128..224, film band 108..244
const BRK = { y0: 254, y1: 276 };                                // pair brackets under the strip
const LAB = { y: 356, num: 96, txt: 70 };                        // bottom labels (text stays above y = 378: 85 % line)
const VF = { x0: 264, y0: -456, x1: 816, y1: 8 };                // placeholder box -> viewfinder of the hero
const CARD = { x: -864, y: -336, w: 720, h: 144, size: 80 };     // code card; the poster title takes its place
const HERO_AT = { x: 540, y: -18, s: 1.2 };
const TY = { L: 150, M: 104, S: 70, XL: 250 };                   // Manrope cap = 0.72 em: 108 / 75 / 50 / 180 px
const TITLE = 'Мультик кодом';
const cellX = i => STRIP.x0 + i * STRIP.pitch + (STRIP.pitch - STRIP.cw) / 2;

// ---------- the wave cycle: 12 drawings = 1 s, two swings; drawing 0 = arm up in the middle (the poster pose) ----------
function wavePose(k) {
  const a = 2 * Math.PI * k / 6;
  return {
    // the swing stays right of the face (-1.6 = straight up, -0.6 = up-right): at mini size an arm across the glasses reads
    // as a blot, not as a wave
    armR: { sh: -1.1 + 0.5 * Math.sin(a), el: -0.45 + 0.25 * Math.sin(a + 0.9) },
    armL: { sh: -2.35 + 0.07 * Math.sin(a + 2), el: 0.35 },       // the scroll bobs: secondary action
    spatAng: 0.1 + 0.45 * Math.sin(a + 0.9),                      // the hand lags behind the arm: overlapping action
    lean: 0.035 * Math.sin(a), squash: 0.015 * Math.cos(2 * a),
  };
}
const REST = { armR: { sh: -0.25, el: -0.3 }, armL: { sh: -2.35, el: 0.35 }, spatAng: 0.1, lean: 0, squash: 0 };

function SETUP() {
  pen = new PEN.Pen(ctx, CW, CH, PAL);
  // p1: the counter — ticks where the fill passes 500, 1000, ... ; pop on the total
  cue(0, 'pencil_long', 0.35);
  let prev = countAt(0);
  for (let d = 1; d <= Math.ceil(TM.COUNT1 * 12) + 1; d++) {
    const t = d / 12, v = countAt(t);
    for (let m = 500; m < DATA.lines; m += 500) if (prev < m && v >= m) cue(t, 'tick', 0.55 + m / 10000);
    if (prev < DATA.lines && v >= DATA.lines) cue(t, 'pop', 0.9);
    prev = v;
  }
  // p2
  cue(TM.FLIP0, 'whoosh', 0.45);
  cue(TM.CARD0, 'pencil_long', 0.3);
  cue(TM.TYPE0, 'type_run', 0.55);
  for (let k = 0; k < 12; k++) cue(TM.CUT0 + k / 12, 'tick', k % 2 ? 0.45 : 0.6, { p: 2400 + k * 60 });
  cue(TM.CUT1, 'pop', 0.8);
  // p3
  cue(TM.TURN, 'click', 0.8);
  cue(TM.TURN + 1 / 12, 'sparkle', 0.5);
  cue(TM.TURN + 2 / 12, 'pop', 0.7);
  cue(TM.PLAY0, 'projector', 0.6, { d: TM.LOOPS });
  // p4
  cue(TM.TITLE0, 'pencil_long', 0.45);
  cue(TM.CREDIT0, 'scribble', 0.3);
  cue(TM.POSTER, 'chime', 0.7);
}

// ---------- state helpers ----------
const countAt = tt => Math.round(DATA.lines * E.outC(inv(TM.COUNT0, TM.COUNT1, tt)));
const flipAt = tt => E.ioC(tw(tt, TM.FLIP0, TM.FLIP1 - TM.FLIP0, E.lin));
const pairsCut = tt => tt < TM.CUT0 ? 0 : Math.min(12, Math.floor((tt - TM.CUT0) * 12 + 1e-6) + 1);
// playhead cell from the RAW time t: it advances every frame (24 cells per second), the drawings only every 2nd frame
function playCell(t) {
  if (t < TM.PLAY0) return -1;
  const f = Math.floor((t - TM.PLAY0) * 24 + 1e-6);
  return f >= TM.LOOPS * 24 ? 0 : f % 24;
}

// ---------- camera ----------
function camera(c, warm) {
  K.applyCamera(ctx, CW, CH, c, CW / 1920);
  LIB.paperWorld(pen, c, warm);
}

// ---------- pieces ----------
function rr(x, y, w, h, r) { return PEN.rect(x, y, w, h, r); }

// title: p1 centred, big (L); flies into the top-left corner as a kicker (S)
const POSTER_DY = 54;                                            // the poster title block sits this much lower than the card
const settleAt = tt => E.ioC(tw(tt, TM.SETTLE, 0.32, E.lin));
function drawTitle(tt) {
  const k = flipAt(tt), size = lerp(TY.L, TY.S, k);
  const w1 = pen.textW(TITLE, TY.L, 'sans');
  const x = lerp(-w1 / 2, COL_L, k), y = lerp(-292, -384, k) + POSTER_DY * settleAt(tt);
  pen.text(TITLE, x, y, { size, font: 'sans', id: 'title' });
  // blue underline: drawn on at the start (before 0: half of it is on the cover), shrinks with the title
  const w = pen.textW(TITLE, size, 'sans'), uy = y + size * 0.2;
  pen.line([[x, uy + 4], [x + w * 0.55, uy], [x + w, uy + 3]], { w: lerp(8, 4.5, k), color: PAL.accent1, id: 'tline', gaps: 0, p: tw(tt, -0.3, 0.75, E.outQ) });
}

// counter: «2 582 строки кода» — XL centred in p1, M in the left column after the flip
function drawCounter(tt) {
  const out = tw(tt, TM.STATOUT, 0.22, E.lin);                   // leaves before the poster title is written
  if (out >= 1) return;
  const k = flipAt(tt), v = countAt(tt);
  const nsz = lerp(TY.XL, TY.M, k), lsz = TY.S, gap = lerp(34, 24, k);
  const finalLabel = plural(DATA.lines, 'строка', 'строки', 'строк') + ' кода';
  const W1 = numW(groupDigits(DATA.lines), TY.XL) + 34 + pen.textW(finalLabel, lsz, 'sans');
  const x = lerp(-W1 / 2, COL_L, k), y = lerp(62, -10, k) - 24 * E.inQ(out);
  pen.alphaMul = 1 - out;
  const bw = drawNumber(v, DATA.lines, x, y, nsz, { id: 'cnt' });
  pen.text(plural(v, 'строка', 'строки', 'строк') + ' кода', x + bw + gap, y, { size: lsz, font: 'sans', id: 'cntl' });
  pen.alphaMul = 1;
  // kicker above the number: «20 секунд мульта —» (p1 only; rides on the number while it fades in the flip)
  const ka = 1 - tw(tt, TM.FLIP0, 0.25, E.lin);
  if (ka > 0) {
    pen.alphaMul = ka;
    pen.text(`${DATA.seconds} ${plural(DATA.seconds, 'секунда', 'секунды', 'секунд')} мульта —`, x, y - nsz * 0.72 - 44, { size: TY.S, font: 'sans', id: 'kick', color: PAL.soft });
    pen.alphaMul = 1;
  }
}

// the film band: p1 a bar that fills with the count; p2 cut into 24 frames, a pair per drawing; p3 the drawings
function drawStrip(tt, t) {
  const L = STRIP.x0 - 12, R = STRIP.x0 + STRIP.n * STRIP.pitch + 12, B0 = STRIP.b0, B1 = STRIP.b1;
  const band = rr(L, B0, R - L, B1 - B0, 14);
  const bandP = tw(tt, -0.75, 0.6, E.lin);                       // already drawn on the cover frame
  pen.paper(band);
  const cut = pairsCut(tt);
  // the code fill (p1): blue colored pencil clipped to the count; the layout is fixed to the full bar (no swimming)
  const fillK = DATA.lines ? countAt(tt) / DATA.lines : 0;
  const fillFade = 1 - tw(tt, TM.CUT0 - 0.1, TM.CUT1 - TM.CUT0, E.lin);
  if (fillK > 0 && fillFade > 0) {
    const reg = PEN.toPath(rr(L, B0, (R - L) * fillK, B1 - B0, 14));
    pen.hatch(reg, PEN.bbox(band), { color: PAL.accent1, alpha: 0.55 * fillFade, gap: 4.2, w: 2.4, len: 60, cross: true, crossAngle: 0.5, id: 'barfill' });
  }
  // scale of the count: a notch at every 500 lines across the band edge + its value under the band (axis divisions, not
  // data); each appears when the fill passes it (a tick sound), all leave before the bar is cut into frames
  const tickA = 1 - tw(tt, TM.FLIP0 + 0.1, 0.35, E.lin);
  if (tickA > 0) for (let m = 500; m < DATA.lines; m += 500) {
    const x = L + (R - L) * m / DATA.lines, v = countAt(tt);
    if (v < m) continue;
    pen.alphaMul = tickA;
    pen.line([[x, B0 - 20], [x, B0 + 18]], { w: 3.4, id: 'dt' + m, gaps: 0, passes: 1 });
    pen.line([[x, B1 - 18], [x, B1 + 20]], { w: 3.4, id: 'db' + m, gaps: 0, passes: 1 });
    const s = groupDigits(m), sz = 68;
    drawNumber(m, m, x - numW(s, sz) / 2, B1 + 92, sz, { id: 'sc' + m, color: PAL.soft });
    pen.alphaMul = 1;
  }
  // cells: outlines, perforation, pair tint, brackets — pair k appears at CUT0 + k/12
  for (let k = 0; k < cut; k++) {
    const kt = TM.CUT0 + k / 12;
    if (tt < kt) continue;
    const xa = cellX(2 * k), xb = cellX(2 * k + 1);
    const fresh = tt < kt + 1 / 12;                               // its first drawing: stamped 10 % bigger, then settles
    if (fresh) { const cx = (xa + xb + STRIP.cw) / 2, cy = STRIP.y + STRIP.h / 2; ctx.save(); ctx.translate(cx, cy); ctx.scale(1.1, 1.1); ctx.translate(-cx, -cy); }
    if (k % 2 === 0) {                                           // alternating pair tint: «these two frames are one drawing»
      const tint = rr(xa - 3, STRIP.y - 3, xb + STRIP.cw - xa + 6, STRIP.h + 6, 8);
      pen.hatch(PEN.toPath(tint), PEN.bbox(tint), { color: PAL.accent1, alpha: 0.22, gap: 5, w: 1.6, len: 50, id: 'tint' + k, angle: -0.9 });
    }
    for (const i of [2 * k, 2 * k + 1]) {
      const c = rr(cellX(i), STRIP.y, STRIP.cw, STRIP.h, 6);
      pen.paper(c);
      if (k % 2 === 0) pen.hatch(PEN.toPath(c), PEN.bbox(c), { color: PAL.accent1, alpha: 0.12, gap: 6, w: 1.4, len: 40, id: 'ctint' + i, angle: -0.9 });
      pen.shape(c, { w: 2.4, id: 'cell' + i, gaps: 0 });
      for (const [px, py] of [[cellX(i) + 10, B0 + 5], [cellX(i) + 38, B0 + 5], [cellX(i) + 10, B1 - 15], [cellX(i) + 38, B1 - 15]]) pen.solid(rr(px, py, 16, 10, 3), PAL.line, 0.55);
    }
    // bracket under the pair
    const bx0 = xa + 4, bx1 = xb + STRIP.cw - 4, bm = (bx0 + bx1) / 2;
    pen.line([[bx0, BRK.y0], [bx0, BRK.y1 - 6], [bx0 + 6, BRK.y1], [bm - 8, BRK.y1], [bm, BRK.y1 + 5], [bm + 8, BRK.y1], [bx1 - 6, BRK.y1], [bx1, BRK.y1 - 6], [bx1, BRK.y0]],
      { w: 2.6, id: 'brk' + k, gaps: 0, color: k % 2 === 0 ? PAL.accent1 : PAL.line });
    if (fresh) ctx.restore();
  }
  pen.shape(band, { w: 3.2, id: 'band', p: bandP, gaps: 1 });
  // p3: the 12 drawings pop into the pairs (3 pairs per drawing), each pair = one drawing, held for 2 frames
  if (tt >= TM.TURN) {
    const pc = playCell(t), cur = pc >= 0 && t < TM.PLAY1 + 0.25 ? Math.floor(pc / 2) : -1;
    const hlA = 1 - tw(tt, TM.PLAY1, 0.2, E.lin);
    for (let k = 0; k < 12; k++) {
      const kt = TM.TURN + 1 / 12 + Math.floor(k / 3) / 12;
      if (tt < kt) continue;
      const pop = tt < kt + 1 / 12 ? 1.18 : 1;                   // one drawing of overshoot, then settle
      if (k === cur && hlA > 0) {                                 // the pair under the playhead: warm highlight
        const hl = rr(cellX(2 * k) - 5, STRIP.y - 5, 2 * STRIP.pitch - (STRIP.pitch - STRIP.cw) + 10, STRIP.h + 10, 9);
        pen.alphaMul = hlA; pen.hatch(PEN.toPath(hl), PEN.bbox(hl), { color: PAL.warm, alpha: 0.75, gap: 3.6, w: 2.4, len: 40, cross: true, crossAngle: 0.5, id: 'hl' + k }); pen.alphaMul = 1;
      }
      for (const i of [2 * k, 2 * k + 1]) miniHero(i, k, pop);
    }
  }
}

// a mini hero = drawing k inside cell i; both cells of a pair use the same id -> the same drawing to the pixel
function miniHero(i, k, pop) {
  const x = cellX(i), c = rr(x, STRIP.y, STRIP.cw, STRIP.h, 6);
  ctx.save(); ctx.clip(PEN.toPath(c));
  const wm = pen.wMul; pen.wMul = wm * 1.7;                       // bolder lines at small scale
  HERO.draw(pen, Object.assign({ x: x + STRIP.cw * 0.43, y: STRIP.y + STRIP.h - 6, s: 0.245 * pop, color: 1, id: 'mini' + k,
    airpods: false, scroll: false, look: [0, -0.2], shape: 'smile' }, wavePose(k)));
  pen.wMul = wm;
  ctx.restore();
}

// the code card: drawn on in p2, types `hero.wave()`, runs on the click; erased for the poster title
function drawCard(tt) {
  if (tt < TM.CARD0) return;
  const out = tw(tt, TM.STATOUT, TM.TITLE0 - TM.STATOUT, E.lin);  // card leaves before the poster title is written
  if (out >= 1) return;
  const C = CARD, R = rr(C.x, C.y, C.w, C.h, 20), p = tw(tt, TM.CARD0, 0.3, E.lin) * (1 - out);
  pen.alphaMul = p; pen.paper(R); pen.alphaMul = 1;               // the grid under the card fades with the outline (no early eraser)
  const sh = [[C.x + C.w, C.y + 14], [C.x + C.w + 12, C.y + 26], [C.x + C.w + 12, C.y + C.h + 12], [C.x + 26, C.y + C.h + 12], [C.x + 14, C.y + C.h], [C.x + C.w, C.y + C.h]];
  pen.hatch(PEN.toPath(sh), PEN.bbox(sh), { color: PAL.line, alpha: 0.4 * p, gap: 4.5, w: 1.2, id: 'cardsh', angle: -0.8, len: 30 });
  pen.shape(R, { w: 3, id: 'card', p, gaps: 1 });
  // code: prompt + call; typed while TYPE0..TYPE1; un-typed (backspace) when the card leaves
  const code = 'hero.wave()', y = C.y + C.h * 0.64, x0 = C.x + 40;
  const ran = tt >= TM.TURN;
  const shown = Math.round(code.length * tw(tt, TM.TYPE0, TM.TYPE1 - TM.TYPE0, E.lin) * (1 - E.inQ(out * 1.6 > 1 ? 1 : out * 1.6)));
  // prompt: «>» before the click, a warm play triangle after
  if (!ran) pen.text('>', x0, y, { size: C.size, font: 'code', color: PAL.soft, id: 'prompt', p: tw(tt, TM.CARD0 + 0.1, 0.12, E.lin) });
  else {
    const tri = [[x0 + 6, y - 50], [x0 + 46, y - 26], [x0 + 6, y - 2], [x0 + 6, y - 50]];
    pen.alphaMul = 1 - out; pen.solid(tri, PAL.warm2, 0.9); pen.shape(tri, { w: 2.6, id: 'play', gaps: 0, color: PAL.warm2 }); pen.alphaMul = 1;
  }
  const xc = x0 + pen.textW('> ', C.size, 'code');
  if (shown > 0) {
    const s = code.slice(0, shown), dot = s.indexOf('.');
    pen.text(dot < 0 ? s : s.slice(0, dot), xc, y, { size: C.size, font: 'code', id: 'code1' });
    if (dot >= 0) pen.text(s.slice(dot), xc + pen.textW('hero', C.size, 'code'), y, { size: C.size, font: 'code', color: ran ? PAL.warm2 : PAL.accent1, id: 'code2' });
  }
  // cursor: blinks 2x a second while waiting for the click (on twos: 3 drawings on, 3 off)
  const cx = xc + pen.textW(code.slice(0, shown), C.size, 'code') + 6;
  if (tt >= TM.TYPE0 && !ran && (tt < TM.TYPE1 || Math.floor(tt * 12) % 6 < 3)) pen.line([[cx, y - 60], [cx, y + 10]], { w: 5, id: 'cursor', gaps: 0, color: PAL.accent1 });
  // the run: a warm underline swept under the call on the click
  if (ran && out < 1) pen.line([[xc, y + 22], [xc + pen.textW(code, C.size, 'code'), y + 18]], { w: 6, color: PAL.warm2, id: 'runline', gaps: 0, p: tw(tt, TM.TURN, 0.17, E.outQ) * (1 - out) });
}

// placeholder box (p2) -> viewfinder corners (p3): «the picture will be here», then the picture
function drawFrameBox(tt) {
  if (tt < TM.CARD0) return;
  const { x0, y0, x1, y1 } = VF, p = tw(tt, TM.CARD0 + 0.1, 0.4, E.lin);
  const k = tw(tt, TM.TURN, 0.25, E.outQ);                        // 0 = box with an X, 1 = four corners
  // the X un-draws in two drawings from the click (it is gone on the 3rd drawing)
  const X = tt < TM.TURN ? 1 : tt < TM.TURN + 1 / 12 ? 0.55 : tt < TM.TURN + 2 / 12 ? 0.2 : 0;
  if (X > 0) {
    pen.line([[x0 + 14, y0 + 14], [x1 - 14, y1 - 14]], { w: 2, color: PAL.guide, id: 'phx1', gaps: 0, passes: 1, p: p * X, alpha: 0.85 });
    pen.line([[x1 - 14, y0 + 14], [x0 + 14, y1 - 14]], { w: 2, color: PAL.guide, id: 'phx2', gaps: 0, passes: 1, p: p * X, alpha: 0.85 });
  }
  // the four sides contract into corners: corner arm length goes from half the side to 48
  const ax = lerp((x1 - x0) / 2, 48, k), ay = lerp((y1 - y0) / 2, 48, k);
  const col = k > 0 ? PAL.warm2 : PAL.guide, w = lerp(2.2, 5, k);
  const corners = [[x0, y0, 1, 1], [x1, y0, -1, 1], [x1, y1, -1, -1], [x0, y1, 1, -1]];
  corners.forEach(([cx, cy, sx, sy], i) => pen.line([[cx + sx * ax, cy], [cx, cy], [cx, cy + sy * ay]], { w, color: col, id: 'vf' + i, gaps: 0, p, passes: k > 0 ? 2 : 1, alpha: k > 0 ? 0.95 : 0.85 }));
}

// the hero: lands on the click, waves in sync with the playhead, holds drawing 0 for the poster
function drawHero(tt, t) {
  if (tt < TM.TURN) return;
  const land = inv(TM.TURN, TM.TURN + 0.33, tt);
  const pc = playCell(t);
  let pose;
  if (tt < TM.PLAY0) {                                           // arm rises into drawing 0 while landing
    const a = E.outBack(inv(TM.TURN + 0.1, TM.PLAY0, tt)), p0 = wavePose(0);
    pose = { armR: { sh: lerp(REST.armR.sh, p0.armR.sh, a), el: lerp(REST.armR.el, p0.armR.el, a) }, spatAng: lerp(0.1, p0.spatAng, a), lean: 0, squash: 0 };
  } else pose = wavePose(Math.floor(pc / 2));                     // the drawing under the playhead (0 after the stop)
  const sq = tt < TM.TURN + 0.33 ? lerp(-0.1, 0, E.outQ(land)) + (land > 0.6 ? 0.06 * Math.sin(Math.PI * inv(0.6, 1, land)) : 0) : pose.squash;
  HERO.draw(pen, Object.assign({}, pose, {
    x: HERO_AT.x, y: HERO_AT.y, s: HERO_AT.s * lerp(0.82, 1, E.outBack(land)), color: 1, id: 'hero', squash: sq,
    reveal: lerp(0.55, 1, E.outQ(inv(TM.TURN, TM.TURN + 0.25, tt))), look: tt < TM.PLAY0 ? [-0.7, 0.5] : [0, -0.1],
    shape: tt < TM.TURN + 0.4 ? 'o' : 'smile', brow: tt < TM.PLAY0 ? 0.6 : 0.2, blink: 0,
  }));
  // landing sparkles: warm, drawn on one after another, gone in half a second
  const spk = inv(TM.TURN + 1 / 12, TM.TURN + 0.6, tt);
  if (spk > 0 && spk < 1) {
    pen.alphaMul = 1 - E.inQ(spk);
    [[-205, -335], [195, -365], [235, -130], [-235, -95]].forEach(([dx, dy], i) =>
      LIB.sparkle(pen, HERO_AT.x + dx, HERO_AT.y + dy, 34, tw(tt, TM.TURN + 1 / 12 + i / 24, 0.12, E.lin), 'spk' + i, PAL.warm2));
    pen.alphaMul = 1;
  }
}

// playhead (moves every frame) + callout from the cell under it to the hero's frame
function drawPlayhead(tt, t) {
  if (t < TM.PLAY0) return;
  const a = 1 - tw(tt, TM.PLAY1, 0.2, E.lin);
  if (a <= 0) return;
  const c = playCell(t), x = cellX(c), xm = x + STRIP.cw / 2;
  pen.alphaMul = a;
  // callout: cell top corners -> viewfinder bottom corners, a faint warm beam between
  const beam = [[x, STRIP.y], [VF.x0, VF.y1], [VF.x1, VF.y1], [x + STRIP.cw, STRIP.y]];
  pen.solid(beam, PAL.warm, 0.1);
  pen.line([[x, STRIP.y], [VF.x0, VF.y1]], { w: 2.2, color: PAL.warm2, id: 'co1', gaps: 0, passes: 1, alpha: 0.8 });
  pen.line([[x + STRIP.cw, STRIP.y], [VF.x1, VF.y1]], { w: 2.2, color: PAL.warm2, id: 'co2', gaps: 0, passes: 1, alpha: 0.8 });
  // the playhead: a line through the strip and a triangle below it
  pen.line([[xm, STRIP.b0 - 10], [xm, STRIP.b1 + 6]], { w: 4, color: PAL.warm2, id: 'phl', gaps: 0 });
  const tri = [[xm - 13, STRIP.b1 + 26], [xm + 13, STRIP.b1 + 26], [xm, STRIP.b1 + 6], [xm - 13, STRIP.b1 + 26]];
  pen.solid(tri, PAL.warm2, 0.9); pen.shape(tri, { w: 2.2, color: PAL.warm2, id: 'pht', gaps: 0 });
  // the frame under the playhead: a warm outline
  pen.shape(rr(x - 2, STRIP.y - 2, STRIP.cw + 4, STRIP.h + 4, 7), { w: 3.6, color: PAL.warm2, id: 'phc', gaps: 0 });
  pen.alphaMul = 1;
}

// bottom labels: counters while the bar is cut, then «24 кадра = 1 с» and «12 рисунков по 2 кадра»
function drawLabels(tt) {
  const cut = pairsCut(tt);
  if (cut <= 0) return;
  const done = tt >= TM.CUT1, sp = tw(tt, TM.CUT1, 0.3, E.lin);
  const nF = cut * DATA.hold, nD = cut;
  // left: «N кадров» (+ «= 1 с»)
  let bw = drawNumber(nF, DATA.frames, COL_L, LAB.y, LAB.num, { id: 'lf' });
  let x = COL_L + bw + 18;
  const r1 = pen.text(plural(nF, 'кадр', 'кадра', 'кадров'), x, LAB.y, { size: LAB.txt, font: 'sans', id: 'lfw' });
  if (done) pen.text('= 1 с', x + pen.textW(plural(DATA.frames, 'кадр', 'кадра', 'кадров'), LAB.txt, 'sans') + 22, LAB.y, { size: LAB.txt, font: 'sans', id: 'lfs', color: PAL.soft, p: sp });
  // right: «N рисунков» (+ «по 2 кадра»), right-aligned to the content edge; space reserved for the final text
  const suf = `по ${DATA.hold} ${plural(DATA.hold, 'кадру', 'кадра', 'кадров')}`;
  const wordF = plural(DATA.drawings, 'рисунок', 'рисунка', 'рисунков');
  const totalW = numW(String(DATA.drawings), LAB.num) + 18 + pen.textW(wordF, LAB.txt, 'sans') + 22 + pen.textW(suf, LAB.txt, 'sans');
  const xr = -COL_L - totalW;
  bw = drawNumber(nD, DATA.drawings, xr, LAB.y, LAB.num, { id: 'ld', color: PAL.accent1 });
  pen.text(plural(nD, 'рисунок', 'рисунка', 'рисунков'), xr + bw + 18, LAB.y, { size: LAB.txt, font: 'sans', id: 'ldw', color: PAL.accent1 });
  if (done) pen.text(suf, xr + bw + 18 + pen.textW(wordF, LAB.txt, 'sans') + 22, LAB.y, { size: LAB.txt, font: 'sans', id: 'lds', color: PAL.soft, p: sp });
  return r1;
}

// poster title in the card's place: «Инфографика» + «code-cartoon · ExampleProduct»
function drawPoster(tt) {
  if (tt < TM.TITLE0) return;
  const y = CARD.y + 108 + POSTER_DY;
  pen.text('Инфографика', COL_L, y, { size: TY.L, font: 'sans', id: 'ptitle', p: tw(tt, TM.TITLE0, TM.TITLE1 - TM.TITLE0, E.lin) });
  const w = pen.textW('Инфографика', TY.L, 'sans');
  pen.line([[COL_L, y + 40], [COL_L + w * 0.5, y + 36], [COL_L + w, y + 39]], { w: 7, color: PAL.warm2, id: 'pul', gaps: 0, p: tw(tt, TM.TITLE1 - 0.1, 0.18, E.outQ) });
  pen.text('code-cartoon · ExampleProduct', COL_L, y + 112, { size: TY.S, font: 'sans', id: 'pcred', color: PAL.soft, p: tw(tt, TM.CREDIT0, TM.CREDIT1 - TM.CREDIT0 - 0.04, E.lin) });
}

// construction lines: each phase starts with pale layout guides of its modules, they fade as the content lands
function drawGuides(tt) {
  const g1 = 1 - tw(tt, 0.5, 0.7, E.lin);
  if (g1 > 0) pen.guides([
    [[0, -500], [0, 300]],                                       // p1 is centred: the axis
    PEN.rect(-600, -420, 1200, 160, 0), PEN.rect(-620, -190, 1240, 280, 0),
  ], g1, 'g1');
  const g2 = tw(tt, TM.FLIP0, 0.2, E.lin) * (1 - tw(tt, 3.0, 0.6, E.lin));
  if (g2 > 0) pen.guides([
    [[COL_L, -500], [COL_L, 400]], [[VF.x0 - 48, -500], [VF.x0 - 48, 60]],
    [[-960, LAB.y], [960, LAB.y]], [[-960, CARD.y], [-60, CARD.y]],
  ], g2, 'g2');
}

// ======================= the sheet =======================
function sheet(tt, t) {
  // camera: static — the sheet is grid-locked (a punch-in on the click pushed the left column into the 5 % edge margin)
  const cam = { x: 0, y: 0, zoom: 1 };
  const warm = lerp(0.3, 1, tw(tt, TM.TURN, 0.5, E.lin));        // cool before the turn, warm after (p. 17)
  camera(cam, warm);
  drawGuides(tt);
  drawStrip(tt, t);
  drawLabels(tt);
  drawFrameBox(tt);
  drawCard(tt);
  drawPoster(tt);
  drawTitle(tt);
  drawCounter(tt);
  drawPlayhead(tt, t);
  drawHero(tt, t);
}

// ---------- scene table: all four phases are one continuous sheet ----------
const SCENES = { p1_count: sheet, p2_strip: sheet, p3_turn: sheet, p4_poster: sheet };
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
