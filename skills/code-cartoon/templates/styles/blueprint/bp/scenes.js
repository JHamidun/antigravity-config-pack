// scenes.js — style test «Чертёж» (blueprint), 10 s, 16:9, no voice.
// One continuous sheet (no visual cuts): a pen plotter draws everything in one Program (bp/plot.js); the scene only
// adds what is not pen work: the camera, the stamp «УТВЕРЖДАЮ» (the turn), the light pass that brings the drawing to
// life, the hero (bp/hero_bp.js) with its waving arm and motion-study ghosts. All from tt = K.twos(t) (12 drawings/s);
// lines do not boil (a plotter line is mechanical); the poster 7–10 s is still to the pixel.
'use strict';
const { clamp, lerp, inv, E } = K;
// 53/12 = 4.41667 s: Enter -> the stamp lands. timing.json keeps 6 decimals (4.416667 > 53/12): ceil() on the twos
// grid would push every TURN event one drawing late (4.5 s) — snap it back to the drawing number
const TURN = Math.round(TIMING.turn.t * 12) / 12;
const at = (tt, T, n = 0) => K.at(tt, T, n);
const CUES = [];
window.CUES = CUES;
// the sound lands on the first drawing that shows the event (twos grid); nothing before the film starts
const cue = (t, k, g = 1, extra) => { if (t < -1e-6) return; CUES.push(Object.assign({ t: +(Math.ceil(t * 12 - 1e-6) / 12).toFixed(3), k, g }, extra || {})); };

// ---------- layout (world units = px at zoom 1; (0,0) = frame centre of the poster framing) ----------
const FRAME = { x0: -900, y0: -1240, x1: 924, y1: 516 };      // sheet frame (рамка); left margin wider (filing edge); top edge never in view
const TITLE = { y: -626, h: 140, w: 11 };                     // «Мультик кодом»: baseline, cap height, pen width
const BOX = { x0: 60, y0: -460, x1: 744, y1: -272 };          // callout box with the code
const CODE = { x: 100, y: -384, h: 60, w: 5.2 };
const STAMP = { x: 672, y: -286, rot: -0.105, s: 0.8 };
const HERO = { x: -420, y: 330, s: 1.3 };
const POSTER = { x: 52, y: 0, h: 162, w: 13 };            // «ЧЕРТЁЖ»
const CAPT = { x: 54, y: 124, h: 48, w: 4.4, gap: 1.6 };   // tracking 1.6: the line fits the 5 % safe box                // «code-cartoon · ExampleProduct»
const NOTES = { x: 340, y: 222, h: 19, lh: 31 };              // технические требования (fine print)
const TB = { x0: 336, y0: 336, x1: 924, y1: 516 };            // title block (штамп), ГОСТ 2.104 form 1, 185 × 55 mm
const LBL = { h: 50, w: 4.4 };                                // callout labels
// the hero's construction: 4-centre ovoid (circle O r, arcs from A and B with radius 2r, top arc from C)
const OV = (() => { const r = 151.8, O = [HERO.x, 145.7], A = [O[0] - r, O[1]], B = [O[0] + r, O[1]], C = [O[0], O[1] - r];
  const rt = r * (2 - Math.SQRT2), E1 = [A[0] + 2 * r * Math.SQRT1_2, A[1] - 2 * r * Math.SQRT1_2], F1 = [B[0] - 2 * r * Math.SQRT1_2, B[1] - 2 * r * Math.SQRT1_2];
  return { r, O, A, B, C, rt, E: E1, F: F1 }; })();

// ---------- beats ----------
const PAN0 = 1.95, PAN1 = 2.95;                               // camera pulls back and tilts down from the title to the drawing
const STAMP_IN = TURN - 4 / 12;                               // the stamp comes down over 4 drawings
const LIGHT0 = TURN + 1 / 12, LIGHT1 = LIGHT0 + 7 / 12;       // the light pass (right -> left)
const LIGHT_X0 = 660, LIGHT_X1 = -990;
const EYES_OPEN = 59 / 12;                                    // the drawing opens its eyes
const W0 = 5.0, W1 = 6.75, WF = 1.6, WAMP = 0.4, SH0 = -1.05; // the wave: 1.6 Hz, ±0.40 rad about -1.05
const FREEZE = 7.0;                                           // poster: nothing moves from here on

