// paper_engine.js — the cut-paper diorama engine (three.js r181, ES module).
// A piece of paper is a real thin solid: its outline (polygon in world units, y up) is extruded to the card thickness, the
// front cap shows a card texture painted once on a CPU canvas (base colour + fibre tile + print + torn rim), the side faces
// are the paper core colour, so the edges catch the key light. Shadows: one directional key light whose shadow lookup is
// replaced by PCSS (percentage-closer soft shadows): a blocker search gives the distance to the occluder, and the penumbra
// grows with it — a puppet arm 3 px above the body casts a crisp shadow, a layer 2 units in front casts a soft one.
// Determinism: all canvases are created with willReadFrequently (software raster in Chromium: GPU raster of 2D canvases
// differs between browser launches — see the techno kit README); every random number comes from K.rngOf(seed).
import * as THREE from 'three';

const { clamp, lerp, rngOf } = K;

// ======================================================================================================================
// PCSS: contact-hardening soft shadows for the directional light. Patches ShaderChunk.shadowmap_pars_fragment of r181
// (sampler2D + unpackRGBAToDepth, getShadow(...) with `if ( frustumTest ) {`): call before any material compiles.
// D = shadow camera far - near, W = its width (= height), tanTheta = tan(angular radius of the light),
// searchGap = largest occluder distance the blocker search sees (world units), maxPen = penumbra radius cap (world units).
// ======================================================================================================================
export function installPCSS({ D, W, tanTheta, mapSize, searchGap = 3.5, maxPen = 0.45, minTexels = 1.3, nSearch = 24, nPCF = 52 }) {
  const f = v => v.toFixed(7);
  const fn = `
#define PCSS_K ${f(D * tanTheta / W)}
#define PCSS_S ${f(searchGap * tanTheta / W)}
#define PCSS_MIN ${f(minTexels / mapSize)}
#define PCSS_MAX ${f(maxPen / W)}
#define PCSS_NS ${nSearch}
#define PCSS_NP ${nPCF}
float pcssHash( vec2 p ) { vec3 p3 = fract( vec3( p.xyx ) * 0.1031 ); p3 += dot( p3, p3.yzx + 33.33 ); return fract( ( p3.x + p3.y ) * p3.z ); }
vec2 pcssVogel( int i, int n, float phi ) { float r = sqrt( ( float( i ) + 0.5 ) / float( n ) ); float a = float( i ) * 2.3999632 + phi; return r * vec2( cos( a ), sin( a ) ); }
float pcssShadow( sampler2D sm, vec2 mapSize, vec4 sc ) {
	float phi = 6.2831853 * pcssHash( floor( sc.xy * mapSize ) );   // rotation anchored to the light texel grid (moves with the world)
	float zr = sc.z, sum = 0.0, cnt = 0.0;
	for ( int i = 0; i < PCSS_NS; i ++ ) {                         // textureLod: no derivatives inside loops (X3595)
		float d = unpackRGBAToDepth( textureLod( sm, sc.xy + pcssVogel( i, PCSS_NS, phi ) * PCSS_S, 0.0 ) );
		if ( d < zr ) { sum += d; cnt += 1.0; }
	}
	if ( cnt < 0.5 ) return 1.0;
	float r = clamp( ( zr - sum / cnt ) * PCSS_K, PCSS_MIN, PCSS_MAX );
	float lit = 0.0;
	for ( int i = 0; i < PCSS_NP; i ++ ) lit += step( zr, unpackRGBAToDepth( textureLod( sm, sc.xy + pcssVogel( i, PCSS_NP, phi + 1.7 ) * r, 0.0 ) ) );
	return lit / float( PCSS_NP );
}
`;
  let ch = THREE.ShaderChunk.shadowmap_pars_fragment;
  const a = 'float getShadow(', b = 'if ( frustumTest ) {';
  if (ch.indexOf(a) < 0 || ch.indexOf(b) < 0) throw new Error('PCSS: shadowmap_pars_fragment of this three.js has no getShadow/frustumTest anchors');
  ch = ch.replace(a, fn + a);
  ch = ch.replace(b, b + '\n\t\t\treturn mix( 1.0, pcssShadow( shadowMap, shadowMapSize, shadowCoord ), shadowIntensity );');
  THREE.ShaderChunk.shadowmap_pars_fragment = ch;
}

