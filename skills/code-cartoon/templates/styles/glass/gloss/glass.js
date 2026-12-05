// glass.js — «Стекло и хром» (glass & chrome, premium glass-intro look): the 10 s style test of code-cartoon.
// One continuous camera, no cuts: chrome title in front of a floating glass panel -> the letters part, the camera pushes into the
// panel -> `hero.wave()` types itself on the glass -> 4.4 s crystal click: the code pours down as glowing drops, a gob of hot
// glass inflates and cools into the glass egg-Socrates (chrome glasses, gold laurel, fluted frosted toga, chrome arms, spatula)
// -> he waves -> the camera pulls back to the poster: «Стекло» in glass letters, «и хром» in chrome, subtitle in the panel.
// Rules kept from the skill: renderAt(t) is a pure function of t (no state between frames except content-keyed canvas caches),
// no Math.random, sounds come from the same constants (CUES). Differences from the gloss template, on purpose:
//  - FULL 24 fps (t, not K.twos(t)): this is not a drawing, glass and chrome must glide; cues snap to the 1/24 grid;
//  - EffectComposer (HalfFloat, MSAA 4) + UnrealBloomPass threshold 1.0 -> only HDR highlights glow, text (<= 1.0) never does;
//    OutputPass applies NeutralToneMapping to everything (toneMapped:false on materials is ignored in this pipeline);
//  - a procedural, CONTRASTY studio environment (dark room + bright softbox strips -> PMREM) instead of RoomEnvironment;
//  - a black mirror floor (Reflector with a custom shader: blur, fresnel, radial fade, glow of the hot glass).
// three.js r181 limits that shape the staging: glass sees only the background and OPAQUE objects through it — glass behind
// glass and transparent objects behind glass are invisible (so the hero never overlaps the panel, the badge/scroll are opaque).
import * as THREE from 'three';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';
import { TTFLoader } from 'three/addons/loaders/TTFLoader.js';
import { Font } from 'three/addons/loaders/FontLoader.js';
import { Reflector } from 'three/addons/objects/Reflector.js';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';

// ---------------- fonts first (canvas text) + the TTF for extruded 3D letters ----------------
const FACES = ['Code', 'CodeB', 'Sans', 'SansM'];
await document.fonts.ready;
await Promise.all(FACES.map(f => document.fonts.load(`40px '${f}'`, 'АБВабв{}#>')
  .then(l => { if (!l.length) console.error(`font not loaded: ${f} (check ../fonts/)`); })
  .catch(() => console.error(`font not loaded: ${f} (check ../fonts/)`))));
const ttfResp = await fetch('../fonts/Manrope-ExtraBold.ttf');
if (!ttfResp.ok) console.error('font not loaded: ../fonts/Manrope-ExtraBold.ttf (3D letters)');
const FONT3D = new Font(new TTFLoader().parse(await ttfResp.arrayBuffer()));

const { clamp, lerp, inv, E } = K;
const tw = (t, a, d, ease = E.ioQ) => ease(inv(a, a + d, t));
const sstep = (a, b, x) => { const k = inv(a, b, x); return k * k * (3 - 2 * k); };
const SC = n => { const s = TIMING.scenes.find(x => x.name === n); if (!s) throw new Error('scene not in timing: ' + n); return s; };
const T_CODE = SC('s2_code').start, T_TURN = SC('s3_hero').start, T_POST = SC('s4_poster').start, DUR = TIMING.duration;
const lin = (r, g, b) => new THREE.Color().setRGB(r, g, b);          // linear rgb (the working colour space)

// ======================= beat constants (all from TIMING) =======================
const FLIP0 = -0.55, FLIP_STEP = 0.085, FLIP_D = 0.95;                // title letters turn to face us (some are mid-turn at t=0)
const PART0 = T_CODE - 0.36, PART1 = T_CODE + 0.22;                   // the title parts like doors, the camera flies through
const TYPE0 = T_CODE + 0.18, TYPE_STEP = 0.105;                       // `hero.wave()` typed char by char
const CODE = 'hero.wave()';
const TYPE_END = TYPE0 + CODE.length * TYPE_STEP;
const CLICK = T_TURN;                                                 // THE TURN: crystal click
const POUR0 = CLICK + 0.03, POUR_STEP = 0.018, POUR_D = 0.30;         // glowing drops leave the panel one by one
const GOB0 = POUR0 + POUR_D - 0.03, GOB1 = GOB0 + 0.34;               // hot gob appears with the first drop, inflates
const HOT0 = GOB1 - 0.04, HOT1 = HOT0 + 0.55;                         // cooling: white-yellow -> orange -> red -> clear
const TRANS0 = HOT0 + 0.06, TRANS1 = TRANS0 + 0.60;                   // transmission 0 -> 1
const FROST0 = TRANS0 + 0.26, FROST1 = FROST0 + 0.44;                 // the toga frosts over
const EYES0 = GOB1 + 0.06, GLASS0 = EYES0 + 0.06, GLASS1 = GLASS0 + 0.24;
const LEGS0 = GLASS0 + 0.12, ARMS0 = LEGS0 + 0.04, TRIM0 = ARMS0 + 0.08, LAUREL0 = GLASS1, LAUREL_STEP = 0.021;
const RAISE0 = LAUREL0 + 0.21, RAISE1 = RAISE0 + 0.23, WAVE1 = RAISE1 + 1.0, SETTLE1 = T_POST;   // the wave ends AT the poster
const POST0 = T_POST - 0.95, POST_STEP = 0.035, POST_D = 0.6;           // poster letters fly in, all settled before T_POST
const SUB0 = T_POST - 0.45, SUB1 = T_POST - 0.05;                     // subtitle wipes in inside the panel

// ======================= renderer, composer (bloom), camera =======================
const cv = document.getElementById('cv');
const renderer = new THREE.WebGLRenderer({ canvas: cv, antialias: false, preserveDrawingBuffer: true, powerPreference: 'high-performance' });
renderer.setPixelRatio(1); renderer.setSize(CW, CH, false);
renderer.toneMapping = THREE.NeutralToneMapping; renderer.toneMappingExposure = 1.0;
renderer.outputColorSpace = THREE.SRGBColorSpace;
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(30, CW / CH, 0.1, 400);
// MSAA lives in the composer's target: the canvas itself only receives the final full-screen quad
const composer = new EffectComposer(renderer, new THREE.WebGLRenderTarget(CW, CH, { type: THREE.HalfFloatType, samples: 4 }));
composer.addPass(new RenderPass(scene, camera));
const bloom = new UnrealBloomPass(new THREE.Vector2(CW, CH), 0.3, 0.5, 1.0);   // threshold 1.0: text (<= 1.0) never blooms
composer.addPass(bloom);
composer.addPass(new OutputPass());                                               // NeutralToneMapping + sRGB for the whole frame

