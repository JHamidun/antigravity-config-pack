// clay_geo.js — geometry of hand-rolled plasticine: snakes (tube + round caps, radius that wanders along the roll,
// elliptical cross-section «pressed on» a surface), balls, eggs, leaves. Every geometry carries a constant per-geometry
// attribute aSeed (object-space noise offset in the clay shader): two «о» or two eyes never get the same fingerprints.
// Snake index buffer is ordered start cap -> tube rings -> end cap, so a roll that grows along its path is a drawRange
// (+ a fat tip ball), not a geometry rebuild.
import * as THREE from 'three';

const rng = (...p) => K.rngOf(...p);

export function addSeed(geo, id) {
  const r = rng('seed', id), s = [r() * 40 - 20, r() * 40 - 20, r() * 40 - 20];
  const n = geo.attributes.position.count, a = new Float32Array(n * 3);
  for (let i = 0; i < n; i++) { a[i * 3] = s[0]; a[i * 3 + 1] = s[1]; a[i * 3 + 2] = s[2]; }
  geo.setAttribute('aSeed', new THREE.BufferAttribute(a, 3));
  return geo;
}

// smooth periodic «hand» wobble along a roll: sum of 3 sines with seeded phases (u in world units along the path)
function wob(r, u, base) {
  return base[0] * Math.sin(u * base[1] + r[0]) + base[2] * Math.sin(u * base[3] + r[1]) + base[4] * Math.sin(u * base[5] + r[2]);
}