// ======================================================================================================================
// canvases, noise, fibre tile
// ======================================================================================================================
export function cpuCanvas(w, h) {
  const c = document.createElement('canvas'); c.width = Math.max(1, Math.round(w)); c.height = Math.max(1, Math.round(h));
  return { c, x: c.getContext('2d', { willReadFrequently: true }) };
}
// periodic value noise on an n x n grid of size cells -> Float32Array size*size in -1..1 (bicubic-smooth, tileable)
function periodicNoise(size, cells, r) {
  const g = new Float32Array(cells * cells);
  for (let i = 0; i < g.length; i++) g[i] = r() * 2 - 1;
  const out = new Float32Array(size * size), s = cells / size;
  const sm = k => k * k * (3 - 2 * k);
  for (let y = 0; y < size; y++) {
    const fy = y * s, y0 = Math.floor(fy), ty = sm(fy - y0), ya = y0 % cells, yb = (y0 + 1) % cells;
    for (let x = 0; x < size; x++) {
      const fx = x * s, x0 = Math.floor(fx), tx = sm(fx - x0), xa = x0 % cells, xb = (x0 + 1) % cells;
      const v0 = lerp(g[ya * cells + xa], g[ya * cells + xb], tx), v1 = lerp(g[yb * cells + xa], g[yb * cells + xb], tx);
      out[y * size + x] = lerp(v0, v1, ty);
    }
  }
  return out;
}
// fibre tile: grey 128 = neutral for 'soft-light'; cloudy mottling + grain + short curved fibres, wraps seamlessly
export function makeFibreTile(size = 512, seed = 'fibre') {
  const { c, x } = cpuCanvas(size, size), r = rngOf('fibretile', seed);
  const n1 = periodicNoise(size, 8, r), n2 = periodicNoise(size, 24, r), n3 = periodicNoise(size, 64, r);
  const img = x.createImageData(size, size);
  for (let i = 0; i < size * size; i++) {
    const v = 128 + 13 * n1[i] + 9 * n2[i] + 6 * n3[i] + (r() - 0.5) * 10;
    img.data[i * 4] = img.data[i * 4 + 1] = img.data[i * 4 + 2] = clamp(Math.round(v), 0, 255); img.data[i * 4 + 3] = 255;
  }
  x.putImageData(img, 0, 0);
  x.lineCap = 'round';
  const F = [];                                       // all random numbers first, then draw (grabla 6 of the skill)
  for (let i = 0; i < 1500; i++) F.push([r(), r(), r(), r(), r(), r(), r()]);
  for (const [a, b, cc, d, e, g, h] of F) {
    const len = 5 + cc * 26, ang = d * Math.PI * 2, bend = (e - 0.5) * 0.9, light = g < 0.62;
    const x0 = a * size, y0 = b * size;
    const x1 = x0 + Math.cos(ang) * len, y1 = y0 + Math.sin(ang) * len;
    const mx = (x0 + x1) / 2 - Math.sin(ang) * len * bend * 0.3, my = (y0 + y1) / 2 + Math.cos(ang) * len * bend * 0.3;
    x.strokeStyle = light ? `rgba(255,255,255,${0.14 + h * 0.2})` : `rgba(0,0,0,${0.07 + h * 0.1})`;
    x.lineWidth = 0.5 + h * 1.0;
    for (const ox of [-size, 0, size]) for (const oy of [-size, 0, size]) {
      if (Math.max(x0, x1) + ox < -2 || Math.min(x0, x1) + ox > size + 2 || Math.max(y0, y1) + oy < -2 || Math.min(y0, y1) + oy > size + 2) continue;
      x.beginPath(); x.moveTo(x0 + ox, y0 + oy); x.quadraticCurveTo(mx + ox, my + oy, x1 + ox, y1 + oy); x.stroke();
    }
  }
  return c;
}

