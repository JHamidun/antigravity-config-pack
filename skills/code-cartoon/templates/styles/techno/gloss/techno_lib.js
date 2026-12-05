// techno_lib.js — pure helpers for the techno-motion page: seeded curl-ish flow, canvas -> particle targets,
// coherent (rank) assignment between two forms, the hero's right arm as parametric geometry.
// Nothing here reads a clock or Math.random: every number comes from K.rngOf(...) (core.js) or from the arguments.
const K = window.K;
const { rngOf } = K;

// ---------------- curl-ish flow ----------------
// stream function psi = sum of seeded plane waves; displacement = (dpsi/dy, -dpsi/dx) is divergence-free (swirls,
// no sources), dz is a separate seeded wave sum. Amplitude ~1 per octave weight; frequencies in 1/world units.
export function makeFlow(seed, octaves = 4, k0 = 0.32) {
  const r = rngOf('flow', seed), W = [];
  for (let o = 0; o < octaves; o++) {
    const a = r() * Math.PI * 2, kk = k0 * Math.pow(1.85, o) * (0.85 + r() * 0.3);
    W.push({ kx: Math.cos(a) * kk, ky: Math.sin(a) * kk, kz: (r() - 0.5) * kk * 0.6, w: (r() - 0.5) * 2.2,
      ph: r() * 6.2832, amp: 1 / Math.pow(1.7, o), zph: r() * 6.2832, zw: (r() - 0.5) * 1.8 });
  }
  return W;
}
export function flowAt(W, x, y, z, t, out) {
  let dx = 0, dy = 0, dz = 0;
  for (let i = 0; i < W.length; i++) {
    const w = W[i], s = w.kx * x + w.ky * y + w.kz * z + w.w * t + w.ph, c = Math.cos(s) * w.amp;
    const kl = Math.hypot(w.kx, w.ky) || 1;
    dx += c * w.ky / kl; dy -= c * w.kx / kl;
    dz += Math.sin(s * 0.7 + w.zph + w.zw * t) * w.amp;
  }
  out[0] = dx; out[1] = dy; out[2] = dz;
  return out;
}

// ---------------- canvas -> weighted samples ----------------
// Every pixel with alpha >= thr is a candidate; weight(r, g, b, a, edge) -> weight (0 = skip). Draws N samples with
// replacement from the weighted pixels (deterministic for the seed) with sub-pixel jitter. Returns canvas px + colours.
export function sampleCanvas(cv, N, seed, opts = {}) {
  const w = cv.width, h = cv.height, d = cv.getContext('2d').getImageData(0, 0, w, h).data;
  const thr = opts.thr == null ? 110 : opts.thr, edgeW = opts.edge == null ? 3 : opts.edge;
  const idx = [], cum = [];
  let s = 0;
  for (let y = 1; y < h - 1; y++) for (let x = 1; x < w - 1; x++) {
    const i = (y * w + x) * 4, a = d[i + 3];
    if (a < thr) continue;
    const e = d[i - 1] < thr || d[i + 7] < thr || d[i - w * 4 + 3] < thr || d[i + w * 4 + 3] < thr;
    const ww = opts.weight ? opts.weight(d[i], d[i + 1], d[i + 2], a, e) : (e ? 1 + edgeW : 1);
    if (!(ww > 0)) continue;
    s += ww; idx.push(y * w + x); cum.push(s);
  }
  if (!idx.length) throw new Error('sampleCanvas: no ink in canvas (' + seed + ')');
  const r = rngOf('sample', seed), pts = new Float32Array(N * 2), col = new Uint8Array(N * 4);
  for (let n = 0; n < N; n++) {
    const u = r() * s;
    let lo = 0, hi = cum.length - 1;
    while (lo < hi) { const m = (lo + hi) >> 1; if (cum[m] < u) lo = m + 1; else hi = m; }
    const p = idx[lo], px = p % w, py = (p / w) | 0, jx = r(), jy = r();
    pts[n * 2] = px + jx; pts[n * 2 + 1] = py + jy;
    const i = p * 4; col[n * 4] = d[i]; col[n * 4 + 1] = d[i + 1]; col[n * 4 + 2] = d[i + 2]; col[n * 4 + 3] = d[i + 3];
  }
  return { pts, col, n: N, inkPixels: idx.length };
}

