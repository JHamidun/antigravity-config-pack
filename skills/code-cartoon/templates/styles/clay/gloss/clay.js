// clay.js — «Пластилин» (claymation): the 10 s style test of code-cartoon, three.js r181.
// A stop-motion set: a felt wall with a cove into a felt floor, a soft key light from the top left (big soft VSM shadows +
// contact shadows rendered from below the floor and from behind the wall). Everything is plasticine: rolled snakes laid
// along letter skeletons, balls, an egg — with fingerprints, tool marks, lumps (procedural, clay_shaders.js).
// Story: snakes roll out into «Мультик кодом» on the wall -> the camera steps down to a clay card where `hero.wave()` is
// pressed in letter by letter -> Enter (a clay key squashes) -> a lump drops and SPLATS into a fried egg (4.417 s), which
// wobbles, stands up into the egg-Socrates, gets legs, toga, glasses, laurel, arms -> waves; meanwhile the title is
// re-rolled into «Пластилин» and a plaque «code-cartoon · ExampleProduct» is pressed under it -> static poster from 7.0 s.
// Stop-motion rules: EVERYTHING is a function of the drawing number d = floor(t·12) (on twos: poses, camera, light flicker,
// grain, replacement jitter of every part, per-drawing re-sculpt of every surface), so frames 2d and 2d+1 are identical and
// render.py copies the second (window.frameKey). No Math.random; randomness = K.rngOf(id, d). Sound = window.CUES.
import * as THREE from 'three';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { ShaderPass } from 'three/addons/postprocessing/ShaderPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';
import { clayMat, feltMat, SHARED } from './clay_shaders.js';
import { snakeGeometry, revealSnake, glyphPath, ballGeometry, addSeed } from './clay_geo.js';
import { buildHero } from './clay_hero.js';

const FACES = ['Code', 'CodeB', 'Sans', 'SansM'];
await document.fonts.ready;
await Promise.all(FACES.map(f => document.fonts.load(`40px '${f}'`, 'АБВабв{}#>').then(l => { if (!l.length) console.error(`font not loaded: ${f} (check ../fonts/)`); })));

const { clamp, lerp, inv, E, rngOf } = K;
const DUR = TIMING.duration, FPS = TIMING.fps;
const SC = n => { const s = TIMING.scenes.find(x => x.name === n); if (!s) throw new Error('scene not in timing: ' + n); return s; };
const dOf = t => Math.floor(t * 12 + 1e-6);                  // drawing number (on twos)
const dAt = t => Math.ceil(t * 12 - 1e-6);                   // first drawing at or after t
const NOPOST = QS.get('nopost') === '1', NOCONTACT = QS.get('nocontact') === '1';

// ============================== beats, in DRAWINGS (12 per second) ==============================
const D_CODE = dAt(SC('s2_code').start);          // 29: the card scene
const D_TURN = Math.round(TIMING.turn.t * 12);    // 53: SPLAT (4.417 s); NOT dAt: 4.4167*12 = 53.0004 -> ceil 54 (pitfall 130)
const D_POST = dAt(SC('s4_poster').start);        // 84: poster, nothing moves after it
const TITLE_D0 = -8, TITLE_STEP = 2;              // letter i of the title starts at drawing -8 + 2i (4 letters done at t = 0)
const CAM_TO_CODE = [22, 30];                     // camera booms down from the title to the card
const CARD_D = 27;                                // the card is slapped onto the wall (27, 28 settle)
const TYPE_D0 = D_CODE + 1, TYPE_STEP = 2;        // char k pressed in at drawing 30 + 2k (11 chars: 30..50)
const D_ENTER = D_TURN - 2;                       // 51: the Enter key squashes
const D_FALL = D_TURN - 2;                        // 51..52 the lump falls, 53 splat
const CAM_TO_HERO = [D_TURN + 2, D_TURN + 8];     // 55..61
const RETITLE = D_POST - 14;                      // 70: old title rolls back in
const NEWTITLE_D0 = D_POST - 12, NEWTITLE_STEP = 1;     // 72: «Пластилин» rolls out, a letter per drawing
const PLAQUE_D = D_POST - 6;                      // 78: the plaque is pressed on, then its letters
const CAM_TO_POSTER = [D_POST - 12, D_POST - 1];  // 72..83