// ======================= the studio environment (reflections only, never seen directly) =======================
// A dark room with a few bright softbox strips. Chrome is a mirror: it shows the ENVIRONMENT, so the environment must have
// contrast — RoomEnvironment is evenly lit and turns chrome into grey plastic. Radiance > 1 is fine: PMREM stores HDR.
// Product-photography logic: the camera side is a big soft WHITE wall with a few black flags (vertical dark bands) — flat
// chrome faces then read as bright silver with dark contour bands that slide as the letters turn or the env rotates.
// A dark environment (first try) turns chrome letters BLACK on a dark backdrop. The wall stays <= 0.95: faces never pass
// the bloom threshold (text must not glow); only the hot strips and the sun (radiance 5–45) make glints that bloom.
function studioEnv() {
  const s = new THREE.Scene();
  s.add(new THREE.Mesh(new THREE.SphereGeometry(40, 48, 24), new THREE.ShaderMaterial({
    side: THREE.BackSide,
    vertexShader: 'varying vec3 vP; void main(){ vP = position; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }',
    fragmentShader: `varying vec3 vP; void main(){ float y = normalize(vP).y;
      vec3 c = mix(vec3(0.012, 0.013, 0.017), vec3(0.03, 0.032, 0.04), smoothstep(-0.05, 0.85, y));
      c = mix(vec3(0.004), c, smoothstep(-0.35, -0.02, y)); gl_FragColor = vec4(c, 1.0); }`,
  })));
  // the light wall behind the camera:
  // bright band where flat faces look (elevation -3..+15 deg: v 0.1..0.42), six flags of different widths ~19 deg apart
  const wall = new THREE.Mesh(new THREE.PlaneGeometry(38, 13), new THREE.ShaderMaterial({
    side: THREE.DoubleSide,
    vertexShader: 'varying vec2 vU; void main(){ vU = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }',
    fragmentShader: `varying vec2 vU; void main(){
      float I = 0.16 + 0.78 * exp(-pow((vU.y - 0.24) / 0.17, 2.0)) + 0.22 * smoothstep(0.55, 1.0, vU.y);
      for (int i = 0; i < 6; i++) {
        float c = i == 0 ? 0.22 : i == 1 ? 0.36 : i == 2 ? 0.47 : i == 3 ? 0.60 : i == 4 ? 0.73 : 0.85;
        float w = i == 0 ? 0.016 : i == 1 ? 0.03 : i == 2 ? 0.012 : i == 3 ? 0.026 : i == 4 ? 0.014 : 0.022;
        I *= mix(0.04, 1.0, smoothstep(w * 0.4, w, abs(vU.x - c)));
      }
      gl_FragColor = vec4(vec3(1.0, 0.985, 0.97) * I, 1.0); }`,
  }));
  wall.position.set(0, 4.5, 13); wall.lookAt(0, 4.5, 0); s.add(wall);
  const strip = (w, h, I, hex, x, y, z, look = [0, y * 0.35, 0]) => {
    const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ color: new THREE.Color(hex).multiplyScalar(I), side: THREE.DoubleSide }));
    m.position.set(x, y, z); m.lookAt(...look); s.add(m);
  };
  strip(0.7, 12, 6.0, '#ffffff', -4.2, 4.5, 12.8);           // hot vertical strip on the wall: the glint that sweeps
  strip(1.4, 13, 5.0, '#dce8ff', -14, 3.5, 3);              // tall strip left, cool: rims on curved glass
  strip(1.4, 13, 4.0, '#ffe6cc', 14, 3.5, -1);              // tall strip right, warm
  strip(14, 10, 0.9, '#ffffff', 0, 11, 1, [0, 0, 0]);       // overhead softbox: tops of letters and of the egg
  strip(0.9, 10, 3.0, '#eef4ff', -6, 3.5, -15);             // back strips: fresnel rims on edges facing away
  strip(0.9, 10, 3.0, '#eef4ff', 7, 3.5, -14);
  const sun = new THREE.Mesh(new THREE.SphereGeometry(0.4, 16, 8), new THREE.MeshBasicMaterial({ color: new THREE.Color('#fff2dc').multiplyScalar(40) }));
  sun.position.set(9, 10, 11); s.add(sun);                  // tiny hot spot: sparkle points that bloom
  return new THREE.PMREMGenerator(renderer).fromScene(s, 0, 0.1, 100, { size: 512 }).texture;
}
scene.environment = studioEnv();

// ======================= what is seen: dark gradient dome, light bars, black mirror floor =======================
// The dome colour is ONE function (DOME_GLSL), used by the dome and by the floor: the floor fades into exactly the dome colour
// at the horizon, so there is no hard floor/backdrop line through the frame (round 1 had one at chest height of the hero).
const DOME_GLSL = `uniform vec3 uTop, uMid, uBot, uGlow, uBand, uDir;
  vec3 dome(vec3 d) {
    float y = d.y;
    vec3 c = y > 0.0 ? mix(uMid, uTop, smoothstep(0.0, 0.5, y)) : mix(uMid, uBot, smoothstep(0.0, 0.15, -y));
    float g = max(dot(d, uDir), 0.0);
    c += uGlow * (pow(g, 12.0) + pow(g, 3.0) * 0.14);                                   // soft cool light behind the stage
    c += uBand * exp(-pow((y - 0.004) / 0.014, 2.0)) * (0.25 + 0.75 * pow(g, 4.0));     // thin light line on the horizon
    return c;
  }`;
const BG = new THREE.ShaderMaterial({
  side: THREE.BackSide, depthWrite: false,
  uniforms: {
    uTop: { value: lin(0.0004, 0.0005, 0.0010) }, uMid: { value: lin(0.0016, 0.0024, 0.0050) }, uBot: { value: lin(0.0004, 0.0004, 0.0006) },
    uGlow: { value: lin(0.012, 0.020, 0.042) }, uBand: { value: lin(0.035, 0.042, 0.055) },
    uDir: { value: new THREE.Vector3(0, 0.10, -1).normalize() },
  },
  vertexShader: 'varying vec3 vD; void main(){ vD = normalize(position); gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }',
  fragmentShader: `${DOME_GLSL} varying vec3 vD; void main(){ gl_FragColor = vec4(dome(normalize(vD)), 1.0); }`,
});
scene.add(new THREE.Mesh(new THREE.SphereGeometry(150, 64, 32), BG));
// (round 0 had six bright vertical light bars here: they read as a cage cutting through the panel and the code — removed)
const BARS = [];
const barMeshes = BARS.map(([x, z, w, I]) => {
  const m = new THREE.Mesh(new THREE.BoxGeometry(w, 16, w), new THREE.MeshBasicMaterial({ color: lin(0.80, 0.88, 1.0).multiplyScalar(I) }));
  m.position.set(x, 8, z); scene.add(m); return m;
});

// the floor: a Reflector with our own shader — the stock ReflectorShader blends with `overlay`, which blows HDR highlights up
const FloorShader = {
  name: 'GlassFloor',
  uniforms: {
    color: { value: null }, tDiffuse: { value: null }, textureMatrix: { value: null },
    uBase: { value: lin(0.0010, 0.0012, 0.0018) }, uPool: { value: lin(0.004, 0.006, 0.012) },
    uRefl: { value: 0.55 }, uBlur: { value: 0.0026 }, uFade: { value: new THREE.Vector2(8.0, 60.0) },
    uGlowPos: { value: new THREE.Vector2(0, -2) }, uGlowCol: { value: new THREE.Color(0, 0, 0) },
    uTop: { value: null }, uMid: { value: null }, uBot: { value: null }, uGlow: { value: null }, uBand: { value: null }, uDir: { value: null },
  },
  vertexShader: `uniform mat4 textureMatrix; varying vec4 vUv; varying vec3 vW;
    #include <common>
    #include <logdepthbuf_pars_vertex>
    void main(){ vUv = textureMatrix * vec4(position, 1.0); vec4 w = modelMatrix * vec4(position, 1.0); vW = w.xyz;
      gl_Position = projectionMatrix * viewMatrix * w;
      #include <logdepthbuf_vertex>
    }`,
  fragmentShader: `uniform vec3 color; uniform sampler2D tDiffuse; uniform vec3 uBase, uPool, uGlowCol; uniform float uRefl, uBlur;
    uniform vec2 uFade, uGlowPos; varying vec4 vUv; varying vec3 vW;
    ${DOME_GLSL}
    #include <logdepthbuf_pars_fragment>
    void main(){
      #include <logdepthbuf_fragment>
      vec2 uv = vUv.xy / vUv.w; vec3 r = vec3(0.0);
      // 9 taps: a polished-stone reflection, not a perfect mirror
      for (int i = -1; i <= 1; i++) for (int j = -1; j <= 1; j++) r += texture2D(tDiffuse, uv + vec2(float(i), float(j)) * uBlur).rgb;
      r /= 9.0;
      float d = length(vW.xz - vec2(0.0, -2.0));
      float fade = 1.0 - smoothstep(uFade.x, uFade.y, d);
      vec3 V = normalize(cameraPosition - vW);
      float fres = 0.22 + 0.78 * pow(1.0 - clamp(V.y, 0.0, 1.0), 5.0);
      vec3 base = mix(dome(-V), uBase + uPool * exp(-d * d / 18.0), fade);           // far floor = the dome in that direction
      float gd = length(vW.xz - uGlowPos);
      vec3 col = base + r * uRefl * fres * fade + uGlowCol * exp(-gd * gd / 0.9);
      gl_FragColor = vec4(col, 1.0);
      #include <tonemapping_fragment>
      #include <colorspace_fragment>
    }`,
};
const floor = new Reflector(new THREE.PlaneGeometry(260, 260), { shader: FloorShader, textureWidth: Math.round(CW * 0.6), textureHeight: Math.round(CH * 0.6), multisample: 4 });
floor.rotation.x = -Math.PI / 2; scene.add(floor);
const FU = floor.material.uniforms;
['uTop', 'uMid', 'uBot', 'uGlow', 'uBand', 'uDir'].forEach(k => (FU[k] = BG.uniforms[k]));   // shared objects: one dome
// the Reflector re-renders in EVERY onBeforeRender, and the floor is drawn twice a frame (transmission pass + main pass):
// render the mirror once per frame
let frameNo = 0, reflFrame = -1;
const reflBefore = floor.onBeforeRender;
floor.onBeforeRender = function (r, s, c, ...rest) { if (reflFrame === frameNo) return; reflFrame = frameNo; reflBefore.call(this, r, s, c, ...rest); };