let prog, PAPERC, PAT, PEN_SPR, STAMP_INK, STAMP_BODY, MCAM, TW, ANCH, GHOSTS = [], SWINGS = [];

// ---------- the wave ----------
function shAt(tt) {
  if (tt <= W0 || tt >= W1) return SH0;
  const env = E.smooth(inv(W0, W0 + 0.12, tt)) * E.smooth(1 - inv(W1 - 0.4, W1, tt));
  return SH0 - WAMP * Math.sin(2 * Math.PI * WF * (tt - W0)) * env;
}
const armR = sh => ({ sh, el: -0.3, spat: sh + 1.05 });

// ---------- the program: everything the pen draws ----------
function buildProgram() {
  const ST = PLOT.STY, sty = PLOT.sty;
  const P = new PLOT.Program({ t: -3.4, pos: [880, -760], speed: 2600 });
  const rectPts = (x0, y0, x1, y1) => [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]];
  const fine = sty('thin', { w: 1.15, halo: 0 });
  const arc = (c, r, a0, a1, n) => { const N = n || Math.max(12, Math.ceil(Math.abs(a1 - a0) * r / 7)), out = []; for (let i = 0; i <= N; i++) { const a = a0 + (a1 - a0) * i / N; out.push([c[0] + Math.cos(a) * r, c[1] + Math.sin(a) * r]); } return out; };
  const cross = (c, r, st) => { P.stroke([[c[0] - r, c[1]], [c[0] + r, c[1]]], st); P.stroke([[c[0], c[1] - r], [c[0], c[1] + r]], st); };

  // ===== pre-roll (before t = 0): the sheet is set up — frame, inverted designation box, title block, notes,
  // lettering guides for the title, the hero's centre lines and the first construction circle
  P.block(-3.4, -0.42, () => {
    P.stroke(rectPts(FRAME.x0, FRAME.y0, FRAME.x1, FRAME.y1), sty('ink', { w: 4.2 }));
    titleBlock(P, fine);
    ['1. Размеры для справок.', '2. Взмах руки 46°, частота 1,6 Гц.', '3. Каждая линия — строка кода.'].forEach((s, i) =>
      P.text(s, NOTES.x, NOTES.y + i * NOTES.lh, NOTES.h, sty('thin', { w: 1.7, halo: 0 })));
    // lettering guides (ГОСТ: cap line, waist line 7/10, base line, descender line; 75° slant guides)
    const gx0 = -760, gx1 = 760, cons = sty('cons');
    for (const y of [TITLE.y - TITLE.h, TITLE.y - TITLE.h * 0.7, TITLE.y, TITLE.y + TITLE.h * 0.3]) P.stroke([[gx0, y], [gx1, y]], cons, { kind: 'cons', fade: [2.0, 2.6, 0.55] });
    for (let x = -720; x <= 700; x += 178) P.stroke([[x, TITLE.y + TITLE.h * 0.3], [x + TITLE.h * 1.3 * GOST.SLANT, TITLE.y - TITLE.h]], cons, { kind: 'cons', fade: [2.0, 2.6, 0.55] });
    // the title is laid out in thin construction strokes first; the plotter inks over them from t = -0.62
    const tc = GOST.layout('Мультик кодом', 0, TITLE.y, TITLE.h, { align: 'center' });
    for (const st of tc.strokes) P.stroke(st, sty('cons', { w: 1.5, alpha: 0.62 }), { speed: 9000, fade: [1.0, 2.2, 0.45] });
    // the hero: centre lines + the base circle of the ovoid
    P.stroke([[HERO.x, -170], [HERO.x, 376]], sty('axis'));
    P.stroke([[OV.A[0] - 46, OV.O[1]], [OV.B[0] + 46, OV.O[1]]], sty('axis'));
    P.stroke(arc(OV.O, OV.r, -Math.PI / 2, Math.PI * 1.5), sty('cons', { alpha: 0.6 }), { kind: 'arc' });
  });

  // ===== s1: the title, stroke by stroke
  let TL;
  P.block(-0.62, 1.38, () => { TL = P.text('Мультик кодом', 0, TITLE.y, TITLE.h, sty('ink', { w: TITLE.w, halo: 4 }), { align: 'center' }); });
  // the title gets dimensioned like a part: extension lines, dimension line with arrows, the number (the film's length)
  P.block(1.38, 1.92, () => {
    const xa = TL.x0 + 2, xb = TL.x1 - 6, yc = TITLE.y - TITLE.h, yd = yc - 66, thin = sty('thin', { w: 1.8 });
    P.stroke([[xa, yc - 12], [xa, yd - 16]], thin);
    P.stroke([[xb, yc - 12], [xb, yd - 16]], thin);
    P.stroke([[xa, yd], [xb, yd]], thin);
    P.stroke(PLOT.arrowHead([xa, yd], [-1, 0], 24, 4.4), sty('thin', { w: 1.1 }), { fill: true });
    P.stroke(PLOT.arrowHead([xb, yd], [1, 0], 24, 4.4), sty('thin', { w: 1.1 }), { fill: true });
    P.text('10,0 с', (xa + xb) / 2, yd - 14, 44, sty('ink', { w: 4, halo: 2.6 }), { align: 'center' });
  });

  // ===== s2 (during the camera tilt): the hero laid out with a compass — ovoid arcs, centre marks, the eyes
  P.block(2.45, 2.98, () => {
    const cons = sty('cons', { alpha: 0.62 });
    P.stroke([OV.A, OV.E], cons, { kind: 'cons' });
    P.stroke([OV.B, OV.F], cons, { kind: 'cons' });
    P.stroke(arc(OV.A, 2 * OV.r, 0, -Math.PI / 4), cons, { kind: 'arc' });
    P.stroke(arc(OV.C, OV.rt, -Math.PI / 4, -Math.PI * 0.75), cons, { kind: 'arc' });
    P.stroke(arc(OV.B, 2 * OV.r, -Math.PI * 0.75, -Math.PI), cons, { kind: 'arc' });
    for (const c of [OV.A, OV.B, OV.C]) cross(c, 16, sty('thin', { w: 1.4, halo: 0 }));
    const eL = ANCH.eyeL, eR = ANCH.eyeR;
    P.stroke([[eL[0] - 80, eL[1]], [eR[0] + 80, eR[1]]], cons, { kind: 'cons' });
    P.stroke(arc(eL, ANCH.glassR, Math.PI, -Math.PI), cons, { kind: 'arc' });
    P.stroke(arc(eR, ANCH.glassR, 0, Math.PI * 2), cons, { kind: 'arc' });
  });

  // ===== s2: the callout box (construction first, then inked), the leader to where the hero will be
  P.block(2.98, 3.36, () => {
    const cons = sty('cons');
    P.stroke([[BOX.x0 - 40, BOX.y0], [BOX.x1 + 40, BOX.y0]], cons, { kind: 'cons' });
    P.stroke([[BOX.x0 - 40, BOX.y1], [BOX.x1 + 40, BOX.y1]], cons, { kind: 'cons' });
    P.stroke(rectPts(BOX.x0, BOX.y0, BOX.x1, BOX.y1), sty('ink', { w: 3.6 }));
    P.stroke(rectPts(BOX.x0 + 9, BOX.y0 + 9, BOX.x1 - 9, BOX.y1 - 9), sty('thin', { w: 1.5 }));
    const a = [BOX.x0, (BOX.y0 + BOX.y1) / 2], b = LEADER_TIP, dl = Math.hypot(b[0] - a[0], b[1] - a[1]), dir = [(b[0] - a[0]) / dl, (b[1] - a[1]) / dl];
    P.stroke([a, b], sty('thin', { w: 1.9 }));
    P.stroke(PLOT.arrowHead(b, dir, 22, 4.2), sty('thin', { w: 1.2 }), { fill: true });
  });
  // the code is typed by the plotter
  P.block(3.36, 4.0, () => { P.text('> hero.wave()', CODE.x, CODE.y, CODE.h, sty('ink', { w: CODE.w, halo: 3.4 })); });
  // Enter: the pen lifts and parks out of the stamp's way
  P.block(4.0, 4.12, () => { P.moveTo([1080, -640]); });       // off the sheet, out of the frame

  // ===== after the turn: callouts on the hero (Ø yolk, R glasses, laurel spec)
  P.block(4.92, 5.55, () => {
    const lab = sty('ink', { w: LBL.w, halo: 2.6 }), thin = sty('thin', { w: 1.8 });
    const callout = (tip, elbow, shelfX, text) => {
      const d0 = Math.hypot(elbow[0] - tip[0], elbow[1] - tip[1]), dir = [(tip[0] - elbow[0]) / d0, (tip[1] - elbow[1]) / d0];
      P.stroke([[shelfX, elbow[1]], elbow, tip], thin);
      P.stroke(PLOT.arrowHead(tip, dir, 19, 3.6), sty('thin', { w: 1.1 }), { fill: true });
      P.text(text, shelfX + 4, elbow[1] - 9, LBL.h, lab);
    };
    const eL = ANCH.eyeL, gR = ANCH.glassR, yR = ANCH.yolkR;
    const leafTip = ANCH.leaf;
    callout(leafTip, [leafTip[0] - 92, -194], -856, 'ЛАВР 7×2');
    const rim = [eL[0] + gR * Math.cos(Math.PI * 1.1), eL[1] + gR * Math.sin(Math.PI * 1.1)];
    callout(rim, [rim[0] - 70, -24], -780, 'R32');
    const yk = [eL[0] + yR * Math.cos(Math.PI * 0.82), eL[1] + yR * Math.sin(Math.PI * 0.82)];
    callout(yk, [yk[0] - 92, 116], -780, 'Ø52');
  });
  // the motion study: path of the spatula tip (dash-dot, arrows both ways), the angle at the shoulder, «46°»
  P.block(5.55, 5.88, () => {
    const sp = ANCH.shoulderR, thin = sty('thin', { w: 1.8 });
    const a1 = Math.atan2(TIP_HI[1] - sp[1], TIP_HI[0] - sp[0]), a2 = Math.atan2(TIP_LO[1] - sp[1], TIP_LO[0] - sp[0]);
    const R = Math.hypot(TIP_HI[0] - sp[0], TIP_HI[1] - sp[1]) + 26;
    const path = arc(sp, R, a1 - 0.05, a2 + 0.05);
    P.stroke(path, sty('axis', { w: 1.6 }));
    const end = (q, p) => { const d = Math.hypot(q[0] - p[0], q[1] - p[1]); return PLOT.arrowHead(q, [(q[0] - p[0]) / d, (q[1] - p[1]) / d], 19, 3.6); };
    P.stroke(end(path[path.length - 1], path[path.length - 3]), sty('thin', { w: 1.1 }), { fill: true });
    P.stroke(end(path[0], path[2]), sty('thin', { w: 1.1 }), { fill: true });
    P.text('46°', path[path.length - 1][0] + 22, path[path.length - 1][1] + 40, LBL.h, sty('ink', { w: LBL.w, halo: 2.6 }));
  });
  // the poster: «ЧЕРТЁЖ» with a double underline, then the caption; the pen parks off the sheet before 7.0
  P.block(5.88, 6.03, () => {                                  // construction skeleton first, at full plotter speed
    const cons = sty('cons', { w: 1.6, alpha: 0.66 });
    P.stroke([[POSTER.x - 30, POSTER.y], [POSTER.x + 800, POSTER.y]], cons, { kind: 'cons' });
    P.stroke([[POSTER.x - 30, POSTER.y - POSTER.h], [POSTER.x + 800, POSTER.y - POSTER.h]], cons, { kind: 'cons' });
    for (const st of GOST.layout('ЧЕРТЁЖ', POSTER.x, POSTER.y, POSTER.h).strokes) P.stroke(st, cons);
  });
  P.block(6.03, 6.5, () => {
    const L = P.text('ЧЕРТЁЖ', POSTER.x, POSTER.y, POSTER.h, sty('ink', { w: POSTER.w, halo: 4.6 }));
    P.stroke([[POSTER.x - 6, POSTER.y + 30], [L.x1 - 8, POSTER.y + 30]], sty('ink', { w: 7 }));
    P.stroke([[L.x1 - 8, POSTER.y + 44], [POSTER.x - 6, POSTER.y + 44]], sty('thin', { w: 2.2 }));
  });
  P.block(6.5, 6.88, () => { P.text('code-cartoon · ExampleProduct', CAPT.x, CAPT.y, CAPT.h, sty('ink', { w: CAPT.w, halo: 2.8 }), { gap: CAPT.gap }); });
  P.block(6.88, 6.98, () => { P.moveTo([1130, -700]); });
  P.sort();
  return P;
}

