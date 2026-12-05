// lp_world.js — the low-poly sunset world: gradient sky dome, faceted sun, fog, terrain with a lake bed, faceted lake
// (your-server waves + ripple rings, re-faceted every frame), cone and round trees, rocks, an island, mountains, clouds, birds.
// All static geometry is built once (seeded); per frame only the lake, clouds and birds move (functions of t).
import * as THREE from 'three';
import { flatPart, partMesh, mergeParts, hexLin } from './lp_mesh.js';

const { rngOf, clamp, lerp, inv } = K;

// ---------------------------------------------------------------- palette (sRGB hex -> linear in THREE.Color)
export const PAL = {
  indigo: '#2E3A6E', violet: '#6C5B9E', mauve: '#C77DA3', coral: '#F59E8B', apricot: '#FFD08A', cream: '#FFF3DC',
  teal: '#3E8A7E', sage: '#8CC59A',
  // derived shades (not new hues): shadowed / lit variants of the seven
  tealDeep: '#2C6B66', sageLight: '#A9D6A6', sand: '#EBC9A2', rose: '#E7A1B0', plum: '#4B3F78', snow: '#F7E9EE',
};
export const C = Object.fromEntries(Object.entries(PAL).map(([k, v]) => [k, hexLin(v)]));

// ---------------------------------------------------------------- lake and terrain shape
export const LAKE = { cx: 0, cz: -1.2, rx: 8.2, rz: 5.6 };
export const ISLAND = { x: 0, z: 0.6, top: 0.24 };
const lakeE = (x, z) => ((x - LAKE.cx) / LAKE.rx) ** 2 + ((z - LAKE.cz) / LAKE.rz) ** 2;
const HILLS = [   // gaussian hills: x, z, height, radius
  [-14, -12, 3.2, 5.5], [-6, -13.5, 2.4, 4.5], [3, -15, 3.6, 6.0], [12, -12.5, 2.8, 5.0], [19, -9, 2.2, 5.5],
  [-19, -6, 2.6, 5.0], [-21, 3, 1.8, 5.0], [17, 1.5, 1.6, 4.5], [22, -2, 2.4, 5.0], [8, -10, 1.5, 3.2],
  [-9, -9.5, 1.2, 3.0], [-12, 6, 1.1, 4.0], [12, 7.5, 0.9, 4.0], [27, -15, 4.0, 7.0], [-28, -14, 4.2, 7.0],
];
export function groundH(x, z) {
  const e = lakeE(x, z);
  let h;
  if (e < 1) h = -0.42 * (1 - e) - 0.06;                                   // lake bed (under the water plane)
  else h = 0.12 + Math.min(1, (e - 1) * 0.9) * 0.22;                        // shore rises
  for (const [hx, hz, hh, hr] of HILLS) h += hh * Math.exp(-((x - hx) ** 2 + (z - hz) ** 2) / (hr * hr)) * clamp((e - 1.05) * 2.2);
  h += 0.18 * Math.sin(x * 0.31 + 1.7) * Math.sin(z * 0.27 + 0.4) * clamp((e - 1.1) * 1.5);
  // the island under the hero
  const di = Math.hypot(x - ISLAND.x, z - ISLAND.z);
  if (di < 1.6) h = Math.max(h, lerp(ISLAND.top, -0.3, clamp((di - 0.55) / 1.0)));
  return h;
}

// ---------------------------------------------------------------- the sky
const SKY_STOPS = [[-0.05, PAL.apricot], [0.0, PAL.apricot], [0.035, PAL.coral], [0.10, PAL.mauve], [0.22, PAL.violet], [0.5, PAL.indigo], [1.0, PAL.indigo]];
export const SUN_DIR = new THREE.Vector3(0.2, 0.27, -1).normalize();
function skyMaterial(glow = 0.55) {
  const cols = SKY_STOPS.map(s => new THREE.Color(s[1]));
  return new THREE.ShaderMaterial({
    side: THREE.BackSide, depthWrite: false, fog: false,
    uniforms: {
      uE: { value: SKY_STOPS.map(s => s[0]) }, uC: { value: cols }, uSun: { value: SUN_DIR.clone() },
      uGlow: { value: new THREE.Color('#FFB27A').multiplyScalar(glow) },
    },
    vertexShader: 'varying vec3 vD; void main(){ vD = normalize(position); gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); gl_Position.z = gl_Position.w; }',
    fragmentShader: `uniform float uE[7]; uniform vec3 uC[7]; uniform vec3 uSun; uniform vec3 uGlow; varying vec3 vD;
      void main(){
        vec3 d = normalize(vD); float e = d.y;
        vec3 c = uC[0];
        for (int i = 0; i < 6; i++) { float k = clamp((e - uE[i]) / (uE[i + 1] - uE[i]), 0.0, 1.0); if (e >= uE[i]) c = mix(uC[i], uC[i + 1], smoothstep(0.0, 1.0, k)); }
        float g = max(dot(d, uSun), 0.0);
        c += uGlow * (pow(g, 40.0) * 0.9 + pow(g, 6.0) * 0.25) * smoothstep(-0.05, 0.2, e + 0.1);
        gl_FragColor = vec4(c, 1.0);
      }`,
  });
}