// ======================================================================================================================
// polygons: resample, loop noise, deckled (torn) edges, grass blades, clouds
// ======================================================================================================================
export function resampleLoop(P, step) {
  const Q = P.slice(); const a = Q[0], b = Q[Q.length - 1];
  if (Math.hypot(a[0] - b[0], a[1] - b[1]) > 1e-9) Q.push(a);
  const out = PEN.resample(Q, step);
  if (out.length > 2 && Math.hypot(out[0][0] - out[out.length - 1][0], out[0][1] - out[out.length - 1][1]) < step * 0.5) out.pop();
  return out;
}
export function loopLen(P) { let s = 0; for (let i = 0; i < P.length; i++) { const a = P[i], b = P[(i + 1) % P.length]; s += Math.hypot(b[0] - a[0], b[1] - a[1]); } return s; }
// periodic 1D noise over a closed contour of length L: Catmull-Rom through random knots every ~wavelength
function loopNoise(L, wavelength, r) {
  const n = Math.max(3, Math.round(L / wavelength)), k = []; for (let i = 0; i < n; i++) k.push(r() * 2 - 1);
  return s => {
    const f = ((s / L) * n % n + n) % n, i = Math.floor(f), t = f - i;
    const p0 = k[(i - 1 + n) % n], p1 = k[i], p2 = k[(i + 1) % n], p3 = k[(i + 2) % n];
    return 0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t * t + (-p0 + 3 * p1 - 3 * p2 + p3) * t * t * t);
  };
}
// signed area > 0 = counter-clockwise (y up)
export function areaOf(P) { let s = 0; for (let i = 0; i < P.length; i++) { const a = P[i], b = P[(i + 1) % P.length]; s += a[0] * b[1] - b[0] * a[1]; } return s / 2; }
// deckled edge: displace the resampled contour along its outward normal by octaves of loop noise; mask(p) 0..1 limits where
export function deckle(P0, o = {}) {
  const step = o.step || 0.025, r = rngOf('deckle', o.seed || 'd');
  let P = resampleLoop(P0, step);
  if (areaOf(P) < 0) P = P.reverse();
  const L = loopLen(P);
  const oct = (o.octaves || [[0.05, 1.1], [0.022, 0.32], [0.009, 0.09], [0.004, 0.035]]).map(([a, w]) => [a, loopNoise(L, w, r)]);
  const bites = [];                                   // little torn-out bites, one per ~1.5 units
  const nb = Math.round(L / (o.biteEvery || 1.6));
  for (let i = 0; i < nb; i++) bites.push([r() * L, (0.012 + r() * 0.03) * (o.biteDepth == null ? 1 : o.biteDepth), 0.02 + r() * 0.05]);
  const out = []; let s = 0;
  for (let i = 0; i < P.length; i++) {
    const a = P[(i - 1 + P.length) % P.length], b = P[(i + 1) % P.length], p = P[i];
    let tx = b[0] - a[0], ty = b[1] - a[1]; const tl = Math.hypot(tx, ty) || 1; tx /= tl; ty /= tl;
    const nx = ty, ny = -tx;                         // outward normal of a CCW contour
    const m = o.mask ? o.mask(p) : 1;
    let d = 0; for (const [amp, f] of oct) d += amp * f(s);
    for (const [bs, bd, bw] of bites) { const dd = Math.min(Math.abs(s - bs), L - Math.abs(s - bs)); d -= bd * Math.exp(-(dd * dd) / (bw * bw)); }
    out.push([p[0] + nx * d * m, p[1] + ny * d * m]);
    if (i < P.length - 1) s += Math.hypot(P[i + 1][0] - p[0], P[i + 1][1] - p[1]);
  }
  return out;
}
// slight hand-cut wobble of a knife-cut outline (very small)
export function wobble(P0, amp = 0.004, seed = 'w', step = 0.02, wl = 0.6) {
  return deckle(P0, { step, seed, octaves: [[amp, wl], [amp * 0.4, wl / 4]], biteEvery: 1e9 });
}
// a landscape layer: crest polyline (left -> right, y up) closed down to the floor
export function hillShape(crest, floor) {
  const P = crest.slice();
  P.push([crest[crest.length - 1][0], floor], [crest[0][0], floor]);
  return P;
}
// smooth crest through control points, sampled
export function crestOf(ctrl, samples = 14) { return PEN.spline(ctrl, samples); }
// grass fringe crest: pointed blades along x0..x1 around height y, blade width ~bw, height ~bh
export function grassCrest(x0, x1, y, bw, bh, seed, lift) {
  const r = rngOf('grass', seed), P = [];
  let x = x0;
  while (x < x1) {
    const w = bw * (0.6 + r() * 0.8), h = bh * (0.55 + r() * 0.9), lean = (r() - 0.5) * w * 0.9;
    const base = y + (lift ? lift(x) : 0) + (r() - 0.5) * bh * 0.12;
    P.push([x, base]);
    P.push([x + w * 0.5 + lean, base + h]);
    x += w;
  }
  P.push([x1, y + (lift ? lift(x1) : 0)]);
  return P;
}
// cloud outline: a flat-ish bottom and lobes on top (circles unioned by a polar max), CCW
export function cloudShape(w, h, lobes, seed) {
  const r = rngOf('cloud', seed), C = [];
  for (let i = 0; i < lobes; i++) {
    const u = (i + 0.5) / lobes, cx = (u - 0.5) * w * 0.86, rad = h * (0.42 + 0.38 * Math.sin(Math.PI * u) + r() * 0.12);
    C.push([cx, rad * 0.55, rad]);
  }
  const N = 260, P = [];
  for (let i = 0; i < N; i++) {
    const a = (i / N) * Math.PI * 2, dx = Math.cos(a), dy = Math.sin(a);
    let best = 0;
    for (const [cx, cy, rr] of C) {                   // ray from the centre to the far side of each circle
      const b = dx * cx + dy * cy, cc = cx * cx + cy * cy - rr * rr, disc = b * b - cc;
      if (disc >= 0) best = Math.max(best, b + Math.sqrt(disc));
    }
    const bottom = -h * 0.22;
    let px = dx * best, py = dy * best;
    if (py < bottom) { py = bottom + (py - bottom) * 0.12; }
    P.push([px, py]);
  }
  return P;
}
// 5-point star
export function starShape(R, ri = 0.45) {
  const P = [];
  for (let i = 0; i < 10; i++) { const a = Math.PI / 2 + i * Math.PI / 5, rr = i % 2 ? R * ri : R; P.push([Math.cos(a) * rr, Math.sin(a) * rr]); }
  return P;
}

