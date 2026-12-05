// lowpoly.js — «Low-poly» style test of code-cartoon (10 s, 16:9, 24 fps, no voice).
// A faceted sunset world (three.js r181, flatShading everywhere). ONE cloud of triangle shards plays every solid thing:
// it swirls over the lake and locks into the title «Мультик кодом» -> pours down and locks into a faceted floating
// panel, where `hero.wave()` is typed (the text is a map on the shards' top faces) -> on Enter (4.417 s) the panel
// shatters outward, carrying pieces of the code -> the shards re-form into the low-poly egg-Socrates (bottom-up) and the
// leftovers either fall into the lake (ripples) or hover and lock into the poster title «Low-poly» -> poster from 7.0 s.
// Rules kept from the skill: renderAt(t) is a pure function of t (content-keyed canvas cache only), no Math.random
// (K.rngOf seeds), every sound comes from the same constants (window.CUES). Differences on purpose (as glass / techno):
//  - FULL 24 fps, no twos: a moving camera over a 3D world on twos stutters in parallax; cues snap to the 1/24 grid;
//  - EffectComposer (HalfFloat, MSAA 4) + UnrealBloomPass threshold 1.35: only lock flashes, the burst and the sun glow;
//  - all 2D canvases are created willReadFrequently (CPU raster): identical pixels across browser launches.
import * as THREE from 'three';
import { TTFLoader } from 'three/addons/loaders/TTFLoader.js';
import { Font } from 'three/addons/loaders/FontLoader.js';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';
import { wordMosaic, mosaic, hexLin } from './lp_mesh.js';
import { buildWorld, updateLake, updateLife, C, PAL, ISLAND, SUN_DIR, groundH } from './lp_world.js';
import { buildHero } from './lp_hero.js';

// ---------------- fonts (canvas text) + the TTF for the letter outlines ----------------
const FACES = ['Code', 'CodeB', 'Sans', 'SansM'];
await document.fonts.ready;
await Promise.all(FACES.map(f => document.fonts.load(`40px '${f}'`, 'АБВабв{}#>.()')
  .then(l => { if (!l.length) console.error(`font not loaded: ${f} (check ../fonts/)`); })
  .catch(() => console.error(`font not loaded: ${f} (check ../fonts/)`))));
const ttfResp = await fetch('../fonts/Manrope-ExtraBold.ttf');
if (!ttfResp.ok) console.error('font not loaded: ../fonts/Manrope-ExtraBold.ttf (shard letters)');
const FONT = new Font(new TTFLoader().parse(await ttfResp.arrayBuffer()));

const { clamp, lerp, inv, E, rngOf } = K;
const sstep = (a, b, x) => { const k = inv(a, b, x); return k * k * (3 - 2 * k); };
const SC = n => { const s = TIMING.scenes.find(x => x.name === n); if (!s) throw new Error('scene not in timing: ' + n); return s; };
const FPS = TIMING.fps, DUR = TIMING.duration;
const snap = t => Math.ceil(t * FPS - 1e-6) / FPS;              // the first frame at or after t (24 fps: no twos)
const T_CODE = SC('s2_code').start, T_TURN = SC('s3_hero').start, T_POST = SC('s4_poster').start;

// ======================= beat constants (all from TIMING) =======================
const ENTRY0 = -0.92, ENTRY_SPAN = 0.95, ENTRY_D = 0.76;           // title shards leave the swirl left -> right
const POUR0 = T_CODE - 0.50, POUR_SPAN = 0.20, POUR_D = 0.38;      // the title pours down into the panel
const TYPE0 = T_CODE + 0.22, TYPE_STEP = 0.105, CODE = 'hero.wave()';
const TYPE_END = TYPE0 + CODE.length * TYPE_STEP;
const CLICK = snap(T_TURN);                                         // THE TURN: Enter -> the panel shatters
const BURST_TAU = 0.11, FORM0 = CLICK + 0.22, FORM_SPAN = 0.30, FORM_D = 0.30;
const LP0 = T_POST - 1.16, LP_SPAN = 0.42, LP_D = 0.42;             // «Low-poly» locks letter by letter, done before T_POST
const SUB0 = T_POST - 0.46, SUB1 = T_POST - 0.08;                  // subtitle wipe
const CAM_STILL = T_POST + 0.45;                                    // the camera stands from here

// ======================= renderer, composer, camera, lights =======================
const cv = document.getElementById('cv');
const renderer = new THREE.WebGLRenderer({ canvas: cv, antialias: false, preserveDrawingBuffer: true, powerPreference: 'high-performance' });
renderer.setPixelRatio(1); renderer.setSize(CW, CH, false);
renderer.toneMapping = THREE.NeutralToneMapping; renderer.toneMappingExposure = 1.0;
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.PCFSoftShadowMap;
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(34, CW / CH, 0.1, 500);
const composer = new EffectComposer(renderer, new THREE.WebGLRenderTarget(CW, CH, { type: THREE.HalfFloatType, samples: 4 }));
composer.addPass(new RenderPass(scene, camera));
const bloom = new UnrealBloomPass(new THREE.Vector2(CW, CH), 0.5, 0.42, 1.5);
if (QS.get('nobloom') !== '1') composer.addPass(bloom);
composer.addPass(new OutputPass());

const W = buildWorld(scene, renderer);
const hemi = new THREE.HemisphereLight(new THREE.Color('#B9A3E8'), new THREE.Color('#3F7468'), 0.6); scene.add(hemi);
const key = new THREE.DirectionalLight(new THREE.Color('#FFD6A6'), 3.5);
key.position.set(-7, 10, 9); key.target.position.set(0.4, 0.8, 0); scene.add(key, key.target);
key.castShadow = true; key.shadow.mapSize.set(2048, 2048); key.shadow.bias = -0.0005; key.shadow.normalBias = 0.025;
Object.assign(key.shadow.camera, { left: -10, right: 10, top: 9, bottom: -7, near: 1, far: 50 }); key.shadow.camera.updateProjectionMatrix();
const fill = new THREE.DirectionalLight(new THREE.Color('#A897FF'), 0.42); fill.position.set(9, 3, 7); scene.add(fill);
const rim = new THREE.DirectionalLight(new THREE.Color('#FF9C7C'), 1.15); rim.position.copy(SUN_DIR).multiplyScalar(40); scene.add(rim);

