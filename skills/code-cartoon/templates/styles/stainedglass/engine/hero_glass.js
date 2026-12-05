// hero_glass.js — the channel mascot (fried-egg Socrates) as a stained-glass insert for the «Витраж» style (ES module).
// Geometry = engine/hero_egg.js (same SVG paths in the 512 box, origin between the feet at SVG (256, 430)); what changes is
// the TONE: no hatching — every part is a glass piece cut along its outline and held by a came; small features are
// grisaille paint (brows, mouth, pupils, scroll text, greek key), the glasses are thick came rings around the yolks.
// Glass needs bigger parts than a pencil line: arms x1.5 thicker, laurel leaves ~x2 and fewer, yolks smaller inside a
// clear lens ring. drawHero(L, o) paints one pose into a transparent Layers insert (alpha = coverage).
import { TYPE, hexRGB, jitter, polyPath, linePath, centroid, inside, segX, flatten, svgCmds, cmdsPath, mapCmds } from './glass2d.js';

const D_OUTER = 'M 150 200 Q 130 175 145 145 Q 158 122 188 110 Q 215 100 245 105 Q 275 100 305 108 Q 332 117 350 138 Q 365 158 360 188 Q 372 215 365 240 Q 372 280 360 320 Q 345 360 320 385 Q 290 405 256 405 Q 222 405 195 388 Q 168 368 155 335 Q 142 305 148 270 Q 138 240 150 200 Z';
const D_INNER = 'M 158 205 Q 142 182 158 156 Q 172 138 196 128 Q 220 120 246 124 Q 273 120 298 128 Q 322 138 338 156 Q 352 175 348 198 Q 358 220 352 246 Q 358 280 348 314 Q 335 350 312 374 Q 287 392 256 392 Q 224 392 200 376 Q 178 358 168 330 Q 156 302 162 272 Q 152 238 158 205 Z';
const D_TOGA = 'M 168 296 Q 178 290 200 294 Q 220 296 240 294 Q 258 292 278 294 Q 300 297 322 295 Q 342 290 350 298 Q 354 320 350 348 Q 346 372 338 386 Q 320 398 290 394 Q 256 395 225 394 Q 195 396 178 386 Q 168 370 164 348 Q 162 322 168 296 Z';
const D_TRIM = 'M 168 300 Q 200 296 240 298 Q 270 296 322 298 Q 342 296 352 304';
const D_SASH = 'M 300 296 Q 270 330 236 350 Q 205 368 176 380';

// glass palette of the hero (pot-metal colours, sRGB); light comes THROUGH them, so they are a bit deeper than paint
export const HC = {
  crisp: ['#D98B2B', '#C2741D', '#E8A23A', '#CF8126'], white: '#F3ECD8', whiteShade: '#E2D3B0', toga: '#EFE8D6', togaShade: '#DCCFB2',
  trim: '#E9B21E', yolk: '#F2860F', lens: '#D8EEF2', badge: '#1F3FD0', hbar: '#F4F1E6', blush: '#F07A93', leaf: ['#3E9A3A', '#6DB33A', '#2F8040'],
  olive: '#24306E', arm: '#B9661C', hand: '#C77722', wood: '#8A4F1E', metal: '#A8B8C6', parch: '#EFD58E', roll: '#D9B25A', foot: '#D98B2B', leg: '#F3ECD8', pod: '#F7F7F2',
};

const DEF = { armL: { sh: -2.35, el: 0.35 }, armR: { sh: -0.35, el: -0.45 }, spatAng: 0.15, blink: 0, legs: [0, 0] };