// path: array of THREE.Vector3 (centre line), o: { r, radial=14, flat=1 (B-axis scale), up (initial binormal hint),
// rVar=0.07 (radius wander), wobble=0.06 (centre-line wander, in radii), frill=0 (crispy edge: fast radius noise), id,
// capSeg=5, closed=false }
export function snakeGeometry(path, o = {}) {
  const N = path.length, M = o.radial || 14, r0 = o.r || 0.08, flat = o.flat == null ? 1 : o.flat, capSeg = o.capSeg || 5;
  const R = rng('snake', o.id || 'x'), ph = [R() * 6.28, R() * 6.28, R() * 6.28, R() * 6.28, R() * 6.28, R() * 6.28];
  const rVar = o.rVar == null ? 0.07 : o.rVar, wobble = o.wobble == null ? 0.06 : o.wobble, frill = o.frill || 0;
  // arc length
  const S = [0];
  for (let i = 1; i < N; i++) S.push(S[i - 1] + path[i].distanceTo(path[i - 1]));
  // tangents + parallel-transport frames
  const T = path.map((p, i) => path[Math.min(N - 1, i + 1)].clone().sub(path[Math.max(0, i - 1)]).normalize());
  const up = (o.up || new THREE.Vector3(0, 0, 1)).clone();
  let B = up.clone().sub(T[0].clone().multiplyScalar(up.dot(T[0])));
  if (B.lengthSq() < 1e-8) B = new THREE.Vector3(0, 1, 0).cross(T[0]);
  B.normalize();
  const Ns = [], Bs = [];
  for (let i = 0; i < N; i++) {
    if (i > 0) {
      const ax = new THREE.Vector3().crossVectors(T[i - 1], T[i]);
      const s = ax.length();
      if (s > 1e-9) { const ang = Math.atan2(s, T[i - 1].dot(T[i])); B.applyAxisAngle(ax.normalize(), ang); }
      B.sub(T[i].clone().multiplyScalar(B.dot(T[i]))).normalize();
    }
    Bs.push(B.clone()); Ns.push(new THREE.Vector3().crossVectors(B, T[i]).normalize());
  }
  const radAt = i => {
    const u = S[i];
    let r = r0 * (1 + rVar * wob(ph, u / r0, [0.6, 0.23, 0.3, 0.61, 0.15, 1.7]));
    if (frill) r *= 1 + frill * (0.6 * Math.sin(u / r0 * 2.9 + ph[3]) + 0.4 * Math.sin(u / r0 * 5.3 + ph[4]));
    return r;
  };
  const centre = i => path[i].clone().add(Ns[i].clone().multiplyScalar(r0 * wobble * wob(ph, S[i] / r0, [0.7, 0.17, 0.3, 0.43, 0, 0])));
  const pos = [], nrm = [], uv = [], idx = [];
  const ring = (c, Nv, Bv, r, u) => {
    const start = pos.length / 3;
    for (let j = 0; j <= M; j++) {
      const a = j / M * Math.PI * 2, ca = Math.cos(a), sa = Math.sin(a);
      pos.push(c.x + (Nv.x * ca + Bv.x * sa * flat) * r, c.y + (Nv.y * ca + Bv.y * sa * flat) * r, c.z + (Nv.z * ca + Bv.z * sa * flat) * r);
      const nx = Nv.x * ca * flat + Bv.x * sa, ny = Nv.y * ca * flat + Bv.y * sa, nz = Nv.z * ca * flat + Bv.z * sa, l = Math.hypot(nx, ny, nz);
      nrm.push(nx / l, ny / l, nz / l); uv.push(u, j / M);
    }
    return start;
  };
  // start cap: from the pole to ring 0
  const c0 = centre(0), rS = radAt(0), capRings = [];
  const pole0 = pos.length / 3;
  pos.push(c0.x - T[0].x * rS, c0.y - T[0].y * rS, c0.z - T[0].z * rS); nrm.push(-T[0].x, -T[0].y, -T[0].z); uv.push(0, 0);
  for (let k = capSeg - 1; k >= 1; k--) {
    const phi = k / capSeg * Math.PI / 2, rr = rS * Math.cos(phi), off = -rS * Math.sin(phi);
    const st = pos.length / 3;
    for (let j = 0; j <= M; j++) {
      const a = j / M * Math.PI * 2, ca = Math.cos(a), sa = Math.sin(a);
      const cx = c0.x + T[0].x * off, cy = c0.y + T[0].y * off, cz = c0.z + T[0].z * off;
      pos.push(cx + (Ns[0].x * ca + Bs[0].x * sa * flat) * rr, cy + (Ns[0].y * ca + Bs[0].y * sa * flat) * rr, cz + (Ns[0].z * ca + Bs[0].z * sa * flat) * rr);
      const nx = (Ns[0].x * ca * flat + Bs[0].x * sa) * Math.cos(phi) - T[0].x * Math.sin(phi);
      const ny = (Ns[0].y * ca * flat + Bs[0].y * sa) * Math.cos(phi) - T[0].y * Math.sin(phi);
      const nz = (Ns[0].z * ca * flat + Bs[0].z * sa) * Math.cos(phi) - T[0].z * Math.sin(phi);
      const l = Math.hypot(nx, ny, nz); nrm.push(nx / l, ny / l, nz / l); uv.push(0, j / M);
    }
    capRings.push(st);
  }
  const rings = [];
  for (let i = 0; i < N; i++) rings.push(ring(centre(i), Ns[i], Bs[i], radAt(i), S[i]));
  // start cap indices
  const firstCapRing = capRings.length ? capRings[0] : rings[0];
  for (let j = 0; j < M; j++) idx.push(pole0, firstCapRing + j + 1, firstCapRing + j);
  const chain = capRings.concat([rings[0]]);
  for (let k = 0; k < chain.length - 1; k++) for (let j = 0; j < M; j++) {
    const a = chain[k] + j, b = chain[k] + j + 1, c = chain[k + 1] + j, d = chain[k + 1] + j + 1;
    idx.push(a, b, c, b, d, c);
  }
  const startCount = idx.length;
  for (let i = 0; i < N - 1; i++) for (let j = 0; j < M; j++) {
    const a = rings[i] + j, b = rings[i] + j + 1, c = rings[i + 1] + j, d = rings[i + 1] + j + 1;
    idx.push(a, b, c, b, d, c);
  }
  const tubeEnd = idx.length;
  // end cap
  const cN = centre(N - 1), rE = radAt(N - 1), tN = T[N - 1], endRings = [rings[N - 1]];
  for (let k = 1; k < capSeg; k++) {
    const phi = k / capSeg * Math.PI / 2, rr = rE * Math.cos(phi), off = rE * Math.sin(phi);
    const st = pos.length / 3;
    for (let j = 0; j <= M; j++) {
      const a = j / M * Math.PI * 2, ca = Math.cos(a), sa = Math.sin(a);
      const cx = cN.x + tN.x * off, cy = cN.y + tN.y * off, cz = cN.z + tN.z * off;
      pos.push(cx + (Ns[N - 1].x * ca + Bs[N - 1].x * sa * flat) * rr, cy + (Ns[N - 1].y * ca + Bs[N - 1].y * sa * flat) * rr, cz + (Ns[N - 1].z * ca + Bs[N - 1].z * sa * flat) * rr);
      const nx = (Ns[N - 1].x * ca * flat + Bs[N - 1].x * sa) * Math.cos(phi) + tN.x * Math.sin(phi);
      const ny = (Ns[N - 1].y * ca * flat + Bs[N - 1].y * sa) * Math.cos(phi) + tN.y * Math.sin(phi);
      const nz = (Ns[N - 1].z * ca * flat + Bs[N - 1].z * sa) * Math.cos(phi) + tN.z * Math.sin(phi);
      const l = Math.hypot(nx, ny, nz); nrm.push(nx / l, ny / l, nz / l); uv.push(S[N - 1], j / M);
    }
    endRings.push(st);
  }
  const poleN = pos.length / 3;
  pos.push(cN.x + tN.x * rE, cN.y + tN.y * rE, cN.z + tN.z * rE); nrm.push(tN.x, tN.y, tN.z); uv.push(S[N - 1], 1);
  for (let k = 0; k < endRings.length - 1; k++) for (let j = 0; j < M; j++) {
    const a = endRings[k] + j, b = endRings[k] + j + 1, c = endRings[k + 1] + j, d = endRings[k + 1] + j + 1;
    idx.push(a, b, c, b, d, c);
  }
  const last = endRings[endRings.length - 1];
  for (let j = 0; j < M; j++) idx.push(poleN, last + j, last + j + 1);
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  g.setAttribute('normal', new THREE.Float32BufferAttribute(nrm, 3));
  g.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2));
  g.setIndex(idx);
  g.userData = { startCount, tubeEnd, total: idx.length, segIdx: M * 6, N, S, centres: path.map((p, i) => centre(i)), rad: path.map((p, i) => radAt(i)), T };
  return addSeed(g, o.id || 'snake');
}

