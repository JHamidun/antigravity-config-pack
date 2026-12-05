// techno.js — «Техно-моушн с частицами»: 10 s style test. Smooth 24 fps (no twos), everything a pure function of t.
// Render order per frame: [bg quad] + [floor grid + particles] + [HUD glow canvas]  -> UnrealBloom -> OutputPass (ACES,
// sRGB) -> dither -> screen; then WITHOUT bloom: crisp text planes in 3D (same camera) + HUD text canvas (screen space).
import * as THREE from 'three';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';
import { ShaderPass } from 'three/addons/postprocessing/ShaderPass.js';
import { buildForms } from './techno_forms.js';
import { evalAll, cursorX, wipeX, outX, WAVE_HZ } from './techno_eval.js';
import { X, Y, D0, FOV, DUR, TITLE, TERM, CODE, HERO_C, POSTER, FLOOR_Y, T, TYPE_T, TURN, STILL } from './techno_layout.js';
import { drawHud } from './techno_hud.js';
import { drawParts } from './techno_lib.js';

// ---------------- fonts first (canvas text before the font loads is drawn in a fallback face) ----------------
const FACES = ['Code', 'CodeB', 'Sans', 'SansM'];
await document.fonts.ready;
await Promise.all(FACES.map(f => document.fonts.load(`40px '${f}'`, 'АБВабв{}#>·').then(l => { if (!l.length) console.error('font not loaded: ' + f); })));

const K = window.K, { clamp, lerp, inv, E } = K;
const Q = window.QS, NOBLOOM = Q.get('nobloom') === '1', NOHUD = Q.get('nohud') === '1';
const N = 24576, M = 3600, NT = N + M, SHUT = 0.4 / 24;        // 144-degree shutter: streak = motion over 0.4 frame (180 smeared the spatula)

// ---------------- renderer, cameras ----------------
const cv = document.getElementById('cv');
const renderer = new THREE.WebGLRenderer({ canvas: cv, antialias: false, preserveDrawingBuffer: true, alpha: false, powerPreference: 'high-performance' });
renderer.setPixelRatio(1); renderer.setSize(CW, CH, false);
const TM = { aces: THREE.ACESFilmicToneMapping, neutral: THREE.NeutralToneMapping, agx: THREE.AgXToneMapping }[Q.get('tm') || 'neutral'];
renderer.toneMapping = TM; renderer.toneMappingExposure = 1.0;
renderer.outputColorSpace = THREE.SRGBColorSpace;
const camera = new THREE.PerspectiveCamera(FOV, CW / CH, 0.1, 500);
const ortho = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
const quad = () => new THREE.PlaneGeometry(2, 2);

// ---------------- background: deep navy radial, faint screen grid ----------------
const bgMat = new THREE.ShaderMaterial({
  uniforms: { uRes: { value: new THREE.Vector2(CW, CH) }, uWarm: { value: 0 } },
  vertexShader: 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }',
  fragmentShader: `uniform vec2 uRes; uniform float uWarm; varying vec2 vUv;
    void main(){
      vec2 p = (vUv - 0.5) * vec2(uRes.x / uRes.y, 1.0);
      float r = length(p - vec2(0.0, 0.06));
      vec3 c0 = mix(vec3(0.010, 0.020, 0.048), vec3(0.030, 0.020, 0.018), uWarm), c1 = vec3(0.0015, 0.0025, 0.006);
      vec3 col = mix(c0, c1, smoothstep(0.0, 1.0, r));
      vec2 g = abs(fract(gl_FragCoord.xy / 48.0 - 0.5) - 0.5) * 48.0;
      float ln = 1.0 - smoothstep(0.0, 1.2, min(g.x, g.y));
      col += vec3(0.004, 0.010, 0.022) * ln * (1.0 - smoothstep(0.15, 1.05, r));
      gl_FragColor = vec4(col, 1.0);
    }`,
  depthTest: false, depthWrite: false,
});
const bgScene = new THREE.Scene(); bgScene.add(new THREE.Mesh(quad(), bgMat));

