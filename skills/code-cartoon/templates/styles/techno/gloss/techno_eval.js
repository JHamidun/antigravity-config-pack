// techno_eval.js — where every particle is at time t (pure function of t: no state between frames).
// Beats: cloud -> title (converge) -> terminal (stream) -> hero + orbit ring (pulse at the turn) -> poster (ring unspools).
import { makeFlow, flowAt, armJoints, armPoint } from './techno_lib.js';
import { perimeter, PALETTE } from './techno_forms.js';
import { X, Y, TITLE, TERM, CODE, HERO, HERO_C, T, TYPE_T, TURN, STILL } from './techno_layout.js';
const K = window.K, { clamp, lerp, inv, E } = K;
const PI = Math.PI;
const ioC = E.ioC, outC = E.outC;
const outQuint = k => 1 - Math.pow(1 - k, 5);
const outBack12 = k => { const c1 = 1.15, c3 = c1 + 1; return 1 + c3 * Math.pow(k - 1, 3) + c1 * Math.pow(k - 1, 2); };
const sstep = (a, b, v) => { const k = clamp((v - a) / (b - a)); return k * k * (3 - 2 * k); };
const bump = tau => (tau <= 0 ? 0 : tau * Math.exp(1 - tau));        // 0 -> peak 1 at tau = 1 -> decays

const FL_CLOUD = makeFlow('drift', 4, 0.3), FL_PATH = makeFlow('path', 3, 0.45), FL_FINE = makeFlow('fine', 3, 1.4), FL_AMB = makeFlow('amb', 3, 0.16);
const tmp = [0, 0, 0], tmp2 = [0, 0, 0], ap = [0, 0];

// ---------- the waving arm: target pose stepped on twos (12 per second), particles follow it critically damped ----------
const RAISED = { sh: -1.25, el: -0.55, spat: 0.1 };
export const WAVE_HZ = 1.7;
export function poseAt(tau) {
  const env = sstep(T.wave0, T.wave0 + 0.22, tau) * (1 - sstep(T.wave1, T.waveEnd, tau));
  const ph = 2 * PI * WAVE_HZ * (tau - T.wave0);        // 2.1 Hz with ±0.55 rad on the spatula smeared it into a blur
  return { sh: RAISED.sh + 0.3 * Math.sin(ph) * env, el: RAISED.el + 0.26 * Math.sin(ph - 0.9) * env, spat: RAISED.spat + 0.42 * Math.sin(ph - 1.5) * env, env };
}
const K0 = Math.floor((T.wave0 - 1 / 12) * 12), KMAX = Math.ceil(TIMING.duration * 12) + 1;
const JK = [];                                   // joint frames per twos step (constant: computed once)
for (let k = 0; k <= KMAX; k++) JK.push(armJoints(poseAt(Math.max(k, K0) / 12), {}));
const J_RAISED = JK[K0];
const toWorldX = hx => X(HERO.x + hx * HERO.s), toWorldY = hy => Y(HERO.y + hy * HERO.s);
// arm particle n at time t -> out (world x, y); omega per particle
function armAt(F, n, t, out) {
  const part = F.arm.part[n], u = F.arm.u[n], v = F.arm.v[n], line = F.arm.line[n];
  const kt = Math.floor(t * 12 + 1e-6);
  if (kt <= K0) { armPoint(J_RAISED, part, u, v, line, ap); out[0] = toWorldX(ap[0]); out[1] = toWorldY(ap[1]); return out; }
  const w = (22 + 12 * F.arm.u[(n * 7) % F.arm.n]) * (part >= 3 ? 0.8 : 1);
  armPoint(JK[K0], part, u, v, line, ap);
  let x = ap[0], y = ap[1], vx = 0, vy = 0;
  for (let k = K0 + 1; k <= kt; k++) {
    const dt = k < kt ? 1 / 12 : t - k / 12;
    if (dt <= 0) break;
    armPoint(JK[Math.min(k, KMAX)], part, u, v, line, ap);
    const ex = x - ap[0], ey = y - ap[1], cx = vx + w * ex, cy = vy + w * ey, d = Math.exp(-w * dt);
    x = ap[0] + (ex + cx * dt) * d; y = ap[1] + (ey + cy * dt) * d;
    vx = (vx - w * cx * dt) * d; vy = (vy - w * cy * dt) * d;
  }
  out[0] = toWorldX(x); out[1] = toWorldY(y);
  return out;
}