// ======================================================================================================================
// card texture: [front | back] atlas on one CPU canvas
// ======================================================================================================================
let FIBRE = null;
export function fibreTile() { if (!FIBRE) FIBRE = makeFibreTile(512, 'paper'); return FIBRE; }
const _bb = P => { let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9; for (const [x, y] of P) { if (x < x0) x0 = x; if (y < y0) y0 = y; if (x > x1) x1 = x; if (y > y1) y1 = y; } return { x0, y0, x1, y1 }; };
export function hexMix(a, b, k) {
  const pa = parseInt(a.slice(1), 16), pb = parseInt(b.slice(1), 16);
  const ch = s => [(s >> 16) & 255, (s >> 8) & 255, s & 255];
  const A = ch(pa), B = ch(pb);
  return '#' + A.map((v, i) => Math.round(lerp(v, B[i], k)).toString(16).padStart(2, '0')).join('');
}
// o: { pts (outline, units), holes, res (px/unit), color, back (back colour), fibre (0..1), tile (units per fibre tile),
//      rim: { color, w (px), fib (0..1) } for torn edges, print(x, T) — T = { px(x), py(y), s (px per unit), W, H } }
export function cardTexture(o) {
  const res = o.res || 120, m = 0.04;
  const b = _bb(o.pts);
  const W = Math.ceil((b.x1 - b.x0 + 2 * m) * res), H = Math.ceil((b.y1 - b.y0 + 2 * m) * res);
  const { c, x } = cpuCanvas(W * 2, H);
  const T = { s: res, W, H, px: v => (v - b.x0 + m) * res, py: v => (b.y1 + m - v) * res };
  const tile = fibreTile(), tileUnits = o.tile || 2.4;
  const pat = x.createPattern(tile, 'repeat');
  pat.setTransform(new DOMMatrix().scaleSelf(tileUnits * res / 512, tileUnits * res / 512));
  const pat2 = x.createPattern(tile, 'repeat');       // big cloudy mottling: the same tile 5x larger, rotated
  pat2.setTransform(new DOMMatrix().rotateSelf(37).scaleSelf(tileUnits * 5 * res / 512, tileUnits * 5 * res / 512));
  const fib = o.fibre == null ? 1 : o.fibre;
  const paint = (x0, col) => {
    x.save(); x.beginPath(); x.rect(x0, 0, W, H); x.clip(); x.translate(x0, 0);
    x.fillStyle = col; x.fillRect(0, 0, W, H);
    x.globalCompositeOperation = 'soft-light';
    x.globalAlpha = 0.85 * fib; x.fillStyle = pat; x.fillRect(0, 0, W, H);
    x.globalAlpha = 0.55 * fib; x.fillStyle = pat2; x.fillRect(0, 0, W, H);
    x.globalAlpha = 1; x.globalCompositeOperation = 'source-over';
    x.restore();
  };
  paint(0, o.color);
  paint(W, o.back || o.color);
  if (o.print) { x.save(); x.beginPath(); x.rect(0, 0, W, H); x.clip(); o.print(x, T); x.restore(); x.globalCompositeOperation = 'source-over'; x.globalAlpha = 1; }
  if (o.rim) {                                        // torn edge: the lighter paper core shows along the tear, fibrous
    const R = o.rim, r = rngOf('rim', o.seed || o.color);
    const path = new Path2D(); o.pts.forEach(([u, v], i) => (i ? path.lineTo(T.px(u), T.py(v)) : path.moveTo(T.px(u), T.py(v)))); path.closePath();
    x.save(); x.clip(path);
    const n = o.pts.length, wv = loopNoise(n, 18, r), wv2 = loopNoise(n, 5, r);
    x.lineCap = 'round'; x.lineJoin = 'round';
    for (let i = 0; i < n; i++) {
      const a = o.pts[i], bb2 = o.pts[(i + 1) % n];
      const w = Math.max(0.4, R.w * (0.75 + 0.55 * wv(i) + 0.25 * wv2(i)));
      x.strokeStyle = R.color; x.globalAlpha = R.alpha == null ? 0.9 : R.alpha; x.lineWidth = w * 2;
      x.beginPath(); x.moveTo(T.px(a[0]), T.py(a[1])); x.lineTo(T.px(bb2[0]), T.py(bb2[1])); x.stroke();
    }
    x.globalAlpha = 1;
    const fibres = [];
    for (let i = 0; i < n; i++) fibres.push([r(), r(), r(), r()]);
    x.strokeStyle = R.color;
    for (let i = 0; i < n; i++) {
      const [p, q, s2, t2] = fibres[i];
      if (p > (R.fib == null ? 0.5 : R.fib)) continue;
      const a = o.pts[i], bb2 = o.pts[(i + 1) % n];
      let tx = bb2[0] - a[0], ty = bb2[1] - a[1]; const tl = Math.hypot(tx, ty) || 1; tx /= tl; ty /= tl;
      const nx = -ty, ny = tx;                       // inward (CCW contour, y up) — in canvas y is flipped below
      const L = (R.w * (1.2 + q * 2.4)) / res, ang = (s2 - 0.5) * 1.2;
      const ex = a[0] + (nx * Math.cos(ang) - tx * Math.sin(ang)) * L, ey = a[1] + (ny * Math.cos(ang) - ty * Math.sin(ang)) * L;
      x.globalAlpha = 0.35 + t2 * 0.4; x.lineWidth = 0.6 + t2 * 0.8;
      x.beginPath(); x.moveTo(T.px(a[0]), T.py(a[1])); x.lineTo(T.px(ex), T.py(ey)); x.stroke();
    }
    x.restore(); x.globalAlpha = 1;
  }
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace; tex.anisotropy = 8;
  tex.generateMipmaps = true; tex.minFilter = THREE.LinearMipmapLinearFilter;
  // uv: canvas row 0 is v = 1 (flipY); front in the left half, back in the right half
  const A = { u: v => T.px(v) / (2 * W), ub: v => (W + T.px(v)) / (2 * W), v: v => 1 - T.py(v) / H, W, H, res, tileUnits };
  return { tex, A, canvas: c, T };
}