// ============================== renderer, composer, camera ==============================
const cv = document.getElementById('cv');
const renderer = new THREE.WebGLRenderer({ canvas: cv, antialias: false, preserveDrawingBuffer: true, powerPreference: 'high-performance' });
renderer.setPixelRatio(1); renderer.setSize(CW, CH, false);
renderer.toneMapping = THREE.NeutralToneMapping; renderer.toneMappingExposure = 1.0;
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.VSMShadowMap;
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(30, CW / CH, 0.1, 300);
const composer = new EffectComposer(renderer, new THREE.WebGLRenderTarget(CW, CH, { type: THREE.HalfFloatType, samples: 4 }));
composer.addPass(new RenderPass(scene, camera));
composer.addPass(new OutputPass());
// photographed stop-motion: a soft vignette and fine grain that changes every drawing (in display space, after tone mapping)
const FinishShader = {
  uniforms: { tDiffuse: { value: null }, uSeed: { value: 0 }, uGrain: { value: 2.4 / 255 }, uVig: { value: 0.22 } },
  vertexShader: 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }',
  fragmentShader: `uniform sampler2D tDiffuse; uniform float uSeed, uGrain, uVig; varying vec2 vUv;
    float h12(vec2 p){ vec3 p3 = fract(vec3(p.xyx) * 0.1031); p3 += dot(p3, p3.yzx + 33.33); return fract((p3.x + p3.y) * p3.z); }
    void main(){ vec4 c = texture2D(tDiffuse, vUv); vec2 q = vUv - 0.5; q.x *= 1.3;
      c.rgb *= 1.0 - uVig * smoothstep(0.32, 0.98, length(q));
      float g = h12(gl_FragCoord.xy + vec2(uSeed * 17.0, uSeed * 31.0)) + h12(gl_FragCoord.yx * 1.37 + uSeed * 7.0) - 1.0;
      c.rgb += g * uGrain; gl_FragColor = c; }`,
};
const finish = new ShaderPass(FinishShader);
if (!NOPOST) composer.addPass(finish);

// ============================== palette ==============================
const PAL = {
  wall: '#5E8FA0', floor: '#A9855A',
  cool: ['#F3F0E8', '#9FD3EE', '#7FD9BE', '#B8AEF2', '#69B7E8', '#E8F4F2'],   // title before the turn: white, ice, mint, lilac, sky
  warm: ['#E8483A', '#F28C22', '#E0457C', '#F4B52C'],                         // «Пластилин»: tomato, tangerine, raspberry, sunflower
  card: '#27364F', ink: '#4A3022', plaque: '#F2E7D2', key: '#E07F6B',
};

// ============================== the set: felt wall + cove + felt floor (your-server colours) ==============================
const SET_R = 0.35;
function setGeometry() {
  const prof = [];                                   // (y, z, blend 0 floor .. 1 wall) along the profile, front to top
  for (let k = 0; k <= 24; k++) prof.push([0, 14 - (14 - SET_R) * k / 24, 0]);
  for (let k = 1; k <= 16; k++) { const a = k / 16 * Math.PI / 2; prof.push([SET_R - SET_R * Math.cos(a), SET_R - SET_R * Math.sin(a), k / 16]); }
  for (let k = 1; k <= 24; k++) prof.push([SET_R + (12 - SET_R) * k / 24, 0, 1]);
  const XS = 24, x0 = -24, x1 = 24, pos = [], nrm = [], col = [], idx = [];
  const cF = new THREE.Color(PAL.floor), cW = new THREE.Color(PAL.wall), c = new THREE.Color();
  prof.forEach(([y, z, b], i) => {
    const a = b * Math.PI / 2, ny = Math.cos(a), nz = Math.sin(a);
    c.copy(cF).lerp(cW, THREE.MathUtils.smoothstep(b, 0.3, 0.7)).multiplyScalar(1 - 0.22 * Math.sin(b * Math.PI));   // the corner is darker (AO)
    for (let j = 0; j <= XS; j++) { pos.push(x0 + (x1 - x0) * j / XS, y, z); nrm.push(0, ny, nz); col.push(c.r, c.g, c.b); }
  });
  for (let i = 0; i < prof.length - 1; i++) for (let j = 0; j < XS; j++) {
    const a = i * (XS + 1) + j, b = a + 1, cc = a + XS + 1, d = cc + 1;
    idx.push(a, b, cc, b, d, cc);
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); g.setAttribute('normal', new THREE.Float32BufferAttribute(nrm, 3));
  g.setAttribute('color', new THREE.Float32BufferAttribute(col, 3)); g.setIndex(idx);
  return g;
}
const feltM = feltMat('#ffffff', { fiber: 0.0042, fiberF: 42, mottle: 0.15, tintA: '#efe2cf' });
feltM.vertexColors = true;
const setMesh = new THREE.Mesh(setGeometry(), feltM);
setMesh.receiveShadow = true;
scene.add(setMesh);
scene.background = new THREE.Color(PAL.wall);

// ============================== light ==============================
const pmrem = new THREE.PMREMGenerator(renderer);
scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
scene.environmentIntensity = 0.32;
const hemi = new THREE.HemisphereLight('#dfe8f2', '#b8976a', 0.95);
scene.add(hemi);
const key = new THREE.SpotLight('#ffffff', 2.7, 0, 0.56, 0.85, 0);   // a spot: the lit pool darkens towards the frame edges
key.castShadow = true;
key.shadow.mapSize.set(2048, 2048);
key.shadow.radius = 12; key.shadow.blurSamples = 24;
key.shadow.bias = -0.0004; key.shadow.normalBias = 0.02;
key.shadow.camera.near = 4; key.shadow.camera.far = 40;
scene.add(key, key.target);
const fill = new THREE.DirectionalLight('#fff4e6', 0.55);       // soft fill from the right, no shadow
scene.add(fill, fill.target);
const KEY_COOL = new THREE.Color('#dfe8ff'), KEY_WARM = new THREE.Color('#ffe2bd');
const SKY_COOL = new THREE.Color('#d8e6f4'), SKY_WARM = new THREE.Color('#fff0dc');
function setLights(tx, ty, tz, d) {
  key.position.set(tx - 5.5, ty + 7.0, tz + 9.0); key.target.position.set(tx, ty, tz);
  fill.position.set(tx + 7, ty + 3, tz + 6); fill.target.position.set(tx, ty, tz);
  // the turn warms the light (cold, quiet before; warm after) — 3 drawings
  const w = E.ioQ(inv(D_TURN - 1, D_TURN + 2, d));
  const fl = 1 + 0.014 * (2 * rngOf('flicker', d)() - 1) * (d >= D_POST ? 0.4 : 1);     // stop-motion exposure flicker
  key.color.copy(KEY_COOL).lerp(KEY_WARM, w); key.intensity = (2.55 + 0.35 * w) * fl;
  hemi.color.copy(SKY_COOL).lerp(SKY_WARM, w); hemi.intensity = (0.9 + 0.12 * w) * fl;
}