// ---------- per-frame globals ----------
function typedAt(t) { let n = 0; while (n < TYPE_T.length && TYPE_T[n] <= t) n++; return n; }
export function cursorX(F, t) {          // layout x of the cursor's left edge, glides 60 ms after each key
  const n = typedAt(t);
  if (n === 0) return F.codeX0;
  const k = outC(clamp((t - TYPE_T[n - 1]) / 0.06));
  return F.codeX0 + lerp(F.codePref[n - 1], F.codePref[n], k);
}
export function wipeX(F, t) { const b = F.titleBox; return lerp(b.x0 - 60, b.x1 + 60, ioC(inv(T.wipe0, T.wipe1, t))); }
export function outX(F, t) { const b = F.titleBox; return lerp(b.x0 - 60, b.x1 + 60, ioC(inv(T.out0, T.out1, t))); }
export const RING = { rx: 318, ry: 60, tilt: -0.16, w: 1.75, z: 1.5, dy: 78 };   // an orbit around the waist
function ringPos(F, i, t, out) {
  const th = F.f3[i * 3] + RING.w * t, j1 = F.f3[i * 3 + 1], j2 = F.f3[i * 3 + 2];
  const rx = RING.rx + 10 * j1, ry = RING.ry + 6 * j1;
  const lx = Math.cos(th) * rx, ly = Math.sin(th) * ry + 4 * j2, c = Math.cos(RING.tilt), s = Math.sin(RING.tilt);
  out[0] = X(HERO_C.x + lx * c - ly * s); out[1] = Y(HERO_C.y + RING.dy + lx * s + ly * c); out[2] = 0.3 + Math.sin(th) * RING.z;
  return th;
}

// ---------- forms at time t ----------
// the cloud: a tilted spiral disk turning slowly (inner arms faster), centre a little behind and above the title
const GAL = { cx: 0, cy: 0.3, cz: -1.8, incl: 0.3 };
function f0At(F, i, t, out) {
  const rad = F.f0[i * 3], th = F.f0[i * 3 + 1] + (0.1 + 0.55 / (1 + rad)) * t, h = F.f0[i * 3 + 2];
  const x = Math.cos(th) * rad * 1.35, zz = Math.sin(th) * rad, y = h + zz * GAL.incl, z = zz * 0.8 + GAL.cz;
  flowAt(FL_CLOUD, x * 0.35, y * 0.35, z * 0.35, t * 0.32, tmp2);
  out[0] = GAL.cx + x + tmp2[0] * 0.32; out[1] = GAL.cy + y + tmp2[1] * 0.32; out[2] = z + tmp2[2] * 0.25;
  return out;
}
function shimmer(F, i, x, y, t, amp, out) {
  flowAt(FL_FINE, x * 2.2, y * 2.2, F.rnd[i * 6 + 2] * 3, t * 0.9, tmp2);
  out[0] += tmp2[0] * amp; out[1] += tmp2[1] * amp;
}
function f1At(F, i, t, out) {
  out[0] = F.f1[i * 3]; out[1] = F.f1[i * 3 + 1]; out[2] = F.f1[i * 3 + 2];
  shimmer(F, i, out[0], out[1], t, 0.012, out);
  return out;
}
function ballAt(F, i, t, out) {             // the hot cursor ball the code glyph particles wait in
  const r = F.rnd, a = r[i * 6] * 2 * PI + t * (5 + 4 * r[i * 6 + 1]), rad = (12 + 30 * r[i * 6 + 2]) * (1 - 0.35 * sstep(T.charge0, TURN, t));
  out[0] = X(cursorX(F, t) + 22 + Math.cos(a) * rad); out[1] = Y(CODE.base - 30 + Math.sin(a) * rad * 1.3); out[2] = 0.1 + Math.sin(a * 0.7) * 0.15;
  return out;
}
function f2At(F, i, t, out) {
  const k = F.f2k[i];
  if (k === 1) {                                          // runners circulate on the window frame
    const p = perimeter(F.f2a[i] + F.f2b[i] * t, TERM.cx, TERM.cy, TERM.w, TERM.h, TERM.r);
    out[0] = X(p[0]); out[1] = Y(p[1]); out[2] = 0.04;
  } else if (k === 3) {                                   // code glyphs: wait in the cursor ball, printed on their key
    const tc = TYPE_T[F.f2a[i] | 0];
    if (t < tc) ballAt(F, i, t, out);
    else {
      ballAt(F, i, tc, tmp);
      const q = outC(clamp((t - tc) / 0.14));
      out[0] = lerp(tmp[0], F.f2[i * 3], q); out[1] = lerp(tmp[1], F.f2[i * 3 + 1], q); out[2] = lerp(tmp[2], F.f2[i * 3 + 2], q);
    }
  } else { out[0] = F.f2[i * 3]; out[1] = F.f2[i * 3 + 1]; out[2] = F.f2[i * 3 + 2]; }
  const ch = sstep(T.charge0, TURN, t) * (t < TURN ? 1 : 0);   // charge: the swarm trembles before the click
  if (ch > 0) { const a = ch * ch * 0.035; out[0] += Math.sin(t * 61 + i * 1.37) * a; out[1] += Math.cos(t * 73 + i * 2.11) * a; }
  return out;
}
function f3At(F, i, t, out) {
  const c = F.cls[i];
  if (c === 2) { ringPos(F, i, t, out); return out; }
  if (c === 1) { armAt(F, F.armIdx[i], t, out); out[2] = 0.38; }
  else {
    const br = 1 + 0.006 * Math.sin(2 * PI * 0.45 * t);          // breathing about the feet
    out[0] = X(HERO.x) + (F.f3[i * 3] - X(HERO.x)) * br; out[1] = Y(HERO.y) + (F.f3[i * 3 + 1] - Y(HERO.y)) * br; out[2] = F.f3[i * 3 + 2];
  }
  const calm = t < STILL ? 1 : 0.45;
  shimmer(F, i, out[0], out[1], t * (t < STILL ? 1 : 0.6), (F.line3[i] ? 0.004 : 0.009) * calm, out);
  return out;
}
function f4At(F, i, t, out) {
  if (F.cls[i] !== 2) return f3At(F, i, t, out);
  out[0] = F.f4[i * 3]; out[1] = F.f4[i * 3 + 1]; out[2] = F.f4[i * 3 + 2];
  shimmer(F, i, out[0], out[1], t * 0.6, 0.006, out);
  return out;
}

