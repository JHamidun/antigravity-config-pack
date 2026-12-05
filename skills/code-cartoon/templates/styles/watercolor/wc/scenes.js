// scenes.js — code-cartoon style test «Акварель» (watercolor washes over a light pencil underdrawing), 10 s, 24 fps.
// Everything is a function of tt = K.twos(t) (12 drawings a second). The frame is a window into one paper SHEET
// (1920 x 1840): the camera pans down 760 px after the title, following two drips that run from the letters.
//   0.0–2.4  «Мультик / кодом»: pencil underdrawing (already ~60 % drawn on frame 0) → washes bloom into the letters
//            (geodesic spread inside each glyph, wet-in-wet charges, cauliflower blooms) → dry (edge darkening);
//   1.9–3.4  two drips run from «кодом» down the sheet, the camera follows them to a pencil card; a brush swish lays a soft
//            cool wash on the card, the drips bloom into it (wet meets wet);
//   3.3–4.4  `hero.wave()` is typed in ink; a sleeping pencil sketch of the hero draws itself on the right;
//   4.4      THE TURN: a drop of water falls at the hero's feet — splash, spatter, colour floods up and out (gamboge flood,
//            a rose ring pushed out by the drop, ultramarine charges at the wet edge), painting the hero, who wakes and waves;
//   4.9–7.0  a tendril of the flood reaches the damp card and wicks along it, the code ink dissolves, «Акварель» blooms there,
//            the brand line is written in pencil;
//   7.0–10   dried poster: nothing moves.
'use strict';
const { clamp, lerp, inv, E, tw } = K;
let penS, penL, lineCv, lctx, dropCv, dctx;
const CUES = []; window.CUES = CUES;
// the picture changes on the twos grid only: a cue goes to the first drawing that shows its event
const cue = (t, k, g = 1, extra) => CUES.push(Object.assign({ t: +(Math.ceil(t * 12 - 1e-6) / 12).toFixed(3), k, g }, extra || {}));

// ---------- sheet, camera, timeline ----------
const SW = 1928, SH = 1848, PAN = 760, CAMX0 = 4;   // 4 px of spare sheet on each side for the impact bump
const T = {
  wM: -0.12, wK: 0.74, stag: 0.085, spread: 0.62,      // title washes: «Мультик» from wM (already blooming in «М» on frame 0), «кодом» from wK
  drip0: 1.86, pan0: 2.0, pan1: 3.3,
  card0: 2.5, card1: 2.85, band0: 2.8, band1: 3.12,
  type0: 3.3, typeDt: 0.066, sketch0: 3.28, sketch1: 4.18,
  drop0: 4.0, IMPACT: 4.4, wave0: 4.95,
  wick0: 5.25, wick1: 6.1,
  pl0: 5.6, pw0: 5.92, pstag: 0.066, pspread: 0.42, brand0: 6.28, brand1: 6.92,
  FREEZE: 7.0,
};
// on twos the camera jumps once per drawing: ioQ over 1.3 s keeps the biggest jump at ~97 px (ioC over 1.0 s gave 190 px)
const camYAt = tt => Math.round(PAN * E.ioQ(inv(T.pan0, T.pan1, tt)));
// the drop's impact bumps the camera for three drawings (a cartoon accent; offsets in sheet px, within the spare margin)
const BUMP = [[4, -3], [-3, 2], [1, -1]];
const bumpAt = tt => { if (tt < T.IMPACT) return [0, 0]; const i = Math.floor((tt - T.IMPACT) * 12 + 1e-6); return BUMP[i] || [0, 0]; };
const HP = { x: 1576, y: 1665, s: 1.7 };                         // hero feet (sheet)
const IMP = { x: HP.x - 10, y: HP.y + 38 };                       // the drop lands on the paper at his feet
const HC = { x: HP.x + 6, y: HP.y - 178 * HP.s };                  // halo centre (behind the body)
const RHALO = 440;
const RH = 780, TAU_H = 0.36;                                     // colour climbing the hero (front from IMP)
const RFL = 860, TAU_F = 0.46;                                    // background flood front (from IMP)
const front = (tt, R, tau) => (tt < T.IMPACT ? 0 : R * (1 - Math.exp(-(tt - T.IMPACT) / tau)));
const frontT = (d, R, tau) => (d >= R * 0.995 ? 99 : T.IMPACT - tau * Math.log(1 - d / R));
const BAND = { x: 100, y: 1060, w: 940, h: 260, r: 34 };
const INK = '#1F2B5E';
const BLINKS = [5.62, 6.4];
const blinkAt = t => { for (const b of BLINKS) { const d = Math.abs(t - b); if (d < 0.13) return 1 - d / 0.13; } return 0; };