// ============================== contact shadows (from below the floor, from behind the wall) ==============================
const depthMat = new THREE.MeshDepthMaterial();
depthMat.userData.dark = { value: 1.0 };
depthMat.onBeforeCompile = sh => {
  sh.uniforms.uDark = depthMat.userData.dark;
  sh.fragmentShader = 'uniform float uDark;\n' + sh.fragmentShader.replace('gl_FragColor = vec4( vec3( 1.0 - fragCoordZ ), opacity );',
    'gl_FragColor = vec4( vec3( 0.0 ), pow( 1.0 - fragCoordZ, 1.6 ) * uDark );');
};
depthMat.depthTest = false; depthMat.depthWrite = false;
const BlurShader = {
  uniforms: { tDiffuse: { value: null }, uDir: { value: new THREE.Vector2(1, 0) } },
  vertexShader: 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }',
  fragmentShader: `uniform sampler2D tDiffuse; uniform vec2 uDir; varying vec2 vUv;
    void main(){ vec4 s = vec4(0.0); float w[5]; w[0]=0.227027; w[1]=0.1945946; w[2]=0.1216216; w[3]=0.054054; w[4]=0.016216;
      s += texture2D(tDiffuse, vUv) * w[0];
      for (int i = 1; i < 5; i++) { s += texture2D(tDiffuse, vUv + uDir * float(i)) * w[i]; s += texture2D(tDiffuse, vUv - uDir * float(i)) * w[i]; }
      gl_FragColor = s; }`,
  depthTest: false, depthWrite: false,
};
const blurMat = new THREE.ShaderMaterial(BlurShader);
const blurQuad = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), blurMat);
const blurScene = new THREE.Scene(); blurScene.add(blurQuad);
const blurCam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
function makeContact(o) {
  const RES = o.res || 1024;
  const rtA = new THREE.WebGLRenderTarget(RES, RES), rtB = new THREE.WebGLRenderTarget(RES, RES);
  rtA.texture.generateMipmaps = rtB.texture.generateMipmaps = false;
  const cam = new THREE.OrthographicCamera(-o.w / 2, o.w / 2, o.h / 2, -o.h / 2, 0, o.depth);
  const g = new THREE.PlaneGeometry(o.w, o.h);
  const uv = g.attributes.uv;
  for (let i = 0; i < uv.count; i++) { if (o.flipU) uv.setX(i, 1 - uv.getX(i)); if (o.flipV) uv.setY(i, 1 - uv.getY(i)); }
  const plane = new THREE.Mesh(g, new THREE.MeshBasicMaterial({ map: rtA.texture, transparent: true, depthWrite: false, opacity: o.opacity, polygonOffset: true, polygonOffsetFactor: -2 }));
  plane.renderOrder = 1;
  o.place(cam, plane);
  scene.add(plane);
  return {
    plane, render() {
      const bg = scene.background, ca = renderer.getClearAlpha(), cc = renderer.getClearColor(new THREE.Color());
      scene.background = null; scene.overrideMaterial = depthMat;
      const hidden = [setMesh, ...CONTACTS.map(c => c.plane), ...o.hide()].map(m => { const v = m.visible; m.visible = false; return [m, v]; });
      renderer.setClearColor(0x000000, 0);
      renderer.setRenderTarget(rtA); renderer.clear(); renderer.render(scene, cam);
      scene.overrideMaterial = null;
      for (const amt of o.blur) {
        blurMat.uniforms.tDiffuse.value = rtA.texture; blurMat.uniforms.uDir.value.set(amt / RES, 0);
        renderer.setRenderTarget(rtB); renderer.render(blurScene, blurCam);
        blurMat.uniforms.tDiffuse.value = rtB.texture; blurMat.uniforms.uDir.value.set(0, amt / RES);
        renderer.setRenderTarget(rtA); renderer.render(blurScene, blurCam);
      }
      renderer.setRenderTarget(null);
      hidden.forEach(([m, v]) => (m.visible = v));
      scene.background = bg; renderer.setClearColor(cc, ca);
    },
  };
}
const CONTACTS = [];
const HERO_LAYER = [];                            // objects too tall/far for the wall pass are hidden there
if (!NOCONTACT) {
  // floor: camera at y = 0 looking UP (image right = +x, image up = +z), the plane lies on the floor (uv v flipped)
  CONTACTS.push(makeContact({ w: 14, h: 6, depth: 0.9, opacity: 0.62, blur: [3.0, 1.6], flipV: true, res: 1024,
    place: (cam, pl) => { cam.position.set(0.2, 0, 3.6); cam.rotation.set(Math.PI / 2, 0, 0); pl.geometry.rotateX(-Math.PI / 2); pl.position.set(0.2, 0.004, 3.6); },
    hide: () => [] }));
  // wall: camera at z = 0 looking at +z (image right = -x), the plane hugs the wall (uv u flipped)
  CONTACTS.push(makeContact({ w: 14, h: 6.4, depth: 0.42, opacity: 0.5, blur: [2.2, 1.1], flipU: true, res: 1024,
    place: (cam, pl) => { cam.position.set(0.0, 3.6, 0.0); cam.rotation.set(0, Math.PI, 0); pl.position.set(0.0, 3.6, 0.003); },
    hide: () => HERO_LAYER }));
}