// ---------------- scene: floor grid with depth fog + the particles ----------------
const scene = new THREE.Scene();
const floorMat = new THREE.ShaderMaterial({
  uniforms: { uCam: { value: new THREE.Vector3() }, uRingC: { value: new THREE.Vector2() }, uRingR: { value: 0 }, uRingA: { value: 0 }, uWarm: { value: 0 } },
  vertexShader: 'varying vec3 vW; void main(){ vec4 w = modelMatrix * vec4(position, 1.0); vW = w.xyz; gl_Position = projectionMatrix * viewMatrix * w; }',
  fragmentShader: `uniform vec3 uCam; uniform vec2 uRingC; uniform float uRingR, uRingA, uWarm; varying vec3 vW;
    float gl(vec2 p, float s, float w){ vec2 q = p / s; vec2 g = abs(fract(q - 0.5) - 0.5) / fwidth(q); return 1.0 - min(min(g.x, g.y) / w, 1.0); }
    void main(){
      float minor = gl(vW.xz, 1.0, 1.0), major = gl(vW.xz, 5.0, 1.4);
      float d = length(vW - uCam), fog = exp(-d * 0.05) * smoothstep(3.0, 9.0, d);
      vec3 cool = vec3(0.06, 0.20, 0.55), warm = vec3(0.55, 0.28, 0.08);
      vec3 col = mix(cool, warm, uWarm * 0.12) * (minor * 0.28 + major * 0.75) * fog;
      float rr = length(vW.xz - uRingC), ring = uRingA * exp(-pow((rr - uRingR) / 0.9, 2.0));
      col += vec3(1.2, 0.75, 0.38) * ring * (minor * 0.9 + major * 1.2 + 0.08) * fog * 2.0;
      gl_FragColor = vec4(col, 1.0);
    }`,
  blending: THREE.AdditiveBlending, depthTest: false, depthWrite: false, transparent: true,
});
const floor = new THREE.Mesh(new THREE.PlaneGeometry(400, 400), floorMat);
floor.rotation.x = -Math.PI / 2; floor.position.set(0, FLOOR_Y, -150); scene.add(floor);