// faceted sun: a 14-gon fan, every facet its own warm shade (unlit, HDR so the bloom gives a soft glow)
function sunMesh() {
  const N = 14, R = 11.5, pos = [], col = [];
  const top = hexLin('#FFE7A8'), bot = hexLin('#FF9C7A');
  const r = rngOf('sun');
  for (let i = 0; i < N; i++) {
    const a0 = (i / N) * Math.PI * 2 + 0.11, a1 = ((i + 1) / N) * Math.PI * 2 + 0.11;
    const p0 = [Math.cos(a0) * R, Math.sin(a0) * R, 0], p1 = [Math.cos(a1) * R, Math.sin(a1) * R, 0];
    const cy = (Math.sin(a0) + Math.sin(a1)) / 2;
    const c = top.clone().lerp(bot, 0.5 - cy * 0.5).multiplyScalar(1.45 + 0.12 * (r() - 0.5));
    pos.push(0, 0, 0, ...p0, ...p1);
    // inner facet ring: the centre a little brighter
    for (let k = 0; k < 3; k++) col.push(c.r, c.g, c.b);
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  g.setAttribute('color', new THREE.Float32BufferAttribute(col, 3));
  const m = new THREE.Mesh(g, new THREE.MeshBasicMaterial({ vertexColors: true, fog: false, toneMapped: true, depthWrite: false }));
  m.position.copy(SUN_DIR.clone().multiplyScalar(160));
  m.lookAt(0, 0, 0);
  m.renderOrder = -1;
  return m;
}

// ---------------------------------------------------------------- terrain (one mesh, faces coloured by height/slope)
function terrainPart() {
  const NX = 78, NZ = 62, X0 = -40, X1 = 40, Z0 = -46, Z1 = 16;
  const r = rngOf('terrain');
  const V = [];
  for (let j = 0; j <= NZ; j++) for (let i = 0; i <= NX; i++) {
    const jx = (r() - 0.5) * 0.7, jz = (r() - 0.5) * 0.7;           // draw first
    const edge = i === 0 || j === 0 || i === NX || j === NZ;
    const x = lerp(X0, X1, i / NX) + (edge ? 0 : jx * (X1 - X0) / NX), z = lerp(Z0, Z1, j / NZ) + (edge ? 0 : jz * (Z1 - Z0) / NZ);
    V.push([x, groundH(x, z), z]);
  }
  const pos = [], col = [];
  const cS = C.sand, cG = C.sage, cGL = C.sageLight, cT = C.teal, cTD = C.tealDeep, cR = C.rose, cM = C.mauve;
  const tmp = new THREE.Color();
  const face = (a, b, c) => {
    const A = V[a], B = V[b], Cc = V[c];
    const cy = (A[1] + B[1] + Cc[1]) / 3, cx = (A[0] + B[0] + Cc[0]) / 3, cz = (A[2] + B[2] + Cc[2]) / 3;
    const ux = B[0] - A[0], uy = B[1] - A[1], uz = B[2] - A[2], vx = Cc[0] - A[0], vy = Cc[1] - A[1], vz = Cc[2] - A[2];
    const nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx, nl = Math.hypot(nx, ny, nz) || 1;
    const slope = 1 - Math.abs(ny / nl);
    const q = rngOf('tf', a, b)();
    if (cy < 0.0) tmp.copy(cS).lerp(cTD, 0.5);                                  // under water (hidden)
    else if (cy < 0.2 && lakeE(cx, cz) < 1.45) tmp.copy(cS).lerp(cGL, q * 0.25);  // sandy shore ring
    else if (cy < 1.0) tmp.copy(cG).lerp(cGL, q * 0.6);
    else if (cy < 2.2) tmp.copy(cT).lerp(cG, q * 0.5);
    else tmp.copy(cTD).lerp(cT, q * 0.6);
    if (slope > 0.42 && cy > 0.6) tmp.lerp(cR, 0.35 + 0.2 * q);                 // steep faces: rosy rock
    if (cz < -24) tmp.lerp(cM, clamp((-24 - cz) / 18) * 0.5);                    // far fields go mauve
    pos.push(...A, ...B, ...Cc);
    for (let k = 0; k < 3; k++) col.push(tmp.r, tmp.g, tmp.b);
  };
  for (let j = 0; j < NZ; j++) for (let i = 0; i < NX; i++) {
    const a = j * (NX + 1) + i, b = a + 1, c = a + NX + 1, d = c + 1;
    if ((i + j) % 2) { face(a, c, b); face(b, c, d); } else { face(a, c, d); face(a, d, b); }
  }
  return { pos: new Float32Array(pos), col: new Float32Array(col), n: pos.length / 9 };
}

// ---------------------------------------------------------------- trees, rocks, island, mountains, clouds
function coneTree(seed, h) {
  const r = rngOf('tree', seed);
  const parts = [];
  const trunk = flatPart(new THREE.CylinderGeometry(0.07 * h, 0.1 * h, 0.5 * h, 5, 1), { seed: seed + 't', color: '#7B5A55', jitter: 0.01 * h });
  parts.push([trunk, new THREE.Matrix4().makeTranslation(0, 0.25 * h, 0)]);
  const tiers = 2 + (r() < 0.5 ? 1 : 0);
  const base = [C.teal, C.tealDeep, hexLin('#4F9A84')][Math.floor(r() * 3)];
  for (let k = 0; k < tiers; k++) {
    const rad = (0.62 - k * 0.14) * h, ch = (0.95 - k * 0.12) * h, y = (0.45 + k * 0.42) * h;
    const seg = 6 + (r() < 0.5 ? 1 : 0);
    const cone = flatPart(new THREE.ConeGeometry(rad, ch, seg, 1), {
      seed: seed + 'c' + k, jitter: 0.05 * h,
      colorFn: (cen, n) => base.clone().lerp(C.sage, 0.12 * (n.y > 0.5 ? 1 : 0) + 0.15 * r()),
    });
    parts.push([cone, new THREE.Matrix4().makeRotationY(r() * 3).setPosition(0, y + ch / 2 - 0.1 * h, 0)]);
  }
  return mergeParts(parts);
}
function roundTree(seed, h) {
  const r = rngOf('rtree', seed);
  const trunk = flatPart(new THREE.CylinderGeometry(0.06 * h, 0.09 * h, 0.7 * h, 5, 1), { seed: seed + 't', color: '#7B5A55', jitter: 0.01 * h });
  const pink = r() < 0.5;
  const crown = flatPart(new THREE.IcosahedronGeometry(0.48 * h, 0), {
    seed: seed + 'c', jitter: 0.07 * h,
    colorFn: () => (pink ? C.rose.clone().lerp(C.coral, 0.2 * r()) : C.sage.clone().lerp(C.sageLight, 0.4 * r())),
  });
  return mergeParts([[trunk, new THREE.Matrix4().makeTranslation(0, 0.35 * h, 0)], [crown, new THREE.Matrix4().makeTranslation(0, 0.95 * h, 0)]]);
}
function rock(seed, s) {
  return flatPart(new THREE.DodecahedronGeometry(s, 0), { seed, jitter: s * 0.18, colorFn: (c, n) => hexLin('#A898B8').lerp(C.mauve, 0.2 * (n.y > 0.4 ? 1 : 0)) });
}
function islandPart() {
  const g = new THREE.CylinderGeometry(0.95, 1.25, 0.62, 9, 1);
  return flatPart(g, {
    seed: 'island',
    jitterFn: (x, y, z, d) => [d[0] * 0.08, (y > 0 ? 0.03 : 0.02) * d[1], d[2] * 0.08],
    colorFn: (c, n) => (n.y > 0.6 ? C.sage.clone().lerp(C.sageLight, 0.35) : C.sand.clone().lerp(C.rose, 0.25 * (c.y < 0 ? 1 : 0))),
  });
}
function mountainPart(seed, rad, h) {
  const r = rngOf('mtn', seed);
  const g = new THREE.ConeGeometry(rad, h, 6 + Math.floor(r() * 3), 3);
  return flatPart(g, {
    seed: 'mtn' + seed, jitterFn: (x, y, z, d) => [d[0] * rad * 0.14, (y < h / 2 - 0.01 ? d[1] * h * 0.06 : 0), d[2] * rad * 0.14],
    colorFn: (c, n) => (c.y > h * 0.22 ? C.snow.clone().lerp(C.mauve, 0.15) : C.violet.clone().lerp(C.plum, 0.25 * (n.x > 0 ? 1 : 0)).lerp(C.mauve, 0.18 * r())),
  });
}
function cloudPart(seed) {
  const r = rngOf('cloud', seed);
  const parts = [];
  const n = 4 + Math.floor(r() * 3);
  for (let i = 0; i < n; i++) {
    const s = 0.9 + r() * 1.1, x = (i - n / 2) * 1.25 + r() * 0.5, y = r() * 0.5 + (Math.abs(i - n / 2) < 1.2 ? 0.45 : 0);
    const p = flatPart(new THREE.IcosahedronGeometry(s, 0), { seed: seed + 'b' + i, jitter: 0.12 * s, colorFn: (c, nn) => C.cream.clone().lerp(C.rose, nn.y < -0.2 ? 0.55 : 0.12) });
    parts.push([p, new THREE.Matrix4().makeScale(1, 0.62, 0.8).setPosition(x, y, r() * 0.6)]);
  }
  return mergeParts(parts);
}

// ---------------------------------------------------------------- the lake: a faceted water sheet, re-faceted per frame
function lakeGrid() {
  const NX = 52, NZ = 38, X0 = LAKE.cx - LAKE.rx * 1.12, X1 = LAKE.cx + LAKE.rx * 1.12, Z0 = LAKE.cz - LAKE.rz * 1.12, Z1 = LAKE.cz + LAKE.rz * 1.12;
  const r = rngOf('lake');
  const V = [];
  for (let j = 0; j <= NZ; j++) for (let i = 0; i <= NX; i++) {
    const jx = (r() - 0.5) * 0.66, jz = (r() - 0.5) * 0.66;
    V.push([lerp(X0, X1, i / NX) + jx * (X1 - X0) / NX, 0, lerp(Z0, Z1, j / NZ) + jz * (Z1 - Z0) / NZ]);
  }
  const T = [];
  for (let j = 0; j < NZ; j++) for (let i = 0; i < NX; i++) {
    const a = j * (NX + 1) + i, b = a + 1, c = a + NX + 1, d = c + 1;
    const tris = (i + j) % 2 ? [[a, c, b], [b, c, d]] : [[a, c, d], [a, d, b]];
    for (const t of tris) {
      const cx = (V[t[0]][0] + V[t[1]][0] + V[t[2]][0]) / 3, cz = (V[t[0]][2] + V[t[1]][2] + V[t[2]][2]) / 3;
      if (lakeE(cx, cz) < 1.1) T.push(t);
    }
  }
  return { V, T };
}

export function buildWorld(scene, renderer) {
  const W = {};
  // sky + environment (the sky lights the scene and is what the water and the shards reflect)
  const sky = new THREE.Mesh(new THREE.SphereGeometry(180, 48, 24), skyMaterial());
  sky.frustumCulled = false; sky.renderOrder = -2;
  scene.add(sky);
  const sun = sunMesh(); scene.add(sun);
  {
    const es = new THREE.Scene();
    es.add(new THREE.Mesh(new THREE.SphereGeometry(50, 48, 24), skyMaterial(0.0)));   // no sun hot spot in reflections
    scene.environment = new THREE.PMREMGenerator(renderer).fromScene(es, 0.0, 0.1, 100, { size: 256 }).texture;
  }
  scene.fog = new THREE.Fog(new THREE.Color('#D996A8'), 24, 120);

  const MAT = new THREE.MeshStandardMaterial({ vertexColors: true, flatShading: true, roughness: 0.86, metalness: 0, envMapIntensity: 0.32 });
  W.MAT = MAT;
  const terrain = partMesh(terrainPart(), MAT); terrain.receiveShadow = true; scene.add(terrain);

  // trees: seeded placements on the hills + a few placed by hand for the composition
  const trees = [];
  const r = rngOf('forest');
  const hand = [[-6.6, 5.2, 1.25, 'cone'], [-8.4, 3.6, 1.0, 'cone'], [-5.4, 7.6, 0.85, 'round'], [7.6, 4.6, 1.15, 'cone'],
    [9.6, 2.0, 0.9, 'round'], [6.2, 6.8, 0.75, 'cone'], [-2.9, 8.4, 0.6, 'round'], [3.6, -8.6, 1.3, 'cone'], [-3.2, -8.8, 1.1, 'cone']];
  for (const [x, z, h, kind] of hand) trees.push({ x, z, h, kind });
  for (let i = 0; i < 160 && trees.length < 64; i++) {
    const x = (r() - 0.5) * 56, z = -34 + r() * 44, h = 0.7 + r() * 0.9, kind = r() < 0.72 ? 'cone' : 'round';
    const gh = groundH(x, z), e = lakeE(x, z);
    if (e < 1.25 || gh < 0.15 || gh > 3.6) continue;
    if (z > 3 && Math.abs(x) < 5.5) continue;                      // keep the camera corridor clear
    if (trees.some(t => Math.hypot(t.x - x, t.z - z) < 1.6)) continue;
    trees.push({ x, z, h, kind });
  }
  const tparts = trees.map((t, i) => [t.kind === 'cone' ? coneTree(i, t.h) : roundTree(i, t.h),
    new THREE.Matrix4().makeTranslation(t.x, groundH(t.x, t.z) - 0.05, t.z)]);
  const forest = partMesh(mergeParts(tparts), MAT); forest.castShadow = true; forest.receiveShadow = true; scene.add(forest);
  W.trees = trees;

  const rocks = [[-2.6, 3.9, 0.32], [3.1, 4.2, 0.26], [-7.9, -2.0, 0.42], [8.4, -0.6, 0.38], [0.9, 0.0, 0.16], [-0.85, 1.1, 0.13]];
  const rk = partMesh(mergeParts(rocks.map(([x, z, s], i) => [rock('rock' + i, s), new THREE.Matrix4().makeTranslation(x, Math.max(groundH(x, z), -0.04), z)])), MAT);
  rk.castShadow = true; rk.receiveShadow = true; scene.add(rk);

  const isl = partMesh(islandPart(), MAT); isl.position.set(ISLAND.x, ISLAND.top - 0.31, ISLAND.z); isl.castShadow = true; isl.receiveShadow = true; scene.add(isl);

  // mountains: a far ring, hazy through the fog
  const mts = [[-46, -52, 13, 12], [-30, -58, 10, 15], [-14, -55, 9, 10.5], [4, -62, 14, 16], [20, -56, 10, 11.5], [36, -53, 12, 14],
    [52, -48, 11, 11], [-60, -44, 12, 10], [12, -48, 7, 7.5], [-24, -47, 7, 7]];
  const mt = partMesh(mergeParts(mts.map(([x, z, rad, h], i) => [mountainPart(i, rad, h), new THREE.Matrix4().makeTranslation(x, h / 2 - 0.5, z)])), MAT);
  scene.add(mt);

  // clouds
  const cloudMat = new THREE.MeshStandardMaterial({ vertexColors: true, flatShading: true, roughness: 1, metalness: 0, envMapIntensity: 0.9, fog: true });
  W.clouds = [[-18, 13.5, -40, 1.4], [6, 16, -48, 1.8], [24, 17.5, -36, 1.2], [-34, 10, -30, 1.1], [44, 22, -50, 1.6]].map(([x, y, z, s], i) => {
    const m = partMesh(cloudPart(i), cloudMat); m.position.set(x, y, z); m.scale.setScalar(s); scene.add(m);
    return { m, x, y, z, v: 0.06 + 0.02 * i };
  });

  // birds: two triangles each, flapping
  const birdGeo = new THREE.BufferGeometry();
  birdGeo.setAttribute('position', new THREE.Float32BufferAttribute([0, 0, 0.12, -0.5, 0, -0.1, 0, 0, -0.18, 0, 0, 0.12, 0, 0, -0.18, 0.5, 0, -0.1], 3));
  const birdMat = new THREE.MeshBasicMaterial({ color: C.plum, side: THREE.DoubleSide, fog: true });
  W.birds = [0, 1, 2, 3].map(i => { const m = new THREE.Mesh(birdGeo.clone(), birdMat); m.frustumCulled = false; scene.add(m); return { m, i }; });

  // lake
  const { V, T } = lakeGrid();
  const lg = new THREE.BufferGeometry();
  const lpos = new Float32Array(T.length * 9);
  lg.setAttribute('position', new THREE.BufferAttribute(lpos, 3).setUsage(THREE.DynamicDrawUsage));
  const lcol = new Float32Array(T.length * 9);
  const deep = hexLin('#4D5D97'), shallow = hexLin('#6C8FB0');
  T.forEach((t, i) => {
    const cx = (V[t[0]][0] + V[t[1]][0] + V[t[2]][0]) / 3, cz = (V[t[0]][2] + V[t[1]][2] + V[t[2]][2]) / 3;
    const c = deep.clone().lerp(shallow, clamp((lakeE(cx, cz) - 0.55) * 1.6));
    for (let k = 0; k < 3; k++) lcol.set([c.r, c.g, c.b], i * 9 + k * 3);
  });
  lg.setAttribute('color', new THREE.BufferAttribute(lcol, 3));
  const lakeMat = new THREE.MeshStandardMaterial({ vertexColors: true, flatShading: true, roughness: 0.3, metalness: 0.0, envMapIntensity: 1.0 });
  // direct lights leave no hot spot on the water (the rim light from the sun made a white glare streak): only the sky
  // reflection (env map) gives the facets their colour
  lakeMat.onBeforeCompile = sh => { sh.fragmentShader = sh.fragmentShader.replace('#include <lights_fragment_end>',
    '#include <lights_fragment_end>\n  reflectedLight.directSpecular *= 0.1;'); };
  lakeMat.customProgramCacheKey = () => 'lpLake';
  const lake = new THREE.Mesh(lg, lakeMat); lake.frustumCulled = false; lake.receiveShadow = true; scene.add(lake);
  W.lake = { V, T, pos: lpos, geo: lg, Y: new Float32Array(V.length) };
  return W;
}

// lake surface: slow crossing swells + ripple rings {x, z, t0, a, v, lam}; every your-server height is a function of t
export function updateLake(W, t, ripples, calm = 1) {
  const { V, T, pos, geo, Y } = W.lake;
  for (let i = 0; i < V.length; i++) {
    const x = V[i][0], z = V[i][2];
    let y = calm * (0.034 * Math.sin(0.92 * x + 0.55 * z + 0.95 * t) + 0.026 * Math.sin(-0.61 * x + 1.17 * z + 1.23 * t + 1.3)
      + 0.016 * Math.sin(1.9 * x - 1.4 * z + 1.7 * t + 0.7));
    for (const rp of ripples) {
      const tau = t - rp.t0;
      if (tau <= 0 || tau > rp.life) continue;
      const d = Math.hypot(x - rp.x, z - rp.z), front = rp.v * tau, u = d - front;
      if (u > 0.05 || u < -rp.lam * 2.5) continue;
      y += rp.a * Math.exp(-tau / rp.decay) * Math.sin((u / rp.lam) * Math.PI * 2) * Math.exp(-((u + rp.lam) ** 2) / (rp.lam * rp.lam * 1.6)) / (1 + d * 0.35);
    }
    Y[i] = y;
  }
  let o = 0;
  for (const t3 of T) for (let k = 0; k < 3; k++) { const v = V[t3[k]]; pos[o++] = v[0]; pos[o++] = Y[t3[k]]; pos[o++] = v[2]; }
  geo.attributes.position.needsUpdate = true;
}

export function updateLife(W, t) {
  for (const c of W.clouds) c.m.position.x = c.x + c.v * t;
  for (const b of W.birds) {
    const i = b.i, s = 0.55 + 0.1 * i;
    const x = 15 - 4.2 * t + i * 1.4 - (i % 2) * 0.8, y = 7.6 + 0.6 * Math.sin(i * 1.7) + 0.15 * Math.sin(t * 1.3 + i), z = -18 - i * 1.1;
    b.m.position.set(x, y, z); b.m.scale.setScalar(s);
    const flap = Math.sin(t * (5.0 + i * 0.4) + i * 1.9) * 0.55;
    const p = b.m.geometry.attributes.position;
    p.setY(1, Math.sin(flap) * 0.5); p.setY(5, Math.sin(flap) * 0.5); p.needsUpdate = true;
    b.m.rotation.y = Math.PI - 0.25;
  }
}