// ГОСТ 2.104 form 1 (185 × 55 mm) scaled into TB; rows 5 mm; the checks of this film sign the drawing
function titleBlock(P, fine) {
  const k = (TB.x1 - TB.x0) / 185, X = mm => TB.x0 + mm * k, Y = mm => TB.y0 + mm * k;
  const thick = PLOT.sty('ink', { w: 2.6, halo: 0 }), thin = PLOT.sty('thin', { w: 1.05, halo: 0 });
  P.stroke([[X(0), Y(0)], [X(185), Y(0)], [X(185), Y(55)], [X(0), Y(55)], [X(0), Y(0)]], thick);
  for (const x of [7, 17, 40, 55]) P.stroke([[X(x), Y(0)], [X(x), Y(x === 7 ? 25 : 55)]], x === 7 ? thin : thick);
  P.stroke([[X(65), Y(0)], [X(65), Y(55)]], thick);
  for (let r = 5; r < 55; r += 5) P.stroke([[X(0), Y(r)], [X(65), Y(r)]], r === 15 || r === 20 ? thick : thin);
  P.stroke([[X(65), Y(15)], [X(185), Y(15)]], thick);
  P.stroke([[X(135), Y(15)], [X(135), Y(55)]], thick);
  P.stroke([[X(135), Y(20)], [X(185), Y(20)]], thin);
  P.stroke([[X(135), Y(35)], [X(185), Y(35)]], thick);
  P.stroke([[X(135), Y(40)], [X(185), Y(40)]], thick);
  for (const x of [140, 145, 150]) P.stroke([[X(x), Y(20)], [X(x), Y(35)]], thin);
  P.stroke([[X(150), Y(15)], [X(150), Y(35)]], thick);
  P.stroke([[X(167), Y(15)], [X(167), Y(35)]], thick);
  P.stroke([[X(155), Y(35)], [X(155), Y(40)]], thin);
  const t = (s, x, y, h, o) => P.text(s, X(x), Y(y), h * k, fine, o);
  [['Изм.', 0.6], ['Лист', 7.6], ['№ докум.', 18], ['Подп.', 41], ['Дата', 55.6]].forEach(([s, x]) => t(s, x, 19.2, 2.4));
  [['Разраб.', 'Claude'], ['Пров.', 'qa_frames'], ['Т.контр.', 'qa_cues'], ['', ''], ['Н.контр.', 'qa_audio'], ['Утв.', 'VA']].forEach(([a, b], i) => {
    if (a) t(a, 0.6, 24.2 + i * 5, 2.6); if (b) t(b, 17.8, 24.2 + i * 5, 2.6); if (a) t('05.10', 55.4, 24.2 + i * 5, 2.4);
  });
  t('VA.CC.0001 СБ', 100, 10.5, 6.2, { align: 'center' });
  t('Мультик кодом', 100, 26.5, 5, { align: 'center' });
  t('Сборочный чертёж', 100, 34.5, 3.6, { align: 'center' });
  t('Лит.', 136.5, 19.2, 2.6); t('Масса', 152.5, 19.2, 2.6); t('Масштаб', 168.5, 19.2, 2.6);
  t('О', 141.2, 30, 4); t('—', 155, 29.5, 4); t('1:1', 172, 30, 4.4);
  t('Лист 1', 136.5, 39.2, 2.6); t('Листов 1', 156.5, 39.2, 2.6);
  t('ExampleProduct', 160, 48, 4.4, { align: 'center' }); t('code-cartoon', 160, 53.2, 3, { align: 'center' });
}