// particles: one instanced quad per particle, stretched along its screen-space motion over the shutter (capsule sprite)
const F = buildForms(N, M);
const qgeo = new THREE.InstancedBufferGeometry();
qgeo.setAttribute('position', new THREE.BufferAttribute(new Float32Array([-1, -1, 0, 1, -1, 0, 1, 1, 0, -1, 1, 0]), 3));
qgeo.setIndex([0, 1, 2, 0, 2, 3]);
const inst = (n, k) => { const a = new THREE.InstancedBufferAttribute(new Float32Array(n * k), k); a.setUsage(THREE.DynamicDrawUsage); return a; };
const aP0 = inst(NT, 3), aP1 = inst(NT, 3), aCol = inst(NT, 3), aSA = inst(NT, 2);
qgeo.setAttribute('aP0', aP0); qgeo.setAttribute('aP1', aP1); qgeo.setAttribute('aCol', aCol); qgeo.setAttribute('aSA', aSA);
qgeo.instanceCount = NT;
const pMat = new THREE.ShaderMaterial({
  uniforms: { uRes: { value: new THREE.Vector2(CW, CH) }, uD0: { value: D0 }, uFogNear: { value: D0 + 2.5 }, uFogK: { value: 0.06 } },
  vertexShader: `attribute vec3 aP0; attribute vec3 aP1; attribute vec3 aCol; attribute vec2 aSA;
    uniform vec2 uRes; uniform float uD0, uFogNear, uFogK;
    varying vec3 vCol; varying vec3 vQ; varying float vR; varying float vA;
    void main(){
      vec4 c1 = projectionMatrix * modelViewMatrix * vec4(aP1, 1.0), c0 = projectionMatrix * modelViewMatrix * vec4(aP0, 1.0);
      vA = 0.0; vCol = aCol; vQ = vec3(0.0); vR = 1.0;
      if (c1.w < 0.3 || c0.w < 0.3 || aSA.y < 0.0005) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); return; }
      vec2 s1 = c1.xy / c1.w * 0.5 * uRes, s0 = c0.xy / c0.w * 0.5 * uRes;
      float r = aSA.x * uD0 / c1.w * 0.5, a = aSA.y;
      if (r < 0.9) { a *= (r / 0.9) * (r / 0.9); r = 0.9; }
      vec2 d = s1 - s0; float len = length(d);
      if (len > 220.0) { s0 = s1 - d / len * 220.0; len = 220.0; }
      vec2 dir = len > 0.001 ? d / len : vec2(1.0, 0.0), nrm = vec2(-dir.y, dir.x);
      float R = r * 2.4, along = position.x < 0.0 ? -R : len + R;
      vec2 p = s0 + dir * along + nrm * position.y * R;
      vQ = vec3(along, position.y * R, len); vR = r;
      float fog = exp(-max(0.0, c1.w - uFogNear) * uFogK);
      vA = a * fog * r / (r + len * 0.5);
      gl_Position = vec4(p / (0.5 * uRes) * c1.w, c1.z, c1.w);
    }`,
  fragmentShader: `varying vec3 vCol; varying vec3 vQ; varying float vR; varying float vA;
    void main(){
      float x = vQ.x, len = vQ.z, dx = x < 0.0 ? -x : (x > len ? x - len : 0.0);
      float d = length(vec2(dx, vQ.y)) / vR;
      float I = (exp(-d * d * 2.0) + 0.16 * exp(-d * 1.5)) * vA;
      if (I < 0.0015) discard;
      gl_FragColor = vec4(vCol * I, 1.0);
    }`,
  blending: THREE.AdditiveBlending, depthTest: false, depthWrite: false, transparent: true,
});
const points = new THREE.Mesh(qgeo, pMat); points.frustumCulled = false; scene.add(points);

// ---------------- HUD canvases: glow (bloomed) and text (crisp, screen space) ----------------
function canvasTex(w, h) { const c = document.createElement('canvas'); c.width = w; c.height = h;
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.generateMipmaps = false; t.minFilter = THREE.LinearFilter; t.magFilter = THREE.LinearFilter;
  return { c, x: c.getContext('2d'), t }; }
const glow = canvasTex(CW, CH), hudTxt = canvasTex(CW, CH);
const glowMat = new THREE.ShaderMaterial({ uniforms: { map: { value: glow.t }, uGain: { value: 1.5 } },
  vertexShader: 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }',
  fragmentShader: 'uniform sampler2D map; uniform float uGain; varying vec2 vUv; void main(){ vec4 c = texture2D(map, vUv); gl_FragColor = vec4(c.rgb * c.a * uGain, 1.0); }',
  blending: THREE.AdditiveBlending, depthTest: false, depthWrite: false, transparent: true });
const glowScene = new THREE.Scene(); glowScene.add(new THREE.Mesh(quad(), glowMat));
const hudScene = new THREE.Scene();
hudScene.add(new THREE.Mesh(quad(), new THREE.MeshBasicMaterial({ map: hudTxt.t, transparent: true, depthTest: false, depthWrite: false, toneMapped: false })));

