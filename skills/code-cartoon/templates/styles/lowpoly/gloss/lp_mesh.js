// lp_mesh.js — low-poly geometry helpers for the «Low-poly» style test (code-cartoon).
// Everything here runs once at load and is deterministic (K.rngOf seeds only, no Math.random).
//  - mosaic(contour, holes, h): a polygon (with holes) -> a conforming mesh of well-shaped triangles with max edge ~h:
//    earcut (exact boundary) -> LEPP longest-edge bisection (Rivara: no T-junctions, so a jittered top face has no
//    cracks) -> Laplacian smoothing + small in-plane jitter of interior vertices (flip-checked).
//  - glyphMosaic(font, ch, size, div, h): a TTF glyph as a polygonal outline (div segments per curve = faceted letter)
//    -> mosaic; wordMosaic lays glyphs out left to right (Manrope advances, no kerning, space x1.4).
//  - flatPart(geo, opts): a three.js primitive -> welded, your-server-jittered, non-indexed triangle soup with one colour per
//    face (flat shading = the facet IS the triangle). Used by the landscape and by the hero rig.
import * as THREE from 'three';
import { mergeVertices } from 'three/addons/utils/BufferGeometryUtils.js';

const { rngOf } = K;

// ---------------------------------------------------------------- polygon -> conforming triangle mosaic
function area2(V, a, b, c) { return (V[b][0] - V[a][0]) * (V[c][1] - V[a][1]) - (V[b][1] - V[a][1]) * (V[c][0] - V[a][0]); }

export function triangulate(contour, holes = []) {
  // contour / holes: arrays of [x, y]; returns { V, T } with every triangle counter-clockwise (y up)
  const c2 = contour.map(p => new THREE.Vector2(p[0], p[1]));
  const h2 = holes.map(h => h.map(p => new THREE.Vector2(p[0], p[1])));
  const faces = THREE.ShapeUtils.triangulateShape(c2, h2);
  const V = contour.concat(...holes).map(p => [p[0], p[1]]);
  const T = faces.map(f => (area2(V, f[0], f[1], f[2]) < 0 ? [f[0], f[2], f[1]] : [f[0], f[1], f[2]]))
    .filter(f => Math.abs(area2(V, f[0], f[1], f[2])) > 1e-12);
  return { V, T };
}

const ek = (a, b) => (a < b ? a * 1048576 + b : b * 1048576 + a);

// LEPP refinement (Rivara): bisect the longest edge of the longest-edge propagation path, so neighbours are split too.
export function leppRefine(V, T, h, maxTris = 20000) {
  const edges = new Map();                     // edge key -> [triangle ids]
  const alive = [];
  const addT = (t, id) => { for (let k = 0; k < 3; k++) { const key = ek(t[k], t[(k + 1) % 3]); const l = edges.get(key); if (l) l.push(id); else edges.set(key, [id]); } };
  const delT = (t, id) => { for (let k = 0; k < 3; k++) { const key = ek(t[k], t[(k + 1) % 3]); const l = edges.get(key); if (l) { const i = l.indexOf(id); if (i >= 0) l.splice(i, 1); } } };
  T.forEach((t, i) => { addT(t, i); alive.push(true); });
  const len2 = (a, b) => (V[a][0] - V[b][0]) ** 2 + (V[a][1] - V[b][1]) ** 2;
  // longest edge with a deterministic tie-break (length, then edge key): the LEPP walk strictly climbs, never cycles
  const longest = t => {
    let best = 0, bl = -1, bk = -1;
    for (let k = 0; k < 3; k++) {
      const l = len2(t[k], t[(k + 1) % 3]), key = ek(t[k], t[(k + 1) % 3]);
      if (l > bl * (1 + 1e-9) + 1e-15 || (Math.abs(l - bl) <= bl * 1e-9 + 1e-15 && key > bk)) { bl = l; best = k; bk = key; }
    }
    return [best, bl];
  };
  const mids = new Map();
  const midOf = (a, b) => { const key = ek(a, b); let m = mids.get(key); if (m == null) { m = V.length; V.push([(V[a][0] + V[b][0]) / 2, (V[a][1] + V[b][1]) / 2]); mids.set(key, m); } return m; };
  const split = (id, a, b) => {                // split triangle id across its edge (a, b), keep orientation
    const t = T[id]; let k = 0; while (!((t[k] === a && t[(k + 1) % 3] === b) || (t[k] === b && t[(k + 1) % 3] === a))) k++;
    const p = t[k], q = t[(k + 1) % 3], r = t[(k + 2) % 3], m = midOf(p, q);
    delT(t, id); alive[id] = false;
    const t1 = [p, m, r], t2 = [m, q, r];
    T.push(t1); alive.push(true); addT(t1, T.length - 1);
    T.push(t2); alive.push(true); addT(t2, T.length - 1);
  };
  const h2 = h * h;
  let guard = 0;
  for (let id = 0; id < T.length && T.length < maxTris; id++) {
    while (alive[id] && longest(T[id])[1] > h2 && guard++ < 200000) {
      // walk the LEPP from id to a terminal edge
      let cur = id, path = 0;
      while (path++ < 64) {
        const [k] = longest(T[cur]), a = T[cur][k], b = T[cur][(k + 1) % 3];
        const nb = (edges.get(ek(a, b)) || []).find(o => o !== cur && alive[o]);
        if (nb == null) { split(cur, a, b); break; }
        const [kn] = longest(T[nb]), an = T[nb][kn], bn = T[nb][(kn + 1) % 3];
        if (ek(an, bn) === ek(a, b)) { split(cur, a, b); split(nb, a, b); break; }
        cur = nb;
      }
    }
  }
  const out = T.filter((t, i) => alive[i]);
  T.length = 0; out.forEach(t => T.push(t));
  return { V, T };
}