// ======================= materials =======================
const CHROME = new THREE.MeshStandardMaterial({ color: lin(0.93, 0.94, 0.96), metalness: 1, roughness: 0.08 });
const CHROME_SOFT = new THREE.MeshStandardMaterial({ color: lin(0.90, 0.91, 0.93), metalness: 1, roughness: 0.15 });
const GOLD = new THREE.MeshStandardMaterial({ color: lin(1.0, 0.70, 0.29), metalness: 1, roughness: 0.16 });
const FROST_GLOW = lin(0.016, 0.020, 0.030);                         // faint cool emissive of the frosted toga
const BODY_ATT = new THREE.Color('#e4fbf4'), TOGA_ATT = new THREE.Color('#eef3ff');
// emissive x facing ratio: the thick middle of the hot gob glows, the thin rim stays glassy (a lit volume, not a lamp shade)
function glowFromInside(m) {
  m.onBeforeCompile = sh => { sh.fragmentShader = sh.fragmentShader.replace('#include <emissivemap_fragment>',
    '#include <emissivemap_fragment>\n  totalEmissiveRadiance *= 0.18 + 1.25 * pow(abs(dot(normal, normalize(vViewPosition))), 1.8);'); };
  m.customProgramCacheKey = () => 'glowFromInside';
}
const INK = new THREE.MeshPhysicalMaterial({ color: '#0d0e12', roughness: 0.2, clearcoat: 1, clearcoatRoughness: 0.05 });
const NAVY = new THREE.MeshPhysicalMaterial({ color: '#1b1f4a', roughness: 0.15, clearcoat: 1, clearcoatRoughness: 0.04 });
const YOLK = new THREE.MeshPhysicalMaterial({ color: '#ff9419', roughness: 0.16, clearcoat: 1, clearcoatRoughness: 0.03, emissive: '#ff5a00', emissiveIntensity: 0.14 });
const COBALT = new THREE.MeshPhysicalMaterial({ color: '#2238d8', roughness: 0.1, clearcoat: 1, clearcoatRoughness: 0.03 });
const IVORY = new THREE.MeshPhysicalMaterial({ color: '#efe5cf', roughness: 0.3, clearcoat: 0.8, clearcoatRoughness: 0.1 });
const glass = (o = {}) => new THREE.MeshPhysicalMaterial(Object.assign({
  color: '#ffffff', metalness: 0, roughness: 0.03, transmission: 1, thickness: 0.4, ior: 1.5, specularIntensity: 1, envMapIntensity: 1.15, dispersion: 0.2,
}, o));

// ======================= helpers: canvas textures, 3D words =======================
function ctex(w, h) {
  const c = document.createElement('canvas'); c.width = w; c.height = h;
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8;
  t.minFilter = THREE.LinearMipmapLinearFilter; t.generateMipmaps = true;
  return { c, x: c.getContext('2d'), t };
}
function roundRect(x, X0, Y0, w, h, r) { x.beginPath(); x.roundRect(X0, Y0, w, h, r); }
// extruded letters, one mesh per glyph so each can move; pivot = glyph centre (x), baseline (y), mid-depth (z).
// Font units of TTFLoader: `size` = cap height for Manrope (measured on «Н» below and corrected).
const CAP_RATIO = (() => { const g = new THREE.ShapeGeometry(FONT3D.generateShapes('Н', 1)); g.computeBoundingBox(); return g.boundingBox.max.y; })();
function word3d(str, cap, depth, mat, bev = 0.03) {
  const size = cap / CAP_RATIO, scale = size / FONT3D.data.resolution;
  let x = 0; const letters = [];
  for (const ch of str) {
    const gl = FONT3D.data.glyphs[ch];
    if (!gl) { console.error('glyph missing in Manrope: ' + ch); continue; }
    if (ch !== ' ') {
      const geo = new THREE.ExtrudeGeometry(FONT3D.generateShapes(ch, size), {
        depth, curveSegments: 10, bevelEnabled: true, bevelThickness: bev, bevelSize: bev * 0.7, bevelSegments: 5,
      });
      geo.computeBoundingBox();
      const bb = geo.boundingBox, cx = (bb.min.x + bb.max.x) / 2, cz = (bb.min.z + bb.max.z) / 2;
      geo.translate(-cx, 0, -cz);
      const mesh = new THREE.Mesh(geo, Array.isArray(mat) ? mat[letters.length] : mat);
      letters.push({ ch, mesh, x: x + cx });
    }
    x += gl.ha * scale * (ch === ' ' ? 1.5 : 1);           // Manrope's space is tight for extruded words
  }
  letters.forEach(l => (l.x -= x / 2));                    // centred on 0
  return { letters, width: x };
}

// ======================= the glass panel (the «screen» of the film) =======================
const PANEL = { x: 0, y: 3.58, z: -2.6, w: 6.6, h: 1.9, d: 0.26, r: 0.13 };
const panelMat = glass({ thickness: PANEL.d, roughness: 0.025, attenuationColor: new THREE.Color('#cfe6ff'), attenuationDistance: 1.4, dispersion: 0.12 });
const panel = new THREE.Mesh(new RoundedBoxGeometry(PANEL.w, PANEL.h, PANEL.d, 6, PANEL.r), panelMat);
panel.position.set(PANEL.x, PANEL.y, PANEL.z); scene.add(panel);
const PRES = 420;                                         // canvas px per world unit (crisp at the closest push-in)
const pTex = ctex(Math.round(PANEL.w * PRES), Math.round(PANEL.h * PRES));
const pFace = new THREE.Mesh(new THREE.PlaneGeometry(PANEL.w, PANEL.h), new THREE.MeshBasicMaterial({ map: pTex.t, transparent: true, depthWrite: false }));
const FACE_Z = PANEL.z + PANEL.d / 2 + 0.012;             // in front of the glass: transparent things BEHIND glass vanish
pFace.position.set(PANEL.x, PANEL.y, FACE_Z); scene.add(pFace);
// code line layout (canvas px of the panel texture)
const CODE_PX = Math.round(0.30 / 0.73 * PRES);           // JetBrains Mono cap height = 0.73 em -> cap 0.30 world units
const TOKENS = [['hero', '#FFFFFF'], ['.', '#8FB4D6'], ['wave', '#7FE3FF'], ['()', '#FFC46B']];
pTex.x.font = `${CODE_PX}px 'CodeB'`;
const CHW = pTex.x.measureText('M').width;                // monospace advance
const CODE_X0 = pTex.c.width / 2 - CHW * CODE.length / 2 + CHW * 0.6, CODE_BASE = pTex.c.height * 0.5 + CODE_PX * 0.36;
const charWorld = i => new THREE.Vector3(PANEL.x - PANEL.w / 2 + (CODE_X0 + CHW * (i + 0.5)) / PRES, PANEL.y + PANEL.h / 2 - (CODE_BASE - CODE_PX * 0.36) / PRES, FACE_Z);
const SUB = 'code-cartoon · ExampleProduct', SUB_PX = Math.round(0.28 / 0.72 * PRES), SUB_Y = PANEL.h * 0.5 + 0.47;   // cap 0.28 -> 53 px in the poster
function drawPanel(st) {
  const { c, x } = pTex, W = c.width, H = c.height;
  x.setTransform(1, 0, 0, 1, 0, 0); x.clearRect(0, 0, W, H);
  // etched frame line + a soft top sheen band: reads as polished glass even where nothing is behind it
  x.save(); x.globalAlpha = 0.13; x.strokeStyle = '#ffffff'; x.lineWidth = 3; roundRect(x, 34, 34, W - 68, H - 68, 0.09 * PRES); x.stroke(); x.restore();
  const g = x.createLinearGradient(0, 0, 0, H * 0.35); g.addColorStop(0, 'rgba(255,255,255,0.07)'); g.addColorStop(1, 'rgba(255,255,255,0)');
  x.fillStyle = g; roundRect(x, 6, 6, W - 12, H * 0.35, 0.11 * PRES); x.fill();
  if (st.ui > 0) {                                        // editor chrome: three beads and the file tab
    x.save(); x.globalAlpha = st.ui;
    ['#ff6159', '#ffbd2e', '#28c941'].forEach((col, i) => { x.beginPath(); x.arc(110 + i * 62, 104, 20, 0, Math.PI * 2); x.fillStyle = col; x.globalAlpha = 0.75 * st.ui; x.fill(); });
    x.globalAlpha = 0.6 * st.ui; x.font = `56px 'SansM'`; x.fillStyle = '#dfe9f7'; x.textBaseline = 'alphabetic'; x.fillText('hero.js', 330, 124);
    x.restore();
  }
  if (st.n > 0 || st.caret) {
    x.font = `${CODE_PX}px 'CodeB'`; x.textBaseline = 'alphabetic';
    x.save(); x.globalAlpha = 0.32 * st.ui * st.ln; x.fillStyle = '#9fb3cc'; x.fillText('1', CODE_X0 - CHW * 1.9, CODE_BASE); x.restore();
    let k = 0;
    for (const [s, col] of TOKENS) {
      for (const ch of s) {
        if (k < st.n && !(k < st.gone)) {
          const px = CODE_X0 + CHW * k, cc = st.flash > 0 ? mixHex(col, '#ffffff', st.flash) : col;
          x.save(); x.shadowColor = cc; x.shadowBlur = CODE_PX * 0.32; x.fillStyle = cc; x.globalAlpha = 0.85; x.fillText(ch, px, CODE_BASE); x.restore();
          x.fillStyle = cc; x.fillText(ch, px, CODE_BASE);
        }
        k++;
      }
    }
    if (st.caret) { x.save(); x.fillStyle = '#7FE3FF'; x.shadowColor = '#7FE3FF'; x.shadowBlur = 24; x.fillRect(CODE_X0 + CHW * st.n + 6, CODE_BASE - CODE_PX * 0.78, CODE_PX * 0.09, CODE_PX * 0.92); x.restore(); }
  }
  if (st.sub > 0) {                                       // poster subtitle: wipes in left -> right with a soft edge
    x.save(); x.font = `${SUB_PX}px 'SansM'`; x.textBaseline = 'alphabetic'; x.textAlign = 'center';
    const sw = x.measureText(SUB).width, x0 = W / 2 - sw / 2, edge = x0 + (sw + 160) * st.sub;
    const m = x.createLinearGradient(edge - 160, 0, edge, 0); m.addColorStop(0, 'rgba(234,242,255,1)'); m.addColorStop(1, 'rgba(234,242,255,0)');
    x.fillStyle = m; x.fillText(SUB, W / 2, SUB_Y * PRES + SUB_PX * 0.36);
    x.restore();
  }
  pTex.t.needsUpdate = true;
}
function mixHex(a, b, k) { return '#' + new THREE.Color(a).lerp(new THREE.Color(b), k).getHexString(); }
let panelKey = null;
function paintPanel(st) { const key = JSON.stringify(st); if (key !== panelKey) { panelKey = key; drawPanel(st); } }