// ---------- glyphs (Manrope ExtraBold outlines from engine/glyphs.js), placed with browser shaping ----------
function glyphs(str, cx, base, size) {
  const g = GLYPHS, sc = size / g.upm, chars = Array.from(str);
  lctx.save(); lctx.setTransform(1, 0, 0, 1, 0, 0); lctx.font = `${size}px 'Sans'`;
  const total = lctx.measureText(str).width, x0 = cx - total / 2, out = [];
  for (let i = 0; i < chars.length; i++) {
    if (chars[i] === ' ') continue;
    const gx = x0 + lctx.measureText(chars.slice(0, i).join('')).width;
    const contours = g.glyphs[chars[i]].contours.map(c => c.map(([u, v]) => [gx + u * sc, base - v * sc]));
    out.push({ ch: chars[i], i, contours, bb: PEN.bbox(contours.flat()) });
  }
  lctx.restore();
  return { letters: out, width: total };
}
function bottomAt(L, x) { let y = -1e9; for (const c of L.contours) for (const p of c) if (Math.abs(p[0] - x) < 9 && p[1] > y) y = p[1]; return y; }
// an irregular closed blob (sheet coords): a flood or a charge is never a circle.
// lobes: [[angle, length px, width rad, exact]] — with exact = true the lobe tip lands exactly at R + length (the noisy
// base radius at that angle is compensated), so a tongue of the flood can reach a given point
function blob(cx, cy, R, ay, seed, a1 = 0.13, a2 = 0.05, n = 180, lobes = []) {
  const base = a => {
    const ca = Math.cos(a), sa = Math.sin(a);
    return R * (1 + a1 * WC.nz('lo', ca * 46 + seed * 7.1, sa * 46 + seed * 3.3) + a2 * WC.nz('mid', ca * 70 + seed, sa * 70 + seed * 2.1)
      + 0.5 * a2 * WC.nz('mid', ca * 160 + seed * 3, sa * 160 + seed));
  };
  const L = lobes.map(([la, lp, lw, exact]) => [la, exact ? R + lp - base(la) : lp, lw]);
  const pts = [];
  for (let i = 0; i < n; i++) {
    const a = i / n * Math.PI * 2;
    let r = base(a);
    for (const [la, lp, lw] of L) { let d = a - la; d = Math.atan2(Math.sin(d), Math.cos(d)); r += lp * Math.exp(-(d / lw) * (d / lw)); }
    pts.push([cx + Math.cos(a) * r, cy + Math.sin(a) * r * ay]);
  }
  return pts;
}

// ---------- letter washes: one function for the title and the poster ----------
const LETTERS = [];
function setupLetter(L, cfg) {
  const r = K.rngOf('letter', cfg.id);
  const bb = L.bb;
  const o = {
    L, cfg, id: cfg.id, offset: [(r() - 0.5) * 4.2, (r() - 0.5) * 3.6],
    seed: [bb.x + bb.w * (0.18 + 0.2 * r()), bb.y + bb.h * 0.1],
    charge: cfg.charge ? { x: bb.x + bb.w * cfg.chargeAt[0], y: bb.y + bb.h * cfg.chargeAt[1], r: Math.max(bb.w, bb.h) * (0.32 + 0.1 * r()) } : null,
    bloom: cfg.bloom ? { x: bb.x + bb.w * (0.35 + 0.3 * r()), y: bb.y + bb.h * (0.35 + 0.3 * r()), r: Math.min(bb.w, bb.h) * cfg.bloom } : null,
  };
  o.maxd = WC.prepArrival(letterSpec(o, 0, 0, 0, 0, null)) || Math.hypot(bb.w, bb.h);
  LETTERS.push(o);
  return o;
}
function letterSpec(o, R, dry, soft, bloomK, keyT) {
  const c = o.cfg;
  return {
    id: o.id, pig: [[c.base, 1]], d: c.d || 0.5, polys: o.L.contours, offset: o.offset, grow: 1.4, wobble: 3.2, wobScale: 18,
    softMax: 0.4, soft, shapeKey: o.id, reveal: { type: 'geo', seeds: [o.seed], R, J: 22, front: 0.9, key: o.id },
    dry, rim: 1.15, rim2: 0.22, depl: 0.12, turb: 0.3, turbScale: 150, grav: [0, 1, 0.3],
    blooms: o.bloom ? [{ x: o.bloom.x, y: o.bloom.y, r: o.bloom.r * bloomK, amp: 0.36, push: 0.5, rim: 1.1 }] : [],
    key: keyT,
  };
}
function drawLetter(o, tt, pDraw) {
  for (let ci = 0; ci < o.L.contours.length; ci++) {
    if (pDraw > 0) penS.line(o.L.contours[ci], { closed: true, w: 2.5, alpha: 1, id: o.id + 'pc' + ci, gaps: 0, p: pDraw, boil: 0.8 });
  }
  // c.end: the moment the letter must be final (dry, cached); the poster letters end at the freeze (7.0 s): the last
  // 3 s may not change at all, so drying, blooms and charges are squeezed to finish by then
  const c = o.cfg, s = c.start, end = c.end != null ? c.end : s + c.spread + 0.75, done = tt >= end;
  if (tt < s) return;
  const k = clamp((tt - s) / c.spread), R = done ? 1e5 : (o.maxd + 40) * E.outQ(k);
  const dryStart = s + c.spread * 0.85, dryDur = Math.max(0.12, Math.min(0.6, end - 0.04 - dryStart));
  const dry = done ? 1 : clamp((tt - dryStart) / dryDur), soft = 0.4 * (1 - dry);
  const bloomDur = Math.max(0.1, Math.min(0.5, end - 0.04 - (s + 0.28)));
  const bloomK = done ? 1 : E.outQ(clamp((tt - s - 0.28) / bloomDur));
  WC.wash(letterSpec(o, R, dry, soft, bloomK, done ? o.id + '|done' : null));
  if (o.charge) {
    const ch = o.charge, cs = s + 0.16;
    if (tt >= cs) {
      const ck = done ? 1 : E.outQ(clamp((tt - cs) / Math.max(0.1, Math.min(0.5, end - 0.04 - cs))));
      WC.wash({
        id: o.id + 'c', pig: [[c.charge, 1]], d: c.cd || 0.42, polys: [PEN.ellipse(ch.x, ch.y, ch.r, ch.r * 0.9)], offset: o.offset,
        clipAfter: o.L.contours, clipKey: o.id, softMax: 1, soft: 1 - 0.35 * dry, dry, rim: 0.35, wobble: 4,
        reveal: { type: 'radial', cx: ch.x, cy: ch.y, R: ch.r * 1.15 * ck, J: 14, key: o.id + 'c' }, turb: 0.25,
        key: done ? o.id + 'c|done' : null, shapeKey: o.id + 'c',
      });
    }
  }
}

