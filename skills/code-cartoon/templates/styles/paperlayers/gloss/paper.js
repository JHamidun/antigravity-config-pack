// paper.js — «Бумажная диорама», the 10 s style test of code-cartoon (16:9, 24 fps, smooth: the camera moves through real
// depth, so the picture changes every frame; cues sit on the 1/24 grid).
// Story: a night paper diorama (navy card, moon, stars on threads, night clouds), the title pops up letter by letter (pop-up
// hinges) -> a paper sign rises from the floor fold, hero.wave() lands char by char (each char drops onto the card, its
// shadow tightens) -> TURN (Enter): the sign and the title fold down, the night card is yanked up on its pull-tab with its
// moon, stars and clouds, the light turns warm, the day spread pops up front-to-back (flowers, hills — parallel floor folds),
// the sun rises on a slide, the puppet springs up from behind the grass -> it waves on its split pins -> poster:
// «Бумажная диорама» pops up, the ribbon unfolds. A depth-of-field + vignette pass makes it read as a lamp-lit model.
// Rules: every value is a pure function of t (renderAt keeps no state; still.py --det checks it); no Math.random; events
// and their cues come from the same constants; nothing moves after 7.0 s.
import * as THREE from 'three';
import { TTFLoader } from 'three/addons/loaders/TTFLoader.js';
import { Font } from 'three/addons/loaders/FontLoader.js';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';
import * as P from './paper_engine.js';
import { buildHero } from './paper_hero.js';

// ---------------- fonts first (canvas print uses them; glyph outlines come from the TTF files) ----------------
const PROF = [['start', performance.now()]], mark = n => PROF.push([n, performance.now()]);   // setup phases (?stats=1 prints)
await document.fonts.ready;
await Promise.all(['CodeB', 'Sans', 'SansM'].map(f => document.fonts.load(`40px '${f}'`, 'АБВабв{}#>')
  .then(l => { if (!l.length) console.error(`font not loaded: ${f} (check ../fonts/)`); })
  .catch(() => console.error(`font not loaded: ${f} (check ../fonts/)`))));
const ttf = new TTFLoader();
const FONT_SANS = new Font(await ttf.loadAsync('../fonts/Manrope-ExtraBold.ttf'));
const FONT_CODE = new Font(await ttf.loadAsync('../fonts/JetBrainsMono-Bold.ttf'));

mark('fonts');
const { clamp, lerp, inv, E } = K;
const DEG = Math.PI / 180;
const TURN = TIMING.turn.t, POSTER = K.scene('s4_poster').start, DUR = TIMING.duration;
const F = -7.5;                                   // the floor line of the spread (below the frame at every depth)
const FOV = 36;
const R4 = (x, y, w, h) => [[x, y], [x + w, y], [x + w, y + h], [x, y + h]];
const circle = (cx, cy, r, n = 96) => { const o = []; for (let i = 0; i < n; i++) { const a = i / n * Math.PI * 2; o.push([cx + Math.cos(a) * r, cy + Math.sin(a) * r]); } return o; };
const QD = window.QS || new URLSearchParams();   // debug switches: ?nodof=1 ?novig=1

// ---------------- cue sheet: on the 1/24 grid (the picture changes every frame) ----------------
const CUES = []; window.CUES = CUES;
const cue = (t, k, g = 1, extra) => { if (t < 0 || t > DUR - 0.05) return; CUES.push(Object.assign({ t: +(Math.ceil(t * 24 - 1e-6) / 24).toFixed(4), k, g }, extra || {})); };

// ---------------- renderer, PCSS shadows, camera, lights ----------------
const cv = document.getElementById('cv');
const renderer = new THREE.WebGLRenderer({ canvas: cv, antialias: false, preserveDrawingBuffer: true, powerPreference: 'high-performance' });
renderer.setPixelRatio(1); renderer.setSize(CW, CH, false);
renderer.toneMapping = THREE.NeutralToneMapping; renderer.toneMappingExposure = 1.0;
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.PCFShadowMap;
const MAP = 6144, SW = 38, SNEAR = 5, SFAR = 92;
P.installPCSS({ D: SFAR - SNEAR, W: SW, tanTheta: Math.tan(6.0 * DEG), mapSize: MAP, searchGap: 4.0, maxPen: 0.55 });
const scene = new THREE.Scene(); scene.background = new THREE.Color('#1B2647');
const camera = new THREE.PerspectiveCamera(FOV, CW / CH, 0.5, 120);
const pmrem = new THREE.PMREMGenerator(renderer);
const ENV = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;   // only metals (gold foil, brass pins, spatula) use it

const LDIR = new THREE.Vector3(0.35, -0.45, -0.82).normalize();     // from the light into the box: shadows fall down-right
const LT = new THREE.Vector3(0, 0, -3);
const key = new THREE.DirectionalLight('#FFFFFF', 2.5);
key.castShadow = true; key.shadow.mapSize.set(MAP, MAP); key.shadow.bias = -0.00012; key.shadow.normalBias = 0.008;
key.shadow.intensity = 0.62;                       // paper shadows are soft and never black: the room fills them
key.position.copy(LT).addScaledVector(LDIR, -50); key.target.position.copy(LT);
Object.assign(key.shadow.camera, { left: -SW / 2, right: SW / 2, top: SW / 2, bottom: -SW / 2, near: SNEAR, far: SFAR });
key.shadow.camera.updateProjectionMatrix();
scene.add(key, key.target);
const hemi = new THREE.HemisphereLight('#FFFFFF', '#555555', 0.8); scene.add(hemi);
const LIGHT = {                                    // night (before the turn) -> day (after)
  night: { key: new THREE.Color('#B9CAF5'), keyI: 2.35, sky: new THREE.Color('#8196CF'), gnd: new THREE.Color('#252B45'), hemiI: 1.05 },
  day: { key: new THREE.Color('#FFE7C6'), keyI: 2.6, sky: new THREE.Color('#FFF3E0'), gnd: new THREE.Color('#9A7A5A'), hemiI: 1.1 },
};