// ======================= shard material: flat facets, the panel text as a map on the top faces, lock glow =======================
function ctex(w, h) {
  const c = document.createElement('canvas'); c.width = w; c.height = h;
  const x = c.getContext('2d', { willReadFrequently: true });          // CPU raster: same pixels in every browser launch
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8;
  t.minFilter = THREE.LinearMipmapLinearFilter; t.generateMipmaps = true;
  return { c, x, t };
}
const PANEL = { w: 4.4, h: 1.45, ch: 0.2, thick: 0.07, x: 0, y: 1.30, z: 0.95, ry: -0.04 };
const PPU = 400;                                                       // panel texture px per unit
const PTX = ctex(Math.round(PANEL.w * PPU), Math.round(PANEL.h * PPU));
const shardMat = new THREE.MeshStandardMaterial({ vertexColors: true, flatShading: true, roughness: 0.36, metalness: 0.04, side: THREE.DoubleSide, map: PTX.t, envMapIntensity: 0.9 });
shardMat.onBeforeCompile = sh => {
  sh.vertexShader = sh.vertexShader
    .replace('#include <common>', '#include <common>\nattribute float aTextMix; attribute float aGlow; varying float vTextMix; varying float vGlow;')
    .replace('#include <begin_vertex>', '#include <begin_vertex>\n  vTextMix = aTextMix; vGlow = aGlow;');
  sh.fragmentShader = sh.fragmentShader
    .replace('#include <common>', '#include <common>\nvarying float vTextMix; varying float vGlow;')
    .replace('#include <map_fragment>', '#ifdef USE_MAP\n  vec4 sampledDiffuseColor = texture2D( map, vMapUv );\n  diffuseColor.rgb *= mix( vec3( 1.0 ), sampledDiffuseColor.rgb, vTextMix );\n#endif')
    .replace('#include <emissivemap_fragment>', '#include <emissivemap_fragment>\n  totalEmissiveRadiance += vGlow * vec3( 1.0, 0.86, 0.66 );');
};
shardMat.customProgramCacheKey = () => 'lpShard';

// ======================= the solid things as triangle sets (6 points per shard state: top tri + bottom tri) =======================
const S18 = 18;
function zjit(seed, amp) { return i => { const r = rngOf(seed, i); return (r() * 2 - 1) * amp; }; }
// mosaic parts -> local states (Float32Array n*18), centroid x/y per triangle, letter per triangle
function statesFromParts(parts, { thick, zAmp, seed, ox = 0, oy = 0 }) {
  let n = 0; parts.forEach(p => (n += p.T.length));
  const S = new Float32Array(n * S18), cx = new Float32Array(n), cy = new Float32Array(n), letter = new Int16Array(n);
  let o = 0;
  parts.forEach((p, pi) => {
    const zj = zjit(seed + pi, zAmp), Z = p.V.map((v, i) => zj(i));
    for (const t of p.T) {
      for (let k = 0; k < 3; k++) {
        const v = p.V[t[k]];
        S[o * S18 + k * 3] = v[0] + ox; S[o * S18 + k * 3 + 1] = v[1] + oy; S[o * S18 + k * 3 + 2] = Z[t[k]];
        S[o * S18 + 9 + k * 3] = v[0] + ox; S[o * S18 + 9 + k * 3 + 1] = v[1] + oy; S[o * S18 + 9 + k * 3 + 2] = -thick;
      }
      cx[o] = (p.V[t[0]][0] + p.V[t[1]][0] + p.V[t[2]][0]) / 3 + ox; cy[o] = (p.V[t[0]][1] + p.V[t[1]][1] + p.V[t[2]][1]) / 3 + oy;
      letter[o] = p.letter == null ? 0 : p.letter;
      o++;
    }
  });
  return { S, cx, cy, letter, n };
}

// title «Мультик кодом»
const TITLE_CAP = 0.88;
const titleW = wordMosaic(FONT, 'Мультик кодом', TITLE_CAP, 0.15, { div: 2, seed: 'title', jitter: 0.14 });
const TITLE = statesFromParts(titleW.parts, { thick: 0.3, zAmp: 0.05, seed: 'tz', ox: -titleW.width / 2, oy: -TITLE_CAP * 0.45 });
const TITLE_G = new THREE.Object3D(); TITLE_G.position.set(0.1, 3.72, -1.5); TITLE_G.rotation.y = 0.12; TITLE_G.updateMatrixWorld(true);
// poster title «Low-poly»
const LP_CAP = 0.74;
const lpW = wordMosaic(FONT, 'Low-poly', LP_CAP, 0.13, { div: 2, seed: 'lp', jitter: 0.14 });
const LPS = statesFromParts(lpW.parts, { thick: 0.26, zAmp: 0.045, seed: 'lz', ox: -lpW.width / 2, oy: 0 });
const LP_G = new THREE.Object3D(); LP_G.position.set(3.85, 2.7, 0.35); LP_G.rotation.y = -0.5; LP_G.updateMatrixWorld(true);
// hero rig
const HERO = buildHero();
HERO.root.position.set(ISLAND.x, ISLAND.top, ISLAND.z); HERO.root.rotation.y = -0.12;
const NH = HERO.N, NL = LPS.n;
// panel: chamfered slab, mosaic sized so that it holds exactly the hero + «Low-poly» + ~140 shards that fall into the lake
const pw = PANEL.w / 2, ph = PANEL.h / 2, pc = PANEL.ch;
const PANEL_POLY = [[-pw + pc, -ph], [pw - pc, -ph], [pw, -ph + pc], [pw, ph - pc], [pw - pc, ph], [-pw + pc, ph], [-pw, ph - pc], [-pw, -ph + pc]];
const WANT_P = NH + NL + 140;
let panelM = null;
{
  let lo = 0.04, hi = 0.4;
  for (let it = 0; it < 22; it++) {
    const h = (lo + hi) / 2, m = mosaic(PANEL_POLY.map(p => p.slice()), [], h, { seed: 'panel', jitter: 0.16 });
    if (m.T.length >= WANT_P) { panelM = m; lo = h; } else hi = h;
  }
}
const PAN = statesFromParts([panelM], { thick: PANEL.thick, zAmp: 0.010, seed: 'pz' });
const NP = PAN.n, M = NP;                                         // every shard is a panel shard
if (NP < NH + NL || NP < TITLE.n) console.error(`shard count: panel ${NP} < hero ${NH} + lp ${NL} or title ${TITLE.n}`);
const NF = NP - NH - NL;
window.__shards = { title: TITLE.n, panel: NP, hero: NH, lp: NL, fall: NF };

// ======================= per-shard roles and schedule (all seeded, all computed once) =======================
const rnd = new Float32Array(M * 8);
{ for (let i = 0; i < M; i++) { const r = rngOf('shard', i); for (let k = 0; k < 8; k++) rnd[i * 8 + k] = r(); } }
const R = (i, k) => rnd[i * 8 + k];
// title source of every panel shard: rank by x (left letters pour into the left part of the panel)
const orderBy = (n, f) => Array.from({ length: n }, (_, i) => i).sort((a, b) => f(a) - f(b) || a - b);
const pRankX = orderBy(NP, i => PAN.cx[i]), tRankX = orderBy(TITLE.n, i => TITLE.cx[i]);
const SRC = new Int32Array(NP), PRIMARY = new Uint8Array(NP);
{ const seen = new Set(); pRankX.forEach((pi, r) => { const tj = tRankX[Math.floor(r * TITLE.n / NP)]; SRC[pi] = tj; if (!seen.has(tj)) { seen.add(tj); PRIMARY[pi] = 1; } }); }
// title entry + pour times per TITLE triangle (all copies of a title triangle leave together)
const tx0 = Math.min(...TITLE.cx), tx1 = Math.max(...TITLE.cx);
const A1 = new Float32Array(TITLE.n), B1 = new Float32Array(TITLE.n), A2T = new Float32Array(TITLE.n);
for (let j = 0; j < TITLE.n; j++) {
  const r = rngOf('title', j), ux = (TITLE.cx[j] - tx0) / (tx1 - tx0);
  A1[j] = ENTRY0 + ENTRY_SPAN * ux + 0.2 * r(); B1[j] = A1[j] + ENTRY_D + 0.22 * r();
  A2T[j] = POUR0 + POUR_SPAN * (1 - ux) * 0.5 + POUR_SPAN * 0.5 * r();
}
const A2 = new Float32Array(NP), B2 = new Float32Array(NP);
for (let i = 0; i < NP; i++) { A2[i] = A2T[SRC[i]]; B2[i] = A2[i] + POUR_D + 0.12 * R(i, 0); }