// ======================= title «Мультик кодом» (chrome) and poster «Стекло» (glass) «и хром» (chrome) =======================
const CAP = 0.55;
const TITLE = word3d('Мультик кодом', CAP, 0.24, CHROME, 0.05);
const TITLE_Y = PANEL.y - CAP / 2 - 0.02, TITLE_Z = PANEL.z + 0.62;
TITLE.letters.forEach(l => scene.add(l.mesh));
const GLASS_L = glass({ thickness: 0.35, roughness: 0.02, attenuationColor: new THREE.Color('#8fdcff'), attenuationDistance: 0.45, dispersion: 0.5, envMapIntensity: 2.6,
  iridescence: 0.55, iridescenceIOR: 1.35, iridescenceThicknessRange: [180, 520], side: THREE.DoubleSide, emissive: new THREE.Color().setRGB(0.32, 0.72, 0.95) });
// edge-lit glass (like engraved acrylic signage): emissive x (1 - facing)^2 — bevels and walls glow, faces stay clear.
// Peak stays < 1.0 linear, under the bloom threshold: the letters are text and must not glow-smear.
GLASS_L.onBeforeCompile = sh => { sh.fragmentShader = sh.fragmentShader.replace('#include <emissivemap_fragment>',
  '#include <emissivemap_fragment>\n  totalEmissiveRadiance *= 0.06 + 1.0 * pow(1.0 - abs(dot(normal, normalize(vViewPosition))), 2.0);'); };
GLASS_L.customProgramCacheKey = () => 'edgeLit';
const POSTER = word3d('Стекло и хром', 0.5, 0.22, [...Array(6).fill(GLASS_L), ...Array(5).fill(CHROME)], 0.05);
const POST_Y = PANEL.y + 0.02, POST_Z = PANEL.z + PANEL.d / 2 + 0.24;
POSTER.letters.forEach(l => scene.add(l.mesh));
console.log(`title width ${TITLE.width.toFixed(2)}, poster width ${POSTER.width.toFixed(2)}, cap ratio ${CAP_RATIO.toFixed(3)}`);
{ const x = pTex.x; x.font = `${SUB_PX}px 'SansM'`; console.log(`subtitle ${(x.measureText(SUB).width / PRES).toFixed(2)} of panel ${PANEL.w} units`); }

