// hero_egg.js — the channel mascot (copy of ./video-jobs/cartoon-cc/engine/hero.js), the full-size example of a hero.
// Same API as engine/hero.js: const a = HERO.draw(pen, cfg) returns the same anchors in the caller's coordinates:
// { handL, handR, mouth, eyeL, eyeR, top }. To use the mascot, load ../engine/hero_egg.js instead of ../engine/hero.js in
// pencil/index.html (and in gloss/index.html). Extra cfg here: shape 'grin', fills, sleep, sweat,
// scroll/spatula/laurel/airpods, scrollText, legs, brow, lean, dir. Note: cfg.pan is unused.
// HERO.GEOM — the mascot's geometry for any other style (ink, chalk, print, glass, particles, 3D): outline paths of every
// part, arm joints, eyes, laurel leaves, prop sizes, the draw order, and pure functions that return the outlines of a pose
// in local units (GEOM.parts(cfg), GEOM.armPts, GEOM.eye, ...) or set up the hero's transform (GEOM.enter(ctx, cfg)).
// A new style paints these outlines its own way instead of copying them (pitfalls No 133); HERO.draw reads the same data,
// so the pencil drawing and every style stay one hero.
// hero.js — 'Your Channel' mascot: fried-egg Socrates in a toga, nerd glasses, laurel, scroll «# prompt», spatula.
// Proportions follow the vector sticker ~/projects/sticker-pack/vector_test/handcraft_egg.svg (512 box);
// local origin = between the feet on the ground (SVG x 256, y 430). At s = 1 the hero is ~340 px tall.
(function (G) {
  'use strict';
  const K = G.K, P = G.PEN;
  const OX = 256, OY = 430;
  const L = (x, y) => [x - OX, y - OY];
  const S = (d, step = 4) => P.svgPts(d, step).map(p => L(p[0], p[1]));

  const D_OUTER = 'M 150 200 Q 130 175 145 145 Q 158 122 188 110 Q 215 100 245 105 Q 275 100 305 108 Q 332 117 350 138 Q 365 158 360 188 Q 372 215 365 240 Q 372 280 360 320 Q 345 360 320 385 Q 290 405 256 405 Q 222 405 195 388 Q 168 368 155 335 Q 142 305 148 270 Q 138 240 150 200 Z';
  const D_INNER = 'M 158 205 Q 142 182 158 156 Q 172 138 196 128 Q 220 120 246 124 Q 273 120 298 128 Q 322 138 338 156 Q 352 175 348 198 Q 358 220 352 246 Q 358 280 348 314 Q 335 350 312 374 Q 287 392 256 392 Q 224 392 200 376 Q 178 358 168 330 Q 156 302 162 272 Q 152 238 158 205 Z';
  const D_TOGA = 'M 168 296 Q 178 290 200 294 Q 220 296 240 294 Q 258 292 278 294 Q 300 297 322 295 Q 342 290 350 298 Q 354 320 350 348 Q 346 372 338 386 Q 320 398 290 394 Q 256 395 225 394 Q 195 396 178 386 Q 168 370 164 348 Q 162 322 168 296 Z';
  const D_TRIM = 'M 170 300 Q 200 296 240 298 Q 270 296 322 298 Q 342 296 350 304';
  // the toga drape crosses the chest diagonally (as on the stickers): sash from the right shoulder down to the left hip
  const D_SASH = 'M 300 296 Q 270 330 236 350 Q 205 368 176 380';
  const D_LARC = 'M 168 138 Q 256 88 344 138';             // the laurel's stem arc over the head

  // ---------- HERO.GEOM: the numbers of the mascot (HERO.draw uses exactly these) ----------
  // Units: the 512 sticker box of the SVG (L(x, y) -> local), except entries marked «local» (origin between the feet,
  // y down, s = 1). Frozen: copy before changing (`JSON.parse(JSON.stringify(...))`).
  const GEOM = {
    OX, OY, L, S, TOP: [256, 85],                          // TOP: the anchor `top` (above the laurel)
    D_OUTER, D_INNER, D_TOGA, D_TRIM, D_SASH, D_LARC,       // SVG paths: crisp ring, egg white, toga, gold trim, sash, laurel arc
    SHADOW: [0, 4, 92, 13],                                // local: ground shadow ellipse cx, cy, rx, ry
    // local, x mirrored by side (-1 left, +1 right): leg centreline top -> mid -> end (mid rises lift/2, end rises lift),
    // tube half-width hw; foot ellipse at end + [dx, dy] with radii rx, ry
    LEG: { top: [30, -34], mid: [33, -20], end: [36, -6], hw: 6.5, foot: [6, 2, 17, 8] },
    BUMPS: [[148, 220, 4], [365, 200, 5], [144, 280, 5], [362, 290, 4]],          // knobs of the crisp ring: x, y, r
    KEY: { x0: 180, dx: 20, n: 8, y: 384 },                // greek key on the toga hem: 8 motifs from x0 every dx
    FOLDS: [[200, 200], [282, 284], [322, 320]],           // toga folds: x at y 312 and at y 380 (x + 5 at y 345)
    BADGE: [239, 318, 34, 34, 8],                          // the «H» badge: x, y, w, h, corner radius
    BADGE_H: [[[247, 326], [247, 345]], [[265, 326], [265, 345]], [[247, 336], [265, 336]]],
    BLUSH: { x: [180, 332], y: 250, rx: 15, ry: 8 },
    // brows at brow = 0; all points move up by 6·brow, the middle 3 more when brow > 0.5, the outer ends sit 2 lower
    BROWS: { L: [[197, 168], [213, 161], [229, 167]], R: [[283, 167], [299, 161], [315, 168]] },
    MOUTH: { x: 256, y: 268, w: 26, wGrin: 34 },           // centre and half-width of the mouth
    EYES: { L: [213, 195], R: [299, 195], r: 26, blink: 0.92, look: [9, 8], pupil: 9 },   // yolk r; blink squashes ry by up to 92 %
    GLASSES: { r: 32, w: 5.2, bridge: [[245, 191], [256, 187], [267, 191]], templeL: [[181, 188], [166, 183]], templeR: [[331, 188], [346, 183]] },
    AIRPODS: { x: [156, 356], y: 200, bud: [9, 11], stem: { dx: -3, y: 206, w: 6, h: 15, r: 3 } },
    // leaves: x, y, half-width rx (leaf half-length = rx · len), angle in degrees; mirrored about x = 256 for the right side
    LAUREL: { leaves: [[176, 148, 6, -40], [184, 138, 7, -35], [194, 128, 7, -28], [206, 118, 8, -20], [219, 110, 8, -12], [232, 104, 8, -6], [246, 100, 8, -2]],
      len: 1.4, width: 4.6, olive: [256, 96, 5.5] },
    // arms: shoulders, upper / lower arm length, tube half-width hw0 at the shoulder minus hw1 at the hand, hand ellipse
    ARM: { L: [170, 318], R: [340, 310], l1: 46, l2: 42, hw0: 6.2, hw1: 1.2, hand: [9.5, 9] },
    // props in their own frame: origin = the hand, before the turn (scroll: rot rad; spatula: cfg.spatAng). The hand grips
    // the scroll's right edge (grip px inside it); rolls stick out by `over` on both sides; text lines from (dx, dy) every lh.
    SCROLL: { rot: -0.12, w: 78, h: 88, grip: 6, dy: -4, r: 3, roll: { over: 5, h: 12, r: 6 }, text: { dx: 8, dy: 22, lh: 18, size: 13 } },
    SPATULA: { handle: [-5, -96, 10, 104, 4], head: [[-24, -96], [24, -96], [27, -142], [-27, -142], [-24, -96]], slots: [-12, 0, 12],
      slotY: [-104, -134], slotK: 1.05, tip: 120 },        // handle: x, y, w, h, r; slot x spreads x slotK at the top; tip distance
    ORDER: ['shadow', 'legs', 'body', 'toga', 'badge', 'face', 'eyes', 'glasses', 'airpods', 'laurel', 'armR (+ spatula behind)', 'armL (+ scroll behind)'],
  };
  (function freeze(o) { Object.freeze(o); for (const v of Object.values(o)) if (v && typeof v === 'object' && !Object.isFrozen(v)) freeze(v); })(GEOM);

  const COL = {
    crisp: '#C98A3C', crispDark: '#8A5A22', white: '#F2E6C9', yolk: '#F39A1E', yolkHi: '#FFD45A', pupil: '#1E1A16',
    toga: '#E9E1D0', gold: '#C9A227', goldDark: '#8A6F1C', badge: '#2D40D8', blush: '#F48FA8', leaf: '#7FA236',
    leafGold: '#C9A227', olive: '#1B1F4A', wood: '#7A4A22', metal: '#8F959C', parch: '#E6CC8E', airpod: '#F4F4F4',
    tongue: '#D9606E', mouth: '#3A1E16', cyan: '#1FA2D8',
  };

  function rot(p, c, a) { const s = Math.sin(a), co = Math.cos(a), x = p[0] - c[0], y = p[1] - c[1]; return [c[0] + x * co - y * s, c[1] + x * s + y * co]; }
  function offsetPoly(C, hw) {           // centerline -> closed tube polygon
    const Lft = [], Rgt = [];
    for (let i = 0; i < C.length; i++) {
      const a = C[Math.max(0, i - 1)], b = C[Math.min(C.length - 1, i + 1)];
      let tx = b[0] - a[0], ty = b[1] - a[1]; const tl = Math.hypot(tx, ty) || 1; tx /= tl; ty /= tl;
      const w = typeof hw === 'function' ? hw(i / (C.length - 1)) : hw;
      Lft.push([C[i][0] - ty * w, C[i][1] + tx * w]); Rgt.push([C[i][0] + ty * w, C[i][1] - tx * w]);
    }
    return Lft.concat(Rgt.reverse());
  }

  // default pose
  const DEF = {
    x: 0, y: 0, s: 1, dir: 1, squash: 0, lean: 0, look: [0, 0], blink: 0, brow: 0, mouth: 0, shape: 'smile', smile: 1,
    armL: { sh: -2.35, el: 0.35 }, armR: { sh: -0.25, el: -0.3 }, scroll: true, spatula: true, spatAng: 0.1,
    laurel: true, airpods: true, legs: [0, 0], color: 0, reveal: 1, id: 'hero', scrollText: ['# prompt', '$ AI', '> hello'],
    pan: false, sweat: 0,
  };

  // ---------- pure geometry of a pose (local units unless said otherwise) ----------
  function pose(cfg0) {                  // cfg -> full pose with the defaults (as HERO.draw sees it)
    const c = Object.assign({}, DEF, cfg0);
    c.armL = Object.assign({}, DEF.armL, cfg0.armL); c.armR = Object.assign({}, DEF.armR, cfg0.armR);
    return c;
  }
  // the hero's transform, in the order HERO.draw applies it: translate(x, y) · scale(s·dir, s) · rotate(lean) · squash
  function enter(ctx, c) {
    ctx.translate(c.x, c.y);
    ctx.scale(c.s * c.dir, c.s);
    ctx.rotate(c.lean);
    ctx.scale(1 + c.squash * 0.55, 1 - c.squash);
  }
  // local -> caller coordinates of a pose (the same transform as enter(), for anchors and outlines in world units)
  function xform(c) {
    const ca = Math.cos(c.lean), sa = Math.sin(c.lean), qx = 1 + c.squash * 0.55, qy = 1 - c.squash;
    return ([px, py]) => { const x = px * qx, y = py * qy; return [c.x + (x * ca - y * sa) * c.s * c.dir, c.y + (x * sa + y * ca) * c.s]; };
  }
  // one leg (side -1 left, +1 right) lifted by `lift` units: centreline, tube and foot
  function leg(side, lift) {
    const G_ = GEOM.LEG, F = G_.foot;
    const top = [side * G_.top[0], G_.top[1]], mid = [side * G_.mid[0], G_.mid[1] - lift * 0.5], foot = [side * G_.end[0], G_.end[1] - lift];
    return { side, line: [top, mid, foot], tube: offsetPoly([top, mid, foot], G_.hw), foot: P.ellipse(foot[0] + side * F[0], foot[1] + F[1], F[2], F[3]) };
  }
  // arm chain shoulder -> elbow -> hand in local coordinates (also used for the returned hand anchors)
  function armPts(c, side) {
    const A = GEOM.ARM, a = side === 'L' ? c.armL : c.armR, shoulder = side === 'L' ? L(A.L[0], A.L[1]) : L(A.R[0], A.R[1]);
    const l1 = A.l1, l2 = A.l2;
    const elbow = [shoulder[0] + Math.cos(a.sh) * l1, shoulder[1] + Math.sin(a.sh) * l1];
    const ang2 = a.sh + a.el;
    return { shoulder, elbow, ang2, hand: [elbow[0] + Math.cos(ang2) * l2, elbow[1] + Math.sin(ang2) * l2] };
  }
  // + the arm's tube (shoulder -> hand, thinning) and the hand ellipse
  function arm(c, side) {
    const A = GEOM.ARM, a = armPts(c, side);
    const C = P.spline([a.shoulder, a.elbow, a.hand], 6);
    return Object.assign(a, { line: C, tube: offsetPoly(C, u => A.hw0 - u * A.hw1), handE: P.ellipse(a.hand[0], a.hand[1], A.hand[0], A.hand[1]) });
  }
  // one eye: yolk centre e, radii (ry squashed by the blink), open (pupil shown), pupil centre and radii
  function eye(c, side) {
    const E_ = GEOM.EYES, e = L(E_[side][0], E_[side][1]), bl = K.clamp(c.blink), ry = E_.r * (1 - bl * E_.blink), k = ry / E_.r;
    const lx = K.clamp(c.look[0], -1, 1) * E_.look[0], ly = K.clamp(c.look[1], -1, 1) * E_.look[1] * k;
    return { e, bl, rx: E_.r, ry, k, open: bl < 0.75, lx, ly, pupil: [e[0] + lx, e[1] + ly], pr: [E_.pupil, E_.pupil * k] };
  }
  function brow(c, side) {
    const B = GEOM.BROWS[side], by = -6 * c.brow, up = c.brow > 0.5 ? 3 : 0;
    return side === 'L' ? [L(B[0][0], B[0][1] + by + 2), L(B[1][0], B[1][1] + by - up), L(B[2][0], B[2][1] + by)]
      : [L(B[0][0], B[0][1] + by), L(B[1][0], B[1][1] + by - up), L(B[2][0], B[2][1] + by + 2)];
  }
  // pointed leaf (lens shape) centred at (qx,qy), half-length len, half-width wd, angle a
  function leafPts(qx, qy, len, wd, a) {
    const ca = Math.cos(a), sa = Math.sin(a), out = [];
    const pt = (u, side) => { const x = u * len, y = side * wd * Math.sqrt(Math.max(0, 1 - u * u)) * (1 - 0.25 * u); return [qx + x * ca - y * sa, qy + x * sa + y * ca]; };
    for (let k = 0; k <= 16; k++) out.push(pt(k / 8 - 1, -1));
    for (let k = 15; k >= 1; k--) out.push(pt(k / 8 - 1, 1));
    return out;
  }
  // the 14 laurel leaves in draw order: { i (0 = lowest), side (+1 left as drawn, -1 mirrored), pts }
  function laurel() {
    const LR = GEOM.LAUREL, out = [];
    LR.leaves.forEach(([x, y, rx, a], i) => {
      for (const side of [1, -1]) {
        const lx = side > 0 ? x : 512 - x, la = (side > 0 ? a : -a) * Math.PI / 180;
        out.push({ i, side, pts: leafPts(...L(lx, y), rx * LR.len, LR.width, la) });
      }
    });
    return out;
  }
  // the props in their own frame (origin = the hand, before the turn): HERO.draw draws them under ctx.translate/rotate
  function scrollFrame() {
    const Sc = GEOM.SCROLL, W = Sc.w, H = Sc.h, x0 = -W + Sc.grip, y0 = -H / 2 + Sc.dy, R_ = Sc.roll;
    return { W, H, x0, y0, body: P.rect(x0, y0, W, H, Sc.r), rolls: [y0, y0 + H].map(yy => P.rect(x0 - R_.over, yy - R_.h / 2, W + 2 * R_.over, R_.h, R_.r)) };
  }
  function spatulaFrame() {
    const Sp = GEOM.SPATULA;
    return { handle: P.rect(...Sp.handle), head: Sp.head, slots: Sp.slots.map(sx => [[sx, Sp.slotY[0]], [sx * Sp.slotK, Sp.slotY[1]]]) };
  }
  // the props of a pose in LOCAL coordinates (rotated about the hand): { body, rolls, text: [x, y, angle] } / { handle, head, slots, tip }
  function props(c) {
    const out = {}, turn = (h, a) => q => rot([h[0] + q[0], h[1] + q[1]], h, a);
    if (c.scroll) {
      const h = armPts(c, 'L').hand, f = scrollFrame(), R = turn(h, GEOM.SCROLL.rot), T = GEOM.SCROLL.text;
      out.scroll = { body: f.body.map(R), rolls: f.rolls.map(r => r.map(R)), text: c.scrollText.map((s, i) => R([f.x0 + T.dx, f.y0 + T.dy + i * T.lh]).concat([GEOM.SCROLL.rot])) };
    }
    if (c.spatula) {
      const h = armPts(c, 'R').hand, f = spatulaFrame(), R = turn(h, c.spatAng);
      out.spatula = { handle: f.handle.map(R), head: f.head.map(R), slots: f.slots.map(s => s.map(R)), tip: [h[0] + Math.sin(c.spatAng) * GEOM.SPATULA.tip, h[1] - Math.cos(c.spatAng) * GEOM.SPATULA.tip] };
    }
    return out;
  }
  // every outline of a pose, local units (map with .toCaller for world units, or draw under GEOM.enter(ctx, c)):
  // shadow, legs [{line, tube, foot}], outer, inner, toga, trim, sash, larc, bumps, folds, key, badge, badgeH, blush, brows,
  // mouth {x, y, w}, eyes {L, R} (see eye()), glasses, airpods, leaves, arms {L, R} (see arm()), scroll, spatula, anchors
  function parts(cfg0, step = 4) {
    const c = pose(cfg0 || {}), toCaller = xform(c), Gm = GEOM, mk = ([x, y]) => L(x, y);
    const sp = props(c), aL = arm(c, 'L'), aR = arm(c, 'R');
    return {
      c, toCaller, order: Gm.ORDER,
      shadow: P.ellipse(...Gm.SHADOW),
      legs: [-1, 1].map(side => leg(side, side < 0 ? c.legs[0] : c.legs[1])),
      outer: S(D_OUTER, step), inner: S(D_INNER, step), toga: S(D_TOGA, step), trim: S(D_TRIM, step), sash: S(D_SASH, step), larc: S(D_LARC, step),
      bumps: Gm.BUMPS.map(([x, y, r]) => P.ellipse(...L(x, y), r, r)),
      folds: Gm.FOLDS.map(([x0, x1]) => [L(x0, 312), L(x0 + 5, 345), L(x1, 380)]),
      key: Array.from({ length: Gm.KEY.n }, (_, k) => { const x0 = Gm.KEY.x0 + k * Gm.KEY.dx, y = Gm.KEY.y; return [L(x0, y), L(x0 + 6, y), L(x0 + 6, y - 6), L(x0 + 3, y - 6), L(x0 + 3, y - 2), L(x0 + 7, y - 2)]; }),
      badge: P.rect(...L(Gm.BADGE[0], Gm.BADGE[1]), Gm.BADGE[2], Gm.BADGE[3], Gm.BADGE[4]), badgeH: Gm.BADGE_H.map(s => s.map(mk)),
      blush: Gm.BLUSH.x.map(bx => P.ellipse(...L(bx, Gm.BLUSH.y), Gm.BLUSH.rx, Gm.BLUSH.ry)),
      brows: { L: brow(c, 'L'), R: brow(c, 'R') },
      mouth: { x: Gm.MOUTH.x - OX, y: Gm.MOUTH.y - OY, w: c.shape === 'grin' ? Gm.MOUTH.wGrin : Gm.MOUTH.w },
      eyes: { L: eye(c, 'L'), R: eye(c, 'R') },
      glasses: { L: P.ellipse(...L(...Gm.EYES.L), Gm.GLASSES.r, Gm.GLASSES.r), R: P.ellipse(...L(...Gm.EYES.R), Gm.GLASSES.r, Gm.GLASSES.r),
        bridge: Gm.GLASSES.bridge.map(mk), templeL: Gm.GLASSES.templeL.map(mk), templeR: Gm.GLASSES.templeR.map(mk) },
      airpods: Gm.AIRPODS.x.map(ax => ({ bud: P.ellipse(...L(ax, Gm.AIRPODS.y), Gm.AIRPODS.bud[0], Gm.AIRPODS.bud[1]),
        stem: P.rect(...L(ax + Gm.AIRPODS.stem.dx, Gm.AIRPODS.stem.y), Gm.AIRPODS.stem.w, Gm.AIRPODS.stem.h, Gm.AIRPODS.stem.r) })),
      leaves: laurel(), olive: P.ellipse(...L(Gm.LAUREL.olive[0], Gm.LAUREL.olive[1]), Gm.LAUREL.olive[2], Gm.LAUREL.olive[2]),
      arms: { L: aL, R: aR }, scroll: sp.scroll || null, spatula: sp.spatula || null,
      anchors: { handL: toCaller(aL.hand), handR: toCaller(aR.hand), mouth: toCaller([0, Gm.MOUTH.y - OY]), eyeL: toCaller(L(...Gm.EYES.L)),
        eyeR: toCaller(L(...Gm.EYES.R)), top: toCaller(L(...Gm.TOP)) },
    };
  }

  function draw(pen, cfg0) {
    const c = pose(cfg0);
    const ctx = pen.ctx, id = c.id, col = K.clamp(c.color), g = pen.pal.line;
    const rv = (a, b) => K.inv(a, b, c.reveal);            // draw-on window of a part
    // local -> caller coordinates (same order as the ctx calls below), for the returned anchors
    const toCaller = xform(c);
    // tone fill: graphite tone hatch fades out as colored pencil fades in
    const fp = c.fills == null ? 1 : c.fills;
    const tone = (Pts, color, greyAlpha, o = {}) => {
      const path = P.toPath(Pts), bb = P.bbox(Pts);
      const p = Math.min(o.p == null ? 1 : o.p, fp);
      if (greyAlpha > 0 && col < 1) pen.hatch(path, bb, Object.assign({ color: g, alpha: greyAlpha * (1 - col), gap: o.gap || 5.5, w: 1.3, len: 50, id: id + (o.k || 't') + 'g', p }, o.grey || {}));
      if (col > 0 && color) pen.hatch(path, bb, { color, alpha: (o.alpha || 0.7) * col, gap: o.cgap || 3.6, w: o.cw || 2.4, len: 55, cross: true, crossAngle: 0.55, id: id + (o.k || 't') + 'c', angle: o.angle == null ? -0.9 : o.angle, p });
      return path;
    };

    ctx.save();
    enter(ctx, c);

    // ground shadow
    const sh = P.ellipse(...GEOM.SHADOW);
    pen.hatch(P.toPath(sh), P.bbox(sh), { p: fp, color: g, alpha: 0.35 * rv(0.85, 1), gap: 5, w: 1.2, angle: -0.3, id: id + 'shadow', len: 40 });

    // legs + feet (legs: [lift left, lift right] in units)
    if (rv(0.55, 0.7) > 0) {
      for (const side of [-1, 1]) {
        const lg = leg(side, side < 0 ? c.legs[0] : c.legs[1]), tube = lg.tube, f = lg.foot;
        pen.paper(tube); tone(tube, COL.white, 0.12, { k: 'leg' + side, p: rv(0.6, 0.75) });
        pen.shape(tube, { w: 2.2, id: id + 'leg' + side, p: rv(0.55, 0.7), gaps: 0 });
        pen.paper(f); tone(f, COL.crisp, 0.2, { k: 'foot' + side, p: rv(0.6, 0.75) });
        pen.shape(f, { w: 2.4, id: id + 'foot' + side, p: rv(0.55, 0.7), gaps: 0 });
      }
    }

    // body: crisp ring, egg white, shading
    const outer = S(D_OUTER, 5), inner = S(D_INNER, 5);
    const pOuter = P.toPath(outer);
    pen.paper(pOuter);
    tone(outer, COL.crisp, 0.32, { k: 'crisp', gap: 4.5, p: rv(0.3, 0.5), cgap: 3.2 });
    const pInner = pen.paper(inner);
    // egg-white shading on the right and bottom (light from top-left)
    ctx.save(); ctx.clip(pInner);
    if (col > 0) pen.hatch(pInner, P.bbox(inner), { color: COL.white, alpha: 0.32 * col, gap: 5, w: 2, id: id + 'white', len: 60 });
    // shadow crescent on the right/bottom: inside the white, outside a copy of it moved up-left
    const moved = inner.map(([x, y]) => [x * 0.97 - 26, y * 0.98 - 16]);
    const cres = new Path2D(); cres.rect(-400, -500, 800, 600); cres.addPath(P.toPath(moved));
    ctx.clip(cres, 'evenodd');
    pen.hatch(pInner, P.bbox(inner), { color: col > 0.5 ? '#B89A62' : g, alpha: 0.3, gap: 5, w: 1.3, id: id + 'shade', p: Math.min(rv(0.45, 0.6), fp), len: 40, angle: -1.1 });
    ctx.restore();
    pen.shape(outer, { w: 3.4, color: col > 0.5 ? COL.crispDark : g, id: id + 'outer', p: rv(0, 0.3), gaps: 1 });
    pen.shape(inner, { w: 1.6, alpha: 0.55, id: id + 'inner', p: rv(0.12, 0.35), gaps: 2, passes: 1 });
    for (const [bx, by, br] of GEOM.BUMPS) {
      const b = P.ellipse(...L(bx, by), br, br);
      pen.shape(b, { w: 1.6, id: id + 'bump' + bx, p: rv(0.25, 0.35), gaps: 0, passes: 1 });
    }

    // toga with diagonal drape, gold trim, greek key, folds
    const toga = S(D_TOGA, 5);
    pen.paper(toga);
    tone(toga, COL.toga, 0.1, { k: 'toga', p: rv(0.5, 0.65), alpha: 0.45 });
    const togaShade = P.ellipse(...L(318, 360), 60, 50);
    ctx.save(); ctx.clip(P.toPath(toga));
    pen.hatch(P.toPath(togaShade), P.bbox(togaShade), { color: g, alpha: 0.18, gap: 6, w: 1.1, id: id + 'togash', p: Math.min(rv(0.5, 0.65), fp), len: 40 });
    ctx.restore();
    pen.shape(toga, { w: 2.8, id: id + 'toga', p: rv(0.32, 0.5), gaps: 1 });
    pen.line(S(D_SASH, 4), { w: 2.2, id: id + 'sash', p: rv(0.4, 0.52), alpha: 0.75 });
    pen.line(S(D_TRIM, 4), { w: 3.2, color: col > 0.3 ? COL.gold : g, alpha: col > 0.3 ? 0.95 : 0.6, id: id + 'trim', p: rv(0.42, 0.55) });
    const KY = GEOM.KEY;
    for (let k = 0; k < KY.n; k++) {
      const x0 = KY.x0 + k * KY.dx;
      const key = [L(x0, 384), L(x0 + 6, 384), L(x0 + 6, 378), L(x0 + 3, 378), L(x0 + 3, 382), L(x0 + 7, 382)];
      pen.line(key, { w: 1.5, color: col > 0.3 ? COL.gold : g, alpha: 0.75, id: id + 'gk' + k, p: rv(0.5 + k * 0.01, 0.56 + k * 0.01), passes: 1, gaps: 0, taper: false });
    }
    for (const [x0, x1] of GEOM.FOLDS) pen.line([L(x0, 312), L(x0 + 5, 345), L(x1, 380)], { w: 1.3, alpha: 0.35, id: id + 'fold' + x0, p: rv(0.52, 0.6), passes: 1 });

    // H badge
    const BG = GEOM.BADGE, badge = P.rect(...L(BG[0], BG[1]), BG[2], BG[3], BG[4]);
    pen.paper(badge);
    tone(badge, COL.badge, 0.55, { k: 'badge', gap: 2.8, cgap: 2.2, alpha: 0.95, p: rv(0.55, 0.65) });
    pen.shape(badge, { w: 2.2, id: id + 'badge', p: rv(0.52, 0.6), gaps: 0 });
    const hc = '#F7F1E3';
    GEOM.BADGE_H.forEach((s, i) => pen.line([L(...s[0]), L(...s[1])], { w: 3, color: hc, alpha: rv(0.62, 0.66), id: id + 'h' + (i + 1), gaps: 0, passes: 1 }));

    // face: blush, brows, mouth
    const BL = GEOM.BLUSH;
    if (col > 0) for (const bx of BL.x) { const b = P.ellipse(...L(bx, BL.y), BL.rx, BL.ry); pen.hatch(P.toPath(b), P.bbox(b), { color: COL.blush, alpha: 0.55 * col, gap: 2.6, w: 2, id: id + 'blush' + bx, angle: -0.4, len: 20 }); }
    pen.line(brow(c, 'L'), { w: 3.4, id: id + 'browL', p: rv(0.68, 0.74), gaps: 0 });
    pen.line(brow(c, 'R'), { w: 3.4, id: id + 'browR', p: rv(0.68, 0.74), gaps: 0 });
    drawMouth(pen, c, rv(0.74, 0.8), col);

    // eyes = yolks (behind the glasses)
    for (const side of ['L', 'R']) {
      const E = eye(c, side), e = E.e, ry = E.ry, k = E.k;
      const yolk = P.ellipse(e[0], e[1], E.rx, ry);
      pen.paper(yolk);
      tone(yolk, COL.yolk, 0.38, { k: 'yolk' + side, gap: 3.6, cgap: 2.4, alpha: 0.9, p: rv(0.62, 0.72) });
      if (col > 0) { const hi = P.ellipse(e[0] - 8, e[1] - 9 * k, 9, 6 * k, -0.4); pen.hatch(P.toPath(hi), P.bbox(hi), { color: COL.yolkHi, alpha: 0.85 * col, gap: 2, w: 2.2, id: id + 'yhi' + side, len: 14 }); }
      pen.shape(yolk, { w: 2.4, id: id + 'yolk' + side, p: rv(0.6, 0.68), gaps: 0, color: col > 0.5 ? '#9A4A0A' : g });
      if (E.open) {
        const lx = E.lx, ly = E.ly;
        const pu = P.ellipse(E.pupil[0], E.pupil[1], E.pr[0], E.pr[1]);
        pen.solid(pu, COL.pupil, rv(0.7, 0.74));
        pen.shape(pu, { w: 1.4, id: id + 'pu' + side, gaps: 0, passes: 1, alpha: rv(0.7, 0.74) });
        const sp = P.ellipse(e[0] + lx - 3, e[1] + ly - 3 * k, 2.8, 2.8 * k);
        ctx.globalAlpha = rv(0.72, 0.76); ctx.fillStyle = '#FFFDF6'; ctx.fill(P.toPath(sp)); ctx.globalAlpha = 1;
      } else {
        pen.line([[e[0] - 22, e[1]], [e[0], e[1] + 5], [e[0] + 22, e[1]]], { w: 2.6, id: id + 'shut' + side, gaps: 0 });
      }
    }
    // glasses
    const GL = GEOM.GLASSES;
    for (const ex of [GEOM.EYES.L[0], GEOM.EYES.R[0]]) {
      const fr = P.ellipse(...L(ex, GEOM.EYES.L[1]), GL.r, GL.r);
      pen.shape(fr, { w: GL.w, color: '#1E1E22', id: id + 'gl' + ex, p: rv(0.76, 0.84), gaps: 0 });
      const rf = [L(ex - 18, 176), L(ex - 10, 170)];
      pen.line(rf, { w: 2.2, color: '#FFFFFF', alpha: 0.75 * rv(0.84, 0.86), id: id + 'rf' + ex, gaps: 0, passes: 1 });
    }
    pen.line(GL.bridge.map(q => L(q[0], q[1])), { w: 4.5, color: '#1E1E22', id: id + 'bridge', p: rv(0.82, 0.86), gaps: 0 });
    pen.line(GL.templeL.map(q => L(q[0], q[1])), { w: 3.4, color: '#1E1E22', id: id + 'tL', p: rv(0.84, 0.86), gaps: 0 });
    pen.line(GL.templeR.map(q => L(q[0], q[1])), { w: 3.4, color: '#1E1E22', id: id + 'tR', p: rv(0.84, 0.86), gaps: 0 });
    // airpods
    const AP = GEOM.AIRPODS;
    if (c.airpods) for (const ax of AP.x) {
      const bud = P.ellipse(...L(ax, AP.y), AP.bud[0], AP.bud[1]), stem = P.rect(...L(ax + AP.stem.dx, AP.stem.y), AP.stem.w, AP.stem.h, AP.stem.r);
      pen.paper(bud); pen.paper(stem);
      pen.shape(bud, { w: 1.8, id: id + 'ap' + ax, p: rv(0.84, 0.88), gaps: 0, passes: 1 });
      pen.shape(stem, { w: 1.6, id: id + 'aps' + ax, p: rv(0.84, 0.88), gaps: 0, passes: 1 });
    }
    // laurel
    if (c.laurel) drawLaurel(pen, c, rv(0.86, 0.95), col);

    // arms + props
    drawArm(pen, c, 'R', rv(0.88, 0.96), col, tone);
    drawArm(pen, c, 'L', rv(0.88, 0.96), col, tone);
    if (c.sleep > 0) {
      for (let k = 0; k < 3; k++) {
        const ph = ((pen.d / 12 * 0.5 + k / 3) % 1);
        pen.text('z', 120 + k * 26 + ph * 30, -330 - ph * 120 - k * 30, { size: 26 + k * 10, font: 'handb', id: id + 'z' + k, alpha: c.sleep * Math.sin(ph * Math.PI) });
      }
    }
    if (c.sweat > 0) {
      const sw = [L(345, 150), L(352, 162), L(347, 170), L(340, 162), L(345, 150)];
      pen.paper(sw); if (col > 0) pen.fill(sw, { color: COL.cyan, alpha: 0.6 * col * c.sweat, id: id + 'sw' }); pen.shape(sw, { w: 1.8, alpha: c.sweat, id: id + 'swo', gaps: 0 });
    }
    ctx.restore();
    return { handL: toCaller(armPts(c, 'L').hand), handR: toCaller(armPts(c, 'R').hand), mouth: toCaller([0, GEOM.MOUTH.y - OY]),
      eyeL: toCaller(L(...GEOM.EYES.L)), eyeR: toCaller(L(...GEOM.EYES.R)), top: toCaller(L(...GEOM.TOP)) };
  }

  function drawMouth(pen, c, p, col) {
    const id = c.id, m = K.clamp(c.mouth), M = GEOM.MOUTH;
    const cx = M.x - OX, cy = M.y - OY, w = c.shape === 'grin' ? M.wGrin : M.w;
    if (c.shape === 'o') {
      const o = P.ellipse(cx, cy + 4, 9 + m * 3, 10 + m * 6);
      pen.solid(o, COL.mouth, 0.9 * p); pen.shape(o, { w: 2.4, id: id + 'mo', p, gaps: 0 });
      return;
    }
    if (m < 0.08 && c.shape !== 'grin') {
      const lift = c.shape === 'flat' ? 2 : 12 * c.smile;
      pen.line([[cx - w, cy], [cx, cy + lift], [cx + w, cy]].length ? P.spline([[cx - w, cy - 1], [cx, cy + lift], [cx + w, cy - 1]], 6) : [], { w: 3, id: id + 'smile', p, gaps: 0 });
      return;
    }
    const open = 4 + m * 20;
    const top = P.spline([[cx - w, cy - 2], [cx, cy + 3 * c.smile], [cx + w, cy - 2]], 6);
    const bot = P.spline([[cx + w, cy - 2], [cx, cy + open + 8 * c.smile], [cx - w, cy - 2]], 6);
    const shape = top.concat(bot);
    pen.solid(shape, COL.mouth, 0.92 * p);
    if (col > 0 && m > 0.25) { const tg = P.ellipse(cx, cy + open * 0.75, w * 0.5, open * 0.3); pen.solid(tg, COL.tongue, 0.85 * col * p); }
    pen.shape(shape, { w: 2.6, id: id + 'mouth', p, gaps: 0 });
  }

  function drawLaurel(pen, c, p, col) {
    if (p <= 0) return;
    const id = c.id;
    pen.line(S(D_LARC, 4), { w: 2, color: col > 0.3 ? COL.goldDark : pen.pal.line, alpha: 0.7, id: id + 'larc', p });
    for (const { i, side, pts: lf } of laurel()) {
      const kk = K.inv(i / 7, i / 7 + 0.3, p);
      if (kk <= 0) continue;
      pen.paper(lf);
      if (col > 0) pen.hatch(P.toPath(lf), P.bbox(lf), { color: i % 2 ? COL.leafGold : COL.leaf, alpha: 0.9 * col, gap: 2, w: 2, id: id + 'lf' + i + side, len: 14 });
      else pen.hatch(P.toPath(lf), P.bbox(lf), { color: pen.pal.line, alpha: 0.3, gap: 3, w: 1.1, id: id + 'lfg' + i + side, len: 12 });
      pen.shape(lf, { w: 1.6, id: id + 'lfo' + i + side, p: kk, gaps: 0, passes: 1 });
    }
    const OL = GEOM.LAUREL.olive, ol = P.ellipse(...L(OL[0], OL[1]), OL[2], OL[2]);
    pen.solid(ol, col > 0.3 ? COL.olive : '#2A2A30', p);
  }

  function drawArm(pen, c, side, p, col, tone) {
    if (p <= 0) return;
    const id = c.id + 'arm' + side;
    const A = arm(c, side), hand = A.hand, ang2 = A.ang2;
    // props behind the hand
    if (side === 'L' && c.scroll) drawScroll(pen, c, hand, ang2, p, col);
    if (side === 'R' && c.spatula) drawSpatula(pen, c, hand, p, col);
    const tube = A.tube;
    pen.paper(tube);
    tone(tube, COL.crisp, 0.18, { k: 'arm' + side, p, cgap: 3, alpha: 0.6 });
    pen.shape(tube, { w: 2.2, id, p, gaps: 0 });
    const hd = A.handE;
    pen.paper(hd); tone(hd, COL.crisp, 0.2, { k: 'hand' + side, p, cgap: 3, alpha: 0.6 });
    pen.shape(hd, { w: 2.2, id: id + 'h', p, gaps: 0 });
    c['_hand' + side] = hand;
  }

  function drawScroll(pen, c, hand, ang, p, col) {
    const ctx = pen.ctx, id = c.id + 'scroll', T = GEOM.SCROLL.text;
    ctx.save(); ctx.translate(hand[0], hand[1]); ctx.rotate(GEOM.SCROLL.rot);
    const f = scrollFrame(), x0 = f.x0, y0 = f.y0, body = f.body;   // the hand grips the right edge of the scroll
    pen.paper(body);
    if (col > 0) pen.fill(body, { color: COL.parch, alpha: 0.55 * col, id: id + 'f' });
    else pen.hatch(P.toPath(body), P.bbox(body), { color: pen.pal.line, alpha: 0.12, gap: 6, w: 1.1, id: id + 'g' });
    pen.shape(body, { w: 2.2, id: id + 'o', p, gaps: 0 });
    [y0, y0 + f.H].forEach((yy, j) => {
      const roll = f.rolls[j];
      pen.paper(roll); if (col > 0) pen.fill(roll, { color: '#D6B66E', alpha: 0.7 * col, id: id + 'r' + yy });
      pen.shape(roll, { w: 2.2, id: id + 'ro' + yy, p, gaps: 0 });
    });
    c.scrollText.forEach((ln, i) => {
      pen.text(ln, x0 + T.dx, y0 + T.dy + i * T.lh, { size: T.size, font: 'codeb', color: i === 2 && col > 0.3 ? COL.cyan : '#3A2A18', id: id + 't' + i, p: K.inv(0.6, 1, p) });
    });
    ctx.restore();
  }

  function drawSpatula(pen, c, hand, p, col) {
    const ctx = pen.ctx, id = c.id + 'spat', Sp = GEOM.SPATULA;
    ctx.save(); ctx.translate(hand[0], hand[1]); ctx.rotate(c.spatAng);
    const f = spatulaFrame(), handle = f.handle;
    pen.paper(handle);
    if (col > 0) pen.fill(handle, { color: COL.wood, alpha: 0.8 * col, id: id + 'w', angle: 1.4 }); else pen.hatch(P.toPath(handle), P.bbox(handle), { color: pen.pal.line, alpha: 0.35, gap: 4, w: 1.1, id: id + 'wg', angle: 1.4 });
    pen.shape(handle, { w: 2, id: id + 'ho', p, gaps: 0 });
    const head = f.head;
    pen.paper(head);
    if (col > 0) pen.fill(head, { color: COL.metal, alpha: 0.55 * col, id: id + 'm' }); else pen.hatch(P.toPath(head), P.bbox(head), { color: pen.pal.line, alpha: 0.18, gap: 5, w: 1.1, id: id + 'mg' });
    pen.shape(head, { w: 2.4, id: id + 'mo', p, gaps: 0 });
    Sp.slots.forEach((sx, i) => pen.line(f.slots[i], { w: 1.8, alpha: 0.8, id: id + 'sl' + sx, gaps: 0, passes: 1, p }));
    c._spatTip = [hand[0] + Math.sin(c.spatAng) * Sp.tip, hand[1] - Math.cos(c.spatAng) * Sp.tip];
    ctx.restore();
  }

  // HERO.GEOM = the frozen data above + the pure functions (pose, transform, outlines of a pose)
  const GEO = Object.freeze(Object.assign({}, GEOM, { pose, enter, xform, leg, armPts, arm, eye, brow, leafPts, laurel, scrollFrame, spatulaFrame, props, parts, offsetPoly }));
  G.HERO = { draw, COL, DEF, L, GEOM: GEO };
})(window);