// ======================================================================================================================
// geometry: extruded card, front cap at local z = 0, back cap at -depth; cap uvs into the [front | back] atlas
// ======================================================================================================================
export function shapeOf(pts, holes = []) {
  const s = new THREE.Shape(pts.map(p => new THREE.Vector2(p[0], p[1])));
  for (const h of holes) s.holes.push(new THREE.Path(h.map(p => new THREE.Vector2(p[0], p[1]))));
  return s;
}
// bevel = { size, thick }: a mat-cutter 45° cut — the coloured face keeps its outline, the chamfer around it shows the
// paper core (side material) and catches the key light on one side, the shade on the other
export function extrudeCard(shapes, depth, A, curveSegments = 1, bevel = null) {
  const g = new THREE.ExtrudeGeometry(shapes, bevel
    ? { depth, bevelEnabled: true, bevelThickness: bevel.thick, bevelSize: bevel.size, bevelOffset: 0, bevelSegments: 1, curveSegments, steps: 1 }
    : { depth, bevelEnabled: false, curveSegments, steps: 1 });
  g.translate(0, 0, -depth - (bevel ? bevel.thick : 0));
  const pos = g.attributes.position, nor = g.attributes.normal, uv = g.attributes.uv;
  const cap = g.groups.find(q => q.materialIndex === 0);
  for (let i = cap.start; i < cap.start + cap.count; i++) {
    const x = pos.getX(i), y = pos.getY(i), front = nor.getZ(i) > 0;
    uv.setXY(i, front ? A.u(x) : A.ub(x), A.v(y));
  }
  uv.needsUpdate = true;
  return g;
}