// path A -> B: eased lerp + a sideways bend (sign/size per particle) + flow swirl and a z-arc that peak mid-flight
function path(F, i, A, B, k, e, bendAmp, bendSign, flowAmp, zArc, t, out) {
  // the swirl peaks early and is gone over the last ~40 % of the flight: particles cohere into the letters before they
  // land (with a symmetric sin(pi k) the arriving swarm stayed a fuzzy slab / ball until the very end)
  const dx = B[0] - A[0], dy = B[1] - A[1], L = Math.hypot(dx, dy) + 1e-6, s = Math.sin(PI * k) * Math.min(1, 1.6 * (1 - k));
  out[0] = A[0] + dx * e; out[1] = A[1] + dy * e; out[2] = A[2] + (B[2] - A[2]) * e;
  const bnd = s * bendAmp * Math.min(L, 7) * (bendSign == null ? (F.rnd[i * 6] - 0.5) * 2 : bendSign * (0.6 + 0.8 * F.rnd[i * 6]));
  out[0] += -dy / L * bnd; out[1] += dx / L * bnd;
  if (flowAmp > 0) { flowAt(FL_PATH, out[0] * 0.5, out[1] * 0.5, F.rnd[i * 6 + 3] * 4, t * 0.7, tmp2); out[0] += tmp2[0] * flowAmp * s; out[1] += tmp2[1] * flowAmp * s; out[2] += tmp2[2] * flowAmp * s * 0.5; }
  out[2] += s * zArc * (F.rnd[i * 6 + 4] - 0.3);
  return out;
}