// ---------- ink: cached glyph sprites (canvas filters at draw time cost ~40 ms each on the CPU canvas) ----------
const inkCache = new Map();
function inkSprite(ch, blur) {
  const b = Math.round(blur * 2) / 2, key = ch + '|' + b;
  let s = inkCache.get(key);
  if (s) return s;
  const pad = Math.ceil(b * 3 + 6), cv = document.createElement('canvas');
  cv.width = 80 + pad * 2; cv.height = 120 + pad * 2;
  const c = cv.getContext('2d');
  c.font = `92px 'CodeB'`; c.fillStyle = INK; c.textBaseline = 'alphabetic';
  if (b > 0) c.filter = `blur(${b}px)`;
  c.fillText(ch, pad, pad + 92);
  s = { cv, pad }; inkCache.set(key, s);
  return s;
}
function inkChar(c, ch, x, y, blur, alpha) {
  if (alpha <= 0.003) return;
  const s = inkSprite(ch, blur);
  c.globalAlpha = alpha; c.drawImage(s.cv, x - s.pad, y - s.pad - 92); c.globalAlpha = 1;
}

// ---------- setup ----------
let TITLE1, TITLE2, POSTER, DRIPS, CODE, SPLASH, ACCENTS, HALO_POLY, ROSE_POLY, BACKRUNS, POSTER_SIZE;
function SETUP() {
  lineCv = document.createElement('canvas'); lineCv.width = CW; lineCv.height = CH;
  lctx = lineCv.getContext('2d', { willReadFrequently: true });
  dropCv = document.createElement('canvas'); dropCv.width = 320; dropCv.height = 200; dctx = dropCv.getContext('2d');
  WC.init({ W: CW, H: CH, SW, SH, paper: '#F6F0E1' });
  const PALG = { name: 'graphite', line: '#55555E', guide: '#93B1D6', paper: '#F6F0E1' };
  penS = new PEN.Pen(lctx, CW, CH, PALG);         // static strokes: never frame()d -> fixed seeds (painted art does not boil)
  penL = new PEN.Pen(lctx, CW, CH, PALG);         // the living hero: re-drawn every drawing (boils) until the freeze
  penS.boilAmp = 0.8;

  // title
  const t1 = glyphs('Мультик', 960, 470, 250), t2 = glyphs('кодом', 960, 720, 250);
  const ch1 = { 1: [0.62, 0.86], 3: [0.62, 0.62], 6: [0.5, 0.82] };          // sap charges in «у», «ь», «к»
  TITLE1 = t1.letters.map((L, i) => setupLetter(L, { id: 'tA' + i, base: 'ultra', charge: ch1[i] ? 'sap' : null, chargeAt: ch1[i], start: T.wM + i * T.stag, spread: T.spread, d: 0.5, bloom: i === 0 || i === 4 ? 0.3 : 0 }));
  const ch2 = { 0: [0.3, 0.86], 2: [0.6, 0.9], 4: [0.75, 0.85] };            // ultramarine pooling at the bottoms
  TITLE2 = t2.letters.map((L, i) => setupLetter(L, { id: 'tB' + i, base: 'sap', charge: ch2[i] ? 'ultra' : null, chargeAt: ch2[i], cd: 0.46, start: T.wK + i * T.stag, spread: T.spread, d: 0.5, bloom: i === 1 || i === 3 ? 0.34 : 0 }));

  // two delicate drips from «о» and «д» down to the card (they land inside it: x in 100..1040)
  const dl = [[TITLE2[1], 0.52], [TITLE2[2], 0.86]];
  DRIPS = dl.map(([o, u], k) => {
    const x = o.L.bb.x + o.L.bb.w * u, y0 = bottomAt(o.L, x) - 7, r = K.rngOf('drip', k);
    const t0 = T.drip0 + k * 0.16, dur = 1.1 + k * 0.12;
    return { k, x, y0, y1: BAND.y + 8, t0, dur, land: t0 + dur, ph: r() * 6.28, ph2: r() * 6.28, pig: [['sap', 0.6], ['ultra', 0.45]] };
  });

  // code line positions (ink), per-char static jitter
  lctx.save(); lctx.setTransform(1, 0, 0, 1, 0, 0); lctx.font = `92px 'CodeB'`;
  const codeStr = 'hero.wave()', cw = lctx.measureText(codeStr).width, cx0 = BAND.x + BAND.w / 2 - cw / 2;
  CODE = Array.from(codeStr).map((ch, i) => {
    const x = cx0 + lctx.measureText(codeStr.slice(0, i)).width, w = lctx.measureText(ch).width, r = K.rngOf('code', i);
    return { ch, x, w, cx: x + w / 2, y: BAND.y + 163, jx: (r() - 0.5) * 2.2, jy: (r() - 0.5) * 3, t: T.type0 + i * T.typeDt };
  });
  lctx.restore();

  // poster word «Акварель»: size fitted to the card width
  lctx.save(); lctx.font = `200px 'Sans'`; const w200 = lctx.measureText('Акварель').width; lctx.restore();
  POSTER_SIZE = Math.min(205, 200 * 850 / w200);
  const pw = glyphs('Акварель', BAND.x + BAND.w / 2, BAND.y + 196, POSTER_SIZE);
  const PP = [['rose', 'gamboge'], ['rose', 'gamboge'], ['gamboge', 'rose'], ['gamboge', 'sap'], ['sap', 'gamboge'], ['ultra', 'sap'], ['ultra', 'rose'], ['rose', 'ultra']];
  POSTER = pw.letters.map((L, i) => setupLetter(L, { id: 'pA' + i, base: PP[i][0], charge: PP[i][1], chargeAt: [0.55, 0.8], cd: 0.4, start: T.pw0 + i * T.pstag, spread: T.pspread, end: Math.min(T.pw0 + i * T.pstag + T.pspread + 0.75, T.FREEZE), d: PP[i][0] === 'gamboge' ? 0.62 : 0.54, bloom: i === 2 || i === 5 ? 0.28 : 0 }));

  // the flood: an irregular halo behind the hero (front starts at the drop, at his feet)
  // a tongue of the flood runs to the damp card's right end (it chains the turn to the poster: the wick starts there)
  const tb = [BAND.x + BAND.w - 6, BAND.y + BAND.h * 0.6];
  const lobeA = Math.atan2((tb[1] - HC.y) / 0.96, tb[0] - HC.x), lobeLen = Math.hypot(tb[0] - HC.x, (tb[1] - HC.y) / 0.96) - RHALO;
  // the brand line ends at x ~1062 (screen y 668): a dent keeps the flood off it
  const dentA = Math.atan2((BAND.y + 368 - 20 - HC.y) / 0.96, 1075 - HC.x);
  HALO_POLY = blob(HC.x, HC.y, RHALO, 0.96, 1, 0.24, 0.09, 240, [[lobeA, lobeLen, 0.1, true], [dentA, -95, 0.2], [-0.9, 70, 0.4], [1.9, 60, 0.35]]);
  ROSE_POLY = blob(HC.x + 40, HC.y + 46, RHALO * 0.76, 0.96, 2, 0.22, 0.09, 200);
  BACKRUNS = [[0.35, 0.64, 78, 5.4], [2.6, 0.6, 66, 5.55], [-0.55, 0.8, 52, 5.65]].map(([a, u, r, t0]) => ({ x: HC.x + Math.cos(a) * RHALO * u, y: HC.y + Math.sin(a) * RHALO * u * 0.96, r, t0 }));
  // ultramarine charges dropped at the OUTER edge: blue on the paper, green only where they bleed into the gamboge
  ACCENTS = [[-1.62, 1.12, 70, 4.8], [-0.88, 1.1, 62, 4.88], [2.25, 1.08, 76, 4.98]].map(([a, u, rr, t0], k) => {
    const x = HC.x + Math.cos(a) * RHALO * u, y = HC.y + Math.sin(a) * RHALO * u * 0.96;
    return { k, x, y, r: rr, t0, poly: blob(x, y, rr, 0.85, 10 + k, 0.34, 0.14, 110) };
  });

  // splash: satellite droplets (in the air, then spatter on the paper)
  SPLASH = [];
  for (let i = 0; i < 16; i++) {
    const r = K.rngOf('splash', i), a = -Math.PI + (i / 15) * Math.PI * 1.0 + (r() - 0.5) * 0.3 + (i % 2 ? 0 : Math.PI * 0.06);
    const ang = i < 12 ? a : (r() * Math.PI * 2);
    const v = 650 + 1150 * r(), vz = 520 + 520 * r(), g = 9000, Tf = 2 * vz / g;
    const dist = 40 + v * Tf;                                      // starts on the crown ring (40 px)
    SPLASH.push({ i, a: ang, v, vz, g, Tf, land: T.IMPACT + Tf, lx: IMP.x + Math.cos(ang) * dist, ly: IMP.y + Math.sin(ang) * dist * 0.62, r: 4 + 4 * r(),
      pig: [[['gamboge', 1]], [['rose', 1]], [['ultra', 0.7], ['rose', 0.3]]][i % 3], sr: 6 + 8 * r() });
  }

  // ---- cue sheet (sound from the same constants) ----
  cue(0, 'pencil_long', 0.4);
  cue(T.wM, 'brush', 0.8); cue(T.wM + 0.12, 'soak', 0.55); cue(T.wK, 'brush', 0.75);
  DRIPS.forEach(d => cue(d.t0, 'plip', 0.22));
  cue(T.pan0, 'whoosh', 0.22);
  cue(T.card0, 'pencil_long', 0.35);
  cue(T.band0, 'brush', 1.0); cue(T.band1 + 0.05, 'soak', 0.35);
  DRIPS.forEach(d => cue(d.land, 'plip', 0.28));
  CODE.forEach(c => cue(c.t, 'key', 0.75));
  cue(T.sketch0 + 0.1, 'pencil_long', 0.28);
  cue(T.drop0 + 0.05, 'fall', 0.45);
  cue(T.IMPACT, 'click', 0.45); cue(T.IMPACT, 'drop', 1.0); cue(T.IMPACT, 'splash', 0.8); cue(T.IMPACT + 0.03, 'chime', 0.75); cue(T.IMPACT + 0.06, 'soak', 0.8);
  SPLASH.filter((s, i) => i % 4 === 0).forEach(s => cue(s.land, 'plip', 0.3));
  cue(T.IMPACT + 0.1, 'pop', 0.55);
  ACCENTS.forEach(a => cue(a.t0, 'brush', 0.25));
  cue(T.wick0, 'soak', 0.45);
  cue(T.pl0, 'pencil_long', 0.35);
  cue(T.pw0, 'brush', 0.7); cue(T.pw0 + 0.26, 'brush', 0.6);
  cue(T.brand0, 'pencil_long', 0.3);
  cue(T.FREEZE, 'chime', 0.55);
}