function boundarySet(T) {
  const cnt = new Map();
  for (const t of T) for (let k = 0; k < 3; k++) { const key = ek(t[k], t[(k + 1) % 3]); cnt.set(key, (cnt.get(key) || 0) + 1); }
  const B = new Set();
  for (const t of T) for (let k = 0; k < 3; k++) if (cnt.get(ek(t[k], t[(k + 1) % 3])) === 1) { B.add(t[k]); B.add(t[(k + 1) % 3]); }
  return B;
}

function okOrientation(V, T, vi) {
  for (const t of T) if ((t[0] === vi || t[1] === vi || t[2] === vi) && area2(V, t[0], t[1], t[2]) <= 1e-10) return false;
  return true;
}

// Laplacian smoothing + seeded in-plane jitter of interior vertices; every move is undone if it flips a triangle
export function relax(V, T, { iters = 3, jitter = 0.12, h = 1, seed = 'relax' } = {}) {
  const B = boundarySet(T), nb = V.map(() => new Set()), inc = V.map(() => []);
  T.forEach(t => { for (let k = 0; k < 3; k++) { nb[t[k]].add(t[(k + 1) % 3]); nb[t[k]].add(t[(k + 2) % 3]); inc[t[k]].push(t); } });
  const flipFree = vi => inc[vi].every(t => area2(V, t[0], t[1], t[2]) > 1e-10);
  for (let it = 0; it < iters; it++) {
    for (let i = 0; i < V.length; i++) {
      if (B.has(i) || !nb[i].size) continue;
      let sx = 0, sy = 0; nb[i].forEach(j => { sx += V[j][0]; sy += V[j][1]; });
      const old = V[i].slice(); V[i] = [sx / nb[i].size, sy / nb[i].size];
      if (!flipFree(i)) V[i] = old;
    }
  }
  const r = rngOf(seed);
  for (let i = 0; i < V.length; i++) {
    const a = r() * Math.PI * 2, d = r() * jitter * h;            // draw both numbers for every your-server (rule: draw first)
    if (B.has(i) || !nb[i].size) continue;
    const old = V[i].slice(); V[i] = [old[0] + Math.cos(a) * d, old[1] + Math.sin(a) * d];
    if (!flipFree(i)) V[i] = old;
  }
  return { V, T, B };
}

export function mosaic(contour, holes, h, opts = {}) {
  const { V, T } = triangulate(contour, holes);
  leppRefine(V, T, h);
  const r = relax(V, T, Object.assign({ h }, opts));
  return r;
}

// ---------------------------------------------------------------- glyphs
// outline of one glyph as polygons: div = points per curve (2-3 = faceted letters, the low-poly look)
export function glyphPolys(font, ch, size, div) {
  const out = [];
  for (const sh of font.generateShapes(ch, size)) {
    const ex = sh.extractPoints(div);
    const clean = pts => { const a = pts.map(p => [p.x, p.y]); if (a.length > 1 && Math.hypot(a[0][0] - a[a.length - 1][0], a[0][1] - a[a.length - 1][1]) < 1e-9) a.pop(); return a; };
    out.push({ contour: clean(ex.shape), holes: ex.holes.map(clean) });
  }
  return out;
}

