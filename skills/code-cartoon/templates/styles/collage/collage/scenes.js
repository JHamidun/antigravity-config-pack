// scenes.js — «Коллаж из вырезок»: 10-second style test of the code-cartoon skill (16:9, 24 fps, on twos, no voice).
//  0.00–2.40  ransom-note title «Мультик кодом»: 12 letters cut from different «magazines» drop from the camera in hops
//  2.40–4.40  the camera pans over the board; a typewriter strip hops in, `hero.wave()` is typed (the carriage steps left)
//  4.40       THE TURN: the hero's shadow grows, the egg-Socrates cut-out slaps onto the board, a sunburst pops behind
//  4.40–7.00  paper-puppet wave: the arm is a separate cut-out on a brass split pin, stepped on twos; face = replacement
//  7.00–10.0  static poster: «Коллаж» strip + label «code-cartoon · ExampleProduct», held by masking tape
// Rules: every pose comes from the drawing number d = floor(t*12) (twos); pieces are rigid sprites (built in SETUP), they only
// move; jitter per piece from K.rngOf(id, 'jit', d); every event that is drawn also writes cue(t, kind) from the same constants.
'use strict';
const { clamp, lerp, inv, E } = K;
const DEG = Math.PI / 180;
const CUES = []; window.CUES = CUES;
const cue = (t, k, g = 1, extra) => CUES.push(Object.assign({ t: +(Math.round(t * 12 + 1e-6) / 12).toFixed(4), k, g }, extra || {}));
const at = d => d / 12;                                  // drawing number -> seconds

// ---------------- palette (roles) ----------------
const C = { board: '#B3875A', red: '#D6302A', black: '#1D1B19', mustard: '#F2B12E', mustard2: '#F7CC5A', cream: '#F3ECD8', teal: '#1D8781',
  cobalt: '#2B4FC2', magenta: '#D53B7B', white: '#FBFAF3', ink: '#201D1A', orange: '#EE7B22', pink: '#F5B6C6', paleblue: '#C4E3EE',
  bond: '#F6F0E0', tape: '#E8DCB0' };

// ---------------- timeline: drawing numbers (12 per second) ----------------
const LET_D0 = [-4, -2, 0, 2, 4, 6, 8, 11, 13, 15, 17, 19];          // drop start of each title letter (lands 2 drawings later);
                                                                       // two letters are already down on the cover frame
const TITLE_D = 21;                                                    // the last letter lands: the camera has the whole title
const TT1 = 22, TT2 = 24;                                              // title tapes (lift, pressed the next drawing)
const PAN0 = 26, PAN1 = 32;                                            // camera: title -> code strip
const STRIP_D = 29;                                                    // strip hops in: 29, 30, 31, 32
const TYPE_D = [34, 35, 36, 38, 39, 40, 42, 43, 44, 45, 47];         // keystrokes (an uneven human rhythm)
const PULL0 = 47, PULL1 = 52;                                          // camera pulls back to the whole board
const SHADOW_D = 49;                                                   // the hero's shadow appears before the hero
const HERO_D = 51, SLAP = 53;                                          // hero: hop 51, hop 52, SLAP on 53 (= 4.4167 s, the turn)
const WAVE0 = 58, WAVE1 = 76;                                          // the wave: arm on a split pin, period 6 drawings
const KOL_D = 75, LAB_D = 78, KT1 = 79, KT2 = 80, LT = 81;             // poster: «Коллаж» drop, label slide, tapes
const POSTER = 84;                                                     // 7.0 s: nothing moves fast any more
const TEXT = 'hero.wave()', RED_CH = new Set([5, 6, 7, 8]);            // the two-colour ribbon types «wave» in red

// ---------------- layout (world units = px at zoom 1; frame centre = 0,0) ----------------
const TITLE_Y = -398, TITLE_X0 = -862, TITLE_MAXW = 1300;
const KOL = { x: -488, y: -170, rot: -2.4 * DEG, size: 190 };
const CODE = { x0: -880, y: 34, rot: -0.8 * DEG, size: 96, pad: 44, h: 148 };
const LAB = { x: -452, y: 222, rot: 1.6 * DEG, cap: 50 };
const HERO_POS = { x: 455, y: 442 };
const HS = 1.95, HRES = 1.5, CS = HS * HRES;                            // hero world scale, sprite px per unit, draw scale
const HW = 1400, HH = 1380, FX = 700, FY = 1250;                       // hero drawing canvas, feet position in it
const AW = 640, AH = 900, ASX = 250, ASY = 760;                        // arm drawing canvas, shoulder position in it
const SUN = { x: 455, y: 40, R: 405 };
const ARM_REST = 0.55, ARM_C = 0.17, ARM_A = 0.35;                   // arm angles (rad) relative to the drawn raised pose

let P = {};                                                             // all pieces, built in SETUP
let LETTERS = [], CAM1a, CAM1b, CAM1c;
// beat 2: the typing point (where the carriage brings each character) sits at the frame centre; title fully in at the top
const CAM2a = { x: -236, y: -112, zoom: 1.31 }, CAM2b = { x: -231, y: -110, zoom: 1.35 };
const CAM3 = { x: 0, y: 0, zoom: 1 }, CAMW = { x: 12, y: 4, zoom: 1.018 }, CAMF = { x: 0, y: 0, zoom: 1 };   // a creep, not a crop

// ---------------- helpers ----------------
const measure = (font, size, s) => { const x = CL.mk(4, 4).getContext('2d'); x.font = `${size}px ${font}`; return x.measureText(s); };
function capOf(font) { const m = measure(font, 100, 'НVH'); return m.actualBoundingBoxAscent / 100; }
// a piece dropping from the camera: bigger, displaced away from the frame centre, shadow on the board where it will land
function persp(Pp, cam, s, lift, drot) {
  return { x: cam.x + (Pp.x - cam.x) * s, y: cam.y + (Pp.y - cam.y) * s, rot: Pp.rot + drot, s, lift, shadowAt: [Pp.x, Pp.y], shadowS: 1 + 0.1 * lift, air: true };
}
// a small piece dropped straight down in hops: bigger (closer to the lens), nudged toward the light, shadow left on the
// board; no perspective push (it would throw pieces near the frame edge out of the frame)
function dropPose(d, d0, Pp, o = {}) {
  const k = d - d0, sg = o.sign || 1;
  if (k < 0) return null;
  const sh = { shadowAt: [Pp.x, Pp.y], air: true };
  if (k === 0) return Object.assign({ x: Pp.x - 10, y: Pp.y - 16, rot: Pp.rot + sg * (o.r0 || 9) * DEG, s: o.s0 || 1.42, lift: 1, shadowS: 1.06 }, sh);
  if (k === 1) return Object.assign({ x: Pp.x - 3, y: Pp.y - 5, rot: Pp.rot + sg * 3 * DEG, s: o.s1 || 1.12, lift: 0.38, shadowS: 1.02 }, sh);
  if (k === 2) return { x: Pp.x, y: Pp.y, rot: Pp.rot - sg * 1.6 * DEG, s: 1, lift: 0 };
  return { x: Pp.x, y: Pp.y, rot: Pp.rot, s: 1, lift: 0 };
}
function tapePose(d, d0, Tp) {
  if (d < d0) return null;
  if (d === d0) return { x: Tp.x - 6, y: Tp.y - 8, rot: Tp.rot + 5 * DEG, s: 1.07, lift: 0.3 };
  return { x: Tp.x, y: Tp.y, rot: Tp.rot, s: 1, lift: 0 };
}
// jitter amplitude per role: background sheets barely move, foreground pieces ±1.5 px ±0.8°, the poster calms down,
// the slap shakes the whole board for two drawings (every piece with its own seed — never one shared offset)
function jitAt(d, role) {
  let a = role === 'bg' ? 0.3 : 1;
  if (d >= POSTER) a *= role === 'bg' ? 0.6 : 0.42;
  if (d === SLAP) a *= role === 'bg' ? 4 : 2.6;
  else if (d === SLAP + 1) a *= role === 'bg' ? 2 : 1.5;
  if (d === KOL_D + 2 && role !== 'bg') a *= 1.6;
  return a;
}