// ---------- the scene pieces ----------
function drawTitle(tt) {
  const all = TITLE1.concat(TITLE2);
  const gk = 1 - tw(tt, 0.55, 0.7);
  if (gk > 0.01) penS.guides([[[220, 470], [1700, 470]], [[220, 290], [1700, 290]], [[420, 720], [1500, 720]], [[420, 585], [1500, 585]]], gk, 'tg');
  all.forEach((o, k) => drawLetter(o, tt, clamp((tt - (-0.62 + k * 0.07)) / 0.4)));
}

function tubePolyC(C, hw) {
  const Lf = [], Rt = [];
  for (let i = 0; i < C.length; i++) {
    const a = C[Math.max(0, i - 1)], b = C[Math.min(C.length - 1, i + 1)];
    let tx = b[0] - a[0], ty = b[1] - a[1]; const tl = Math.hypot(tx, ty) || 1; tx /= tl; ty /= tl;
    const w = hw(i / Math.max(1, C.length - 1));
    Lf.push([C[i][0] - ty * w, C[i][1] + tx * w]); Rt.push([C[i][0] + ty * w, C[i][1] - tx * w]);
  }
  return Lf.concat(Rt.reverse());
}
function drawDrips(tt) {
  for (const d of DRIPS) {
    if (tt < d.t0) continue;
    const p = clamp((tt - d.t0) / d.dur), done = tt >= d.land + 0.9;
    const head = d.y0 + (d.y1 - d.y0) * E.ioQ(p);
    if (head - d.y0 < 3) continue;
    const C = [], xAt = y => d.x + 2.4 * Math.sin(y * 0.019 + d.ph) + 1.2 * Math.sin(y * 0.061 + d.ph2);
    for (let y = d.y0; y <= head; y += 6) C.push([xAt(y), y]);
    C.push([xAt(head), head]);
    // fed at the letter (a bulge), a pale trail (most pigment travels in the bead), a round dark bead at the head
    const tube = tubePolyC(C, u => 2.6 + 2.6 * Math.exp(-u * 14) - 0.4 * u);
    const hb = C[C.length - 1], br = p < 1 ? 6.6 : 5.0;
    const dry = done ? 1 : clamp((tt - d.land - 0.2) / 0.6);
    WC.wash({ id: 'drip' + d.k, pig: d.pig, d: 0.17, polys: [tube], grow: 0.3, wobble: 1.0, wobScale: 8,
      softMax: 0.15, soft: 0.15 * (1 - dry), dry, rim: 0.6, turb: 0.25, key: done ? 'drip' + d.k + '|done' : null });
    WC.wash({ id: 'bead' + d.k, pig: d.pig, d: 0.5, polys: [PEN.ellipse(hb[0], hb[1] - br * 0.2, br, br * 1.15)], wobble: 0.8, wobScale: 6, sigma: 1.4,
      dry, rim: 1.0, turb: 0.2, key: done ? 'bead' + d.k + '|done' : null });
  }
}