// ---------------- post: depth of field (thin-lens CoC, single-pass gather) + vignette, then tone mapping ----------------
const rt = new THREE.WebGLRenderTarget(CW, CH, { type: THREE.HalfFloatType, samples: 4, depthTexture: new THREE.DepthTexture(CW, CH) });
const postMat = new THREE.ShaderMaterial({
  uniforms: {
    tColor: { value: rt.texture }, tDepth: { value: rt.depthTexture }, uNear: { value: camera.near }, uFar: { value: camera.far },
    uFocus: { value: 16 }, uScale: { value: 26 }, uMax: { value: QD.get('nodof') ? 0.0 : 8.5 }, uPx: { value: new THREE.Vector2(1 / CW, 1 / CH) },
    uVig: { value: QD.get('novig') ? 0.0 : 0.3 }, uAspect: { value: CW / CH },
  },
  vertexShader: 'varying vec2 vUv; void main() { vUv = uv; gl_Position = vec4( position.xy, 0.0, 1.0 ); }',
  fragmentShader: `
    #include <packing>
    uniform sampler2D tColor; uniform sampler2D tDepth;
    uniform float uNear, uFar, uFocus, uScale, uMax, uVig, uAspect; uniform vec2 uPx;
    varying vec2 vUv;
    float distAt( vec2 uv ) { return - perspectiveDepthToViewZ( textureLod( tDepth, uv, 0.0 ).r, uNear, uFar ); }
    float cocAt( float d ) { return abs( clamp( ( 1.0 / uFocus - 1.0 / d ) * uScale, -1.0, 1.0 ) ) * uMax; }
    void main() {
      float cd = distAt( vUv ), cs = cocAt( cd );
      vec3 col = textureLod( tColor, vUv, 0.0 ).rgb; float tot = 1.0;
      float r = 0.5, ang = 0.0;
      for ( int i = 0; i < 300; i ++ ) {              // golden-angle spiral; a sample counts if its own blur reaches here
        if ( r >= uMax ) break;
        vec2 tc = vUv + vec2( cos( ang ), sin( ang ) ) * uPx * r;
        vec3 sc = textureLod( tColor, tc, 0.0 ).rgb;
        float sd = distAt( tc ), ss = cocAt( sd );
        if ( sd > cd ) ss = clamp( ss, 0.0, cs * 2.0 );   // what is behind cannot blur over a sharper pixel in front
        float m = smoothstep( r - 0.5, r + 0.5, ss );
        col += mix( col / tot, sc, m ); tot += 1.0;
        ang += 2.39996323; r += 0.5 / r;
      }
      col /= tot;
      vec2 q = ( vUv - 0.5 ) * vec2( uAspect, 1.0 );
      col *= 1.0 - uVig * smoothstep( 0.42, 1.25, length( q ) * 1.18 );
      gl_FragColor = vec4( col, 1.0 );
      #include <tonemapping_fragment>
      #include <colorspace_fragment>
    }`,
  toneMapped: true, depthTest: false, depthWrite: false,
});
const postScene = new THREE.Scene(), postCam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
const quad = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), postMat); quad.frustumCulled = false; postScene.add(quad);

// ---------------- helpers ----------------
const add = (o, parent = scene) => { parent.add(o); return o; };
const grp = (x = 0, y = 0, z = 0, parent = scene) => { const g = new THREE.Group(); g.position.set(x, y, z); parent.add(g); return g; };
// glyph cards: per-letter shapes from the TTF (y up, baseline 0); capRatio measured on «H»
const shapesOf = (font, ch, size) => font.generateShapes(ch, size);
const bboxShapes = sh => { const pts = []; sh.forEach(s => s.getPoints(6).forEach(p => pts.push([p.x, p.y]))); return pts; };
const capRatio = font => { const b = bboxShapes(shapesOf(font, 'H', 1)); let y0 = 1e9, y1 = -1e9; b.forEach(p => { y0 = Math.min(y0, p[1]); y1 = Math.max(y1, p[1]); }); return y1 - y0; };
const CAP_SANS = capRatio(FONT_SANS), CAP_CODE = capRatio(FONT_CODE);
const adv = (font, ch, size) => { const g = font.data.glyphs[ch] || font.data.glyphs['?']; return g.ha * size / font.data.resolution; };
// a word of cut letters: [{ ch, g (pivot group at the baseline centre), x0 (left edge), w }]
function letterRow(font, text, cap, o) {
  const size = cap / (font === FONT_CODE ? CAP_CODE : CAP_SANS), track = o.track || 0;
  const chars = Array.from(text), widths = chars.map(c => adv(font, c, size) + track);
  const total = widths.reduce((a, b) => a + b, 0) - track;
  let x = o.align === 'left' ? o.x : o.x - total / 2;
  const out = [];
  chars.forEach((ch, i) => {
    const w = widths[i] - track;
    if (ch !== ' ') {
      const sh = shapesOf(font, ch, size);
      const m = P.piece({ shapes: sh, pts: bboxShapes(sh), color: o.colors ? o.colors(i, ch) : o.color, depth: o.depth || 0.05, res: o.res || 110,
        tile: 2.0, curveSegments: 10, seed: text + i, bump: 0.7, edge: o.edge, bevel: o.bevel });
      const g = grp(x + w / 2, o.y, o.z, o.parent || scene);
      m.position.x = -w / 2; g.add(m);
      out.push({ ch, g, m, x0: x, w });
    }
    x += widths[i];
  });
  return { letters: out, total, size };
}
// monotone cubic Hermite through keys (Fritsch–Carlson), end tangent forced to 0 (the camera stops at the last key)
function pchip(ts, vs) {
  const n = ts.length, d = [], m = new Array(n).fill(0);
  for (let i = 0; i < n - 1; i++) d.push((vs[i + 1] - vs[i]) / (ts[i + 1] - ts[i]));
  m[0] = d[0];
  for (let i = 1; i < n - 1; i++) m[i] = d[i - 1] * d[i] <= 0 ? 0 : (3 * (ts[i + 1] - ts[i - 1])) / ((2 * ts[i + 1] - ts[i] - ts[i - 1]) / d[i - 1] + (ts[i + 1] + ts[i] - 2 * ts[i - 1]) / d[i]);
  m[n - 1] = 0;
  return t => {
    if (t <= ts[0]) return vs[0] + m[0] * (t - ts[0]);
    if (t >= ts[n - 1]) return vs[n - 1];
    let i = 0; while (t > ts[i + 1]) i++;
    const h = ts[i + 1] - ts[i], s = (t - ts[i]) / h, s2 = s * s, s3 = s2 * s;
    return (2 * s3 - 3 * s2 + 1) * vs[i] + (s3 - 2 * s2 + s) * h * m[i] + (-2 * s3 + 3 * s2) * vs[i + 1] + (s3 - s2) * h * m[i + 1];
  };
}
// the moment a popRise drive crosses 0 (the «snap» of the paper locking upright)
const crossAt = (t0, d, ov) => t0 + d * (1 - Math.pow(ov / (1 + ov), 1 / 3));

// ======================================================================================================================
// THE BOX: day sky with day clouds and the sun on a slide; the night card on a pull-tab carries moon, stars, night clouds
// ======================================================================================================================
const sky = add(P.piece({ pts: R4(-26, F + 0.05, 52, 20), color: '#F4CFA2', res: 34, tile: 3.4, depth: 0.04, bump: 0.5, seed: 'sky',
  print: (x, T) => {                               // gradient-printed card: deeper apricot at the top, pale toward the horizon
    const g = x.createLinearGradient(0, T.py(11), 0, T.py(-3));
    g.addColorStop(0, 'rgba(222,142,88,0.38)'); g.addColorStop(0.55, 'rgba(244,207,162,0)'); g.addColorStop(1, 'rgba(255,243,222,0.5)');
    x.fillStyle = g; x.fillRect(0, 0, T.W, T.H);
  } }));
sky.position.z = -9.0;
const cloudPiece = (w, h, lobes, seed, color = '#F7F2E7') => {
  const pts = P.deckle(P.cloudShape(w, h, lobes, 'c' + seed), { seed: 'cl' + seed, step: 0.02, octaves: [[0.035, 0.7], [0.016, 0.2], [0.006, 0.05]], biteEvery: 1.2 });
  return P.piece({ pts, color, res: 80, depth: 0.03, seed: 'cloud' + seed, rim: { color: '#FFFFFF', w: 2.2, fib: 0.55 }, edge: '#FFFFFF' });
};
// day clouds sit close to the sky card (small gaps -> short soft shadows), drifting slowly on tracks (stop at 6.9 s)
const DAYCLOUDS = [[-3.6, 6.3, -8.45, 4.2, 1.35, 6, 0.10], [5.2, 5.4, -8.6, 3.6, 1.15, 5, -0.09], [11.2, 6.6, -8.35, 4.4, 1.4, 6, 0.08],
  [-13.5, 3.7, -8.55, 4.0, 1.25, 5, -0.07], [1.0, 8.4, -8.7, 3.2, 1.0, 4, 0.06]].map(([x, y, z, w, h, lobes, v], i) => {
  const m = add(cloudPiece(w, h, lobes, 'd' + i)); m.position.set(x, y, z); return { m, x, v };
});
const drift = t => { const T = 6.9, u = Math.min(t, T); return u - u * u / (2 * T); };   // velocity 1 -> 0 at 6.9 s

