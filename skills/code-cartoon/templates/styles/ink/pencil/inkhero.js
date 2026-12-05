// inkhero.js — the channel mascot (egg-Socrates, geometry of engine/hero_egg.js) re-drawn in bold ink: notan design
// (black crisp ring made of two brush strokes with dry-brush tails, white egg, white toga with brush outline, black
// badge with a negative «H», bold brush glasses), one red accent — the laurel. HERO.draw is pencil-bound (hatch tones,
// colored pencil), so the ink style draws the same paths itself. API: HEROI.draw(pen, cfg), HEROI.body(cfg) (world outline
// of the egg: the splash morphs into it). Local origin = between the feet (SVG 256, 430), height ~340 * s.
(function (G) {
  'use strict';
  const K = G.K, P = G.PEN;
  const OX = 256, OY = 430;
  const L = (x, y) => [x - OX, y - OY];
  const S = (d, step = 4) => P.svgPts(d, step).map(p => L(p[0], p[1]));
  // paths copied from engine/hero_egg.js (it keeps them private)
  const D_OUTER = 'M 150 200 Q 130 175 145 145 Q 158 122 188 110 Q 215 100 245 105 Q 275 100 305 108 Q 332 117 350 138 Q 365 158 360 188 Q 372 215 365 240 Q 372 280 360 320 Q 345 360 320 385 Q 290 405 256 405 Q 222 405 195 388 Q 168 368 155 335 Q 142 305 148 270 Q 138 240 150 200 Z';
  const D_INNER = 'M 158 205 Q 142 182 158 156 Q 172 138 196 128 Q 220 120 246 124 Q 273 120 298 128 Q 322 138 338 156 Q 352 175 348 198 Q 358 220 352 246 Q 358 280 348 314 Q 335 350 312 374 Q 287 392 256 392 Q 224 392 200 376 Q 178 358 168 330 Q 156 302 162 272 Q 152 238 158 205 Z';
  const D_TOGA = 'M 168 296 Q 178 290 200 294 Q 220 296 240 294 Q 258 292 278 294 Q 300 297 322 295 Q 342 290 350 298 Q 354 320 350 348 Q 346 372 338 386 Q 320 398 290 394 Q 256 395 225 394 Q 195 396 178 386 Q 168 370 164 348 Q 162 322 168 296 Z';
  const D_TRIM = 'M 170 300 Q 200 296 240 298 Q 270 296 322 298 Q 342 296 350 304';
  const D_SASH = 'M 300 296 Q 270 330 236 350 Q 205 368 176 380';
  const RED = '#C8251D';
  const DEF = { x: 0, y: 0, s: 1, dir: 1, squash: 0, lean: 0, look: [0, 0], blink: 0, brow: 0, mouth: 0, shape: 'smile', smile: 1,
    armL: { sh: 2.35, el: -0.35 }, armR: { sh: 0.75, el: 0.35 }, laurel: 1, face: 1, toga: 1, arms: 1, ring: 1, id: 'ih', red: RED };

  // resample a closed polyline to n points by arc-length share (outer and inner share the topology: same start, same turn)
  function byShare(pts, n) {
    const cum = [0];
    for (let i = 1; i < pts.length; i++) cum.push(cum[i - 1] + Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]));
    const tot = cum[cum.length - 1], out = [];
    let j = 0;
    for (let i = 0; i < n; i++) {
      const s = tot * i / n;
      while (j < cum.length - 2 && cum[j + 1] < s) j++;
      const f = (s - cum[j]) / ((cum[j + 1] - cum[j]) || 1);
      out.push([pts[j][0] + (pts[j + 1][0] - pts[j][0]) * f, pts[j][1] + (pts[j + 1][1] - pts[j][1]) * f]);
    }
    return out;
  }
  let RING = null;              // midline + thickness of the crisp ring, built once (needs the DOM: svgPts)
  function ring() {
    if (RING) return RING;
    const N = 160, o = byShare(S(D_OUTER, 3), N), i = byShare(S(D_INNER, 3), N);
    const mid = o.map((p, k) => [(p[0] + i[k][0]) / 2, (p[1] + i[k][1]) / 2]);
    const th = o.map((p, k) => Math.hypot(p[0] - i[k][0], p[1] - i[k][1]));
    RING = { mid, th, N, outer: S(D_OUTER, 5), inner: S(D_INNER, 5), tmax: Math.max(...th) };
    return RING;
  }
  // local -> world for a cfg (same transform as draw)
  function toWorld(c, [x, y]) {
    let X = x * (1 + c.squash * 0.55), Y = y * (1 - c.squash);
    const cs = Math.cos(c.lean), sn = Math.sin(c.lean);
    [X, Y] = [X * cs - Y * sn, X * sn + Y * cs];
    return [c.x + X * c.s * c.dir, c.y + Y * c.s];
  }
  function body(cfg) {
    const c = Object.assign({}, DEF, cfg), R = ring();
    const outer = R.outer.map(p => toWorld(c, p)), inner = R.inner.map(p => toWorld(c, p));
    return { outer, inner, center: toWorld(c, L(256, 255)), headTop: toWorld(c, L(256, 92)) };
  }

  function draw(pen, cfg) {
    const c = Object.assign({}, DEF, cfg);
    c.armL = Object.assign({}, DEF.armL, cfg.armL); c.armR = Object.assign({}, DEF.armR, cfg.armR);
    const ctx = pen.ctx, id = c.id, R = ring();
    ctx.save();
    ctx.translate(c.x, c.y); ctx.scale(c.s * c.dir, c.s); ctx.rotate(c.lean); ctx.scale(1 + c.squash * 0.55, 1 - c.squash);
    // ground: one grey dry swipe
    pen.brush([[-118, 8], [-30, 3], [40, 5], [122, 9]], { w: 15, id: id + 'gnd', alpha: 0.38 * c.ring, dry: 0.25, dryAmt: 0.95, head: 0.1 });
    // legs and feet
    for (const side of [-1, 1]) {
      pen.brush([[side * 28, -36], [side * 31, -20], [side * 34, -8]], { w: 9, id: id + 'leg' + side, p: c.ring, dry: 0.8, head: 0, taper1: 0.2 });
      pen.brush([[side * 22, -4], [side * 38, -3], [side * 52, -6]], { w: 14, id: id + 'ft' + side, p: c.ring, dry: 0.7, head: 0.35, taper0: 0.2, taper1: 0.5, tail: 0.25 });
    }
    // the egg: white first (occludes what is behind), then the black crisp ring in two brush strokes
    if (c.ring > 0) {
      pen.paper(R.outer);
      const press = u => 0.55 + 0.45 * (R.th[Math.min(R.N - 1, Math.floor(u * (R.N - 1)))] / R.tmax);
      const segA = [], segB = [];
      for (let k = 0; k <= 92; k++) segA.push(R.mid[k % R.N]);           // left side, over the top, down the right
      for (let k = 82; k <= R.N + 8; k++) segB.push(R.mid[k % R.N]);     // right side, the bottom, up the left, overlapping
      const wA = R.tmax * 1.55;
      pen.brush(segA, { w: wA, id: id + 'ringA', p: K.inv(0, 0.6, c.ring), dry: 0.6, dryAmt: 0.85, head: 0.3, taper0: 0.04, taper1: 0.22, tail: 0.5, press, bend: 0.2 });
      pen.brush(segB, { w: wA, id: id + 'ringB', p: K.inv(0.35, 1, c.ring), dry: 0.55, dryAmt: 0.95, head: 0.25, taper0: 0.04, taper1: 0.3, tail: 0.45, press: u => press((0.51 + u * 0.55) % 1), bend: 0.2 });
      pen.paper(R.inner);
      // egg-white tone: one grey wash crescent bottom-right (light from top-left)
      ctx.save(); ctx.clip(P.toPath(R.inner));
      const cres = new Path2D(); cres.rect(-400, -500, 800, 600); cres.addPath(P.toPath(R.inner.map(([x, y]) => [x * 0.96 - 24, y * 0.98 - 18])));
      ctx.clip(cres, 'evenodd');
      pen.wash(R.inner, { alpha: 0.13 * c.ring, edge: false });
      ctx.restore();
    }
    // toga: white with a brush outline, sash, trim, two dry folds, black badge with a negative H
    if (c.toga > 0) {
      const toga = S(D_TOGA, 5);
      pen.paper(toga);
      pen.brush(toga.concat(toga.slice(1, 8)), { w: 6.5, id: id + 'toga', p: c.toga, dry: 0.7, dryAmt: 0.8, head: 0.2, tail: 0.4 });
      pen.brush(S(D_TRIM, 4), { w: 8, id: id + 'trim', p: K.inv(0.2, 0.7, c.toga), dry: 0.55, dryAmt: 0.9, head: 0.35 });
      pen.brush(S(D_SASH, 4), { w: 6, id: id + 'sash', p: K.inv(0.3, 0.8, c.toga), dry: 0.5, dryAmt: 0.85 });
      for (const [x0, x1] of [[204, 202], [318, 316]]) pen.brush([L(x0, 314), L(x0 + 5, 345), L(x1, 378)], { w: 3.2, id: id + 'fold' + x0, p: K.inv(0.5, 1, c.toga), alpha: 0.7, dry: 0.3, dryAmt: 0.9, head: 0 });
      const badge = P.rect(...L(239, 318), 34, 34, 7);
      if (c.toga > 0.6) {
        pen.solid(badge, pen.pal.line, K.inv(0.6, 0.8, c.toga));
        ctx.save(); ctx.globalAlpha = K.inv(0.7, 0.9, c.toga) * pen.alphaMul; ctx.strokeStyle = pen.paperPat; ctx.lineWidth = 4; ctx.lineCap = 'round';
        ctx.beginPath(); ctx.moveTo(...L(248, 325)); ctx.lineTo(...L(248, 345)); ctx.moveTo(...L(264, 325)); ctx.lineTo(...L(264, 345)); ctx.moveTo(...L(248, 335)); ctx.lineTo(...L(264, 335)); ctx.stroke(); ctx.restore();
      }
    }
    if (c.face > 0) drawFace(pen, c, id);
    if (c.laurel > 0) drawLaurel(pen, c, id);
    if (c.arms > 0) for (const side of ['L', 'R']) drawArm(pen, c, side, id);
    ctx.restore();
  }

  function drawFace(pen, c, id) {
    const ctx = pen.ctx, f = c.face, by = -6 * c.brow;
    pen.brush([L(195, 170 + by), L(212, 161 + by), L(230, 166 + by)], { w: 8, id: id + 'brL', p: K.inv(0.5, 0.75, f), dry: 0.7, head: 0.3 });
    pen.brush([L(282, 166 + by), L(300, 161 + by), L(317, 170 + by)], { w: 8, id: id + 'brR', p: K.inv(0.5, 0.75, f), dry: 0.7, head: 0.3 });
    // eyes: white with a faint yolk wash, solid pupils with a paper glint; closed = a brush arc
    for (const [ex, side] of [[213, 'L'], [299, 'R']]) {
      const e = L(ex, 195), bl = K.clamp(c.blink), ry = 25 * (1 - bl * 0.92);
      const yolk = P.ellipse(e[0], e[1], 25, ry);
      pen.paper(yolk);
      if (f > 0.3) pen.wash(yolk, { alpha: 0.11 * K.inv(0.3, 0.6, f), edge: false });
      if (bl < 0.75 && f > 0.55) {
        const lx = K.clamp(c.look[0], -1, 1) * 8, ly = K.clamp(c.look[1], -1, 1) * 7 * (ry / 25);
        pen.solid(P.ellipse(e[0] + lx, e[1] + ly, 10, 10 * (ry / 25)), pen.pal.line, K.inv(0.55, 0.7, f));
        ctx.save(); ctx.globalAlpha = K.inv(0.6, 0.75, f) * pen.alphaMul; ctx.fillStyle = pen.paperPat;
        ctx.beginPath(); ctx.ellipse(e[0] + lx - 3.5, e[1] + ly - 3.5 * (ry / 25), 3, 3 * (ry / 25), 0, 0, 6.283); ctx.fill(); ctx.restore();
      } else if (bl >= 0.75) pen.brush([[e[0] - 22, e[1] - 1], [e[0], e[1] + 6], [e[0] + 22, e[1] - 1]], { w: 6, id: id + 'shut' + side, dry: 0.8, head: 0.2 });
    }
    // glasses: two bold brush rings (each one stroke, overlapping its start) + bridge + temples
    for (const ex of [213, 299]) {
      const e = L(ex, 195), a0 = ex < 256 ? -2.2 : -1.0;
      pen.brush(P.ellipse(e[0], e[1], 33, 33, 0, a0, a0 + Math.PI * 2 + 0.5, 40), { w: 10, id: id + 'gl' + ex, p: K.inv(0.1, 0.45, f), dry: 0.62, dryAmt: 0.9, head: 0.35, tail: 0.45 });
    }
    pen.brush([L(244, 192), L(256, 186), L(268, 192)], { w: 8, id: id + 'bridge', p: K.inv(0.4, 0.55, f), dry: 0.8, head: 0.2 });
    pen.brush([L(181, 189), L(164, 183)], { w: 7, id: id + 'tL', p: K.inv(0.45, 0.6, f), dry: 0.6, head: 0.1 });
    pen.brush([L(331, 189), L(348, 183)], { w: 7, id: id + 'tR', p: K.inv(0.45, 0.6, f), dry: 0.6, head: 0.1 });
    // mouth
    const m = K.clamp(c.mouth), cy = 268 - OY, w = c.shape === 'grin' ? 34 : 26, mp = K.inv(0.7, 0.9, f);
    if (c.shape === 'o') { if (mp > 0) pen.solid(P.ellipse(0, cy + 5, 11 + m * 3, 13 + m * 6), pen.pal.line, mp); }
    else if (m < 0.08 && c.shape !== 'grin') pen.brush(P.spline([[-w, cy - 1], [0, cy + 12 * c.smile], [w, cy - 1]], 8), { w: 7, id: id + 'smile', p: mp, dry: 0.75, head: 0.3 });
    else { const open = 4 + m * 20, sh = P.spline([[-w, cy - 2], [0, cy + 3], [w, cy - 2]], 6).concat(P.spline([[w, cy - 2], [0, cy + open + 8], [-w, cy - 2]], 6)); if (mp > 0) pen.solid(sh, pen.pal.line, mp); }
  }

  // red laurel: each leaf is one press-and-lift brush dab, revealed leaf by leaf (c.laurel 0..1)
  function drawLaurel(pen, c, id) {
    const p = c.laurel, col = c.red;
    pen.brush(S('M 170 140 Q 256 92 342 140', 4), { w: 4.5, id: id + 'larc', p: K.inv(0, 0.35, p), color: col, dry: 0.5, dryAmt: 0.9, head: 0.2 });
    const leaves = [[176, 148, -40], [185, 137, -35], [195, 127, -28], [207, 118, -20], [220, 110, -12], [233, 104, -6], [246, 100, -2]];
    leaves.forEach(([x, y, a], i) => {
      for (const side of [1, -1]) {
        const lx = side > 0 ? x : 512 - x, la = (side > 0 ? a - 35 : 180 - a + 35) * Math.PI / 180;
        const q = L(lx, y), len = 19 + i * 0.6;
        const kk = K.inv(0.15 + i * 0.1, 0.35 + i * 0.1, p);
        if (kk <= 0) continue;
        const a0 = la, x0 = q[0] - Math.cos(a0) * len * 0.5, y0 = q[1] - Math.sin(a0) * len * 0.5;
        pen.brush([[x0, y0], [x0 + Math.cos(a0) * len * 0.55 - Math.sin(a0) * 2 * side, y0 + Math.sin(a0) * len * 0.55 + Math.cos(a0) * 2 * side], [x0 + Math.cos(a0) * len, y0 + Math.sin(a0) * len]],
          { w: 13, id: id + 'lf' + i + side, p: kk, color: col, head: 0.1, taper0: 0.45, taper1: 0.5, tail: 0.04, dry: 0.75, dryAmt: 0.6, boil: 0.6 });
      }
    });
    if (p > 0.85) pen.solid(P.ellipse(...L(256, 95), 6, 6), col, K.inv(0.85, 1, p));
  }

  function drawArm(pen, c, side, id) {
    const a = side === 'L' ? c.armL : c.armR, sh = side === 'L' ? L(172, 318) : L(340, 310);
    const l1 = 60, l2 = 54;
    const el = [sh[0] + Math.cos(a.sh) * l1, sh[1] + Math.sin(a.sh) * l1], a2 = a.sh + a.el;
    const hd = [el[0] + Math.cos(a2) * l2, el[1] + Math.sin(a2) * l2];
    pen.brush(P.spline([sh, el, hd], 6), { w: 12, id: id + 'arm' + side, p: c.arms, dry: 0.75, dryAmt: 0.7, head: 0.25, taper1: 0.1 });
    if (c.arms > 0.8) pen.solid(P.ellipse(hd[0], hd[1], 10.5, 10), pen.pal.line, K.inv(0.8, 1, c.arms));
  }

  G.HEROI = { draw, body, DEF, RED, L };
})(window);