// ======================= the hero: glass egg-Socrates =======================
const HS = 1.35, HERO_Z = -2.0;
const EA = 0.80, EB = 0.59, EK = 0.12, LEG_H = 0.17, Y_TOGA = -0.22;   // egg half-height, half-width, egg-ness; toga top
const BODY_Y = LEG_H + EA;                                            // body centre above the floor, hero units
const eggR = y => { const c = clamp(-y / EA, -1, 1); return EB * Math.sqrt(Math.max(0, 1 - c * c)) * (1 + EK * c); };
const surfZ = (x, y) => Math.sqrt(Math.max(0, eggR(y) ** 2 - x * x));
const eggProfile = (th0, th1, n, k = 1) => Array.from({ length: n + 1 }, (_, i) => {
  const th = lerp(th0, th1, i / n), c = Math.cos(th);
  return new THREE.Vector2(Math.max(1e-4, EB * Math.sin(th) * (1 + EK * c) * k), -EA * c);
});
const TH_T = Math.acos(-Y_TOGA / EA);
const heroG = new THREE.Group(); heroG.position.set(0, 0, HERO_Z); heroG.scale.setScalar(HS); scene.add(heroG);
const body = new THREE.Group(); body.position.y = BODY_Y; heroG.add(body);
// clear glass upper body; the lathe seam faces the back (phiStart = PI)
const bodyMat = glass({ thickness: 0.45, attenuationColor: new THREE.Color('#e4fbf4'), attenuationDistance: 1.6, dispersion: 0.28, side: THREE.DoubleSide, envMapIntensity: 1.3 });
const upper = new THREE.Mesh(new THREE.LatheGeometry(eggProfile(TH_T, Math.PI, 56), 112, Math.PI, Math.PI * 2), bodyMat);
glowFromInside(bodyMat);
// fluted frosted toga: the same egg, 3.5 % wider, 16 vertical flutes (pleats) pressed into the radius
const togaGeo = new THREE.LatheGeometry(eggProfile(0.02, TH_T, 40, 1.035), 160, Math.PI, Math.PI * 2);
{
  const p = togaGeo.attributes.position;
  for (let i = 0; i < p.count; i++) {
    const x = p.getX(i), z = p.getZ(i), r = Math.hypot(x, z); if (r < 1e-4) continue;
    const k = 1 + 0.028 * Math.cos(16 * Math.atan2(x, z));
    p.setX(i, x * k); p.setZ(i, z * k);
  }
  togaGeo.computeVertexNormals();
}
const togaMat = glass({ thickness: 0.3, roughness: 0.36, attenuationColor: new THREE.Color('#eef3ff'), attenuationDistance: 3.0, dispersion: 0.0, side: THREE.DoubleSide });
const toga = new THREE.Mesh(togaGeo, togaMat);
glowFromInside(togaMat);
body.add(upper, toga);
const trim = new THREE.Mesh(new THREE.TorusGeometry(eggR(Y_TOGA) * 1.045, 0.026, 12, 120), GOLD);
trim.rotation.x = Math.PI / 2; trim.position.y = Y_TOGA; body.add(trim);
// cobalt badge with a chrome «H», tilted to the surface normal
const badge = new THREE.Group();
{
  const bY = -0.47, zs = surfZ(0, bY) * 1.035 * 1.028 + 0.008, dz = (surfZ(0, bY + 0.01) - surfZ(0, bY - 0.01)) / 0.02;   // on the flute crest
  badge.add(new THREE.Mesh(new RoundedBoxGeometry(0.16, 0.16, 0.04, 3, 0.03), COBALT));
  [[-0.036, 0, 0.018, 0.1], [0.036, 0, 0.018, 0.1], [0, 0, 0.072, 0.017]].forEach(([x, y, w, h]) => { const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, 0.014), CHROME); m.position.set(x, y, 0.024); badge.add(m); });
  badge.position.set(0, bY, zs + 0.012); badge.rotation.x = Math.atan(dz); body.add(badge);
}
// face: yolk eyes half out of the glass, pupils, chrome round glasses, brows, smile
const EYE_Y = 0.33, EYE_X = 0.225, YOLK_R = 0.135;
const eyes = [-1, 1].map(side => {
  const zs = surfZ(EYE_X, EYE_Y), g = new THREE.Group(); g.position.set(side * EYE_X, EYE_Y, zs - 0.035);
  const yolk = new THREE.Mesh(new THREE.SphereGeometry(YOLK_R, 48, 32), YOLK); g.add(yolk);
  const pupil = new THREE.Mesh(new THREE.SphereGeometry(0.054, 32, 16), INK); g.add(pupil);
  body.add(g); return { g, yolk, pupil, side };
});
const glasses = new THREE.Group(); body.add(glasses);
const RING_R = 0.168;
const ringZ = surfZ(EYE_X, EYE_Y) + 0.062, bridgeZ = surfZ(0, EYE_Y + 0.03) + 0.05;
[-1, 1].forEach(side => {
  const ring = new THREE.Mesh(new THREE.TorusGeometry(RING_R, 0.022, 18, 72), CHROME);
  ring.position.set(side * EYE_X, EYE_Y, ringZ); ring.rotation.y = side * 0.30; glasses.add(ring);
  const a = new THREE.Vector3(side * (EYE_X + RING_R * 0.97), EYE_Y + 0.025, ringZ - 0.05), b = new THREE.Vector3(side * 0.5, EYE_Y + 0.05, -0.08);
});
{
  const br = new THREE.Mesh(new THREE.TorusGeometry(0.06, 0.018, 12, 32, Math.PI), CHROME);
  br.position.set(0, EYE_Y + 0.015, bridgeZ); glasses.add(br);
}
const brows = [-1, 1].map(side => {
  const g = new THREE.CapsuleGeometry(0.02, 0.1, 6, 12); g.rotateZ(Math.PI / 2);
  const m = new THREE.Mesh(g, INK); body.add(m); return { m, side };
});
const mouth = (() => {
  const pts = []; for (let i = 0; i <= 8; i++) { const u = i / 4 - 1, x = 0.125 * u, y = 0.03 + 0.05 * u * u; pts.push(new THREE.Vector3(x, y, surfZ(x, y) + 0.006)); }
  const m = new THREE.Mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts), 40, 0.017, 10), INK); body.add(m); return m;
})();
// gold laurel worn back on the head: a ring in a plane tilted front-UP, every point solved ONTO the egg surface (a flat torus
// floats in front of the forehead), a gold tube along it, 14 extruded leaves pointing to the front, a navy olive in front
const laurel = new THREE.Group(); body.add(laurel);
const L_Y0 = 0.56, L_TILT = -0.45, L_OFF = 0.022;
function laurelPt(ph) {                                    // point on the egg surface (+ offset) at ring angle ph (0 = front)
  const at = R => { const ca = Math.cos(L_TILT), sa = Math.sin(L_TILT), x = R * Math.sin(ph), z = R * Math.cos(ph); return new THREE.Vector3(x, L_Y0 - z * sa, z * ca); };
  let lo = 0, hi = 0.9;
  for (let i = 0; i < 40; i++) { const m = (lo + hi) / 2, p = at(m); (Math.hypot(p.x, p.z) < eggR(p.y) ? (lo = m) : (hi = m)); }
  const p = at(lo), n = eggNormal(p);
  return p.add(n.multiplyScalar(L_OFF));
}
function eggNormal(p) { const e = 1e-3, dr = (eggR(p.y + e) ** 2 - eggR(p.y - e) ** 2) / (2 * e); return new THREE.Vector3(2 * p.x, -dr, 2 * p.z).normalize(); }
const band = new THREE.Mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(Array.from({ length: 40 }, (_, i) => laurelPt(i / 40 * Math.PI * 2)), true), 160, 0.017, 10, true), GOLD);
laurel.add(band);
const leafGeo = (() => {
  const L = 0.105, Wd = 0.05, s = new THREE.Shape();
  s.moveTo(0, -L); s.quadraticCurveTo(Wd * 1.9, -L * 0.1, 0, L); s.quadraticCurveTo(-Wd * 1.9, -L * 0.1, 0, -L);
  const g = new THREE.ExtrudeGeometry(s, { depth: 0.006, bevelEnabled: true, bevelThickness: 0.007, bevelSize: 0.006, bevelSegments: 3, curveSegments: 12 });
  g.translate(0, L * 0.85, -0.003); return g;                 // pivot near the stem: leaves grow out of the band
})();
const leaves = [];
for (let k = 7; k >= 0; k--) for (const side of [-1, 1]) {
  const ph = side * (0.22 + k * 0.315), beta = k % 2 ? 0.8 : 0.35;     // leaves lie ALONG the band (round 1: spikes)
  const p = laurelPt(ph), n = eggNormal(p);
  const front = laurelPt(ph - side * 0.02).sub(laurelPt(ph + side * 0.02)).normalize();   // along the band toward the front centre
  const yAx = front.clone().multiplyScalar(Math.cos(beta)).add(n.clone().multiplyScalar(Math.sin(beta))).normalize();
  const zAx = n.clone().sub(yAx.clone().multiplyScalar(n.dot(yAx))).normalize(), xAx = new THREE.Vector3().crossVectors(yAx, zAx);
  const m = new THREE.Mesh(leafGeo, GOLD);
  m.quaternion.setFromRotationMatrix(new THREE.Matrix4().makeBasis(xAx, yAx, zAx));
  m.position.copy(p).add(n.multiplyScalar(k % 2 ? 0.012 : 0)); laurel.add(m);
  leaves.push(m);                                             // order: from the back to the front
}
const olive = new THREE.Mesh(new THREE.SphereGeometry(0.036, 24, 16), NAVY);
{ const p = laurelPt(0); olive.position.copy(p.add(eggNormal(p).multiplyScalar(0.02))); laurel.add(olive); }
// arms: chrome, shoulder -> elbow -> hand. The left arm sits in a MIRROR parent (scale.x = -1): mirroring must happen AFTER
// the joint rotations (a parent), not before them (own scale) — own scale.x = -1 turns «arm down» into «arm up».
function capsuleX(r, L, mat) { const g = new THREE.CapsuleGeometry(r, Math.max(0.001, L - 2 * r), 6, 16); g.rotateZ(-Math.PI / 2); g.translate(L / 2, 0, 0); return new THREE.Mesh(g, mat); }
function makeArm(side) {
  const root = new THREE.Group(); if (side < 0) root.scale.x = -1; body.add(root);
  const sh = new THREE.Group(); sh.position.set(0.53, -0.30, 0.08); root.add(sh);
  sh.add(capsuleX(0.046, 0.27, CHROME));
  const el = new THREE.Group(); el.position.x = 0.25; sh.add(el);
  el.add(capsuleX(0.043, 0.25, CHROME));
  const hand = new THREE.Group(); hand.position.x = 0.25; el.add(hand);
  hand.add(new THREE.Mesh(new THREE.SphereGeometry(0.064, 24, 16), CHROME));
  return { root, sh, el, hand };
}
const armR = makeArm(1), armL = makeArm(-1);
// spatula (right hand): chrome handle, slotted chrome head (real holes: ExtrudeGeometry with hole paths)
const spatula = (() => {
  const g = new THREE.Group();
  const handle = new THREE.Mesh(new THREE.CylinderGeometry(0.02, 0.024, 0.46, 16), CHROME_SOFT); handle.position.y = 0.23; g.add(handle);
  const w = 0.24, h = 0.27, s = new THREE.Shape(); s.moveTo(-w / 2 + 0.03, 0); s.lineTo(w / 2 - 0.03, 0); s.quadraticCurveTo(w / 2, 0, w / 2, 0.03);
  s.lineTo(w / 2 + 0.01, h - 0.03); s.quadraticCurveTo(w / 2 + 0.01, h, w / 2 - 0.02, h); s.lineTo(-w / 2 + 0.02, h); s.quadraticCurveTo(-w / 2 - 0.01, h, -w / 2 - 0.01, h - 0.03);
  s.lineTo(-w / 2, 0.03); s.quadraticCurveTo(-w / 2, 0, -w / 2 + 0.03, 0);
  for (const sx of [-0.06, 0, 0.06]) { const hp = new THREE.Path(); hp.absarc(sx, 0.07, 0.013, Math.PI, 0, true); hp.lineTo(sx + 0.013, h - 0.06); hp.absarc(sx, h - 0.06, 0.013, 0, Math.PI, false); hp.lineTo(sx - 0.013, 0.07); s.holes.push(hp); }
  const head = new THREE.Mesh(new THREE.ExtrudeGeometry(s, { depth: 0.014, bevelEnabled: true, bevelThickness: 0.006, bevelSize: 0.005, bevelSegments: 3, curveSegments: 10 }), CHROME);
  head.position.set(0, 0.45, -0.007); g.add(head);
  armR.hand.add(g); return g;
})();
// scroll (left hand): ivory roll with gold caps — opaque on purpose (glass in front of the glass body would hide the body)
const scroll = (() => {
  const g = new THREE.Group();
  const roll = new THREE.Mesh(new THREE.CylinderGeometry(0.075, 0.075, 0.34, 32), IVORY); roll.rotation.z = Math.PI / 2; g.add(roll);
  for (const sx of [-0.18, 0.18]) { const cap = new THREE.Mesh(new THREE.CylinderGeometry(0.088, 0.088, 0.035, 32), GOLD); cap.rotation.z = Math.PI / 2; cap.position.x = sx; g.add(cap); }
  armL.hand.add(g); return g;
})();
// legs + feet
const legs = [-1, 1].map(side => {
  const g = new THREE.Group();
  const leg = new THREE.Mesh(new THREE.CapsuleGeometry(0.05, 0.1, 6, 16), CHROME); leg.position.set(side * 0.17, 0.16, 0); g.add(leg);
  const foot = new THREE.Mesh(new THREE.SphereGeometry(1, 32, 16), CHROME); foot.scale.set(0.105, 0.052, 0.145); foot.position.set(side * 0.19, 0.05, 0.045); g.add(foot);
  heroG.add(g); return g;
});
// soft contact shadow under the feet (the mirror floor alone does not ground him)
const shadowTex = ctex(256, 256);
{ const x = shadowTex.x, gr = x.createRadialGradient(128, 128, 0, 128, 128, 128); gr.addColorStop(0, 'rgba(0,0,0,0.85)'); gr.addColorStop(0.55, 'rgba(0,0,0,0.35)'); gr.addColorStop(1, 'rgba(0,0,0,0)'); x.fillStyle = gr; x.fillRect(0, 0, 256, 256); shadowTex.t.needsUpdate = true; }
const shadowM = new THREE.Mesh(new THREE.PlaneGeometry(1.5 * HS, 0.95 * HS), new THREE.MeshBasicMaterial({ map: shadowTex.t, transparent: true, depthWrite: false, opacity: 0 }));
shadowM.rotation.x = -Math.PI / 2; shadowM.position.set(0, 0.004, HERO_Z + 0.05); scene.add(shadowM);