// ============================== helpers ==============================
const WORLD = new THREE.Group(); scene.add(WORLD);
const shadowy = m => { m.castShadow = true; m.receiveShadow = true; return m; };
const ballGeo = ballGeometry(1, 'tipball', 24);
const MATS = {};
const mat = (hex, o = {}) => { const k = hex + JSON.stringify(o); return MATS[k] || (MATS[k] = clayMat(hex, o)); };
// replacement jitter: tiny per-drawing nudge of a part, as if the animator re-posed it (amp in world units / radians)
function jitter(obj, id, d, amp, rot = amp * 0.9) {
  const r = rngOf('jit', id, d);
  obj.position.x = obj.userData.bx + (2 * r() - 1) * amp;
  obj.position.y = obj.userData.by + (2 * r() - 1) * amp;
  obj.rotation.z = (obj.userData.brz || 0) + (2 * r() - 1) * rot;
}
const base = (obj, x, y, z, rz = 0) => { obj.position.set(x, y, z); Object.assign(obj.userData, { bx: x, by: y, bz: z, brz: rz }); obj.rotation.z = rz; return obj; };

// a word of snakes on a plane facing +z: returns {group, letters: [{group, strokes: [{mesh, tip, len}], cx, cy}]}
function snakeWord(str, o) {
  const s = o.cap / 100;
  const lay = CLAYFONT.layout(str, { track: o.track == null ? 10 : o.track, mono: o.mono, align: o.align || 'center', step: o.step || 2.5, round: o.round == null ? 9 : o.round });
  const group = new THREE.Group(); group.position.set(o.x, o.y, o.z);
  const letters = [];
  lay.glyphs.forEach((g, gi) => {
    if (!g.strokes.length) return;
    const color = typeof o.color === 'function' ? o.color(gi, g.ch) : o.color;
    const m = mat(color, o.mat || {});
    const lg = new THREE.Group();
    const cx = (g.x0 + g.w / 2) * s, cy = 36 * s;                     // pivot: centre of the x-height box
    base(lg, cx, cy, 0);
    const strokes = g.strokes.map((st, si) => {
      const id = `${o.id}|${gi}|${si}`;
      let mesh;
      if (st.dot) {
        mesh = shadowy(new THREE.Mesh(ballGeometry(o.r * 1.35, id, 24), m));
        mesh.position.set(st.dot[0] * s - cx, -st.dot[1] * s - cy, o.r * 0.55);
        mesh.scale.set(1, 1, 0.85);
        lg.add(mesh);
        return { mesh, dot: true, len: 0 };
      }
      const path = glyphPath(st.pts, -cx, -cy, s, o.r * 0.55);
      const geo = snakeGeometry(path, { r: o.r, radial: o.radial || 14, flat: o.flat == null ? 0.82 : o.flat, up: new THREE.Vector3(0, 0, 1), id, rVar: 0.08, wobble: 0.07 });
      mesh = shadowy(new THREE.Mesh(geo, m));
      const tip = shadowy(new THREE.Mesh(ballGeo, m)); tip.visible = false;
      lg.add(mesh, tip);
      return { mesh, tip, len: geo.userData.S[geo.userData.N - 1] };
    });
    group.add(lg);
    letters.push({ group: lg, strokes, ch: g.ch, gi });
  });
  return { group, letters, width: lay.width * s };
}
// grow a letter's strokes one after another from drawing d0; returns the drawing when it is complete
function strokePlan(letter, d0, speed = 0.62, minD = 2, maxD = 5) {
  let d = d0;
  letter.plan = letter.strokes.map(st => { const n = st.dot ? 1 : clamp(Math.round(st.len / speed), minD, maxD); const p = [d, n]; d += n; return p; });
  letter.dEnd = d - 1;
  return d - 1;
}
// show a letter at drawing d: strokes grow (linear per drawing, like adding clay frame by frame), fat tip ball while growing
function showLetter(letter, d, o = {}) {
  let any = false;
  letter.strokes.forEach((st, i) => {
    const [s0, n] = letter.plan[i];
    let f = (d - s0 + 1) / n;
    if (o.retract != null) f = Math.min(f, 1 - (d - o.retract + 1) / 3);        // rolls back in over 3 drawings
    if (st.dot) { st.mesh.visible = f > 0; const k = d - s0; st.mesh.scale.setScalar(k === 0 ? 1.3 : 1); st.mesh.scale.z *= 0.85; any = any || f > 0; return; }
    const tip = revealSnake(st.mesh, clamp(f, 0, 1));
    any = any || f > 0;
    if (tip) {
      st.tip.visible = true; st.tip.position.copy(tip.pos);
      const fat = d === s0 ? 1.45 : 1.18;                                       // the first drawing: a plop of fresh clay
      st.tip.scale.set(tip.r * fat, tip.r * fat, tip.r * fat * 0.85);
    } else st.tip.visible = false;
  });
  letter.group.visible = any;
  return any;
}