// roles after the burst: LP = rightmost shards, FALL = lowest of the rest, HERO = the rest
const ROLE = new Uint8Array(NP);                                  // 0 hero, 1 lp, 2 fall
const TGT = new Int32Array(NP);                                  // index in the hero / lp set
{
  const byX = orderBy(NP, i => -PAN.cx[i]);
  const lpSet = byX.slice(0, NL), rest = byX.slice(NL);
  lpSet.forEach(i => (ROLE[i] = 1));
  const restByY = rest.slice().sort((a, b) => PAN.cy[a] - PAN.cy[b] || a - b);
  restByY.slice(0, NF).forEach(i => (ROLE[i] = 2));
}

// caret / burst centre in panel-local coordinates (end of the code line) — filled by the panel texture layout below
const CODE_LAYOUT = { x0: 300, base: 404, size: 150, adv: 0 };
PTX.x.font = `${CODE_LAYOUT.size}px 'CodeB'`; CODE_LAYOUT.adv = PTX.x.measureText('M').width;
const CARET_L = new THREE.Vector3(CODE_LAYOUT.x0 / PPU + CODE.length * CODE_LAYOUT.adv / PPU - pw, ph - (CODE_LAYOUT.base - 50) / PPU, 0.02);

// panel world matrix at time t (gentle bob) + the frozen matrix at the click
const PANEL_G = new THREE.Object3D();
function panelMatrix(t) {
  PANEL_G.position.set(PANEL.x, PANEL.y + 0.022 * Math.sin(2 * Math.PI * 0.42 * t), PANEL.z);
  PANEL_G.rotation.set(-0.03, PANEL.ry + 0.012 * Math.sin(2 * Math.PI * 0.31 * t + 0.6), 0);
  PANEL_G.updateMatrixWorld(true);
  return PANEL_G.matrixWorld;
}
const _v = new THREE.Vector3(), _q = new THREE.Quaternion(), _ax = new THREE.Vector3();
function xform(src, n, m, dst) {
  for (let i = 0; i < n * 6; i++) { _v.set(src[i * 3], src[i * 3 + 1], src[i * 3 + 2]).applyMatrix4(m); dst[i * 3] = _v.x; dst[i * 3 + 1] = _v.y; dst[i * 3 + 2] = _v.z; }
}
const TW = new Float32Array(TITLE.n * S18); xform(TITLE.S, TITLE.n, TITLE_G.matrixWorld, TW);
const LW = new Float32Array(NL * S18); xform(LPS.S, NL, LP_G.matrixWorld, LW);
const LP_C = new THREE.Vector3(0, LP_CAP * 0.45, 0).applyMatrix4(LP_G.matrixWorld);
const PW = new Float32Array(NP * S18), PWC = new Float32Array(NP * S18);
xform(PAN.S, NP, panelMatrix(CLICK), PWC);
const CARET_W = CARET_L.clone().applyMatrix4(PANEL_G.matrixWorld);
const HW9 = new Float32Array(NH * 9), HW = new Float32Array(NH * S18);
const cen = (S, o) => [(S[o] + S[o + 3] + S[o + 6]) / 3, (S[o + 1] + S[o + 4] + S[o + 7]) / 3, (S[o + 2] + S[o + 5] + S[o + 8]) / 3];

// hero pose (a pure function of t) and its triangles in world space
const FORM_END_EST = FORM0 + FORM_SPAN + 0.04 + FORM_D + 0.07;
const RAISE0 = FORM_END_EST + 0.02, RAISE1 = RAISE0 + 0.24, WAVE_HZ = 1.7, WAVE_OUT = T_POST - 0.12;
function heroPose(t) {
  const up = E.ioC(inv(RAISE0, RAISE1, t));
  const env = sstep(RAISE1 - 0.05, RAISE1 + 0.12, t) * (1 - sstep(WAVE_OUT - 0.45, WAVE_OUT, t));
  const ph = 2 * Math.PI * WAVE_HZ * Math.max(0, t - RAISE1);
  const hop = Math.max(0, Math.sin(Math.PI * inv(FORM_END_EST - 0.02, FORM_END_EST + 0.24, t)));
  return {
    armR: { sh: lerp(0.25, 1.2, up) + 0.07 * env * Math.sin(ph + 1.2), el: lerp(0.3, 0.55, up) + 0.46 * env * Math.sin(ph) },
    armL: { sh: 2.35 - 0.12 * up, el: -0.35 },
    spat: 0.1 - 0.25 * up - 0.55 * 0.46 * env * Math.sin(ph - 0.5),
    blink: Math.max(0, 1 - Math.abs(t - 6.32) / 0.07),
    look: [0.45 * sstep(6.0, 6.18, t) * (1 - sstep(6.72, 6.9, t)), 0.12 * sstep(6.0, 6.18, t) * (1 - sstep(6.72, 6.9, t))],
    bounce: 0.05 * hop, squash: -0.05 * hop,
  };
}
function heroWorld(t, out18) {
  HERO.setPose(heroPose(t));
  HERO.write(HW9);
  for (let j = 0; j < NH; j++) for (let k = 0; k < 9; k++) { out18[j * S18 + k] = HW9[j * 9 + k]; out18[j * S18 + 9 + k] = HW9[j * 9 + k]; }
}
heroWorld(FORM0, HW);
// hero triangle rest heights (stagger: feet first) and angles (rank matching against the burst)
const HCEN = []; for (let j = 0; j < NH; j++) HCEN.push(cen(HW, j * S18));
const hy0 = Math.min(...HCEN.map(c => c[1])), hy1 = Math.max(...HCEN.map(c => c[1]));
const HROOT = new THREE.Vector3(ISLAND.x, ISLAND.top + 0.9, ISLAND.z);
{
  const heroShards = orderBy(NP, i => i).filter(i => ROLE[i] === 0);
  const ang = i => { const c = cen(PWC, i * S18); return Math.atan2(c[1] - CARET_W.y, c[0] - CARET_W.x); };
  const sA = heroShards.sort((a, b) => ang(a) - ang(b) || a - b);
  const hA = orderBy(NH, j => Math.atan2(HCEN[j][1] - HROOT.y, HCEN[j][0] - HROOT.x));
  sA.forEach((i, r) => (TGT[i] = hA[r]));
}
// LP: shards ranked by their x on the panel, letters by x
{
  const lpShards = orderBy(NP, i => PAN.cx[i]).filter(i => ROLE[i] === 1);
  const lA = orderBy(NL, j => LPS.cx[j] + 0.001 * LPS.cy[j]);
  lpShards.forEach((i, r) => (TGT[i] = lA[r]));
}
const lx0 = Math.min(...LPS.cx), lx1 = Math.max(...LPS.cx);
const A4 = new Float32Array(NP), B4 = new Float32Array(NP);
for (let i = 0; i < NP; i++) {
  if (ROLE[i] === 0) { const hn = (HCEN[TGT[i]][1] - hy0) / (hy1 - hy0); A4[i] = FORM0 + FORM_SPAN * hn + 0.04 * R(i, 1); B4[i] = A4[i] + FORM_D + 0.07 * R(i, 2); }
  else if (ROLE[i] === 1) { const ux = (LPS.cx[TGT[i]] - lx0) / (lx1 - lx0); A4[i] = LP0 + LP_SPAN * ux + 0.05 * R(i, 1); B4[i] = A4[i] + LP_D + 0.04 * R(i, 2); }
}
const FORM_END = Math.max(...Array.from(A4.keys()).filter(i => ROLE[i] === 0).map(i => B4[i]));
const LP_END = Math.max(...Array.from(A4.keys()).filter(i => ROLE[i] === 1).map(i => B4[i]));
window.__shards.formEnd = FORM_END; window.__shards.lpEnd = LP_END;