// ======================= the turn: ring, drops of glowing code, star glints =======================
// the «glass shine» sweep: an additive diagonal band masked to the panel's rounded rectangle (a shader, no canvas redraw).
// HDR colour (> 1) so the band itself blooms; it never sits on the text for more than a couple of frames.
const sweep = new THREE.Mesh(new THREE.PlaneGeometry(PANEL.w, PANEL.h), new THREE.ShaderMaterial({
  transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
  uniforms: { uP: { value: -9 }, uI: { value: 0 }, uWH: { value: new THREE.Vector2(PANEL.w, PANEL.h) }, uR: { value: PANEL.r } },
  vertexShader: 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }',
  fragmentShader: `uniform float uP, uI, uR; uniform vec2 uWH; varying vec2 vUv;
    float sdRR(vec2 p, vec2 b, float r) { vec2 q = abs(p) - b + r; return length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - r; }
    void main(){ vec2 p = (vUv - 0.5) * uWH; float inside = 1.0 - smoothstep(-0.015, 0.0, sdRR(p, uWH * 0.5, uR));
      float x = p.x + p.y * 0.5;
      float band = exp(-pow((x - uP) / 0.32, 2.0)) * 0.8 + exp(-pow((x - uP + 0.62) / 0.07, 2.0)) * 0.6;
      gl_FragColor = vec4(vec3(1.25, 1.35, 1.5) * band * inside * uI, 1.0); }`,
}));
sweep.position.set(PANEL.x, PANEL.y, FACE_Z + 0.004); scene.add(sweep);
const SWEEPS = [[0.95, 0.55, 0.55], [CLICK, 0.26, 1.0], [POST0 + 0.35, 0.6, 0.5]];   // [start, duration, intensity]
// three glowing drops per character: a stream of molten code, not a dotted line
const DROP_N = 3;
const dropMat = Array.from({ length: CODE.length * DROP_N }, () => new THREE.MeshBasicMaterial({ color: new THREE.Color() }));
const drops = dropMat.map((m, j) => { const d = new THREE.Mesh(new THREE.SphereGeometry(0.05 - (j % DROP_N) * 0.01, 20, 12), m); scene.add(d); return d; });
const starTex = ctex(256, 256);
{
  const x = starTex.x, gr = x.createRadialGradient(128, 128, 0, 128, 128, 60);
  gr.addColorStop(0, 'rgba(255,255,255,1)'); gr.addColorStop(0.25, 'rgba(255,255,255,0.5)'); gr.addColorStop(1, 'rgba(255,255,255,0)');
  x.fillStyle = gr; x.fillRect(0, 0, 256, 256);
  x.globalCompositeOperation = 'lighter';
  for (const [w, h] of [[250, 7], [7, 250]]) { const g2 = x.createLinearGradient(128 - w / 2, 128 - h / 2, 128 + w / 2, 128 + h / 2); g2.addColorStop(0, 'rgba(255,255,255,0)'); g2.addColorStop(0.5, 'rgba(255,255,255,1)'); g2.addColorStop(1, 'rgba(255,255,255,0)'); x.fillStyle = g2; x.fillRect(128 - w / 2, 128 - h / 2, w, h); }
  starTex.t.needsUpdate = true;
}
const stars = [0, 1, 2, 3, 4].map(() => { const s = new THREE.Sprite(new THREE.SpriteMaterial({ map: starTex.t, color: lin(3, 3, 3), transparent: true, depthWrite: false, blending: THREE.AdditiveBlending })); scene.add(s); return s; });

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
//           t       camera position          look-at target
const CAMK = [
  [0.00,        [-3.15, 3.43, 5.00,  -0.35, 3.60, -1.90]],   // close 3/4 from the left on the chrome title
  [PART0 - 0.1, [-0.85, 3.68, 6.40,   0.05, 3.58, -1.90]],   // slow orbit to nearly frontal while the light sweeps
  [PART1 + 0.03,[ 0.15, 3.60, 5.25,   0.00, 3.58, -2.60]],   // flew through the parting letters onto the panel
  [CLICK - 0.02,[ 0.40, 3.58, 4.75,   0.05, 3.56, -2.60]],   // slow push while the code types
  [GOB1,        [ 0.70, 1.75, 4.30,   0.00, 1.30, -2.00]],   // tilt down with the falling drops onto the hot gob
  // orbit + slight pull-back: z grows monotonically through this key (round 6 had x, y AND z all reversing here ->
  // PCHIP put a zero tangent on every axis and the camera stopped dead for a frame between the orbit and the pull-back)
  [RAISE0 + 0.24,[-0.55, 1.72, 4.55,  0.00, 1.32, -2.00]],
  [T_POST - 0.12,[0.00, 2.38, 7.70,   0.00, 2.26, -2.30]],   // pull back to the poster: letters flip in INSIDE the frame
  [T_POST + 1.3,[ 0.00, 2.40, 8.00,   0.00, 2.27, -2.30]],   // settle (slow)
  [DUR,         [ 0.00, 2.40, 8.00,   0.00, 2.27, -2.30]],
];
// the light wall sweeps across the title, drifts during the hero beat and swings BACK behind the camera for the poster
const ENVK = [[0, [-0.6]], [T_CODE - 0.1, [0.25]], [CLICK, [0.45]], [RAISE0 + 0.5, [0.75]], [T_POST + 0.4, [0.1]], [DUR, [0.1]]];
function camAt(t) { const v = pchip(CAMK, t); camera.position.set(v[0], v[1], v[2]); camera.lookAt(v[3], v[4], v[5]); }