function ellipsePts(cx, cy, rx, ry, n = 48, rot = 0) {
  const out = [], c = Math.cos(rot), s = Math.sin(rot);
  for (let i = 0; i < n; i++) { const a = i / n * Math.PI * 2, x = Math.cos(a) * rx, y = Math.sin(a) * ry; out.push([cx + x * c - y * s, cy + x * s + y * c]); }
  return out;
}
function rrectPts(x, y, w, h, r, n = 6) {
  const out = [], C = [[x + w - r, y + r, -Math.PI / 2], [x + w - r, y + h - r, 0], [x + r, y + h - r, Math.PI / 2], [x + r, y + r, Math.PI]];
  for (const [cx, cy, a0] of C) for (let k = 0; k <= n; k++) { const a = a0 + k / n * Math.PI / 2; out.push([cx + Math.cos(a) * r, cy + Math.sin(a) * r]); }
  return out;
}
function tube(C, hw) {                  // centreline -> closed polygon, hw(u) half width
  const Lf = [], Rt = [];
  for (let i = 0; i < C.length; i++) {
    const a = C[Math.max(0, i - 1)], b = C[Math.min(C.length - 1, i + 1)];
    let tx = b[0] - a[0], ty = b[1] - a[1]; const tl = Math.hypot(tx, ty) || 1; tx /= tl; ty /= tl;
    const w = typeof hw === 'function' ? hw(i / (C.length - 1)) : hw;
    Lf.push([C[i][0] - ty * w, C[i][1] + tx * w]); Rt.push([C[i][0] + ty * w, C[i][1] - tx * w]);
  }
  return Lf.concat(Rt.reverse());
}
function spline3(P, n = 8) {          // Catmull-Rom through points
  const out = [];
  for (let i = 0; i < P.length - 1; i++) {
    const p0 = P[Math.max(0, i - 1)], p1 = P[i], p2 = P[i + 1], p3 = P[Math.min(P.length - 1, i + 2)];
    for (let k = 0; k < n; k++) {
      const t = k / n, t2 = t * t, t3 = t2 * t;
      out.push([0, 1].map(j => 0.5 * ((2 * p1[j]) + (-p0[j] + p2[j]) * t + (2 * p0[j] - 5 * p1[j] + 4 * p2[j] - p3[j]) * t2 + (-p0[j] + 3 * p1[j] - 3 * p2[j] + p3[j]) * t3)));
    }
  }
  out.push(P[P.length - 1]);
  return out;
}
function leafPts(qx, qy, len, wd, a) {
  const ca = Math.cos(a), sa = Math.sin(a), out = [];
  const pt = (u, side) => { const x = u * len, y = side * wd * Math.sqrt(Math.max(0, 1 - u * u)) * (1 - 0.22 * u); return [qx + x * ca - y * sa, qy + x * sa + y * ca]; };
  for (let k = 0; k <= 16; k++) out.push(pt(k / 8 - 1, -1));
  for (let k = 15; k >= 1; k--) out.push(pt(k / 8 - 1, 1));
  return out;
}
// ray from c at angle a: first crossing with a closed polygon
function rayHit(P, c, a) {
  const far = [c[0] + Math.cos(a) * 2000, c[1] + Math.sin(a) * 2000];
  let best = null, bd = 1e18;
  for (let i = 0; i < P.length; i++) { const X = segX(c, far, P[i], P[(i + 1) % P.length]); if (X) { const d = (X[0] - c[0]) ** 2 + (X[1] - c[1]) ** 2; if (d < bd) { bd = d; best = X; } } }
  return best;
}

// arm chain in SVG space (glass version: same joints as hero_egg.js)
function armPts(a, side) {
  const shoulder = side === 'L' ? [170, 318] : [340, 310], l1 = 46, l2 = 42;
  const elbow = [shoulder[0] + Math.cos(a.sh) * l1, shoulder[1] + Math.sin(a.sh) * l1], ang2 = a.sh + a.el;
  return { shoulder, elbow, ang2, hand: [elbow[0] + Math.cos(ang2) * l2, elbow[1] + Math.sin(ang2) * l2] };
}

