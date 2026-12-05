// scenes_ink.js — 10 s style test «Тушь»: bold black brush ink on washi, one red accent from the turn on.
// 0–2.4 the title «Мультик кодом» is brushed stroke by stroke (first frame: the first stroke and a blot are already on
// the sheet); its flourish underline becomes the header bar of a code card while the letters dry out into streaks.
// 2.4–4.4 the card is brushed around the bar, `hero.wave()` is typed. 4.4 THE TURN: Enter -> the card bursts into an
// ink splash (one negative flash drawing), the ink flows back and sets into the egg-Socrates, an enso is brushed around
// him, the red laurel is dabbed on, he waves; the camera slides, «Тушь» is brushed, the red seal is stamped (6.92).
// 7–10 static poster. No voice: every time is a tick (n/12) or a scene bound from TIMING.
'use strict';
const { clamp, lerp, inv, E, tw } = K;
const PALI = { name: 'ink', dark: false, paper: '#F9F7F1', line: '#151311', guide: '#9A948C' };
const RED = HEROI.RED;
let pen;
const CUES = [];
window.CUES = CUES;
// the sound lands on the first drawing that shows the event (twos): ceil(t*12)/12
const cue = (t, k, g = 1, extra) => CUES.push(Object.assign({ t: +(Math.ceil(t * 12 - 1e-6) / 12).toFixed(3), k, g }, extra || {}));
const tk = n => n / 12;

// ---------- time anchors (ticks) ----------
const W1 = [-0.3, 1.0], W2 = [0.42, 1.36];                 // word progress windows: «Мультик», «кодом»
const UL0 = tk(15.5), UL1 = tk(18.5);                       // flourish underline 1.29–1.54
const ER0 = tk(24), ER1 = tk(28);                           // letters dry out 2.0–2.33 (last S1 drawing 2.333)
const MO0 = tk(24), MO1 = tk(27);                           // underline -> header bar, done one drawing before the cut
const CU0 = tk(29), CU1 = tk(34);                           // card outline 2.417–2.833
const TY0 = tk(35), CODE = 'hero.wave()';                   // one character per drawing: 2.917–3.75
const ENTER = tk(51), TURN = tk(53);                        // Enter 4.25, burst = first S3 drawing 4.417
const SPLASH_END = tk(55), MORPH0 = tk(55), MORPH1 = tk(58), WHITE0 = tk(58), WHITE1 = tk(60);
const BODY = tk(60), ENSO0 = tk(60), ENSO1 = tk(65), LAUREL0 = tk(63), LAUREL1 = tk(68);
const WAVE0 = tk(65), PAN0 = tk(70), PAN1 = tk(76), TUSH0 = tk(72), TUSH1 = tk(81), SMALL0 = tk(78), SMALL1 = tk(82);
const SEAL = tk(83), POSTER = tk(84);                       // seal impact 6.917; from 7.0 nothing fast moves

// ---------- layout (16:9 world, origin = frame centre) ----------
const TITLE = { l1: { x: 0, y: -40, size: 210 }, l2: { x: 30, y: 228, size: 210 }, w: 46 };
const UL = [[-460, 318], [-160, 300], [170, 307], [480, 295]];
const BAR = [[-548, -112], [0, -114], [548, -109]];
const CARD = { x0: -520, x1: 520, y0: -112, y1: 198, cx: 0, cy: 30 };
const CODEPOS = { x: -400, y: 96, size: 112 };
const SPL = { x: 0, y: 20, R: 225 };
const HERO_AT = { x: 0, y: 300, s: 1.6 };
const ENSO = { x: 0, y: 6, rx: 345, ry: 330 };
const POST = { x: 900, y: 46, size: 210, sy1: 158, sy2: 244, seal: [1290, 200], sealS: 150 };
let PL1, PL2, PLT, ULP, BARP;