// ======================= per-frame state of every group =======================
function titleAt(t) {
  const part = E.inC(inv(PART0, PART1, t)), vis = t < PART1 + 0.15;
  TITLE.letters.forEach((l, i) => {
    l.mesh.visible = vis; if (!vis) return;
    const k = inv(FLIP0 + i * FLIP_STEP, FLIP0 + i * FLIP_STEP + FLIP_D, t), side = l.x < 0 ? -1 : 1;
    const turn = -1.35 * (1 - E.outBack(k));
    l.mesh.position.set(l.x + side * part * (3.0 + 0.35 * Math.abs(l.x)), TITLE_Y + 0.25 * (1 - E.outC(k)), TITLE_Z + 0.35 * (1 - E.outC(k)) + part * 1.6);
    l.mesh.rotation.set(0, turn + side * part * 1.15, 0);
  });
}
function panelAt(t) {
  const n = clamp(Math.floor((t - TYPE0) / TYPE_STEP) + 1, 0, CODE.length);
  const typing = t >= TYPE0 && t < TYPE_END, blink = Math.floor((t - TYPE_END) / 0.25) % 2 === 0;
  const caret = t >= T_CODE + 0.05 && t < CLICK && (typing || t < TYPE0 || blink);
  const gone = t < POUR0 ? 0 : clamp(Math.floor((t - POUR0) / POUR_STEP) + 1, 0, CODE.length);
  const flash = t >= CLICK && t < POUR0 + 0.25 ? +(1 - inv(CLICK, POUR0 + 0.25, t)).toFixed(2) : 0;
  const ui = +(1 - inv(POST0 - 0.3, POST0 + 0.1, t)).toFixed(2);
  const sub = +E.ioQ(inv(SUB0, SUB1, t)).toFixed(3);
  const ln = +(1 - inv(POUR0, POUR0 + 0.25, t)).toFixed(2);
  paintPanel({ n: t < TYPE0 ? 0 : n, caret, gone, flash, ui, sub, ln });
  // the glass flashes at the click: its reflections get brighter for a moment
  panelMat.envMapIntensity = 1.15 + 1.6 * Math.exp(-Math.pow((t - CLICK - 0.06) / 0.09, 2));
}
const DROP_J = Array.from({ length: CODE.length * DROP_N }, (_, j) => { const r = K.rngOf('drop', j); return [r() - 0.5, r() - 0.5, r()]; });   // seeded jitter
function turnFx(t) {
  let sp = -9, si = 0;
  for (const [s0, d, I] of SWEEPS) { const k = inv(s0, s0 + d, t); if (k > 0 && k < 1) { sp = lerp(-PANEL.w / 2 - 1.4, PANEL.w / 2 + 1.6, E.ioQ(k)); si = I * Math.sin(Math.PI * k); } }
  sweep.material.uniforms.uP.value = sp; sweep.material.uniforms.uI.value = si; sweep.visible = si > 0.001;
  const target = new THREE.Vector3(0, BODY_Y * HS, HERO_Z);
  drops.forEach((d, j) => {
    const i = Math.floor(j / DROP_N), jj = j % DROP_N, [jx, jy, jt] = DROP_J[j];
    const t0 = POUR0 + i * POUR_STEP + jj * 0.035 + jt * 0.01, k = inv(t0, t0 + POUR_D, t);
    d.visible = t >= t0 && k < 1; if (!d.visible) return;
    const a = charWorld(i), c = new THREE.Vector3(a.x * 0.5 + jx * 0.25, (a.y + target.y) * 0.5 + 0.25 + jy * 0.2, FACE_Z + 1.0), p = E.inQ(k);
    const q = a.clone().multiplyScalar((1 - p) * (1 - p)).add(c.clone().multiplyScalar(2 * p * (1 - p))).add(target.clone().multiplyScalar(p * p));
    const v = c.clone().sub(a).multiplyScalar(2 * (1 - p)).add(target.clone().sub(c).multiplyScalar(2 * p)).normalize();
    d.position.copy(q); d.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), v);
    const st = 1 + 2.6 * p; d.scale.set(1 - 0.25 * p, st, 1 - 0.25 * p);
    dropMat[j].color.copy(lin(1.6, 2.6, 3.4)).lerp(lin(3.2, 1.1, 0.22), Math.min(1, p * 1.5));
  });
}
// ======================= decor: glass & chrome objects on the sides (outside the text and the hero) =======================
// Fixed places (never random). They turn slowly and their spin decays to ZERO before the poster's last 3 s (velocity ramps
// down linearly, so there is no visible stop). Glass decor never stands behind the panel or the hero (glass behind glass vanishes).
const DECO_STOP = T_POST + 0.2, DECO_D = 1.2;
const decoT = t => t < DECO_STOP ? t : t < DECO_STOP + DECO_D ? t - (t - DECO_STOP) ** 2 / (2 * DECO_D) : DECO_STOP + DECO_D / 2;
const DECO = [
  { m: new THREE.Mesh(new THREE.SphereGeometry(0.5, 64, 32), glass({ thickness: 1.0, attenuationColor: new THREE.Color('#d9ecff'), attenuationDistance: 2.5, dispersion: 0.35 })), p: [-3.6, 0.5, -3.0], spin: [0, 0, 0] },   // resting on the floor
  { m: new THREE.Mesh(new THREE.TorusGeometry(0.32, 0.065, 32, 128), CHROME), p: [3.8, 0.385, -3.3], r: [0, -0.4, 0], spin: [0, 0.3, 0] },   // standing; top < the opening's frame edge
  { m: new THREE.Mesh(new THREE.SphereGeometry(0.26, 64, 32), glass({ thickness: 0.5, attenuationColor: new THREE.Color('#e6f0ff'), attenuationDistance: 2.2, dispersion: 0.4 })), p: [3.0, 0.26, -1.6], spin: [0, 0, 0] },
  { m: new THREE.Mesh(new THREE.SphereGeometry(0.2, 48, 24), CHROME), p: [-2.75, 0.2, -1.6], spin: [0, 0, 0] },
];
DECO.forEach(o => scene.add(o.m));
function decoAt(t) {
  const u = decoT(t);
  DECO.forEach((o, i) => {
    const r = o.r || [0, 0, 0];
    o.m.position.set(o.p[0], o.p[1] + (o.bob ? o.bob * Math.sin(u * 1.1 + i) : 0), o.p[2]);
    o.m.rotation.set(r[0] + o.spin[0] * u, r[1] + o.spin[1] * u, r[2] + o.spin[2] * u);
  });
}
const HOTC = [[0, [0, 0, 0]], [0.25, [0.5, 0.05, 0.005]], [0.55, [1.0, 0.25, 0.03]], [0.8, [1.0, 0.48, 0.10]], [1.0, [1.0, 0.68, 0.30]]];
function hotColor(k) { for (let i = 1; i < HOTC.length; i++) if (k <= HOTC[i][0]) { const [a, ca] = HOTC[i - 1], [b, cb] = HOTC[i], u = (k - a) / (b - a); return lin(lerp(ca[0], cb[0], u), lerp(ca[1], cb[1], u), lerp(ca[2], cb[2], u)); } return lin(...HOTC[HOTC.length - 1][1]); }
const pop = (t, t0, d = 0.25) => E.outBack(inv(t0, t0 + d, t));
// idle sway fades out BEFORE the poster (a hard `t < T_POST` step made a 1-degree pop at 7.0 s)
const IDLE = t => 1 - E.ioQ(inv(T_POST - 0.5, T_POST, t));
function setVis(o, k) { o.visible = k > 0.001; if (o.visible) o.scale.setScalar(Math.max(0.001, k)); }
function heroAt(t) {
  const born = t >= GOB0;
  heroG.visible = born; shadowM.visible = false;
  FU.uGlowCol.value.setRGB(0, 0, 0);
  if (!born) return;
  // inflate with a decaying wobble, then a soft idle; the body leans into the wave
  const kI = inv(GOB0, GOB1, t), s = lerp(0.14, 1, E.outBack(kI));
  const w = 0.10 * Math.sin((t - GOB0) * 24) * Math.exp(-4.2 * (t - GOB0));
  body.scale.set(s * (1 + w), s * (1 - w), s * (1 + w));
  const waveK = inv(RAISE0, RAISE1, t) * (1 - inv(WAVE1, SETTLE1, t)), ph = (t - RAISE1) * Math.PI * 2 * 2.5;
  body.rotation.set(0, -0.10 + 0.06 * Math.sin(t * 1.3) * IDLE(t), -0.05 * waveK * (0.6 + 0.4 * Math.sin(ph)));
  // hot -> cool: emissive temperature ramp, transmission up, toga frosts over (every value set every frame)
  const kHot = Math.pow(1 - inv(HOT0, HOT1, t), 1.8), kT = sstep(TRANS0, TRANS1, t), kF = sstep(FROST0, FROST1, t);
  const hc = hotColor(kHot), ei = 2.3 * Math.pow(kHot, 1.15);
  for (const m of [bodyMat, togaMat]) {
    m.emissive.copy(hc).multiplyScalar(ei); m.emissiveIntensity = 1;
    if (m === togaMat) m.emissive.add(FROST_GLOW.clone().multiplyScalar(kF));   // frosted glass scatters a little light
    m.transmission = 1;                                 // glass all the way: hot glass is glowing GLASS (round 2: an opaque orange egg)
    m.attenuationColor.copy(m === togaMat ? TOGA_ATT : BODY_ATT).lerp(lin(1.0, 0.6, 0.32), Math.pow(kHot, 1.1));
  }
  togaMat.roughness = lerp(0.06, 0.34, kF);
  FU.uGlowCol.value.copy(hc).multiplyScalar(0.55 * ei);
  FU.uGlowPos.value.set(0, HERO_Z);
  shadowM.visible = true; shadowM.material.opacity = 0.75 * kT;
  // parts pop in after the glass has cooled enough to hold them
  eyes.forEach((e, i) => {
    const k = pop(t, EYES0 + i * 0.05, 0.28), blink = 1 - 0.85 * Math.exp(-Math.pow((t - (RAISE0 + 0.62)) / 0.05, 2));
    setVis(e.g, k); e.yolk.scale.set(1, blink, 1);
    const look = t < RAISE0 ? new THREE.Vector3(0.0, 0.35, 1) : new THREE.Vector3(0.1 * -e.side, 0.08, 1);
    e.pupil.position.copy(look.normalize().multiplyScalar(YOLK_R * 0.93)); e.pupil.visible = blink > 0.5;
  });
  const gk = inv(GLASS0, GLASS1, t), ge = E.outBack(gk);
  glasses.visible = t >= GLASS0;
  glasses.position.set(0, (1 - ge) * 0.9, (1 - ge) * 0.8); glasses.rotation.set((1 - ge) * -1.1, (1 - E.outC(gk)) * Math.PI * 2, 0);
  const browUp = t < RAISE0 ? 0.035 : 0.012;
  brows.forEach(b => { const k = pop(t, GLASS1, 0.2); setVis(b.m, k); b.m.position.set(b.side * EYE_X, EYE_Y + 0.235 + browUp, surfZ(EYE_X, EYE_Y + 0.235) + 0.03); b.m.rotation.set(0, b.side * 0.3, -b.side * 0.12); });
  setVis(mouth, pop(t, GLASS1 + 0.04, 0.22));
  setVis(band, pop(t, LAUREL0 - 0.05, 0.2));
  leaves.forEach((m, j) => setVis(m, pop(t, LAUREL0 + j * LAUREL_STEP, 0.2)));
  setVis(olive, pop(t, LAUREL0 + leaves.length * LAUREL_STEP, 0.2));
  setVis(trim, pop(t, TRIM0, 0.22)); trim.rotation.x = Math.PI / 2;
  setVis(badge, pop(t, TRIM0 + 0.06, 0.22));
  legs.forEach(g => setVis(g, pop(t, LEGS0, 0.22)));
  // arms: rest -> raise -> wave (2.5 cycles) -> final «presenting» pose held through the poster
  const ak = pop(t, ARMS0, 0.24);
  setVis(armR.sh, ak); setVis(armL.sh, ak);
  const up = E.ioQ(inv(RAISE0, RAISE1, t)), wv = inv(RAISE1, RAISE1 + 0.12, t) * (1 - E.ioQ(inv(WAVE1 - 0.05, SETTLE1, t)));
  const shR = lerp(-1.15, 0.95, up) + 0.16 * Math.sin(ph) * wv - 0.2 * E.ioQ(inv(WAVE1, SETTLE1, t));
  const elR = lerp(0.35, 0.55, up) + 0.5 * Math.sin(ph + 0.6) * wv;
  armR.sh.rotation.set(0, -0.25, shR); armR.el.rotation.z = elR;
  spatula.rotation.set(0, 0, -(shR + elR) + 0.25 * Math.sin(ph + 1.2) * wv - 0.12);
  const shL = -1.05 + 0.04 * Math.sin(t * 2.1) * IDLE(t), elL = 0.55;
  armL.sh.rotation.set(0, -0.25, shL); armL.el.rotation.z = elL; scroll.rotation.set(0, 0, -(shL + elL) - 0.1);
}
function posterAt(t) {
  POSTER.letters.forEach((l, i) => {
    const t0 = POST0 + i * POST_STEP, k = inv(t0, t0 + POST_D, t);
    l.mesh.visible = k > 0; if (!l.mesh.visible) return;
    // the same move as the opening title: each letter turns to face us (catching the light wall as it passes it)
    l.mesh.position.set(l.x, POST_Y + 0.22 * (1 - E.outC(k)), POST_Z + 0.3 * (1 - E.outC(k)));
    l.mesh.rotation.set(0, -1.45 * (1 - E.outBack(k)), 0);
    l.mesh.scale.setScalar(Math.max(0.001, lerp(0.35, 1, E.outC(Math.min(1, k * 1.6)))));
  });
}
const STARS = [[1.30, () => TITLE.letters[0].mesh, [-0.18, 0.5, 0.15], 0.55], [GLASS1, () => glasses, [-EYE_X - 0.12, EYE_Y + 0.13, ringZ + 0.05], 0.5],
  [LAUREL0 + 0.32, () => laurel, (p => [p.x, p.y + 0.1, p.z])(laurelPt(0)), 0.45], [T_POST - 0.05, () => POSTER.letters[7].mesh, [0.12, 0.5, 0.15], 0.6]];
