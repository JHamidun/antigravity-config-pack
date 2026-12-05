// glass2d.js — stained-glass layer painter of the «Витраж» style (ES module, 2D canvas, SOFTWARE raster).
// A window is drawn once (per worker) into four data canvases in window space; the WebGL page lights them every frame:
//   pane  RGB = glass colour (sRGB)                       -> the shader linearises it and raises it to the density
//   info  R = on-code (0 = always lit, 1..251 = lit from (R-1)/25 s), G = per-piece random, B = type*64 + glow*32 + 8
//   lead  R = came coverage (antialiased), G = came height (rounded profile, max-blended), B = solder joint coverage
//   paint R = grisaille paint opacity, G = reveal group (0 = static paint, CODE / BRAND = holes revealed by the timeline)
// Canvases are created with willReadFrequently:true: Chromium then rasterises them on the CPU, the same way in every
// launch (a GPU-rasterised canvas can differ by a level between browser launches = between render workers; techno kit).
// World units in, texels out: every context carries setTransform(S, 0, 0, S, -x0*S, -y0*S).

export const TYPE = { cathedral: 0, opal: 1, seedy: 2, streaky: 3 };
export const GROUP = { none: 0, CODE: 100, BRAND: 200 };

export function hexRGB(h) {
  const v = parseInt(h.replace('#', ''), 16);
  return [(v >> 16) & 255, (v >> 8) & 255, v & 255];
}
export const rgbStr = (c, a = 1) => (a >= 1 ? `rgb(${c[0] | 0},${c[1] | 0},${c[2] | 0})` : `rgba(${c[0] | 0},${c[1] | 0},${c[2] | 0},${a})`);
export function mixHex(a, b, k) { const A = hexRGB(a), B = hexRGB(b); return A.map((v, i) => Math.round(v + (B[i] - v) * k)); }
// small deterministic hue/value jitter of a glass colour (every piece of a sheet is a little different)
export function jitter(hex, r, amt = 0.08) {
  const c = hexRGB(hex), k = 1 + (r - 0.5) * 2 * amt;
  return c.map(v => Math.max(0, Math.min(255, Math.round(v * k))));
}

export function makeCanvas(w, h) {
  const c = document.createElement('canvas');
  c.width = w; c.height = h;
  const x = c.getContext('2d', { willReadFrequently: true });
  return [c, x];
}

export const onCode = t => (t == null || t <= 0 ? 0 : Math.max(1, Math.min(251, Math.round(t * 25) + 1)));