// ============================== the title «Мультик кодом» (cool) ==============================
const TL_X = -3.8;                                // left edge of the poster column: «Пластилин», plaque, card
// two staggered lines fill the 16:9 opening frame: «Мультик» above, «кодом» below and to the right
const TITLE_L1 = snakeWord('Мультик', { id: 'tA', cap: 1.0, r: 0.08, x: -0.45, y: 4.78, z: 0, track: 12, color: i => PAL.cool[i % PAL.cool.length],
  mat: { fp: 0.010, fpScale: 3.4, boil: 0.05 } });
const TITLE_L2 = snakeWord('кодом', { id: 'tA2', cap: 1.0, r: 0.08, x: 1.05, y: 3.42, z: 0, track: 12, color: i => PAL.cool[(i + 7) % PAL.cool.length],
  mat: { fp: 0.010, fpScale: 3.4, boil: 0.05 } });
const TITLE = { letters: [...TITLE_L1.letters, ...TITLE_L2.letters] };
WORLD.add(TITLE_L1.group, TITLE_L2.group);
TITLE.letters.forEach((L, i) => strokePlan(L, TITLE_D0 + i * TITLE_STEP));
// «Пластилин» (warm) in the same place, bigger
const TITLE2 = snakeWord('Пластилин', { id: 'tB', cap: 0.92, r: 0.078, x: TL_X, y: 3.08, z: 0, track: 8, align: 'left', color: i => PAL.warm[i % PAL.warm.length],
  mat: { fp: 0.011, fpScale: 3.2, boil: 0.05 } });
WORLD.add(TITLE2.group);
TITLE2.letters.forEach((L, i) => strokePlan(L, NEWTITLE_D0 + Math.floor(i * NEWTITLE_STEP), 1.1, 1, 3));
TITLE2.letters.forEach(L => { if (L.dEnd > D_POST - 2) throw new Error('poster title finishes late: drawing ' + L.dEnd + ' ' + L.ch); });

// ============================== the code card ==============================
const CODE_CAP = 0.34, CODE_MONO = 64, CODE_W = 11 * CODE_MONO * CODE_CAP / 100;
const CARD = { w: CODE_W + 0.98, y: 0.84, h: 1.0, t: 0.16 }; CARD.x = TL_X + 0.05 + CARD.w / 2;
const cardG = new THREE.Group(); base(cardG, CARD.x, CARD.y, 0); WORLD.add(cardG);
const cardMesh = shadowy(new THREE.Mesh(addSeed(new RoundedBoxGeometry(CARD.w, CARD.h, CARD.t, 6, 0.075), 'card'), mat(PAL.card, { fp: 0.009, fpScale: 2.6, lump: 0.012, cavity: 0.3, speck: 0.2 })));
cardMesh.position.z = CARD.t / 2;
cardG.add(cardMesh);
['#C99595', '#CDBB86', '#93BA98'].forEach((c, i) => {           // muted «window» dots
  const b = shadowy(new THREE.Mesh(ballGeometry(0.048, 'dot' + i, 20), mat(c, { fp: 0.004, fpScale: 9 })));
  b.position.set(-CARD.w / 2 + 0.2 + i * 0.15, CARD.h / 2 - 0.16, CARD.t + 0.02); b.scale.z = 0.7; cardG.add(b);
});
const CODE_STR = 'hero.wave()';
const CODE_COL = ['#EAF4F8', '#EAF4F8', '#EAF4F8', '#EAF4F8', '#9FB3C8', '#7FE0C4', '#7FE0C4', '#7FE0C4', '#7FE0C4', '#B9A8F0', '#B9A8F0'];
const CODE = snakeWord(CODE_STR, { id: 'code', cap: CODE_CAP, r: 0.023, x: -CARD.w / 2 + 0.2 + CODE_W / 2, y: -0.3, z: CARD.t, mono: CODE_MONO, color: i => CODE_COL[i], radial: 10, round: 6, step: 2.2,
  mat: { fp: 0.004, fpScale: 8, shape: 0.004, lump: 0.004, boil: 0.04 } });
cardG.add(CODE.group);
const cursor = shadowy(new THREE.Mesh(addSeed(new RoundedBoxGeometry(0.11, 0.30, 0.06, 3, 0.025), 'cursor'), mat('#7FE0C4', { fp: 0.003, fpScale: 10 })));
cardG.add(cursor);
const enterG = new THREE.Group(); enterG.position.set(CARD.w / 2 - 0.36, -0.12, CARD.t); cardG.add(enterG);
const enterKey = shadowy(new THREE.Mesh(addSeed(new THREE.CylinderGeometry(0.2, 0.22, 0.12, 40, 1), 'enter'), mat(PAL.key, { fp: 0.006, fpScale: 6, lump: 0.008 })));
enterKey.rotation.x = Math.PI / 2; enterKey.position.z = 0.06; enterG.add(enterKey);
const ENTER_SYM = snakeWord('↵', { id: 'ent', cap: 0.2, r: 0.018, x: 0.01, y: -0.03, z: 0.12, color: '#FBF3EA', radial: 8, round: 4, mat: { fp: 0.002, fpScale: 12, shape: 0.002 } });
enterG.add(ENTER_SYM.group);
ENTER_SYM.letters.forEach(L => strokePlan(L, -99));