function starsAt(t) {
  stars.forEach(s => (s.visible = false));
  STARS.forEach(([t0, obj, off, size], i) => {
    const k = inv(t0, t0 + 0.42, t); if (k <= 0 || k >= 1) return;
    const o = obj(); if (!o.visible) return;
    const s = stars[i]; o.updateWorldMatrix(true, false);
    s.position.copy(new THREE.Vector3(...off).applyMatrix4(o.matrixWorld)); s.visible = true;
    const a = Math.sin(Math.PI * k); s.scale.setScalar(size * a); s.material.rotation = 0.6 * k; s.material.opacity = a;
  });
}

// ======================= sound cue sheet (same constants as the picture; 1/24 grid: full frame rate) =======================
const CUES = []; window.CUES = CUES;
const cue = (t, k, g = 1, extra) => { if (t >= 0 && t < DUR) CUES.push(Object.assign({ t: +(Math.ceil(t * TIMING.fps - 1e-6) / TIMING.fps).toFixed(3), k, g }, extra || {})); };
{
  const PENTA = [1047, 1175, 1319, 1568, 1760, 2093, 2349, 2637, 3136, 3520, 4186, 4699];
  cue(0, 'swell', 0.8);
  TITLE.letters.forEach((l, i) => cue(FLIP0 + i * FLIP_STEP + FLIP_D * 0.42, 'tink', 0.32, { p: PENTA[i % PENTA.length] }));
  cue(1.30, 'shine', 0.45);
  cue(PART0, 'whoosh', 0.7);
  for (let i = 0; i < CODE.length; i++) cue(TYPE0 + i * TYPE_STEP, 'key', 0.55);
  cue(CLICK, 'click', 1.0); cue(CLICK, 'sub', 0.8); cue(CLICK + 0.03, 'shine', 0.55);
  cue(POUR0, 'pour', 0.75);
  cue(GOB0, 'molten', 0.85);
  cue(HOT0, 'hiss', 0.5); [0.12, 0.27, 0.41, 0.58].forEach((d, i) => cue(HOT0 + d, 'ping', 0.28, { p: [3520, 4186, 3136, 4699][i] }));
  cue(EYES0, 'pop', 0.4); cue(GLASS1, 'ting', 0.8); cue(ARMS0, 'pop', 0.3);
  cue(LAUREL0, 'sparkle', 0.45);
  for (let h = 0; h < 5; h++) cue(RAISE1 + 0.1 + h * 0.2, 'swish', 0.28);
  POSTER.letters.forEach((l, i) => cue(POST0 + i * POST_STEP + POST_D * 0.55, 'tink', 0.26, { p: PENTA[(11 - i + 12) % 12] }));
  cue(SUB0, 'shine', 0.4);
  cue(T_POST - 0.04, 'chime', 0.9); cue(T_POST, 'sparkle', 0.35);
  CUES.sort((a, b) => a.t - b.t);
}

// ======================= render entry point =======================
window.renderAt = function (t) {
  frameNo++;
  camAt(t);
  scene.environmentRotation.set(0, pchip(ENVK, t)[0], 0);
  titleAt(t); panelAt(t); turnFx(t); heroAt(t); posterAt(t); decoAt(t); starsAt(t);
  composer.render();
};
window.renderAt(window.__hfThreeTime || 0);
window.__ready = true;