const bandPoly = () => PEN.rect(BAND.x, BAND.y, BAND.w, BAND.h, BAND.r);
function drawCard(tt) {
  if (tt >= T.card0) penS.shape(PEN.rect(BAND.x - 14, BAND.y - 12, BAND.w + 28, BAND.h + 24, 30), { w: 2.0, alpha: 0.6, id: 'card', gaps: 1, p: E.ioQ(clamp((tt - T.card0) / (T.card1 - T.card0))) });
  if (tt < T.band0) return;
  const done = tt >= T.band1 + 1.6;
  const R = done ? 1e5 : (BAND.w + 120) * E.outQ(clamp((tt - T.band0) / (T.band1 - T.band0)));
  const dry = done ? 1 : clamp((tt - T.band1 - 0.35) / 0.8);
  const blooms = DRIPS.map(d => ({ x: d.x, y: BAND.y + 26, r: done ? 34 : 34 * E.outQ(clamp((tt - d.land) / 0.5)), amp: 0.42, push: 0.4, rim: 0.9 }));
  WC.wash({ id: 'band', pig: [['ultra', 0.72], ['rose', 0.12], ['sienna', 0.2]], d: 0.165, polys: [bandPoly()], wobble: 7, wobScale: 26, softMax: 0.3, soft: 0.3 * (1 - dry),
    reveal: { type: 'lin', dir: [1, 0], x0: BAND.x - 10, y0: 0, R, J: 46, jScale: 60, front: 0.7, key: 'band' }, dry, rim: 1.0, rim2: 0.2, turb: 0.38, turbScale: 130,
    dryBrush: { x0: BAND.x, y0: 0, ux: 1, uy: 0, len: BAND.w, from: 0.8, amt: 0.9, edge: 0.5 }, blooms, shapeKey: 'band', key: done ? 'band|done' : null });
}

// the wick (5.25–6.1): the flood's tongue touches the damp card and its water runs left along it (a rose tide line)
const wickR = tt => (BAND.w + 80) * clamp((tt - T.wick0) / (T.wick1 - T.wick0));
const wickPassT = x => T.wick0 + (BAND.x + BAND.w + 20 - x) / (BAND.w + 80) * (T.wick1 - T.wick0);
function drawWick(tt) {
  if (tt < T.wick0) return;
  const done = tt >= T.wick1 + 0.7, dry = done ? 1 : clamp((tt - T.wick1 + 0.05) / 0.55);
  WC.wash({ id: 'wick', pig: [['rose', 0.8], ['gamboge', 0.2]], d: 0.07, polys: [bandPoly()], wobble: 7, wobScale: 26, softMax: 0.25, soft: 0.25 * (1 - dry),
    reveal: { type: 'lin', dir: [-1, 0], x0: BAND.x + BAND.w + 20, y0: 0, R: done ? 1e5 : wickR(tt), J: 40, jScale: 50, front: 2.4, fwr: 6, key: 'wick' },
    dry, rim: 0.6, turb: 0.3, shapeKey: 'band', key: done ? 'wick|done' : null });
}

