// hero_anime.js — the channel mascot (fried-egg Socrates) as an anime cel. Geometry = engine/hero_egg.js (sticker box
// 512, origin between the feet, ~340 units tall at s = 1); the painter = anime/cel.js: flat colours with hard shadow
// bands from one light direction, clean ink contours (outer 5.2, inner 2–3.6 units), colour-trace lines, big shiny
// yolk-eyes behind the nerd glasses (thick upper-lid line, iris bands, pupil, two highlights), anime marks: sweat drop,
// blush lines, surprise lines, glasses glint (眼鏡キラーン). No boil: a held pose is a held cel (identical pixels).
//
//   const a = HERO_A.draw(ctx, cfg)   ->  anchors in the caller's coordinates {handL, handR, eyeL, eyeR, face, top, body}
//   cfg: x, y, s, dir, sx, sy (stretch around the feet), lean, look [x, y], eyes 'open'|'happy'|'shut', blink 0..1,
//        mouth 'smile'|'open'|'cat'|'o', open 0..1, brow, armL/armR {sh, el}, spatAng, glint 0..1, shine 0..1,
//        sweat 0..1, sweatSlide 0..1, surprise 0..1, blush 0..1, light [lx, ly] (unit vector toward the light), lw
(function (G) {
  'use strict';
  const K = G.K, P = G.PEN, C = G.CEL;
  const OX = 256, OY = 430;
  const L = (x, y) => [x - OX, y - OY];
  const S = (d, step = 4) => P.svgPts(d, step).map(p => L(p[0], p[1]));
  const D_OUTER = 'M 150 200 Q 130 175 145 145 Q 158 122 188 110 Q 215 100 245 105 Q 275 100 305 108 Q 332 117 350 138 Q 365 158 360 188 Q 372 215 365 240 Q 372 280 360 320 Q 345 360 320 385 Q 290 405 256 405 Q 222 405 195 388 Q 168 368 155 335 Q 142 305 148 270 Q 138 240 150 200 Z';
  const D_INNER = 'M 158 205 Q 142 182 158 156 Q 172 138 196 128 Q 220 120 246 124 Q 273 120 298 128 Q 322 138 338 156 Q 352 175 348 198 Q 358 220 352 246 Q 358 280 348 314 Q 335 350 312 374 Q 287 392 256 392 Q 224 392 200 376 Q 178 358 168 330 Q 156 302 162 272 Q 152 238 158 205 Z';
  const D_TOGA = 'M 168 296 Q 178 290 200 294 Q 220 296 240 294 Q 258 292 278 294 Q 300 297 322 295 Q 342 290 350 298 Q 354 320 350 348 Q 346 372 338 386 Q 320 398 290 394 Q 256 395 225 394 Q 195 396 178 386 Q 168 370 164 348 Q 162 322 168 296 Z';
  const D_TRIM = 'M 170 300 Q 200 296 240 298 Q 270 296 322 298 Q 342 296 350 304';
  const D_SASH = 'M 300 296 Q 270 330 236 350 Q 205 368 176 380';
  const INK = C.INK;
  const PAL = {
    crisp: '#EE9A3E', crispSh: '#BC6226', crispHi: '#FFCD82', crispLine: '#9A4A18',
    white: '#FFF6E6', whiteSh: '#F2D8B4', whiteSh2: '#E0BA8C', whiteLine: '#C8894E', shine: '#FFFFFF',
    yolk: '#FFA01E', yolkTop: '#D9561A', yolkLow: '#FFD65E', pupil: '#3A1405', yolkLine: '#9E420C',
    toga: '#FFFFFF', togaSh: '#DAD3F0', togaSh2: '#C2B8E2', togaLine: '#AFA3D6',
    gold: '#F5C24A', goldSh: '#B98222', badge: '#3D59F0', badgeSh: '#2535B2', badgeHi: '#8296FF',
    blush: '#FF86AC', blushLine: '#EC5A8A', leaf: '#82C03E', leafSh: '#4C8A22', leafLine: '#33661A', leafGold: '#F4C24B', leafGoldSh: '#BE861C',
    olive: '#26306E', wood: '#BC763C', woodSh: '#8A4C22', metal: '#D6DEE8', metalSh: '#97A4B4', parch: '#FCEBC4', parchSh: '#E0BF86',
    roll: '#EABE6C', rollSh: '#BF8C3C', pod: '#FFFFFF', podSh: '#C5C9D8', mouth: '#7C1F2E', tongue: '#FF7E90',
    sweat: '#A9DEFF', sweatSh: '#5FAEEC', lens: 'rgba(200,236,255,0.22)', glare: 'rgba(255,255,255,0.82)',
  };
  const DEF = {
    x: 0, y: 0, s: 1, dir: 1, sx: 1, sy: 1, lean: 0, look: [0, 0], eyes: 'open', blink: 0, mouth: 'smile', open: 0.6, brow: 0,
    armL: { sh: -2.35, el: 0.35 }, armR: { sh: -0.25, el: -0.3 }, spatAng: 0.1, glint: 0, shine: 0, sweat: 0, sweatSlide: 0,
    surprise: 0, blush: 1, light: [0.6, -0.8], lw: 1, ground: 1, groundColor: '#2B1D33', groundAlpha: 0.22,
  };

  function offsetPoly(Cl, hw) {           // centerline -> closed tube polygon
    const Lf = [], Rt = [];
    for (let i = 0; i < Cl.length; i++) {
      const a = Cl[Math.max(0, i - 1)], b = Cl[Math.min(Cl.length - 1, i + 1)];
      let tx = b[0] - a[0], ty = b[1] - a[1]; const tl = Math.hypot(tx, ty) || 1; tx /= tl; ty /= tl;
      const w = typeof hw === 'function' ? hw(i / (Cl.length - 1)) : hw;
      Lf.push([Cl[i][0] - ty * w, Cl[i][1] + tx * w]); Rt.push([Cl[i][0] + ty * w, Cl[i][1] - tx * w]);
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
  function armPts(c, side) {
    const a = side === 'L' ? c.armL : c.armR, shoulder = side === 'L' ? L(170, 318) : L(340, 310);
    const l1 = 46, l2 = 42;
    const elbow = [shoulder[0] + Math.cos(a.sh) * l1, shoulder[1] + Math.sin(a.sh) * l1];
    const ang2 = a.sh + a.el;
    return { shoulder, elbow, ang2, hand: [elbow[0] + Math.cos(ang2) * l2, elbow[1] + Math.sin(ang2) * l2] };
  }

  let geo = null;                          // SVG samples are cached by PEN.svgPts; paths built once
  function G0() {
    if (geo) return geo;
    geo = { outer: S(D_OUTER, 4), inner: S(D_INNER, 4), toga: S(D_TOGA, 4), trim: S(D_TRIM, 3), sash: S(D_SASH, 3) };
    geo.pOuter = P.toPath(geo.outer); geo.pInner = P.toPath(geo.inner); geo.pToga = P.toPath(geo.toga);
    return geo;
  }

  function draw(ctx, cfg0) {
    const c = Object.assign({}, DEF, cfg0);
    c.armL = Object.assign({}, DEF.armL, cfg0.armL); c.armR = Object.assign({}, DEF.armR, cfg0.armR);
    const g = G0(), lw = c.lw, [lx, ly] = c.light;
    const ca = Math.cos(c.lean), sa = Math.sin(c.lean);
    const toCaller = ([px, py]) => { const x = px * c.sx, y = py * c.sy; return [c.x + (x * ca - y * sa) * c.s * c.dir, c.y + (x * sa + y * ca) * c.s]; };
    ctx.save();
    ctx.translate(c.x, c.y); ctx.scale(c.s * c.dir, c.s); ctx.rotate(c.lean); ctx.scale(c.sx, c.sy);

    // contact shadow (anime: a flat dark ellipse, no blur)
    if (c.ground > 0) { const a0 = ctx.globalAlpha; ctx.globalAlpha = a0 * c.groundAlpha * c.ground; ctx.fillStyle = c.groundColor; ctx.fill(C.ellipsePath(0, 6, 104, 15)); ctx.globalAlpha = a0; }

    // legs and feet
    for (const side of [-1, 1]) {
      const top = [side * 30, -34], foot = [side * 36, -8];
      const leg = offsetPoly([top, [side * 33, -20], foot], 7);
      C.cel(ctx, leg, { lit: PAL.white, shade: PAL.whiteSh, mv1: [lx * 4, ly * 4], line: { w: 3 * lw } });
      const f = P.ellipse(foot[0] + side * 6, foot[1] + 2, 18, 9);
      C.cel(ctx, f, { lit: PAL.crisp, shade: PAL.crispSh, mv1: [lx * 4, ly * 5], line: { w: 3 * lw } });
    }

    // body: crisp ring (fried-egg edge), then the egg white
    C.cel(ctx, g.pOuter, { lit: PAL.crisp, shade: PAL.crispSh, mv1: [lx * 11, ly * 9], hi: PAL.crispHi, hiMv: [-lx * 7, -ly * 7] });
    C.cel(ctx, g.pInner, { lit: PAL.white, shade: PAL.whiteSh, shade2: PAL.whiteSh2, mv1: [lx * 30, ly * 22, 0.97, 0, -175], mv2: [lx * 9, ly * 7] });
    // shine on the round white: two short tapered strokes near the edge that faces the light
    {
      const cx = 0, cy = -178, rx = 78, ry = 110, a0 = Math.atan2(ly, lx);
      const arc = (r0, da0, da1) => { const out = []; for (let k = 0; k <= 10; k++) { const a = a0 + da0 + (da1 - da0) * k / 10; out.push([cx + Math.cos(a) * rx * r0, cy + Math.sin(a) * ry * r0]); } return out; };
      C.ribbon(ctx, arc(0.86, -0.42, 0.12), { w: 7 * lw, color: PAL.shine, t0: 0.4, t1: 0.4 });
      C.ribbon(ctx, arc(0.86, 0.24, 0.38), { w: 6 * lw, color: PAL.shine, t0: 0.45, t1: 0.45 });
    }
    C.stroke(ctx, g.pInner, 2.3 * lw, PAL.whiteLine);          // colour-trace line between white and crisp
    for (const [bx, by, br] of [[148, 220, 4.5], [365, 200, 5.5], [144, 280, 5.5], [362, 290, 4.5]]) {
      const b = C.ellipsePath(...L(bx, by), br, br);
      ctx.fillStyle = PAL.crispHi; ctx.fill(b); C.stroke(ctx, b, 2 * lw, PAL.crispLine);
    }
    C.stroke(ctx, g.pOuter, 5.2 * lw);

    // toga: white cloth with cool lavender shadow, gold trim, sash, greek key, folds
    C.cel(ctx, g.pToga, { lit: PAL.toga, shade: PAL.togaSh, shade2: PAL.togaSh2, mv1: [lx * 24, ly * 15, 0.98, 0, -85], mv2: [lx * 8, ly * 6] });
    for (const [x0, x1] of [[200, 200], [282, 284], [322, 320]]) C.ribbon(ctx, [L(x0, 314), L(x0 + 5, 345), L(x1, 380)], { w: 2.6 * lw, color: PAL.togaLine, t0: 0.3, t1: 0.4 });
    C.ribbon(ctx, g.sash, { w: 3 * lw, color: PAL.togaLine, t0: 0.15, t1: 0.3 });
    ctx.save(); ctx.translate(0, 2.6); C.line(ctx, g.trim, 2.4 * lw, PAL.goldSh); ctx.restore();
    C.line(ctx, g.trim, 5.4 * lw, PAL.gold);
    // hem band: a gold zigzag (a greek key this small reads as «9 9 9 9», as in the retro test)
    { const zz = []; for (let k = 0; k <= 16; k++) zz.push(L(180 + k * 10, k % 2 ? 377 : 385)); C.line(ctx, zz, 2.2 * lw, PAL.goldSh); }
    C.stroke(ctx, g.pToga, 3.6 * lw);
    // H badge
    const badge = P.rect(...L(239, 318), 34, 34, 8);
    C.cel(ctx, badge, { lit: PAL.badge, shade: PAL.badgeSh, mv1: [lx * 6, ly * 6], hi: PAL.badgeHi, hiMv: [-lx * 3.5, -ly * 3.5], line: { w: 2.8 * lw } });
    for (const seg of [[L(247, 326), L(247, 345)], [L(265, 326), L(265, 345)], [L(247, 336), L(265, 336)]]) C.line(ctx, seg, 3.8 * lw, '#FFFFFF');

    // face: blush (soft pink + three hatch lines), brows, mouth
    if (c.blush > 0) for (const bx of [180, 332]) {
      const [x, y] = L(bx, 252);
      const gr = ctx.createRadialGradient(x, y, 2, x, y, 22);
      gr.addColorStop(0, C.rgba(PAL.blush, 0.8 * c.blush)); gr.addColorStop(0.6, C.rgba(PAL.blush, 0.45 * c.blush)); gr.addColorStop(1, C.rgba(PAL.blush, 0));
      ctx.fillStyle = gr; ctx.fill(C.ellipsePath(x, y, 22, 12));
      const a0 = ctx.globalAlpha; ctx.globalAlpha = a0 * c.blush;
      for (let k = -1; k <= 1; k++) C.ribbon(ctx, [[x + k * 8 - 3, y + 5], [x + k * 8 + 4, y - 5]], { w: 2.6 * lw, color: PAL.blushLine, t0: 0.5, t1: 0.5, min: 0.3 });
      ctx.globalAlpha = a0;
    }
    const by = -7 * c.brow;
    C.ribbon(ctx, P.spline([L(195, 168 + by + 3), L(213, 159 + by), L(231, 165 + by)], 6), { w: 6 * lw, t0: 0.3, t1: 0.5 });
    C.ribbon(ctx, P.spline([L(281, 165 + by), L(299, 159 + by), L(317, 168 + by + 3)], 6), { w: 6 * lw, t0: 0.5, t1: 0.3 });
    drawMouth(ctx, c, lw);

    // eyes = yolks: big shiny anime eyes
    for (const [ex, side] of [[213, 'L'], [299, 'R']]) drawEye(ctx, c, L(ex, 195), side, lw);
    // glasses: lens tint, diagonal glare, thick round frames, bridge, temples; glint = the lens flashes white + a star
    for (const ex of [213, 299]) {
      const [x, y] = L(ex, 195);
      const lens = C.ellipsePath(x, y, 33, 33);
      ctx.fillStyle = PAL.lens; ctx.fill(lens);
      ctx.save(); ctx.clip(lens);
      C.ribbon(ctx, [[x + 2, y - 4], [x + 22, y - 26]], { w: 8 * lw, color: PAL.glare, t0: 0.15, t1: 0.15, min: 0.5 });
      C.ribbon(ctx, [[x + 14, y + 6], [x + 30, y - 12]], { w: 3.6 * lw, color: PAL.glare, t0: 0.2, t1: 0.2, min: 0.5 });
      if (c.glint > 0) { const a0 = ctx.globalAlpha; ctx.globalAlpha = a0 * K.clamp(c.glint); ctx.fillStyle = '#FFFFFF'; ctx.fill(lens); ctx.globalAlpha = a0; }
      ctx.restore();
      C.stroke(ctx, lens, 6.4 * lw);
    }
    C.ribbon(ctx, [L(245, 191), L(256, 186), L(267, 191)], { w: 5.4 * lw, t0: 0.1, t1: 0.1, min: 0.6 });
    C.ribbon(ctx, [L(180, 189), L(165, 184)], { w: 4.4 * lw, t0: 0, t1: 0.3, min: 0.5 });
    C.ribbon(ctx, [L(332, 189), L(347, 184)], { w: 4.4 * lw, t0: 0, t1: 0.3, min: 0.5 });
    // airpods
    for (const ax of [156, 356]) {
      C.cel(ctx, P.rect(...L(ax - 3.5, 205), 7, 16, 3.5), { lit: PAL.pod, shade: PAL.podSh, mv1: [lx * 2, ly * 2], line: { w: 2.2 * lw } });
      C.cel(ctx, P.ellipse(...L(ax, 200), 10, 12), { lit: PAL.pod, shade: PAL.podSh, mv1: [lx * 4, ly * 4], line: { w: 2.4 * lw } });
    }
    drawLaurel(ctx, c, lw);

    // arms + props
    drawArm(ctx, c, 'R', lw);
    drawArm(ctx, c, 'L', lw);
    if (c.glint > 0) {                                     // the star of the glint sits on the right lens rim
      const [x, y] = L(299 + 25, 195 - 25), k = K.clamp(c.glint);
      C.kira(ctx, x, y, 86 * k, { glow: '#FFE680', rot: 0.1, thin: 0.075, wide: 0.55, cross: true });
      C.kira(ctx, x, y, 30 * k, { color: '#FFFBE0', rot: 0.9, thin: 0.12, wide: 0.8 });
    }
    if (c.sweat > 0) drawSweat(ctx, c, lw);
    if (c.surprise > 0) {                                  // three surprise lines over the head (ピキーン)
      const k = K.clamp(c.surprise), [x, y] = L(168, 112);
      for (const a of [-2.75, -2.25, -1.75]) {
        const r0 = 8 + 14 * (1 - k), r1 = r0 + 34 * k;
        C.ribbon(ctx, [[x + Math.cos(a) * r0, y + Math.sin(a) * r0], [x + Math.cos(a) * r1, y + Math.sin(a) * r1]], { w: 8 * lw, t0: 0.1, t1: 0.7, min: 0.25 });
      }
    }
    ctx.restore();
    const aL = armPts(c, 'L'), aR = armPts(c, 'R');
    return { handL: toCaller(aL.hand), handR: toCaller(aR.hand), eyeL: toCaller(L(213, 195)), eyeR: toCaller(L(299, 195)),
      face: toCaller(L(256, 215)), top: toCaller(L(256, 85)), body: toCaller(L(256, 260)), mouth: toCaller(L(256, 268)) };
  }

  function drawEye(ctx, c, e, side, lw) {
    const [x, y] = e;
    if (c.eyes === 'happy') {                              // ^ ^ : closed happy arcs, no yolk
      C.ribbon(ctx, P.spline([[x - 21, y + 9], [x - 9, y - 9], [x, y - 13], [x + 9, y - 9], [x + 21, y + 9]], 6), { w: 7 * lw, t0: 0.25, t1: 0.25, min: 0.3 });
      return;
    }
    const bl = c.eyes === 'shut' ? 1 : K.clamp(c.blink);
    if (bl > 0.8) {
      C.ribbon(ctx, P.spline([[x - 23, y - 1], [x, y + 7], [x + 23, y - 1]], 6), { w: 6 * lw, t0: 0.25, t1: 0.25, min: 0.3 });
      return;
    }
    const rx = 27, ry = 30 * (1 - bl * 0.9), cy = y + 30 * bl * 0.45;
    const yolk = C.ellipsePath(x, cy, rx, ry);
    ctx.fillStyle = PAL.yolk; ctx.fill(yolk);
    C.band(ctx, yolk, [0, ry * 0.5], PAL.yolkTop);         // top band: the shadow of the upper lid
    C.band(ctx, yolk, [0, -ry * 0.36], PAL.yolkLow);       // lower light crescent (light bouncing into the iris)
    const lxp = K.clamp(c.look[0], -1, 1) * 8, lyp = K.clamp(c.look[1], -1, 1) * 7 * (ry / 30);
    ctx.save(); ctx.clip(yolk);
    ctx.fillStyle = PAL.pupil; ctx.fill(C.ellipsePath(x + lxp, cy + lyp + 2, 10.5, 13.5 * (ry / 30)));
    C.stroke(ctx, C.ellipsePath(x + lxp, cy + lyp + 2, 17, 20 * (ry / 30)), 1.6 * lw, C.rgba(PAL.yolkLine, 0.55));
    // highlights: a big oval upper-left of the pupil + a small dot lower-right (the anime eye «sparkle»)
    ctx.fillStyle = '#FFFFFF';
    ctx.fill(C.ellipsePath(x - 8 + lxp * 0.4, cy - 10 * (ry / 30) + lyp * 0.4, 8.5, 10.5 * (ry / 30), -0.5));
    ctx.fill(C.ellipsePath(x + 9 + lxp * 0.4, cy + 10 * (ry / 30) + lyp * 0.4, 4, 4 * (ry / 30)));
    ctx.restore();
    if (c.shine > 0) C.kira(ctx, x - 8 + lxp * 0.4, cy - 10 * (ry / 30), 13 * K.clamp(c.shine), { thin: 0.12, wide: 0.7 });
    C.stroke(ctx, yolk, 2.2 * lw, PAL.yolkLine);
    // thick upper-lid line over the top of the yolk with a lash flick at the outer corner
    const lid = []; for (let k = 0; k <= 16; k++) { const a = Math.PI * (1.04 + 0.92 * k / 16); lid.push([x + Math.cos(a) * (rx + 1), cy + Math.sin(a) * (ry + 1)]); }
    C.ribbon(ctx, lid, { w: 6.4 * lw, t0: 0.22, t1: 0.22, min: 0.25 });
    const o = side === 'L' ? -1 : 1, ax = x + o * (rx - 1), ay = cy - ry * 0.25;
    C.ribbon(ctx, [[ax - o * 3, ay + 2], [ax + o * 9, ay - 7]], { w: 4.4 * lw, t0: 0, t1: 0.8, min: 0.2 });
  }

  function drawMouth(ctx, c, lw) {
    const cx = 0, cy = 268 - OY;
    if (c.mouth === 'o') {
      const o = C.ellipsePath(cx, cy + 4, 9, 11 + c.open * 4);
      ctx.fillStyle = PAL.mouth; ctx.fill(o); C.stroke(ctx, o, 3 * lw);
      return;
    }
    if (c.mouth === 'cat') {
      C.ribbon(ctx, P.spline([[cx - 22, cy - 3], [cx - 11, cy + 8], [cx, cy], [cx + 11, cy + 8], [cx + 22, cy - 3]], 6), { w: 4.6 * lw, t0: 0.2, t1: 0.2, min: 0.3 });
      return;
    }
    if (c.mouth === 'smile') {
      C.ribbon(ctx, P.spline([[cx - 25, cy - 3], [cx, cy + 12], [cx + 25, cy - 3]], 8), { w: 4.8 * lw, t0: 0.25, t1: 0.25, min: 0.25 });
      return;
    }
    // open: the anime «D» smile, depth from c.open
    const w = 30, dp = 14 + 22 * K.clamp(c.open);
    const top = P.spline([[cx - w, cy - 4], [cx, cy + 2], [cx + w, cy - 4]], 8);
    const bot = P.spline([[cx + w, cy - 4], [cx + w * 0.55, cy + dp * 0.7], [cx, cy + dp], [cx - w * 0.55, cy + dp * 0.7], [cx - w, cy - 4]], 8);
    const m = P.toPath(top.concat(bot));
    ctx.fillStyle = PAL.mouth; ctx.fill(m);
    ctx.save(); ctx.clip(m); ctx.fillStyle = PAL.tongue; ctx.fill(C.ellipsePath(cx + 2, cy + dp * 0.92, w * 0.55, dp * 0.42)); ctx.restore();
    C.stroke(ctx, m, 3.4 * lw);
  }

  function drawLaurel(ctx, c, lw) {
    C.line(ctx, S('M 168 138 Q 256 88 344 138', 4), 2.4 * lw, PAL.goldSh);
    const leaves = [[176, 148, 6, -40], [184, 138, 7, -35], [194, 128, 7, -28], [206, 118, 8, -20], [219, 110, 8, -12], [232, 104, 8, -6], [246, 100, 8, -2]];
    leaves.forEach(([x, y, rx, a], i) => {
      for (const side of [1, -1]) {
        const lxp = side > 0 ? x : 512 - x, la = (side > 0 ? a : -a) * Math.PI / 180;
        const [qx, qy] = L(lxp, y), len = rx * 1.45, wd = 5;
        const lf = P.toPath(leafPts(qx, qy, len, wd, la));
        const gold = i % 2 === 1;
        ctx.fillStyle = gold ? PAL.leafGold : PAL.leaf; ctx.fill(lf);
        ctx.save(); ctx.clip(lf); ctx.translate(qx, qy); ctx.rotate(la);
        ctx.fillStyle = gold ? PAL.leafGoldSh : PAL.leafSh; ctx.fillRect(-len - 2, 0, 2 * len + 4, wd + 2);   // lower half of the leaf in shadow
        ctx.restore();
        C.line(ctx, [[qx - Math.cos(la) * len * 0.8, qy - Math.sin(la) * len * 0.8], [qx + Math.cos(la) * len * 0.8, qy + Math.sin(la) * len * 0.8]], 1.2 * lw, gold ? PAL.goldSh : PAL.leafLine);
        C.stroke(ctx, lf, 1.9 * lw);
      }
    });
    const ol = C.ellipsePath(...L(256, 96), 6.5, 6.5);
    ctx.fillStyle = PAL.olive; ctx.fill(ol); C.stroke(ctx, ol, 1.8 * lw);
    ctx.fillStyle = '#FFFFFF'; ctx.fill(C.ellipsePath(...L(254, 94), 1.8, 1.8));
  }

  function drawArm(ctx, c, side, lw) {
    const { shoulder, elbow, ang2, hand } = armPts(c, side);
    const Cl = P.spline([shoulder, elbow, hand], 6);
    if (side === 'L') drawScroll(ctx, c, hand, lw);
    if (side === 'R') drawSpatula(ctx, c, hand, lw);
    const tube = offsetPoly(Cl, u => 6.6 - u * 1.2);
    const [lx, ly] = c.light;
    C.cel(ctx, tube, { lit: PAL.crisp, shade: PAL.crispSh, mv1: [lx * 4.5, ly * 4.5], line: { w: 3 * lw } });
    C.cel(ctx, P.ellipse(hand[0], hand[1], 10, 9.5), { lit: PAL.crisp, shade: PAL.crispSh, mv1: [lx * 4, ly * 4], line: { w: 3 * lw } });
    c['_hand' + side] = hand; c['_ang' + side] = ang2;
  }

  function drawScroll(ctx, c, hand, lw) {
    ctx.save(); ctx.translate(hand[0], hand[1]); ctx.rotate(-0.12);
    const W = 78, H = 88, x0 = -W + 6, y0 = -H / 2 - 4;
    C.cel(ctx, P.rect(x0, y0, W, H, 3), { lit: PAL.parch, shade: PAL.parchSh, mv1: [7, -6], line: { w: 2.8 * lw } });
    for (let i = 0; i < 3; i++) C.line(ctx, [[x0 + 12, y0 + 24 + i * 19], [x0 + 12 + (i === 2 ? 30 : 50), y0 + 24 + i * 19]], 4 * lw, i === 2 ? '#2E9BD6' : '#8A6638');
    for (const yy of [y0, y0 + H]) C.cel(ctx, P.rect(x0 - 5, yy - 7, W + 10, 14, 7), { lit: PAL.roll, shade: PAL.rollSh, mv1: [0, -4], line: { w: 2.8 * lw } });
    ctx.restore();
  }

  function drawSpatula(ctx, c, hand, lw) {
    ctx.save(); ctx.translate(hand[0], hand[1]); ctx.rotate(c.spatAng);
    C.cel(ctx, P.rect(-5.5, -96, 11, 104, 5), { lit: PAL.wood, shade: PAL.woodSh, mv1: [3, 0], line: { w: 2.6 * lw } });
    const head = [[-24, -96], [24, -96], [28, -144], [-28, -144], [-24, -96]];
    C.cel(ctx, head, { lit: PAL.metal, shade: PAL.metalSh, mv1: [6, -4], line: { w: 2.8 * lw } });
    for (const sx of [-12, 0, 12]) C.line(ctx, [[sx, -106], [sx * 1.05, -134]], 3.4 * lw, '#5E6878');
    C.ribbon(ctx, [[-19, -100], [-21, -138]], { w: 3.4 * lw, color: '#FFFFFF', t0: 0.3, t1: 0.3 });
    ctx.restore();
  }

  function drawSweat(ctx, c, lw) {
    const k = K.clamp(c.sweat), [x, y] = L(372, 150 + 18 * K.clamp(c.sweatSlide));
    ctx.save(); ctx.translate(x, y); ctx.scale(1.3 * (0.6 + 0.4 * k), 1.3 * (0.6 + 0.4 * k));
    const a0 = ctx.globalAlpha; ctx.globalAlpha = a0 * k;
    const p = new Path2D();
    p.moveTo(0, -26); p.bezierCurveTo(6, -14, 15, -4, 15, 7); p.bezierCurveTo(15, 16, 8, 22, 0, 22);
    p.bezierCurveTo(-8, 22, -15, 16, -15, 7); p.bezierCurveTo(-15, -4, -6, -14, 0, -26); p.closePath();
    C.cel(ctx, p, { lit: PAL.sweat, shade: PAL.sweatSh, mv1: [4, -5] });
    ctx.fillStyle = '#FFFFFF'; ctx.fill(C.ellipsePath(-5, 3, 3.6, 6.5, 0.35)); ctx.fill(C.ellipsePath(-3, 13, 1.6, 1.6));
    C.stroke(ctx, p, 2.8 * lw);
    ctx.globalAlpha = a0;
    ctx.restore();
  }

  G.HERO_A = { draw, PAL, DEF, L, armPts };
})(window);