// burst: every panel shard flies out from the caret, tumbles; LP shards then drift to hover near their letter;
// FALL shards fall into the lake under gravity (hit time and place solved once -> lake ripples + drips)
const BURST = new Float32Array(NP * 3), AXIS = new Float32Array(NP * 3), SPIN = new Float32Array(NP * 2), HOVER = new Float32Array(NP * 3);
const G = 7.5;
for (let i = 0; i < NP; i++) {
  const c = cen(PWC, i * S18);
  let dx = c[0] - CARET_W.x, dy = c[1] - CARET_W.y, dz = 0.12 + 0.5 * R(i, 3);
  const l = Math.hypot(dx, dy) || 1; dx /= l; dy /= l;
  const mag = (0.38 + 0.62 * R(i, 4) + 0.22 * Math.min(1, l / 2)) * (ROLE[i] === 2 ? 0.55 : 1);
  BURST[i * 3] = dx * mag + (R(i, 5) - 0.5) * 0.6; BURST[i * 3 + 1] = dy * mag * 0.85 + 0.25 + (R(i, 6) - 0.5) * 0.5; BURST[i * 3 + 2] = dz * mag * 0.6;
  if (ROLE[i] === 2) { BURST[i * 3] *= 0.35; BURST[i * 3 + 1] = 0.12 + 0.25 * R(i, 6); BURST[i * 3 + 2] = 0.15 + 0.5 * R(i, 7); }   // fallers pop a little, then drop into the lake under the panel
  const ax = new THREE.Vector3(R(i, 7) - 0.5, R(i, 2) - 0.5, R(i, 1) - 0.5).normalize();
  AXIS.set([ax.x, ax.y, ax.z], i * 3);
  SPIN[i * 2] = (2.0 + 3.0 * R(i, 5)) * (R(i, 6) < 0.5 ? -1 : 1); SPIN[i * 2 + 1] = 0.6 + 1.2 * R(i, 4);
  if (ROLE[i] === 1) HOVER.set([1.25 + 0.5 * R(i, 3), (R(i, 4) - 0.5) * 0.28, R(i, 5) * Math.PI * 2], i * 3);   // ring radius, height, phase
}
const debrisC = (i, t, out) => {                                 // centroid of shard i after the click
  const tau = Math.max(0, t - CLICK), e = 1 - Math.exp(-tau / BURST_TAU);
  const c = cen(PWC, i * S18);
  out[0] = c[0] + BURST[i * 3] * e + 0.05 * tau * (R(i, 5) - 0.5);
  out[1] = c[1] + BURST[i * 3 + 1] * e + 0.04 * tau * (R(i, 6) - 0.5);
  out[2] = c[2] + BURST[i * 3 + 2] * e;
  if (ROLE[i] === 1) {                                           // gather into a slow crystal whirl in front of the poster title
    const k = E.ioQ(inv(CLICK + 0.2, CLICK + 1.25, t)), rr = HOVER[i * 3], ph = HOVER[i * 3 + 2] + 0.9 * (t - CLICK);
    const hx = LP_C.x + rr * Math.cos(ph), hy = LP_C.y + HOVER[i * 3 + 1] + 0.32 * rr * Math.sin(ph), hz = LP_C.z + 0.6 + 0.5 * rr * Math.sin(ph);
    out[0] = lerp(out[0], hx, k); out[1] = lerp(out[1], hy, k); out[2] = lerp(out[2], hz, k);
  }
  if (ROLE[i] === 2) { const tg = Math.max(0, tau - 0.12); out[1] -= 0.5 * G * tg * tg; }
};
const HIT = new Float32Array(NP).fill(1e9);
// every ripple dies before the poster (T_POST): from then on only the slow swell moves the water
const RIPPLES = [{ x: CARET_W.x * 0.5, z: PANEL.z, t0: CLICK, a: 0.11, v: 2.6, lam: 0.55, decay: 0.8, life: Math.min(3.2, T_POST - 0.1 - CLICK) }];
const DRIPS = [];
{
  const p = [0, 0, 0];
  for (let i = 0; i < NP; i++) {
    if (ROLE[i] !== 2) continue;
    let lo = CLICK + 0.12, hi = CLICK + 3.0;
    debrisC(i, hi, p); if (p[1] > 0) continue;
    for (let it = 0; it < 40; it++) { const m = (lo + hi) / 2; debrisC(i, m, p); if (p[1] > 0.0) lo = m; else hi = m; }
    HIT[i] = hi; debrisC(i, hi, p);
    const onIsland = Math.hypot(p[0] - ISLAND.x, p[2] - ISLAND.z) < 1.3;
    if (!onIsland && groundH(p[0], p[2]) < -0.02) {
      DRIPS.push(hi);
      if (DRIPS.length % 2) RIPPLES.push({ x: p[0], z: p[2], t0: hi, a: 0.028 + 0.02 * R(i, 3), v: 1.3, lam: 0.28, decay: 0.6, life: Math.min(2.2, T_POST - 0.1 - hi) });
    }
  }
}
RIPPLES.push({ x: ISLAND.x, z: ISLAND.z, t0: FORM_END, a: 0.04, v: 1.25, lam: 0.42, decay: 0.55, life: Math.min(2.4, T_POST - 0.1 - FORM_END) });

// rotate a 6-point local shape about axis by angle
function rotLocal(arr, ax, ay, az, ang) {
  if (Math.abs(ang) < 1e-6) return;
  _q.setFromAxisAngle(_ax.set(ax, ay, az), ang);
  for (let p = 0; p < 6; p++) { _v.set(arr[p * 3], arr[p * 3 + 1], arr[p * 3 + 2]).applyQuaternion(_q); arr[p * 3] = _v.x; arr[p * 3 + 1] = _v.y; arr[p * 3 + 2] = _v.z; }
}

// best cyclic your-server order from shape A to shape B (no twisting through a sliver mid-flight); computed once per leg
function bestOrder(A, ao, B, bo) {
  const ca = cen(A, ao), cb = cen(B, bo);
  let best = 0, bd = 1e18;
  for (let s = 0; s < 3; s++) {
    let d = 0;
    for (let k = 0; k < 3; k++) for (let a = 0; a < 3; a++) { const x = (A[ao + k * 3 + a] - ca[a]) - (B[bo + ((k + s) % 3) * 3 + a] - cb[a]); d += x * x; }
    if (d < bd) { bd = d; best = s; }
  }
  return best;
}