let LEADER_TIP, TIP_HI, TIP_LO;
function SETUP() {
  PAPERC = BPP.paper();
  PAT = ctx.createPattern(PAPERC, 'no-repeat');
  TW = new DOMMatrix().translateSelf(BPP.PAPER.x0, BPP.PAPER.y0);
  PEN_SPR = BPP.pen(); STAMP_INK = BPP.stampInk(); STAMP_BODY = BPP.stampBody();
  const hc = { x: HERO.x, y: HERO.y, s: HERO.s, armR: armR(SH0) };
  ANCH = HEROBP.anchors(hc);
  // the leader of the callout box points at the hero's head contour (right of the axis)
  const g = HEROBP.geo(), top = g.outer.filter(p => p[0] > 36 && p[0] < 52).reduce((m, p) => (p[1] < m[1] ? p : m), [0, 1e9]);
  LEADER_TIP = [HERO.x + top[0] * HERO.s, HERO.y + top[1] * HERO.s - 3];
  TIP_HI = HEROBP.tipAt(hc, armR(SH0 - WAMP)); TIP_LO = HEROBP.tipAt(hc, armR(SH0 + WAMP));
  prog = buildProgram();
  // ghosts of the motion study: each target pose shows up on the first drawing where the arm reaches it
  const targets = [SH0 - WAMP, SH0 - WAMP / 3, SH0 + WAMP / 3, SH0 + WAMP];
  for (const tg of targets) {
    let prev = shAt(W0);
    for (let d = Math.round(W0 * 12) + 1; d <= Math.round(W1 * 12); d++) {
      const v = shAt(d / 12);
      if ((prev - tg) * (v - tg) <= 0 || Math.abs(v - tg) < 0.035) { GHOSTS.push({ sh: tg, t: d / 12 }); break; }
      prev = v;
    }
  }
  // swings (direction changes of the arm) for the swish sounds
  for (let d = Math.round(W0 * 12) + 1; d < Math.round(W1 * 12); d++) {
    const a = shAt((d - 1) / 12), b = shAt(d / 12), c = shAt((d + 1) / 12);
    if ((b - a) * (c - b) < 0 && Math.abs(b - SH0) > 0.12) SWINGS.push(d / 12);
  }
  buildCues();
}