// ---------------- crisp text planes in 3D (rendered after the bloom, same camera) ----------------
const textScene = new THREE.Scene();
function textPlane(x0, y0, w, h, res = 2) {      // layout px rectangle
  const c = document.createElement('canvas'); c.width = Math.round(w * res); c.height = Math.round(h * res);
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8;
  const m = new THREE.Mesh(new THREE.PlaneGeometry(w / 100, h / 100), new THREE.MeshBasicMaterial({ map: t, transparent: true, depthTest: false, depthWrite: false, toneMapped: false }));
  m.position.set(X(x0 + w / 2), Y(y0 + h / 2), 0.06); textScene.add(m);
  const x = c.getContext('2d');
  return { m, c, x, t, x0, y0, w, h, res, key: null };
}
function paint(P, key, draw) {
  P.m.visible = key !== null;
  if (key === null || key === P.key) return;
  P.key = key;
  const x = P.x; x.setTransform(1, 0, 0, 1, 0, 0); x.clearRect(0, 0, P.c.width, P.c.height);
  x.setTransform(P.res, 0, 0, P.res, -P.x0 * P.res, -P.y0 * P.res);     // draw() works in layout px
  draw(x); P.t.needsUpdate = true;
}
// soft wipe mask: keep layout x in [a, b] with soft edges (destination-in)
function maskX(x, a, b, soft, y0, y1) {
  x.globalCompositeOperation = 'destination-in';
  const g = x.createLinearGradient(a - soft, 0, b + soft, 0), w = (b - a) + 2 * soft;
  const s = soft / w; g.addColorStop(0, 'rgba(0,0,0,0)'); g.addColorStop(Math.min(0.5, s * 2), 'rgba(0,0,0,1)');
  g.addColorStop(Math.max(0.5, 1 - s * 2), 'rgba(0,0,0,1)'); g.addColorStop(1, 'rgba(0,0,0,0)');
  x.fillStyle = g; x.fillRect(a - soft, y0, b - a + 2 * soft, y1 - y0);
  x.globalCompositeOperation = 'source-over';
}
const TB = F.titleBox, PB = F.posterBox;
const titleP = textPlane(TB.x0 - 120, TITLE.base - 200, TB.x1 - TB.x0 + 240, 280);
const codeP = textPlane(TERM.cx - TERM.w / 2, TERM.cy - TERM.h / 2, TERM.w, TERM.h);
const posterP = textPlane(POSTER.x - 60, POSTER.base - 180, 1240, 340);
const font = (size, f) => `${size}px ${f}`;
function drawTitle(t) {
  const wX = wipeX(F, t), oX = outX(F, t), on = t >= T.wipe0 && t < T.out1;
  paint(titleP, on ? `${Math.round(wX)}|${Math.round(oX)}` : null, x => {
    x.font = font(TITLE.size, TITLE.font); x.textAlign = 'center'; x.textBaseline = 'alphabetic';
    x.fillStyle = '#F2FBFF'; x.fillText(TITLE.str, TITLE.cx, TITLE.base);
    maskX(x, Math.max(TB.x0 - 300, oX), wX, 34, TITLE.base - 220, TITLE.base + 90);
  });
}
const blink = t => Math.floor(t / 0.265) % 2 === 0;
function drawCode(t) {
  const on = t >= T.term0 + 0.55 && t < TURN + 0.36, n = TYPE_T.filter(v => v <= t).length;
  const fade = 1 - clamp((t - TURN - 0.06) / 0.3), fl = t >= TURN ? Math.exp(-(t - TURN) / 0.07) : 0;
  const appear = clamp((t - T.term0 - 0.55) / 0.35);
  const typing = t >= T.type0 && t < T.type1 + 0.05, curOn = t < TURN && (typing || blink(t));
  const key = on ? `${n}|${curOn}|${(fade * 20) | 0}|${(fl * 20) | 0}|${(appear * 20) | 0}` : null;
  paint(codeP, key, x => {
    x.globalAlpha = fade * appear;
    x.font = font(28, "'Code'"); x.fillStyle = 'rgba(140,220,255,0.72)'; x.textAlign = 'center';
    x.fillText('hero.js — zsh', TERM.cx, TERM.cy - TERM.h / 2 + TERM.head / 2 + 10);
    x.textAlign = 'left'; x.font = font(CODE.size, CODE.font);
    x.fillStyle = '#39E5FF'; x.fillText(CODE.prompt, CODE.x, CODE.base);
    const hot = fl > 0.02;
    x.fillStyle = hot ? `rgb(255,${(250 - 30 * fl) | 0},${(235 - 90 * fl) | 0})` : '#F4FBFF';
    x.fillText(CODE.str.slice(0, n), F.codeX0, CODE.base);
    if (curOn) { x.fillStyle = 'rgba(160,240,255,0.92)'; x.fillRect(cursorX(F, t) + 6, CODE.base - CODE.size * 0.74, CODE.size * 0.56, CODE.size * 0.9); }
    x.globalAlpha = 1;
  });
}
function drawPoster(t) {
  const on = t >= T.pwipe0;
  const pw = lerp(PB.x0 - 80, PB.x0 + PB.w1 + 80, E.ioC(inv(T.pwipe0, T.pwipe1, t)));
  const total = F.subLayout.reduce((a, p) => a + Array.from(p.s).length, 0);
  const sn = Math.floor(total * clamp((t - T.sub0) / (T.sub1 - T.sub0)) + 1e-6);
  paint(posterP, on ? `${Math.round(pw)}|${sn}` : null, x => {
    x.font = font(POSTER.size, POSTER.font); x.textAlign = 'left'; x.textBaseline = 'alphabetic';
    x.fillStyle = '#FFF6EA'; x.fillText(POSTER.str, POSTER.x, POSTER.base);
    maskX(x, PB.x0 - 400, pw, 30, POSTER.base - 200, POSTER.base + 60);
    if (sn > 0) drawParts(x, F.subLayout, POSTER.subSize, POSTER.x, POSTER.subBase, sn);
  });
}