// ======================= swirl state of a title shard before its entry =======================
const SWC = new THREE.Vector3(0.1, 3.72, -1.5);
function swirlState(j, t, out) {
  const r = rngOf('swirl', j), a0 = r() * Math.PI * 2, rad = 3.4 + 4.6 * Math.sqrt(r()), yy = (r() - 0.5) * 2.6, tilt = 0.42;
  const w = 0.55 / Math.sqrt(rad / 3.4), ang = a0 + w * t;
  const rx = Math.cos(ang) * rad, rz = Math.sin(ang) * rad * 0.55;
  const cx = SWC.x + rx, cy = SWC.y + yy + rz * Math.sin(tilt) + 0.18 * Math.sin(t * 0.9 + a0), cz = SWC.z + rz * Math.cos(tilt) - 1.2;
  const c = cen(TW, j * S18), sc = 0.5 + 0.12 * r();
  for (let p = 0; p < 6; p++) for (let a = 0; a < 3; a++) out[p * 3 + a] = (TW[j * S18 + p * 3 + a] - c[a]) * sc;
  const axv = [r() - 0.5, r() - 0.5, r() - 0.5], l = Math.hypot(...axv) || 1;
  rotLocal(out, axv[0] / l, axv[1] / l, axv[2] / l, 1.5 + 2.5 * r() + (0.8 + 1.4 * r()) * t);
  for (let p = 0; p < 6; p++) { out[p * 3] += cx; out[p * 3 + 1] += cy; out[p * 3 + 2] += cz; }
}

// leg: from state A (18 floats) to state B with progress k (eased s), your-server order shift `ord`, extra tumble and arc
const _la = new Float32Array(S18);
function leg(out, A, ao, B, bo, k, s, ord, spin, ax, arc, ss = s) {
  const ca = cen(A, ao), cb = cen(B, bo);
  for (let p = 0; p < 6; p++) {
    const q = p < 3 ? (p + ord) % 3 : 3 + ((p - 3 + ord) % 3);
    for (let a = 0; a < 3; a++) _la[p * 3 + a] = lerp(A[ao + p * 3 + a] - ca[a], B[bo + q * 3 + a] - cb[a], ss);   // rigid shard, morphs late
  }
  rotLocal(_la, ax[0], ax[1], ax[2], spin * Math.sin(Math.PI * k));
  const sb = Math.sin(Math.PI * k);
  for (let p = 0; p < 6; p++) for (let a = 0; a < 3; a++) out[p * 3 + a] = lerp(ca[a], cb[a], s) + arc[a] * sb + _la[p * 3 + a];
}

// ======================= colours per phase =======================
const cTitleTop = new Float32Array(TITLE.n * 3), cLpTop = new Float32Array(NL * 3), cPanTop = new Float32Array(NP * 3);
{
  const cream = C.cream, apr = C.apricot, coral = C.coral;
  for (let j = 0; j < TITLE.n; j++) { const r = rngOf('tc', j); const c = cream.clone().lerp(apr, 0.08 + 0.3 * r()); cTitleTop.set([c.r, c.g, c.b], j * 3); }
  const ly0 = Math.min(...LPS.cy), ly1 = Math.max(...LPS.cy);
  for (let j = 0; j < NL; j++) { const r = rngOf('lc', j); const k = (LPS.cy[j] - ly0) / (ly1 - ly0 + 1e-6); const c = coral.clone().lerp(apr, clamp(k * 1.6)).lerp(cream, clamp(k * 1.6 - 0.8)).lerp(cream, 0.12 * r()); cLpTop.set([c.r, c.g, c.b], j * 3); }
  for (let i = 0; i < NP; i++) { const r = rngOf('pc', i); const v = 0.955 + 0.045 * r(); cPanTop.set([v, v, v * 0.995], i * 3); }
}
const cTitleSide = hexLin(PAL.plum), cPanSide = hexLin('#C9BBE2'), cPanBot = hexLin('#E3D8EF'), cLpSide = hexLin(PAL.plum);

// your-server order of every leg, computed once at the leg start
const ORD_POUR = new Uint8Array(NP), ORD_FORM = new Uint8Array(NP);
const tmp18 = new Float32Array(S18);
{
  xform(PAN.S, NP, panelMatrix(POUR0 + POUR_SPAN), PW);
  for (let i = 0; i < NP; i++) ORD_POUR[i] = bestOrder(TW, SRC[i] * S18, PW, i * S18);
  heroWorld(FORM0 + FORM_SPAN * 0.5, HW);
  for (let i = 0; i < NP; i++) {
    if (ROLE[i] === 2) continue;
    debrisState(i, A4[i], tmp18);
    ORD_FORM[i] = ROLE[i] === 0 ? bestOrder(tmp18, 0, HW, TGT[i] * S18) : bestOrder(tmp18, 0, LW, TGT[i] * S18);
  }
}

// state of shard i after the click (before its next leg): the panel triangle at the click, thrown and tumbling
function debrisState(i, t, out) {
  const tau = Math.max(0, t - CLICK), c0 = cen(PWC, i * S18);
  for (let p = 0; p < 6; p++) for (let a = 0; a < 3; a++) out[p * 3 + a] = PWC[i * S18 + p * 3 + a] - c0[a];
  const ang = SPIN[i * 2] * (1 - Math.exp(-tau / 0.3)) + SPIN[i * 2 + 1] * tau * (SPIN[i * 2] < 0 ? -1 : 1);
  rotLocal(out, AXIS[i * 3], AXIS[i * 3 + 1], AXIS[i * 3 + 2], ang);
  const c = [0, 0, 0]; debrisC(i, t, c);
  for (let p = 0; p < 6; p++) for (let a = 0; a < 3; a++) out[p * 3 + a] += c[a];
}

// ======================= the shard mesh (8 triangles per shard: top, bottom, 3 side quads) =======================
const VPS = 24;
const sg = new THREE.BufferGeometry();
const POS = new Float32Array(M * VPS * 3), COL = new Float32Array(M * VPS * 3), UV = new Float32Array(M * VPS * 2);
const TMX = new Float32Array(M * VPS), GLW = new Float32Array(M * VPS), SHD = new Float32Array(M * VPS);
sg.setAttribute('position', new THREE.BufferAttribute(POS, 3).setUsage(THREE.DynamicDrawUsage));
sg.setAttribute('color', new THREE.BufferAttribute(COL, 3).setUsage(THREE.DynamicDrawUsage));
sg.setAttribute('uv', new THREE.BufferAttribute(UV, 2));
sg.setAttribute('aTextMix', new THREE.BufferAttribute(TMX, 1).setUsage(THREE.DynamicDrawUsage));
sg.setAttribute('aGlow', new THREE.BufferAttribute(GLW, 1).setUsage(THREE.DynamicDrawUsage));
sg.setAttribute('aShadow', new THREE.BufferAttribute(SHD, 1).setUsage(THREE.DynamicDrawUsage));
const PRISM = [0, 1, 2, 3, 5, 4, 0, 3, 4, 0, 4, 1, 1, 4, 5, 1, 5, 2, 2, 5, 3, 2, 3, 0];   // point index per your-server
for (let i = 0; i < M; i++) {
  for (let v = 0; v < VPS; v++) {
    const p = PRISM[v], o = (i * VPS + v) * 2;
    if (v < 3) { UV[o] = (PAN.S[i * S18 + p * 3] + pw) / PANEL.w; UV[o + 1] = (PAN.S[i * S18 + p * 3 + 1] + ph) / PANEL.h; }
    else { UV[o] = 0.012; UV[o + 1] = 0.5; }
  }
}
const shards = new THREE.Mesh(sg, shardMat);
shards.frustumCulled = false; shards.castShadow = true; shards.receiveShadow = true;
// the glitter waiting in the sky casts no shadow (it speckled the hills): the shadow pass discards shards with aShadow 0
shards.customDepthMaterial = new THREE.MeshDepthMaterial({ depthPacking: THREE.RGBADepthPacking, side: THREE.DoubleSide });
shards.customDepthMaterial.onBeforeCompile = sh => {
  sh.vertexShader = sh.vertexShader.replace('#include <common>', '#include <common>\nattribute float aShadow; varying float vShadow;')
    .replace('#include <begin_vertex>', '#include <begin_vertex>\n  vShadow = aShadow;');
  sh.fragmentShader = sh.fragmentShader.replace('#include <common>', '#include <common>\nvarying float vShadow;')
    .replace('void main() {', 'void main() {\n  if ( vShadow < 0.5 ) discard;');
};
shards.customDepthMaterial.customProgramCacheKey = () => 'lpShardDepth';
scene.add(shards);