// ---------- the main evaluation ----------
// pos: Float32Array 3 per particle (main N first, then ambient M); when col/sa are given, colour and size/alpha too
const A = [0, 0, 0], B = [0, 0, 0], P = [0, 0, 0];
export function evalAll(F, t, pos, col, sa) {
  const N = F.N, full = !!col;
  const wX = full ? wipeX(F, t) : 0, oX = full ? outX(F, t) : 0, nTyped = typedAt(t);
  const front = (t - TURN) * T.pulseV / 100;                  // pulse radius, world units
  const [CX, CY] = F.pulseC;
  const charge = sstep(T.charge0, TURN, t) * (t < TURN ? 1 : 0);
  const lockFlash = Math.exp(-Math.pow((t - (T.lock + 0.02)) / 0.09, 2));
  const ringHead = 3.3 * t;
  for (let i = 0; i < N; i++) {
    let st, k = 0, cA = 0, cB = 0;                            // st: which stage; cA/cB: colour forms blended by kc
    let kc = 0, heat = 0;
    if (t < F.d01[i]) { f0At(F, i, t, P); st = 0; }
    else if (t < F.d01[i] + F.D01[i]) {
      k = (t - F.d01[i]) / F.D01[i]; f0At(F, i, t, A); f1At(F, i, t, B);
      path(F, i, A, B, k, ioC(k), 0.22, null, 0.7, 1.4, t, P); st = 1; cA = 0; cB = 1; kc = sstep(0, 1, k); heat = Math.sin(PI * k) * 0.5;
    } else if (t < F.d12[i]) { f1At(F, i, t, P); st = 2; cA = cB = 1; }
    else if (t < F.d12[i] + F.D12[i]) {
      k = (t - F.d12[i]) / F.D12[i]; f1At(F, i, t, A); f2At(F, i, t, B);
      path(F, i, A, B, k, ioC(k), 0.42, 1, 0.8, 0.9, t, P); st = 3; cA = 1; cB = 2; kc = sstep(0, 1, k); heat = Math.sin(PI * k) * 0.6;
    } else if (t < F.d23[i]) { f2At(F, i, t, P); st = 4; cA = cB = 2; }
    else if (F.cls[i] === 2 && t >= F.d34[i]) {
      if (t < F.d34[i] + F.D34[i]) {
        k = (t - F.d34[i]) / F.D34[i]; f3At(F, i, t, A); f4At(F, i, t, B);
        path(F, i, A, B, k, outQuint(k), 0.18, -1, 0.55, 0.6, t, P); st = 7; cA = 3; cB = 4; kc = sstep(0, 0.7, k); heat = Math.sin(PI * k) * 0.3;
      } else { f4At(F, i, t, P); st = 8; cA = cB = 4; }
    } else if (t < F.d23[i] + F.D23[i]) {
      k = (t - F.d23[i]) / F.D23[i]; f2At(F, i, t, A); f3At(F, i, t, B);
      const e = outBack12(k);
      P[0] = A[0] + (B[0] - A[0]) * e; P[1] = A[1] + (B[1] - A[1]) * e; P[2] = A[2] + (B[2] - A[2]) * e;
      // swirl around the hero centre (zero at both ends) + the outward kick of the pulse front + a z-arc
      // one direction for everybody: the swarm reads as a vortex funnelling into the hero, not as a ball of noise
      const hx = X(HERO_C.x), hy = Y(HERO_C.y), sw = (0.55 + 0.8 * F.rnd[i * 6 + 1]) * Math.sin(PI * k);
      const qx = P[0] - hx, qy = P[1] - hy, cs = Math.cos(sw), sn = Math.sin(sw);
      P[0] = hx + qx * cs - qy * sn; P[1] = hy + qx * sn + qy * cs;
      const kx = A[0] - CX, ky = A[1] - CY, kl = Math.hypot(kx, ky) + 1e-6, kick = 0.9 * bump((t - F.d23[i]) / T.kick) * (1 - e);
      P[0] += kx / kl * kick; P[1] += ky / kl * kick; P[2] += Math.sin(PI * k) * 0.6 * (F.rnd[i * 6 + 4] - 0.5);
      st = 5; cA = 2; cB = 3; kc = sstep(0, 0.25, k); heat = Math.sin(PI * k) * 0.45;
    } else { f3At(F, i, t, P); st = 6; cA = cB = 3; }
    pos[i * 3] = P[0]; pos[i * 3 + 1] = P[1]; pos[i * 3 + 2] = P[2];
    if (!full) continue;
    // ---- colour, alpha, size ----
    const ca = F.col[cA], cb = F.col[cB], i3 = i * 3;
    let r = ca[i3] + (cb[i3] - ca[i3]) * kc, g = ca[i3 + 1] + (cb[i3 + 1] - ca[i3 + 1]) * kc, b = ca[i3 + 2] + (cb[i3 + 2] - ca[i3 + 2]) * kc;
    let a = F.al[cA][i] + (F.al[cB][i] - F.al[cA][i]) * kc, s = F.sz[cA][i] + (F.sz[cB][i] - F.sz[cA][i]) * kc;
    if (st === 2 || (st === 3 && k < 0.5)) {                  // crisp title over the particles: they become its halo
      const lx = F.f1[i3] * 100, passed = clamp((wX - lx) / 140), gone = clamp((oX - lx) / 90);
      const halo = lerp(0.95, 0.3, passed);
      a = st === 2 ? halo : lerp(halo, a, kc);
      if (st === 2) a *= 1 + 0.3 * gone;                      // the dissolving letter flares a little as it lets go
    }
    if (st === 4) {
      const kd = F.f2k[i];
      if (kd === 2) {                                         // data rain in the panel: bright heads running down columns
        const col = F.f2a[i], sp = 0.55 + 0.6 * ((col * 0.618) % 1), ph = ((F.f2b[i] - t * sp + col * 0.37) % 1 + 1) % 1;
        a = 0.05 + 0.42 * Math.pow(Math.max(0, 1 - ph * 5), 2);
        const yl = -F.f2[i3 + 1] * 100; if (yl > CODE.base - 92 && yl < CODE.base + 26) a *= 0.2;    // keep the code line clean
      } else if (kd === 3) {
        const tc = TYPE_T[F.f2a[i] | 0];
        if (t < tc) { r = PALETTE.cursor[0]; g = PALETTE.cursor[1]; b = PALETTE.cursor[2]; a = 0.1; s = 2.0; }
        else { const q = clamp((t - tc) / 0.35); a = lerp(0.8, 0.26, q); }
      }
      a *= 1 + 0.45 * charge; s *= 1 + 0.1 * charge;
    }
    if (st === 5 || st === 4 || st === 6) {                   // the pulse front: flash when it passes, warm from then on
      const d = Math.hypot(F.f2[i3] - CX, F.f2[i3 + 1] - CY);
      if (st !== 6 && t >= TURN) a *= 1 + 2.2 * Math.exp(-Math.pow((front - d) / 0.35, 2));
    }
    if (F.cls[i] === 2 && (st === 6 || st === 5 || st === 7)) {   // ring: comet heads, dimmer behind the hero
      const th = F.f3[i3] + RING.w * t, hd = Math.pow(0.5 + 0.5 * Math.cos(th - ringHead), 12) + Math.pow(0.5 + 0.5 * Math.cos(th - ringHead - PI), 12);
      const behind = Math.sin(th) < 0 ? 0.4 : 1, w = st === 7 ? 1 - kc : 1;
      a *= lerp(1, (0.38 + 1.7 * hd) * behind, w);
      if (hd > 0.3) { const m = (hd - 0.3) * w; r += (PALETTE.ringHot[0] - r) * m; g += (PALETTE.ringHot[1] - g) * m; b += (PALETTE.ringHot[2] - b) * m; }
    }
    if (st === 6 && F.cls[i] !== 2) a *= 1 + 0.9 * lockFlash;
    a *= 1 + 0.35 * heat; s *= 1 - 0.12 * heat;
    col[i3] = r; col[i3 + 1] = g; col[i3 + 2] = b; sa[i * 2] = s; sa[i * 2 + 1] = a;
  }
  // ---- ambient dust ----
  const M = F.M;
  for (let j = 0; j < M; j++) {
    const j3 = j * 3, bx = F.amb[j3], by = F.amb[j3 + 1], bz = F.amb[j3 + 2];
    flowAt(FL_AMB, bx * 0.25, by * 0.25, bz * 0.25, t * 0.2, tmp);
    let x = bx + tmp[0] * 0.9 + 0.07 * t, y = by + tmp[1] * 0.9, z = bz + tmp[2] * 0.6;
    let a = 0;
    if (t > TURN && bz > -12) {                                // the pulse pushes the near dust outward
      const dx = x - CX, dy = y - CY, d = Math.hypot(dx, dy) + 1e-6, tau = (t - TURN - d * 100 / T.pulseV) / 0.22;
      const kk = 0.55 * bump(tau); x += dx / d * kk; y += dy / d * kk;
      a = 1.8 * Math.exp(-Math.pow(tau - 0.5, 2) * 2);
    }
    const o = (N + j) * 3; pos[o] = x; pos[o + 1] = y; pos[o + 2] = z;
    if (!full) continue;
    const rr = F.ambR[j3], big = Math.pow(F.ambR[j3 + 1], 5);
    col[o] = PALETTE.amb[0]; col[o + 1] = PALETTE.amb[1]; col[o + 2] = PALETTE.amb[2];
    sa[(N + j) * 2] = 1.4 + 3.2 * big; sa[(N + j) * 2 + 1] = (0.16 + 0.22 * rr) * (1 + a);
  }
}