// ============================== the plaque «code-cartoon · ExampleProduct» ==============================
const SUB_CAP = 0.28;
const SUB_W = CLAYFONT.layout('code-cartoon · ExampleProduct', { track: 9 }).width * SUB_CAP / 100;
const PLQ = { w: SUB_W + 0.5, h: 0.58, t: 0.1, y: 2.36 }; PLQ.x = TL_X - 0.05 + PLQ.w / 2;
const plaqueG = new THREE.Group(); base(plaqueG, PLQ.x, PLQ.y, 0); WORLD.add(plaqueG);
const plaque = shadowy(new THREE.Mesh(addSeed(new RoundedBoxGeometry(PLQ.w, PLQ.h, PLQ.t, 5, 0.05), 'plaque'), mat(PAL.plaque, { fp: 0.008, fpScale: 3.0, lump: 0.01, cavity: 0.25 })));
plaque.position.z = PLQ.t / 2; plaqueG.add(plaque);
const SUB = snakeWord('code-cartoon · ExampleProduct', { id: 'sub', cap: SUB_CAP, r: 0.02, x: 0, y: -0.1, z: PLQ.t, track: 9, color: PAL.ink, radial: 9, round: 5, step: 2.2,
  mat: { fp: 0.003, fpScale: 9, shape: 0.003, lump: 0.003, boil: 0.03 } });
plaqueG.add(SUB.group);
SUB.letters.forEach((L, i) => { const k = i / SUB.letters.length; L.plan = L.strokes.map(() => [PLAQUE_D + 2 + Math.floor(k * 3), 1]); L.dEnd = PLAQUE_D + 4; });

// ============================== props on the floor: modelling stick, coiled snake, balls (cool, quiet) ==============================
const PROPS = new THREE.Group(); WORLD.add(PROPS);
{
  const stick = new THREE.Group(); base(stick, -2.55, 0.036, 1.62); stick.rotation.y = 0.32; PROPS.add(stick);
  const shaft = shadowy(new THREE.Mesh(addSeed(new THREE.CapsuleGeometry(0.034, 0.95, 6, 14), 'stick'), mat('#C9A27A', { fp: 0.003, fpScale: 8, tool: 0.006, toolF: 4, toolDensity: 0.5, rough: 0.6, speck: 0.1 })));
  shaft.rotation.z = Math.PI / 2; stick.add(shaft);
  const blade = shadowy(new THREE.Mesh(ballGeometry(0.075, 'blade', 20), mat('#C9A27A', { fp: 0.003, fpScale: 8, rough: 0.55, speck: 0.1 })));
  blade.position.set(0.56, 0, 0); blade.scale.set(1.7, 0.42, 1.0); stick.add(blade);
  const coil = []; for (let i = 0; i <= 120; i++) { const u = i / 120, a = u * Math.PI * 2 * 2.3, r = 0.06 + 0.24 * u; coil.push(new THREE.Vector3(r * Math.cos(a), 0, r * Math.sin(a))); }
  const coilM = shadowy(new THREE.Mesh(snakeGeometry(coil, { r: 0.046, radial: 10, up: new THREE.Vector3(0, 1, 0), id: 'coil', rVar: 0.1, wobble: 0.08 }), mat('#B8AEF2', { fp: 0.008, fpScale: 5 })));
  base(coilM, -1.5, 0.044, 1.88); coilM.scale.y = 0.9; PROPS.add(coilM);
  [[-3.22, 0.108, 1.98, 0.115, '#9FD3EE'], [-2.92, 0.08, 2.3, 0.085, '#7FD9BE']].forEach(([x, y, z, r, c], i) => {
    const b = shadowy(new THREE.Mesh(ballGeometry(r, 'pball' + i, 28), mat(c, { fp: 0.01, fpScale: 6 }))); base(b, x, y * 0.92, z); b.scale.y = 0.9; PROPS.add(b);
  });
}
function propsAt(d) { PROPS.children.forEach((o, i) => jitter(o, 'prop' + i, d, d >= D_POST ? 0.0015 : 0.003, 0.004)); }

// ============================== the hero (clay_hero.js) ==============================
const HERO = buildHero({ mat, shadowy, ballGeometry, snakeGeometry, revealSnake, addSeed, D_TURN, D_POST, rngOf });
WORLD.add(HERO.group);
HERO_LAYER.push(HERO.group);