export class Layers {
  // rect in world units, S texels per unit; transparent = an insert (hero): alpha = coverage, outside stays empty
  constructor({ x0, y0, x1, y1, S, transparent = false, name = 'layers' }) {
    Object.assign(this, { x0, y0, x1, y1, S, transparent, name });
    this.W = Math.ceil((x1 - x0) * S); this.H = Math.ceil((y1 - y0) * S);
    this.cv = {}; this.cx = {};
    for (const k of ['pane', 'info', 'lead', 'paint']) {
      const [c, x] = makeCanvas(this.W, this.H);
      if (!transparent) { x.fillStyle = k === 'info' ? 'rgb(0,0,8)' : '#000'; x.fillRect(0, 0, this.W, this.H); }
      x.setTransform(S, 0, 0, S, -x0 * S, -y0 * S);
      x.lineJoin = 'round'; x.lineCap = 'round';
      this.cv[k] = c; this.cx[k] = x;
    }
    this.junctions = [];
  }
  // a glass piece: path (Path2D in world units), colour [r,g,b], o: {on (s), rnd 0..1, type, glow, clip}
  piece(path, col, o = {}) {
    const { pane, info } = this.cx;
    const on = onCode(o.on), rnd = Math.round((o.rnd == null ? 0.5 : o.rnd) * 255), B = (o.type || 0) * 64 + (o.glow ? 32 : 0) + 8;
    for (const [x, style] of [[pane, rgbStr(col)], [info, `rgb(${on},${rnd},${B})`]]) {
      x.save();
      if (o.clip) x.clip(o.clip, o.clipRule || 'nonzero');
      x.fillStyle = style; x.fill(path, o.rule || 'nonzero');
      if (o.bleed) { x.lineWidth = o.bleed; x.strokeStyle = style; x.stroke(path); }   // overfill under the came
      x.restore();
    }
  }
  // a came along a path: coverage (full width) + rounded height profile (concentric strokes, max-blended)
  came(path, w, o = {}) {
    const { lead } = this.cx;
    lead.save();
    if (o.clip) lead.clip(o.clip, o.clipRule || 'nonzero');
    lead.globalCompositeOperation = 'lighten';
    lead.lineWidth = w; lead.strokeStyle = 'rgb(255,0,0)'; lead.stroke(path);
    const N = 7;
    for (let i = 0; i < N; i++) {
      const k = 1 - i / N;                              // 1 .. 0.14 of the width
      const h = Math.pow(Math.sqrt(1 - k * k * 0.96), 0.85);
      lead.lineWidth = w * k; lead.strokeStyle = `rgb(0,${Math.round(40 + 215 * h)},0)`; lead.stroke(path);
    }
    lead.restore();
  }
  // solder joint: a flattened blob a bit wider than the came
  solder(x, y, r) {
    const { lead } = this.cx;
    lead.save(); lead.globalCompositeOperation = 'lighten';
    const g = lead.createRadialGradient(x, y, 0, x, y, r);
    g.addColorStop(0, 'rgb(255,255,255)'); g.addColorStop(0.55, 'rgb(255,235,255)'); g.addColorStop(0.82, 'rgb(255,150,220)'); g.addColorStop(1, 'rgb(0,0,0)');
    lead.fillStyle = g; lead.beginPath(); lead.arc(x, y, r, 0, Math.PI * 2); lead.fill();
    lead.restore();
  }
  // grisaille paint: opacity a (0..1) in R, group in G; 'holes' = a = 0 with the same group (letters scratched out)
  paint(path, a, group = 0, o = {}) {
    const { paint } = this.cx;
    paint.save();
    if (o.clip) paint.clip(o.clip);
    paint.globalCompositeOperation = o.op || 'source-over';
    paint.fillStyle = `rgb(${Math.round(a * 255)},${group},0)`;
    if (o.stroke) { paint.lineWidth = o.stroke; paint.strokeStyle = paint.fillStyle; paint.stroke(path); }
    else paint.fill(path, o.rule || 'nonzero');
    paint.restore();
  }
  // soft paint wash (modelling shadow) with a gradient style built by the caller in world units
  paintWash(path, style, o = {}) {
    const { paint } = this.cx;
    paint.save(); if (o.clip) paint.clip(o.clip);
    paint.globalCompositeOperation = 'lighten'; paint.fillStyle = style; paint.fill(path); paint.restore();
  }
  // glass tiles the plane: a new piece removes every came under it (the half of a neighbour's came that falls inside it
  // comes back with this piece's own outline came, drawn right after)
  clearLead(path, o = {}) {
    const { lead } = this.cx;
    lead.save();
    if (o.clip) lead.clip(o.clip);
    if (this.transparent) { lead.globalCompositeOperation = 'destination-out'; lead.fillStyle = '#fff'; }
    else { lead.globalCompositeOperation = 'source-over'; lead.fillStyle = '#000'; }
    lead.fill(path, o.rule || 'nonzero');
    lead.restore();
  }
  addJunction(x, y, r) { this.junctions.push([x, y, r]); }
  drawJunctions(minDist = 6) {
    // merge close junctions (shared vertices appear once per cell), then draw
    const out = [];
    for (const j of this.junctions) {
      const f = out.find(o => Math.hypot(o[0] - j[0], o[1] - j[1]) < minDist);
      if (f) { f[2] = Math.max(f[2], j[2]); continue; }
      out.push(j.slice());
    }
    for (const [x, y, r] of out) this.solder(x, y, r);
    return out.length;
  }
}