function drawCode(tt) {
  if (tt < T.type0 - 0.35) return;
  const c = lctx;
  for (const ch of CODE) {
    if (tt < ch.t) continue;
    const k = tt < T.wick0 ? 0 : clamp((tt - wickPassT(ch.cx)) / 0.5);
    const x = ch.x + ch.jx, y = ch.y + ch.jy;
    if (k < 1) { inkChar(c, ch.ch, x - k * 5, y + k * 4, 1 + 8 * k, 0.3 + 0.25 * k); inkChar(c, ch.ch, x, y, 0, 0.92 * (1 - k) * (1 - k)); }
    if (k > 0) inkChar(c, ch.ch, x - k * 9, y + k * 6, 6 + 14 * k, 0.15 * k + 0.25 * k * (1 - k));
  }
  if (tt < T.IMPACT && Math.floor(tt * 4 + 1e-6) % 2 === 0) {           // caret (pencil) until Enter
    const last = CODE.filter(ch => tt >= ch.t).pop();
    const x = last ? last.x + last.w + 10 : CODE[0].x;
    penS.line([[x, CODE[0].y - 72], [x, CODE[0].y + 12]], { w: 3.4, alpha: 0.85, id: 'caret', gaps: 0, passes: 1 });
  }
}

function heroCfg(tt) {
  const I = T.IMPACT, alive = tt >= I;
  const raise = E.outBack(inv(T.wave0 - 0.24, T.wave0 + 0.1, tt));
  const wAmp = inv(T.wave0, T.wave0 + 0.15, tt) * (1 - inv(6.6, 6.95, tt));
  const wave = Math.sin((tt - T.wave0) * 10.5) * 0.34 * wAmp;
  let squash = 0;
  if (alive) {
    if (tt < I + 0.17) squash = -0.07 * Math.sin(Math.PI * inv(I, I + 0.17, tt));
    else squash = 0.09 * Math.exp(-(tt - I - 0.17) * 6) * Math.cos((tt - I - 0.17) * 14);
  }
  return {
    x: HP.x, y: HP.y, s: HP.s, id: 'hero', squash,
    blink: alive && tt >= I + 0.09 ? blinkAt(tt) : 1,
    look: !alive ? [0, 0] : tt < I + 0.5 ? [-0.2, 0.9] : tt < 5.8 ? [0.12, -0.12] : [-0.85, -0.12],
    shape: alive && tt < I + 0.6 ? 'o' : 'smile', mouth: 0, smile: 1,
    brow: alive ? 0.15 + 0.6 * (1 - inv(I + 0.5, I + 0.95, tt)) : -0.15,
    armR: { sh: lerp(-0.25, -1.35, raise) + wave, el: lerp(-0.3, -0.62, raise) },
    armL: { sh: -2.35, el: 0.35 },
  };
}
function drawHero(tt, camX, camY) {
  if (tt < T.sketch0) return;
  const cfg = heroCfg(tt);
  if (tt < T.IMPACT) {                                           // the sleeping pencil sketch draws itself
    cfg.reveal = E.outQ(clamp((tt - T.sketch0) / (T.sketch1 - T.sketch0)));
    cfg.wc = { cam: [camX, camY], washes: false, lineAlpha: 0.62 };
    HERO.draw(penS, cfg);
    return;
  }
  const frozen = tt >= T.FREEZE;
  if (frozen) penL.d = Math.floor(T.FREEZE * 12 + 1e-6);         // the dried poster: the last living drawing holds
  const boil = penL.d;
  cfg.wc = {
    cam: [camX, camY], washes: true, lineAlpha: lerp(0.62, 0.66, inv(T.IMPACT, T.IMPACT + 0.4, tt)),
    reveal: frozen ? null : { cx: IMP.x, cy: IMP.y, R: front(tt, RH, TAU_H), J: 30, fw: 6, front: 0.8, jScale: 40 },
    dryAt: (cx, cy) => { const ta = frontT(Math.hypot(cx - IMP.x, cy - IMP.y), RH, TAU_H); const dry = frozen ? 1 : clamp((tt - ta - 0.25) / 0.85); return { dry, soft: 0.6 * (1 - dry) }; },
    boil, key: frozen ? 'H|frozen' : null,
  };
  penL.boilAmp = 0.6;
  const out = HERO.draw(penL, cfg);
  out.washes.forEach(w => WC.wash(w));
  WC.cel(out.occ, { gap: 7, id: 'hero', boil });
}