// ---------------- post: bloom, output (tone map + sRGB), dither ----------------
const composer = new EffectComposer(renderer);
composer.setPixelRatio(1); composer.setSize(CW, CH);
composer.addPass(new RenderPass(bgScene, ortho));
const mainPass = new RenderPass(scene, camera); mainPass.clear = false; composer.addPass(mainPass);
const glowPass = new RenderPass(glowScene, ortho); glowPass.clear = false; composer.addPass(glowPass);
const bloom = new UnrealBloomPass(new THREE.Vector2(CW, CH), 0.78, 0.5, 0.22);
if (!NOBLOOM) composer.addPass(bloom);
// the turn: a shockwave ring refracts the picture (radial UV offset + a slight chromatic split along the front)
const shock = new ShaderPass({
  uniforms: { tDiffuse: { value: null }, uC: { value: new THREE.Vector2(0.5, 0.5) }, uR: { value: 0 }, uS: { value: 0 }, uAsp: { value: CW / CH } },
  vertexShader: 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }',
  fragmentShader: `uniform sampler2D tDiffuse; uniform vec2 uC; uniform float uR, uS, uAsp; varying vec2 vUv;
    void main(){
      vec2 p = vUv - uC; p.x *= uAsp; float r = length(p), d = r - uR;
      float k = uS * exp(-d * d / (0.045 * 0.045)) * sign(d + 1e-5) * -1.0;
      vec2 dir = r > 1e-4 ? p / r : vec2(0.0); dir.x /= uAsp;
      vec2 o = dir * k * 0.022;
      vec3 c = vec3(texture2D(tDiffuse, vUv + o * 1.25).r, texture2D(tDiffuse, vUv + o).g, texture2D(tDiffuse, vUv + o * 0.75).b);
      c += vec3(1.0, 0.82, 0.62) * uS * exp(-d * d / (0.012 * 0.012)) * 0.35;
      gl_FragColor = vec4(c, 1.0);
    }`,
});
composer.addPass(shock);
composer.addPass(new OutputPass());
const dither = new ShaderPass({
  uniforms: { tDiffuse: { value: null }, uSeed: { value: 0 } },
  vertexShader: 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }',
  fragmentShader: `uniform sampler2D tDiffuse; uniform float uSeed; varying vec2 vUv;
    float h(vec2 p){ return fract(sin(dot(p, vec2(12.9898, 78.233)) + uSeed * 0.6180339) * 43758.5453); }
    void main(){ vec4 c = texture2D(tDiffuse, vUv); float n = (h(gl_FragCoord.xy) + h(gl_FragCoord.xy + 31.7) - 1.0) / 255.0; gl_FragColor = vec4(c.rgb + n, 1.0); }`,
});
composer.addPass(dither);