// ============================== camera (stop-motion: stepped on twos, eased in drawings) ==============================
const SHOT = {
  open0: { t: [0.25, 4.17, 0], d: 9.3, el: 4.0, az: -2.5 },
  open1: { t: [0.25, 4.15, 0], d: 8.7, el: 4.0, az: -1.0 },
  code0: { t: [-1.85, 0.9, 0.5], d: 5.4, el: 6.5, az: 0 },
  code: { t: [0.0, 0.86, 0.7], d: 7.9, el: 7.5, az: 0 },
  hero: { t: [1.75, 1.2, 1.5], d: 6.2, el: 8.0, az: 4.0 },
  poster: { t: [0.1, 2.02, 0.8], d: 11.0, el: 6.0, az: 0 },
};
function mixShot(a, b, k) {
  return { t: a.t.map((v, i) => lerp(v, b.t[i], k)), d: Math.exp(lerp(Math.log(a.d), Math.log(b.d), k)), el: lerp(a.el, b.el, k), az: lerp(a.az, b.az, k) };
}
function shotAt(d) {
  if (d <= CAM_TO_CODE[0]) return mixShot(SHOT.open0, SHOT.open1, E.outQ(inv(0, CAM_TO_CODE[0], d)));
  if (d <= CAM_TO_CODE[1]) return mixShot(SHOT.open1, SHOT.code0, E.ioQ(inv(CAM_TO_CODE[0], CAM_TO_CODE[1], d)));
  if (d <= TYPE_D0 + 10 * TYPE_STEP) return mixShot(SHOT.code0, SHOT.code, E.ioQ(inv(CAM_TO_CODE[1], TYPE_D0 + 10 * TYPE_STEP, d)));   // drifts with the typing
  if (d <= CAM_TO_HERO[0]) return SHOT.code;
  if (d <= CAM_TO_HERO[1]) return mixShot(SHOT.code, SHOT.hero, E.ioQ(inv(CAM_TO_HERO[0], CAM_TO_HERO[1], d)));
  if (d <= CAM_TO_POSTER[0]) return SHOT.hero;
  if (d <= CAM_TO_POSTER[1]) return mixShot(SHOT.hero, SHOT.poster, E.ioC(inv(CAM_TO_POSTER[0], CAM_TO_POSTER[1], d)));
  return SHOT.poster;
}
const SHAKE = { [D_TURN]: [0.06, -0.045], [D_TURN + 1]: [-0.035, 0.03], [D_TURN + 2]: [0.015, -0.01] };
const _t = new THREE.Vector3();
function camAt(d) {
  const s = shotAt(d), el = s.el * Math.PI / 180, az = s.az * Math.PI / 180;
  _t.set(...s.t);
  const sh = SHAKE[d] || [0, 0];
  camera.position.set(_t.x + s.d * Math.sin(az) * Math.cos(el) + sh[0], _t.y + s.d * Math.sin(el) + sh[1], _t.z + s.d * Math.cos(az) * Math.cos(el));
  camera.lookAt(_t.x + sh[0] * 0.6, _t.y + sh[1] * 0.6, _t.z);
  setLights(_t.x, _t.y, 0.4, d);
}

// ============================== per-drawing scene state ==============================
function titleAt(d) {
  TITLE.letters.forEach((L, i) => {
    const vis = showLetter(L, d, { retract: d >= RETITLE ? RETITLE + Math.floor(i * 0.25) : null });
    if (!vis) return;
    const growing = d <= L.dEnd + 1;
    jitter(L.group, 'tA' + i, d, growing ? 0.012 : 0.004);
    const pressed = d === L.dEnd + 1;                                        // pressed by a thumb when finished
    L.group.scale.set(pressed ? 1.04 : 1, pressed ? 0.95 : 1, pressed ? 0.8 : 1);
    if (d >= D_TURN && d <= D_TURN + 1) L.group.position.y += (d === D_TURN ? 0.05 : -0.02) * (1 + (i % 3) * 0.3);   // the splat shakes the wall
  });
  TITLE2.letters.forEach((L, i) => {
    const vis = showLetter(L, d);
    if (!vis) return;
    const growing = d <= L.dEnd + 1;
    jitter(L.group, 'tB' + i, d, d >= D_POST ? 0.0025 : growing ? 0.014 : 0.005);
    const pressed = d === L.dEnd + 1;
    L.group.scale.set(pressed ? 1.04 : 1, pressed ? 0.95 : 1, pressed ? 0.8 : 1);
  });
}
function cardAt(d) {
  cardG.visible = d >= CARD_D;
  if (!cardG.visible) return;
  jitter(cardG, 'card', d, d >= D_POST ? 0.002 : 0.004, 0.002);
  const k = d - CARD_D;                                                      // slapped on: flattened, then springs back
  cardG.scale.set(k === 0 ? 1.07 : k === 1 ? 0.97 : 1, k === 0 ? 1.1 : k === 1 ? 0.96 : 1, k === 0 ? 0.45 : k === 1 ? 1.2 : 1);
  if (d === D_TURN) cardG.position.y += 0.06;                                 // the splat makes the card jump
  if (d === D_TURN + 1) cardG.position.y -= 0.02;
  const typed = clamp(Math.floor((d - TYPE_D0) / TYPE_STEP) + 1, 0, CODE_STR.length);
  CODE.letters.forEach((L, k) => {
    const dk = TYPE_D0 + k * TYPE_STEP;
    L.group.visible = d >= dk;
    if (!L.group.visible) return;
    L.strokes.forEach(st => { if (st.dot) st.mesh.visible = true; else { revealSnake(st.mesh, 1); st.tip.visible = false; } });
    const pop = d === dk ? 1.3 : 1;                                            // pressed in: fat for one drawing
    L.group.scale.set(pop, pop, d === dk ? 1.4 : 1);
    jitter(L.group, 'c' + k, d, d < D_POST ? 0.006 : 0.0015);
  });
  // cursor: after the last typed char, blinks (on 3 drawings, off 3) until the turn, then gone (the command ran)
  const last = CODE.letters[Math.max(0, typed - 1)];
  const cxEnd = typed ? last.group.userData.bx + 0.2 : CODE.letters[0].group.userData.bx - 0.14;
  cursor.position.set(CODE.group.position.x + cxEnd + 0.03, CODE.group.position.y + 0.15, CARD.t + 0.03);
  cursor.visible = d >= CARD_D + 2 && d < D_ENTER && Math.floor((d - D_CODE) / 3) % 2 === 0;
  // the Enter key: squashes into the card on D_ENTER, springs back
  const pk = d === D_ENTER ? 0.35 : d === D_ENTER + 1 ? 0.75 : d === D_ENTER + 2 ? 1.12 : 1;
  enterG.scale.set(d === D_ENTER ? 1.12 : 1, d === D_ENTER ? 1.12 : 1, pk);
  showLetter(ENTER_SYM.letters[0], 0);
}
function plaqueAt(d) {
  const k = d - PLAQUE_D;
  plaqueG.visible = k >= 0;
  if (!plaqueG.visible) return;
  const pop = k === 0 ? 0.0 : 1;
  plaqueG.scale.set(k === 0 ? 1.06 : k === 1 ? 0.98 : 1, k === 0 ? 1.12 : k === 1 ? 0.97 : 1, k === 0 ? 0.6 : 1);
  plaque.visible = true; void pop;
  jitter(plaqueG, 'plq', d, d >= D_POST ? 0.002 : 0.006, 0.003);
  SUB.letters.forEach((L, i) => {
    const vis = showLetter(L, d);
    if (vis) { const fresh = d === L.plan[0][0]; L.group.scale.set(fresh ? 1.25 : 1, fresh ? 1.25 : 1, fresh ? 1.3 : 1); }
  });
}