function drawFlood(tt) {
  if (tt < T.IMPACT) return;
  const I = T.IMPACT, done = tt >= 6.5;
  const R = done ? 1e5 : front(tt, RFL, TAU_F);
  const dry = done ? 1 : clamp((tt - I - 0.85) / 1.1);
  const rv = (key, RR, J, J2) => ({ type: 'radial', cx: IMP.x, cy: IMP.y, ay: 0.9, R: RR, J, J2, jScale: 44, j2Scale: 220, front: 1.2, fw: 5, fwr: 8, key });
  WC.wash({ id: 'flood', pig: [['gamboge', 1]], d: 0.24, polys: [HALO_POLY], wobble: 6, wobScale: 30, softMax: 0.3, soft: 0.3 * (1 - dry), layer: 'bg',
    reveal: rv('flood', R, 46, 70), dry, rim: 1.35, rim2: 0.25, depl: 0.1, turb: 0.34, turbScale: 160,
    blooms: [{ x: IMP.x, y: IMP.y - 8, r: (done ? 1 : E.outQ(clamp((tt - I) / 0.9))) * 150, amp: 0.4, push: 0.55, rim: 1.0 }].concat(
      // backruns: while the flood dries, wetter water creeps back into it and leaves cauliflower edges
      BACKRUNS.map(b => ({ x: b.x, y: b.y, r: b.r * (done ? 1 : E.outQ(clamp((tt - b.t0) / 0.6))), amp: 0.42, push: 0.42, rim: 1.15 }))),
    key: done ? 'flood|done' : null });
  const Rr = done ? 1e5 : front(tt - 0.06, RFL, TAU_F) * 0.95;
  if (Rr > 2) WC.wash({ id: 'floodr', pig: [['rose', 1]], d: 0.2, polys: [ROSE_POLY], wobble: 5, wobScale: 24, softMax: 0.5, soft: 0.5 * (1 - dry), layer: 'bg',
    reveal: rv('floodr', Rr, 40, 60), dry, rim: 1.25, turb: 0.3, turbScale: 120,
    blooms: [{ x: HC.x - 30, y: HC.y - 30, r: RHALO * 0.55 * (done ? 1 : E.outQ(clamp((tt - I - 0.1) / 1.0))), amp: 0.34, push: 0.9, rim: 1.25 }],
    key: done ? 'floodr|done' : null });
  for (const a of ACCENTS) {                                      // ultramarine dropped into the wet edge
    if (tt < a.t0) continue;
    const ad = done || tt >= a.t0 + 1.25, ak = ad ? 1 : E.outQ(clamp((tt - a.t0) / 0.6));
    WC.wash({ id: 'acc' + a.k, pig: [['ultra', 1]], d: 0.22, polys: [a.poly], softMax: 0.9, soft: ad ? 0.4 : 0.9 - 0.5 * clamp((tt - a.t0) / 1.2), layer: 'bg',
      reveal: { type: 'radial', cx: a.x, cy: a.y, R: a.r * 1.35 * ak, J: 22, J2: 26, jScale: 30, j2Scale: 90, key: 'acc' + a.k },
      dry: ad ? 1 : clamp((tt - a.t0 - 0.45) / 0.8), rim: 0.85, wobble: 6, wobScale: 18, turb: 0.35, key: ad ? 'acc' + a.k + '|done' : null });
  }
  for (const s of SPLASH) {                                       // spatter where the satellite drops landed
    if (tt < s.land) continue;
    const sd = tt >= s.land + 0.7, sk = sd ? 1 : E.outQ(clamp((tt - s.land) / 0.1));
    WC.wash({ id: 'spat' + s.i, pig: s.pig, d: 0.6, polys: [PEN.ellipse(s.lx, s.ly, s.sr, s.sr * 0.9)], wobble: 1.6, wobScale: 7, sigma: 1.6, layer: 'bg',
      reveal: { type: 'radial', cx: s.lx, cy: s.ly, R: s.sr * 1.3 * sk, J: 3, key: 'spat' + s.i }, dry: sd ? 1 : clamp((tt - s.land - 0.1) / 0.5), rim: 1.2, turb: 0.2,
      key: sd ? 'spat' + s.i + '|done' : null });
  }
}

function drawPoster(tt) {
  if (tt < T.pl0) return;
  POSTER.forEach((o, k) => drawLetter(o, tt, clamp((tt - (T.pl0 + k * 0.05)) / 0.22)));
  if (tt >= T.brand0) penS.text('code-cartoon · ExampleProduct', BAND.x + BAND.w / 2, BAND.y + 368, { size: 66, font: 'hand', align: 'center', id: 'brand', p: clamp((tt - T.brand0) / (T.brand1 - T.brand0)), alpha: 0.85, boil: 0.6 });
}