// ---------------- camera: slow drift, a push to the terminal, the turn re-frames to the hero, still poster ----------------
const CAMK = [
  [0.0, { x: 0, y: 0, zoom: 1.0 }], [2.0, { x: 0, y: -6, zoom: 1.03 }], [3.25, { x: 165, y: -10, zoom: 1.07 }],
  [TURN, { x: 178, y: -10, zoom: 1.075 }], [TURN + 0.6, { x: -60, y: -16, zoom: 0.97 }],     // leads the swarm to the hero
  [STILL - 0.08, { x: -16, y: -8, zoom: 1.0 }], [DUR, { x: -10, y: -6, zoom: 1.004 }],
];
function camAt(t) {
  let c = CAMK[CAMK.length - 1][1];
  for (let i = 1; i < CAMK.length; i++) if (t <= CAMK[i][0]) {
    const [t0, a] = CAMK[i - 1], [t1, b] = CAMK[i], k = E.ioC(inv(t0, t1, t));
    c = { x: lerp(a.x, b.x, k), y: lerp(a.y, b.y, k), zoom: Math.exp(lerp(Math.log(a.zoom), Math.log(b.zoom), k)) }; break;
  }
  const calm = t < STILL ? 1 : 0.5;
  const sx = (0.06 * Math.sin(0.52 * t + 0.3) + 0.025 * Math.sin(1.07 * t + 1.1)) * calm, sy = 0.04 * Math.cos(0.41 * t + 0.2) * calm;
  const yaw = (0.03 * Math.sin(0.29 * t + 0.5) + 0.01 * Math.sin(0.71 * t)) * calm;
  const sh = t >= TURN && t < TURN + 0.36 ? 0.05 * Math.pow(1 - (t - TURN) / 0.36, 2) : 0;
  const tx = X(c.x) + sx + sh * Math.sin(t * 2 * Math.PI * 23), ty = Y(c.y) + sy + sh * Math.cos(t * 2 * Math.PI * 29), d = D0 / c.zoom;
  camera.position.set(tx + Math.sin(yaw) * d, ty + 0.3, Math.cos(yaw) * d);
  camera.lookAt(tx, ty, 0);
  camera.updateMatrixWorld();
  return c;
}
const _v = new THREE.Vector3();
function project(wx, wy, wz) { _v.set(wx, wy, wz).project(camera); return [(_v.x + 1) * 0.5 * CW, (1 - _v.y) * 0.5 * CH]; }

// ---------------- sound cue sheet (same constants as the picture); smooth 24 fps -> snap to the FRAME grid ----------------
const CUES = []; window.CUES = CUES;
const cue = (t, k, g = 1, extra) => CUES.push(Object.assign({ t: +(Math.ceil(t * 24 - 1e-6) / 24).toFixed(4), k, g }, extra || {}));
{
  cue(0.04, 'swarm', 0.75);                       // the pad is the score itself (sound/synth.py music_techno)
  const r = K.rngOf('bleeps'); for (let t = 0.18; t < 1.45; t += 0.11 + r() * 0.16) cue(t, 'bleep', 0.35 + 0.25 * r(), { p: [1318, 1568, 1760, 2093, 2349][Math.floor(r() * 5)] });
  cue(T.wipe0, 'scan', 0.55); cue(T.wipe1 + 0.02, 'lock', 0.6);
  cue(T.out0, 'whoosh', 0.45); cue(T.term0 + 0.3, 'stream', 0.55);
  TYPE_T.forEach(tc => cue(tc, 'key', 0.6));
  cue(T.charge0, 'riser', 0.85);
  cue(TURN, 'click', 1.0); cue(TURN, 'pulse', 1.0); cue(TURN + 0.04, 'sweep', 0.7);
  cue(T.lock, 'lock_big', 0.85);
  for (let n = 0; n < 6; n++) { const tp = T.wave0 + (0.25 + n) / WAVE_HZ; if (tp > T.wave0 + 0.1 && tp < T.wave1) cue(tp, 'blip', 0.32, { p: 988 + 110 * (n % 3) }); }
  cue(T.ring0, 'unspool', 0.6); cue(T.pwipe0, 'scan', 0.45); cue(T.sub0, 'chatter', 0.5);
  cue(STILL - 0.06, 'resolve', 0.9);
  CUES.sort((a, b) => a.t - b.t);
}