// ---------------- geometry helpers ----------------
export const polyPath = (P, close = true) => { const p = new Path2D(); P.forEach(([x, y], i) => (i ? p.lineTo(x, y) : p.moveTo(x, y))); if (close) p.closePath(); return p; };
export const linePath = P => polyPath(P, false);
export function polyArea(P) { let a = 0; for (let i = 0; i < P.length; i++) { const p = P[i], q = P[(i + 1) % P.length]; a += p[0] * q[1] - q[0] * p[1]; } return a / 2; }
export function centroid(P) {
  let a = 0, cx = 0, cy = 0;
  for (let i = 0; i < P.length; i++) { const p = P[i], q = P[(i + 1) % P.length], f = p[0] * q[1] - q[0] * p[1]; a += f; cx += (p[0] + q[0]) * f; cy += (p[1] + q[1]) * f; }
  if (Math.abs(a) < 1e-9) { const s = P.reduce((s, p) => [s[0] + p[0], s[1] + p[1]], [0, 0]); return [s[0] / P.length, s[1] / P.length]; }
  return [cx / (3 * a), cy / (3 * a)];
}
export function bboxOf(P) { let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9; for (const [x, y] of P) { x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y); } return [x0, y0, x1, y1]; }
// point in polygon set (even-odd over all contours)
export function inside(contours, x, y) {
  let c = false;
  for (const P of contours) for (let i = 0, j = P.length - 1; i < P.length; j = i++) {
    const a = P[i], b = P[j];
    if ((a[1] > y) !== (b[1] > y) && x < (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) + a[0]) c = !c;
  }
  return c;
}
// segment intersection point or null
export function segX(p1, p2, p3, p4) {
  const d = (p2[0] - p1[0]) * (p4[1] - p3[1]) - (p2[1] - p1[1]) * (p4[0] - p3[0]);
  if (Math.abs(d) < 1e-12) return null;
  const u = ((p3[0] - p1[0]) * (p4[1] - p3[1]) - (p3[1] - p1[1]) * (p4[0] - p3[0])) / d;
  const v = ((p3[0] - p1[0]) * (p2[1] - p1[1]) - (p3[1] - p1[1]) * (p2[0] - p1[0])) / d;
  return u >= 0 && u <= 1 && v >= 0 && v <= 1 ? [p1[0] + u * (p2[0] - p1[0]), p1[1] + u * (p2[1] - p1[1])] : null;
}
// keep the part of polygon P where a*x + b*y <= c (Sutherland–Hodgman against one half-plane)
export function clipHalf(P, a, b, c) {
  const out = [];
  for (let i = 0; i < P.length; i++) {
    const p = P[i], q = P[(i + 1) % P.length];
    const dp = a * p[0] + b * p[1] - c, dq = a * q[0] + b * q[1] - c;
    if (dp <= 0) out.push(p);
    if ((dp <= 0) !== (dq <= 0)) { const k = dp / (dp - dq); out.push([p[0] + (q[0] - p[0]) * k, p[1] + (q[1] - p[1]) * k]); }
  }
  return out;
}
// Voronoi cells of seeds inside the rectangle R = [x0,y0,x1,y1] (half-plane intersection, neighbours within nr)
export function voronoi(seeds, R, nr = 1e9) {
  const box = [[R[0], R[1]], [R[2], R[1]], [R[2], R[3]], [R[0], R[3]]];
  return seeds.map((p, i) => {
    let P = box;
    for (let j = 0; j < seeds.length && P.length; j++) {
      if (j === i) continue;
      const q = seeds[j];
      if (Math.abs(q[0] - p[0]) > nr || Math.abs(q[1] - p[1]) > nr) continue;
      P = clipHalf(P, 2 * (q[0] - p[0]), 2 * (q[1] - p[1]), q[0] * q[0] + q[1] * q[1] - p[0] * p[0] - p[1] * p[1]);
    }
    return { i, seed: p, poly: P };
  });
}
// polyline/contour flattening of an SVG-ish command list (opentype Path.commands or our M/L/Q/C/Z)
export function flatten(cmds, step = 6) {
  const out = []; let cur = null, start = null, P = [];
  const push = pt => { P.push(pt); cur = pt; };
  for (const c of cmds) {
    if (c.type === 'M') { if (P.length > 1) out.push(P); P = []; start = [c.x, c.y]; push(start); }
    else if (c.type === 'L') push([c.x, c.y]);
    else if (c.type === 'Q') {
      const p0 = cur, n = Math.max(2, Math.ceil(Math.hypot(c.x - p0[0], c.y - p0[1]) / step));
      for (let k = 1; k <= n; k++) { const t = k / n, u = 1 - t; push([u * u * p0[0] + 2 * u * t * c.x1 + t * t * c.x, u * u * p0[1] + 2 * u * t * c.y1 + t * t * c.y]); }
    } else if (c.type === 'C') {
      const p0 = cur, n = Math.max(3, Math.ceil(Math.hypot(c.x - p0[0], c.y - p0[1]) / step));
      for (let k = 1; k <= n; k++) {
        const t = k / n, u = 1 - t;
        push([u * u * u * p0[0] + 3 * u * u * t * c.x1 + 3 * u * t * t * c.x2 + t * t * t * c.x, u * u * u * p0[1] + 3 * u * u * t * c.y1 + 3 * u * t * t * c.y2 + t * t * t * c.y]);
      }
    } else if (c.type === 'Z') { if (P.length > 1) out.push(P); P = []; cur = start; }
  }
  if (P.length > 1) out.push(P);
  return out.map(Q => (Q.length > 2 && Math.hypot(Q[0][0] - Q[Q.length - 1][0], Q[0][1] - Q[Q.length - 1][1]) < 0.01 ? Q.slice(0, -1) : Q));
}
// tiny SVG path parser for M/L/Q/C/Z (absolute) — the hero paths of hero_egg.js use only M, Q, Z
export function svgCmds(d) {
  const tok = d.match(/[MLQCZ]|-?\d*\.?\d+(?:e-?\d+)?/gi), cmds = [];
  let i = 0;
  while (i < tok.length) {
    const t = tok[i++].toUpperCase(), n = () => parseFloat(tok[i++]);
    if (t === 'M') cmds.push({ type: 'M', x: n(), y: n() });
    else if (t === 'L') cmds.push({ type: 'L', x: n(), y: n() });
    else if (t === 'Q') { const x1 = n(), y1 = n(); cmds.push({ type: 'Q', x1, y1, x: n(), y: n() }); }
    else if (t === 'C') { const x1 = n(), y1 = n(), x2 = n(), y2 = n(); cmds.push({ type: 'C', x1, y1, x2, y2, x: n(), y: n() }); }
    else if (t === 'Z') cmds.push({ type: 'Z' });
  }
  return cmds;
}
export function cmdsPath(cmds) {
  const p = new Path2D();
  for (const c of cmds) {
    if (c.type === 'M') p.moveTo(c.x, c.y); else if (c.type === 'L') p.lineTo(c.x, c.y);
    else if (c.type === 'Q') p.quadraticCurveTo(c.x1, c.y1, c.x, c.y);
    else if (c.type === 'C') p.bezierCurveTo(c.x1, c.y1, c.x2, c.y2, c.x, c.y);
    else if (c.type === 'Z') p.closePath();
  }
  return p;
}
export function mapCmds(cmds, f) {
  return cmds.map(c => {
    const o = { type: c.type };
    if ('x' in c) [o.x, o.y] = f(c.x, c.y);
    if ('x1' in c) [o.x1, o.y1] = f(c.x1, c.y1);
    if ('x2' in c) [o.x2, o.y2] = f(c.x2, c.y2);
    return o;
  });
}
// farthest-point sampling of n seeds among candidate points (deterministic: first = the point nearest the given start)
export function farthest(cands, n, start) {
  if (!cands.length) return [];
  let best = 0, bd = 1e18;
  cands.forEach((p, i) => { const d = (p[0] - start[0]) ** 2 + (p[1] - start[1]) ** 2; if (d < bd) { bd = d; best = i; } });
  const out = [cands[best]], dist = cands.map(p => (p[0] - cands[best][0]) ** 2 + (p[1] - cands[best][1]) ** 2);
  while (out.length < n) {
    let m = -1, mi = -1;
    for (let i = 0; i < cands.length; i++) if (dist[i] > m) { m = dist[i]; mi = i; }
    if (m <= 0) break;
    const p = cands[mi]; out.push(p);
    for (let i = 0; i < cands.length; i++) dist[i] = Math.min(dist[i], (cands[i][0] - p[0]) ** 2 + (cands[i][1] - p[1]) ** 2);
  }
  return out;
}
// interior sample points of a shape (contours, even-odd) on a grid of step g
export function interiorPoints(contours, g) {
  const [x0, y0, x1, y1] = bboxOf(contours.flat());
  const out = [];
  for (let y = y0 + g / 2; y < y1; y += g) for (let x = x0 + g / 2; x < x1; x += g) if (inside(contours, x, y)) out.push([x, y]);
  return out;
}
// distance from a point to the boundary of the contours
export function distToContours(contours, x, y) {
  let m = 1e9;
  for (const P of contours) for (let i = 0; i < P.length; i++) {
    const a = P[i], b = P[(i + 1) % P.length], dx = b[0] - a[0], dy = b[1] - a[1], L = dx * dx + dy * dy || 1;
    const t = Math.max(0, Math.min(1, ((x - a[0]) * dx + (y - a[1]) * dy) / L));
    m = Math.min(m, Math.hypot(x - a[0] - t * dx, y - a[1] - t * dy));
  }
  return m;
}

