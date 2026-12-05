// hero_bp.js — the channel mascot (fried-egg Socrates from engine/hero_egg.js) as an ENGINEERING DRAWING:
// the same geometry (sticker 512 box, origin between the feet), but drawn with plotter lines on blueprint paper:
//   * thick contour (основная линия) for the silhouette, thin for inner lines, ГОСТ 2.303 weights;
//   * the shell ring is a SECTION (hatched 45°), the toga is another part (hatched −45°, as adjacent parts are);
//   * yolks are circles with centre marks; after the turn the yolks get a warm amber «markup» hatch;
//   * occlusion = paper fill (the cyanotype texture continues inside the drawing);
//   * ghost arms (motion study) in dashed thin lines, drawn by the scene.
// HEROBP.draw(ctx, cfg, paperFill) -> anchors in world units; HEROBP.armGeom(cfg, pose) for ghosts and callouts.
(function (G) {
  'use strict';
  const K = G.K, P = G.PEN, PL = G.PLOT;
  const OX = 256, OY = 430;
  const L = (x, y) => [x - OX, y - OY];
  const S = (d, step = 3) => P.svgPts(d, step).map(p => L(p[0], p[1]));
  const D_OUTER = 'M 150 200 Q 130 175 145 145 Q 158 122 188 110 Q 215 100 245 105 Q 275 100 305 108 Q 332 117 350 138 Q 365 158 360 188 Q 372 215 365 240 Q 372 280 360 320 Q 345 360 320 385 Q 290 405 256 405 Q 222 405 195 388 Q 168 368 155 335 Q 142 305 148 270 Q 138 240 150 200 Z';
  const D_INNER = 'M 158 205 Q 142 182 158 156 Q 172 138 196 128 Q 220 120 246 124 Q 273 120 298 128 Q 322 138 338 156 Q 352 175 348 198 Q 358 220 352 246 Q 358 280 348 314 Q 335 350 312 374 Q 287 392 256 392 Q 224 392 200 376 Q 178 358 168 330 Q 156 302 162 272 Q 152 238 158 205 Z';
  const D_TOGA = 'M 168 296 Q 178 290 200 294 Q 220 296 240 294 Q 258 292 278 294 Q 300 297 322 295 Q 342 290 350 298 Q 354 320 350 348 Q 346 372 338 386 Q 320 398 290 394 Q 256 395 225 394 Q 195 396 178 386 Q 168 370 164 348 Q 162 322 168 296 Z';
  const D_TRIM = 'M 170 300 Q 200 296 240 298 Q 270 296 322 298 Q 342 296 350 304';
  const D_SASH = 'M 300 296 Q 270 330 236 350 Q 205 368 176 380';
  const D_LARC = 'M 168 138 Q 256 88 344 138';
  const LEAVES = [[176, 148, 6, -40], [184, 138, 7, -35], [194, 128, 7, -28], [206, 118, 8, -20], [219, 110, 8, -12], [232, 104, 8, -6], [246, 100, 8, -2]];
  const EYES = [[213, 195], [299, 195]];
  const YOLK_R = 26, GLASS_R = 32;

  let GEO = null;
  function leafPts(qx, qy, len, wd, a) {
    const ca = Math.cos(a), sa = Math.sin(a), out = [];
    const pt = (u, side) => { const x = u * len, y = side * wd * Math.sqrt(Math.max(0, 1 - u * u)) * (1 - 0.25 * u); return [qx + x * ca - y * sa, qy + x * sa + y * ca]; };
    for (let k = 0; k <= 16; k++) out.push(pt(k / 8 - 1, -1));
    for (let k = 15; k >= 0; k--) out.push(pt(k / 8 - 1, 1));
    return out;
  }
  function geo() {
    if (GEO) return GEO;
    const outer = S(D_OUTER, 3), inner = S(D_INNER, 3), toga = S(D_TOGA, 3);
    const ring = new Path2D(); ring.addPath(P.toPath(outer)); ring.addPath(P.toPath(inner));
    const leaves = [];
    LEAVES.forEach(([x, y, rx, a], i) => { for (const side of [1, -1]) { const lx = side > 0 ? x : 512 - x, la = (side > 0 ? a : -a) * Math.PI / 180; leaves.push({ i, side, pts: leafPts(...L(lx, y), rx * 1.4, 4.6, la) }); } });
    const bb = P.bbox(outer);
    GEO = { outer, inner, toga, ring, pOuter: P.toPath(outer), pInner: P.toPath(inner), pToga: P.toPath(toga),
      trim: S(D_TRIM, 3), sash: S(D_SASH, 3), larc: S(D_LARC, 3), leaves, bb,
      bumps: [[148, 220, 4], [365, 200, 5], [144, 280, 5], [362, 290, 4]].map(([x, y, r]) => P.ellipse(...L(x, y), r, r)),
      key: Array.from({ length: 8 }, (_, k) => { const x0 = 180 + k * 20; return [L(x0, 384), L(x0 + 6, 384), L(x0 + 6, 378), L(x0 + 3, 378), L(x0 + 3, 382), L(x0 + 7, 382)]; }),
      folds: [[200, 200], [282, 284], [322, 320]].map(([x0, x1]) => [L(x0, 312), L(x0 + 5, 345), L(x1, 380)]) };
    return GEO;
  }

  // arm chain (local units): shoulder -> elbow -> hand, as hero_egg.js
  function armPts(side, a) {
    const shoulder = side === 'L' ? L(170, 318) : L(340, 310), l1 = 46, l2 = 42;
    const elbow = [shoulder[0] + Math.cos(a.sh) * l1, shoulder[1] + Math.sin(a.sh) * l1], ang2 = a.sh + a.el;
    return { shoulder, elbow, ang2, hand: [elbow[0] + Math.cos(ang2) * l2, elbow[1] + Math.sin(ang2) * l2] };
  }
  function offsetPoly(C, hw) {
    const Lf = [], Rt = [];
    for (let i = 0; i < C.length; i++) {
      const a = C[Math.max(0, i - 1)], b = C[Math.min(C.length - 1, i + 1)];
      let tx = b[0] - a[0], ty = b[1] - a[1]; const tl = Math.hypot(tx, ty) || 1; tx /= tl; ty /= tl;
      const w = typeof hw === 'function' ? hw(i / (C.length - 1)) : hw;
      Lf.push([C[i][0] - ty * w, C[i][1] + tx * w]); Rt.push([C[i][0] + ty * w, C[i][1] - tx * w]);
    }
    return Lf.concat(Rt.reverse(), [Lf[0]]);
  }
  const rotAbout = (p, c, a) => { const s = Math.sin(a), co = Math.cos(a), x = p[0] - c[0], y = p[1] - c[1]; return [c[0] + x * co - y * s, c[1] + x * s + y * co]; };
  // outlines of one arm with its prop, in local units: {tube, hand, prop: [polylines], propTip}
  function armShapes(side, pose) {
    const a = armPts(side, pose), C = P.spline([a.shoulder, a.elbow, a.hand], 6);
    const out = { a, tube: offsetPoly(C, u => 6.2 - u * 1.2), hand: P.ellipse(a.hand[0], a.hand[1], 9.5, 9), prop: [], propFill: [] };
    const h = a.hand;
    if (side === 'R') {                                    // spatula, rotated by spatAng about the hand
      const ang = pose.spat == null ? 0.1 : pose.spat, R = q => rotAbout([h[0] + q[0], h[1] + q[1]], h, ang);
      const handle = P.rect(-5, -96, 10, 104, 4).map(R), head = [[-24, -96], [24, -96], [27, -142], [-27, -142], [-24, -96]].map(R);
      out.prop = [handle, head]; out.propFill = [handle, head];
      out.slots = [-12, 0, 12].map(sx => [[sx, -104], [sx * 1.05, -134]].map(R));
      out.propTip = R([0, -142]);
    } else {                                               // scroll held by its right edge
      const ang = -0.12, W = 78, H = 88, x0 = -W + 6, y0 = -H / 2 - 4, R = q => rotAbout([h[0] + q[0], h[1] + q[1]], h, ang);
      const body = P.rect(x0, y0, W, H, 3).map(R), r1 = P.rect(x0 - 5, y0 - 6, W + 10, 12, 6).map(R), r2 = P.rect(x0 - 5, y0 + H - 6, W + 10, 12, 6).map(R);
      out.prop = [body, r1, r2]; out.propFill = [body, r1, r2];
      out.scrollText = { x: x0 + 8, y: y0 + 26, ang, h };
    }
    return out;
  }

  // ---------- drawing helpers (local units; widths given in world px and divided by the scale) ----------
  function line(ctx, Pts, base, w, s, a = 1, over) { PL.strokeLine(ctx, Pts, PL.sty(base, Object.assign({ w: w / s, halo: (PL.STY[base].halo || 0) / s }, over || {})), a); }
  function hatch(ctx, region, bb, angle, gap, w, color, alpha, s, rule) {
    ctx.save(); rule ? ctx.clip(region, rule) : ctx.clip(region);
    const cx = bb.x + bb.w / 2, cy = bb.y + bb.h / 2, R = Math.hypot(bb.w, bb.h) / 2 + 4, dx = Math.cos(angle), dy = Math.sin(angle), nx = -dy, ny = dx;
    const p = new Path2D();
    for (let o = -R; o <= R; o += gap) { p.moveTo(cx + nx * o - dx * R, cy + ny * o - dy * R); p.lineTo(cx + nx * o + dx * R, cy + ny * o + dy * R); }
    ctx.lineCap = 'round'; ctx.strokeStyle = color; ctx.globalAlpha = alpha; ctx.lineWidth = w / s; ctx.stroke(p);
    ctx.restore(); ctx.globalAlpha = 1;
  }
  // a centre mark: dash-dot cross through (x, y), arms r (local units)
  function centreMark(ctx, x, y, r, s, a = 1) {
    const st = { dash: [14 / s, 3 / s, 2 / s, 3 / s] };
    line(ctx, [[x - r, y], [x + r, y]], 'axis', 1.3, s, a, st);
    line(ctx, [[x, y - r], [x, y + r]], 'axis', 1.3, s, a, st);
  }

  const DEF = { x: 0, y: 0, s: 1, eyes: 1, warm: 0, look: [0, 0], armL: { sh: 2.72, el: -0.32 }, armR: { sh: -0.25, el: -0.3, spat: 0.1 }, smile: 1, glow: 0 };

  // cfg: x, y, s, eyes 0..1 (0 = closed lids, 1 = open), warm 0..1 (amber markup on the yolks), look [-1..1, -1..1],
  // armL / armR {sh, el, spat}, alpha. paperFill(path) covers what is behind with the paper texture.
  function draw(ctx, cfg0, paperFill) {
    const c = Object.assign({}, DEF, cfg0), g = geo(), s = c.s, A = c.alpha == null ? 1 : c.alpha;
    ctx.save(); ctx.translate(c.x, c.y); ctx.scale(s, s);
    const fillPaper = pts => paperFill(pts instanceof Path2D ? pts : P.toPath(pts));

    // ground: a thick line + short 45° hatch below (the support symbol)
    line(ctx, [[-118, 4], [118, 4]], 'ink', 3.6, s, A);
    for (let x = -112; x <= 104; x += 12) line(ctx, [[x, 6], [x - 10, 18]], 'thin', 1.3, s, A * 0.8);

    // legs and feet
    for (const side of [-1, 1]) {
      const top = [side * 30, -34], foot = [side * 36, -6];
      const leg = offsetPoly([top, [side * 33, -20], foot], 6.5);
      fillPaper(leg); line(ctx, leg, 'ink', 2.4, s, A);
      const f = P.ellipse(foot[0] + side * 6, foot[1] + 2, 17, 8);
      fillPaper(f); line(ctx, f, 'ink', 2.6, s, A);
    }

    // body: shell ring as a section (hatched 45°), egg white plain
    fillPaper(g.pOuter);
    hatch(ctx, g.ring, g.bb, -Math.PI / 4, 9 / s, 1.25, '#DDF0FF', 0.62 * A, s, 'evenodd');
    line(ctx, g.outer, 'ink', 4.6, s, A);
    line(ctx, g.inner, 'thin', 1.8, s, A);
    for (const b of g.bumps) line(ctx, b, 'thin', 1.5, s, A);

    // toga: another part -> hatched the other way; contour, sash, trim, greek key, folds
    fillPaper(g.pToga);
    hatch(ctx, g.pToga, P.bbox(g.toga), Math.PI / 4, 12 / s, 1.1, '#DDF0FF', 0.42 * A, s);
    line(ctx, g.toga, 'ink', 3.3, s, A);
    line(ctx, g.sash, 'thin', 2, s, A);
    line(ctx, g.trim, 'thin', 2.2, s, A);
    for (const k of g.key) line(ctx, k, 'thin', 1.3, s, A * 0.9, { cap: 'butt' });
    for (const f of g.folds) line(ctx, f, 'thin', 1.2, s, A * 0.55);

    // badge with «H»
    const badge = P.rect(...L(239, 318), 34, 34, 8);
    fillPaper(badge); line(ctx, badge, 'ink', 2.4, s, A);
    for (const st of G.GOST.layout('H', ...L(246.5, 344), 19, { slant: 0 }).strokes) line(ctx, st, 'ink', 2.4, s, A);

    // face: brows, mouth (open grin: the inside is paper = dark)
    line(ctx, [L(197, 170), L(213, 161), L(229, 167)], 'ink', 3.2, s, A);
    line(ctx, [L(283, 167), L(299, 161), L(315, 170)], 'ink', 3.2, s, A);
    {
      const cx = 0, cy = 268 - OY, w = 28, open = 10 + 8 * c.smile;
      const top = P.spline([[cx - w, cy - 2], [cx, cy + 3], [cx + w, cy - 2]], 8), bot = P.spline([[cx + w, cy - 2], [cx, cy + open + 6], [cx - w, cy - 2]], 8);
      const m = top.concat(bot.slice(1));
      fillPaper(m); line(ctx, m, 'ink', 2.6, s, A);
      line(ctx, P.spline([[cx - w * 0.45, cy + open * 0.72], [cx, cy + open * 0.45], [cx + w * 0.45, cy + open * 0.72]], 6), 'thin', 1.4, s, A * 0.8);
    }

    // eyes = yolks with centre marks; warm amber markup hatch after the turn; pupils = paper (dark), white glint
    for (const [ex, ey] of EYES) {
      const e = L(ex, ey), yolk = P.ellipse(e[0], e[1], YOLK_R, YOLK_R);
      fillPaper(yolk);
      if (c.eyes > 0.5) {
        if (c.warm > 0) hatch(ctx, P.toPath(yolk), { x: e[0] - 26, y: e[1] - 26, w: 52, h: 52 }, -1.05, 3.1 / s, 2.0, G.BPP.COL.amber, 0.95 * c.warm * A, s);
        line(ctx, yolk, 'ink', 2.6, s, A);
        const lx = K.clamp(c.look[0], -1, 1) * 9, ly = K.clamp(c.look[1], -1, 1) * 8, pu = P.ellipse(e[0] + lx, e[1] + ly, 9.5, 9.5);
        fillPaper(pu); line(ctx, pu, 'thin', 1.6, s, A);
        ctx.globalAlpha = A; ctx.fillStyle = '#F3F9FF'; ctx.beginPath(); ctx.arc(e[0] + lx - 3.2, e[1] + ly - 3.4, 2.8, 0, Math.PI * 2); ctx.fill(); ctx.globalAlpha = 1;
      } else {
        line(ctx, yolk, 'ink', 2.6, s, A);
        line(ctx, P.spline([[e[0] - 18, e[1] + 1], [e[0], e[1] + 8], [e[0] + 18, e[1] + 1]], 6), 'ink', 2.6, s, A);   // closed lid
      }
      centreMark(ctx, e[0], e[1], YOLK_R + 9, s, A * 0.9);
    }
    // glasses
    for (const [ex, ey] of EYES) line(ctx, P.ellipse(...L(ex, ey), GLASS_R, GLASS_R), 'ink', 4.4, s, A);
    line(ctx, [L(245, 191), L(256, 187), L(267, 191)], 'ink', 4, s, A);
    line(ctx, [L(181, 188), L(166, 183)], 'ink', 3, s, A);
    line(ctx, [L(331, 188), L(346, 183)], 'ink', 3, s, A);
    for (const ax of [156, 356]) { const bud = P.ellipse(...L(ax, 200), 9, 11), stem = P.rect(...L(ax - 3, 206), 6, 15, 3); fillPaper(bud); fillPaper(stem); line(ctx, bud, 'thin', 1.7, s, A); line(ctx, stem, 'thin', 1.5, s, A); }

    // laurel: arc + leaves + the olive
    line(ctx, g.larc, 'thin', 1.8, s, A);
    for (const lf of g.leaves) { fillPaper(lf.pts); line(ctx, lf.pts, 'thin', 1.6, s, A); line(ctx, [lf.pts[0], lf.pts[16]], 'thin', 1, s, A * 0.7); }
    { const o = P.ellipse(...L(256, 96), 5.5, 5.5); fillPaper(o); line(ctx, o, 'thin', 1.8, s, A); }

    // arms (left with the scroll, right with the spatula); ghosts are drawn by the scene before the real arm
    if (c.ghosts) for (const gp of c.ghosts) drawArm(ctx, 'R', gp.pose, s, gp.alpha * A, true, fillPaper);
    drawArm(ctx, 'L', c.armL, s, A, false, fillPaper);
    drawArm(ctx, 'R', c.armR, s, A, false, fillPaper);
    ctx.restore();
    return anchors(c);
  }

  function drawArm(ctx, side, pose, s, A, ghost, fillPaper) {
    const sh = armShapes(side, pose), base = ghost ? 'hidden' : 'ink', thin = ghost ? 'hidden' : 'thin';
    const gst = ghost ? { dash: [9 / s, 6 / s] } : null;
    if (!ghost) for (const f of sh.propFill) fillPaper(f);
    sh.prop.forEach((p, i) => line(ctx, p, base, ghost ? 1.5 : (i === 0 ? 2.2 : 2.4), s, A, gst));
    if (sh.slots) for (const sl of sh.slots) line(ctx, sl, thin, ghost ? 1.2 : 1.6, s, A, gst);
    if (sh.scrollText && !ghost) {
      const t = sh.scrollText, lines = ['# prompt', '$ AI', '> hello'];
      ctx.save(); ctx.translate(t.h[0], t.h[1]); ctx.rotate(t.ang); ctx.translate(-t.h[0], -t.h[1]);
      lines.forEach((ln, i) => { for (const st of G.GOST.layout(ln, t.h[0] + t.x, t.h[1] + t.y + i * 20, 11).strokes) line(ctx, st, 'thin', 1.2, s, A); });
      ctx.restore();
    }
    if (!ghost) { fillPaper(sh.tube); fillPaper(sh.hand); }
    line(ctx, sh.tube, base, ghost ? 1.4 : 2.5, s, A, gst);
    line(ctx, sh.hand, base, ghost ? 1.4 : 2.3, s, A, gst);
  }

  // world anchors for callouts and the motion study
  function toWorld(c, p) { return [c.x + p[0] * c.s, c.y + p[1] * c.s]; }
  function anchors(c0) {
    const c = Object.assign({}, DEF, c0), aR = armShapes('R', c.armR);
    return {
      eyeL: toWorld(c, L(...EYES[0])), eyeR: toWorld(c, L(...EYES[1])), yolkR: YOLK_R * c.s, glassR: GLASS_R * c.s,
      leaf: toWorld(c, geo().leaves[2].pts[8]), shoulderR: toWorld(c, aR.a.shoulder), handR: toWorld(c, aR.a.hand),
      spatTip: toWorld(c, aR.propTip), top: toWorld(c, L(256, 92)), bbox: geo().bb, s: c.s,
    };
  }
  // the spatula tip in world units for an arm pose (motion study path)
  const tipAt = (c, pose) => toWorld(c, armShapes('R', pose).propTip);

  G.HEROBP = { draw, anchors, tipAt, armShapes, geo, L, EYES, YOLK_R, GLASS_R, DEF };
})(window);