function resampleN(pts, n) {                                    // n points by arc-length share (for morphs)
  const R = PEN.resample(pts, PEN.polyLen(pts) / (n - 1));
  while (R.length < n) R.push(R[R.length - 1]);
  return R.slice(0, n);
}
function SETUP() {
  pen = new INK.InkPen(ctx, CW, CH, PALI);
  PL1 = INKFONT.plan('Мультик', TITLE.l1.size, { align: 'center', overlap: 0.5 });
  PL2 = INKFONT.plan('кодом', TITLE.l2.size, { align: 'center', overlap: 0.5 });
  PLT = INKFONT.plan('Тушь', POST.size, { align: 'center', overlap: 0.35 });
  ULP = resampleN(PEN.spline(UL, 10), 48); BARP = resampleN(PEN.spline(BAR, 10), 48);
  // ---- sound cue sheet ----
  cue(0, 'drop', 0.9);
  const strokeCues = (pl, win, g) => pl.strokes.forEach((s, i) => { const t = lerp(win[0], win[1], s.a); if (t >= 0) cue(t, 'brush', g, { v: i }); });
  strokeCues(PL1, W1, 0.55); strokeCues(PL2, W2, 0.5);
  cue(UL0, 'brush_long', 0.8);
  cue(ER0, 'erode', 0.7); cue(MO0, 'swish', 0.5);
  cue(CU0, 'brush_long', 0.7);
  [0, 1, 2].forEach(i => cue(tk(30 + i), 'drop', 0.35, { v: 10 + i }));
  for (let i = 0; i < CODE.length; i++) cue(TY0 + tk(i), 'key', 0.75, { v: i });
  cue(ENTER, 'enter', 0.9);
  cue(TURN, 'click', 1.0); cue(TURN, 'splash', 1.0);
  cue(MORPH0, 'suck', 0.8); cue(MORPH1, 'thump', 0.8);
  cue(ENSO0, 'brush_long', 0.9);
  for (let i = 0; i < 7; i++) cue(lerp(LAUREL0, LAUREL1, (0.15 + i * 0.1) / 1.0), 'dab', 0.6, { v: i });
  cue(PAN0, 'swish', 0.45);
  PLT.strokes.forEach((s, i) => cue(lerp(TUSH0, TUSH1, s.a), 'brush', 0.75, { v: 30 + i }));
  [0, 1, 2, 3].forEach(i => cue(SMALL0 + tk(i), 'key', 0.35, { v: 40 + i }));
  cue(SEAL, 'stamp', 1.0);
}

// ---------- camera ----------
function camera(c) { K.applyCamera(ctx, CW, CH, c, CW / (FMT === 'port' ? 1080 : 1920)); INK.paperWorld(pen, c); }
const pushCam = tt => ({ x: 0, y: 0, zoom: 1 + 0.06 * clamp(tt / TURN) });           // slow push-in until the turn
function shake(tt) {                                              // impact shake: 4 drawings, decaying
  const k = inv(TURN, TURN + tk(4), tt);
  if (k <= 0 || k >= 1) return [0, 0];
  const r = K.rngOf('shake', pen.d), a = 16 * (1 - k);
  return [(r() - 0.5) * 2 * a, (r() - 0.5) * 2 * a];
}

// ---------- S1: the title is brushed ----------
function title(tt, erodeK) {
  const er = (i, s) => erodeK ? clamp((tt - ER0 - i * 0.003) / 0.163) : 0;   // all gone by 2.25, one drawing before the cut
  INKFONT.write(pen, PL1, TITLE.l1.x, TITLE.l1.y, inv(W1[0], W1[1], tt), { w: TITLE.w, id: 'l1', erode: er });
  INKFONT.write(pen, PL2, TITLE.l2.x, TITLE.l2.y, inv(W2[0], W2[1], tt), { w: TITLE.w, id: 'l2', erode: (i, s) => er(i + 18, s) });
}
function barAt(tt) {                                             // the flourish / header bar: one stroke, one id
  const m = E.ioC(inv(MO0, MO1, tt));
  const pts = ULP.map((p, i) => [lerp(p[0], BARP[i][0], m), lerp(p[1], BARP[i][1], m)]);
  return { pts, w: lerp(30, 66, m), p: tw(tt, UL0, UL1 - UL0, E.lin) };
}
function drawBar(b, extra) { pen.brush(b.pts, Object.assign({ w: b.w, id: 'bar', p: b.p, dry: 0.5, dryAmt: 0.92, head: 0.3, tail: 0.55, streak: 1.4 }, extra || {})); }
function s1(tt) {
  camera(pushCam(tt));
  pen.splat(-560, -230, 70, { id: 'blot0', blob: false, k: 1, drops: 12, specks: 46 });   // the first frame is not empty
  pen.splat(-598, -238, 26, { id: 'blotM', k: 1, drops: 6, specks: 18 });                 // the blot where the brush touched down
  pen.splat(640, 260, 50, { id: 'blot1', blob: false, k: inv(tk(14), tk(17), tt), drops: 8, specks: 30, dir: 0.3, bias: 0.5 });
  title(tt, tt >= ER0);
  if (tt >= UL0) drawBar(barAt(tt));
}

