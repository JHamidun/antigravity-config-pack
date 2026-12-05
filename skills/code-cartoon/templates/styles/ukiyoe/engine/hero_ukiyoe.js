// hero_ukiyoe.js — the channel mascot (fried-egg Socrates) as a figure of a woodblock print.
// Geometry = engine/hero_egg.js (the sticker's SVG paths, 512 box, origin between the feet, ~340 units tall at s = 1);
// the paths are private there, so they are copied (pitfalls No 133). Instead of graphite hatching every part is
// carved: paper (MK.knock — the block is cut away there) + flat pigment per block (MK.fill / bokashi shading) + a carved
// key line on the sumi block (MK.carve). Light from the top left; shadows are bokashi gradients, as on kimono in prints.
// Colours by block: odo (ochre) — crust, yolks, arms, scroll, spatula handle; shu (vermilion) — yolk rims, blush, tongue,
// hem key-pattern; bero (Prussian blue) — the H badge, laurel overprint; ai (indigo) — shadows, the spatula's metal.
// Draws into the CURRENT MK layer. API: HERO_U.draw(cfg) — cfg keys as in hero_egg.js: x, y, s, dir, squash, lean, look,
// blink, brow, mouth, shape ('smile'|'grin'|'o'|'flat'), smile, armL, armR, scroll, spatula, spatAng, laurel, airpods,
// legs, id. Returns anchors { handL, handR, top } in the caller's coordinates and the silhouette parts.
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
  const D_SASH = 'M 300 296 Q 270 330 236 350 Q 205 368 176 380';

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
  const ell = (cx, cy, rx, ry, rot = 0) => P.ellipse(cx, cy, rx, ry, rot);

  function draw(cfg0) {
    const c = Object.assign({}, DEF, cfg0);
    c.armL = Object.assign({}, DEF.armL, cfg0.armL); c.armR = Object.assign({}, DEF.armR, cfg0.armR);
    const id = c.id;
    const KS = (pts, w, k, o = {}) => MK.carveShape(pts, Object.assign({ w, id: id + k }, o));     // closed key line
    const KL = (pts, w, k, o = {}) => MK.carve(pts, Object.assign({ w, id: id + k }, o));          // open key line
    const part = (pts, spec) => { MK.knock(pts); if (spec) MK.fill(pts, spec); return MK.path(pts); };

    MK.save();
    MK.translate(c.x, c.y); MK.scale(c.s * c.dir, c.s); MK.rotate(c.lean); MK.scale(1 + c.squash * 0.55, 1 - c.squash);

    // ground shadow: an indigo bokashi on the sand
    const gs = ell(4, 4, 104, 15);
    MK.radial(gs, 'ai', 4, 4, 10, 0.4, 104, 0.0);

    // legs + feet
    for (const side of [-1, 1]) {
      const lift = side < 0 ? c.legs[0] : c.legs[1];
      const top = [side * 30, -34], foot = [side * 36, -6 - lift];
      const leg = offsetPoly([top, [side * 33, -20 - lift * 0.5], foot], 6.5);
      part(leg, { odo: 0.42 }); KS(leg, 2.2, 'leg' + side);
      const f = ell(foot[0] + side * 6, foot[1] + 2, 17, 8);
      part(f, { odo: 0.85 }); KS(f, 2.4, 'foot' + side);
    }

    // body: crust ring (ochre + a sumi bokashi toward the lower right), egg white = paper with an indigo shadow crescent
    const outer = S(D_OUTER, 5), inner = S(D_INNER, 5);
    part(outer, { odo: 0.8 });
    MK.bokashi(outer, 'sumi', -60, -300, 0.0, 110, -10, 0.2);
    MK.bokashi(outer, 'shu', -100, -330, 0.0, 120, 0, 0.16);
    const pInner = part(inner, null);
    const moved = inner.map(([x, y]) => [x * 0.96 - 30, y * 0.98 - 18]);
    MK.paint('ai', 1, cx => {
      cx.save(); cx.clip(pInner);
      const ev = new Path2D(); ev.rect(-500, -700, 1000, 900); ev.addPath(MK.path(moved)); cx.clip(ev, 'evenodd');
      const g = cx.createLinearGradient(-30, -230, 100, -60);
      g.addColorStop(0, 'rgba(0,0,0,0.05)'); g.addColorStop(1, 'rgba(0,0,0,0.3)');
      cx.fillStyle = g; cx.fill(pInner); cx.restore();
    }, MK.boxOf(inner, 2));
    KS(outer, 4.2, 'outer');
    KS(inner, 1.5, 'inner', { wob: 0.1 });
    for (const [bx, by, br] of [[148, 220, 4], [365, 200, 5], [144, 280, 5], [362, 290, 4]]) KS(ell(...L(bx, by), br, br), 1.6, 'bump' + bx);

    // toga: paper, an indigo bokashi on the shaded side, sash, ochre trim, vermilion key-pattern hem
    const toga = S(D_TOGA, 5);
    const pToga = part(toga, null);
    MK.paint('ai', 1, cx => { cx.save(); cx.clip(pToga); const g = cx.createLinearGradient(...L(250, 300), ...L(352, 380)); g.addColorStop(0, 'rgba(0,0,0,0)'); g.addColorStop(1, 'rgba(0,0,0,0.26)'); cx.fillStyle = g; cx.fill(pToga); cx.restore(); }, MK.boxOf(toga, 2));
    KS(toga, 2.8, 'toga');
    KL(S(D_SASH, 4), 2.1, 'sash');
    MK.carve(S(D_TRIM, 4), { w: 4.4, pig: 'odo', d: 1, id: id + 'trimO', taper: false });
    KL(S(D_TRIM, 4), 1.3, 'trimK');
    // hem: a vermilion band of two lines and dots (a meander printed bold reads as «9 9 9», retro test)
    MK.carve([L(176, 377), L(256, 379), L(340, 377)], { w: 1.8, pig: 'shu', d: 1, id: id + 'hem1', taper: false, wob: 0.03 });
    MK.carve([L(180, 388), L(256, 390), L(334, 388)], { w: 1.8, pig: 'shu', d: 1, id: id + 'hem2', taper: false, wob: 0.03 });
    for (let k = 0; k < 14; k++) { const hx = 186 + k * 11; MK.fill(ell(...L(hx, 383 + (hx - 256) * (hx - 256) * -0.00003), 2.1, 2.1), { shu: 1 }); }
    for (const [x0, x1] of [[200, 200], [282, 284], [322, 320]]) KL([L(x0, 312), L(x0 + 5, 345), L(x1, 380)], 1.2, 'fold' + x0, { taper: [0.3, 0.4], tip: 0.1 });

    // H badge: Prussian blue, the letter cut out (paper)
    const badge = P.rect(...L(239, 318), 34, 34, 8);
    part(badge, { bero: 1 });
    MK.knock(cx => { cx.lineWidth = 4.2; cx.lineCap = 'round'; cx.beginPath(); cx.moveTo(...L(247, 326)); cx.lineTo(...L(247, 345)); cx.moveTo(...L(265, 326)); cx.lineTo(...L(265, 345)); cx.moveTo(...L(247, 336)); cx.lineTo(...L(265, 336)); cx.stroke(); }, MK.boxOf(badge, 4));
    KS(badge, 2.2, 'badge');

    // face: blush, brows, mouth
    for (const bx of [180, 332]) MK.radial(ell(...L(bx, 252), 18, 10), 'shu', ...L(bx, 252), 2, 0.42, 18, 0.06);
    const by = -6 * c.brow;
    KL([L(197, 168 + by + 2), L(213, 161 + by - (c.brow > 0.5 ? 3 : 0)), L(229, 167 + by)], 3.6, 'browL', { taper: [0.25, 0.45], tip: 0.3 });
    KL([L(283, 167 + by), L(299, 161 + by - (c.brow > 0.5 ? 3 : 0)), L(315, 168 + by + 2)], 3.6, 'browR', { taper: [0.45, 0.25], tip: 0.3 });
    drawMouth(c, KS, KL);

    // eyes = yolks: ochre + a vermilion bokashi rim (= orange), paper highlight, sumi pupils
    for (const [ex, side] of [[213, 'L'], [299, 'R']]) {
      const e = L(ex, 195), bl = K.clamp(c.blink), ry = 26 * (1 - bl * 0.92);
      const yolk = ell(e[0], e[1], 26, ry);
      part(yolk, { odo: 1 });
      MK.radial(yolk, 'shu', e[0] + 4, e[1] + 4, 6, 0.0, 27, 0.5);
      if (bl < 0.6) MK.knock(ell(e[0] - 9, e[1] - 9 * (ry / 26), 8, 5.5 * (ry / 26), -0.4));
      KS(yolk, 2.4, 'yolk' + side);
      if (bl < 0.75) {
        const lx = K.clamp(c.look[0], -1, 1) * 9, ly = K.clamp(c.look[1], -1, 1) * 8 * (ry / 26);
        MK.fill(ell(e[0] + lx, e[1] + ly, 9.5, 9.5 * (ry / 26)), { sumi: 1 });
        MK.knock(ell(e[0] + lx - 3, e[1] + ly - 3 * (ry / 26), 2.8, 2.8 * (ry / 26)));
      } else {
        KL([[e[0] - 22, e[1]], [e[0], e[1] + 5], [e[0] + 22, e[1]]], 2.8, 'shut' + side);
      }
    }
    // glasses: heavy sumi frames
    for (const ex of [213, 299]) KS(ell(...L(ex, 195), 32, 32), 5.4, 'gl' + ex, { wob: 0.04 });
    KL([L(245, 191), L(256, 187), L(267, 191)], 4.4, 'bridge', { taper: false });
    KL([L(181, 188), L(166, 183)], 3.4, 'tL', { taper: [0, 0.5] });
    KL([L(331, 188), L(346, 183)], 3.4, 'tR', { taper: [0, 0.5] });
    if (c.airpods) for (const ax of [156, 356]) {
      const bud = ell(...L(ax, 200), 9, 11), stem = P.rect(...L(ax - 3, 206), 6, 15, 3);
      part(bud, null); part(stem, null);
      KS(bud, 1.8, 'ap' + ax); KS(stem, 1.6, 'aps' + ax);
    }
    if (c.laurel) drawLaurel(c, part, KS, KL);
    const hR = drawArm(c, 'R', part, KS);
    const hL = drawArm(c, 'L', part, KS);
    MK.restore();
    const ca = Math.cos(c.lean), sa = Math.sin(c.lean);
    const toCaller = ([px, py]) => [c.x + (px * ca - py * sa) * c.s * c.dir, c.y + (px * sa + py * ca) * c.s];
    return { handR: toCaller(hR), handL: toCaller(hL), top: toCaller(L(256, 85)) };
  }

  function drawMouth(c, KS, KL) {
    const m = K.clamp(c.mouth), cx = 0, cy = 268 - OY, w = c.shape === 'grin' ? 34 : 26;
    if (c.shape === 'o') {
      const o = ell(cx, cy + 4, 10 + m * 3, 12 + m * 6);
      MK.knock(o); MK.fill(o, { sumi: 0.9 }); KS(o, 2.4, 'mo');
      return;
    }
    if (m < 0.08 && c.shape !== 'grin') {
      const lift = c.shape === 'flat' ? 2 : 12 * c.smile;
      KL(P.spline([[cx - w, cy - 1], [cx, cy + lift], [cx + w, cy - 1]], 6), 3.2, 'smile', { taper: [0.2, 0.2], tip: 0.35 });
      return;
    }
    const open = c.shape === 'grin' ? 12 + m * 14 : 4 + m * 20;
    const top = P.spline([[cx - w, cy - 2], [cx, cy + 3 * c.smile], [cx + w, cy - 2]], 6);
    const bot = P.spline([[cx + w, cy - 2], [cx, cy + open + 8 * c.smile], [cx - w, cy - 2]], 6);
    const shape = top.concat(bot), pm = MK.path(shape);
    MK.knock(pm, MK.boxOf(shape, 2)); MK.fill(shape, { sumi: 0.92 });
    const tg = MK.path(ell(cx, cy + open * 0.78, w * 0.5, open * 0.32));
    const inMouth = cx2 => { cx2.save(); cx2.clip(pm); cx2.fill(tg); cx2.restore(); };
    MK.knock(inMouth, MK.boxOf(shape, 2));
    MK.paint('shu', 1, inMouth, MK.boxOf(shape, 2));
    KS(shape, 2.6, 'mouth');
  }

  function drawLaurel(c, part, KS, KL) {
    KL(S('M 168 138 Q 256 88 344 138', 4), 2.0, 'larc', { taper: [0.2, 0.2] });
    const leaves = [[176, 148, 6, -40], [184, 138, 7, -35], [194, 128, 7, -28], [206, 118, 8, -20], [219, 110, 8, -12], [232, 104, 8, -6], [246, 100, 8, -2]];
    leaves.forEach(([x, y, rx, a], i) => {
      for (const side of [1, -1]) {
        const lx = side > 0 ? x : 512 - x, la = (side > 0 ? a : -a) * Math.PI / 180;
        const lf = leafPts(...L(lx, y), rx * 1.45, 4.9, la);
        // olive leaves in two shades = Prussian blue overprinted on ochre (printers mixed greens on the paper)
        part(lf, i % 2 ? { odo: 0.75, bero: 0.62 } : { odo: 0.5, bero: 0.5 });
        KS(lf, 1.6, 'lf' + i + side, { wob: 0.03 });
      }
    });
    const ol = ell(...L(256, 96), 6, 6);
    MK.knock(ol); MK.fill(ol, { sumi: 1 });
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
    part(tube, { odo: 0.72 }); KS(tube, 2.2, 'arm' + side, { id });
    const hd = ell(hand[0], hand[1], 9.8, 9.2);
    part(hd, { odo: 0.72 }); KS(hd, 2.2, 'hand' + side, { id: id + 'h' });
    return hand;
  }

  function drawScroll(c, hand, part, KS) {
    const id = c.id + 'scroll';
    MK.save(); MK.translate(hand[0], hand[1]); MK.rotate(-0.12);
    const Wd = 78, Ht = 88, x0 = -Wd + 6, y0 = -Ht / 2 - 4;
    const body = P.rect(x0, y0, Wd, Ht, 3);
    part(body, { odo: 0.3 });
    MK.bokashi(body, 'odo', x0, y0, 0.0, x0 + Wd, y0 + Ht, 0.22);
    KS(body, 2.2, 'so', { id: id + 'o' });
    for (const yy of [y0, y0 + Ht]) { const roll = P.rect(x0 - 5, yy - 6, Wd + 10, 12, 6); part(roll, { odo: 0.75 }); KS(roll, 2.2, 'sr' + yy, { id: id + 'r' + yy }); }
    // «text» lines: short sumi strokes (a drawing of writing, not text to read)
    [[14, 52], [14, 40], [14, 58]].forEach(([dx, len], i) => MK.carve([[x0 + dx, y0 + 24 + i * 19], [x0 + dx + len, y0 + 24 + i * 19]], { w: 3, id: id + 't' + i, taper: [0.15, 0.3], tip: 0.3 }));
    MK.restore();
  }

  function drawSpatula(c, hand, part, KS) {
    const id = c.id + 'spat';
    MK.save(); MK.translate(hand[0], hand[1]); MK.rotate(c.spatAng);
    const handle = P.rect(-5, -96, 10, 104, 4);
    part(handle, { odo: 0.95, sumi: 0.18 }); KS(handle, 2.0, 'sh', { id: id + 'ho' });
    const head = [[-24, -96], [24, -96], [27, -142], [-27, -142], [-24, -96]];
    part(head, { ai: 0.2 });
    MK.bokashi(head, 'ai', -27, -142, 0.0, 27, -96, 0.3);
    KS(head, 2.4, 'sm', { id: id + 'mo' });
    for (const sx of [-12, 0, 12]) MK.carve([[sx, -104], [sx * 1.05, -134]], { w: 1.8, id: id + 'sl' + sx, taper: [0.2, 0.2] });
    MK.restore();
  }

  G.HERO_U = { draw, DEF, L, OY };
})(window);