// text drawn into its own canvas; returns the canvas and how to map its px to layout px (anchor = left baseline or centre)
export function textCanvas(str, font, size, o = {}) {
  const m = document.createElement('canvas').getContext('2d');
  m.font = `${size}px ${font}`;
  const mt = m.measureText(str), pad = Math.ceil(size * 0.35);
  const tw = Math.ceil(mt.width), asc = Math.ceil(mt.actualBoundingBoxAscent || size * 0.8), dsc = Math.ceil(mt.actualBoundingBoxDescent || size * 0.25);
  const cv = document.createElement('canvas'); cv.width = tw + pad * 2; cv.height = asc + dsc + pad * 2;
  const x = cv.getContext('2d', { willReadFrequently: true });   // software canvas: sampled, must not depend on GPU raster
  x.font = `${size}px ${font}`; x.fillStyle = '#FFFFFF'; x.textBaseline = 'alphabetic'; x.textAlign = 'left';
  if (o.letter) x.letterSpacing = o.letter + 'px';
  x.fillText(str, pad, pad + asc);
  return { cv, width: tw, asc, dsc, ox: pad, oy: pad + asc };   // canvas (ox, oy) = text origin (left, baseline)
}

// a line made of parts in different faces ([{s, f, c}], one size): x offset and width of each part
export function partsLayout(parts, size) {
  const m = document.createElement('canvas').getContext('2d');
  let x = 0;
  return parts.map(p => { m.font = `${size}px ${p.f}`; const w = m.measureText(p.s).width, o = Object.assign({}, p, { x, w }); x += w; return o; });
}
// draw the first n characters of such a line at (x, base) into ctx
export function drawParts(ctx, parts, size, x, base, n = Infinity, colour) {
  let left = n;
  for (const p of parts) {
    if (left <= 0) break;
    const ch = Array.from(p.s), k = Math.min(ch.length, left);
    ctx.font = `${size}px ${p.f}`; ctx.fillStyle = colour || p.c; ctx.textAlign = 'left'; ctx.textBaseline = 'alphabetic';
    ctx.fillText(ch.slice(0, k).join(''), x + p.x, base);
    left -= k;
  }
}
export function partsCanvas(parts, size) {
  const L = partsLayout(parts, size), w = L.reduce((a, p) => a + p.w, 0), pad = Math.ceil(size * 0.35);
  const asc = Math.ceil(size * 0.8), dsc = Math.ceil(size * 0.3);
  const cv = document.createElement('canvas'); cv.width = Math.ceil(w) + pad * 2; cv.height = asc + dsc + pad * 2;
  drawParts(cv.getContext('2d', { willReadFrequently: true }), L, size, pad, pad + asc, Infinity, '#FFFFFF');
  return { cv, width: w, asc, dsc, ox: pad, oy: pad + asc, layout: L };
}

// ---------------- rank assignment ----------------
// particles sorted by keyA, targets sorted by keyB, matched rank to rank: a monotone (non-crossing) flow between forms
export function rankAssign(keysA, keysB) {
  const n = keysA.length;
  const ia = Array.from({ length: n }, (_, i) => i).sort((a, b) => keysA[a] - keysA[b] || a - b);
  const ib = Array.from({ length: n }, (_, i) => i).sort((a, b) => keysB[a] - keysB[b] || a - b);
  const perm = new Int32Array(n);
  for (let k = 0; k < n; k++) perm[ia[k]] = ib[k];
  return perm;
}