// a word as a triangle mosaic: [{ V, T, B, letter }] per polygon, x laid out from 0, baseline y = 0; returns width too
export function wordMosaic(font, str, cap, h, { div = 2, spaceMul = 1.4, seed = 'word', jitter = 0.12, track = 0 } = {}) {
  const capRatio = (() => { const p = glyphPolys(font, 'Н', 1, 4)[0].contour; return Math.max(...p.map(q => q[1])); })();
  const size = cap / capRatio, scale = size / font.data.resolution;
  let x = 0, li = 0;
  const parts = [], letters = [];
  for (const ch of str) {
    const gl = font.data.glyphs[ch];
    if (!gl) { console.error('glyph missing in the font: ' + ch); continue; }
    if (ch !== ' ') {
      const polys = glyphPolys(font, ch, size, div);
      let minx = 1e9, maxx = -1e9;
      polys.forEach((p, pi) => {
        const m = mosaic(p.contour, p.holes, h, { seed: seed + ch + li + '_' + pi, jitter });
        m.V.forEach(v => { v[0] += x; minx = Math.min(minx, v[0]); maxx = Math.max(maxx, v[0]); });
        parts.push(Object.assign(m, { letter: li }));
      });
      letters.push({ ch, i: li, x0: minx, x1: maxx });
      li++;
    }
    x += gl.ha * scale * (ch === ' ' ? spaceMul : 1) + track * cap;
  }
  return { parts, letters, width: x - track * cap, cap, size };
}

// ---------------------------------------------------------------- primitives -> flat-shaded low-poly parts
// geo: any BufferGeometry. Welds vertices (so a jitter never opens cracks), jitters them with a seed, drops degenerate
// triangles and returns { pos: Float32Array (non-indexed, 9 floats per triangle), col: Float32Array (9 per triangle),
// n: triangle count }. colorFn(centroid: Vector3, normal: Vector3, index) -> THREE.Color (linear) per face.
const _a = new THREE.Vector3(), _b = new THREE.Vector3(), _c = new THREE.Vector3(), _n = new THREE.Vector3(), _m = new THREE.Vector3();
export function flatPart(geo, { jitter = 0, seed = 'part', color = '#ffffff', colorFn = null, jitterFn = null } = {}) {
  let g = geo.index ? geo.toNonIndexed() : geo.clone();
  for (const k of Object.keys(g.attributes)) if (k !== 'position') g.deleteAttribute(k);
  g = mergeVertices(g, 1e-5);
  const P = g.attributes.position, idx = g.index.array;
  const r = rngOf(seed);
  for (let i = 0; i < P.count; i++) {
    const dx = (r() * 2 - 1), dy = (r() * 2 - 1), dz = (r() * 2 - 1);
    if (jitterFn) { const d = jitterFn(P.getX(i), P.getY(i), P.getZ(i), [dx, dy, dz]); P.setXYZ(i, P.getX(i) + d[0], P.getY(i) + d[1], P.getZ(i) + d[2]); }
    else if (jitter) P.setXYZ(i, P.getX(i) + dx * jitter, P.getY(i) + dy * jitter, P.getZ(i) + dz * jitter);
  }
  const base = new THREE.Color(color);
  const pos = [], col = [];
  for (let f = 0; f < idx.length; f += 3) {
    _a.fromBufferAttribute(P, idx[f]); _b.fromBufferAttribute(P, idx[f + 1]); _c.fromBufferAttribute(P, idx[f + 2]);
    _n.subVectors(_c, _b).cross(_m.subVectors(_a, _b));
    if (_n.length() < 1e-9) continue;                        // welded pole / seam: zero area
    _n.normalize();
    const cen = new THREE.Vector3().addVectors(_a, _b).add(_c).multiplyScalar(1 / 3);
    const c = colorFn ? colorFn(cen, _n.clone(), f / 3) : base;
    pos.push(_a.x, _a.y, _a.z, _b.x, _b.y, _b.z, _c.x, _c.y, _c.z);
    for (let k = 0; k < 3; k++) col.push(c.r, c.g, c.b);
  }
  return { pos: new Float32Array(pos), col: new Float32Array(col), n: pos.length / 9 };
}

// a flat part as a renderable mesh (static scenery)
export function partMesh(part, mat) {
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(part.pos, 3));
  g.setAttribute('color', new THREE.BufferAttribute(part.col, 3));
  g.computeVertexNormals();                                   // non-indexed -> face normals (shadows, bounding)
  g.computeBoundingSphere();
  return new THREE.Mesh(g, mat);
}

// merge several flat parts (with optional per-part matrices) into one
export function mergeParts(list) {
  let n = 0; list.forEach(([p]) => (n += p.pos.length));
  const pos = new Float32Array(n), col = new Float32Array(n);
  let o = 0;
  const v = new THREE.Vector3();
  for (const [p, m] of list) {
    for (let i = 0; i < p.pos.length; i += 3) {
      v.set(p.pos[i], p.pos[i + 1], p.pos[i + 2]); if (m) v.applyMatrix4(m);
      pos[o + i] = v.x; pos[o + i + 1] = v.y; pos[o + i + 2] = v.z;
    }
    col.set(p.col, o); o += p.pos.length;
  }
  return { pos, col, n: n / 9 };
}

export const hexLin = h => new THREE.Color(h);              // hex (sRGB) -> linear working colour
