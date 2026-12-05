// hero_wc.js — the channel mascot (fried-egg Socrates) painted in WATERCOLOR: a copy of engine/hero_egg.js with the
// same geometry, parts and draw order, but
//   * the pencil lines are a light graphite UNDERDRAWING (no coloured lines; pen.alphaMul sets how light);
//   * every coloured part is a WASH registered for the watercolor engine (engine/wc.js) instead of a colour hatch:
//     points are converted from the hero's local canvas transform to SHEET coordinates (device + camera);
//   * pen.paper() (occlusion) erases the lines behind in the line canvas AND registers an occluder: every wash gets the
//     occluders drawn after it as holes (painter's order: the toga is not glazed over the crust ring, arms not over the
//     toga), and the union of occluders is the hero CEL that background washes are cleared under;
//   * whites are RESERVED (holes in the wash, paper shows): yolk highlights, the H on the badge, pupil sparks.
// API: const out = HERO.draw(pen, cfg) -> { washes: [wash specs for WC.wash], occ: [sheet polygons for WC.cel] }
// cfg.wc = { cam: [x, y], washes: bool, lineAlpha, reveal: {cx, cy, R, J, fw, front} | null,
//            dryAt: (sx, sy) => ({ dry, soft }), boil: int | null, key: string | null }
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

  // pigment mixes of the parts (keys of WC.PIG); density is given per part below
  const MIX = {
    crust: [['gamboge', 0.8], ['sienna', 0.55]], shadeCool: [['ultra', 0.85], ['rose', 0.18]], toga: [['gamboge', 0.3], ['sienna', 0.18]],
    togaShade: [['ultra', 0.65], ['sienna', 0.25]], gold: [['gamboge', 1.0], ['sienna', 0.32]], badge: [['ultra', 1.0]],
    blush: [['rose', 1.0]], yolk: [['gamboge', 1.0], ['sienna', 0.1]], yolkEdge: [['gamboge', 0.6], ['sienna', 0.6]],
    dark: [['ultra', 1.0], ['sienna', 0.95]], leaf: [['sap', 1.0]], leafGold: [['sap', 0.55], ['gamboge', 0.75]],
    wood: [['sienna', 1.0], ['ultra', 0.1]], metal: [['ultra', 0.55], ['sienna', 0.35]], parch: [['gamboge', 0.4], ['sienna', 0.28]],
    roll: [['gamboge', 0.55], ['sienna', 0.45]], mouth: [['sienna', 0.85], ['rose', 0.6], ['ultra', 0.35]], tongue: [['rose', 1.0]],
    shadow: [['ultra', 0.75], ['sienna', 0.3]], airpod: [['ultra', 0.6], ['sienna', 0.2]], white: [['gamboge', 0.25], ['sienna', 0.1]],
    cyan: [['ultra', 0.7], ['sap', 0.3]],
  };

  function offsetPoly(C, hw) {
    const Lft = [], Rgt = [];
    for (let i = 0; i < C.length; i++) {
      const a = C[Math.max(0, i - 1)], b = C[Math.min(C.length - 1, i + 1)];
      let tx = b[0] - a[0], ty = b[1] - a[1]; const tl = Math.hypot(tx, ty) || 1; tx /= tl; ty /= tl;
      const w = typeof hw === 'function' ? hw(i / (C.length - 1)) : hw;
      Lft.push([C[i][0] - ty * w, C[i][1] + tx * w]); Rgt.push([C[i][0] + ty * w, C[i][1] - tx * w]);
    }
    return Lft.concat(Rgt.reverse());
  }

  const DEF = {
    x: 0, y: 0, s: 1, dir: 1, squash: 0, lean: 0, look: [0, 0], blink: 0, brow: 0, mouth: 0, shape: 'smile', smile: 1,
    armL: { sh: -2.35, el: 0.35 }, armR: { sh: -0.25, el: -0.3 }, scroll: true, spatula: true, spatAng: 0.1,
    laurel: true, airpods: true, legs: [0, 0], reveal: 1, id: 'hero', scrollText: ['# prompt', '$ AI', '> hello'], sweat: 0,
  };

  function draw(pen, cfg0) {
    const c = Object.assign({}, DEF, cfg0);
    c.armL = Object.assign({}, DEF.armL, cfg0.armL); c.armR = Object.assign({}, DEF.armR, cfg0.armR);
    const ctx = pen.ctx, id = c.id, g = pen.pal.line;
    const wc = Object.assign({ cam: [0, 0], washes: false, lineAlpha: 0.6, reveal: null, dryAt: null, boil: null, key: null }, c.wc || {});
    const rv = (a, b) => K.inv(a, b, c.reveal);
    const parts = [];                  // {t: 'w'|'o', pts (sheet), ...}
    const toSheet = pts => {
      const m = ctx.getTransform(), cx = wc.cam[0], cy = wc.cam[1];
      return pts.map(([x, y]) => [m.a * x + m.c * y + m.e + cx, m.b * x + m.d * y + m.f + cy]);
    };
    // occlusion: erase lines behind (line canvas) + register the silhouette
    const paper = Pts => {
      const path = Pts instanceof Path2D ? Pts : P.toPath(Pts);
      ctx.save(); ctx.globalCompositeOperation = 'destination-out'; ctx.globalAlpha = 1; ctx.fillStyle = '#000'; ctx.fill(path); ctx.restore();
      if (!(Pts instanceof Path2D)) parts.push({ t: 'o', pts: toSheet(Pts) });
      return path;
    };
    // a wash of a part (local points); o: holes (local), soft, rim, wobble, clip (local polygon for clipAfter), dk
    const wash = (key, Pts, mix, d, o = {}) => {
      if (!wc.washes) return;
      parts.push({ t: 'w', key, pts: toSheet(Pts), holes: (o.holes || []).map(toSheet), clip: o.clip ? toSheet(o.clip) : null, mix, d, o });
    };
    // a brush line: a thin tube of paint along a centreline (local)
    const brush = (key, C, hw, mix, d, o = {}) => wash(key, offsetPoly(C, hw), mix, d, Object.assign({ wobble: 1.2, rim: 0.5, small: true }, o));
    const la = wc.lineAlpha, amSave = pen.alphaMul;
    pen.alphaMul = amSave * la;

    ctx.save();
    ctx.translate(c.x, c.y);
    ctx.scale(c.s * c.dir, c.s);
    ctx.rotate(c.lean);
    ctx.scale(1 + c.squash * 0.55, 1 - c.squash);

    // ground shadow (a soft cool wash; no line)
    const sh = P.ellipse(0, 4, 96, 14);
    wash('shadow', sh, MIX.shadow, 0.2, { soft: 0.75, rim: 0.4, wobble: 3, noReveal: false });

    // legs + feet
    if (rv(0.55, 0.7) > 0) {
      for (const side of [-1, 1]) {
        const lift = side < 0 ? c.legs[0] : c.legs[1];
        const top = [side * 30, -34], foot = [side * 36, -6 - lift];
        const leg = offsetPoly([top, [side * 33, -20 - lift * 0.5], foot], 6.5);
        paper(leg); wash('leg' + side, leg, MIX.white, 0.12, { rim: 0.6 });
        pen.shape(leg, { w: 2.2, id: id + 'leg' + side, p: rv(0.55, 0.7), gaps: 0 });
        const f = P.ellipse(foot[0] + side * 6, foot[1] + 2, 17, 8);
        paper(f); wash('foot' + side, f, MIX.crust, 0.62);
        pen.shape(f, { w: 2.4, id: id + 'foot' + side, p: rv(0.55, 0.7), gaps: 0 });
      }
    }

    // body: crust ring (outer minus inner, via the inner occluder), egg white = paper, cool shadow crescent
    const outer = S(D_OUTER, 5), inner = S(D_INNER, 5);
    paper(outer);
    wash('crust', outer, MIX.crust, 0.62, { rim: 1.0, turb: 0.28 });
    paper(inner);
    const moved = inner.map(([x, y]) => [x * 0.97 - 26, y * 0.98 - 16]);
    wash('shade', inner, MIX.shadeCool, 0.17, { holes: [moved], soft: 0.65, rim: 0.35, wobble: 4 });
    pen.shape(outer, { w: 3.0, id: id + 'outer', p: rv(0, 0.3), gaps: 1 });
    pen.shape(inner, { w: 1.5, alpha: 0.55, id: id + 'inner', p: rv(0.12, 0.35), gaps: 2, passes: 1 });
    for (const [bx, by, br] of [[148, 220, 4], [365, 200, 5], [144, 280, 5], [362, 290, 4]]) {
      const b = P.ellipse(...L(bx, by), br, br);
      pen.shape(b, { w: 1.5, id: id + 'bump' + bx, p: rv(0.25, 0.35), gaps: 0, passes: 1 });
    }

    // toga: pale cream, cool shade on the right, gold trim as a brush line
    const toga = S(D_TOGA, 5);
    paper(toga);
    wash('toga', toga, MIX.toga, 0.17, { rim: 0.8 });
    const togaShade = P.ellipse(...L(330, 368), 40, 36);
    wash('togash', togaShade, MIX.shadeCool, 0.1, { soft: 0.9, rim: 0.12, clip: toga });
    pen.shape(toga, { w: 2.6, id: id + 'toga', p: rv(0.32, 0.5), gaps: 1 });
    pen.line(S(D_SASH, 4), { w: 2.0, id: id + 'sash', p: rv(0.4, 0.52), alpha: 0.75 });
    brush('trim', S(D_TRIM, 4), 2.6, MIX.gold, 0.85);
    pen.line(S(D_TRIM, 4), { w: 1.6, id: id + 'trim', p: rv(0.42, 0.55), alpha: 0.55 });
    // the greek key of the pencil hero reads as a row of «9» at this size in paint: a wavy gold hem line instead
    const hem = []; for (let k = 0; k <= 24; k++) { const x = 182 + k * 6.6; hem.push(L(x, 381 + 2.2 * Math.sin(k * 1.3))); }
    brush('hem', hem, 1.7, MIX.gold, 0.7);
    for (const [x0, x1] of [[200, 200], [282, 284], [322, 320]]) pen.line([L(x0, 312), L(x0 + 5, 345), L(x1, 380)], { w: 1.2, alpha: 0.35, id: id + 'fold' + x0, p: rv(0.52, 0.6), passes: 1 });

    // H badge: ultramarine with the H reserved (paper white)
    const badge = P.rect(...L(239, 318), 34, 34, 8);
    paper(badge);
    const H1 = offsetPoly([L(247, 325), L(247, 346)], 2.6), H2 = offsetPoly([L(265, 325), L(265, 346)], 2.6), H3 = offsetPoly([L(246, 336), L(266, 336)], 2.4);
    wash('badge', badge, MIX.badge, 0.95, { holes: [H1, H2, H3], rim: 0.8, wobble: 1.2, small: true });
    pen.shape(badge, { w: 2.0, id: id + 'badge', p: rv(0.52, 0.6), gaps: 0 });

    // face: blush (wet-in-wet), brows (pencil), mouth
    for (const bx of [180, 332]) { const b = P.ellipse(...L(bx, 250), 17, 9); wash('blush' + bx, b, MIX.blush, 0.32, { soft: 1, rim: 0.1, wobble: 3 }); }
    const by = -6 * c.brow;
    pen.line([L(197, 168 + by + 2), L(213, 161 + by - (c.brow > 0.5 ? 3 : 0)), L(229, 167 + by)], { w: 3.4, alpha: 1.3, id: id + 'browL', p: rv(0.68, 0.74), gaps: 0 });
    pen.line([L(283, 167 + by), L(299, 161 + by - (c.brow > 0.5 ? 3 : 0)), L(315, 168 + by + 2)], { w: 3.4, alpha: 1.3, id: id + 'browR', p: rv(0.68, 0.74), gaps: 0 });
    drawMouth(pen, c, rv(0.74, 0.8), wash, brush, paper);

    // eyes = yolks with a reserved highlight; pupils = dark wash with a reserved spark
    for (const [ex, side] of [[213, 'L'], [299, 'R']]) {
      const e = L(ex, 195);
      const bl = K.clamp(c.blink);
      const ry = 26 * (1 - bl * 0.92);
      const yolk = P.ellipse(e[0], e[1], 26, ry);
      paper(yolk);
      const hi = P.ellipse(e[0] - 9, e[1] - 10 * (ry / 26), 8, 5.5 * (ry / 26), -0.4);
      wash('yolk' + side, yolk, MIX.yolk, 0.88, { holes: ry > 8 ? [hi] : [], rim: 1.1, wobble: 1.6, small: true });
      pen.shape(yolk, { w: 2.2, id: id + 'yolk' + side, p: rv(0.6, 0.68), gaps: 0 });
      if (bl < 0.75) {
        const lx = K.clamp(c.look[0], -1, 1) * 9, ly = K.clamp(c.look[1], -1, 1) * 8 * (ry / 26);
        const pu = P.ellipse(e[0] + lx, e[1] + ly, 9, 9 * (ry / 26));
        const sp = P.ellipse(e[0] + lx - 3, e[1] + ly - 3 * (ry / 26), 3, 3 * (ry / 26));
        wash('pupil' + side, pu, MIX.dark, 1.5, { holes: [sp], rim: 0.4, wobble: 0.8, small: true, edgeW: 0.8 });
        pen.shape(pu, { w: 1.3, id: id + 'pu' + side, gaps: 0, passes: 1, alpha: rv(0.7, 0.74) });
      } else {
        const shut = [[e[0] - 22, e[1]], [e[0], e[1] + 5], [e[0] + 22, e[1]]];
        brush('shut' + side, P.spline(shut, 6), 1.6, MIX.dark, 1.2);
        pen.line(shut, { w: 2.4, id: id + 'shut' + side, gaps: 0 });
      }
    }
    // glasses: dark brush rings (painted) over a pencil circle; reserved glints stay as white lines on top of nothing
    for (const ex of [213, 299]) {
      const ring = P.ellipse(...L(ex, 195), 35, 35), hole = P.ellipse(...L(ex, 195), 29.5, 29.5);
      wash('gl' + ex, ring, MIX.dark, 1.15, { holes: [hole], rim: 0.5, wobble: 1.0, small: true, edgeW: 0.9 });
      pen.shape(P.ellipse(...L(ex, 195), 32, 32), { w: 2.0, id: id + 'gl' + ex, p: rv(0.76, 0.84), gaps: 0 });
    }
    brush('bridge', [L(245, 191), L(256, 187), L(267, 191)], 2.8, MIX.dark, 1.1);
    brush('tL', [L(181, 188), L(166, 183)], 2.2, MIX.dark, 1.0);
    brush('tR', [L(331, 188), L(346, 183)], 2.2, MIX.dark, 1.0);
    // airpods
    if (c.airpods) for (const ax of [156, 356]) {
      const bud = P.ellipse(...L(ax, 200), 9, 11), stem = P.rect(...L(ax - 3, 206), 6, 15, 3);
      paper(bud); paper(stem);
      wash('ap' + ax, bud, MIX.airpod, 0.14, { rim: 0.9, small: true, wobble: 1 });
      pen.shape(bud, { w: 1.7, id: id + 'ap' + ax, p: rv(0.84, 0.88), gaps: 0, passes: 1 });
      pen.shape(stem, { w: 1.5, id: id + 'aps' + ax, p: rv(0.84, 0.88), gaps: 0, passes: 1 });
    }
    if (c.laurel) drawLaurel(pen, c, rv(0.86, 0.95), wash, paper);

    // arms + props (props behind the hand)
    drawArm(pen, c, 'R', rv(0.88, 0.96), wash, paper, brush);
    drawArm(pen, c, 'L', rv(0.88, 0.96), wash, paper, brush);
    ctx.restore();
    pen.alphaMul = amSave;

    // ---- build wash specs: painter's order holes + engine parameters ----
    const occ = parts.filter(p => p.t === 'o').map(p => p.pts);
    const washes = [];
    if (wc.washes) {
      const bbOf = pts => { let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9; for (const [x, y] of pts) { if (x < x0) x0 = x; if (y < y0) y0 = y; if (x > x1) x1 = x; if (y > y1) y1 = y; } return [x0, y0, x1, y1]; };
      const over = (a, b) => !(a[2] < b[0] || b[2] < a[0] || a[3] < b[1] || b[3] < a[1]);
      parts.forEach((p, i) => {
        if (p.t !== 'w') return;
        const bb = bbOf(p.pts), holes = p.holes.slice();
        for (let j = i + 1; j < parts.length; j++) if (parts[j].t === 'o' && over(bb, bbOf(parts[j].pts))) holes.push(parts[j].pts);
        const cx = (bb[0] + bb[2]) / 2, cy = (bb[1] + bb[3]) / 2;
        const st = wc.dryAt ? wc.dryAt(cx, cy) : { dry: 1, soft: 0 };
        const o = p.o, small = !!o.small;
        const r = K.rngOf(id, p.key, 'bleed');
        const off = small ? [0, 0] : [(r() - 0.5) * 3.2, (r() - 0.5) * 3.2];
        washes.push({
          id: id + '/' + p.key, pig: p.mix, d: p.d, polys: [p.pts], holes, clipAfter: p.clip ? [p.clip] : null, clipKey: null,
          offset: off, grow: small ? 0 : 0.8, wobble: (o.wobble == null ? 2.2 : o.wobble) * (small ? 0.8 : 1), wobScale: small ? 10 : 16,
          soft: Math.max(o.soft || 0, st.soft) * (small ? 0.4 : 1), edgeW: o.edgeW, dry: st.dry,
          rim: o.rim == null ? 1.0 : o.rim, rimW: small ? 1.6 : 2.2, turb: o.turb == null ? 0.2 : o.turb, turbScale: 80,
          reveal: wc.reveal && !o.noReveal ? Object.assign({ type: 'radial', key: id + '/' + p.key + '/rv' }, wc.reveal) : null,
          boil: wc.boil, key: wc.key ? wc.key + '|' + p.key : null, layer: 'cel', sigma: small ? 1.2 + 2.5 * st.soft : undefined,
        });
      });
    }
    return { washes, occ };
  }

  function drawMouth(pen, c, p, wash, brush, paper) {
    const id = c.id, m = K.clamp(c.mouth);
    const cx = 0, cy = 268 - OY, w = c.shape === 'grin' ? 34 : 26;
    if (c.shape === 'o') {
      const o = P.ellipse(cx, cy + 4, 9 + m * 3, 10 + m * 6);
      wash('mo', o, MIX.mouth, 1.2, { rim: 0.5, small: true, wobble: 0.8 });
      pen.shape(o, { w: 2.2, id: id + 'mo', p, gaps: 0 });
      return;
    }
    if (m < 0.08 && c.shape !== 'grin') {
      const lift = c.shape === 'flat' ? 2 : 12 * c.smile;
      const sm = P.spline([[cx - w, cy - 1], [cx, cy + lift], [cx + w, cy - 1]], 6);
      brush('smile', sm, 2.2, MIX.mouth, 1.15);
      pen.line(sm, { w: 2.4, id: id + 'smile', p, gaps: 0 });
      return;
    }
    const open = 4 + m * 20;
    const top = P.spline([[cx - w, cy - 2], [cx, cy + 3 * c.smile], [cx + w, cy - 2]], 6);
    const bot = P.spline([[cx + w, cy - 2], [cx, cy + open + 8 * c.smile], [cx - w, cy - 2]], 6);
    const shape = top.concat(bot);
    wash('mouth', shape, MIX.mouth, 1.2, { rim: 0.5, small: true, wobble: 0.8 });
    if (m > 0.25) { const tg = P.ellipse(cx, cy + open * 0.75, w * 0.5, open * 0.3); wash('tongue', tg, MIX.tongue, 0.6, { small: true }); }
    pen.shape(shape, { w: 2.4, id: id + 'mouth', p, gaps: 0 });
  }

  function leafPts(qx, qy, len, wd, a) {
    const ca = Math.cos(a), sa = Math.sin(a), out = [];
    const pt = (u, side) => { const x = u * len, y = side * wd * Math.sqrt(Math.max(0, 1 - u * u)) * (1 - 0.25 * u); return [qx + x * ca - y * sa, qy + x * sa + y * ca]; };
    for (let k = 0; k <= 16; k++) out.push(pt(k / 8 - 1, -1));
    for (let k = 15; k >= 1; k--) out.push(pt(k / 8 - 1, 1));
    return out;
  }

  function drawLaurel(pen, c, p, wash, paper) {
    if (p <= 0) return;
    const id = c.id;
    pen.line(S('M 168 138 Q 256 88 344 138', 4), { w: 1.8, alpha: 0.7, id: id + 'larc', p });
    const leaves = [[176, 148, 6, -40], [184, 138, 7, -35], [194, 128, 7, -28], [206, 118, 8, -20], [219, 110, 8, -12], [232, 104, 8, -6], [246, 100, 8, -2]];
    leaves.forEach(([x, y, rx, a], i) => {
      for (const side of [1, -1]) {
        const lx = side > 0 ? x : 512 - x, la = (side > 0 ? a : -a) * Math.PI / 180;
        const lf = leafPts(...L(lx, y), rx * 1.4, 4.8, la);
        const kk = K.inv(i / 7, i / 7 + 0.3, p);
        if (kk <= 0) continue;
        paper(lf);
        wash('lf' + i + side, lf, i % 2 ? MIX.leafGold : MIX.leaf, 0.8, { rim: 0.9, small: true, wobble: 0.9 });
        pen.shape(lf, { w: 1.4, id: id + 'lfo' + i + side, p: kk, gaps: 0, passes: 1 });
      }
    });
    const ol = P.ellipse(...L(256, 96), 5.5, 5.5);
    wash('olive', ol, MIX.dark, 1.2, { small: true, rim: 0.3 });
  }

  function drawArm(pen, c, side, p, wash, paper, brush) {
    if (p <= 0) return;
    const id = c.id + 'arm' + side, a = side === 'L' ? c.armL : c.armR;
    const shoulder = side === 'L' ? L(170, 318) : L(340, 310);
    const l1 = 46, l2 = 42;
    const elbow = [shoulder[0] + Math.cos(a.sh) * l1, shoulder[1] + Math.sin(a.sh) * l1];
    const ang2 = a.sh + a.el;
    const hand = [elbow[0] + Math.cos(ang2) * l2, elbow[1] + Math.sin(ang2) * l2];
    const C = P.spline([shoulder, elbow, hand], 6);
    if (side === 'L' && c.scroll) drawScroll(pen, c, hand, ang2, p, wash, paper);
    if (side === 'R' && c.spatula) drawSpatula(pen, c, hand, p, wash, paper);
    const tube = offsetPoly(C, u => 6.2 - u * 1.2);
    paper(tube);
    wash('arm' + side, tube, MIX.crust, 0.6, { rim: 0.9, wobble: 1.2, small: true });
    pen.shape(tube, { w: 2.0, id, p, gaps: 0 });
    const hd = P.ellipse(hand[0], hand[1], 9.5, 9);
    paper(hd); wash('hand' + side, hd, MIX.crust, 0.62, { rim: 0.9, wobble: 1, small: true });
    pen.shape(hd, { w: 2.0, id: id + 'h', p, gaps: 0 });
  }

  function drawScroll(pen, c, hand, ang, p, wash, paper) {
    const ctx = pen.ctx, id = c.id + 'scroll';
    ctx.save(); ctx.translate(hand[0], hand[1]); ctx.rotate(-0.12);
    const W = 78, H = 88, x0 = -W + 6, y0 = -H / 2 - 4;
    const body = P.rect(x0, y0, W, H, 3);
    paper(body);
    wash('scroll', body, MIX.parch, 0.26, { rim: 1.0, wobble: 1.6 });
    pen.shape(body, { w: 2.0, id: id + 'o', p, gaps: 0 });
    for (const yy of [y0, y0 + H]) {
      const roll = P.rect(x0 - 5, yy - 6, W + 10, 12, 6);
      paper(roll); wash('roll' + yy, roll, MIX.roll, 0.42, { rim: 0.9, small: true, wobble: 1 });
      pen.shape(roll, { w: 2.0, id: id + 'ro' + yy, p, gaps: 0 });
    }
    c.scrollText.forEach((ln, i) => {
      pen.text(ln, x0 + 8, y0 + 22 + i * 18, { size: 13, font: 'codeb', color: '#3A2A18', id: id + 't' + i, p: K.inv(0.6, 1, p), alpha: 1.4 });
    });
    ctx.restore();
  }

  function drawSpatula(pen, c, hand, p, wash, paper) {
    const ctx = pen.ctx, id = c.id + 'spat';
    ctx.save(); ctx.translate(hand[0], hand[1]); ctx.rotate(c.spatAng);
    const handle = P.rect(-5, -96, 10, 104, 4);
    paper(handle);
    wash('handle', handle, MIX.wood, 0.72, { rim: 0.9, wobble: 1, small: true });
    pen.shape(handle, { w: 1.8, id: id + 'ho', p, gaps: 0 });
    const head = [[-24, -96], [24, -96], [27, -142], [-27, -142], [-24, -96]];
    paper(head);
    const glint = [[-15, -100], [-9, -100], [-12, -138], [-18, -138]];
    wash('head', head, MIX.metal, 0.34, { holes: [glint], rim: 1.0, wobble: 1.4 });
    pen.shape(head, { w: 2.2, id: id + 'mo', p, gaps: 0 });
    for (const sx of [-12, 0, 12]) pen.line([[sx, -104], [sx * 1.05, -134]], { w: 1.6, alpha: 0.8, id: id + 'sl' + sx, gaps: 0, passes: 1, p });
    ctx.restore();
  }

  G.HERO = { draw, DEF, L, MIX };
})(window);
