// lp_hero.js — the egg-Socrates of hero_egg.js rebuilt as a faceted low-poly rig (never rendered directly: the shard
// system reads its world-space triangles every frame, so the hero IS the cloud of shards once it has assembled).
// Geometry follows the sticker proportions of templates/engine/hero_egg.js (512 box, feet at sticker y 430):
// 1 unit = 200 sticker px; x to the viewer's right, y up, z towards the camera; origin = between the feet.
//   body  — lathe egg (9 profile points x 10 segments), faces facing the camera egg-white, faces turned away crisp gold
//           (the fried-egg rim falls out of flat shading); toga — pleated lathe (12 segments, radius x1.06 / x0.95);
//   eyes  — yolks = icosahedra (detail 1) flattened; glasses = octagonal tori with a triangular section (3 x 8);
//   laurel— 14 triangle leaves on an arc over the head, green / gold alternating, a navy gem in front;
//   arms  — 5-sided cylinders + icosahedron hands; spatula (extruded head with 3 slots) and scroll ride on the hands.
import * as THREE from 'three';
import { flatPart, hexLin } from './lp_mesh.js';

const U = 1 / 200, OX = 256, OY = 430;
const SX = x => (x - OX) * U, SY = y => (OY - y) * U;

export const HCOL = {
  white: '#FFF4DE', crisp: '#D8873A', crispLight: '#EDBB78', yolk: '#F7A21B', yolkHi: '#FFCD52', pupil: '#2A2340',
  toga: '#F2E8D8', togaShade: '#E2D2C6', gold: '#E2B54A', badge: '#4153D6', blush: '#F49BB0', leaf: '#7DB06A',
  navy: '#262A4F', brow: '#5B3A2E', mouth: '#3A1E2A', tongue: '#E46F82', wood: '#8A5A3C', metal: '#B7B3D6',
  parch: '#F2DDA6', roll: '#E2BC6E', ink: '#4B3A2A', cyan: '#2FA6D8',
};

// body profile: superellipse-ish egg, centre y 0.89, half height 0.77
const BC = 0.89, BH = 0.77;
const prof = th => 0.565 * Math.pow(Math.sin(th), 0.78) * (1 + 0.045 * Math.cos(th));
const ZS = 0.82;                                  // the body is a little flattened front to back
function bodyR(y) { const c = K.clamp(-(y - BC) / BH, -1, 1); return prof(Math.acos(c)); }
// front surface point of the body at (x, y): z and the outward normal
function surf(x, y) {
  const R = bodyR(y), q = Math.max(0, R * R - x * x), z = ZS * Math.sqrt(q);
  const n = new THREE.Vector3(x / (R * R + 1e-6), 0.35 * (y - BC) / (BH * BH), z / (ZS * ZS * R * R + 1e-6)).normalize();
  return { z, n };
}

function lathe(points, seg, phi0 = Math.PI / 2) { return new THREE.LatheGeometry(points.map(p => new THREE.Vector2(p[0], p[1])), seg, phi0); }