// ============================== sound cue sheet (same constants as the picture; 1/12 grid: on twos) ==============================
const CUES = []; window.CUES = CUES;
const cue = (t, k, g = 1, extra) => { if (t >= 0 && t < DUR) CUES.push(Object.assign({ t: +(Math.ceil(t * 12 - 1e-6) / 12).toFixed(3), k, g }, extra || {})); };
const cueD = (d, k, g = 1, extra) => cue(d / 12, k, g, extra);
{
  const PENT = [523, 587, 659, 784, 880, 1047, 1175, 1319];
  TITLE.letters.forEach((L, i) => {
    L.plan.forEach(([s0, n], si) => { cueD(s0, 'plop', si ? 0.5 : 0.75, { p: PENT[(i + si) % PENT.length] }); cueD(s0, 'roll', 0.45, { d: n / 12 }); });
    cueD(L.dEnd + 1, 'press', 0.55);
  });
  cueD(CAM_TO_CODE[0], 'swish', 0.4);
  cueD(CARD_D, 'slap', 0.7);
  CODE.letters.forEach((L, k) => cueD(TYPE_D0 + k * TYPE_STEP, 'tap', 0.7, { p: 1 + 0.04 * (k % 3) }));
  cueD(D_ENTER, 'thock', 0.9);
  cueD(D_FALL, 'fall', 0.55);
  cueD(D_TURN, 'splat', 1.0); cueD(D_TURN, 'click', 0.0);        // 'click' = the bar-line anchor of the music (silent)
  HERO.cues(cueD);
  TITLE2.letters.forEach((L, i) => { L.plan.forEach(([s0, n], si) => { if (!si) cueD(s0, 'plop', 0.6, { p: PENT[(i + 3) % PENT.length] * 1.0 }); cueD(s0, 'roll', 0.35, { d: n / 12 }); }); cueD(L.dEnd + 1, 'press', 0.45); });
  cueD(PLAQUE_D, 'slap', 1.15);
  cueD(PLAQUE_D + 2, 'press', 0.4); cueD(PLAQUE_D + 4, 'press', 0.35);
  cueD(D_POST, 'chord', 1.0);
  CUES.sort((a, b) => a.t - b.t);
}

// ============================== render entry point ==============================
let lastD = null;
window.frameKey = t => String(dOf(t));
window.renderAt = function (t) {
  const d = dOf(Math.min(t, DUR - 1e-6));
  // per-drawing re-sculpt of every clay surface (replacement boil), quieter on the poster
  const rb = rngOf('boil', d);
  SHARED.boil.set(rb() * 9, rb() * 9, rb() * 9).multiplyScalar(lerp(1, 0.35, inv(D_POST - 6, D_POST, d)));   // settles into the poster
  camAt(d);
  titleAt(d); cardAt(d); plaqueAt(d); propsAt(d);
  HERO.update(d);
  finish.uniforms.uSeed.value = d % 97;
  scene.updateMatrixWorld(true);
  for (const c of CONTACTS) c.render();
  composer.render();
  lastD = d;
};
window.renderAt(window.__hfThreeTime || 0);
window.__ready = true;