// ---------------- the render entry point ----------------
const camState = { c: null };
const PROF = Q.get('prof') === '1', gl = renderer.getContext(); window.__prof = [];
const mark = PROF ? (name, fin) => { if (fin) gl.finish(); window.__prof.push([name, performance.now()]); } : () => {};
window.renderAt = function (t) {
  t = Math.max(0, Math.min(DUR, t));
  mark('start');
  evalAll(F, Math.max(0, t - SHUT), aP0.array, null, null);
  evalAll(F, t, aP1.array, aCol.array, aSA.array);
  aP0.needsUpdate = aP1.needsUpdate = aCol.needsUpdate = aSA.needsUpdate = true;
  mark('eval');
  const c = camAt(t); camState.c = c;
  const warm = E.ioQ(inv(TURN, TURN + 0.8, t));
  bgMat.uniforms.uWarm.value = warm * 0.15; floorMat.uniforms.uWarm.value = warm;
  // the click: exposure flash (OutputPass reads it) and the shockwave front, same speed as the HUD ring
  renderer.toneMappingExposure = 1 + (t >= TURN ? 0.85 * Math.exp(-(t - TURN) / 0.09) : 0);
  { const [sx, sy] = project(F.pulseC[0], F.pulseC[1], 0), q = (t - TURN) / 0.8;
    shock.uniforms.uC.value.set(sx / CW, 1 - sy / CH);
    shock.uniforms.uR.value = Math.max(0, (t - TURN) * T.pulseV * c.zoom / CH);
    shock.uniforms.uS.value = t >= TURN && q < 1 ? Math.pow(1 - q, 2) : 0;
    shock.enabled = shock.uniforms.uS.value > 0.001; }
  floorMat.uniforms.uCam.value.copy(camera.position);
  const [pcx] = F.pulseC; floorMat.uniforms.uRingC.value.set(pcx, 0);
  floorMat.uniforms.uRingR.value = Math.max(0, (t - TURN) * T.pulseV / 100 * 1.15);
  floorMat.uniforms.uRingA.value = t >= TURN ? Math.exp(-(t - TURN) / 0.55) : 0;
  dither.uniforms.uSeed.value = Math.round(t * 24);
  if (!NOHUD) drawHud(glow.x, hudTxt.x, t, { F, project, cursorX, camera: c, N });
  else { glow.x.clearRect(0, 0, CW, CH); hudTxt.x.clearRect(0, 0, CW, CH); }
  if (Q.get('dbg') === 'hero') { hudTxt.x.fillStyle = '#334'; hudTxt.x.fillRect(1000, 60, 900, 900); hudTxt.x.drawImage(F.heroCanvas, 1000, 60, 900, 900); }
  glow.t.needsUpdate = true; hudTxt.t.needsUpdate = true;
  mark('hud2d');
  drawTitle(t); drawCode(t); drawPoster(t);
  mark('text2d');
  renderer.setRenderTarget(null);
  composer.render();
  mark('composer', true);
  renderer.autoClear = false; renderer.setRenderTarget(null);
  renderer.render(textScene, camera);
  renderer.render(hudScene, ortho);
  renderer.autoClear = true;
  mark('overlay', true);
};
window.__dbg = { evalFull: t => evalAll(F, t, aP1.array, aCol.array, aSA.array), evalPos: t => evalAll(F, t, aP0.array, null, null) };   // bench only
window.renderAt(0);
window.__ready = true;