// ---------------- glass letters: glyph outline + Voronoi cuts into pieces ----------------
// font: opentype.js Font. Returns [{ch, path, contours, bbox, cells:[{poly, path, centroid}], cutSegs, junctions}] in world units.
export function glassText(font, text, x, y, size, o = {}) {
  const paths = font.getPaths(text, x, y, size, { kerning: true });
  const chars = [...text];
  const out = [];
  const area0 = o.pieceArea || 5200, minPieces = o.minPieces || 2, maxPieces = o.maxPieces || 6;
  paths.forEach((gp, gi) => {
    const ch = chars[gi];
    if (!gp.commands.length || ch === ' ') return;
    const contours = flatten(gp.commands, o.flatStep || 3);
    const path = cmdsPath(gp.commands);
    const bb = bboxOf(contours.flat());
    // filled area by even-odd sampling
    const g = o.sampleStep || 5;
    const pts = interiorPoints(contours, g);
    // keep candidate seeds away from the outline: pieces then split strokes across, not along
    const deep = pts.filter(p => distToContours(contours, p[0], p[1]) > (o.seedInset || 7));
    const area = pts.length * g * g;
    const n = Math.max(minPieces, Math.min(maxPieces, Math.round(area / area0)));
    const seeds = farthest(deep.length > n ? deep : pts, n, [bb[0], bb[1]]);
    const R = [bb[0] - 40, bb[1] - 40, bb[2] + 40, bb[3] + 40];
    const cells = voronoi(seeds, R).filter(c => c.poly.length > 2).map(c => ({ poly: c.poly, path: polyPath(c.poly), centroid: c.seed }));
    // cut segments = cell edges strictly inside the bbox (box edges are not cuts); junctions = Voronoi vertices inside the
    // glyph + where cuts cross the outline
    const cutSegs = [], junctions = [];
    const onBox = p => Math.abs(p[0] - R[0]) < 1e-6 || Math.abs(p[0] - R[2]) < 1e-6 || Math.abs(p[1] - R[1]) < 1e-6 || Math.abs(p[1] - R[3]) < 1e-6;
    for (const c of cells) for (let i = 0; i < c.poly.length; i++) {
      const a = c.poly[i], b = c.poly[(i + 1) % c.poly.length];
      if (onBox(a) && onBox(b) && (Math.abs(a[0] - b[0]) < 1e-6 || Math.abs(a[1] - b[1]) < 1e-6)) continue;
      cutSegs.push([a, b]);
      if (!onBox(a) && inside(contours, a[0], a[1])) junctions.push(a);
      for (const P of contours) for (let k = 0; k < P.length; k++) { const X = segX(a, b, P[k], P[(k + 1) % P.length]); if (X) junctions.push(X); }
    }
    out.push({ ch, gi, path, contours, bbox: bb, cells, cutSegs, junctions, adv: gp });
  });
  return out;
}

// draw a glass letter into layers: pieces (colour per piece from pick(k, r)), outline came, cut cames, solder
export function drawGlassLetter(L, gl, o) {
  const rng = o.rng;
  L.clearLead(gl.path);
  gl.cells.forEach((c, k) => {
    const r = rng();
    const col = o.pick(k, r, c);
    L.piece(c.path, col, { on: o.onOf ? o.onOf(k, c) : o.on, rnd: rng(), type: o.type || 0, glow: o.glow, clip: gl.path, bleed: o.bleed });
  });
  const cuts = new Path2D();
  for (const [a, b] of gl.cutSegs) { cuts.moveTo(a[0], a[1]); cuts.lineTo(b[0], b[1]); }
  L.came(cuts, o.cutW || 7, { clip: gl.path });
  L.came(gl.path, o.outlineW || 10);
  for (const j of gl.junctions) L.addJunction(j[0], j[1], (o.cutW || 7) * 0.95);
}