// ---------- cue sheet: the plotter's activity per drawing + the events ----------
function buildCues() {
  const N = Math.round(TIMING.duration * 12), act = [];
  for (let d = 0; d < N; d++) act.push(prog.activity(d / 12, (d + 1) / 12));
  const runs = (pred) => { const out = []; let s = -1; for (let d = 0; d <= N; d++) { const on = d < N && pred(act[d]); if (on && s < 0) s = d; if (!on && s >= 0) { out.push([s, d]); s = -1; } } return out; };
  for (const [s, e] of runs(a => a.down > 0.012)) {
    cue(s / 12, 'scratch', 1, { d: +((e - s) / 12).toFixed(3), amp: act.slice(s, e).map(a => +clamp(a.down * 12).toFixed(2)), spd: act.slice(s, e).map(a => Math.round(a.dDown * 12)) });
    cue(s / 12, 'pendown', 0.8);
  }
  for (const [s, e] of runs(a => a.down + a.trav > 0.012)) cue(s / 12, 'motor', 1, { d: +((e - s) / 12).toFixed(3), spd: act.slice(s, e).map(a => Math.round((a.dDown + a.dTrav) * 12)) });
  for (let d = 0; d < N; d++) if (act[d].consStarts) cue(d / 12, 'ruler', 0.7);
  cue(STAMP_IN, 'whoosh', 0.8);
  cue(TURN, 'stamp', 1.0);
  cue(LIGHT0, 'peel', 0.7);
  cue(LIGHT0, 'light', 1.0, { d: +(LIGHT1 - LIGHT0).toFixed(3) });
  cue(EYES_OPEN, 'blink', 0.9);
  SWINGS.forEach((t, i) => cue(t, 'swish', 0.55 + 0.1 * (i % 2)));
  GHOSTS.forEach(gh => cue(gh.t, 'tick', 0.5));
  CUES.sort((a, b) => a.t - b.t);
}