// ---------- S2: the code card ----------
function cardU() {
  const { x0, x1, y0, y1 } = CARD, r = 28, P = [[x0 + 4, y0 + 10]];
  for (let i = 0; i <= 8; i++) { const a = Math.PI - i / 8 * Math.PI / 2; P.push([x0 + r + Math.cos(a) * r, y1 - r + Math.sin(-a) * -r]); }
  for (let i = 0; i <= 8; i++) { const a = Math.PI / 2 - i / 8 * Math.PI / 2; P.push([x1 - r + Math.cos(a) * r, y1 - r + Math.sin(a) * r]); }
  P.push([x1 - 2, y0 + 12]);
  return P;
}
function card(tt, burst) {
  const e = burst ? clamp(burst) : 0, ctx = pen.ctx;
  ctx.save();
  if (e > 0) { const s = 1 + e * 0.3; ctx.translate(CARD.cx, CARD.cy); ctx.scale(s, s); ctx.translate(-CARD.cx, -CARD.cy); }
  const nudge = tt >= ENTER && tt < TURN ? 7 : 0;
  ctx.translate(0, nudge);
  const sh = PEN.rect(CARD.x0 + 22, CARD.y0 + 26, CARD.x1 - CARD.x0, CARD.y1 - CARD.y0, 24);
  if (tt >= CU1 - tk(1) && e < 0.5) pen.wash(sh, { alpha: 0.13 * (1 - e * 2), edge: false });
  const body = PEN.rect(CARD.x0, CARD.y0, CARD.x1 - CARD.x0, CARD.y1 - CARD.y0, 24);
  pen.paper(body);
  pen.brush(cardU(), { w: 22, id: 'cardU', p: tw(tt, CU0, CU1 - CU0, E.lin), dry: 0.62, dryAmt: 0.9, head: 0.3, tail: 0.5, erode: e });
  drawBar({ pts: BARP, w: 66, p: 1 }, { erode: e });
  // window dots: negative (paper) circles in the black bar
  if (e < 0.6) [0, 1, 2].forEach(i => {
    if (tt < tk(30 + i)) return;
    ctx.save(); ctx.globalAlpha = 1 - e; ctx.fillStyle = pen.paperPat;
    ctx.beginPath(); ctx.ellipse(-482 + i * 46, -112, 13, 12.5, 0, 0, 6.283); ctx.fill(); ctx.restore();
  });
  // the code line, typed one character per drawing; a grey prompt dab; a blinking block cursor
  const n = clamp(Math.floor((tt - TY0) * 12 + 1e-6) + 1, 0, CODE.length);
  if (tt >= TY0 - tk(1)) pen.brush([[-478, 64], [-452, 78], [-478, 92]], { w: 11, id: 'prompt', alpha: 0.45 * (1 - e), dry: 0.7, head: 0.2 });
  if (n > 0 && e < 0.7) {
    ctx.save(); ctx.shadowColor = 'rgba(21,19,17,0.45)'; ctx.shadowBlur = 2.5;
    pen.text(CODE.slice(0, n), CODEPOS.x, CODEPOS.y, { size: CODEPOS.size, font: 'codeb', id: 'code', boil: 0.6, alpha: 0.97 * (1 - e * 1.4) });
    ctx.restore();
  }
  const blinkOn = Math.floor(tt * 4 + 1e-6) % 2 === 0 || (tt >= TY0 && tt < TY0 + tk(CODE.length));
  if (tt >= CU1 && tt < TURN && blinkOn) {
    const cx = CODEPOS.x + pen.textW(CODE.slice(0, n), CODEPOS.size, 'codeb') + 10;
    pen.solid(PEN.rect(cx, CODEPOS.y - 84, 52, 98, 3), PALI.line, 0.92);
  }
  ctx.restore();
}
function s2(tt) {
  camera(pushCam(tt));
  pen.splat(-560, -230, 70, { id: 'blot0', blob: false, k: 1, drops: 12, specks: 46, alpha: 1 - inv(tk(29), tk(33), tt) });
  pen.splat(-598, -238, 26, { id: 'blotM', k: 1, drops: 6, specks: 18, alpha: 1 - inv(tk(29), tk(33), tt) });
  pen.splat(640, 260, 50, { id: 'blot1', blob: false, k: 1, drops: 8, specks: 30, dir: 0.3, bias: 0.5, alpha: 1 - inv(tk(29), tk(33), tt) });
  card(tt, 0);
}