// sun: disc + two layered ray wheels (a volvelle that turns slowly), on one slide, upper left (the key light comes from there)
const SUN = { x: -9.5, y: 5.5, z: -8.0, t0: TURN + 0.32, t1: TURN + 0.95 };
const sunG = grp(SUN.x, -7.0, 0);
const rays = (n, rin, rout, phase) => { const o = []; for (let i = 0; i < 2 * n; i++) { const a = phase + i * Math.PI / n, r = i % 2 ? rin : rout; o.push([Math.cos(a) * r, Math.sin(a) * r]); } return o; };
const sunDisc = add(P.piece({ pts: circle(0, 0, 1.2), color: '#F6B23A', res: 100, depth: 0.04, seed: 'sun', edge: '#FFD27A',
  print: (x, T) => { const g = x.createRadialGradient(T.px(-0.35), T.py(0.35), 0, T.px(0), T.py(0), 1.3 * T.s); g.addColorStop(0, 'rgba(255,236,170,0.55)'); g.addColorStop(1, 'rgba(255,236,170,0)'); x.fillStyle = g; x.fillRect(0, 0, T.W, T.H); } }), sunG);
sunDisc.position.z = SUN.z;
const ray1 = add(P.piece({ pts: rays(14, 1.14, 2.05, 0), color: '#F7CB5C', res: 80, depth: 0.03, seed: 'ray1', edge: '#FFE29A' }), sunG); ray1.position.z = SUN.z - 0.1;
const ray2 = add(P.piece({ pts: rays(14, 1.1, 1.78, Math.PI / 14), color: '#EE8C3C', res: 80, depth: 0.03, seed: 'ray2', edge: '#FFB877' }), sunG); ray2.position.z = SUN.z - 0.2;

// night card on a pull-tab: navy with printed stars, a cut crescent moon, five paper stars on threads, two night clouds
const nightG = grp(0, 0, 0);
const night = add(P.piece({ pts: R4(-18, F + 0.05, 36, 18.6), color: '#2C4680', res: 46, tile: 3.0, depth: 0.04, seed: 'night', bump: 0.55, edge: '#46609A',
  print: (x, T) => {
    const gr = x.createLinearGradient(0, T.py(11), 0, T.py(-3));      // deeper at the top
    gr.addColorStop(0, 'rgba(8,14,44,0.42)'); gr.addColorStop(0.6, 'rgba(8,14,44,0)'); gr.addColorStop(1, 'rgba(90,120,190,0.22)');
    x.fillStyle = gr; x.fillRect(0, 0, T.W, T.H);
    const r = K.rngOf('nightstars'), S = [];
    for (let i = 0; i < 130; i++) S.push([r(), r(), r(), r()]);
    for (const [a, b, c, d] of S) {
      const px = -17 + a * 34, py = -3 + b * 13.2;
      if (Math.hypot(px + 7.4, py - 5.5) < 1.5) continue;
      x.globalAlpha = 0.45 + d * 0.5; x.fillStyle = c > 0.8 ? '#FFFFFF' : '#F2E3A6';
      x.beginPath(); x.arc(T.px(px), T.py(py), (0.018 + c * 0.04) * T.s, 0, Math.PI * 2); x.fill();
    }
    x.globalAlpha = 1;
  } }), nightG);
night.position.z = -6.5;
function crescent(R, r, cx, cy) {                 // outer circle R at 0 minus inner circle r at (cx, cy)
  const dc = Math.hypot(cx, cy), th = Math.atan2(cy, cx), dl = Math.acos((R * R + dc * dc - r * r) / (2 * R * dc));
  const o = [], n = 70;
  for (let i = 0; i <= n; i++) { const a = th + dl + (2 * Math.PI - 2 * dl) * i / n; o.push([Math.cos(a) * R, Math.sin(a) * R]); }
  const t1 = o[o.length - 1], t0 = o[0];
  const b0 = Math.atan2(t1[1] - cy, t1[0] - cx), b1 = Math.atan2(t0[1] - cy, t0[0] - cx);
  const mid = Math.atan2(-cy, -cx), nrm = a => ((a % (2 * Math.PI)) + 2 * Math.PI) % (2 * Math.PI);
  let span = nrm(b1 - b0); if (!(nrm(mid - b0) < span)) span -= 2 * Math.PI;
  for (let i = 1; i < n; i++) { const a = b0 + span * i / n; o.push([cx + Math.cos(a) * r, cy + Math.sin(a) * r]); }
  return o;
}
const moon = add(P.piece({ pts: crescent(0.98, 0.86, 0.44, 0.26), color: '#F2E2A2', res: 120, depth: 0.035, seed: 'moon', edge: '#FFF2C4' }), nightG);
moon.position.set(-7.4, 5.5, -6.36);
const NIGHTCLOUDS = [[-8.7, 2.1, -6.15, 3.6, 1.15, 5], [9.4, 5.2, -6.05, 4.2, 1.35, 6], [3.2, 7.3, -6.3, 3.0, 0.95, 4]].map(([x, y, z, w, h, lobes], i) => {
  const m = add(cloudPiece(w, h, lobes, 'n' + i, '#EEF0F5'), nightG); m.position.set(x, y, z); return { m, x, v: [0.1, -0.12, 0.08][i] };
});
// night hills: a dark silhouette layer with a little village whose windows glow (backlit cut-outs); folds back on Enter
const NIGHT_HILLS = (() => {
  const g = grp(0, F, -4.3);
  const crest = P.crestOf([[-19, -3.0], [-13, -2.15], [-8, -2.95], [-3, -2.05], [2, -2.75], [7, -1.95], [12, -2.65], [19, -2.2]].map(([x, y]) => [x, y - F]), 16);
  const pts = P.deckle(P.hillShape(crest, 0), { seed: 'nighthills', step: 0.03, octaves: [[0.04, 1.0], [0.018, 0.28], [0.007, 0.08]], mask: p => clamp((p[1] - 0.6) / 0.5) });
  g.add(P.piece({ pts, color: '#21405C', res: 60, tile: 2.6, depth: 0.04, seed: 'nighthills', rim: { color: '#557BA0', w: 1.8, fib: 0.5 }, bump: 0.7, edge: '#557BA0' }));
  const winMat = new THREE.MeshBasicMaterial({ color: '#FFD46A' });
  [[-10.6, -2.55, 0.62, 1], [-3.4, -2.2, 0.5, 2], [4.0, -2.5, 0.58, 1], [10.6, -2.45, 0.66, 2]].forEach(([hx, hy, s, nw], i) => {
    const hg = grp(hx, hy - F, 0.06, g);
    const body = R4(-0.5 * s, -0.25, 1.0 * s, 0.82 * s + 0.25), roof = [[-0.64 * s, 0.82 * s], [0.64 * s, 0.82 * s], [0, 1.38 * s]];
    hg.add(P.piece({ shapes: [P.shapeOf(body), P.shapeOf(roof)], pts: body.concat(roof), color: '#18304A', res: 140, depth: 0.03, seed: 'house' + i, edge: '#3D5E80' }));
    for (let k = 0; k < nw; k++) {
      const w = new THREE.Mesh(new THREE.PlaneGeometry(0.17 * s, 0.2 * s), winMat);
      w.position.set((nw === 1 ? 0 : (k ? 0.22 : -0.22)) * s, 0.36 * s, 0.002); hg.add(w);
    }
  });
  return g;
})();
const STARS = [[-8.7, 4.0, -5.9, 0.36], [-6.0, 6.8, -3.6, 0.42], [6.5, 6.9, -3.3, 0.40], [8.9, 3.4, -5.8, 0.34], [0.9, 7.7, -4.3, 0.30]].map(([x, y, z, R], i) => {
  const top = 10.5, pivot = grp(x, top, z, nightG);
  const len = top - y - R;
  const thread = new THREE.Mesh(new THREE.CylinderGeometry(0.009, 0.009, len, 6), new THREE.MeshStandardMaterial({ color: '#EDE6D6', roughness: 0.8 }));
  thread.position.y = -len / 2; thread.castShadow = true; pivot.add(thread);
  const spin = grp(0, -len - R, 0, pivot);
  const st = P.piece({ pts: P.starShape(R, 0.46), color: '#F4CF5E', res: 160, depth: 0.035, seed: 'star' + i, edge: '#FFE7A0' });
  st.position.z = 0.0175; spin.add(st);
  return { pivot, spin, ph: i * 1.7, ph2: i * 2.3 + 0.5, f: 0.17 + i * 0.023 };
});