const ST = new Float32Array(S18), SA = new Float32Array(S18);
const cT = [0, 0, 0], cS = [0, 0, 0], cB = [0, 0, 0];
const mix3 = (o, a, b, k) => { o[0] = lerp(a[0], b[0], k); o[1] = lerp(a[1], b[1], k); o[2] = lerp(a[2], b[2], k); };
const arr3 = (A, i) => [A[i * 3], A[i * 3 + 1], A[i * 3 + 2]];
const col3 = c => [c.r, c.g, c.b];
const TSIDE = col3(cTitleSide), PSIDE = col3(cPanSide), PBOT = col3(cPanBot), LSIDE = col3(cLpSide);
const flash = (t, b, g) => (t >= b && t < b + 0.4 ? g * Math.exp(-(t - b) / 0.075) : 0);

function writeShard(i, t) {
  let vis = 1, tm = 0, glow = 0, shd = 1;
  if (t < CLICK) {
    const j = SRC[i];
    if (t < A2[i]) {
      if (!PRIMARY[i]) vis = 0;
      else if (t < A1[j]) { swirlState(j, t, ST); glow = 0.5; shd = 0; }
      else if (t < B1[j]) {
        swirlState(j, t, SA);
        const k = inv(A1[j], B1[j], t), s = E.outC(k);
        leg(ST, SA, 0, TW, j * S18, k, s, 0, 0, [0, 0, 1], [0, 0.35, 0.25]); glow = 0.5 * (1 - s); shd = k > 0.7 ? 1 : 0;
      } else { ST.set(TW.subarray(j * S18, j * S18 + S18)); glow = flash(t, B1[j], 1.1); }
      cT[0] = cTitleTop[j * 3]; cT[1] = cTitleTop[j * 3 + 1]; cT[2] = cTitleTop[j * 3 + 2];
      const lk = t < A1[j] ? 0 : t < B1[j] ? E.outC(inv(A1[j], B1[j], t)) : 1;          // sides turn plum as the shard locks
      cS[0] = lerp(cT[0] * 0.8, TSIDE[0], lk); cS[1] = lerp(cT[1] * 0.8, TSIDE[1], lk); cS[2] = lerp(cT[2] * 0.8, TSIDE[2], lk);
      cB[0] = cT[0]; cB[1] = cT[1]; cB[2] = cT[2];
    } else if (t < B2[i]) {
      const k = inv(A2[i], B2[i], t), s = E.ioC(k);
      const ax = [AXIS[i * 3], AXIS[i * 3 + 1], AXIS[i * 3 + 2]];
      leg(ST, TW, j * S18, PW, i * S18, k, s, ORD_POUR[i], 2.6 * (R(i, 6) - 0.5), ax, [(R(i, 3) - 0.5) * 1.4, 0.3 + 0.5 * R(i, 4), 0.6 + 0.6 * R(i, 5)], sstep(0.45, 1.0, k));
      mix3(cT, arr3(cTitleTop, j), arr3(cPanTop, i), s); mix3(cS, TSIDE, PSIDE, s); mix3(cB, arr3(cTitleTop, j), PBOT, s);
      tm = sstep(0.75, 1.0, k); glow = 0.16 * Math.sin(Math.PI * k);
    } else {
      ST.set(PW.subarray(i * S18, i * S18 + S18)); glow = flash(t, B2[i], 0.35);
      cT[0] = cPanTop[i * 3]; cT[1] = cPanTop[i * 3 + 1]; cT[2] = cPanTop[i * 3 + 2];
      cS[0] = PSIDE[0]; cS[1] = PSIDE[1]; cS[2] = PSIDE[2]; cB[0] = PBOT[0]; cB[1] = PBOT[1]; cB[2] = PBOT[2];
      tm = 1;
    }
  } else {
    const role = ROLE[i];
    const pTop = arr3(cPanTop, i);
    tm = 1 - sstep(CLICK + 0.16, CLICK + 0.62, t);
    glow = 1.5 * Math.exp(-(t - CLICK) / 0.05);
    if (role === 2) {
      if (t >= HIT[i]) vis = 0;
      debrisState(i, t, ST); glow += 0.12;
      cT[0] = pTop[0]; cT[1] = pTop[1]; cT[2] = pTop[2]; cS[0] = PSIDE[0]; cS[1] = PSIDE[1]; cS[2] = PSIDE[2]; cB[0] = PBOT[0]; cB[1] = PBOT[1]; cB[2] = PBOT[2];
    } else {
      const A = A4[i], B = B4[i], tj = TGT[i];
      const TA = role === 0 ? HW : LW;
      const tc = role === 0 ? [HERO.COLS[tj * 3], HERO.COLS[tj * 3 + 1], HERO.COLS[tj * 3 + 2]] : arr3(cLpTop, tj);
      const ts = role === 0 ? tc : LSIDE;
      if (t < A) {
        debrisState(i, t, ST); glow += role === 1 ? 0.12 + 0.25 * sstep(CLICK + 0.6, CLICK + 1.2, t) : 0.12;
        cT[0] = pTop[0]; cT[1] = pTop[1]; cT[2] = pTop[2]; cS[0] = PSIDE[0]; cS[1] = PSIDE[1]; cS[2] = PSIDE[2]; cB[0] = PBOT[0]; cB[1] = PBOT[1]; cB[2] = PBOT[2];
      } else if (t < B) {
        debrisState(i, t, SA);
        const k = inv(A, B, t), s = E.outC(k);
        const ax = [AXIS[i * 3 + 1], AXIS[i * 3 + 2], AXIS[i * 3]];
        const sc0 = cen(SA, 0), tc0 = cen(TA, tj * S18), dxh = tc0[0] - sc0[0], dzh = tc0[2] - sc0[2], dl = Math.hypot(dxh, dzh) || 1;
        const sw = role === 0 ? 0.55 * Math.min(1.6, dl) : 0.25;                // swirl: perpendicular to the way in
        leg(ST, SA, 0, TA, tj * S18, k, s, ORD_FORM[i], 1.8 * (R(i, 7) - 0.5), ax, [-dzh / dl * sw, 0.18 * R(i, 3), dxh / dl * sw], sstep(0.6, 1.0, k));
        mix3(cT, pTop, tc, s); mix3(cS, PSIDE, ts, s); mix3(cB, PBOT, role === 0 ? tc : LSIDE, s); glow += 0.12 * (1 - s);
      } else {
        ST.set(TA.subarray(tj * S18, tj * S18 + S18));
        cT[0] = tc[0]; cT[1] = tc[1]; cT[2] = tc[2]; cS[0] = ts[0]; cS[1] = ts[1]; cS[2] = ts[2];
        const bc = role === 0 ? tc : LSIDE; cB[0] = bc[0]; cB[1] = bc[1]; cB[2] = bc[2];
      }
      glow += flash(t, B, role === 0 ? 0.55 : 1.3);
    }
  }
  const po = i * VPS * 3;
  if (!vis) { for (let v = 0; v < VPS; v++) { POS[po + v * 3] = 0; POS[po + v * 3 + 1] = -50; POS[po + v * 3 + 2] = 0; } return; }
  for (let v = 0; v < VPS; v++) {
    const p = PRISM[v], o = po + v * 3;
    POS[o] = ST[p * 3]; POS[o + 1] = ST[p * 3 + 1]; POS[o + 2] = ST[p * 3 + 2];
    const c = v < 3 ? cT : v < 6 ? cB : cS;
    COL[o] = c[0]; COL[o + 1] = c[1]; COL[o + 2] = c[2];
    TMX[i * VPS + v] = v < 3 ? tm : 0;
    GLW[i * VPS + v] = glow;
    SHD[i * VPS + v] = shd;
  }
}