// ---------- in the air (screen space, on top of the painting): the falling drop, the splash ----------
function waterDrop(x, y, rx, ry, a = 1, outline = 0.6) {
  const c = ctx, w = Math.ceil(rx * 2 + 4), h = Math.ceil(ry * 2 + 4);
  dctx.setTransform(1, 0, 0, 1, 0, 0); dctx.clearRect(0, 0, dropCv.width, dropCv.height);
  const m = 1.45;                                                 // refraction: the paper under the drop, magnified
  dctx.drawImage(c.canvas, x - w / 2 / m, y - h / 2 / m, w / m, h / m, 0, 0, w, h);
  const path = new Path2D(), k = Math.min(1, Math.max(0, ry / rx - 1));
  path.moveTo(x, y - ry);                                         // teardrop: round bottom, pointed top when stretched
  path.bezierCurveTo(x + rx * (0.25 + 0.5 * (1 - k)), y - ry * (0.55 - 0.25 * k), x + rx, y - ry * 0.1, x + rx, y + ry * 0.25);
  path.bezierCurveTo(x + rx, y + ry * 0.8, x + rx * 0.45, y + ry, x, y + ry);
  path.bezierCurveTo(x - rx * 0.45, y + ry, x - rx, y + ry * 0.8, x - rx, y + ry * 0.25);
  path.bezierCurveTo(x - rx, y - ry * 0.1, x - rx * (0.25 + 0.5 * (1 - k)), y - ry * (0.55 - 0.25 * k), x, y - ry);
  c.save(); c.globalAlpha = a;
  c.save(); c.clip(path);
  c.drawImage(dropCv, 0, 0, w, h, x - w / 2, y - h / 2, w, h);
  const gr = c.createRadialGradient(x - rx * 0.3, y - ry * 0.3, Math.min(rx, ry) * 0.1, x, y, Math.max(rx, ry) * 1.05);
  gr.addColorStop(0, 'rgba(255,255,255,0.12)'); gr.addColorStop(0.62, 'rgba(120,150,190,0.06)'); gr.addColorStop(1, 'rgba(28,46,88,0.45)');
  c.fillStyle = gr; c.fill(path);
  c.restore();
  c.lineWidth = Math.max(1.2, Math.min(2.2, rx * 0.09)); c.strokeStyle = `rgba(32,44,78,${outline})`; c.stroke(path);
  c.fillStyle = 'rgba(255,255,255,0.95)'; c.beginPath(); c.ellipse(x - rx * 0.36, y - ry * 0.2, rx * 0.26, ry * 0.17, -0.5, 0, Math.PI * 2); c.fill();
  c.fillStyle = 'rgba(255,255,255,0.5)'; c.beginPath(); c.ellipse(x + rx * 0.25, y + ry * 0.55, rx * 0.22, ry * 0.08, 0.3, 0, Math.PI * 2); c.fill();
  c.restore();
}
function softShadow(x, y, rx, ry, alpha, blur) {                 // a radial gradient, no canvas filter
  const c = ctx, R = 1 + blur / Math.max(4, rx);
  c.save(); c.translate(x, y); c.scale(rx, ry);
  const g = c.createRadialGradient(0, 0, 0, 0, 0, R);
  g.addColorStop(0, `rgba(36,44,72,${alpha.toFixed(3)})`); g.addColorStop(Math.max(0.05, 1 / R - 0.15), `rgba(36,44,72,${(alpha * 0.8).toFixed(3)})`); g.addColorStop(1, 'rgba(36,44,72,0)');
  c.fillStyle = g; c.beginPath(); c.arc(0, 0, R, 0, Math.PI * 2); c.fill(); c.restore();
}
function drawAir(tt, camX, camY) {
  const Ix = IMP.x - camX, Iy = IMP.y - camY;
  if (tt >= T.drop0 && tt < T.IMPACT) {
    const G = 15660, tau = tt - T.drop0, z = Math.max(26, 900 - 0.5 * G * tau * tau), v = G * tau;
    const st = 1 + Math.min(1.25, v / 4000), r = 19, top = Iy - z - r * st;
    softShadow(Ix + 8 + z * 0.06, Iy + 3 + z * 0.02, 20 + z * 0.014, 8 + z * 0.006, 0.3 * (1 - z / 1000), 2 + z * 0.014);
    ctx.save(); ctx.strokeStyle = 'rgba(70,80,105,0.32)'; ctx.lineWidth = 2; ctx.lineCap = 'round';   // pencil speed lines
    for (const [dx, k] of [[-7, 1], [6, 0.7]]) { ctx.beginPath(); ctx.moveTo(Ix + dx, top - 10); ctx.lineTo(Ix + dx * 1.1, top - 10 - (24 + v / 110) * k); ctx.stroke(); }
    ctx.restore();
    waterDrop(Ix, Iy - z, r, r * st);
  }
  const tau = tt - T.IMPACT;
  if (tau >= 0 && tau < 0.3) {
    if (tau < 0.13) {                                             // the flattened drop + a crown of water around it
      const rx = 50 + 380 * tau, ry = rx * 0.36, fade = 1 - tau / 0.15;
      waterDrop(Ix, Iy + 2, rx, ry, fade, 0.3);
      if (tau < 0.1) {
        const hk = 1 - tau / 0.1;
        for (let j = 0; j < 10; j++) {
          const r = K.rngOf('crown', j), ph = (j / 10) * Math.PI * 2 + (r() - 0.5) * 0.4;
          const bx = Ix + Math.cos(ph) * rx * 0.92, by = Iy + 2 + Math.sin(ph) * ry * 0.92, hgt = (26 + 26 * r()) * (0.4 + 0.6 * hk) * (0.75 + 0.25 * Math.sin(ph) + 0.25);
          ctx.save(); ctx.strokeStyle = 'rgba(70,96,140,0.32)'; ctx.lineWidth = 2.0; ctx.lineCap = 'round';
          ctx.beginPath(); ctx.moveTo(bx, by); ctx.quadraticCurveTo(bx + Math.cos(ph) * 6, by - hgt * 0.6, bx + Math.cos(ph) * 10, by - hgt); ctx.stroke(); ctx.restore();
          waterDrop(bx + Math.cos(ph) * 10, by - hgt, 4.2 + 1.5 * r(), (4.2 + 1.5 * r()) * 1.25, 0.9 + 0.1 * hk);
        }
      }
    }
    for (const s of SPLASH) {
      if (tau >= s.Tf) continue;
      const dist = 40 + s.v * tau, z = 18 * Math.sin(Math.PI * tau / s.Tf) + s.vz * tau - 0.5 * s.g * tau * tau;
      const gx = Ix + Math.cos(s.a) * dist, gy = Iy + Math.sin(s.a) * dist * 0.62;
      softShadow(gx + 3 + z * 0.05, gy + 2 + z * 0.02, s.r * 1.1, s.r * 0.5, 0.24, 1.5 + z * 0.03);
      waterDrop(gx, gy - z * 0.7, s.r, s.r * (1 + Math.min(0.6, Math.abs(s.vz - s.g * tau) / 1500)));
    }
  }
}

// ---------- frame ----------
const SCENES = { s1_title: 1, s2_code: 1, s3_turn: 1, s4_poster: 1 };   // one continuous sheet; names match TIMING.scenes
let LAST_TT = null;
function renderAt(t) {
  const tt = K.twos(t);
  if (tt === LAST_TT) return;             // on twos frames 2n and 2n+1 are one drawing: the canvas already holds it
  LAST_TT = tt;
  penL.frame(tt);
  const b = bumpAt(tt), camX = CAMX0 + b[0], camY = camYAt(tt) + b[1];
  WC.frame(camX, camY);
  lctx.setTransform(1, 0, 0, 1, 0, 0); lctx.clearRect(0, 0, CW, CH);
  lctx.setTransform(1, 0, 0, 1, -camX, -camY);
  drawTitle(tt);
  drawDrips(tt);
  drawCard(tt);
  drawWick(tt);
  drawCode(tt);
  drawFlood(tt);
  drawHero(tt, camX, camY);
  drawPoster(tt);
  lctx.setTransform(1, 0, 0, 1, 0, 0);
  WC.compose(ctx, lineCv);
  drawAir(tt, camX, camY);
}