mark('box+night');
// ======================================================================================================================
// THE SPREAD: floor-fold landscape layers (parallel folds: hinged on the floor line, they rise together and never cut
// through each other because the front layer always leads), trees ride their layer, flowers V-fold open
// ======================================================================================================================
function hill(name, z, ctrl, color, rim, trees) {
  const g = grp(0, F, z);
  const crest = P.crestOf(ctrl.map(([x, y]) => [x, y - F]), 16);
  const pts = P.deckle(P.hillShape(crest, 0), { seed: name, step: 0.03, octaves: [[0.045, 1.0], [0.02, 0.28], [0.008, 0.08], [0.0035, 0.03]],
    mask: p => clamp((p[1] - 0.6) / 0.5) });
  g.add(P.piece({ pts, color, res: 64, tile: 2.6, depth: 0.04, seed: name, rim: { color: rim, w: 2.0, fib: 0.5 }, bump: 0.8, edge: rim }));
  (trees || []).forEach(([tx, ty, kind, s, col], i) => {
    const tg = grp(tx, ty - F, 0.07, g);
    if (kind === 'pine') {
      const tri = []; for (let k = 0; k < 3; k++) { const w = (1.0 - k * 0.24) * s, y0 = (0.55 + k * 0.62) * s; tri.push([[-w, y0], [w, y0], [0, y0 + 1.05 * s]]); }
      tg.add(P.piece({ shapes: tri.map(t => P.shapeOf(t)), pts: tri.flat(), color: col, res: 90, depth: 0.03, seed: name + 'pine' + i, edge: P.hexMix(col, '#FFFFFF', 0.35) }));
      const tr = P.piece({ pts: R4(-0.09 * s, -0.4, 0.18 * s, 1.1 * s), color: '#6B4A2E', res: 90, depth: 0.03, seed: name + 'tr' + i });
      tr.position.z = -0.035; tg.add(tr);
    } else {
      const crown = P.deckle(P.cloudShape(1.9 * s, 1.5 * s, 4, name + 'cr' + i).map(([x, y]) => [x * 0.75, y + 1.2 * s]), { seed: name + 'crn' + i, step: 0.02, octaves: [[0.02, 0.5], [0.008, 0.12]], biteEvery: 5 });
      tg.add(P.piece({ pts: crown, color: col, res: 90, depth: 0.03, seed: name + 'crown' + i, edge: P.hexMix(col, '#FFFFFF', 0.35) }));
      const tr = P.piece({ pts: R4(-0.1 * s, -0.4, 0.2 * s, 1.25 * s), color: '#6B4A2E', res: 90, depth: 0.03, seed: name + 'trk' + i });
      tr.position.z = -0.035; tg.add(tr);
    }
  });
  return g;
}
const HILLS = [
  { name: 'far', g: hill('far', -3.0, [[-19, -1.9], [-14, -1.05], [-9, -1.7], [-4.5, -0.85], [0.5, -1.45], [5, -0.7], [9.5, -1.35], [14, -0.9], [19, -1.6]], '#A8C38D', '#DDE9CF',
    [[-13.2, -1.35, 'round', 0.55, '#86A86F'], [12.8, -1.05, 'pine', 0.55, '#7E9F66']]), t0: TURN + 0.11, d: 0.40 },
  { name: 'mid', g: hill('mid', -2.0, [[-19, -2.5], [-13, -1.75], [-7.5, -2.55], [-2.5, -1.65], [2.5, -2.45], [7.5, -1.55], [12.5, -2.35], [19, -1.85]], '#77A764', '#CBE2B9',
    [[-9.4, -2.3, 'pine', 0.7, '#5B8E4C'], [10.4, -1.7, 'round', 0.7, '#5E9150']]), t0: TURN + 0.06, d: 0.38 },
  { name: 'near', g: hill('near', -1.0, [[-19, -3.15], [-11.5, -2.35], [-5.5, -3.05], [-0.5, -2.55], [4.5, -3.25], [9.5, -2.45], [19, -3.0]], '#4E8A49', '#B9D7A9',
    [[-11.4, -2.4, 'round', 0.95, '#336E3D'], [-6.9, -2.9, 'pine', 0.9, '#2F6538'], [12.7, -2.55, 'round', 0.9, '#356F3E']]), t0: TURN + 0.01, d: 0.36 },
];
// a hedge right behind the puppet (floor fold, rises between the flowers and the near hills): the puppet's shadow lands on it
const HEDGE = (() => {
  const g = grp(0, F, -0.45), r = K.rngOf('hedge'), lobes = [];
  // round lobes along x 3.0..10.6; the end lobes sink below the grass line, so the hedge has no vertical cliff at its ends
  for (let x = 3.0; x < 10.6; x += 0.5 + r() * 0.3) { const e = Math.min(x - 3.0, 10.6 - x); lobes.push([x, -2.25 + r() * 0.3 - 1.5 * (1 - E.smooth(clamp(e / 1.3))), 0.45 + r() * 0.3]); }
  const crest = [];
  for (let x = -19; x <= 19.001; x += 0.02) {
    let y = -4.2;
    for (const [cx, cy, rr] of lobes) { const dx = x - cx; if (Math.abs(dx) < rr) y = Math.max(y, cy + Math.sqrt(rr * rr - dx * dx) * 0.85); }
    crest.push([x, y - F]);
  }
  const pts = P.deckle(P.hillShape(crest, 0), { seed: 'hedge', step: 0.03, octaves: [[0.02, 0.4], [0.008, 0.09]], biteEvery: 3, mask: p => clamp((p[1] - 0.6) / 0.5) });
  g.add(P.piece({ pts, color: '#5C9650', res: 70, tile: 2.4, depth: 0.04, seed: 'hedge', rim: { color: '#BBDBA9', w: 1.6, fib: 0.45 }, bump: 0.8, edge: '#BBDBA9' }));
  return { g, t0: TURN, d: 0.34, ov: 0.0 };
})();
// overshoot of a floor fold leans the layer's top FORWARD by h·sin(ov·88°): with the hinge 6 units below the crest even
// 9° moves the hedge top 0.9 units — through the puppet standing 0.45 in front. The hedge arrives without overshoot,
// the near hills with a small one; the far layers have room to spring.
HILLS.find(h => h.name === 'near').ov = 0.06;
HILLS.push(HEDGE);
HILLS.forEach(h => { if (h.ov == null) h.ov = 0.1; h.lock = crossAt(h.t0, h.d, h.ov); });