// o: { x, y (feet in world), s (world units per SVG unit), armR, spatAng, blink, on(t0), rng, onSpan }
export function drawHero(L, o0) {
  const o = Object.assign({}, DEF, o0);
  o.armL = Object.assign({}, DEF.armL, o0.armL || {}); o.armR = Object.assign({}, DEF.armR, o0.armR || {});
  const s = o.s, X = (x, y) => [o.x + s * (x - 256), o.y + s * (y - 430)];
  const W = P => P.map(([x, y]) => X(x, y));
  const rng = o.rng;
  const wOut = o.wOut || 11, wIn = o.wIn || 7, wFine = o.wFine || 5.5;
  // light-on time of a piece: bottom-up cascade from the turn (the sun fills the figure from the feet)
  const onAt = yS => o.on + o.onSpan * Math.max(0, Math.min(1, (430 - yS) / 400));
  const parts = [];                   // every outline (world polygons) for the junction search: [poly, cameW]
  const piece = (Pw, hex, op = {}) => {
    const path = op.path || polyPath(Pw);
    const col = Array.isArray(hex) ? hexRGB(hex[Math.floor(rng() * hex.length)]) : jitter(hex, rng(), op.jit == null ? 0.05 : op.jit);
    const cS = op.cS || [0, 0];
    L.clearLead(path, { clip: op.clip });
    L.piece(path, col, { on: op.on != null ? op.on : onAt(op.yS != null ? op.yS : 300), rnd: rng(), type: op.type || TYPE.cathedral, clip: op.clip, bleed: 2 });
    if (op.came !== false) L.came(path, op.w || wIn, { clip: op.cameClip });
    if (Pw && op.junc !== false) parts.push(Pw);
    return path;
  };
  const paint = (path, a, op) => L.paint(path, a, 0, op);

  // ---- props behind the hands: spatula (right), scroll (left) ----
  const aR = armPts(o.armR, 'R'), aL = armPts(o.armL, 'L');
  const rotP = (P, c, a) => P.map(([x, y]) => { const dx = x, dy = y; return [c[0] + dx * Math.cos(a) - dy * Math.sin(a), c[1] + dx * Math.sin(a) + dy * Math.cos(a)]; });
  {
    const hand = aR.hand, a = o.spatAng;
    const handle = rotP(rrectPts(-6.5, -98, 13, 106, 5), hand, a);
    piece(W(handle), HC.wood, { yS: hand[1], type: TYPE.streaky, w: wIn });
    const head = rotP([[-26, -96], [26, -96], [30, -146], [-30, -146]], hand, a);
    const hp = piece(W(head), HC.metal, { yS: hand[1] - 120, type: TYPE.seedy, w: wIn });
    const slots = new Path2D();
    for (const sx of [-12, 0, 12]) { const [p, q] = rotP([[sx, -106], [sx * 1.06, -136]], hand, a); const P1 = X(...p), Q1 = X(...q); slots.moveTo(...P1); slots.lineTo(...Q1); }
    L.came(slots, wFine, { clip: hp });
  }
  {
    const hand = aL.hand, a = -0.12, Wd = 82, H = 92, x0 = -Wd + 8, y0 = -H / 2 - 4;
    const body = rotP(rrectPts(x0, y0, Wd, H, 3), hand, a);
    const bp = piece(W(body), HC.parch, { yS: hand[1], type: TYPE.opal });
    for (const yy of [y0, y0 + H]) piece(W(rotP(rrectPts(x0 - 6, yy - 7, Wd + 12, 14, 7), hand, a)), HC.roll, { yS: hand[1], type: TYPE.streaky });
    // grisaille text lines on the parchment
    const txt = ['# prompt', '$ AI', '> hello'];
    const ctx = L.cx.paint;
    ctx.save();
    const [tx, ty] = X(...rotP([[x0 + 9, y0 + 27]], hand, a)[0]);
    ctx.translate(tx, ty); ctx.rotate(a); ctx.scale(s, s);
    ctx.font = "15px 'CodeB'"; ctx.fillStyle = 'rgb(235,0,0)';
    txt.forEach((t, i) => ctx.fillText(t, 0, i * 21));
    ctx.restore();
    void bp;
  }

  // ---- legs and feet ----
  for (const side of [-1, 1]) {
    const lift = side < 0 ? o.legs[0] : o.legs[1];
    const top = [256 + side * 30, 430 - 40], foot = [256 + side * 37, 430 - 8 - lift];
    piece(W(tube(spline3([top, [256 + side * 34, 430 - 22 - lift * 0.5], foot], 4), 9)), HC.leg, { yS: 420, type: TYPE.opal });
    piece(W(ellipsePts(foot[0] + side * 7, foot[1] + 1, 21, 11)), HC.foot, { yS: 425 });
  }

  // ---- body: crisp ring in 8 sectors, egg white, toga, badge ----
  const outerS = flatten(svgCmds(D_OUTER), 3)[0], innerS = flatten(svgCmds(D_INNER), 3)[0];
  const outer = W(outerS), inner = W(innerS);
  const ring = new Path2D(); ring.addPath(polyPath(outer)); ring.addPath(polyPath(inner));
  const ctr = [256, 262];
  const angs = [-2.55, -1.75, -1.05, -0.35, 0.45, 1.25, 2.0, 2.7];
  angs.forEach((a0, k) => {
    const a1 = angs[(k + 1) % angs.length] + (k === angs.length - 1 ? Math.PI * 2 : 0);
    const wedge = W([ctr, [ctr[0] + Math.cos(a0) * 600, ctr[1] + Math.sin(a0) * 600], [ctr[0] + Math.cos((a0 + a1) / 2) * 600, ctr[1] + Math.sin((a0 + a1) / 2) * 600], [ctr[0] + Math.cos(a1) * 600, ctr[1] + Math.sin(a1) * 600]]);
    const wp = polyPath(wedge);
    const yS = ctr[1] + Math.sin((a0 + a1) / 2) * 140;
    L.clearLead(ring, { clip: wp, rule: 'evenodd' });
    L.piece(ring, jitter(HC.crisp[k % HC.crisp.length], rng(), 0.04), { on: onAt(yS), rnd: rng(), type: TYPE.streaky, rule: 'evenodd', clip: wp, bleed: 2 });
  });
  // radial cuts of the ring
  const cuts = new Path2D();
  for (const a of angs) { const p = rayHit(innerS, ctr, a), q = rayHit(outerS, ctr, a); if (p && q) { cuts.moveTo(...X(...p)); cuts.lineTo(...X(...q)); L.addJunction(...X(...p), wIn * 0.95); L.addJunction(...X(...q), wOut * 0.9); } }
  L.came(cuts, wIn);
  L.came(polyPath(outer), wOut);
  L.came(polyPath(inner), wIn);
  parts.push(outer, inner);

  // egg white: two pieces split by the glasses line (temples + lenses + bridge); shading = soft grisaille wash
  const innerP = polyPath(inner);
  const eyeY = 197;
  const faceSplit = W([[120, eyeY - 14], [400, eyeY - 14], [400, 600], [120, 600]]);
  piece(inner, HC.white, { yS: 160, type: TYPE.opal, path: innerP, came: false, junc: false });
  piece(inner, HC.white, { yS: 260, type: TYPE.opal, path: innerP, clip: polyPath(faceSplit), came: false, junc: false });
  L.came(innerP, wIn);
  // modelling: shadow crescent on the right/bottom of the white, painted (grisaille wash)
  {
    const ctx = L.cx.paint; ctx.save(); ctx.clip(innerP);
    const [gx, gy] = X(222, 222), g = ctx.createRadialGradient(gx, gy, s * 60, gx, gy, s * 150);
    g.addColorStop(0, 'rgba(0,0,0,0)'); g.addColorStop(0.55, 'rgba(60,0,0,0.0)'); g.addColorStop(1, 'rgba(78,0,0,1)');
    ctx.globalCompositeOperation = 'lighten'; ctx.fillStyle = g; ctx.fill(innerP); ctx.restore();
  }

  // toga: two pieces split by the sash, gold trim band on top, folds as fine cames, greek key in paint
  const togaW = W(flatten(svgCmds(D_TOGA), 3)[0]);
  const togaP = polyPath(togaW);
  piece(togaW, HC.toga, { yS: 340, type: TYPE.opal, path: togaP });
  const sashS = flatten(svgCmds(D_SASH), 3)[0];
  const lowerLeft = W([[176, 380], ...sashS.slice().reverse(), [300, 296], [120, 296], [120, 420], [176, 420]]);
  piece(togaW, HC.togaShade, { yS: 370, type: TYPE.opal, path: togaP, clip: polyPath(lowerLeft), came: false, junc: false });
  L.came(linePath(W(sashS)), wIn, { clip: togaP });
  const trimS = flatten(svgCmds(D_TRIM), 3)[0];
  const trimBand = W(tube(trimS, 6.5));
  piece(trimBand, HC.trim, { yS: 300, type: TYPE.streaky, w: wIn, clip: togaP, cameClip: togaP });
  const folds = new Path2D();
  for (const [x0, x1] of [[204, 202], [284, 286], [324, 322]]) { const P = W(spline3([[x0, 316], [x0 + 5, 346], [x1, 382]], 6)); folds.moveTo(...P[0]); P.slice(1).forEach(p => folds.lineTo(...p)); }
  L.came(folds, wFine, { clip: togaP });
  for (let k = 0; k < 8; k++) {
    const x0 = 182 + k * 19, key = W([[x0, 384], [x0 + 6, 384], [x0 + 6, 378], [x0 + 3, 378], [x0 + 3, 382], [x0 + 7, 382]]);
    paint(linePath(key), 0.85, { stroke: 1.8 * s });
  }
  // badge: cobalt square with a white H (flashed glass abraded: white glass, no came inside)
  const badge = W(rrectPts(237, 318, 38, 38, 8));
  piece(badge, HC.badge, { yS: 336, w: wIn });
  for (const [a, b] of [[[247, 326], [247, 348]], [[265, 326], [265, 348]], [[247, 337], [265, 337]]]) {
    const bar = W(tube([a, b], 3.4));
    L.piece(polyPath(bar), hexRGB(HC.hbar), { on: onAt(336), rnd: 0.5, type: TYPE.opal });
  }

  // blush: two pink pieces
  for (const bx of [181, 331]) piece(W(ellipsePts(bx, 252, 17, 9.5, 32)), HC.blush, { yS: 252, w: wFine });

  // eyes: yolk + clear lens ring inside a thick came ring (the glasses); pupils painted, a scratched highlight
  for (const ex of [213, 299]) {
    const lensP = W(ellipsePts(ex, eyeY, 33, 33, 48));
    piece(lensP, HC.lens, { yS: eyeY, type: TYPE.seedy, w: 15 });
    const bl = Math.max(0, Math.min(1, o.blink));
    const yolkP = W(ellipsePts(ex, eyeY + 2 * bl, 22, 22 * (1 - bl * 0.85), 40));
    piece(yolkP, HC.yolk, { yS: eyeY, w: wIn });
    if (bl < 0.6) {
      const pu = polyPath(W(ellipsePts(ex + 2, eyeY + 2, 9.5, 9.5, 28)));
      paint(pu, 0.97);
      L.paint(polyPath(W(ellipsePts(ex - 2, eyeY - 3, 3.2, 3.2, 16))), 0.0, 0);   // scratched highlight
    } else {
      paint(linePath(W([[ex - 17, eyeY], [ex, eyeY + 5], [ex + 17, eyeY]])), 0.95, { stroke: 4.2 * s });
    }
  }
  // bridge and temples (cames that split the white into forehead and face)
  const glassesLine = new Path2D();
  const br = W(spline3([[246, eyeY - 4], [256, eyeY - 9], [266, eyeY - 4]], 5));
  glassesLine.moveTo(...br[0]); br.slice(1).forEach(p => glassesLine.lineTo(...p));
  for (const [a, b] of [[[180, eyeY - 6], [150, eyeY - 14]], [[332, eyeY - 6], [362, eyeY - 14]]]) { glassesLine.moveTo(...X(...a)); glassesLine.lineTo(...X(...b)); }
  L.came(glassesLine, 11, { clip: innerP });
  for (const p of [[180, eyeY - 6], [332, eyeY - 6]]) L.addJunction(...X(...p), 7);

  // brows and mouth in paint
  const by = -6 * (o.brow || 0);
  paint(linePath(W(spline3([[196, 160 + by], [213, 152 + by], [230, 158 + by]], 6))), 0.95, { stroke: 5.2 * s });
  paint(linePath(W(spline3([[282, 158 + by], [299, 152 + by], [316, 160 + by]], 6))), 0.95, { stroke: 5.2 * s });
  {
    const m = W(spline3([[228, 262], [256, 279], [284, 262]], 8));
    paint(linePath(m), 0.95, { stroke: 4.4 * s });
  }

  // laurel: bigger leaves (glass needs size), arc in paint, olive piece on top
  {
    const leaves = [[172, 150, -44], [186, 132, -32], [205, 117, -20], [228, 106, -9]];
    leaves.forEach(([x, y, a], i) => {
      for (const side of [1, -1]) {
        const lx = side > 0 ? x : 512 - x, la = (side > 0 ? a : 180 - a) * Math.PI / 180;
        const lf = W(leafPts(lx, y, 17, 8.5, la));
        piece(lf, HC.leaf, { yS: y, w: wFine });
      }
    });
    piece(W(ellipsePts(256, 99, 8, 8, 24)), HC.olive, { yS: 96, w: wFine });
  }
  // airpods
  for (const ax of [156, 356]) piece(W(ellipsePts(ax, 203, 9, 11, 24)), HC.pod, { yS: 203, type: TYPE.opal, w: wFine });

  // ---- arms + hands on top (x1.5 thicker than the pencil hero) ----
  for (const [a, side] of [[aR, 'R'], [aL, 'L']]) {
    const C = spline3([a.shoulder, a.elbow, a.hand], 6);
    piece(W(tube(C, u => 9.5 - u * 1.8)), HC.arm, { yS: a.hand[1], type: TYPE.streaky, w: 8 });
    piece(W(ellipsePts(a.hand[0], a.hand[1], 13, 12.5, 28)), HC.hand, { yS: a.hand[1], w: 8 });
  }

  // solder: every outline crossing another outline is a joint
  const polys = parts.filter(P => P && P.length > 2);
  const bbs = polys.map(P => { let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9; for (const [x, y] of P) { x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y); } return [x0, y0, x1, y1]; });
  for (let i = 0; i < polys.length; i++) for (let j = i + 1; j < polys.length; j++) {
    const A = polys[i], B = polys[j], a0 = bbs[i], b0 = bbs[j];
    if (a0[2] < b0[0] || b0[2] < a0[0] || a0[3] < b0[1] || b0[3] < a0[1]) continue;
    for (let a = 0; a < A.length; a++) for (let b = 0; b < B.length; b++) {
      const Xp = segX(A[a], A[(a + 1) % A.length], B[b], B[(b + 1) % B.length]);
      if (Xp) L.addJunction(Xp[0], Xp[1], wIn * 0.95);
    }
  }
  const n = L.drawJunctions(6);
  return { joints: n, hand: X(...aR.hand), handL: X(...aL.hand), top: X(256, 96) };
}