// ======================= the panel texture (content-keyed) =======================
const TOK = [['hero', '#2E3A6E'], ['.', '#E8736B'], ['wave', '#6C5B9E'], ['()', '#E8736B']];
let panelKey = '';
function hexPath(x, cx, cy, r) { x.beginPath(); for (let k = 0; k < 6; k++) { const a = Math.PI / 6 + k * Math.PI / 3; x[k ? 'lineTo' : 'moveTo'](cx + Math.cos(a) * r, cy + Math.sin(a) * r); } x.closePath(); }
function drawPanel(n, caretOn, hot) {
  const key = n + '|' + caretOn + '|' + hot;
  if (key === panelKey) return;
  panelKey = key;
  const x = PTX.x, w = PTX.c.width, h = PTX.c.height;
  x.setTransform(1, 0, 0, 1, 0, 0);
  x.fillStyle = '#FFF8EC'; x.fillRect(0, 0, w, h);
  x.fillStyle = '#EEE3F2'; x.fillRect(0, 0, w, 118);
  ['#F08A78', '#F7C46C', '#8CC59A'].forEach((c, k) => { hexPath(x, 92 + k * 62, 59, 21); x.fillStyle = c; x.fill(); });
  x.font = "46px 'Code'"; x.fillStyle = '#7B6BA8'; x.textBaseline = 'alphabetic'; x.fillText('hero.js', 300, 75);
  x.font = `${CODE_LAYOUT.size}px 'CodeB'`;
  x.fillStyle = '#CDBFE0'; x.fillText('1', 140, CODE_LAYOUT.base);
  let cx = CODE_LAYOUT.x0, left = n;
  for (const [s, c] of TOK) {
    const part = s.slice(0, Math.max(0, left)); left -= s.length;
    if (!part) break;
    x.fillStyle = hot ? '#FFFFFF' : c; x.fillText(part, cx, CODE_LAYOUT.base); cx += part.length * CODE_LAYOUT.adv;
  }
  if (caretOn) { x.fillStyle = hot ? '#FFFFFF' : '#2E3A6E'; x.fillRect(cx + 6, CODE_LAYOUT.base - 112, CODE_LAYOUT.adv - 12, 132); }
  PTX.t.needsUpdate = true;
}
function panelText(t) {
  const n = clamp(Math.floor((t - TYPE0) / TYPE_STEP) + 1, 0, CODE.length);
  const typing = t >= TYPE0 && t < TYPE_END;
  const caretOn = t >= TYPE0 - 0.3 && t < CLICK + 0.05 && (typing || Math.floor((t - TYPE_END) / 0.25) % 2 === 0);
  drawPanel(n, caretOn ? 1 : 0, t >= CLICK - 0.002 && t < CLICK + 0.085 ? 1 : 0);   // white-hot text for 2 frames on Enter
}

// ======================= shock ring at the click, subtitle plane =======================
const ringMat = new THREE.MeshBasicMaterial({ color: new THREE.Color('#FFE2C4').multiplyScalar(3.2), transparent: true, depthWrite: false, fog: false });
const ring = new THREE.Mesh(new THREE.TorusGeometry(1, 0.035, 3, 14), ringMat);
ring.position.copy(CARET_W); scene.add(ring);
const SUB_PPU = 500, SUBTXT = [['code-cartoon', 'CodeB'], [' · ExampleProduct', 'SansM']], SUB_SIZE = 164;
const SUB_W = (() => { let w = 0; for (const [s, f] of SUBTXT) { PTX.x.font = `${SUB_SIZE}px '${f}'`; w += PTX.x.measureText(s).width; } return Math.ceil(w + 140); })();
const STX = ctex(SUB_W, 230);
let subKey = '';
function drawSub(p) {
  const key = Math.round(p * 400);
  if (key === subKey) return;
  subKey = key;
  const x = STX.x;
  x.setTransform(1, 0, 0, 1, 0, 0); x.clearRect(0, 0, SUB_W, 230);
  let w = 0; for (const [s, f] of SUBTXT) { x.font = `${SUB_SIZE}px '${f}'`; w += x.measureText(s).width; }
  const x0 = (SUB_W - w) / 2, clipW = (w + 60) * p;
  x.save(); x.beginPath(); x.rect(x0 - 30, 0, clipW, 230); x.clip();
  let cx = x0;
  for (const [s, f] of SUBTXT) {
    x.font = `${SUB_SIZE}px '${f}'`;
    x.fillStyle = 'rgba(46,58,110,0.55)'; x.fillText(s, cx + 5, 172 + 6);
    x.fillStyle = f === 'CodeB' ? '#FFF3DC' : '#FFE4B8'; x.fillText(s, cx, 172);
    cx += x.measureText(s).width;
  }
  x.restore();
  STX.t.needsUpdate = true;
}
const sub = new THREE.Mesh(new THREE.PlaneGeometry(SUB_W / SUB_PPU, 230 / SUB_PPU), new THREE.MeshBasicMaterial({ map: STX.t, transparent: true, depthWrite: false, fog: false }));
sub.position.copy(new THREE.Vector3(0, -0.42, 0.14).applyMatrix4(LP_G.matrixWorld)); sub.rotation.y = LP_G.rotation.y;
scene.add(sub);