// flowers: a stem on the floor fold (behind the front grass), a head of two halves that V-fold open toward the camera
function petalOutline(R, n, seed) {
  const r = K.rngOf('petal', seed), o = [], N = 160, jit = []; for (let i = 0; i < n; i++) jit.push(0.9 + r() * 0.2);
  for (let i = 0; i < N; i++) { const a = i / N * Math.PI * 2, k = Math.floor(((a / (2 * Math.PI)) * n) % n), u = Math.abs(Math.cos(a * n / 2)), rr = R * (0.5 + 0.5 * Math.pow(u, 0.6)) * jit[k]; o.push([Math.cos(a) * rr, Math.sin(a) * rr]); }
  return o;
}
function halfOf(pts, side) {                       // the part of a star-shaped outline with sign(x) = side, closed on the axis
  const out = [], n = pts.length;
  for (let i = 0; i < n; i++) {
    const a = pts[i], b = pts[(i + 1) % n], ina = a[0] * side >= 0, inb = b[0] * side >= 0;
    if (ina) out.push(a);
    if (ina !== inb) { const k = a[0] / (a[0] - b[0]); out.push([0, a[1] + (b[1] - a[1]) * k]); }
  }
  return out;
}
const FLOWERS = [[-8.4, -2.75, '#E8664D', '#F6C445', 0.62, 7], [-6.6, -3.15, '#F2B33D', '#9C4A2B', 0.5, 6], [-2.6, -3.05, '#F09AB0', '#F6C445', 0.48, 8],
  [9.4, -2.95, '#E8664D', '#F6C445', 0.56, 6], [11.0, -3.25, '#F2B33D', '#9C4A2B', 0.46, 7]].map(([x, hy, pc, cc, R, n], i) => {
  const g = grp(x, F, 1.1), h = hy - F;
  g.add(P.piece({ pts: [[-0.045, 0], [0.045, 0], [0.04, h], [-0.04, h]], color: '#3E7A3E', res: 120, depth: 0.025, seed: 'stem' + i }));
  const leafPts = []; for (let k = 0; k <= 20; k++) { const u = k / 20; leafPts.push([u * 0.7, Math.sin(Math.PI * u) * 0.16]); } for (let k = 19; k >= 1; k--) { const u = k / 20; leafPts.push([u * 0.7, -Math.sin(Math.PI * u) * 0.05]); }
  const lf = P.piece({ pts: leafPts, color: '#4C8A44', res: 120, depth: 0.025, seed: 'lf' + i }); lf.position.set(0.02, h * 0.45, 0.01); lf.rotation.z = i % 2 ? 0.5 : Math.PI - 0.5; g.add(lf);
  const head = grp(0, h, 0.03, g), petals = petalOutline(R, n, 'p' + i);
  const halves = [-1, 1].map(side => {
    const hg = grp(0, 0, 0, head);
    hg.add(P.piece({ pts: halfOf(petals, side), color: pc, res: 140, depth: 0.025, seed: 'half' + i + side, edge: P.hexMix(pc, '#FFFFFF', 0.4) }));
    return { hg, side };
  });
  const ctr = P.piece({ pts: circle(0, 0, R * 0.32, 40), color: cc, res: 160, depth: 0.03, seed: 'ctr' + i }); ctr.position.z = 0.05; head.add(ctr);
  return { g, head, halves, ctr, t0: TURN - 0.01 + i * 0.004, d: 0.32, ov: 0.12 };
});
FLOWERS.forEach(f => { f.lock = crossAt(f.t0, f.d, f.ov); f.open0 = f.lock + 0.02; });

// static front grass (two fringes) — the box edge; the poster and the puppet stand behind it
const grassCrest = (y, bw, bh, seed, lift) => P.grassCrest(-17, 17, y, bw, bh, seed, lift);
const grass1 = add(P.piece({ pts: P.hillShape(grassCrest(-4.05, 0.34, 0.62, 'g1', x => 0.2 * Math.sin(0.45 * x + 0.6)), F), color: '#2F5E3A', res: 70, depth: 0.04, seed: 'grass1', bump: 0.6, edge: '#4E8358' }));
grass1.position.z = 1.4;
const grass2 = add(P.piece({ pts: P.hillShape(grassCrest(-4.85, 0.52, 0.9, 'g2', x => 0.28 * Math.sin(0.3 * x)), F), color: '#23472D', res: 70, depth: 0.04, seed: 'grass2', bump: 0.6, edge: '#3E6B48' }));
grass2.position.z = 2.3;

mark('spread');
// ======================================================================================================================
// TITLE «Мультик кодом»: cut card letters on pop-up hinges (above the eye: they lie forward, front face down, and rise);
// on Enter they fold down again with the rest of the night page
// ======================================================================================================================
const TITLE_Z = -5.6;
const T1 = letterRow(FONT_SANS, 'Мультик', 1.85, { x: -0.35, y: 2.95, z: TITLE_Z, color: '#F3EADB', edge: '#FFFCF4', depth: 0.03, bevel: { size: 0.045, thick: 0.045 } });
const T2 = letterRow(FONT_SANS, 'кодом', 1.85, { x: -0.35, y: 0.55, z: TITLE_Z, color: '#F2C64E', edge: '#FFF6DC', depth: 0.03, bevel: { size: 0.045, thick: 0.045 } });
const TITLE = [...T1.letters, ...T2.letters].map((L, i) => Object.assign(L, { t0: -0.5 + i * 0.1, d: 0.34, ov: 0.18, out0: TURN + 0.01 + i * 0.006 }));
TITLE.forEach(L => (L.lock = crossAt(L.t0, L.d, L.ov)));

// ======================================================================================================================
// CODE SIGN: a paper card (kraft backing, cream face, coral header) on a stick, hinged on the floor fold (rises at 2.32 s);
// hero.wave() lands char by char
// ======================================================================================================================
const SIGN = { x: -4.0, z: 0.6, t0: 2.32, d: 0.36, ov: 0.12 };
SIGN.lock = crossAt(SIGN.t0, SIGN.d, SIGN.ov);
const signG = grp(SIGN.x, F, SIGN.z);
const CARD_Y0 = -3.1 - F, CARD_H = 2.4, CARD_W = 6.6;
signG.add(P.piece({ pts: R4(-0.16, -0.2, 0.32, CARD_Y0 + 0.3), color: '#B98B5E', res: 100, depth: 0.03, seed: 'stick', edge: '#D6AF84' }));
const signBack = P.piece({ pts: R4(-CARD_W / 2 - 0.13, CARD_Y0 - 0.13, CARD_W + 0.26, CARD_H + 0.26), color: '#B98B5E', res: 100, depth: 0.03, seed: 'signback', edge: '#D6AF84' });
signBack.position.z = 0.03; signG.add(signBack);
const signCard = P.piece({ pts: R4(-CARD_W / 2, CARD_Y0, CARD_W, CARD_H), color: '#F3E9D6', res: 120, depth: 0.03, seed: 'card', edge: '#FFFFFF' });
signCard.position.z = 0.075; signG.add(signCard);
const header = P.piece({ pts: R4(-CARD_W / 2 + 0.08, CARD_Y0 + CARD_H - 0.56, CARD_W - 0.16, 0.48), color: '#E0674C', res: 120, depth: 0.025, seed: 'hdr', edge: '#F2A08C',
  print: (x, T) => { x.font = `${0.27 * T.s}px 'CodeB'`; x.fillStyle = 'rgba(255,240,230,0.85)'; x.textAlign = 'center'; x.fillText('hero.js', T.px(0.35), T.py(CARD_Y0 + CARD_H - 0.4)); } });
