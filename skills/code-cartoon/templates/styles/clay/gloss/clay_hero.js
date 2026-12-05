// clay_hero.js — the channel mascot (fried-egg Socrates, engine/hero_egg.js) sculpted in plasticine: an egg of warm white
// clay ringed by a crispy brown rolled edge, yolk eyes behind glasses made of two clay rolls, a laurel of pinched leaves,
// a cream toga with a gold roll and a blue H badge, rolled arms holding a scroll and a spatula, stubby legs.
// Proportions follow hero_egg.js (eyes at 70 % of the body height, mouth at 46 %, toga up to 37 %, shoulders on the toga).
// Animation is stop-motion on twos, a table of key poses by DRAWING after the splat (r = d - D_TURN):
//   r -2..-1 the lump falls (stretched), r 0 SPLAT into a fried egg lying face up (the crispy edge appears: it «fries»),
//   r 1..4 jiggle, r 5..8 the egg stands up (curl, stretch), r 9 lands (squash), r 10..17 legs, toga, trim, badge, glasses
//   (boing), brows, smile, laurel leaf by leaf, arms roll out, scroll and spatula; r 17..30 waves; r 31 = poster pose, frozen.
import * as THREE from 'three';
import { eggProfile, leafGeometry } from './clay_geo.js';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';