// ---------------- camera ----------------
function camAt(d) {
  let c;
  if (d <= TITLE_D) c = K.lerpCam(CAM1a, CAM1b, E.ioQ(clamp(d / TITLE_D)));          // tracks the letters as they land
  else if (d <= PAN0) c = K.lerpCam(CAM1b, CAM1c, (d - TITLE_D) / (PAN0 - TITLE_D));
  else if (d <= PAN1) c = K.lerpCam(CAM1c, CAM2a, E.ioC((d - PAN0) / (PAN1 - PAN0)));
  else if (d <= PULL0) c = K.lerpCam(CAM2a, CAM2b, (d - PAN1) / (PULL0 - PAN1));
  else if (d <= PULL1) c = K.lerpCam(CAM2b, CAM3, E.ioQ((d - PULL0) / (PULL1 - PULL0)));
  else if (d <= 73) c = K.lerpCam(CAM3, CAMW, E.ioQ((d - PULL1) / (73 - PULL1)));
  else if (d <= 79) c = K.lerpCam(CAMW, CAMF, E.ioC((d - 73) / 6));
  else c = CAMF;
  c = Object.assign({}, c);
  if (d === SLAP) { c.x -= 7; c.y -= 6; c.rot = 0.0045; }                // the slap jolts the camera
  if (d === SLAP + 1) { c.x += 3; c.y += 2.5; c.rot = -0.0015; }
  if (d === KOL_D + 2) { c.x -= 3; c.y -= 2.5; }
  return c;
}

// ---------------- pieces ----------------
function letterPiece(i, spec, k) {
  const fontSize = (() => { const m = measure(spec.font, 100, spec.ch); return spec.h * k / (m.actualBoundingBoxAscent + m.actualBoundingBoxDescent) * 100; })();
  const m = measure(spec.font, fontSize, spec.ch);
  const L = m.actualBoundingBoxLeft, R = m.actualBoundingBoxRight, A = m.actualBoundingBoxAscent, Dd = m.actualBoundingBoxDescent;
  const iw = L + R, ih = A + Dd, r = K.rngOf('letter', i);
  const pl = 9 + r() * 12, pr = 9 + r() * 12, pt = 9 + r() * 10, pb = 9 + r() * 10;
  const ox = -(R - L) / 2, oy = (A - Dd) / 2;                         // glyph origin: ink box centred on (0, 0)
  const w = iw + pl + pr, h = ih + pt + pb, cx = (pr - pl) / 2, cy = (pb - pt) / 2;   // ink box centred on 0,0; pads differ
  const poly = CL.quad(w, h, 3.5, 'L' + i, cx, cy);
  const edges = spec.edges || [r() < 0.8 ? 1 : 0, r() < 0.8 ? 1 : 0, r() < 0.8 ? 1 : 0, 1];
  const prevCh = 'аеоирнст'[Math.floor(r() * 8)], nextCh = 'аеоирнст'[Math.floor(r() * 8)], track = fontSize * 0.04;
  const sliver = r() < 0.55, caption = r() < 0.3;
  return new CL.Piece({
    id: 'let' + i, poly, res: 2, torn: { edges, wander: 2.2, jag: 0.8, core: 3.6, notch: 0.6 }, gloss: spec.gloss || 0, print: spec.bgInk || spec.bg,
    shadow: { h: 5, blur: 3.5, alpha: 0.45 },
    paint: (x, b) => {
      spec.paint(x, b);
      x.font = `${fontSize}px ${spec.font}`; x.textBaseline = 'alphabetic'; x.textAlign = 'left';
      if (sliver) {                                                     // slivers of the neighbouring letters of the source word
        x.fillStyle = spec.fg;
        x.fillText(prevCh, ox - x.measureText(prevCh).width - track, oy);
        x.fillText(nextCh, ox + x.measureText(spec.ch).width + track, oy);
      }
      if (spec.band) {                                                  // a headline cut from a newspaper: no body text behind it
        x.fillStyle = spec.bg; x.fillRect(b.x - 4, -ih / 2 - pt * 0.55, b.w + 8, ih + (pt + pb) * 0.55);
        x.save(); x.globalAlpha = 0.45; x.fillStyle = CL.fibrePattern(x); x.fillRect(b.x - 4, -ih / 2 - pt * 0.55, b.w + 8, ih + (pt + pb) * 0.55); x.restore();
      }
      if (caption) { x.font = `9px CLNews`; x.fillStyle = spec.fg; x.globalAlpha = 0.8; x.fillText(CL.fakeWord(r, 3) + ' ' + CL.fakeWord(r, 2), b.x + 4, b.y + b.h - 3); x.globalAlpha = 1; x.font = `${fontSize}px ${spec.font}`; }
      if (spec.ghost) { x.fillStyle = spec.ghost; x.fillText(spec.ch, ox + 3, oy + 2.5); }   // misregistered second ink
      x.fillStyle = spec.fg; x.fillText(spec.ch, ox, oy);
    } });
}
const LETTER_SPECS = () => [
  { ch: 'М', font: 'CLImpact', h: 150, fg: C.white, bg: C.red, ghost: C.black, paint: (x, b) => CL.paintSolid(x, b, C.red, { seed: 'l0' }), edges: [1, 0, 1, 1] },
  { ch: 'у', font: 'CLGeorgiaBI', h: 122, fg: C.ink, bg: '#F6D44A', paint: (x, b) => CL.paintHalftone(x, b, { bg: '#F6D44A', ink: '#E5861F', pitch: 7, angle: 0.4, tone: CL.toneLinear(b.x, b.y, b.x + b.w, b.y + b.h, 0.05, 0.75) }) },
  { ch: 'л', font: 'CLType', h: 92, fg: C.ink, bg: '#E9E3D3', band: true, paint: (x, b) => CL.paintNewsprint(x, { x: b.x - 60, y: b.y - 80, w: b.w + 120, h: b.h + 160 }, { seed: 'l2', head: false, photo: false, size: 8 }) },
  { ch: 'ь', font: 'CLBlack', h: 104, fg: '#F4C431', bg: C.black, paint: (x, b) => CL.paintSolid(x, b, C.black, { seed: 'l3', mottle: 0.12 }) },
  { ch: 'т', font: 'CLBookman', h: 96, fg: C.red, bg: C.white, ghost: 'rgba(40,150,210,0.55)', gloss: 0.9, paint: (x, b) => CL.paintSolid(x, b, C.white, { seed: 'l4', mottle: 0.03, fibre: 0.2 }) },
  { ch: 'и', font: 'CLHatten', h: 124, fg: C.white, bg: C.cobalt, paint: (x, b) => CL.paintSolid(x, b, C.cobalt, { seed: 'l5' }) },
  { ch: 'к', font: 'CLPalBI', h: 104, fg: C.ink, bg: C.pink, bgInk: C.magenta, paint: (x, b) => CL.paintHalftone(x, b, { bg: C.pink, ink: C.magenta, pitch: 7, angle: 1.3, tone: CL.toneRadial(b.x + b.w * 0.7, b.y + b.h * 0.2, 5, b.w, 0.8, 0.12) }) },
  { ch: 'к', font: 'CLSegoeBl', h: 100, fg: C.white, bg: C.teal, paint: (x, b) => CL.paintStripes(x, b, { bg: C.teal, ink: 'rgba(255,255,255,0.10)', step: 9, angle: 0.7, seed: 'l7' }) },
  { ch: 'о', font: 'CLTimes', h: 98, fg: C.ink, bg: '#F6F4EC', paint: (x, b) => CL.paintGrid(x, b, { seed: 'l8', step: 22 }) },
  { ch: 'д', font: 'CLBahn', h: 124, fg: C.ink, bg: C.orange, gloss: 0.6, paint: (x, b) => CL.paintSolid(x, b, C.orange, { seed: 'l9' }) },
  { ch: 'о', font: 'CLCorsiva', h: 100, fg: C.red, bg: C.cream, paint: (x, b) => CL.paintSolid(x, b, C.cream, { seed: 'l10', mottle: 0.08 }) },
  { ch: 'м', font: 'CLHead', h: 104, fg: C.ink, bg: C.paleblue, bgInk: C.cobalt, paint: (x, b) => CL.paintHalftone(x, b, { bg: C.paleblue, ink: '#3F77C9', pitch: 7, angle: 0.26, tone: CL.tonePhoto('l11', b, 0.8) }) },
];