header.position.z = 0.115; signG.add(header);
['#FBE3D6', '#F7C948', '#9ED6A0'].forEach((c, i) => { const d = P.piece({ pts: circle(-CARD_W / 2 + 0.42 + i * 0.36, CARD_Y0 + CARD_H - 0.32, 0.11, 32), color: c, res: 200, depth: 0.02, seed: 'dot' + i }); d.position.z = 0.15; signG.add(d); });
const CODE = 'hero.wave()', CODE_CAP = 0.56, CODE_X = -2.85, CODE_Z = 0.125;
const codeRow = letterRow(FONT_CODE, CODE, CODE_CAP, { x: CODE_X, y: CARD_Y0 + 0.66, z: CODE_Z, align: 'left', parent: signG, depth: 0.022, res: 220,
  colors: i => (i >= 5 && i <= 8 ? '#D8452F' : '#22355F'), edge: '#F4EEE2', bevel: { size: 0.012, thick: 0.012 } });
const CODE_ADV = adv(FONT_CODE, 'h', CODE_CAP / CAP_CODE);
const CHAR_T = i => 2.78 + i * 0.112;               // the moment char i lands on the card
codeRow.letters.forEach(L => { L.i = Math.round((L.x0 - CODE_X) / CODE_ADV); });
const cursorG = grp(0, CARD_Y0 + 0.66, CODE_Z, signG);
cursorG.add(P.piece({ pts: R4(0, -0.1, 0.075, 0.74), color: '#E0674C', res: 220, depth: 0.022, seed: 'cursor' }));

mark('title+sign');
// ======================================================================================================================
// THE PUPPET (behind the front grass, z 0): slides up from behind the grass on its tab, rocks on the fold, waves
// ======================================================================================================================
const HERO = { x: 6.35, y: -3.12, z: 0.0, k: 0.0155, t0: TURN + 0.18, d: 0.27, ov: 0.07, y0: -10.2 };
HERO.lock = crossAt(HERO.t0, HERO.d, HERO.ov);
const PUP = buildHero({ env: ENV });
const heroG = grp(HERO.x, HERO.y, HERO.z); heroG.add(PUP.root); PUP.root.scale.setScalar(HERO.k);
const WAVE0 = 5.08, WAVE1 = 6.62, WAVE_HZ = 1.65;
mark('puppet');

// ======================================================================================================================
// POSTER: a pop-up title card (kraft backing, cream face, printed frame) — «Бумажная диорама» cut letters stand on it on
// foam (short crisp shadows), the ribbon straddles its bottom edge. Everything rides the card's hinge (children), the
// letters and the ribbon then pop up on their own hinges, all lying forward (toward the camera) so nothing cuts the card.
// ======================================================================================================================
const PZ = 0.12, PX = -2.0, PY0 = -0.95;          // the card face plane and its bottom edge (the hinge)
const plaqueG = grp(PX, PY0, PZ);
const PLQ = { t0: 5.84, d: 0.3, ov: 0.1, end: POSTER - 0.02 };
PLQ.lock = crossAt(PLQ.t0, PLQ.d, PLQ.ov);
const P1 = letterRow(FONT_SANS, 'Бумажная', 1.12, { x: 0, y: 1.62 - PY0, z: 0.18, parent: plaqueG, color: '#C63B2D', edge: '#FBF3E6', depth: 0.025, bevel: { size: 0.034, thick: 0.034 } });
const P2 = letterRow(FONT_SANS, 'диорама', 1.12, { x: 0, y: 0.0 - PY0, z: 0.18, parent: plaqueG, color: '#1F4E64', edge: '#FBF3E6', depth: 0.025, bevel: { size: 0.034, thick: 0.034 } });
const PLQ_W = Math.max(P1.total, P2.total) + 1.1, PLQ_H = 3.12 - PY0;
const plqBack = P.piece({ pts: R4(-PLQ_W / 2 - 0.14, -0.14, PLQ_W + 0.28, PLQ_H + 0.28), color: '#B98B5E', res: 90, depth: 0.03, seed: 'plqback', edge: '#D6AF84' });
plqBack.position.z = -0.045; plaqueG.add(plqBack);
plaqueG.add(P.piece({ pts: R4(-PLQ_W / 2, 0, PLQ_W, PLQ_H), color: '#F5ECD9', res: 110, depth: 0.03, seed: 'plq', edge: '#FFFFFF',
  print: (x, T) => {                               // a printed double frame line, like an old book label
    x.strokeStyle = 'rgba(160,120,72,0.75)'; x.lineWidth = 0.035 * T.s; x.strokeRect(T.px(-PLQ_W / 2 + 0.17), T.py(PLQ_H - 0.17), (PLQ_W - 0.34) * T.s, (PLQ_H - 0.34) * T.s);
    x.lineWidth = 0.014 * T.s; x.strokeRect(T.px(-PLQ_W / 2 + 0.26), T.py(PLQ_H - 0.26), (PLQ_W - 0.52) * T.s, (PLQ_H - 0.52) * T.s);
  } }));
const POST = [...P1.letters.map((L, i) => Object.assign(L, { t0: 6.02 + i * 0.045 })), ...P2.letters.map((L, i) => Object.assign(L, { t0: 6.14 + i * 0.045 }))];
POST.forEach(L => { L.d = 0.26; L.ov = 0.14; L.lock = crossAt(L.t0, L.d, L.ov); L.end = POSTER - 0.02; });
const RIB_TEXT = 'code-cartoon · ExampleProduct', RIB_CAP = 0.475, RIB_TRACK = -0.02;     // cap: world units (≈52 px on the poster); track: em
const ribFont = `'SansM'`;
const measure = document.createElement('canvas').getContext('2d');
measure.font = `100px ${ribFont}`; measure.letterSpacing = `${RIB_TRACK * 100}px`;
const ribTextW = measure.measureText(RIB_TEXT).width / 100 * (RIB_CAP / 0.72);
const RIB = { w: ribTextW + 0.7, h: 0.9, t0: 6.48, d: 0.28, ov: 0.12, end: POSTER - 0.02 };
RIB.lock = crossAt(RIB.t0, RIB.d, RIB.ov);
const ribG = grp(0, -RIB.h / 2, 0.2, plaqueG);      // the band straddles the card's bottom edge
// the banner: a straight band with the print + two notched tails folded back behind its ends, a darker fold triangle
[-1, 1].forEach(side => {
  const tg = grp(side * (RIB.w / 2 - 0.3), -0.26, -0.07, ribG); tg.rotation.y = side * 0.55;
  const tw = 1.05, th = RIB.h * 0.92;
  tg.add(P.piece({ pts: [[0, 0], [side * tw, 0], [side * (tw - 0.32), th / 2], [side * tw, th], [0, th]], color: '#E9DDC3', res: 130, depth: 0.03, seed: 'tail' + side, edge: '#FFFFFF' }));
  const fold = P.piece({ pts: [[side * (RIB.w / 2 - 0.3), -0.26], [side * (RIB.w / 2), 0.0], [side * (RIB.w / 2 - 0.3), 0.0]], color: '#BFAF8F', res: 130, depth: 0.02, seed: 'fold' + side });
  fold.position.z = -0.035; ribG.add(fold);
});
ribG.add(P.piece({ pts: R4(-RIB.w / 2, 0, RIB.w, RIB.h), color: '#F6EEDC', res: 130, depth: 0.03, seed: 'ribbon', edge: '#FFFFFF',
  print: (x, T) => { x.font = `${(RIB_CAP / 0.72) * T.s}px ${ribFont}`; x.letterSpacing = `${RIB_TRACK * (RIB_CAP / 0.72) * T.s}px`; x.fillStyle = '#22355F'; x.textAlign = 'center'; x.textBaseline = 'alphabetic'; x.fillText(RIB_TEXT, T.px(0), T.py(RIB.h / 2 - RIB_CAP / 2)); } }));