// reveal a snake to fraction f of its LENGTH: returns the tip {pos, r} while growing, or null when complete/empty
export function revealSnake(mesh, f) {
  const u = mesh.geometry.userData;
  if (f <= 0) { mesh.visible = false; return null; }
  mesh.visible = true;
  if (f >= 1) { mesh.geometry.setDrawRange(0, u.total); return null; }
  const L = u.S[u.N - 1] * f;
  let i = 0;
  while (i < u.N - 2 && u.S[i + 1] < L) i++;
  mesh.geometry.setDrawRange(0, u.startCount + i * u.segIdx);
  const k = (L - u.S[i]) / Math.max(1e-9, u.S[i + 1] - u.S[i]);
  return { pos: u.centres[i].clone().lerp(u.centres[i + 1], Math.min(1, k)), r: u.rad[i] };
}

// font units (y down) -> points in a plane: x0,y0 = baseline origin in world, s = world units per font unit, z = plane
export function glyphPath(pts, x0, y0, s, z) { return pts.map(([x, y]) => new THREE.Vector3(x0 + x * s, y0 - y * s, z)); }

// egg profile for LatheGeometry: height H, max radius Rm, origin at the bottom; k = how much the bottom is wider
export function eggProfile(H, Rm, n = 40, k = 0.10) {
  const out = [];
  for (let i = 0; i <= n; i++) {
    const th = i / n * Math.PI;
    out.push(new THREE.Vector2(Math.max(1e-4, Rm * Math.sin(th) * (1 + k * Math.cos(th))), H * (1 - Math.cos(th)) / 2));
  }
  return out;
}

// pointed leaf (lens): length L along +x, width W, thickness D; slight bend
export function leafGeometry(L, W, D, id) {
  const g = new THREE.SphereGeometry(1, 20, 12);
  const p = g.attributes.position;
  for (let i = 0; i < p.count; i++) {
    const x = p.getX(i), y = p.getY(i), z = p.getZ(i);
    const w = Math.pow(Math.max(0, 1 - x * x), 0.75);
    p.setXYZ(i, x * L / 2, y * W / 2 * w + 0.12 * W * (1 - x * x), z * D / 2 * (0.4 + 0.6 * w));
  }
  g.computeVertexNormals();
  return addSeed(g, id);
}

export function ballGeometry(r, id, seg = 32) { return addSeed(new THREE.SphereGeometry(r, seg, Math.round(seg * 0.6)), id); }