// ---------- S3 + S4: the turn, the hero, the poster ----------
function heroCfg(tt) {
  const up = E.outBack(inv(tk(63), tk(66), tt));
  const env = inv(WAVE0, WAVE0 + 0.2, tt) * (1 - inv(tk(80), POSTER, tt)), ph = (tt - WAVE0) * Math.PI * 2 * 1.5;
  const surprise = tt < tk(64);
  return {
    x: HERO_AT.x, y: HERO_AT.y, s: HERO_AT.s, id: 'hero',
    squash: 0.12 * (1 - E.outQ(inv(MORPH1, tk(64), tt))) - 0.05 * Math.sin(Math.PI * inv(tk(56), MORPH1, tt)),
    face: inv(BODY, tk(63), tt), toga: inv(BODY, tk(64), tt), arms: inv(tk(61), tk(64), tt), laurel: inv(LAUREL0, LAUREL1, tt),
    armR: { sh: lerp(0.75, -0.6, up) + 0.25 * Math.sin(ph) * env, el: lerp(0.35, -1.0, up) + 0.38 * Math.sin(ph + 0.9) * env },
    armL: { sh: 2.5, el: -1.2 },
    look: tt < PAN0 ? [0.15, -0.25] : [0.85, -0.15], shape: surprise ? 'o' : 'smile', brow: surprise ? 0.8 : 0.2,
    blink: Math.max(0, 1 - Math.abs(tt - tk(74)) / 0.1),
  };
}
function enso(tt) {
  const a0 = -2.35, p = tw(tt, ENSO0, ENSO1 - ENSO0, E.outQ);
  if (p <= 0) return;
  pen.brush(PEN.ellipse(ENSO.x, ENSO.y, ENSO.rx, ENSO.ry, 0.05, a0, a0 + Math.PI * 2 * 0.9, 120), { w: 46, id: 'enso', p, dry: 0.4, dryAmt: 0.97, head: 0.35, tail: 0.7, streak: 1.3, taper1: 0.2 });
}
function poster(tt) {
  INKFONT.write(pen, PLT, POST.x, POST.y, inv(TUSH0, TUSH1, tt), { w: 44, id: 'tush' });
  const sp = inv(SMALL0, SMALL1, tt);
  if (sp > 0) {
    pen.text('code-cartoon', POST.x, POST.sy1, { size: 66, font: 'codeb', align: 'center', id: 'cc', p: K.inv(0, 0.6, sp), boil: 0.5 });
    pen.text('ExampleProduct', POST.x, POST.sy2, { size: 70, font: 'sans', align: 'center', id: 'va', p: K.inv(0.3, 1, sp), boil: 0.5 });
  }
  pen.seal(POST.seal[0], POST.seal[1], POST.sealS, { id: 'seal', text: 'VA', k: inv(tk(81.5), SEAL, tt), rot: -0.06 });
}
function s3(tt) {
  const sk = shake(tt), cam = { x: lerp(0, 430, E.ioC(inv(PAN0, PAN1, tt))) + sk[0], y: sk[1], zoom: 1 };
  camera(cam);
  const hc = heroCfg(tt);
  // the card blows apart in the first drawings of the burst
  if (tt < TURN + tk(2)) card(tt, 0.42 + (tt - TURN) * 12 * 0.32);
  // splash: burst, then the ink flows back (kept drops stay as splatter)
  const kB = inv(TURN - tk(1), SPLASH_END, tt), back = inv(MORPH0, MORPH1 + tk(1), tt);
  if (tt < MORPH0) pen.splat(SPL.x, SPL.y, SPL.R, { id: 'spl', k: kB, dir: Math.PI, bias: 0.35 });
  else {
    pen.splat(SPL.x, SPL.y, SPL.R, { id: 'spl', k: 1, blob: false, retract: back, keep: 5, dir: Math.PI, bias: 0.35, keepIf: x => x < 330 });
    enso(tt);
    if (tt < BODY) {
      // the blob morphs into the egg, the egg white opens from its centre
      const B = HEROI.body(hc), egg = INK.radial(B.outer, SPL.x, SPL.y, 360);
      const blob = pen.splatBlob(SPL.x, SPL.y, SPL.R, 1, 'spl').pts, m = E.ioC(inv(MORPH0, MORPH1, tt));
      pen.solid(blob.map((q, i) => [lerp(q[0], egg[i][0], m), lerp(q[1], egg[i][1], m)]), PALI.line, 1);
      const g = E.outC(inv(WHITE0, WHITE1, tt));
      if (g > 0) pen.paper(B.inner.map(([x, y]) => [B.center[0] + (x - B.center[0]) * g, B.center[1] + (y - B.center[1]) * g]));
    } else HEROI.draw(pen, hc);
  }
  if (tt >= TUSH0) poster(tt);
}
const SCENES = { s1_title: s1, s2_code: s2, s3_turn: s3, s4_poster: s3 };
function renderAt(t) {
  pen.frame(t);
  const tt = K.twos(t);
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  const sc = TIMING.scenes.find(s => t >= s.start && t < s.end) || TIMING.scenes[TIMING.scenes.length - 1];
  SCENES[sc.name](tt, t);
  INK.vignette(ctx, 0.09);
  if (Math.abs(tt - TURN) < 1e-6) {                              // the impact: one negative drawing (2 frames)
    ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.globalCompositeOperation = 'difference'; ctx.fillStyle = '#FFFFFF';
    ctx.fillRect(0, 0, CW, CH); ctx.globalCompositeOperation = 'source-over';
  }
}