// ---------- camera ----------
const CAM0 = { x: 0, y: -698, zoom: 1.3 }, CAM1 = { x: 0, y: 0, zoom: 1 };
const SHAKE = [[5, 16], [-3, -10], [2, 6], [-1, -3]];         // whole pixels, the sheet jolts under the stamp
function camAt(tt) {
  let c = tt <= PAN0 ? CAM0 : tt >= PAN1 ? CAM1 : K.lerpCam(CAM0, CAM1, E.ioC(inv(PAN0, PAN1, tt)));
  const k = K.dOf(tt) - K.dAt(TURN);
  if (k >= 0 && k < SHAKE.length) c = { x: c.x - SHAKE[k][0], y: c.y - SHAKE[k][1], zoom: c.zoom };
  return { x: Math.round(c.x), y: Math.round(c.y), zoom: c.zoom };
}
function applyCam(c) {
  const z = c.zoom;
  ctx.setTransform(z, 0, 0, z, CW / 2 - c.x * z, CH / 2 - c.y * z);
  MCAM = ctx.getTransform();
}
// occlusion: cover what is behind with the paper itself (texture continues inside the drawing)
function paperFill(path) {
  const T = ctx.getTransform().invertSelf().multiplySelf(MCAM).multiplySelf(TW);
  PAT.setTransform(T); ctx.fillStyle = PAT; ctx.globalAlpha = 1; ctx.fill(path);
}