// ======================= camera: one continuous move (monotone cubic through keys, no overshoot) =======================
function pchip(keys, t) {
  const n = keys.length;
  if (t <= keys[0][0]) return keys[0][1].slice();
  if (t >= keys[n - 1][0]) return keys[n - 1][1].slice();
  let i = 0; while (t > keys[i + 1][0]) i++;
  const slope = (k, d) => {
    if (k === 0 || k === n - 1) return 0;
    const h0 = keys[k][0] - keys[k - 1][0], h1 = keys[k + 1][0] - keys[k][0];
    const d0 = (keys[k][1][d] - keys[k - 1][1][d]) / h0, d1 = (keys[k + 1][1][d] - keys[k][1][d]) / h1;
    if (d0 * d1 <= 0) return 0;
    const w1 = 2 * h1 + h0, w2 = h1 + 2 * h0;
    return (w1 + w2) / (w1 / d0 + w2 / d1);
  };
  const t0 = keys[i][0], h = keys[i + 1][0] - t0, s = (t - t0) / h, s2 = s * s, s3 = s2 * s;
  return keys[i][1].map((p0, d) => {
    const p1 = keys[i + 1][1][d], m0 = slope(i, d) * h, m1 = slope(i + 1, d) * h;
    return (2 * s3 - 3 * s2 + 1) * p0 + (s3 - 2 * s2 + s) * m0 + (-2 * s3 + 3 * s2) * p1 + (s3 - s2) * m1;
  });
}
//           t            camera position          look-at target
const CAMK = [
  [0.00,          [-5.2, 2.35, 10.9,   0.30, 3.12, -1.2]],   // wide 3/4 from the left: lake, glitter, the title forming in the sky
  [POUR0 - 0.05,  [-2.9, 2.55, 10.3,   0.25, 3.22, -1.2]],   // slow orbit to the right while the title locks
  [POUR0 + POUR_SPAN + POUR_D + 0.1, [0.5, 1.62, 7.45,  0.0, 1.32, 0.95]],   // dolly down with the pour onto the panel
  [CLICK - 0.02,  [0.75, 1.56, 6.75,   0.05, 1.30, 0.95]],   // slow push while the code types
  [CLICK + 0.55,  [0.10, 1.70, 7.9,    0.10, 1.12, 0.7]],    // pulled back: the burst and the forming hero
  [FORM_END + 0.4,[-1.45, 1.32, 7.15,   0.55, 1.18, 0.6]],    // orbit left round the hero while he waves
  [T_POST,        [-1.28, 1.16, 7.05,  1.86, 1.52, 0.4]],    // poster framing: hero left, title right in the sky; stands from here
  [DUR,           [-1.28, 1.16, 7.05,  1.86, 1.52, 0.4]],
];
function camAt(t) {
  const v = pchip(CAMK, t);
  const tau = t - CLICK, sh = tau > 0 && tau < 0.3 ? 0.07 * Math.exp(-tau / 0.07) : 0;
  camera.position.set(v[0], v[1], v[2]);
  camera.lookAt(v[3] + sh * Math.sin(tau * 83), v[4] + sh * Math.sin(tau * 97 + 1.1), v[5]);
}

// ======================= sound cue sheet (same constants as the picture; 1/24 grid: full frame rate) =======================
const CUES = []; window.CUES = CUES;
const cue = (t, k, g = 1, extra) => { if (t >= 0 && t < DUR) CUES.push(Object.assign({ t: +snap(t).toFixed(3), k, g }, extra || {})); };
{
  const PENTA = [1047, 1175, 1319, 1568, 1760, 2093, 2349, 2637, 3136, 3520, 4186, 4699];
  cue(0, 'swirl', 0.9);
  // title: one plink when a letter completes (its last shard locks) + glitter on every shard lock
  const letterEnd = new Map();
  for (let j = 0; j < TITLE.n; j++) letterEnd.set(TITLE.letter[j], Math.max(letterEnd.get(TITLE.letter[j]) || -9, B1[j]));
  [...letterEnd.entries()].sort((a, b) => a[1] - b[1]).forEach(([L, te], i) => cue(te, 'plink', 0.55, { p: PENTA[Math.min(11, i)] }));
  const tLocks = []; for (let j = 0; j < TITLE.n; j++) if (B1[j] > 0) tLocks.push(+snap(B1[j]).toFixed(3));
  cue(Math.min(...tLocks), 'glitter', 0.5, { ts: tLocks, lo: 2400, hi: 5200 });
  cue(POUR0, 'whoosh_down', 0.8);
  const pLocks = []; for (let i = 0; i < NP; i++) pLocks.push(+snap(B2[i]).toFixed(3));
  cue(Math.min(...pLocks), 'glitter', 0.35, { ts: pLocks, lo: 1800, hi: 3600 });
  cue(Math.max(...pLocks), 'settle', 0.6);
  for (let i = 0; i < CODE.length; i++) cue(TYPE0 + i * TYPE_STEP, 'key', 0.55);
  cue(CLICK, 'click', 1.0); cue(CLICK, 'shatter', 1.0); cue(CLICK, 'boom', 0.9);
  cue(FORM0 - 0.05, 'suck', 0.7);
  const hLocks = []; for (let i = 0; i < NP; i++) if (ROLE[i] === 0) hLocks.push(+snap(B4[i]).toFixed(3));
  cue(Math.min(...hLocks), 'glitter', 0.42, { ts: hLocks, lo: 1400, hi: 4400, rise: 1 });
  cue(FORM_END, 'lock', 0.85);
  cue(DRIPS.length ? Math.min(...DRIPS) : CLICK + 0.6, 'drips', 0.5, { ts: DRIPS.map(d => +snap(d).toFixed(3)) });
  for (let k = 0; k < 3; k++) cue(RAISE1 + (k + 0.25) / WAVE_HZ, 'swish', 0.3);
  const lpEnd = new Map();
  for (let i = 0; i < NP; i++) if (ROLE[i] === 1) { const L = LPS.letter[TGT[i]]; lpEnd.set(L, Math.max(lpEnd.get(L) || -9, B4[i])); }
  [...lpEnd.entries()].sort((a, b) => a[1] - b[1]).forEach(([L, te], i) => cue(te, 'plink', 0.5, { p: PENTA[Math.max(0, 9 - i)] }));
  const lLocks = []; for (let i = 0; i < NP; i++) if (ROLE[i] === 1) lLocks.push(+snap(B4[i]).toFixed(3));
  cue(Math.min(...lLocks), 'glitter', 0.38, { ts: lLocks, lo: 2000, hi: 4800 });
  cue(SUB0, 'shine', 0.45);
  cue(T_POST, 'chime', 0.95);
  CUES.sort((a, b) => a.t - b.t);
}

// ======================= render entry point =======================
let frameNo = 0;
window.renderAt = function (t) {
  frameNo++;
  camAt(t);
  updateLake(W, t, RIPPLES, 1 - 0.35 * sstep(T_POST - 0.5, T_POST + 0.5, t));
  updateLife(W, t);
  xform(PAN.S, NP, panelMatrix(Math.min(t, CLICK)), PW);
  heroWorld(t, HW);
  for (let i = 0; i < M; i++) writeShard(i, t);
  for (const k of ['position', 'color', 'aTextMix', 'aGlow', 'aShadow']) sg.attributes[k].needsUpdate = true;
  panelText(t);
  const rk = inv(CLICK, CLICK + 0.42, t);
  ring.visible = rk > 0 && rk < 1;
  ring.scale.setScalar(0.25 + 2.4 * E.outC(rk)); ringMat.opacity = (1 - rk) * (1 - rk);
  ring.quaternion.copy(PANEL_G.quaternion);
  const sp = E.ioQ(inv(SUB0, SUB1, t)); drawSub(sp); sub.visible = sp > 0;
  composer.render();
};
window.renderAt(window.__hfThreeTime || 0);
window.__ready = true;
