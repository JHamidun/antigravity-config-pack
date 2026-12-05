// hero_retro.js — the channel mascot (egg-Socrates) for the retro-print style.
// Geometry = engine/hero_egg.js (the mascot's SVG sticker, 512 box, origin between
// the feet, ~340 units tall at s = 1). Colour = comic colouring by tint percentages: every part is paper (PR.knock) +
// flat ink tints per plate (TINT below: 1 = solid ink, 0..1 = halftone tint) + a brush keyline on the K plate (PR.shape).
// Shading: light from the top left; shadows are halftone gradients (cyan on the white, black on the crust).
// Draws into the CURRENT print layer (the scene calls PR.layer('hero') first). API: HERO_R.draw(cfg), cfg keys as in
// hero_egg.js: x, y, s, dir, squash, lean, look, blink, brow, mouth, shape ('smile'|'grin'|'o'|'flat'), smile, armL, armR,
// scroll, spatula, spatAng, laurel, airpods, legs, id.
(function (G) {
  'use strict';
  const K = G.K, P = G.PEN, PR = G.PR;
  const OX = 256, OY = 430;
  const L = (x, y) => [x - OX, y - OY];
  const S = (d, step = 4) => P.svgPts(d, step).map(p => L(p[0], p[1]));

  const D_OUTER = 'M 150 200 Q 130 175 145 145 Q 158 122 188 110 Q 215 100 245 105 Q 275 100 305 108 Q 332 117 350 138 Q 365 158 360 188 Q 372 215 365 240 Q 372 280 360 320 Q 345 360 320 385 Q 290 405 256 405 Q 222 405 195 388 Q 168 368 155 335 Q 142 305 148 270 Q 138 240 150 200 Z';
  const D_INNER = 'M 158 205 Q 142 182 158 156 Q 172 138 196 128 Q 220 120 246 124 Q 273 120 298 128 Q 322 138 338 156 Q 352 175 348 198 Q 358 220 352 246 Q 358 280 348 314 Q 335 350 312 374 Q 287 392 256 392 Q 224 392 200 376 Q 178 358 168 330 Q 156 302 162 272 Q 152 238 158 205 Z';
  const D_TOGA = 'M 168 296 Q 178 290 200 294 Q 220 296 240 294 Q 258 292 278 294 Q 300 297 322 295 Q 342 290 350 298 Q 354 320 350 348 Q 346 372 338 386 Q 320 398 290 394 Q 256 395 225 394 Q 195 396 178 386 Q 168 370 164 348 Q 162 322 168 296 Z';
  const D_TRIM = 'M 170 300 Q 200 296 240 298 Q 270 296 322 298 Q 342 296 350 304';
  const D_SASH = 'M 300 296 Q 270 330 236 350 Q 205 368 176 380';

  // comic colouring: tint per plate
  const TINT = {
    crisp: { y: 1, m: 0.5, c: 0.14 },        // golden-brown crust: Y100 M50 C14
    yolk: { y: 1, m: 0.42 },                 // orange yolk eyes
    yolkHi: { y: 0.3 },
    toga: { y: 0.07 },
    togaShade: { c: 0.22 },
    badge: { c: 1, m: 0.72 },                // deep blue
    blush: { m: 0.4 },
    tongue: { m: 1, y: 0.6 },
    leaf: { c: 0.55, y: 1 }, leafGold: { y: 1, m: 0.3 },
    parch: { y: 0.45, m: 0.12 }, roll: { y: 0.65, m: 0.3 },
    wood: { y: 1, m: 0.62, k: 0.3 }, metal: { k: 0.2, c: 0.16 },
    feet: { y: 1, m: 0.5, c: 0.14 },
  };
  const DEF = {
    x: 0, y: 0, s: 1, dir: 1, squash: 0, lean: 0, look: [0, 0], blink: 0, brow: 0, mouth: 0, shape: 'smile', smile: 1,
    armL: { sh: -2.35, el: 0.35 }, armR: { sh: -0.25, el: -0.3 }, scroll: true, spatula: true, spatAng: 0.1,
    laurel: true, airpods: true, legs: [0, 0], id: 'hero',
  };
  function offsetPoly(C, hw) {
    const Lf = [], Rt = [];
    for (let i = 0; i < C.length; i++) {
      const a = C[Math.max(0, i - 1)], b = C[Math.min(C.length - 1, i + 1)];
      let tx = b[0] - a[0], ty = b[1] - a[1]; const tl = Math.hypot(tx, ty) || 1; tx /= tl; ty /= tl;
      const w = typeof hw === 'function' ? hw(i / (C.length - 1)) : hw;
      Lf.push([C[i][0] - ty * w, C[i][1] + tx * w]); Rt.push([C[i][0] + ty * w, C[i][1] - tx * w]);
    }
    return Lf.concat(Rt.reverse());
  }
  function leafPts(qx, qy, len, wd, a) {
    const ca = Math.cos(a), sa = Math.sin(a), out = [];
    const pt = (u, side) => { const x = u * len, y = side * wd * Math.sqrt(Math.max(0, 1 - u * u)) * (1 - 0.25 * u); return [qx + x * ca - y * sa, qy + x * sa + y * ca]; };
    for (let k = 0; k <= 16; k++) out.push(pt(k / 8 - 1, -1));
    for (let k = 15; k >= 1; k--) out.push(pt(k / 8 - 1, 1));
    return out;
  }

  function draw(cfg0) {
    const c = Object.assign({}, DEF, cfg0);
    c.armL = Object.assign({}, DEF.armL, cfg0.armL); c.armR = Object.assign({}, DEF.armR, cfg0.armR);
    const id = c.id;
    const KS = (pts, w, k, o = {}) => PR.shape('k', pts, Object.assign({ w, id: id + k }, o));   // closed keyline
    const KL = (pts, w, k, o = {}) => PR.line('k', pts, Object.assign({ w, id: id + k }, o));    // open keyline
    const part = (pts, spec) => { const path = P.toPath(pts); PR.knock(path); if (spec) PR.inks(path, spec); return path; };

    PR.save();
    PR.translate(c.x, c.y); PR.scale(c.s * c.dir, c.s); PR.rotate(c.lean); PR.scale(1 + c.squash * 0.55, 1 - c.squash);

    // ground shadow: black halftone dots
    PR.inks(P.ellipse(4, 6, 100, 15), { k: 0.42 });

    // legs + feet
    for (const side of [-1, 1]) {
      const lift = side < 0 ? c.legs[0] : c.legs[1];
      const top = [side * 30, -34], foot = [side * 36, -6 - lift];
      const leg = offsetPoly([top, [side * 33, -20 - lift * 0.5], foot], 6.5);
      part(leg, null); KS(leg, 2.4, 'leg' + side);
      const f = P.ellipse(foot[0] + side * 6, foot[1] + 2, 17, 8);
      part(f, TINT.feet); KS(f, 2.6, 'foot' + side);
    }

    // body: crust ring (tint + black gradient shadow on the lower right), egg white (paper) with a cyan shadow crescent
    const outer = S(D_OUTER, 5), inner = S(D_INNER, 5);
    const pOuter = part(outer, TINT.crisp);
    PR.grad(pOuter, 'k', -70, -300, 0, 110, -20, 0.34);
    const pInner = part(inner, null);
    const moved = inner.map(([x, y]) => [x * 0.96 - 30, y * 0.98 - 18]);
    PR.paint('fine', 'c', 1, cx => {
      cx.save(); cx.clip(pInner);
      const ev = new Path2D(); ev.rect(-500, -700, 1000, 900); ev.addPath(P.toPath(moved)); cx.clip(ev, 'evenodd');
      const g = cx.createLinearGradient(-30, -230, 100, -60);
      g.addColorStop(0, 'rgba(0,0,0,0.06)'); g.addColorStop(1, 'rgba(0,0,0,0.5)');
      cx.fillStyle = g; cx.fill(pInner); cx.restore();
    });
    KS(outer, 4.2, 'outer');
    KS(inner, 1.5, 'inner', { gaps: 2, boil: 0.6 });
    for (const [bx, by, br] of [[148, 220, 4], [365, 200, 5], [144, 280, 5], [362, 290, 4]]) KS(P.ellipse(...L(bx, by), br, br), 1.8, 'bump' + bx);

    // toga: paper + a whisper of yellow, cyan shade on the right, black drape lines, solid yellow trim
    const toga = S(D_TOGA, 5);
    const pToga = part(toga, TINT.toga);
    PR.paint('fine', 'c', TINT.togaShade.c, cx => { cx.save(); cx.clip(pToga); cx.fill(P.toPath(P.ellipse(...L(322, 362), 64, 52))); cx.restore(); });
    KS(toga, 3.0, 'toga');
    KL(S(D_SASH, 4), 2.4, 'sash');
    PR.line('y', S(D_TRIM, 4), { w: 4.2, id: id + 'trimY', boil: 0.5 });
    KL(S(D_TRIM, 4), 1.5, 'trimK');
    // hem ornament: a zigzag band (the greek key of hero_egg.js reads as the digits «9 9 9» once it is printed bold)
    const zz = []; for (let k = 0; k <= 16; k++) zz.push(L(182 + k * 9.6, k % 2 ? 377 : 386));
    PR.line('k', zz, { w: 1.6, id: id + 'hem', taper: false, boil: 0.4 });
    for (const [x0, x1] of [[200, 200], [282, 284], [322, 320]]) KL([L(x0, 312), L(x0 + 5, 345), L(x1, 380)], 1.4, 'fold' + x0);

    // H badge: deep blue, the letter knocked out to paper
    const badge = P.rect(...L(239, 318), 34, 34, 8);
    part(badge, TINT.badge);
    PR.knock(cx => {
      cx.lineWidth = 4; cx.lineCap = 'round'; cx.beginPath();
      cx.moveTo(...L(247, 326)); cx.lineTo(...L(247, 345)); cx.moveTo(...L(265, 326)); cx.lineTo(...L(265, 345));
      cx.moveTo(...L(247, 336)); cx.lineTo(...L(265, 336)); cx.stroke();
    });
    KS(badge, 2.4, 'badge');

    // face: blush dots, brows, mouth
    for (const bx of [180, 332]) PR.inks(P.ellipse(...L(bx, 252), 17, 9), TINT.blush);
    const by = -6 * c.brow;
    KL([L(197, 168 + by + 2), L(213, 161 + by - (c.brow > 0.5 ? 3 : 0)), L(229, 167 + by)], 3.8, 'browL');
    KL([L(283, 167 + by), L(299, 161 + by - (c.brow > 0.5 ? 3 : 0)), L(315, 168 + by + 2)], 3.8, 'browR');
    drawMouth(c, KS, KL);

    // eyes = yolks behind the glasses
    for (const [ex, side] of [[213, 'L'], [299, 'R']]) {
      const e = L(ex, 195), bl = K.clamp(c.blink), ry = 26 * (1 - bl * 0.92);
      const yolk = P.ellipse(e[0], e[1], 26, ry);
      part(yolk, TINT.yolk);
      if (bl < 0.6) { const hi = P.ellipse(e[0] - 8, e[1] - 9 * (ry / 26), 9, 6 * (ry / 26), -0.4); PR.knock(hi); PR.inks(hi, TINT.yolkHi); }
      KS(yolk, 2.6, 'yolk' + side);
      if (bl < 0.75) {
        const lx = K.clamp(c.look[0], -1, 1) * 9, ly = K.clamp(c.look[1], -1, 1) * 8 * (ry / 26);
        PR.inks(P.ellipse(e[0] + lx, e[1] + ly, 9.5, 9.5 * (ry / 26)), { k: 1 });
        PR.knock(P.ellipse(e[0] + lx - 3, e[1] + ly - 3 * (ry / 26), 3, 3 * (ry / 26)));
      } else {
        KL([[e[0] - 22, e[1]], [e[0], e[1] + 5], [e[0] + 22, e[1]]], 2.8, 'shut' + side);
      }
    }
    // glasses: heavy black frames, a paper glint
    for (const ex of [213, 299]) {
      KS(P.ellipse(...L(ex, 195), 32, 32), 5.4, 'gl' + ex);
      PR.knock(cx => { cx.lineWidth = 2.6; cx.lineCap = 'round'; cx.beginPath(); cx.moveTo(...L(ex - 19, 177)); cx.lineTo(...L(ex - 10, 170)); cx.stroke(); });
    }
    KL([L(245, 191), L(256, 187), L(267, 191)], 4.6, 'bridge');
    KL([L(181, 188), L(166, 183)], 3.6, 'tL');
    KL([L(331, 188), L(346, 183)], 3.6, 'tR');
    if (c.airpods) for (const ax of [156, 356]) {
      const bud = P.ellipse(...L(ax, 200), 9, 11), stem = P.rect(...L(ax - 3, 206), 6, 15, 3);
      part(bud, null); part(stem, null);
      KS(bud, 2, 'ap' + ax); KS(stem, 1.8, 'aps' + ax);
    }
    if (c.laurel) drawLaurel(c, part, KS, KL);
    drawArm(c, 'R', part, KS);
    drawArm(c, 'L', part, KS);
    PR.restore();
  }

  function drawMouth(c, KS, KL) {
    const m = K.clamp(c.mouth), cx = 0, cy = 268 - OY, w = c.shape === 'grin' ? 34 : 26, id = c.id;
    if (c.shape === 'o') {
      const o = P.ellipse(cx, cy + 4, 10 + m * 3, 12 + m * 6);
      PR.knock(o); PR.inks(o, { k: 1 }); KS(o, 2.6, 'mo');
      return;
    }
    if (m < 0.08 && c.shape !== 'grin') {
      const lift = c.shape === 'flat' ? 2 : 12 * c.smile;
      KL(P.spline([[cx - w, cy - 1], [cx, cy + lift], [cx + w, cy - 1]], 6), 3.4, 'smile');
      return;
    }
    const open = c.shape === 'grin' ? 12 + m * 14 : 4 + m * 20;
    const top = P.spline([[cx - w, cy - 2], [cx, cy + 3 * c.smile], [cx + w, cy - 2]], 6);
    const bot = P.spline([[cx + w, cy - 2], [cx, cy + open + 8 * c.smile], [cx - w, cy - 2]], 6);
    const shape = top.concat(bot), pm = P.toPath(shape);
    PR.knock(pm); PR.inks(pm, { k: 1 });
    // tongue: knocked out of the dark mouth (paper), then red; clipped to the mouth opening
    const tg = P.toPath(P.ellipse(cx, cy + open * 0.78, w * 0.5, open * 0.32));
    const inMouth = cx2 => { cx2.save(); cx2.clip(pm); cx2.fill(tg); cx2.restore(); };
    PR.knock(inMouth);
    PR.paint('solid', 'm', 1, inMouth);
    PR.paint('fine', 'y', TINT.tongue.y, inMouth);
    KS(shape, 2.8, 'mouth');
  }

  function drawLaurel(c, part, KS, KL) {
    KL(S('M 168 138 Q 256 88 344 138', 4), 2.2, 'larc');
    const leaves = [[176, 148, 6, -40], [184, 138, 7, -35], [194, 128, 7, -28], [206, 118, 8, -20], [219, 110, 8, -12], [232, 104, 8, -6], [246, 100, 8, -2]];
    leaves.forEach(([x, y, rx, a], i) => {
      for (const side of [1, -1]) {
        const lx = side > 0 ? x : 512 - x, la = (side > 0 ? a : -a) * Math.PI / 180;
        const lf = leafPts(...L(lx, y), rx * 1.45, 4.8, la);
        part(lf, i % 2 ? TINT.leafGold : TINT.leaf);
        KS(lf, 1.7, 'lf' + i + side);
      }
    });
    const ol = P.ellipse(...L(256, 96), 6, 6);
    PR.knock(ol); PR.inks(ol, { k: 1 });
  }

  function drawArm(c, side, part, KS) {
    const id = c.id + 'arm' + side, a = side === 'L' ? c.armL : c.armR;
    const shoulder = side === 'L' ? L(170, 318) : L(340, 310);
    const l1 = 46, l2 = 42;
    const elbow = [shoulder[0] + Math.cos(a.sh) * l1, shoulder[1] + Math.sin(a.sh) * l1];
    const ang2 = a.sh + a.el;
    const hand = [elbow[0] + Math.cos(ang2) * l2, elbow[1] + Math.sin(ang2) * l2];
    const C = P.spline([shoulder, elbow, hand], 6);
    if (side === 'L' && c.scroll) drawScroll(c, hand, part, KS);
    if (side === 'R' && c.spatula) drawSpatula(c, hand, part, KS);
    const tube = offsetPoly(C, u => 6.4 - u * 1.2);
    part(tube, TINT.crisp); KS(tube, 2.4, 'arm' + side, { id });
    const hd = P.ellipse(hand[0], hand[1], 9.8, 9.2);
    part(hd, TINT.crisp); KS(hd, 2.4, 'hand' + side, { id: id + 'h' });
  }

  function drawScroll(c, hand, part, KS) {
    const id = c.id + 'scroll';
    PR.save(); PR.translate(hand[0], hand[1]); PR.rotate(-0.12);
    const Wd = 78, Ht = 88, x0 = -Wd + 6, y0 = -Ht / 2 - 4;
    const body = P.rect(x0, y0, Wd, Ht, 3);
    part(body, TINT.parch); KS(body, 2.4, 'so', { id: id + 'o' });
    for (const yy of [y0, y0 + Ht]) { const roll = P.rect(x0 - 5, yy - 6, Wd + 10, 12, 6); part(roll, TINT.roll); KS(roll, 2.4, 'sr' + yy, { id: id + 'r' + yy }); }
    // «text» lines: short black strokes (a drawing, not text to read)
    [[14, 52], [14, 40], [14, 58]].forEach(([dx, len], i) => PR.line('k', [[x0 + dx, y0 + 24 + i * 19], [x0 + dx + len, y0 + 24 + i * 19]], { w: 3, id: id + 't' + i, boil: 0.6 }));
    PR.restore();
  }

  function drawSpatula(c, hand, part, KS) {
    const id = c.id + 'spat';
    PR.save(); PR.translate(hand[0], hand[1]); PR.rotate(c.spatAng);
    const handle = P.rect(-5, -96, 10, 104, 4);
    part(handle, TINT.wood); KS(handle, 2.2, 'sh', { id: id + 'ho' });
    const head = [[-24, -96], [24, -96], [27, -142], [-27, -142], [-24, -96]];
    part(head, TINT.metal); KS(head, 2.6, 'sm', { id: id + 'mo' });
    for (const sx of [-12, 0, 12]) PR.line('k', [[sx, -104], [sx * 1.05, -134]], { w: 2, id: id + 'sl' + sx, boil: 0.5 });
    PR.restore();
  }

  G.HERO_R = { draw, TINT, DEF, L, OY };
})(window);