// ======================================================================================================================
// pieces
// ======================================================================================================================
const BUMPS = new Map();
function bumpFor(A, scale) {
  // one tile texture source shared by every piece, a clone per piece for its repeat (fibres keep their world size)
  if (!BUMPS.has('src')) { const t = new THREE.CanvasTexture(fibreTile()); t.wrapS = t.wrapT = THREE.RepeatWrapping; t.colorSpace = THREE.NoColorSpace; BUMPS.set('src', t); }
  const t = BUMPS.get('src').clone();
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.repeat.set((2 * A.W) / (A.tileUnits * A.res) * scale, A.H / (A.tileUnits * A.res) * scale);
  t.needsUpdate = true;
  return t;
}
export const SIDE_MATS = new Map();
export function sideMat(color) {
  if (!SIDE_MATS.has(color)) SIDE_MATS.set(color, new THREE.MeshStandardMaterial({ color, roughness: 0.96, metalness: 0 }));
  return SIDE_MATS.get(color);
}
// o: { pts | shapes, holes, color, back, edge (side colour), depth (card thickness, units), res, rim, print, fibre, tile,
//      rough, metal, env, bump (strength), seed, curveSegments }
export function piece(o) {
  const pts = o.pts || o.outline;
  const tx = cardTexture({ pts, holes: o.holes, res: o.res, color: o.color, back: o.back, fibre: o.fibre, tile: o.tile, rim: o.rim, print: o.print, seed: o.seed });
  const shapes = o.shapes || [shapeOf(pts, o.holes || [])];
  const geo = extrudeCard(shapes, o.depth || 0.025, tx.A, o.curveSegments || 1, o.bevel || null);
  const capM = new THREE.MeshStandardMaterial({ map: tx.tex, roughness: o.rough == null ? 0.93 : o.rough, metalness: o.metal || 0 });
  if (o.bump !== 0) { capM.bumpMap = bumpFor(tx.A, 1); capM.bumpScale = o.bump == null ? 1.0 : o.bump; }
  if (o.env) { capM.envMap = o.env; capM.envMapIntensity = o.envI == null ? 1 : o.envI; }
  const mesh = new THREE.Mesh(geo, [capM, o.edgeMat || sideMat(o.edge || hexMix(o.color, '#FFF6E6', 0.45))]);
  mesh.castShadow = o.cast !== false; mesh.receiveShadow = o.receive !== false;
  mesh.userData.tex = tx;
  return mesh;
}
// a group with a pivot: children are placed in pivot-local coordinates; returns { g (pivot group), add(o3d) }
export function pivot(x, y, z, parent) { const g = new THREE.Group(); g.position.set(x, y, z); if (parent) parent.add(g); return g; }

// ======================================================================================================================
// motion: paper springs (all pure functions of t)
// ======================================================================================================================
// underdamped spring from a0 (at rest) to 0, tau = time since release; f = natural frequency (Hz), zeta = damping ratio
export function springTo(tau, a0, f = 2.4, zeta = 0.42) {
  if (tau <= 0) return a0;
  const w = 2 * Math.PI * f, wd = w * Math.sqrt(1 - zeta * zeta);
  return a0 * Math.exp(-zeta * w * tau) * (Math.cos(wd * tau) + (zeta * w / wd) * Math.sin(wd * tau));
}
// a pop-up rise: angle a0 -> 0 driven hard over d seconds (outCubic), then a damped flutter; `end` forces exactly 0 there
export function popRise(t, t0, d, a0, o = {}) {
  if (t <= t0) return a0;
  const tau = t - t0, ov = o.ov == null ? 0.16 : o.ov;
  let a;
  if (tau < d) { const k = tau / d; a = a0 * (1 - (1 - Math.pow(1 - k, 3)) * (1 + ov)); }
  else a = -a0 * ov * springTo(tau - d, 1, o.f || 3.2, o.zeta || 0.32) * Math.cos(0);   // released from the overshoot
  if (o.end != null) { const w = clamp((o.end - t) / Math.max(1e-6, (o.end - t0) * 0.35)); a *= w * w * (3 - 2 * w); }
  return a;
}