export function buildHero() {
  const col = k => hexLin(HCOL[k]);
  const root = new THREE.Group();                // world placement (set by the caller)
  const pose = new THREE.Group(); root.add(pose); // bounce / lean
  const parts = [];
  const add = (node, part, name) => { node.userData.part = part; node.name = name; parts.push(node); return node; };
  const mk = (parent, part, name, x = 0, y = 0, z = 0) => { const o = new THREE.Object3D(); o.position.set(x, y, z); parent.add(o); return add(o, part, name); };

  // ---- body: lathe egg, fried rim by facing
  const bpts = []; for (let k = 0; k <= 8; k++) { const th = Math.PI * k / 8; bpts.push([Math.max(1e-4, prof(th)), BC - BH * Math.cos(th)]); }
  const bodyG = lathe(bpts, 10); bodyG.scale(1, 1, ZS);
  const white = col('white'), crisp = col('crisp'), crispL = col('crispLight');
  const body = flatPart(bodyG, {
    seed: 'h_body', jitter: 0.011,
    colorFn: (c, n) => (n.z > 0.64 ? white.clone() : n.z > 0.36 ? crispL.clone() : crisp.clone().lerp(col('crispLight'), n.y > 0.7 ? 0.15 : 0)),
  });
  mk(pose, body, 'body');

  // ---- toga: pleated lower lathe, gold trim ring, badge
  const tTop = SY(296), tpts = [];
  for (let k = 0; k <= 5; k++) { const y = lerp(0.115, tTop, k / 5); tpts.push([Math.max(0.02, bodyR(y) * 1.065), y]); }
  tpts[0][0] = bodyR(0.16) * 0.7;
  const togaG = lathe(tpts, 12);
  { const P = togaG.attributes.position; for (let i = 0; i < P.count; i++) { const a = Math.atan2(P.getZ(i), P.getX(i)); const k = Math.round((a / (Math.PI * 2)) * 12); const s = (k % 2 === 0) ? 1.0 : 0.955; P.setX(i, P.getX(i) * s); P.setZ(i, P.getZ(i) * s * ZS); } }
  const toga = flatPart(togaG, { seed: 'h_toga', jitter: 0.006, colorFn: (c, n) => (n.y < -0.5 ? col('togaShade') : col('toga')) });
  mk(pose, toga, 'toga');
  const trimG = lathe([[bodyR(tTop - 0.035) * 1.09, tTop - 0.035], [bodyR(tTop + 0.025) * 1.075, tTop + 0.025]], 12);
  trimG.scale(1, 1, ZS);
  mk(pose, flatPart(trimG, { seed: 'h_trim', color: HCOL.gold }), 'trim');
  const by = SY(335), bs = surf(0, by);
  const badgeG = new THREE.CylinderGeometry(0.092, 0.092, 0.035, 6, 1); badgeG.rotateX(Math.PI / 2); badgeG.rotateZ(Math.PI / 6);
  const badge = mk(pose, flatPart(badgeG, { seed: 'h_badge', color: HCOL.badge }), 'badge', 0, by, bs.z * 1.065 + 0.012);
  for (const [w, h, x, y] of [[0.02, 0.1, -0.034, 0], [0.02, 0.1, 0.034, 0], [0.07, 0.02, 0, 0]]) {
    mk(badge, flatPart(new THREE.BoxGeometry(w, h, 0.012), { seed: 'h_H' + x + y, color: HCOL.white }), 'H', x, y, 0.022);
  }

  // ---- face: eyes (yolks + pupils + sparkle), glasses, brows, mouth, blush
  const ey = SY(195), eyes = [];
  for (const ex of [SX(213), SX(299)]) {
    const s = surf(ex, ey);
    const eye = new THREE.Group(); eye.position.set(ex, ey, s.z - 0.012); pose.add(eye);
    const yolkG = new THREE.IcosahedronGeometry(0.132, 1); yolkG.scale(1, 1, 0.48);
    const yolk = flatPart(yolkG, { seed: 'h_yolk' + ex, jitter: 0.004, colorFn: (c, n) => (n.y * 0.8 - n.x * 0.5 > 0.35 ? col('yolkHi') : col('yolk')) });
    mk(eye, yolk, 'yolk');
    const pupG = new THREE.IcosahedronGeometry(0.05, 0); pupG.scale(1, 1, 0.45);
    const pupil = mk(eye, flatPart(pupG, { seed: 'h_pupil' + ex, color: HCOL.pupil }), 'pupil', 0, 0, 0.06);
    mk(pupil, flatPart(new THREE.TetrahedronGeometry(0.016, 0), { seed: 'h_spark' + ex, color: '#FFFFFF' }), 'spark', -0.016, 0.018, 0.022);
    eyes.push({ eye, pupil });
    const ringG = new THREE.TorusGeometry(0.16, 0.024, 3, 8); ringG.rotateZ(Math.PI / 8);
    mk(pose, flatPart(ringG, { seed: 'h_ring' + ex, color: HCOL.navy }), 'glass', ex, ey, s.z + 0.05);
    // temple: from the outer side of the ring back along the head
    const side = Math.sign(ex), tx = ex + side * 0.16, tz = s.z + 0.03;
    const tG = new THREE.BoxGeometry(0.024, 0.022, 0.34); tG.translate(0, 0, -0.17);
    const tmp = mk(pose, flatPart(tG, { seed: 'h_temple' + ex, color: HCOL.navy }), 'temple', tx, ey + 0.02, tz);
    tmp.rotation.y = side * 0.62;
    const bw = mk(pose, flatPart(new THREE.BoxGeometry(0.17, 0.03, 0.03), { seed: 'h_brow' + ex, color: HCOL.brow }), 'brow', ex, SY(164), surf(ex, SY(164)).z + 0.015);
    bw.rotation.z = -side * 0.16; bw.rotation.y = side * 0.25;
  }
  const brG = new THREE.CylinderGeometry(0.019, 0.019, 0.13, 4, 1); brG.rotateZ(Math.PI / 2);
  mk(pose, flatPart(brG, { seed: 'h_bridge', color: HCOL.navy }), 'bridge', 0, SY(189), surf(0, SY(189)).z + 0.05);
  // mouth: an open «D» smile (faceted half-octagon) + tongue
  const my = SY(270), ms = surf(0, my);
  const dShape = (w, h, n) => { const s = new THREE.Shape(); s.moveTo(-w, 0); s.lineTo(w, 0); for (let k = 1; k < n; k++) { const a = Math.PI * k / n; s.lineTo(w * Math.cos(a), -h * Math.sin(a)); } s.lineTo(-w, 0); return s; };
  const mouthG = new THREE.ExtrudeGeometry(dShape(0.13, 0.115, 6), { depth: 0.02, bevelEnabled: false, curveSegments: 1 });
  const mouth = mk(pose, flatPart(mouthG, { seed: 'h_mouth', color: HCOL.mouth }), 'mouth', 0, my + 0.03, ms.z - 0.004);
  const tongueG = new THREE.ExtrudeGeometry(dShape(0.07, 0.05, 5), { depth: 0.02, bevelEnabled: false, curveSegments: 1 });
  mk(mouth, flatPart(tongueG, { seed: 'h_tongue', color: HCOL.tongue }), 'tongue', 0, -0.05, 0.006);
  for (const bx of [SX(178), SX(334)]) {
    const s = surf(bx, SY(252));
    const bl = mk(pose, flatPart(new THREE.CircleGeometry(0.072, 6), { seed: 'h_blush' + bx, color: HCOL.blush }), 'blush', bx, SY(252), s.z + 0.006);
    bl.lookAt(bl.position.clone().add(s.n));
  }

  // ---- laurel: triangle leaves on an arc over the head
  const leafG = (len, wd) => {
    const g = new THREE.BufferGeometry();
    const th = 0.012;
    const v = [[0, wd / 2, 0], [0, -wd / 2, 0], [len, 0, 0]];
    const pos = [];
    const P = (p, z) => [p[0], p[1], z];
    const tri = (a, b, c) => pos.push(...a, ...b, ...c);
    tri(P(v[0], th), P(v[1], th), P(v[2], th)); tri(P(v[0], -th), P(v[2], -th), P(v[1], -th));
    for (let k = 0; k < 3; k++) { const a = v[k], b = v[(k + 1) % 3]; tri(P(a, th), P(a, -th), P(b, -th)); tri(P(a, th), P(b, -th), P(b, th)); }
    g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
    return g;
  };
  const leafC = [col('leaf'), col('gold')];
  for (let side = -1; side <= 1; side += 2) {
    for (let i = 0; i < 7; i++) {
      const b = side * (0.16 + i * 0.155), alt = i % 2 ? 1 : -1;
      const x = 0.40 * Math.sin(b), y = 1.36 + 0.29 * Math.cos(b);
      // tangent pointing back toward the front-top centre; the leaves alternate out / in of the arc
      const ang = Math.atan2(0.29 * Math.abs(Math.sin(b)), -side * 0.40 * Math.cos(b));
      const nx = Math.cos(ang - Math.PI / 2) * alt * 0.025, ny = Math.sin(ang - Math.PI / 2) * alt * 0.025;
      const s = surf(x + nx, Math.min(y + ny, BC + BH - 0.02));
      const leaf = mk(pose, flatPart(leafG(0.15, 0.074), { seed: 'h_leaf' + side + i, colorFn: () => leafC[i % 2].clone() }), 'leaf',
        x + nx, y + ny, Math.max(0.03, s.z) + 0.02);
      leaf.rotation.set(-0.3, 0, ang + alt * side * 0.42);
    }
  }
  const gemS = surf(0, 1.62);
  mk(pose, flatPart(new THREE.IcosahedronGeometry(0.04, 0), { seed: 'h_gem', color: HCOL.navy }), 'gem', 0, 1.64, gemS.z + 0.035);

  // ---- arms: shoulder groups rotate in the front plane; props ride on the hands
  const L1 = 46 * U, L2 = 42 * U;
  const armColor = col('crisp');
  const segG = len => { const g = new THREE.CylinderGeometry(0.044, 0.05, len, 5, 1); g.rotateZ(-Math.PI / 2); g.translate(len / 2, 0, 0); return g; };
  const makeArm = (side, prop) => {
    const sy = side < 0 ? SY(318) : SY(310), sx = side * bodyR(sy) * 0.93;
    const sh = new THREE.Group(); sh.position.set(sx, sy, 0.1); pose.add(sh);
    mk(sh, flatPart(segG(L1 + 0.02), { seed: 'h_up' + side, color: HCOL.crisp, jitter: 0.004 }), 'upper');
    const el = new THREE.Group(); el.position.set(L1, 0, 0); sh.add(el);
    mk(el, flatPart(segG(L2 + 0.01), { seed: 'h_fore' + side, color: HCOL.crisp, jitter: 0.004 }), 'fore');
    const hand = new THREE.Group(); hand.position.set(L2, 0, 0); el.add(hand);
    mk(hand, flatPart(new THREE.IcosahedronGeometry(0.062, 0), { seed: 'h_hand' + side, color: HCOL.crisp, jitter: 0.004 }), 'hand');
    const propG = new THREE.Group(); hand.add(propG);       // its rotation keeps the prop upright at the rest pose
    prop(propG);
    return { sh, el, hand, propG };
  };
  const spatula = g => {
    const hG = new THREE.BoxGeometry(0.05, 0.52, 0.04); hG.translate(0, 0.2, 0);
    mk(g, flatPart(hG, { seed: 'h_handle', color: HCOL.wood }), 'handle');
    const s = new THREE.Shape(); s.moveTo(-0.12, 0); s.lineTo(0.12, 0); s.lineTo(0.135, 0.23); s.lineTo(-0.135, 0.23); s.lineTo(-0.12, 0);
    for (const x of [-0.06, 0, 0.06]) { const h = new THREE.Path(); h.moveTo(x - 0.012, 0.04); h.lineTo(x + 0.012, 0.04); h.lineTo(x + 0.013, 0.19); h.lineTo(x - 0.013, 0.19); h.lineTo(x - 0.012, 0.04); s.holes.push(h); }
    const headG = new THREE.ExtrudeGeometry(s, { depth: 0.024, bevelEnabled: false, curveSegments: 1 }); headG.translate(0, 0.45, -0.012);
    mk(g, flatPart(headG, { seed: 'h_spathead', colorFn: (c, n) => (Math.abs(n.z) > 0.5 ? col('metal') : col('metal').lerp(col('navy'), 0.25)) }), 'spathead');
  };
  const scroll = g => {
    const W = 78 * U, H = 88 * U;
    const sheetG = new THREE.BoxGeometry(W, H, 0.018); sheetG.translate(-W / 2 + 0.03, 0, 0);
    mk(g, flatPart(sheetG, { seed: 'h_sheet', color: HCOL.parch }), 'sheet');
    for (const yy of [-H / 2, H / 2]) {
      const rG = new THREE.CylinderGeometry(0.032, 0.032, W + 0.05, 6, 1); rG.rotateZ(Math.PI / 2); rG.translate(-W / 2 + 0.03, yy, 0);
      mk(g, flatPart(rG, { seed: 'h_roll' + yy, color: HCOL.roll }), 'roll');
    }
    [[0.26, HCOL.ink], [0.18, HCOL.ink], [0.22, HCOL.cyan]].forEach(([w, c], i) => {
      const lG = new THREE.BoxGeometry(w, 0.024, 0.008); lG.translate(-W / 2 + 0.03 - (0.3 - w) / 2 + 0.02, H / 2 - 0.11 - i * 0.085, 0.014);
      mk(g, flatPart(lG, { seed: 'h_line' + i, color: c }), 'line');
    });
  };
  const armR = makeArm(1, spatula), armL = makeArm(-1, scroll);

  // ---- legs and feet
  for (const side of [-1, 1]) {
    const lg = new THREE.CylinderGeometry(0.042, 0.046, 0.17, 5, 1);
    mk(pose, flatPart(lg, { seed: 'h_leg' + side, color: HCOL.white }), 'leg', side * 0.155, 0.11, 0.0);
    const fG = new THREE.IcosahedronGeometry(0.08, 0); fG.scale(1.05, 0.5, 1.35);
    mk(pose, flatPart(fG, { seed: 'h_foot' + side, color: HCOL.crisp, jitter: 0.004 }), 'foot', side * 0.18, 0.035, 0.035);
  }

  // ---- pose: arms by angles in the front plane (radians, 0 = to the right, counter-clockwise; sticker angle a -> -a)
  const DEF = { armR: { sh: 0.25, el: 0.3 }, armL: { sh: 2.35, el: -0.35 }, blink: 0, look: [0, 0], bounce: 0, lean: 0, spat: 0.1 };
  const REST_R = DEF.armR.sh + DEF.armR.el, REST_L = DEF.armL.sh + DEF.armL.el;
  function setPose(p0 = {}) {
    const p = Object.assign({}, DEF, p0);
    const ar = Object.assign({}, DEF.armR, p0.armR), al = Object.assign({}, DEF.armL, p0.armL);
    armR.sh.rotation.set(0, -0.25, ar.sh); armR.el.rotation.z = ar.el;
    armR.propG.rotation.z = -(ar.sh + ar.el) - (p.spat || 0);               // spatula upright, tilted by the wrist (pose.spat)
    armL.sh.rotation.set(0, 0.25, al.sh); armL.el.rotation.z = al.el;
    armL.propG.rotation.z = -(al.sh + al.el) + 0.12;                         // scroll hangs left of the hand, tilted 0.12
    for (const e of eyes) {
      e.eye.scale.y = 1 - 0.9 * K.clamp(p.blink);
      e.pupil.position.x = K.clamp(p.look[0], -1, 1) * 0.035; e.pupil.position.y = K.clamp(p.look[1], -1, 1) * 0.03;
    }
    pose.position.y = p.bounce; pose.rotation.z = p.lean;
    const sq = p.squash || 0; pose.scale.set(1 + sq * 0.5, 1 - sq, 1 + sq * 0.5);
  }
  setPose();

  // ---- triangles in a fixed order: world positions into out9 (Float32Array N*9), colours once
  const N = parts.reduce((s, o) => s + o.userData.part.n, 0);
  const COLS = new Float32Array(N * 3);   // one colour per triangle
  { let o = 0; for (const node of parts) { const p = node.userData.part; for (let i = 0; i < p.n; i++) { COLS[o * 3] = p.col[i * 9]; COLS[o * 3 + 1] = p.col[i * 9 + 1]; COLS[o * 3 + 2] = p.col[i * 9 + 2]; o++; } } }
  const v = new THREE.Vector3();
  function write(out9) {
    root.updateMatrixWorld(true);
    let o = 0;
    for (const node of parts) {
      const p = node.userData.part, m = node.matrixWorld;
      for (let i = 0; i < p.pos.length; i += 3) { v.set(p.pos[i], p.pos[i + 1], p.pos[i + 2]).applyMatrix4(m); out9[o++] = v.x; out9[o++] = v.y; out9[o++] = v.z; }
    }
  }
  // per-triangle part name (for stagger / debugging)
  const PART = []; for (const node of parts) for (let i = 0; i < node.userData.part.n; i++) PART.push(node.name);
  return { root, pose, setPose, write, N, COLS, PART, DEF, armR, armL };
}

const lerp = (a, b, k) => a + (b - a) * k;