function buildTitle() {
  const specs = LETTER_SPECS();
  let k = 1, pieces, total;
  for (let pass = 0; pass < 3; pass++) {                    // fit the row into TITLE_MAXW
    pieces = specs.map((s, i) => letterPiece(i, s, k));
    total = pieces.reduce((a, p) => a + p.bb.w, 0) + 9 * 10 + 50;
    if (total <= TITLE_MAXW) break;
    k *= TITLE_MAXW / total * 0.99;
  }
  const r = K.rngOf('title', 'layout');
  let cx = TITLE_X0;
  LETTERS = pieces.map((p, i) => {
    const gap = i === 7 ? 50 : 4 + r() * 12, rot = (r() - 0.5) * 15 * DEG, dy = (r() - 0.5) * 26, sign = r() < 0.5 ? -1 : 1;
    if (i > 0) cx += gap;
    const x = cx - p.bb.x; cx += p.bb.w;
    return { piece: p, x, y: TITLE_Y + dy, rot, d0: LET_D0[i], sign };
  });
  const x0 = TITLE_X0, x1 = cx;
  const tw = x1 - x0;
  // cover frame: close on the first letters (left edge of the frame 150 px before the title); then the camera backs off
  // while the letters land, so the newest letter stays in the frame; at TITLE_D it holds the whole title
  const z0 = 2.0, first3 = LETTERS[2].x + LETTERS[2].piece.bb.x + LETTERS[2].piece.bb.w;   // right edge of letter 3
  CAM1a = { x: (x0 + first3) / 2 + 110, y: TITLE_Y + 12, zoom: z0 };
  CAM1b = { x: (x0 + x1) / 2, y: TITLE_Y + 8, zoom: Math.min(1.42, 1720 / tw) };
  CAM1c = { x: CAM1b.x + 10, y: CAM1b.y + 4, zoom: CAM1b.zoom * 1.03 };
  P.titleTape1 = CL.tapePiece('tt1', 128, 42); P.titleTape2 = CL.tapePiece('tt2', 112, 40);
  P.tt1Pose = { x: LETTERS[0].x - 52, y: TITLE_Y - 78, rot: -34 * DEG };
  P.tt2Pose = { x: LETTERS[11].x + 44, y: TITLE_Y + 70, rot: 31 * DEG };
}