// ---------- the stamp ----------
function drawStampInk(a = 1) {
  ctx.save(); ctx.translate(STAMP.x, STAMP.y); ctx.rotate(STAMP.rot); ctx.scale(STAMP.s, STAMP.s);
  ctx.globalAlpha = 0.95 * a; ctx.drawImage(STAMP_INK.img, -STAMP_INK.W / 2, -STAMP_INK.H / 2); ctx.globalAlpha = 1;
  ctx.restore();
}
// the stamp body above the paper: h = height (0 = pressed down), off = flies away
function drawStampBody(h, off = [0, 0]) {
  const sc = STAMP.s * (1 + 0.32 * h), so = 8 + 70 * h;
  ctx.save(); ctx.translate(STAMP.x + off[0], STAMP.y + off[1]); ctx.rotate(STAMP.rot);
  ctx.globalAlpha = 0.55 - 0.25 * h; ctx.drawImage(STAMP_BODY.shadow, -STAMP_BODY.W / 2 * STAMP.s + so, -STAMP_BODY.H / 2 * STAMP.s + so * 1.2, STAMP_BODY.W * STAMP.s, STAMP_BODY.H * STAMP.s);
  ctx.globalAlpha = 1; ctx.scale(sc, sc); ctx.drawImage(STAMP_BODY.img, -STAMP_BODY.W / 2, -STAMP_BODY.H / 2);
  ctx.restore();
}
function stampState(tt) {                                     // which drawing of the stamp action
  const k = K.dOf(tt) - K.dAt(TURN);
  if (k < -4 || k > 2) return null;
  if (k < 0) return [{ h: 1, off: [360, -330] }, { h: 0.66, off: [150, -140] }, { h: 0.3, off: [42, -38] }, { h: 0.08, off: [0, 0] }][k + 4];
  if (k === 0) return { h: 0, off: [0, 0] };
  if (k === 1) return { h: 0.24, off: [46, -40] };
  return { h: 0.75, off: [330, -300] };
}

// ---------- the light pass ----------
function lightX(tt) { return lerp(LIGHT_X0, LIGHT_X1, inv(LIGHT0, LIGHT1, tt)); }
function drawLight(tt, cam) {
  const X = lightX(tt), y0 = cam.y - 640, y1 = cam.y + 640;
  ctx.save(); ctx.globalCompositeOperation = 'lighter';
  const g = ctx.createLinearGradient(X - 24, 0, X + 340, 0);
  g.addColorStop(0, 'rgba(120,190,255,0)'); g.addColorStop(0.065, 'rgba(150,215,255,0.62)'); g.addColorStop(0.16, 'rgba(110,185,255,0.30)'); g.addColorStop(1, 'rgba(80,150,240,0)');
  ctx.fillStyle = g; ctx.fillRect(X - 24, y0, 364, y1 - y0);
  ctx.fillStyle = 'rgba(235,248,255,0.85)'; ctx.fillRect(X, y0, 3, y1 - y0);
  ctx.restore();
  // every line the lamp passes flares up for a moment: the whole drawing «comes alive», not only the hero
  // (bands of decreasing strength behind the lamp: a soft trailing edge, no hard seam across a word)
  [[-6, 40, 0.8], [40, 100, 0.55], [100, 170, 0.34], [170, 250, 0.18], [250, 340, 0.07]].forEach(([a0, a1, m]) => {
    ctx.save(); ctx.beginPath(); ctx.rect(X + a0, y0, a1 - a0, y1 - y0); ctx.clip(); ctx.globalCompositeOperation = 'lighter';
    PLOT.mul = m; prog.draw(ctx, tt, it => it.t0 < TURN); PLOT.mul = 1;
    ctx.restore();
  });
}