mark('poster');
// ======================================================================================================================
// CAMERA keys (a slow dolly through the layers; stops at the poster) and the focus pulls
// ======================================================================================================================
const CK = [0, 2.4, 4.3, 5.1, POSTER];
const CAM = {
  px: pchip(CK, [-0.9, -1.35, -1.55, 2.25, 1.0]), py: pchip(CK, [1.25, 0.45, 0.25, 0.4, 0.48]), pz: pchip(CK, [17.6, 16.6, 16.1, 15.0, 15.5]),
  tx: pchip(CK, [-0.6, -1.6, -1.8, 2.55, 1.0]), ty: pchip(CK, [1.55, 0.35, 0.15, -0.12, -0.02]),
};
const FOCUS = [[0, [-0.35, 2.4, TITLE_Z]], [2.25, [-0.35, 2.4, TITLE_Z]], [2.8, [SIGN.x, -1.9, SIGN.z + 0.1]], [TURN + 0.05, [SIGN.x, -1.9, SIGN.z + 0.1]],
  [TURN + 0.55, [HERO.x, 0.4, 0.3]], [6.0, [HERO.x, 0.4, 0.3]], [6.6, [PX, 0.8, PZ + 0.16]]];
const _fv = new THREE.Vector3();
function focusDist(t) {
  let a = FOCUS[0], b = FOCUS[FOCUS.length - 1];
  for (let i = 0; i < FOCUS.length - 1; i++) if (t >= FOCUS[i][0] && t <= FOCUS[i + 1][0]) { a = FOCUS[i]; b = FOCUS[i + 1]; break; }
  if (t > FOCUS[FOCUS.length - 1][0]) a = b;
  const k = a === b ? 0 : E.ioQ(inv(a[0], b[0], t));
  _fv.set(lerp(a[1][0], b[1][0], k), lerp(a[1][1], b[1][1], k), lerp(a[1][2], b[1][2], k)).applyMatrix4(camera.matrixWorldInverse);
  return -_fv.z;
}

// ======================================================================================================================
// cue sheet (same constants as the picture)
// ======================================================================================================================
function SETUP_CUES() {
  cue(0.0, 'rustle', 0.7);
  TITLE.forEach((L, i) => { if (L.lock > 0.02) cue(L.lock, 'pop', 0.42 + 0.03 * (i % 3), { p: 1 + (i % 4) * 0.06 }); });
  cue(SIGN.t0 + 0.02, 'slide', 0.55);
  cue(SIGN.lock, 'pop', 0.85, { p: 0.8 });
  codeRow.letters.forEach(L => cue(CHAR_T(L.i), 'tap', 0.85, { p: 1 + (L.i % 5) * 0.05 }));
  cue(TURN, 'click', 1.0);                         // Enter: the spread pops — the bar line of the music
  cue(TURN + 0.02, 'yank', 0.9);
  cue(TURN + 0.05, 'fold', 0.8);
  HILLS.forEach((h, i) => cue(h.lock, 'pop', 0.8 - i * 0.12, { p: 0.75 + i * 0.12 }));
  FLOWERS.forEach((f, i) => { if (i % 2 === 0) cue(f.open0 + 0.1, 'flap', 0.45); });
  cue(SUN.t0, 'slide', 0.35);
  cue(HERO.lock, 'pop', 1.0, { p: 0.62 });
  cue(HERO.lock + 0.02, 'pins', 0.9);
  for (let t = WAVE0 + 0.18; t < WAVE1 - 0.1; t += 1 / WAVE_HZ) cue(t, 'flap', 0.6);
  cue(PLQ.t0 + 0.02, 'slide', 0.5);
  cue(PLQ.lock, 'pop', 0.95, { p: 0.7 });
  POST.forEach((L, i) => cue(L.lock, 'pop', 0.5, { p: 1.05 + (i % 4) * 0.05 }));
  cue(RIB.lock, 'fold', 0.6);
}
SETUP_CUES();

// ======================================================================================================================
// renderAt
// ======================================================================================================================
const cKey = new THREE.Color(), cSky = new THREE.Color(), cGnd = new THREE.Color();
const hinge = (t, L, a0 = 88 * DEG) => P.popRise(t, L.t0, L.d, a0, { ov: L.ov, f: 3.0, zeta: 0.34, end: L.end });