// ---------------- the hero's right arm (hero_egg.js geometry, hero units: feet origin, y down) ----------------
// shoulder L(340,310) = (84,-120); upper arm 46, forearm 42; tube half-width 6.2 -> 5.0; hand ellipse 9.5 x 9;
// spatula in the hand frame rotated by spat: handle x -5..5, y -96..8; head trapezoid y -96 (half 24) .. -142 (half 27)
export const ARM = { sh: [84, -120], l1: 46, l2: 42 };
export function armJoints(pose, out) {
  const S = ARM.sh, a1 = pose.sh, a2 = pose.sh + pose.el;
  const ex = S[0] + Math.cos(a1) * ARM.l1, ey = S[1] + Math.sin(a1) * ARM.l1;
  out.sx = S[0]; out.sy = S[1]; out.ex = ex; out.ey = ey; out.a1 = a1; out.a2 = a2;
  out.hx = ex + Math.cos(a2) * ARM.l2; out.hy = ey + Math.sin(a2) * ARM.l2; out.sp = pose.spat;
  return out;
}
// parametric arm particles: part 0 upper arm, 1 forearm, 2 hand, 3 handle, 4 head, 5 head slots;
// u along (0..1), v across (-1..1). line = on the outline (drawn as bright ink), else fill.
export function makeArmParams(n, seed) {
  const r = rngOf('arm', seed), part = new Uint8Array(n), u = new Float32Array(n), v = new Float32Array(n), line = new Uint8Array(n);
  // share of particles per part ~ outline length + area
  const share = [0.16, 0.15, 0.09, 0.22, 0.30, 0.08];
  const cum = share.reduce((a, s, i) => (a.push((a[i - 1] || 0) + s), a), []);
  for (let i = 0; i < n; i++) {
    const a = r(), b = r(), c = r(), dline = r();
    let p = 0; while (p < 5 && a > cum[p]) p++;
    part[i] = p; u[i] = b;
    const isLine = p === 5 ? 1 : dline < 0.62 ? 1 : 0;
    line[i] = isLine;
    v[i] = isLine ? (c < 0.5 ? -1 : 1) * (0.92 + 0.08 * r()) : (c * 2 - 1) * 0.85;
    if (p === 4 && isLine) v[i] = Math.floor(c * 4);  // head outline: side 0..3 of the trapezoid, u = position on it
    if (p === 5) v[i] = Math.floor(c * 3);            // which of the 3 slots
  }
  return { part, u, v, line, n };
}
const _J = {};
// arm particle -> hero units (x, y) for a pose; writes out[0], out[1]
export function armPoint(J, part, u, v, line, out) {
  let x, y;
  if (part <= 1) {
    const x0 = part ? J.ex : J.sx, y0 = part ? J.ey : J.sy, x1 = part ? J.hx : J.ex, y1 = part ? J.hy : J.ey;
    const a = part ? J.a2 : J.a1, hw = 6.2 - 1.2 * (part ? 0.5 + 0.5 * u : 0.5 * u);
    x = x0 + (x1 - x0) * u - Math.sin(a) * v * hw; y = y0 + (y1 - y0) * u + Math.cos(a) * v * hw;
  } else if (part === 2) {
    const th = u * Math.PI * 2, rr = Math.abs(v) > 0.9 ? 1 : Math.sqrt(Math.abs(v));
    x = J.hx + Math.cos(th) * 9.5 * rr; y = J.hy + Math.sin(th) * 9 * rr;
  } else {
    let lx, ly;
    if (part === 3) { lx = v * 5; ly = 8 - u * 104; }
    else if (part === 4) {
      if (!line) { const yy = -96 - u * 46, hw = 24 + 3 * u; lx = v * hw; ly = yy; }
      else {                                            // outline: v = side 0..3, u = position along it
        const sIdx = v & 3, P = [[-24, -96], [24, -96], [27, -142], [-27, -142]], A = P[sIdx], B = P[(sIdx + 1) % 4];
        lx = A[0] + (B[0] - A[0]) * u; ly = A[1] + (B[1] - A[1]) * u;
      }
    } else { const sx = [-12, 0, 12][v | 0]; lx = sx * (1 + 0.05 * u); ly = -104 - u * 30; }
    const c = Math.cos(J.sp), s = Math.sin(J.sp);
    x = J.hx + lx * c - ly * s; y = J.hy + lx * s + ly * c;
  }
  out[0] = x; out[1] = y;
  return out;
}
export const _armTmp = _J;