export function buildHero(C) {
  const { mat, shadowy, ballGeometry, snakeGeometry, revealSnake, addSeed, D_TURN, D_POST, rngOf } = C;
  const { clamp, lerp, inv, E } = K;
  const BH = 1.5, BR = 0.6, ZS = 0.8, EK = 0.08, LEG = 0.13;
  const X0 = 1.8, Z0 = 2.0, YAW = -0.2, HS = 1.25;         // where it lands (facing a little towards the card), scale
  const COL = { white: '#F4ECDD', crisp: '#C98A3C', crispDark: '#7E4E1C', yolk: '#F39A1E', pupil: '#1C1916', toga: '#E2DACB',
    gold: '#D9A730', badge: '#2F46D8', blush: '#F28EA6', leaf: '#7FA236', leafGold: '#C9A227', olive: '#232A5A', wood: '#7A4A22',
    metal: '#9AA1A8', slot: '#5A5F66', parch: '#E9D39C', roll: '#D3B064', glass: '#1D1D22', mouth: '#4A1F18', pod: '#F7F7F4', line: '#5A3A22' };
  const M = {
    body: mat(COL.white, { fp: 0.012, fpScale: 3.0, lump: 0.012, shape: 0.016, boil: 0.07, boilBump: 0.0, cavity: 0.26, speck: 0.25, speckCol: '#E2CFA9' }),
    crisp: mat(COL.crisp, { fp: 0.008, fpScale: 5.0, lump: 0.02, lumpF: 9, shape: 0.012, cavity: 0.35, speck: 0.75, speckCol: COL.crispDark, rough: 0.62 }),
    yolk: mat(COL.yolk, { fp: 0.006, fpScale: 7, rough: 0.42, sss: 1.3, wrap: 0.55 }),
    pupil: mat(COL.pupil, { fp: 0.002, fpScale: 12, rough: 0.35, speck: 0 }),
    pod: mat(COL.pod, { fp: 0.003, fpScale: 10, rough: 0.4, speck: 0 }),
    glass: mat(COL.glass, { fp: 0.004, fpScale: 9, rough: 0.38, speck: 0.1 }),
    toga: mat(COL.toga, { fp: 0.008, fpScale: 3.4, lump: 0.008, tool: 0.007, cavity: 0.35, speck: 0.15, wrap: 0.5 }),
    gold: mat(COL.gold, { fp: 0.006, fpScale: 6, rough: 0.45, speck: 0.3, speckCol: '#9C7414' }),
    badge: mat(COL.badge, { fp: 0.006, fpScale: 6, rough: 0.5 }),
    blush: mat(COL.blush, { fp: 0.004, fpScale: 9, rough: 0.6 }),
    leaf: mat(COL.leaf, { fp: 0.005, fpScale: 8, tool: 0.004, toolF: 6 }),
    leafGold: mat(COL.leafGold, { fp: 0.005, fpScale: 8, tool: 0.004, toolF: 6 }),
    olive: mat(COL.olive, { fp: 0.003, fpScale: 10 }),
    wood: mat(COL.wood, { fp: 0.005, fpScale: 7, tool: 0.008, toolF: 5, toolDensity: 0.5 }),
    metal: mat(COL.metal, { fp: 0.006, fpScale: 6, rough: 0.48, speck: 0.15 }),
    slot: mat(COL.slot, { fp: 0.002, fpScale: 10 }),
    parch: mat(COL.parch, { fp: 0.008, fpScale: 5, cavity: 0.25 }),
    roll: mat(COL.roll, { fp: 0.006, fpScale: 6 }),
    mouth: mat(COL.mouth, { fp: 0.002, fpScale: 12, rough: 0.45, speck: 0 }),
    line: mat(COL.line, { fp: 0.002, fpScale: 12, speck: 0 }),
    hwhite: mat('#F7F2E8', { fp: 0.002, fpScale: 12, speck: 0 }),
  };
  const V = (x, y, z) => new THREE.Vector3(x, y, z);
  const rOfY = y => { const c = clamp(1 - 2 * y / BH, -1, 1), th = Math.acos(c); return BR * Math.sin(th) * (1 + EK * Math.cos(th)); };
  const surfZ = (x, y) => ZS * Math.sqrt(Math.max(0, rOfY(y) ** 2 - x * x));   // front surface of the body (local)

  // ---------- rig ----------
  const root = new THREE.Group(); root.position.set(X0, 0, Z0); root.rotation.y = YAW; root.scale.setScalar(HS);
  const lift = new THREE.Group(); root.add(lift);                  // rises on the legs
  const rig = new THREE.Group(); lift.add(rig);                     // splat / stand-up rotation + squash (pivot = body centre)
  const body = new THREE.Group(); body.position.y = -BH / 2; rig.add(body);   // body-local coordinates: bottom of the egg at y = 0
  const bodyGeo = addSeed(new THREE.LatheGeometry(eggProfile(BH, BR, 48, EK), 72), 'hbody');
  bodyGeo.scale(1, 1, ZS);
  const bodyMesh = shadowy(new THREE.Mesh(bodyGeo, M.body)); body.add(bodyMesh);
  // crispy rolled edge around the silhouette (z = 0 plane), frilly
  const rimPts = [];
  // rebuild the loop properly: right side bottom->top, then left side top->bottom
  rimPts.length = 0;
  for (let i = 0; i <= 60; i++) { const th = i / 60 * Math.PI, y = BH * (1 - Math.cos(th)) / 2; rimPts.push(V(BR * Math.sin(th) * (1 + EK * Math.cos(th)) + 0.024, y, 0)); }
  for (let i = 59; i >= 1; i--) { const th = i / 60 * Math.PI, y = BH * (1 - Math.cos(th)) / 2; rimPts.push(V(-(BR * Math.sin(th) * (1 + EK * Math.cos(th)) + 0.024), y, 0)); }
  rimPts.push(rimPts[0].clone(), rimPts[1].clone(), rimPts[2].clone());   // overlap: the roll's two ends pressed together
  const rimSm = new THREE.CatmullRomCurve3(rimPts, false, 'centripetal').getSpacedPoints(260);
  const rim = shadowy(new THREE.Mesh(snakeGeometry(rimSm, { r: 0.062, radial: 12, up: V(0, 0, 1), id: 'hrim', rVar: 0.1, wobble: 0.12, frill: 0.28 }), M.crisp));
  body.add(rim);

  // ---------- face ----------
  const EYE_Y = 0.70 * BH, EYE_X = 0.235, YR = 0.145;
  const face = new THREE.Group(); body.add(face);
  const eyes = [-1, 1].map(s => {
    const g = new THREE.Group(); const zs = surfZ(EYE_X, EYE_Y);
    g.position.set(s * EYE_X, EYE_Y, zs - YR * 0.18);
    const yolk = shadowy(new THREE.Mesh(ballGeometry(YR, 'yolk' + s, 32), M.yolk)); yolk.scale.z = 0.6; g.add(yolk);
    const pupil = shadowy(new THREE.Mesh(ballGeometry(0.052, 'pupil' + s, 20), M.pupil)); g.add(pupil);
    const glint = new THREE.Mesh(ballGeometry(0.017, 'glint' + s, 12), M.pod); g.add(glint);
    face.add(g);
    return { g, yolk, pupil, glint, s };
  });
  // glasses: two clay rolls + bridge + temples
  const glasses = new THREE.Group(); glasses.position.set(0, EYE_Y, surfZ(0, EYE_Y) + 0.02); face.add(glasses);
  const ringGeo = s => {
    const pts = []; for (let i = 0; i <= 64; i++) { const a = Math.PI * 0.62 + i / 64 * Math.PI * 2.08; pts.push(V(s * EYE_X + 0.185 * Math.cos(a), 0.185 * Math.sin(a), 0)); }
    return snakeGeometry(pts, { r: 0.026, radial: 10, up: V(0, 0, 1), id: 'gring' + s, rVar: 0.08, wobble: 0.05 });
  };
  [-1, 1].forEach(s => { const m = shadowy(new THREE.Mesh(ringGeo(s), M.glass)); m.position.z = -0.01 + (surfZ(EYE_X, EYE_Y) - surfZ(0, EYE_Y)) + 0.07; glasses.add(m); });
  const bridgeZ = (surfZ(EYE_X, EYE_Y) - surfZ(0, EYE_Y)) + 0.06;
  glasses.add(shadowy(new THREE.Mesh(snakeGeometry(new THREE.CatmullRomCurve3([V(-0.06, 0.0, bridgeZ), V(0, 0.035, bridgeZ + 0.01), V(0.06, 0.0, bridgeZ)]).getSpacedPoints(16), { r: 0.022, radial: 8, id: 'gbr' }), M.glass)));
  [-1, 1].forEach(s => {
    const x1 = s * (EYE_X + 0.185), z1 = surfZ(Math.abs(x1) - 0.02, EYE_Y) - surfZ(0, EYE_Y) + 0.03;
    const x2 = s * (rOfY(EYE_Y) * 0.98), z2 = -surfZ(0, EYE_Y) + 0.05;
    const pts = new THREE.CatmullRomCurve3([V(x1, 0.02, z1), V(s * (rOfY(EYE_Y) * 0.93), 0.04, z1 * 0.4 - 0.05), V(x2, 0.05, z2 + 0.25)]).getSpacedPoints(16);
    glasses.add(shadowy(new THREE.Mesh(snakeGeometry(pts, { r: 0.02, radial: 8, id: 'gtm' + s }), M.glass)));
  });
  // brows, mouth (smile and «o»), blush, pods
  const brows = [-1, 1].map(s => {
    const y = EYE_Y + 0.27, pts = [];
    for (let i = 0; i <= 12; i++) { const u = i / 12, x = s * (EYE_X - 0.11 + 0.22 * u); pts.push(V(x, y + 0.035 * Math.sin(u * Math.PI) - (s > 0 ? 0 : 0), surfZ(Math.abs(x), y) + 0.012)); }
    const m = shadowy(new THREE.Mesh(snakeGeometry(pts, { r: 0.022, radial: 8, id: 'brow' + s }), M.mouth)); face.add(m); return m;
  });
  const MOUTH_Y = 0.46 * BH;
  const smilePts = []; for (let i = 0; i <= 16; i++) { const u = i / 16, x = -0.14 + 0.28 * u, y = MOUTH_Y + 0.06 * (1 - Math.sin(u * Math.PI)) - 0.0; smilePts.push(V(x, y, surfZ(Math.abs(x), y) + 0.014)); }
  const smile = shadowy(new THREE.Mesh(snakeGeometry(smilePts, { r: 0.026, radial: 8, id: 'smile' }), M.mouth)); face.add(smile);
  const oPts = []; for (let i = 0; i <= 40; i++) { const a = -Math.PI / 2 + i / 40 * Math.PI * 2.1; const x = 0.055 * Math.cos(a), y = MOUTH_Y + 0.02 + 0.07 * Math.sin(a); oPts.push(V(x, y, surfZ(Math.abs(x), y) + 0.014)); }
  const omouth = shadowy(new THREE.Mesh(snakeGeometry(oPts, { r: 0.024, radial: 8, id: 'omouth' }), M.mouth)); face.add(omouth);
  const blush = [-1, 1].map(s => { const x = s * 0.37, y = 0.6 * BH; const m = shadowy(new THREE.Mesh(ballGeometry(0.075, 'blush' + s, 20), M.blush)); m.position.set(x, y, surfZ(0.37, y) - 0.012); m.scale.set(1.25, 0.65, 0.35); face.add(m); return m; });
  const pods = [-1, 1].map(s => { const m = shadowy(new THREE.Mesh(ballGeometry(0.05, 'pod' + s, 16), M.pod)); m.position.set(s * (rOfY(EYE_Y) + 0.05), EYE_Y - 0.02, 0.06); m.scale.set(0.9, 1.15, 0.9); face.add(m); return m; });

  // ---------- laurel ----------
  const laurel = new THREE.Group(); body.add(laurel);
  const lpt = s => {        // s in [-1, 1]: left ear -> over the top (a little to the front) -> right ear, on the surface
    const phi = s * Math.PI * 0.52, y = 0.76 * BH + (0.975 * BH - 0.76 * BH) * Math.pow(Math.cos(s * Math.PI / 2), 0.8);
    const r = rOfY(y) + 0.012; return V(r * Math.sin(phi), y, ZS * r * Math.cos(phi) + 0.01);
  };
  const leaves = [];
  const NL = 16;
  for (let j = 0; j < NL; j++) {
    const s = -0.96 + 1.92 * (j + 0.5) / NL, p = lpt(s), p2 = lpt(s + 0.02), tg = p2.clone().sub(p).normalize();
    const g = new THREE.Group(); g.position.copy(p);
    const m = shadowy(new THREE.Mesh(leafGeometry(0.27, 0.11, 0.038, 'leaf' + j), j % 2 ? M.leafGold : M.leaf));
    // the leaf points along the band towards the top, tilted outward from the surface
    const out = p.clone().setY(0).normalize(); out.y = 0.8; out.normalize();
    const dir = tg.clone().multiplyScalar(Math.sign(-s) || 1).add(out.clone().multiplyScalar(0.55)).normalize();
    m.quaternion.setFromUnitVectors(V(1, 0, 0), dir);
    m.position.copy(dir.clone().multiplyScalar(0.11));
    g.add(m); laurel.add(g); leaves.push(g);
  }
  const olive = shadowy(new THREE.Mesh(ballGeometry(0.05, 'olive', 16), M.olive)); olive.position.copy(lpt(0)).add(V(0, 0.02, 0.04)); laurel.add(olive);

  // ---------- toga, trim, sash, badge ----------
  const TOGA_Y = 0.37 * BH;
  const togaProf = [];
  for (let i = 0; i <= 24; i++) { const y = 0.012 + (TOGA_Y - 0.012) * i / 24; togaProf.push(new THREE.Vector2(rOfY(y) + 0.028, y)); }
  const togaGeo = new THREE.LatheGeometry(togaProf, 96);
  { const p = togaGeo.attributes.position; for (let i = 0; i < p.count; i++) { const x = p.getX(i), z = p.getZ(i), y = p.getY(i), ph = Math.atan2(x, z); const f = 1 + (0.055 * Math.cos(11 * ph + 0.4 * Math.sin(3 * ph)) + 0.02 * Math.cos(23 * ph + 1.3)) * clamp(1.15 - y / TOGA_Y * 0.55, 0, 1); p.setXYZ(i, x * f, y, z * f * ZS); } togaGeo.computeVertexNormals(); }
  addSeed(togaGeo, 'toga');
  const toga = new THREE.Group(); body.add(toga);
  const togaMesh = shadowy(new THREE.Mesh(togaGeo, M.toga)); togaMesh.material.side = THREE.DoubleSide; toga.add(togaMesh);
  const trimPts = []; for (let i = 0; i <= 96; i++) { const a = i / 96 * Math.PI * 2.04, r = rOfY(TOGA_Y) + 0.04; trimPts.push(V(r * Math.sin(a), TOGA_Y + 0.004 * Math.sin(a * 7), ZS * r * Math.cos(a))); }
  const trim = shadowy(new THREE.Mesh(snakeGeometry(trimPts, { r: 0.032, radial: 10, up: V(0, 1, 0), id: 'trim', rVar: 0.12 }), M.gold)); toga.add(trim);
  const sashPts = []; for (let i = 0; i <= 18; i++) { const u = i / 18, x = lerp(0.36, -0.4, u), y = lerp(TOGA_Y - 0.02, 0.14, u) - 0.05 * Math.sin(u * Math.PI); sashPts.push(V(x, y, ZS * (rOfY(y) + 0.03) * Math.cos(Math.asin(clamp(x / (rOfY(y) + 0.03), -1, 1))) + 0.012)); }
  toga.add(shadowy(new THREE.Mesh(snakeGeometry(sashPts, { r: 0.03, radial: 8, id: 'sash', rVar: 0.15 }), mat('#DCCFB6', { fp: 0.006, fpScale: 6 }))));
  const badge = new THREE.Group(); badge.position.set(0.02, 0.37, ZS * (rOfY(0.37) + 0.028) + 0.045); toga.add(badge);   // on top of the sash
  badge.add(shadowy(new THREE.Mesh(addSeed(new RoundedBoxGeometry(0.22, 0.22, 0.06, 3, 0.022), 'badge'), M.badge)));
  [[[-0.05, -0.055], [-0.05, 0.055]], [[0.05, -0.055], [0.05, 0.055]], [[-0.05, 0.0], [0.05, 0.0]]].forEach((seg, i) => {
    const pts = new THREE.CatmullRomCurve3(seg.map(([x, y]) => V(x, y, 0.04))).getSpacedPoints(8);
    badge.add(shadowy(new THREE.Mesh(snakeGeometry(pts, { r: 0.016, radial: 8, id: 'hH' + i }), M.hwhite)));
  });

  // ---------- legs ----------
  const legs = [-1, 1].map(s => {
    const g = new THREE.Group(); g.position.set(s * 0.17, 0, 0.02); root.add(g);
    const pts = new THREE.CatmullRomCurve3([V(0, LEG + 0.12, 0), V(s * 0.012, LEG * 0.55, 0.01), V(s * 0.03, 0.045, 0.02)]).getSpacedPoints(12);
    g.add(shadowy(new THREE.Mesh(snakeGeometry(pts, { r: 0.05, radial: 10, id: 'leg' + s }), M.body)));
    const foot = shadowy(new THREE.Mesh(ballGeometry(0.085, 'foot' + s, 20), M.crisp)); foot.position.set(s * 0.045, 0.045, 0.06); foot.scale.set(1.15, 0.6, 1.45); g.add(foot);
    return g;
  });

  // ---------- arms (snakes rebuilt per pose, cached), scroll, spatula ----------
  const SH = { 1: V(0.57, TOGA_Y + 0.02, 0.05), [-1]: V(-0.57, TOGA_Y + 0.02, 0.05) };
  const armCache = new Map();
  function armChain(side, a1, a2) {
    const s = SH[side], l1 = 0.26, l2 = 0.25;
    const el = V(s.x + side * Math.cos(a1) * l1, s.y + Math.sin(a1) * l1, s.z + 0.06);
    const hd = V(el.x + side * Math.cos(a2) * l2, el.y + Math.sin(a2) * l2, el.z + 0.05);
    return { s, el, hd };
  }
  function armMesh(side, a1, a2) {
    const k = side + '|' + a1.toFixed(3) + '|' + a2.toFixed(3);
    if (!armCache.has(k)) {
      const { s, el, hd } = armChain(side, a1, a2);
      const pts = new THREE.CatmullRomCurve3([s.clone().add(V(-side * 0.06, 0, -0.02)), s, el, hd], false, 'centripetal').getSpacedPoints(26);
      armCache.set(k, snakeGeometry(pts, { r: 0.052, radial: 10, id: 'arm' + side, rVar: 0.1 }));
    }
    return armCache.get(k);
  }
  const arms = [-1, 1].map(side => {
    const m = shadowy(new THREE.Mesh(armMesh(side, -1.0, -1.3), M.crisp)); body.add(m);
    const hand = shadowy(new THREE.Mesh(ballGeometry(0.075, 'hand' + side, 20), M.crisp)); body.add(hand);
    return { side, m, hand };
  });
  // scroll (left hand)
  const scroll = new THREE.Group(); body.add(scroll);
  {
    const sheetGeo = addSeed(new THREE.BoxGeometry(0.34, 0.4, 0.03, 6, 6, 1), 'sheet');
    const p = sheetGeo.attributes.position; for (let i = 0; i < p.count; i++) p.setZ(i, p.getZ(i) + 0.05 * Math.cos(p.getX(i) / 0.34 * Math.PI)); sheetGeo.computeVertexNormals();
    const sheet = shadowy(new THREE.Mesh(sheetGeo, M.parch)); scroll.add(sheet);
    [-1, 1].forEach(s => { const r = shadowy(new THREE.Mesh(addSeed(new THREE.CapsuleGeometry(0.036, 0.36, 6, 14), 'roll' + s), M.roll)); r.rotation.z = Math.PI / 2; r.position.set(0, s * 0.21, 0.02); scroll.add(r); });
    [[-0.11, 0.08, 0.13], [-0.11, 0.0, 0.18], [-0.11, -0.08, 0.1]].forEach(([x, y, w], i) => {
      const pts = []; for (let k = 0; k <= 10; k++) { const u = k / 10; pts.push(V(x + w * u, y + 0.008 * Math.sin(u * 9 + i), 0.036 + 0.05 * Math.cos((x + w * u) / 0.34 * Math.PI) * 0.9)); }
      scroll.add(shadowy(new THREE.Mesh(snakeGeometry(pts, { r: 0.011, radial: 6, id: 'sl' + i }), i === 2 ? mat('#1FA2D8', { fp: 0.002, fpScale: 12 }) : M.line)));
    });
  }
  // spatula (right hand)
  const spat = new THREE.Group(); body.add(spat);
  {
    const handle = shadowy(new THREE.Mesh(addSeed(new THREE.CapsuleGeometry(0.03, 0.4, 6, 12), 'handle'), M.wood)); handle.position.y = 0.2; spat.add(handle);
    const head = shadowy(new THREE.Mesh(addSeed(new RoundedBoxGeometry(0.3, 0.34, 0.045, 3, 0.02), 'shead'), M.metal)); head.position.y = 0.58; spat.add(head);
    [-0.08, 0, 0.08].forEach((x, i) => { const sl = shadowy(new THREE.Mesh(addSeed(new RoundedBoxGeometry(0.038, 0.2, 0.03, 2, 0.012), 'slot' + i), M.slot)); sl.position.set(x, 0.6, 0.02); spat.add(sl); });
  }

  // ---------- crumbs from the splat ----------
  const crumbs = [];
  {
    const r = rngOf('crumbs');
    for (let i = 0; i < 11; i++) {
      const a = (i / 11) * Math.PI * 2 + r() * 0.5, sp = 0.9 + r() * 1.1, up = 1.4 + r() * 1.4, rad = 0.025 + r() * 0.03;
      const c = [COL.white, COL.crisp, COL.yolk, COL.white][i % 4];
      const m = shadowy(new THREE.Mesh(ballGeometry(rad, 'crumb' + i, 14), mat(c, { fp: 0.004, fpScale: 9 })));
      m.scale.y = 0.8; root.add(m);
      crumbs.push({ m, a, sp, up, rad });
    }
  }

  // ---------- poses ----------
  // r: [rotX, sx, sy, sz, yc (null = on the floor)]  — lying face up has rotX = -pi/2 (local z = world up)
  const HP = -Math.PI / 2;
  const KEYS = {
    [-2]: [HP, 0.56, 0.56, 0.80, 2.9], [-1]: [HP, 0.48, 0.48, 1.0, 1.45],
    0: [HP, 1.27, 1.22, 0.11, null], 1: [HP, 1.13, 1.09, 0.24, null], 2: [HP, 1.23, 1.19, 0.15, null], 3: [HP, 1.18, 1.14, 0.19, null], 4: [HP, 1.2, 1.16, 0.17, null],
    5: [-1.25, 1.08, 1.08, 0.36, null], 6: [-0.75, 0.93, 1.12, 0.68, null], 7: [-0.28, 0.87, 1.19, 0.88, null], 8: [0.07, 0.85, 1.23, 0.86, 0.06],
    9: [0.0, 1.13, 0.86, 1.10, null], 10: [-0.02, 0.95, 1.06, 0.97, null], 11: [0.0, 1.02, 0.98, 1.01, null],
  };
  function bodyPose(r) {
    if (r >= 12) return [0, 1, 1, 1, null];
    return KEYS[r];
  }
  // arm angles (a1 upper arm from the horizontal, a2 forearm; side mirrored); wave at 1.7 Hz = a 7-drawing cycle
  function armAngles(side, r) {
    if (side < 0) { const idle = r >= 17 && r < 31 ? 0.05 * Math.sin(r * 0.9) : 0; return [-0.75 + idle, 0.25 + idle]; }   // holds the scroll in front
    if (r < 16) return [-0.95, -1.25];
    const up = E.ioQ(inv(16, 18, r));
    if (r >= 31) return [1.0, 1.55];                                // the poster pose: spatula up
    const w = r >= 19 ? Math.sin((r - 19) / 7 * Math.PI * 2) : 0;
    return [lerp(-0.95, 1.0, up), lerp(-1.25, 1.55, up) + 0.62 * w * inv(18, 20, r)];
  }
  const vis = (o, k, sq = 1) => { o.visible = k > 0.001; if (o.visible) o.scale.set(k, k, k * sq); };
  // pop: a part is pressed on — 0 before, overshoot on its first drawing, settle after
  const pop = (r, r0, big = 1.35) => (r < r0 ? 0 : r === r0 ? big : r === r0 + 1 ? 0.9 : 1);

  function update(d) {
    const r = d - D_TURN;
    root.visible = r >= -2;
    if (!root.visible) return;
    const rq = Math.min(r, 31);                                        // after the poster pose nothing changes (but the boil)
    const [rx, sx, sy, sz, yc] = bodyPose(rq);
    rig.rotation.set(rx, 0, 0);
    rig.scale.set(sx, sy, sz);
    // body centre height: lying -> half the (squashed) thickness; upright -> half the (squashed) height (+ legs)
    const kUp = clamp(1 - Math.abs(rx) / (Math.PI / 2), 0, 1);
    const halfT = ZS * BR * sz, halfH = BH / 2 * sy;
    const hc = lerp(halfT, halfH, kUp) * 1.0 + (Math.abs(rx) > 0.01 && Math.abs(rx) < 1.5 ? 0.1 * Math.sin(kUp * Math.PI) : 0);
    rig.position.set(0, yc != null && r < 0 ? yc : hc + (yc || 0), 0);
    const legK = r < 10 ? 0 : r === 10 ? 0.6 : r === 11 ? 1.12 : 1;
    lift.position.y = LEG * Math.min(1, legK);
    legs.forEach(g => vis(g, legK));
    // splat state: the clay is lumpier and re-sculpted more; the crispy edge appears ON the splat (it fries)
    const splatK = r >= 0 && r < 9 ? 1 - r / 9 : 0;
    M.body.userData.U.uShapeAmp.value = 0.016 + 0.05 * splatK;
    M.body.userData.U.uBoilAmt.value = r < 12 ? 0.16 : 0.07;
    rim.visible = r >= 0;
    // face parts
    eyes.forEach(e => {
      e.g.scale.set(1, 1, clamp(0.3 / sz, 1, 2.6));                 // on the splatted egg the yolks stay domed
      const look = r < 5 ? [0, 0.9] : r < 12 ? [Math.sin(r * 1.7) * 0.8, 0.2] : r >= 31 ? [-0.25, 0.05] : [-0.2 + 0.15 * Math.sin(r * 0.5), 0.08];
      const blink = r === 24 ? 0.12 : 1;
      e.yolk.scale.set(1, blink, 0.6);
      e.pupil.visible = e.glint.visible = blink > 0.5;
      e.pupil.position.set(look[0] * 0.05, look[1] * 0.05, YR * 0.6 * 0.82);
      e.glint.position.set(look[0] * 0.05 - 0.018, look[1] * 0.05 + 0.02, YR * 0.6 * 0.82 + 0.04);
    });
    const gk = pop(r, 12, 1.5); vis(glasses, gk === 0.9 ? 0.86 : r === 14 ? 1.07 : gk);
    glasses.rotation.z = r === 12 ? 0.35 : r === 13 ? -0.12 : 0;
    brows.forEach(b => (b.visible = r >= 13));
    smile.visible = r >= 13; omouth.visible = r >= 5 && r < 13;
    blush.forEach(b => (b.visible = r >= 13));
    pods.forEach(p => vis(p, pop(r, 12, 1.3)));
    leaves.forEach((l, j) => { const k = pop(r, 13 + Math.floor(j / 4), 1.5); l.visible = k > 0; if (l.visible) l.scale.setScalar(k); });
    vis(olive, pop(r, 16, 1.6));
    // toga grows up from the bottom, then trim and badge
    const tk = r < 10 ? 0 : r === 10 ? 0.45 : r === 11 ? 1.06 : 1;
    toga.visible = tk > 0; toga.scale.set(1, tk, 1);
    trim.visible = r >= 12; badge.visible = r >= 12; if (badge.visible) badge.scale.setScalar(pop(r, 12, 1.4));
    // arms roll out from the shoulders, then props
    arms.forEach(a => {
      const [a1, a2] = armAngles(a.side, rq);
      a.m.geometry = armMesh(a.side, a1, a2);
      const f = r < 14 ? 0 : r === 14 ? 0.5 : 1;
      revealSnake(a.m, f);
      const { hd } = armChain(a.side, a1, a2);
      a.hand.position.copy(hd); vis(a.hand, r < 15 ? 0 : r === 15 ? 1.3 : 1);
      if (a.side < 0) { scroll.position.copy(hd).add(V(-0.12, 0.02, 0.08)); scroll.rotation.set(0, 0.35, -0.12); vis(scroll, pop(r, 16, 1.25)); }
      else { spat.position.copy(hd).add(V(0, 0, 0.04)); spat.rotation.set(0, 0.15, (a2 - Math.PI / 2) * 0.95 - 0.05); vis(spat, pop(r, 17, 1.25)); }
    });
    // whole-body replacement jitter (re-posed by hand every drawing; small on the poster)
    const jr = rngOf('hjit', d), ja = r >= 31 ? 0.0025 : r >= 12 ? 0.006 : 0.012;
    root.position.set(X0 + (2 * jr() - 1) * ja, 0, Z0 + (2 * jr() - 1) * ja);
    root.rotation.set(0, YAW + (2 * jr() - 1) * ja * 1.5, (2 * jr() - 1) * ja * 0.8);
    // the wave sways the body a little (on twos)
    if (r >= 19 && r < 31) rig.rotation.z = -0.045 * Math.sin((r - 19) / 7 * Math.PI * 2);
    // crumbs: thrown on the splat, land and stay
    crumbs.forEach((c, i) => {
      c.m.visible = r >= 0;
      if (!c.m.visible) return;
      const tau = Math.min(r, 6) / 12 * 1.25, x = Math.cos(c.a) * c.sp * tau * 1.4, z = Math.sin(c.a) * c.sp * tau * 0.9;
      let y = 0.05 + c.up * tau - 4.9 * tau * tau * 1.6;
      if (y < c.rad * 0.8 || r >= 6) y = c.rad * 0.8;
      c.m.position.set(x * 1.0, y, z * 1.0 + 0.1);
    });
  }

  function cues(cueD) {
    const T = D_TURN;
    cueD(T, 'sizzle', 0.45);
    cueD(T + 1, 'wobble', 0.5);
    [3, 4, 5].forEach((k, i) => cueD(T + k, 'tick', 0.25 - i * 0.05));
    cueD(T + 5, 'stretch', 0.55);
    cueD(T + 9, 'plop', 0.8, { p: 196 });
    cueD(T + 10, 'pop', 0.45, { p: 1.0 });
    cueD(T + 10, 'flap', 0.4);
    cueD(T + 12, 'boing', 0.75);
    cueD(T + 12, 'pop', 0.35, { p: 1.25 });
    const LN = [784, 880, 988, 1175];
    [13, 14, 15, 16].forEach((k, i) => cueD(T + k, 'pip', 0.45, { p: LN[i] }));
    cueD(T + 14, 'squish', 0.45);
    cueD(T + 17, 'pop', 0.35, { p: 1.5 });
    for (let w = 0; w < 2; w++) cueD(T + 19 + w * 7 + 1, 'swish', 0.32);
  }

  return { group: root, update, cues, X0, Z0 };
}