// ---------- the pen ----------
function drawPen(tt) {
  const p = prog.penAt(tt), lift = p.down ? 0 : p.lift, s = 1 + 0.035 * lift;
  const sx = 6 + 16 * lift, sy = 9 + 22 * lift;
  ctx.save(); ctx.translate(p.x, p.y);
  ctx.globalAlpha = 0.5 - 0.14 * lift; ctx.drawImage(PEN_SPR.shadow, -PEN_SPR.ax + sx, -PEN_SPR.ay + sy);
  ctx.globalAlpha = 1; ctx.translate(-2 * lift, -3 * lift); ctx.scale(s, s); ctx.drawImage(PEN_SPR.img, -PEN_SPR.ax, -PEN_SPR.ay);
  if (p.down) { ctx.globalAlpha = 0.5; ctx.fillStyle = '#FFFFFF'; ctx.beginPath(); ctx.arc(0, 0, 3.2, 0, Math.PI * 2); ctx.fill(); ctx.globalAlpha = 1; }
  ctx.restore();
}

// ---------- the hero ----------
function heroCfg(tt) {
  const open = at(tt, EYES_OPEN);
  return {
    x: HERO.x, y: HERO.y, s: HERO.s, eyes: open ? 1 : 0, warm: open ? (at(tt, EYES_OPEN, 1) ? 1 : 0.55) : 0,
    look: [0.38, -0.12], armR: armR(shAt(Math.min(tt, FREEZE))),
    ghosts: GHOSTS.filter(gh => tt >= gh.t - 1e-6).map(gh => ({ pose: armR(gh.sh), alpha: 0.75 })),
  };
}

// ---------- the frame ----------
window.frameKey = t => 'd' + K.dOf(t);
function renderAt(t) {
  const tt = K.twos(t), cam = camAt(tt);
  ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.globalAlpha = 1; ctx.globalCompositeOperation = 'source-over';
  ctx.fillStyle = BPP.COL.deep; ctx.fillRect(0, 0, CW, CH);
  applyCam(cam);
  ctx.drawImage(PAPERC, BPP.PAPER.x0, BPP.PAPER.y0);
  prog.draw(ctx, tt, it => it.t0 < TURN);
  if (tt >= LIGHT0 - 1e-6) {
    const X = tt < LIGHT1 ? lightX(tt) : -1e5;            // after the pass: no clip (the rect starts far left)
    ctx.save(); ctx.beginPath(); ctx.rect(X, -3000, 2e5, 6000); ctx.clip();
    HEROBP.draw(ctx, heroCfg(tt), paperFill);
    ctx.restore();
    const glow = 0.55 * (1 - inv(LIGHT0 + 0.25, LIGHT0 + 0.75, tt));
    if (glow > 0.01) {
      ctx.save(); ctx.beginPath(); ctx.rect(X, -3000, 2e5, 6000); ctx.clip(); ctx.globalCompositeOperation = 'lighter';
      HEROBP.draw(ctx, Object.assign(heroCfg(tt), { alpha: glow }), () => {});
      ctx.restore();
    }
  }
  prog.draw(ctx, tt, it => it.t0 >= TURN);
  BPP.grid(ctx, FRAME, cam.zoom);
  if (at(tt, TURN)) drawStampInk();
  if (tt >= LIGHT0 - 1e-6 && tt < LIGHT1) drawLight(tt, cam);
  const st = stampState(tt);
  if (st) drawStampBody(st.h, st.off);
  drawPen(tt);
  BPP.vignette(ctx, CW, CH);
}