function renderAt(t) {
  // ---- light: cool night -> warm day. On Enter the day lamp switches on: a step to 30 % on the very frame of the click
  // (the hit lands in its frame), then the rest over 0.45 s
  const dk = t >= TURN ? 0.3 + 0.7 * E.outQ(inv(TURN, TURN + 0.45, t)) : 0;
  key.color.copy(cKey.copy(LIGHT.night.key).lerp(LIGHT.day.key, dk)); key.intensity = lerp(LIGHT.night.keyI, LIGHT.day.keyI, dk);
  hemi.color.copy(cSky.copy(LIGHT.night.sky).lerp(LIGHT.day.sky, dk)); hemi.groundColor.copy(cGnd.copy(LIGHT.night.gnd).lerp(LIGHT.day.gnd, dk));
  hemi.intensity = lerp(LIGHT.night.hemiI, LIGHT.day.hemiI, dk);

  // ---- clouds drift (stop at 6.9 s)
  const dr = drift(t);
  DAYCLOUDS.forEach(c => (c.m.position.x = c.x + c.v * dr));
  NIGHTCLOUDS.forEach(c => (c.m.position.x = c.x + c.v * dr));

  // ---- night card yanked up on its pull-tab at the turn; stars on threads and night clouds go with it
  const yank = k => 19 * E.outQ(inv(TURN - 0.03 + k, TURN + 0.47 + k, t));   // already moving on the click frame
  nightG.position.y = yank(0); nightG.visible = t < TURN + 0.5;
  STARS.forEach((s, i) => {
    s.pivot.position.y = 10.5 + yank(0.015 * (i + 1)) - yank(0);
    s.pivot.rotation.z = 0.011 * Math.sin(2 * Math.PI * 0.31 * t + s.ph);
    s.spin.rotation.y = 0.42 * Math.sin(2 * Math.PI * s.f * t + s.ph2);
  });

  const nh = 90 * DEG * E.inQ(inv(TURN + 0.03, TURN + 0.33, t));
  NIGHT_HILLS.rotation.x = -nh; NIGHT_HILLS.visible = nh < 89 * DEG;

  // ---- sun on its slide + the turning ray wheels (stop at 6.9 s)
  const su = E.outC(inv(SUN.t0, SUN.t1, t));
  sunG.position.y = lerp(-7.0, SUN.y, su); sunG.visible = t > SUN.t0 - 0.01;
  const wr = E.ioQ(inv(SUN.t0, 6.9, t));
  ray1.rotation.z = 0.42 * wr; ray2.rotation.z = -0.3 * wr;

  // ---- the spread: hills rise on the floor fold (front leads), flowers open
  HILLS.forEach(h => { const a = hinge(t, h); h.g.rotation.x = -a; h.g.visible = t > h.t0 - 0.01; });
  FLOWERS.forEach(f => {
    const a = hinge(t, f); f.g.rotation.x = -a; f.g.visible = t > f.t0 - 0.01;
    const op = P.popRise(t, f.open0, 0.26, 82 * DEG, { ov: 0.12, f: 3.2, zeta: 0.32 });
    f.halves.forEach(h => (h.hg.rotation.y = -h.side * op));
    f.ctr.visible = op < 40 * DEG;
  });

  // ---- title: pops up letter by letter, folds down on Enter
  TITLE.forEach(L => {
    let a = hinge(t, L);
    if (t > L.out0) a = 88 * DEG * E.inQ(inv(L.out0, L.out0 + 0.18, t));
    L.g.rotation.x = a; L.g.visible = a < 87.5 * DEG;
  });

  // ---- code sign: rises on the floor fold, chars land, folds back down on Enter
  let sa = P.popRise(t, SIGN.t0, SIGN.d, 88 * DEG, { ov: SIGN.ov, f: 2.8, zeta: 0.36 });
  if (t >= TURN) sa = 90 * DEG * E.inQ(inv(TURN - 0.06, TURN + 0.2, t));      // pressed: already tipping on the click frame
  signG.rotation.x = -sa; signG.visible = t > SIGN.t0 - 0.01 && sa < 89.5 * DEG;
  let landed = 0, dropping = false;
  codeRow.letters.forEach(L => {
    const T = CHAR_T(L.i), tau = t - (T - 0.12);
    L.g.visible = tau > 0;
    if (tau <= 0) return;
    if (t < T) { dropping = true; const k = E.inQ(tau / 0.12); L.g.position.z = CODE_Z + 0.55 * (1 - k); L.g.scale.setScalar(1.14 - 0.14 * k); L.g.rotation.z = 0.12 * (1 - k) * (L.i % 2 ? 1 : -1); }
    else { L.g.position.z = CODE_Z + 0.04 * Math.abs(P.springTo(t - T, 1, 6.5, 0.3)); L.g.scale.setScalar(1); L.g.rotation.z = 0; landed = Math.max(landed, L.i + 1); }
  });
  cursorG.position.x = CODE_X + landed * CODE_ADV + 0.02;
  const lastT = CHAR_T(CODE.length - 1);
  cursorG.visible = !dropping && t > CHAR_T(0) - 0.35 && t < TURN && (t < lastT + 0.05 || Math.floor((t - lastT) / 0.24) % 2 === 1);

  // ---- puppet: slides up from behind the grass, rocks on its fold, flaps, waves
  heroG.visible = t > HERO.t0 - 0.01;
  const hy = P.popRise(t, HERO.t0, HERO.d, 1, { ov: HERO.ov, f: 2.6, zeta: 0.3 });
  heroG.position.y = HERO.y + (HERO.y0 - HERO.y) * hy;
  const still = 1 - E.smooth(inv(6.45, 6.95, t));    // every residual wobble reaches exactly 0 before the poster
  heroG.rotation.x = t > HERO.lock ? -0.16 * P.springTo(t - HERO.lock, 1, 2.3, 0.28) * still : 0;
  const flap = t > HERO.lock ? P.springTo(t - HERO.lock, 1, 3.1, 0.3) * still : 0;
  const raise = E.ioQ(inv(WAVE0 - 0.28, WAVE0, t)), wenv = (1 - E.ioQ(inv(WAVE1 - 0.3, WAVE1, t))) * inv(WAVE0 - 0.1, WAVE0 + 0.15, t);
  const ph = 2 * Math.PI * WAVE_HZ * Math.max(0, t - WAVE0);
  const el0 = lerp(0.3, 0.42, raise);
  const elR = el0 + 0.46 * Math.sin(ph) * wenv, elLag = el0 + 0.46 * Math.sin(ph - 2 * Math.PI * WAVE_HZ * 0.08) * wenv;
  PUP.pose({
    armR: { sh: lerp(0.25, 1.18, raise) + 0.35 * flap + 0.06 * Math.sin(ph - 0.6) * wenv, el: elR + 0.25 * flap },
    armL: { sh: 2.35 - 0.3 * flap + 0.03 * Math.sin(ph + 1.2) * wenv, el: -0.35 - 0.2 * flap },
    spatAbs: -0.1 - 0.5 * (elLag - el0) + 0.25 * flap,
    scrollAbs: 0.12 - 0.15 * flap,
    blink: (t > 5.5 && t < 5.62) ? 1 : 0,
    mouth: t < WAVE0 - 0.12 ? 'o' : t < WAVE1 + 0.1 ? 'open' : 'smile',
    look: t < WAVE0 - 0.12 ? [0, 0.45] : [-0.1, 0.05],
  });

  // ---- poster: letters pop up (stop exactly by 6.98), ribbon unfolds
  const pa = hinge(t, PLQ); plaqueG.rotation.x = pa; plaqueG.visible = pa < 87.5 * DEG;
  POST.forEach(L => { const a = hinge(t, L); L.g.rotation.x = a; L.g.visible = a < 87.5 * DEG; });
  const ra = hinge(t, RIB); ribG.rotation.x = ra; ribG.visible = ra < 87.5 * DEG;

  // ---- camera: the dolly + a jolt on the turn; focus pulls
  const j = t - TURN + 1 / 24, jolt = t >= TURN ? Math.exp(-j / 0.1) : 0;   // the jolt starts ON the click frame
  camera.position.set(CAM.px(t), CAM.py(t) + 0.05 * jolt * Math.cos(2 * Math.PI * 7 * j), CAM.pz(t) - (t >= TURN ? 0.22 * (j / 0.09) * Math.exp(1 - j / 0.09) : 0));
  camera.lookAt(CAM.tx(t), CAM.ty(t), -2);
  camera.updateMatrixWorld();
  postMat.uniforms.uFocus.value = focusDist(t);

  renderer.setRenderTarget(rt); renderer.render(scene, camera);
  renderer.setRenderTarget(null); renderer.render(postScene, postCam);
}
window.renderAt = renderAt;
if (QD.get('stats')) {                             // ?stats=1: counts for the report (no effect on the picture)
  let meshes = 0, tris = 0; const tex = new Set(); let texPx = 0;
  scene.traverse(o => { if (o.isMesh) { meshes++; tris += (o.geometry.index ? o.geometry.index.count : o.geometry.attributes.position.count) / 3;
    (Array.isArray(o.material) ? o.material : [o.material]).forEach(m => { if (m.map && !tex.has(m.map)) { tex.add(m.map); texPx += m.map.image.width * m.map.image.height; } }); } });
  window.__stats = { meshes, tris: Math.round(tris), textures: tex.size, texMPx: +(texPx / 1e6).toFixed(1), cues: CUES.length };
}
renderAt(0);
mark('first frame');
window.__prof = PROF.slice(1).map(([n, v], i) => `${n} ${Math.round(v - PROF[i][1])} ms`).join(', ');
window.__ready = true;