// postage stamp: perforated edge (semicircle bites), white border, a tiny halftone picture and a denomination
function stampPiece(id) {
  const w = 132, h = 162, step = 11, r = 3.8, P = [];
  const side = (x0, y0, x1, y1) => {                     // one side with bites; corners stay full
    const L = Math.hypot(x1 - x0, y1 - y0), n = Math.round(L / step), ux = (x1 - x0) / L, uy = (y1 - y0) / L, nx = uy, ny = -ux;
    P.push([x0, y0]);                                    // the corner itself
    for (let i = 0; i < n; i++) {
      const c = (i + 0.5) * L / n;
      P.push([x0 + ux * (c - r - 1.5), y0 + uy * (c - r - 1.5)]);
      for (let k = 1; k < 8; k++) { const a = Math.PI * k / 8; P.push([x0 + ux * (c - r * Math.cos(a)) - nx * r * Math.sin(a), y0 + uy * (c - r * Math.cos(a)) - ny * r * Math.sin(a)]); }
    }
  };
  side(-w / 2, -h / 2, w / 2, -h / 2); side(w / 2, -h / 2, w / 2, h / 2); side(w / 2, h / 2, -w / 2, h / 2); side(-w / 2, h / 2, -w / 2, -h / 2);
  return new CL.Piece({ id, poly: P, res: 1.6, torn: { wander: 0.4, jag: 0.25, core: 1.4, notch: 0 }, noEdge: false, shadow: { h: 4, blur: 3, alpha: 0.42 },
    paint: (x, b) => {
      CL.paintSolid(x, b, '#F7F3E8', { seed: id, mottle: 0.03, fibre: 0.3 });
      const ib = { x: -w / 2 + 13, y: -h / 2 + 13, w: w - 26, h: h - 46 };
      x.save(); x.beginPath(); x.rect(ib.x, ib.y, ib.w, ib.h); x.clip();
      CL.paintHalftone(x, ib, { bg: '#E9D7C2', ink: '#B5332A', pitch: 4.6, angle: 0.785, tone: CL.toneLandscape(id, ib) }); x.restore();
      x.strokeStyle = '#B5332A'; x.lineWidth = 1.4; x.strokeRect(ib.x, ib.y, ib.w, ib.h);
      x.fillStyle = '#B5332A'; x.font = '22px CLHead'; x.textAlign = 'left'; x.fillText('ПОЧТА', -w / 2 + 13, h / 2 - 12);
      x.font = '30px CLImpact'; x.textAlign = 'right'; x.fillText('5', w / 2 - 13, h / 2 - 10);
      x.strokeStyle = 'rgba(40,40,60,0.55)'; x.lineWidth = 2.2;            // a postmark wave across the corner
      for (let k = 0; k < 4; k++) { x.beginPath(); for (let u = 0; u <= 1; u += 0.05) { const px = w * 0.05 + u * w * 0.75, py = -h * 0.42 + k * 9 + Math.sin(u * 12) * 4; u ? x.lineTo(px, py) : x.moveTo(px, py); } x.stroke(); }
    } });
}
// ticket stub: cut on three sides, torn at the stub, red frame and a number
function ticketPiece(id) {
  const w = 270, h = 112;
  return new CL.Piece({ id, poly: CL.quad(w, h, 2, id), res: 1.5, torn: { edges: [0, 0, 0, 1], wander: 2.2, core: 3.4 }, print: '#C9392E', shadow: { h: 5, blur: 3.5, alpha: 0.42 },
    paint: (x, b) => {
      CL.paintSolid(x, b, '#F0E3C2', { seed: id, mottle: 0.06, fibre: 0.4 });
      x.strokeStyle = '#C9392E'; x.lineWidth = 2.4; x.strokeRect(b.x + 10, b.y + 10, b.w - 20, b.h - 20);
      x.lineWidth = 1; x.strokeRect(b.x + 15, b.y + 15, b.w - 30, b.h - 30);
      x.fillStyle = '#C9392E'; x.textAlign = 'center'; x.font = '40px CLHead'; x.fillText('БИЛЕТ', 0, 4);
      x.font = '22px CLType'; x.fillStyle = '#2A2622'; x.fillText('№ 000042 · РЯД 7', 0, 34);
    } });
}
// scissors from a catalogue photo: two halves (blade + plastic handle) cut out separately, turning on a screw.
// Half U: blade on top when open + the lower handle; half D = mirror. Pivot = local origin, blades along +x.
function scissorsHalf(id, mirror) {
  const R = 1.6, W = 440, H = 280, ox = 150, oy = 140;
  const c = CL.mk(W * R, H * R), x = c.getContext('2d');
  x.setTransform(R, 0, 0, mirror ? -R : R, ox * R, oy * R);
  const blade = new Path2D();
  blade.moveTo(-16, -11); blade.lineTo(40, -16); blade.quadraticCurveTo(150, -15, 238, -1.5); blade.lineTo(235, 2.5); blade.lineTo(40, 3.5); blade.lineTo(-16, 7); blade.closePath();
  const g = x.createLinearGradient(0, -17, 0, 6);
  g.addColorStop(0, '#F5F7F9'); g.addColorStop(0.4, '#BCC2C8'); g.addColorStop(0.72, '#878E96'); g.addColorStop(1, '#DCE0E4');
  x.fillStyle = g; x.fill(blade); x.strokeStyle = '#4C535B'; x.lineWidth = 1.5; x.stroke(blade);
  x.strokeStyle = 'rgba(255,255,255,0.85)'; x.lineWidth = 2.2; x.beginPath(); x.moveTo(8, -10); x.quadraticCurveTo(120, -12.5, 214, -3.5); x.stroke();
  const shank = new Path2D(); shank.moveTo(-6, 2); shank.lineTo(-20, 12); shank.lineTo(-58, 30); shank.lineTo(-50, 14); shank.lineTo(-14, -2); shank.closePath();
  const ring = new Path2D(); ring.ellipse(-96, 38, 52, 31, 0.32, 0, Math.PI * 2); ring.ellipse(-96, 38, 34, 16, 0.32, 0, Math.PI * 2);
  const pg = x.createLinearGradient(-150, 0, -40, 70); pg.addColorStop(0, '#F58A45'); pg.addColorStop(0.5, '#E8622A'); pg.addColorStop(1, '#B9441B');
  x.fillStyle = pg; x.fill(shank); x.fill(ring, 'evenodd');
  x.strokeStyle = '#8E3414'; x.lineWidth = 1.6; x.stroke(shank); x.stroke(ring);
  x.strokeStyle = 'rgba(255,235,210,0.7)'; x.lineWidth = 3; x.beginPath(); x.ellipse(-96, 38, 44, 24, 0.32, 3.5, 4.9); x.stroke();
  const out = CL.outlineOf(c, { cell: 3, margin: 8 * R, close: 12 * R, step: 2.5 });
  return new CL.Piece({ id, poly: out.map(([a, b]) => [a / R - ox, (b / R - oy)]), res: R, torn: { wander: 2.2, core: 3.6, notch: 0.5 },
    shadow: { h: 5, blur: 4, alpha: 0.45 }, paint: q => { q.fillStyle = '#FBFAF4'; q.fillRect(-ox, -oy, W, H); q.drawImage(c, -ox, -oy, W, H); } });
}
function screw(x, y, r, rot) {
  ctx.save(); ctx.translate(x, y); ctx.rotate(rot);
  const g = ctx.createRadialGradient(-r * 0.3, -r * 0.4, r * 0.1, 0, 0, r);
  g.addColorStop(0, '#FFFFFF'); g.addColorStop(0.5, '#B8BEC4'); g.addColorStop(1, '#5D646B');
  ctx.fillStyle = 'rgba(25,15,5,0.4)'; ctx.beginPath(); ctx.arc(2, 2.5, r, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = g; ctx.beginPath(); ctx.arc(0, 0, r, 0, Math.PI * 2); ctx.fill();
  ctx.strokeStyle = '#3E444A'; ctx.lineWidth = 2; ctx.beginPath(); ctx.moveTo(-r * 0.6, 0); ctx.lineTo(r * 0.6, 0); ctx.stroke();
  ctx.restore();
}
const SCIS = { x: -372, y: -250, rot: Math.PI + 0.34, open: [0, 8, 16], snip: [1, 9, 17], exit: 24 };
function scissorsPose(d) {
  if (d >= SCIS.exit + 2) return null;
  const k = SCIS.snip.filter(s => d >= s).length;                      // nudged a little after every snip
  let x = SCIS.x + k * 12, y = SCIS.y + k * 7, rot = SCIS.rot - k * 0.025;   // nudged away from the letter row
  if (d === SCIS.exit) { x += 130; y -= 40; rot += 0.12; }
  if (d === SCIS.exit + 1) { x += 560; y -= 150; rot += 0.3; }
  const th = SCIS.open.includes(d) ? 0.38 : SCIS.snip.includes(d) ? 0.015 : 0.07;
  return { x, y, rot, th, air: d >= SCIS.exit };
}
function buildBackground() {
  P.scisU = scissorsHalf('scisU', false); P.scisD = scissorsHalf('scisD', true);
  P.bg = [
    { id: 'teal', x: -505, y: 194, rot: -1.8 * DEG, z: 2, piece: new CL.Piece({ id: 'teal', poly: CL.quad(990, 570, 14, 'teal'), res: 1, torn: { wander: 8, core: 4.8 },
      shadow: { h: 6, blur: 6, alpha: 0.38 }, paint: (x, b) => { CL.paintSolid(x, b, C.teal, { seed: 'teal', mottle: 0.09, fibre: 0.5 });
        CL.paintHalftone(x, b, { ink: 'rgba(8,62,60,0.30)', pitch: 13, angle: 0.785, tone: CL.toneRadial(b.x + b.w * 0.15, b.y + b.h, 120, b.w * 1.05, 0.75, 0.0) }); } }) },
    { id: 'news1', x: -840, y: -655, rot: 4 * DEG, z: 1, piece: new CL.Piece({ id: 'news1', poly: CL.quad(720, 430, 10, 'news1'), res: 1.25, torn: { wander: 7 },
      paint: (x, b) => CL.paintNewsprint(x, b, { seed: 'news1', head: 'ВЕЧЕРНИЙ ВЫПУСК', cols: 4 }) }) },
    { id: 'grid1', x: 470, y: -668, rot: -5 * DEG, z: 1, piece: new CL.Piece({ id: 'grid1', poly: CL.quad(660, 380, 10, 'grid1'), res: 1.25, torn: { wander: 6 },
      paint: (x, b) => CL.paintGrid(x, b, { seed: 'grid1', margin: b.x + 70 }) }) },
    { id: 'news2', x: 735, y: 468, rot: 7 * DEG, z: 1, piece: new CL.Piece({ id: 'news2', poly: CL.quad(580, 300, 10, 'news2'), res: 1.1, torn: { wander: 6 },
      paint: (x, b) => CL.paintNewsprint(x, b, { seed: 'news2', cols: 3 }) }) },
    { id: 'photo1', x: -1010, y: 470, rot: -9 * DEG, z: 3, piece: new CL.Piece({ id: 'photo1', poly: CL.quad(400, 300, 8, 'photo1'), res: 1.1, torn: { wander: 6 }, print: C.magenta,
      paint: (x, b) => CL.paintHalftone(x, b, { bg: '#ECE6D6', ink: '#24211E', pitch: 6.5, angle: 0.785, tone: CL.toneLandscape('ph1', b) }) }) },
    { id: 'stamp', x: -700, y: -228, rot: -7 * DEG, z: 4, piece: stampPiece('stamp') },
    { id: 'ticket', x: 330, y: -205, rot: 8 * DEG, z: 4, piece: ticketPiece('ticket') },
    { id: 'music', x: 948, y: -70, rot: 3 * DEG, z: 1, piece: new CL.Piece({ id: 'music', poly: CL.quad(250, 720, 8, 'music'), res: 1.1, torn: { wander: 6 },
      paint: (x, b) => { CL.paintSolid(x, b, '#F1EAD6', { seed: 'music', mottle: 0.05 }); const r = K.rngOf('music', 'notes'); x.strokeStyle = 'rgba(40,35,30,0.7)'; x.lineWidth = 1.2;
        for (let s = b.y + 30; s < b.y + b.h; s += 78) { for (let l = 0; l < 5; l++) { x.beginPath(); x.moveTo(b.x, s + l * 8); x.lineTo(b.x + b.w, s + l * 8); x.stroke(); }
          for (let n = b.x + 18; n < b.x + b.w - 10; n += 20 + r() * 22) { const ny = s + Math.floor(r() * 9) * 4; x.fillStyle = 'rgba(30,26,22,0.85)'; x.beginPath(); x.ellipse(n, ny, 5, 3.6, -0.4, 0, Math.PI * 2); x.fill(); x.fillRect(n + 3.6, ny - 26, 1.4, 26); } } } }) },
  ];
}

// ---------------- the hero: a paper puppet (body + arm on a split pin), face by replacement ----------------
const HPAL = { name: 'heroWhite', paper: '#FFFFFF', line: '#2A2725', guide: '#86AEDD', dark: false, glow: 0 };
const HERO_T = 0.5;                                          // the drawing is frozen: paper does not boil
const FACES = {
  happy: { shape: 'grin', mouth: 0.55, look: [0.12, 0.15], brow: 0.35 },
  surprise: { shape: 'o', mouth: 0.75, look: [0, -0.5], brow: 1 },
  look: { shape: 'smile', mouth: 0, look: [-0.95, -0.15], brow: 0.5 },
  blink: { shape: 'grin', mouth: 0.45, blink: 1, brow: 0.3 },
};
function heroDrawing(cfg, w, h, ox, oy) {
  const c = CL.mk(w, h), x = c.getContext('2d');
  const pen = new PEN.Pen(x, w, h, HPAL); pen.frame(HERO_T);
  HERO.draw(pen, Object.assign({ x: ox, y: oy, s: CS, color: 1, id: 'hero', noGround: true, blink: 0, mouth: 0 }, cfg));
  return c;
}
function whiteSilhouette(src) {
  const c = CL.mk(src.width, src.height), x = c.getContext('2d');
  x.drawImage(src, 0, 0); x.globalCompositeOperation = 'source-in'; x.fillStyle = '#FFFFFF'; x.fillRect(0, 0, c.width, c.height);
  x.globalCompositeOperation = 'source-over';     // the context is reused by the caller: a leftover source-in wipes it
  return c;
}
function buildHero() {
  const draws = {};
  for (const [k, f] of Object.entries(FACES)) draws[k] = heroDrawing(Object.assign({ skipArmR: true }, f), HW, HH, FX, FY);
  // paper underlayer: white silhouette + the costume cut from collage papers (kraft ring, cream white, newsprint toga,
  // orange yolks, blue badge); the pencil drawing is multiplied on top — ink on coloured paper
  const under = whiteSilhouette(draws.happy), ux = under.getContext('2d');
  const sc = pts => pts.map(([a, b]) => [a * HS, b * HS]);
  const paper = (id, poly, paint, o = {}) => new CL.Piece(Object.assign({ id, poly, res: HRES, torn: { wander: 1.3, jag: 0.6, core: 2.4, notch: 0.4 }, shadow: { h: 2.2, blur: 2.4, alpha: 0.35 }, paint }, o));
  const parts = [
    paper('hpRing', sc(HERO.S(HERO.PATHS.outer, 5)), (x, b) => CL.paintSolid(x, b, '#D69445', { seed: 'ring', mottle: 0.1, fibre: 0.6 })),
    paper('hpWhite', sc(HERO.S(HERO.PATHS.inner, 5)), (x, b) => CL.paintSolid(x, b, '#F7EEDA', { seed: 'white', mottle: 0.05, fibre: 0.35 })),
    paper('hpToga', sc(HERO.S(HERO.PATHS.toga, 5)), (x, b) => CL.paintNewsprint(x, b, { seed: 'toga', head: false, photo: false, size: 7.5, cols: 3, bg: '#EDE7D8' })),
    ...HERO.EYES.map((e, i) => paper('hpYolk' + i, sc(CL.circle(26, 40, e[0], e[1])), (x, b) => CL.paintSolid(x, b, '#F59C1F', { seed: 'yolk' + i, mottle: 0.08 }), { gloss: 0.7 })),
    paper('hpBadge', sc([[HERO.BADGE[0], HERO.BADGE[1]], [HERO.BADGE[0] + 34, HERO.BADGE[1]], [HERO.BADGE[0] + 34, HERO.BADGE[1] + 34], [HERO.BADGE[0], HERO.BADGE[1] + 34]]), (x, b) => CL.paintSolid(x, b, C.cobalt, { seed: 'badge' })),
  ];
  ux.setTransform(HRES, 0, 0, HRES, FX, FY);
  for (const pc of parts) pc.draw(ux, { x: 0, y: 0, jit: 0, d: 0 });
  // the cut: around the drawing with a margin, closed like scissors would; the halo keeps the «magazine page» it was cut from
  const out = CL.outlineOf(draws.happy, { cell: 4, margin: 27 * HRES, close: 36 * HRES, step: 3 });
  const poly = out.map(([a, b]) => [(a - FX) / HRES, (b - FY) / HRES]);
  P.heroBody = new CL.Piece({ id: 'heroBody', poly, res: HRES, torn: { wander: 6, core: 4.6 }, print: '#3FA9C8', shadow: { h: 7, blur: 6, alpha: 0.46 },
    paint: (x, b, key) => {
      CL.paintHalftone(x, b, { bg: '#CDEAF1', ink: '#47AECB', pitch: 8, angle: 0.26, tone: CL.toneRadial(0, -175 * HS / 1.95, 130, 470, 0.08, 0.9) });
      x.drawImage(under, -FX / HRES, -FY / HRES, HW / HRES, HH / HRES);
      x.globalCompositeOperation = 'multiply';
      x.drawImage(draws[key || 'happy'], -FX / HRES, -FY / HRES, HW / HRES, HH / HRES);
      x.globalCompositeOperation = 'source-over';
    } });
  // the waving arm: its own cut-out (white drawing paper), pivot = the shoulder; the spatula is a third piece on a wrist pin
  const ox = ASX - HERO.SHOULDER_R[0] * CS, oy = ASY - HERO.SHOULDER_R[1] * CS;
  const ARM_SH = -1.15, ARM_EL = -0.35;
  const armDraw = heroDrawing({ onlyArmR: true, armR: { sh: ARM_SH, el: ARM_EL }, spatula: false }, AW, AH, ox, oy);
  P.handOff = [(46 * Math.cos(ARM_SH) + 42 * Math.cos(ARM_SH + ARM_EL)) * HS, (46 * Math.sin(ARM_SH) + 42 * Math.sin(ARM_SH + ARM_EL)) * HS];
  buildSpatula();
  const armUnder = whiteSilhouette(armDraw);
  const aout = CL.outlineOf(armDraw, { cell: 3, margin: 9 * HRES, close: 12 * HRES, step: 2.5 });
  P.heroArm = new CL.Piece({ id: 'heroArm', poly: aout.map(([a, b]) => [(a - ASX) / HRES, (b - ASY) / HRES]), res: HRES, torn: { wander: 2.4, core: 3.6, notch: 0.5 },
    shadow: { h: 5, blur: 4, alpha: 0.42 },
    paint: x => { x.drawImage(armUnder, -ASX / HRES, -ASY / HRES, AW / HRES, AH / HRES); x.globalCompositeOperation = 'multiply'; x.drawImage(armDraw, -ASX / HRES, -ASY / HRES, AW / HRES, AH / HRES); x.globalCompositeOperation = 'source-over'; } });
  P.sun = new CL.Piece({ id: 'sun', poly: CL.circle(SUN.R, 180), res: 1.1, torn: { wander: 7, core: 5 }, print: '#E07F1A', shadow: { h: 6, blur: 6, alpha: 0.4 },
    paint: (x, b) => CL.paintSunburst(x, b, { c1: C.mustard, c2: C.mustard2, rays: 30, dots: 'rgba(224,120,26,0.55)', r: SUN.R, pitch: 9, seed: 'sun' }) });
}
// the spatula as its own puppet piece: kraft handle + foil head under the pencil drawing (copy of hero_egg drawSpatula)
const SPW = 300, SPH = 560, SPX = 150, SPY = 500;              // canvas, hand (pivot) position in it
function buildSpatula() {
  const draw = CL.mk(SPW, SPH), x = draw.getContext('2d'), pen = new PEN.Pen(x, SPW, SPH, HPAL); pen.frame(HERO_T);
  const COLH = HERO.COL, id = 'herospat';
  const handle = PEN.rect(-5, -96, 10, 104, 4), head = [[-24, -96], [24, -96], [27, -142], [-27, -142], [-24, -96]];
  x.save(); x.translate(SPX, SPY); x.scale(CS, CS); x.rotate(0.12);
  pen.paper(handle); pen.fill(handle, { color: COLH.wood, alpha: 0.8, id: id + 'w', angle: 1.4 }); pen.shape(handle, { w: 2, id: id + 'ho', gaps: 0 });
  pen.paper(head); pen.fill(head, { color: COLH.metal, alpha: 0.5, id: id + 'm' }); pen.shape(head, { w: 2.4, id: id + 'mo', gaps: 0 });
  for (const sx of [-12, 0, 12]) pen.line([[sx, -104], [sx * 1.05, -134]], { w: 1.8, alpha: 0.8, id: id + 'sl' + sx, gaps: 0, passes: 1 });
  x.restore();
  // underlayer: white silhouette, kraft handle, silver-foil head (collage materials again)
  const under = whiteSilhouette(draw), ux = under.getContext('2d');
  ux.setTransform(HRES, 0, 0, HRES, SPX, SPY); ux.rotate(0.12);
  const sc = pts => pts.map(([a, b]) => [a * HS, b * HS]);
  new CL.Piece({ id: 'spatHandle', poly: sc(handle.slice(0, -1)), res: HRES, torn: { wander: 0.8, jag: 0.4, core: 1.6, notch: 0 }, shadow: { h: 1.6, blur: 1.6, alpha: 0.3 },
    paint: (q, b) => CL.paintSolid(q, b, '#A36D3B', { seed: 'spatH', mottle: 0.12, fibre: 0.7 }) }).draw(ux, { x: 0, y: 0, jit: 0, d: 0 });
  new CL.Piece({ id: 'spatHead', poly: sc(head.slice(0, -1)), res: HRES, torn: { wander: 0.9, jag: 0.4, core: 1.8, notch: 0 }, gloss: 1, shadow: { h: 1.8, blur: 1.8, alpha: 0.3 },
    paint: (q, b) => { const g = q.createLinearGradient(b.x, b.y, b.x + b.w, b.y + b.h); g.addColorStop(0, '#E9EDF0'); g.addColorStop(0.5, '#A9B0B7'); g.addColorStop(1, '#D9DEE2');
      q.fillStyle = g; q.fillRect(b.x, b.y, b.w, b.h); q.save(); q.globalAlpha = 0.35; q.fillStyle = CL.fibrePattern(q); q.fillRect(b.x, b.y, b.w, b.h); q.restore(); } }).draw(ux, { x: 0, y: 0, jit: 0, d: 0 });
  const out = CL.outlineOf(draw, { cell: 3, margin: 8 * HRES, close: 10 * HRES, step: 2.5 });
  P.spat = new CL.Piece({ id: 'heroSpat', poly: out.map(([a, b]) => [(a - SPX) / HRES, (b - SPY) / HRES]), res: HRES, torn: { wander: 2.2, core: 3.4, notch: 0.4 },
    shadow: { h: 5, blur: 4, alpha: 0.42 },
    paint: q => { q.drawImage(under, -SPX / HRES, -SPY / HRES, SPW / HRES, SPH / HRES); q.globalCompositeOperation = 'multiply'; q.drawImage(draw, -SPX / HRES, -SPY / HRES, SPW / HRES, SPH / HRES); q.globalCompositeOperation = 'source-over'; } });
}
// brass split pin (paper fastener) at the shoulder: domed head + highlight
function pin(x, y, r) {
  ctx.save();
  ctx.fillStyle = 'rgba(30,18,6,0.45)'; ctx.beginPath(); ctx.arc(x + 2.2, y + 3, r * 1.02, 0, Math.PI * 2); ctx.fill();
  const g = ctx.createRadialGradient(x - r * 0.35, y - r * 0.4, r * 0.1, x, y, r);
  g.addColorStop(0, '#FFF2B8'); g.addColorStop(0.35, '#E3BE52'); g.addColorStop(0.8, '#A9821F'); g.addColorStop(1, '#6E5212');
  ctx.fillStyle = g; ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fill();
  ctx.strokeStyle = 'rgba(70,50,10,0.6)'; ctx.lineWidth = 1; ctx.stroke();
  ctx.restore();
}

// ---------------- the code strip, «Коллаж», label ----------------
let ADV = 0, CAPC = 0;
function buildCode() {
  ADV = measure('CLType', CODE.size, 'M').width;
  CAPC = capOf('CLType') * CODE.size;
  const w = TEXT.length * ADV + CODE.pad * 2;
  CODE.w = w;
  const r0 = K.rngOf('type', 'glyphs');
  const glyphs = Array.from(TEXT).map((ch, i) => ({ ch, dx: (r0() - 0.5) * 1.6, dy: (r0() - 0.5) * 2.6, rot: (r0() - 0.5) * 1.4 * DEG, a: 0.86 + r0() * 0.12, ghost: r0() < 0.3, sx: r0() * 200, sy: r0() * 200 }));
  const { SPECK } = CL.tiles();
  const glyphCanvas = glyphs.map((g, i) => {                 // one canvas per keystroke: ink, starvation specks, slight spread
    const s = 2, c = CL.mk(ADV * 1.6 * s, CODE.size * 1.5 * s), x = c.getContext('2d');
    x.scale(s, s); x.font = `${CODE.size}px CLType`; x.textBaseline = 'alphabetic';
    x.fillStyle = RED_CH.has(i) ? '#BF2A1F' : '#1E1B18';
    if (g.ghost) { x.globalAlpha = 0.35; x.fillText(g.ch, ADV * 0.3 + 0.9, CODE.size * 1.08 + 0.5); x.globalAlpha = 1; }
    x.fillText(g.ch, ADV * 0.3, CODE.size * 1.08);
    x.setTransform(1, 0, 0, 1, 0, 0); x.globalCompositeOperation = 'destination-out'; x.globalAlpha = 0.55;
    x.drawImage(SPECK, -g.sx, -g.sy, 512, 512);
    return c;
  });
  P.code = new CL.Piece({ id: 'code', poly: CL.quad(w, CODE.h, 3, 'code'), res: 1.7, torn: { wander: 3, core: 4 }, shadow: { h: 6, blur: 4.5, alpha: 0.44 },
    paint: (x, b, key) => {
      CL.paintSolid(x, b, C.bond, { seed: 'bond', mottle: 0.04, fibre: 0.35 });
      const k = +key || 0;
      for (let i = 0; i < k; i++) {
        const g = glyphs[i], gx = -w / 2 + CODE.pad + i * ADV + g.dx, gy = CAPC / 2 + g.dy;
        x.save(); x.translate(gx + ADV / 2, gy); x.rotate(g.rot); x.globalAlpha = g.a;
        x.drawImage(glyphCanvas[i], -ADV / 2 - ADV * 0.3, -CODE.size * 1.08, ADV * 1.6, CODE.size * 1.5);
        x.restore();
      }
    } });
}
function buildPoster() {
  const m = measure('CLImpact', KOL.size, 'Коллаж');
  const kw = m.width + 120, kh = KOL.size * 1.18;
  const cap = capOf('CLImpact') * KOL.size;
  P.kol = new CL.Piece({ id: 'kol', poly: CL.quad(kw, kh, 6, 'kol'), res: 1.5, torn: { wander: 4.5, core: 4.6 }, print: C.red, shadow: { h: 7, blur: 5, alpha: 0.46 },
    paint: (x, b) => {
      CL.paintSolid(x, b, C.red, { seed: 'kol', mottle: 0.08, fibre: 0.4 });
      CL.paintHalftone(x, b, { ink: 'rgba(140,20,20,0.35)', pitch: 7, angle: 0.26, tone: CL.toneLinear(b.x, b.y, b.x, b.y + b.h, 0.0, 0.5) });
      x.font = `${KOL.size}px CLImpact`; x.textBaseline = 'alphabetic'; x.textAlign = 'center';
      x.fillStyle = C.black; x.fillText('Коллаж', 5, cap / 2 + 5);
      x.fillStyle = C.white; x.fillText('Коллаж', 0, cap / 2);
      x.fillRect(b.x + 30, b.y + 14, b.w - 60, 3); x.fillRect(b.x + 30, b.y + b.h - 17, b.w - 60, 3);
    } });
  P.kolTape1 = CL.tapePiece('kt1', 130, 44); P.kolTape2 = CL.tapePiece('kt2', 124, 42);
  P.kt1Pose = { x: KOL.x - kw / 2 + 16, y: KOL.y - kh / 2 + 6, rot: -38 * DEG };
  P.kt2Pose = { x: KOL.x + kw / 2 - 18, y: KOL.y + kh / 2 - 8, rot: -36 * DEG };
  // label: cap height >= 48 px (skill rule) in a condensed face
  const capL = capOf('CLHead'), size = LAB.cap / capL;
  const txt = 'code-cartoon · ExampleProduct', lw = measure('CLHead', size, txt).width;
  LAB.size = size; LAB.w = lw + 64; LAB.h = size * 1.32;
  P.lab = new CL.Piece({ id: 'lab', poly: CL.quad(LAB.w, LAB.h, 3, 'lab'), res: 1.5, torn: { wander: 3, core: 4 }, shadow: { h: 5, blur: 4, alpha: 0.42 },
    paint: x => { CL.paintSolid(x, { x: -LAB.w / 2, y: -LAB.h / 2, w: LAB.w, h: LAB.h }, C.white, { seed: 'lab', mottle: 0.03, fibre: 0.3 });
      x.font = `${size}px CLHead`; x.textBaseline = 'alphabetic'; x.textAlign = 'center'; x.fillStyle = C.ink; x.fillText(txt, 0, LAB.cap / 2); } });
  P.labTape = CL.tapePiece('lt', 118, 42);
  P.ltPose = { x: LAB.x - LAB.w / 2 + 20, y: LAB.y - LAB.h / 2 + 4, rot: -30 * DEG };
  console.log(`layout: Коллаж ${Math.round(kw)}x${Math.round(kh)} cap ${cap.toFixed(1)}; label ${Math.round(LAB.w)} px, size ${size.toFixed(1)}; code ${Math.round(CODE.w)} px, cap ${CAPC.toFixed(1)}`);
}

// ---------------- SETUP: build every piece once + the cue sheet ----------------
function SETUP() {
  CL.makeBoard({ color: C.board });
  buildBackground(); buildTitle(); buildCode(); buildHero(); buildPoster();
  // ---- cue sheet: the same drawing numbers as the picture ----
  cue(0, 'rustle', 0.45);
  LETTERS.forEach((L, i) => { const land = L.d0 + 2; if (land >= 0) cue(at(land), 'tap', 0.75 + 0.25 * ((i * 7) % 3) / 2, { p: i }); });
  SCIS.snip.forEach(d => cue(at(d), "snip", 0.55)); cue(at(SCIS.exit), "rustle", 0.35);
  cue(at(TT1), 'tape', 0.7); cue(at(TT2), 'tape', 0.6);
  cue(at(PAN0), 'rustle', 0.55);
  cue(at(STRIP_D), 'slide', 0.8); cue(at(STRIP_D + 2), 'tap', 0.5, { p: 3 });
  TYPE_D.forEach((d, i) => cue(at(d), 'type', 0.9, { p: i }));
  cue(at(TYPE_D[TYPE_D.length - 1]), 'ding', 0.45);                    // the bell at the end of the line
  cue(at(SHADOW_D), 'fall', 0.5, { dur: +(at(SLAP) - at(SHADOW_D) - 0.01).toFixed(3) });   // ends right at the slap
  cue(at(SLAP), 'slap', 1.0);
  cue(at(SLAP + 1), 'flap', 0.55);
  for (let d = WAVE0; d < WAVE1; d += 3) cue(at(d), 'flap', 0.32);
  cue(at(KOL_D), 'fall', 0.22, { dur: +(at(KOL_D + 2) - at(KOL_D) - 0.01).toFixed(3) }); cue(at(KOL_D + 2), 'slap', 0.9, { big: 0.7 });
  cue(at(LAB_D), 'slide', 0.7); cue(at(LAB_D + 2), 'tap', 0.5, { p: 1 });
  cue(at(KT1), 'tape', 0.6); cue(at(KT2), 'tape', 0.55); cue(at(LT), 'tape', 0.6);
}

// ---------------- the frame ----------------
function renderAt(t) {
  const d = Math.floor(t * 12 + 1e-6);
  const cam = camAt(d);
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.imageSmoothingEnabled = true; ctx.imageSmoothingQuality = 'high';
  K.applyCamera(ctx, CW, CH, cam, CW / 1920);
  CL.board(ctx, cam);
  const items = [];
  const put = (z, piece, pose, role = 'fg') => { if (pose) items.push({ z: z + (pose.air ? 1000 : 0), f: () => piece.draw(ctx, Object.assign({ d, jit: pose.air ? 0.4 : jitAt(d, role), zoom: cam.zoom }, pose)) }); };
  // background sheets
  for (const b of P.bg) put(b.z, b.piece, { x: b.x, y: b.y, rot: b.rot }, 'bg');
  // title letters
  LETTERS.forEach((L, i) => put(20 + i, L.piece, dropPose(d, L.d0, L, { sign: L.sign })));
  put(40, P.titleTape1, tapePose(d, TT1, P.tt1Pose)); put(41, P.titleTape2, tapePose(d, TT2, P.tt2Pose));
  // scissors: open / SNIP in sync with the snip cues, then taken away
  const sp = scissorsPose(d);
  if (sp) items.push({ z: sp.air ? 1015 : 15, f: () => {
    const lift = sp.air ? 0.35 : 0, j = sp.air ? 0 : jitAt(d, 'fg');
    const [dx, dy] = P.scisD.draw(ctx, { x: sp.x, y: sp.y, rot: sp.rot + sp.th, d, jit: j, lift, zoom: cam.zoom });
    P.scisU.draw(ctx, { x: dx, y: dy, rot: sp.rot - sp.th, d, jit: 0, lift, zoom: cam.zoom });
    screw(dx, dy, 9, sp.rot);
  } });
  // code strip: hops in, then the carriage steps one character left per keystroke
  const typed = TYPE_D.filter(k => d >= k).length;
  const shift = (TEXT.length - Math.max(1, typed)) * ADV;
  const cx = CODE.x0 + CODE.w / 2 + shift;
  const sk = d - STRIP_D;
  if (sk >= 0) {
    const dx = sk === 0 ? 780 : sk === 1 ? 250 : sk === 2 ? -16 : 0;
    put(30, P.code, { x: cx + dx, y: CODE.y + (sk < 3 ? -6 + sk * 3 : 0), rot: CODE.rot + (sk < 3 ? (2 - sk) * 1.2 * DEG : 0), key: String(typed) });
  }
  // sunburst + hero
  const sunK = d - SLAP;
  if (sunK >= 0) put(50, P.sun, { x: SUN.x, y: SUN.y, rot: 0, s: sunK === 0 ? 0.74 : sunK === 1 ? 1.07 : 1 });
  drawHero(d, cam, items, put);
  // poster
  put(70, P.kol, dropPose(d, KOL_D, { x: KOL.x, y: KOL.y, rot: KOL.rot }, { sign: -1, s0: 1.5, r0: 7 }));
  put(71, P.kolTape1, tapePose(d, KT1, P.kt1Pose)); put(72, P.kolTape2, tapePose(d, KT2, P.kt2Pose));
  const lk = d - LAB_D;
  if (lk >= 0) put(73, P.lab, { x: LAB.x + (lk === 0 ? -640 : lk === 1 ? -150 : lk === 2 ? 14 : 0), y: LAB.y, rot: LAB.rot + (lk < 2 ? -3 * DEG : 0) });
  put(74, P.labTape, tapePose(d, LT, P.ltPose));
  items.sort((a, b) => a.z - b.z).forEach(it => it.f());
  CL.light(ctx, d, { flicker: d >= POSTER ? 0.5 : 1 });
}

function faceAt(d) {
  if (d < SLAP + 2) return 'surprise';
  if (d < WAVE0) return 'look';
  if (d === 66 || d === 67) return 'blink';
  return 'happy';
}
function armAngle(d) {
  if (d <= SLAP + 2) return ARM_REST;
  if (d === SLAP + 3) return ARM_REST * 0.45;
  if (d < WAVE0) return ARM_C - ARM_A * 0.6;
  if (d <= WAVE1) return ARM_C + ARM_A * Math.cos((d - WAVE0) / 6 * Math.PI * 2 + Math.PI);
  return ARM_C - ARM_A * 0.75;                                    // final pose: raised «hello», held
}
function drawHero(d, cam, items, put) {
  const base = { x: HERO_POS.x, y: HERO_POS.y, rot: 0 };
  // anticipation: only the shadow, very soft, growing darker
  if (d >= SHADOW_D && d < HERO_D) {
    const k = d - SHADOW_D;                                           // 2 drawings: soft and wide -> tighter and darker
    items.push({ z: 49, f: () => drawShadowOnly(P.heroBody, base.x, base.y, 1.14 - k * 0.06, 1.4 - k * 0.35, 0.75 + k * 0.35, cam) });
    return;
  }
  const k = d - HERO_D;
  if (k < 0) return;
  let pose;
  if (k === 0) pose = persp(base, cam, 1.6, 1, 6 * DEG);
  else if (k === 1) pose = persp(base, cam, 1.22, 0.42, 2 * DEG);
  else if (k === 2) pose = { x: base.x, y: base.y, rot: -1.2 * DEG, s: 1, lift: 0 };
  else if (k === 3) pose = { x: base.x, y: base.y, rot: 0.5 * DEG, s: 1, lift: 0 };
  else {
    const bob = d >= WAVE0 && d <= WAVE1 ? 0.016 * Math.cos((d - WAVE0) / 6 * Math.PI * 2) : 0;
    pose = { x: base.x, y: base.y, rot: bob, s: 1, lift: 0 };
  }
  const face = faceAt(d), air = !!pose.air;
  // puppet chain: body -> arm (shoulder pin) -> spatula (wrist pin). Each joint gets its parent's final (jittered) transform;
  // the spatula is drawn under the arm (the hand grips it) and lags the arm by one drawing (drag / follow-through)
  const z = 55 + (air ? 1000 : 0);
  items.push({ z, f: () => {
    const jit = air ? 0.4 : jitAt(d, 'fg');
    const [bx, by, br] = P.heroBody.draw(ctx, Object.assign({ d, jit, zoom: cam.zoom, key: face }, pose));
    const s = pose.s, rotp = (p, a) => [p[0] * Math.cos(a) - p[1] * Math.sin(a), p[0] * Math.sin(a) + p[1] * Math.cos(a)];
    const sh = [HERO.SHOULDER_R[0] * HS, HERO.SHOULDER_R[1] * HS], shW = rotp(sh, br);
    const aj = P.heroArm.jitter(d, air ? 0.3 : jitAt(d, 'fg') * 0.6);
    const ax = bx + shW[0] * s + aj[0], ay = by + shW[1] * s + aj[1], ar = br + armAngle(d) + aj[2];
    const hW = rotp(P.handOff, ar), hx = ax + hW[0] * s, hy = ay + hW[1] * s, sr = ar + spatLag(d);
    const common = { s, lift: pose.lift, d, jit: 0, zoom: cam.zoom };
    const armPose = Object.assign({ x: ax, y: ay, rot: ar }, common), spPose = Object.assign({ x: hx, y: hy, rot: sr }, common);
    if (pose.shadowAt) {                                               // shadows of the limbs follow the body's shadow
      const sbx = pose.shadowAt[0] + shW[0], sby = pose.shadowAt[1] + shW[1];
      armPose.shadowAt = [sbx, sby]; armPose.shadowS = pose.shadowS;
      spPose.shadowAt = [sbx + hW[0], sby + hW[1]]; spPose.shadowS = pose.shadowS;
    }
    P.spat.draw(ctx, spPose);
    P.heroArm.draw(ctx, armPose);
    pin(ax, ay, 12 * s);
    pin(hx, hy, 8 * s);
  } });
}
// follow-through: the spatula keeps the arm's angle of the previous drawing (clamped), so it trails every swing
function spatLag(d) {
  if (d <= SLAP + 2 || d > WAVE1 + 2) return 0;
  return clamp(0.9 * (armAngle(d - 1) - armAngle(d)), -0.55, 0.55);
}
function drawShadowOnly(piece, x, y, s, lift, alpha, cam) {
  const S = piece.shadow, h = S.h + lift * 60;
  ctx.save(); ctx.translate(x + CL.LIGHT[0] * h, y + CL.LIGHT[1] * h); ctx.scale(s, s);
  ctx.filter = `blur(${(lift * 16 * cam.zoom).toFixed(1)}px)`; ctx.globalAlpha = Math.min(1, S.alpha * alpha * (1 - 0.28 * Math.min(1, lift)));
  ctx.drawImage(S.c, S.box.x, S.box.y, S.box.w, S.box.h); ctx.restore();
}
