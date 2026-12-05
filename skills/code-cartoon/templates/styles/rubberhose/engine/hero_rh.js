// hero_rh.js — the channel mascot (fried-egg Socrates) as a 1930s rubber-hose cel: the body paths of engine/hero_egg.js
// (copied: they are private there), lifted onto noodle legs with big black shoes; noodle arms with no elbows and puffy
// white gloves; the yolk eyes behind thick glasses get pie-cut pupils; laurel, toga, H badge, spatula (left glove),
// the scroll tucked into the sash. Flat cel greys + ink outlines from engine/rh.js; lines boil a little per drawing.
// HERO_RH.draw(c, cfg) -> anchors in caller coordinates { handL, handR, head, top }.
// Local origin = between the feet on the ground, y up is negative; at s = 1 the hero is ~395 units tall (laurel top).
(function (G) {
  'use strict';
  const K = G.K, P = G.PEN, R = G.RH, PAL = G.RH.PAL;
  const OX = 256, OY = 430, LIFT = 52;                       // the egg sits LIFT units higher than in hero_egg.js: legs show
  const GS = 1.3;                                            // glove scale: cartoon gloves are oversized
  const L = (x, y) => [x - OX, y - OY - LIFT];
  const S = (d, step = 4) => P.svgPts(d, step).map(p => L(p[0], p[1]));
  // body paths from hero_egg.js (SVG box 512, the mascot's vector sticker)
  const D_OUTER = 'M 150 200 Q 130 175 145 145 Q 158 122 188 110 Q 215 100 245 105 Q 275 100 305 108 Q 332 117 350 138 Q 365 158 360 188 Q 372 215 365 240 Q 372 280 360 320 Q 345 360 320 385 Q 290 405 256 405 Q 222 405 195 388 Q 168 368 155 335 Q 142 305 148 270 Q 138 240 150 200 Z';
  const D_INNER = 'M 158 205 Q 142 182 158 156 Q 172 138 196 128 Q 220 120 246 124 Q 273 120 298 128 Q 322 138 338 156 Q 352 175 348 198 Q 358 220 352 246 Q 358 280 348 314 Q 335 350 312 374 Q 287 392 256 392 Q 224 392 200 376 Q 178 358 168 330 Q 156 302 162 272 Q 152 238 158 205 Z';
  const D_TOGA = 'M 168 296 Q 178 290 200 294 Q 220 296 240 294 Q 258 292 278 294 Q 300 297 322 295 Q 342 290 350 298 Q 354 320 350 348 Q 346 372 338 386 Q 320 398 290 394 Q 256 395 225 394 Q 195 396 178 386 Q 168 370 164 348 Q 162 322 168 296 Z';
  const D_TRIM = 'M 170 300 Q 200 296 240 298 Q 270 296 322 298 Q 342 296 350 304';
  const D_SASH = 'M 300 296 Q 270 330 236 350 Q 205 368 176 380';
  const SHOULDER = { L: L(150, 300), R: L(362, 294) };
  const HIP = { L: [-30, -82], R: [30, -82] };
  const EYE = { L: L(213, 195), R: L(299, 195) };

  const DEF = {
    x: 0, y: 0, s: 1, dir: 1, sx: 1, sy: 1, lean: 0, dy: 0, id: 'hero',
    armR: { h: [150, -112], bend: -0.25, glove: 'open', gAng: 0, spread: 1 },
    armL: { h: [-150, -118], bend: 0.25, glove: 'fist', gAng: 0, spatAng: 0 },
    legL: { a: [-42, -14], bend: 0.12 }, legR: { a: [42, -14], bend: -0.12 },
    eye: { s: 1, look: [0, 0], blink: 0, pop: 0 }, glassesLift: 0, brow: 0, mouth: 'smile', laurelLift: 0, laurelRot: 0,
    take: 0, shadow: 1,
  };
  const merge = (a, b) => Object.assign({}, a, b || {});

  function draw(c, cfg0) {
    const cfg = Object.assign({}, DEF, cfg0);
    for (const k of ['armR', 'armL', 'legL', 'legR', 'eye']) cfg[k] = merge(DEF[k], cfg0[k]);
    const id = cfg.id, W = 6.5;
    // anchors: local -> caller (same order as the transforms below)
    const ca = Math.cos(cfg.lean), sa = Math.sin(cfg.lean);
    const toCaller = ([px, py]) => { const x = px * cfg.sx, y = py * cfg.sy; return [cfg.x + (x * ca - y * sa) * cfg.s * cfg.dir, cfg.y + cfg.dy + (x * sa + y * ca) * cfg.s]; };

    // ground shadow: stays on the floor while the hero hops, shrinks with the height of the hop
    if (cfg.shadow > 0) {
      const k = 1 / (1 + Math.max(0, -cfg.dy) / 260);
      c.fillStyle = `rgba(18,18,18,${(0.34 * cfg.shadow * k).toFixed(3)})`;
      c.beginPath(); c.ellipse(cfg.x, cfg.y + 4 * cfg.s, 112 * cfg.s * k * Math.max(1, cfg.sx), 15 * cfg.s * k, 0, 0, Math.PI * 2); c.fill();
    }
    c.save();
    c.translate(cfg.x, cfg.y + cfg.dy);
    c.scale(cfg.s * cfg.dir, cfg.s);
    c.rotate(cfg.lean);
    c.scale(cfg.sx, cfg.sy);

    // legs: noodles from the hips to the shoes
    for (const side of ['L', 'R']) {
      const lg = cfg['leg' + side];
      R.hose(c, HIP[side], lg.a, lg.bend, 12, id + 'leg' + side);
    }
    R.shoe(c, cfg.legL.a[0] + 4, cfg.legL.a[1] + 4, 1, -1, { id: id + 'shoeL' });
    R.shoe(c, cfg.legR.a[0] - 4, cfg.legR.a[1] + 4, 1, 1, { id: id + 'shoeR' });

    // body: crisp ring (mid grey), egg white, a cel shadow crescent, a shine
    const outer = S(D_OUTER, 5), inner = S(D_INNER, 5);
    R.shape(c, outer, { fill: PAL.g2, w: W, id: id + 'outer', boil: 0.9 });
    const pIn = R.shape(c, inner, { fill: PAL.white, id: id + 'inner', boil: 0.7 });
    c.save(); c.clip(pIn);
    const moved = inner.map(([x, y]) => [x * 0.95 - 22, (y + 290) * 0.97 - 290 - 14]);
    const cres = new Path2D(); cres.rect(-400, -700, 800, 800); cres.addPath(P.toPath(moved, true));
    c.fillStyle = PAL.g5; c.fill(cres, 'evenodd');
    c.restore();
    R.shape(c, inner, { w: 3, id: id + 'innerL', boil: 0.7 });
    R.shape(c, R.lens(...L(178, 176), 20, 5.5, -1.05), { fill: PAL.white, id: id + 'shine', boil: 0.3 });

    // toga, dark trim band, sash, hem zigzag, H badge, the scroll tucked into the sash
    R.shape(c, S(D_TOGA, 5), { fill: PAL.g5, w: 4.5, id: id + 'toga', boil: 0.7 });
    R.line(c, S(D_TRIM, 4), { w: 8, line: PAL.g1, id: id + 'trim', boil: 0.5 });
    R.line(c, S(D_SASH, 4), { w: 3.2, id: id + 'sash' });
    const zig = [];
    for (let k = 0; k <= 16; k++) zig.push(L(184 + k * 9.5, k % 2 ? 380 : 386));
    R.line(c, zig, { w: 2.4, id: id + 'zig', boil: 0.3 });
    R.shape(c, P.rect(...L(239, 316), 36, 36, 8), { fill: PAL.ink, w: 2, id: id + 'badge', boil: 0.4 });
    for (const [a, b] of [[[248, 324], [248, 344]], [[266, 324], [266, 344]], [[248, 334], [266, 334]]]) R.line(c, [L(...a), L(...b)], { w: 4.2, line: PAL.white, id: id + 'H' + a[0] + b[1], boil: 0.2 });
    c.save(); c.translate(...L(196, 352)); c.rotate(-0.62);
    R.shape(c, P.rect(-26, -8, 52, 16, 3), { fill: PAL.white, w: 3, id: id + 'scroll', boil: 0.3 });
    for (const xx of [-26, 26]) R.shape(c, R.ell(xx, 0, 4.5, 9), { fill: PAL.g4, w: 2.6, id: id + 'scr' + xx, boil: 0.2 });
    R.line(c, [[-14, -2], [12, -2]], { w: 1.8, id: id + 'scrl', boil: 0.2 });
    c.restore();

    // face. Normal: eyes behind the glasses. Take: the glasses jump up and the eyes bulge out in front of the rims
    const e = cfg.eye, es = e.s, take = es > 1.15;
    const eyes = () => {
      for (const side of ['L', 'R']) {
        const [ex, ey0] = EYE[side], ey = ey0 - (e.pop || 0);
        R.shape(c, R.ell(ex, ey, 27 * es, 27 * es * (take ? 1.12 : 1)), { fill: PAL.yolk, w: take ? 4 : 2.6, id: id + 'yolk' + side, boil: 0.5 });
        R.shape(c, R.ell(ex - 9 * es, ey - 10 * es, 6 * es, 4 * es, -0.5), { fill: PAL.white, id: id + 'yh' + side, boil: 0.2 });
        R.pieEye(c, ex + e.look[0] * 6 * es, ey + 2 * es + e.look[1] * 5 * es, 13.5 * es, 19.5 * es, { blink: e.blink, id: id + 'pu' + side, w: 4.5 });
      }
    };
    const glasses = () => {
      const gl = -cfg.glassesLift;
      for (const side of ['L', 'R']) { const [ex, ey] = EYE[side]; R.shape(c, R.ell(ex, ey + gl, 33, 33), { w: 8, id: id + 'gl' + side, boil: 0.5 }); }
      R.line(c, [L(244, 191 + gl), L(256, 185 + gl), L(268, 191 + gl)], { w: 6, id: id + 'bridge' });
      R.line(c, [L(181, 188 + gl), L(164, 183 + gl * 0.5)], { w: 5, id: id + 'tL' });
      R.line(c, [L(331, 188 + gl), L(348, 183 + gl * 0.5)], { w: 5, id: id + 'tR' });
    };
    if (take) { glasses(); eyes(); } else { eyes(); glasses(); }
    const by = -12 * cfg.brow - (take ? 18 : 0);
    R.line(c, [L(195, 160 + by + 3), L(213, 152 + by), L(231, 159 + by)], { w: 5.5, id: id + 'browL' });
    R.line(c, [L(281, 159 + by), L(299, 152 + by), L(317, 160 + by + 3)], { w: 5.5, id: id + 'browR' });
    drawMouth(c, cfg);

    // laurel: dark leaves on an arc; can fly off the head in a take
    c.save();
    c.translate(0, -cfg.laurelLift); c.translate(0, -362); c.rotate(cfg.laurelRot); c.translate(0, 362);
    R.line(c, S('M 166 140 Q 256 86 346 140', 4), { w: 3.2, id: id + 'larc' });
    const leaves = [[176, 148, 6, -40], [184, 138, 7, -35], [194, 128, 7, -28], [206, 118, 8, -20], [219, 110, 8, -12], [232, 104, 8, -6], [246, 100, 8, -2]];
    leaves.forEach(([x, y, rx, a], i) => {
      for (const side of [1, -1]) {
        const lx = side > 0 ? x : 512 - x, la = (side > 0 ? a : -a) * Math.PI / 180;
        R.shape(c, R.lens(...L(lx, y), rx * 1.55, 5.8, la), { fill: i % 2 ? PAL.g4 : PAL.g5, w: 2.4, id: id + 'lf' + i + side, boil: 0.25 });
      }
    });
    R.shape(c, R.ell(...L(256, 96), 6, 6), { fill: PAL.ink, id: id + 'olive', boil: 0 });
    c.restore();

    // arms: noodles with no elbows; the left glove grips the spatula (drawn first: the fist covers the handle)
    const out = {};
    for (const side of ['L', 'R']) {
      const a = cfg['arm' + side], sh = SHOULDER[side];
      const hp = R.hosePts(sh, a.h, a.bend, a.bend2 == null ? a.bend : a.bend2);
      const ang = hp.endAng + (a.gAng || 0);
      if (side === 'L') drawSpatula(c, a.h, ang, a.spatAng || 0, id);
      R.line(c, hp.pts, { w: 11, id: id + 'arm' + side, boil: 0.45 });
      R.glove(c, a.h[0], a.h[1], ang, GS, a.glove, { id: id + 'glove' + side, flip: side === 'L' ? !a.flip : !!a.flip, spread: a.spread, w: 3.4 / GS * 1.1 });
      out['hand' + side] = toCaller([a.h[0] + Math.cos(ang) * 30 * GS, a.h[1] + Math.sin(ang) * 30 * GS]);
    }
    // take lines around the head
    if (cfg.take > 0) R.takeLines(c, 0, -300, 168, 232, 11, -Math.PI * 0.98, -Math.PI * 0.02, 4.5, id + 'tk');
    c.restore();
    out.head = toCaller([0, -280]); out.top = toCaller([0, -395 - cfg.laurelLift]);
    return out;
  }

  function drawMouth(c, cfg) {
    const id = cfg.id, cy = -206;
    if (cfg.mouth === 'o') {
      const o = R.ell(0, cy + 6, 13, 22);
      const p = R.shape(c, o, { fill: PAL.ink, w: 3, id: id + 'mo', boil: 0.4 });
      c.save(); c.clip(p); c.fillStyle = PAL.g2; c.beginPath(); c.ellipse(0, cy + 22, 10, 7, 0, 0, Math.PI * 2); c.fill(); c.restore();
      return;
    }
    const w = cfg.mouth === 'grin' ? 40 : 34, open = cfg.mouth === 'grin' ? 34 : 28;
    const top = P.spline([[-w, cy - 6], [0, cy + 2], [w, cy - 6]], 8), bot = P.spline([[w, cy - 6], [0, cy + open], [-w, cy - 6]], 8);
    const shp = top.concat(bot.slice(1));
    shp.push(shp[0]);
    const p = R.shape(c, shp, { fill: PAL.ink, w: 3, id: id + 'mouth', boil: 0.4 });
    c.save(); c.clip(p); c.fillStyle = PAL.g2; c.beginPath(); c.ellipse(2, cy + open - 4, w * 0.42, 10, 0, 0, Math.PI * 2); c.fill(); c.restore();
    for (const sd of [-1, 1]) R.line(c, [[sd * (w + 2), cy - 13], [sd * (w + 7), cy - 5], [sd * (w + 3), cy + 2]], { w: 3, id: id + 'dimple' + sd, boil: 0.3 });
  }

  // spatula held upright in a fist: the handle runs through the fist centre (glove-local x 25), the head on top
  function drawSpatula(c, wrist, ang, spatAng, id) {
    const fx = wrist[0] + Math.cos(ang) * 25 * GS, fy = wrist[1] + Math.sin(ang) * 25 * GS;
    c.save(); c.translate(fx, fy); c.rotate(spatAng);
    R.shape(c, P.rect(-5.5, -128, 11, 160, 5), { fill: PAL.g1, w: 3, id: id + 'spH', boil: 0.3 });
    const head = [[-24, -124], [24, -124], [28, -176], [-28, -176], [-24, -124]];
    R.shape(c, head, { fill: PAL.g4, w: 3.6, id: id + 'spM', boil: 0.35 });
    for (const sx of [-12, 0, 12]) R.line(c, [[sx, -134], [sx * 1.08, -166]], { w: 3, id: id + 'sl' + sx, boil: 0.2 });
    c.restore();
  }

  G.HERO_RH = { draw, DEF, L, SHOULDER, EYE };
})(window);
