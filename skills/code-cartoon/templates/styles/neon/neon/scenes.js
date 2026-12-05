// scenes.js — the neon test: a night brick wall, signs made of one continuous tube each.
//   s1_title  0–2.4    «Мультик кодом» in blue script: the light runs through the tube and writes the title (ignition
//                      sweep with a hot head), a stutter, then a steady burn; a faulty «о» blinks once
//   s2_code   2.4–4.42 the violet terminal frame ignites, the cyan prompt, «hero.wave()» lights letter by letter (typing),
//                      the sign charges up
//   s3_hero   4.42–7.0 Enter = POWER SURGE: everything flares, the wall flashes, sparks; the camera whips right along the
//                      wall (on ones, exact motion blur); the egg-Socrates sign pops on tube by tube and waves (three
//                      pre-bent arm positions switched on twos); «Неон» and the subtitle ignite
//   s4_poster 7.0–10   lit poster, nothing changes (the hum lives in the sound only)
// Drawings on twos: every light state is a function of d = K.dOf(t) (12 states per second); only the camera truck
// (4.5–5.5 s) runs on ones. Cold palette before the turn (blue, violet, cyan), warm after (amber, hot pink, yellow).
(function (G) {
  'use strict';
  const K = G.K, N = G.NEON, GLY = G.NGLYPH, HN = G.HERO_NEON;
  const W = G.CW, H = G.CH;
  const QS = G.QS || new URLSearchParams(location.search);
  const TURN = 53 / 12;                          // drawing 53: the Enter / surge
  const DX = 1800;                               // camera truck from view A (x 0) to view B (x DX)
  const MOVE0 = 4.5, MOVE1 = 5.5;                // the truck, on ones
  const GROUND_Y = 436;                          // world y of the foot of the wall: below it the wet sidewalk
  // gas colours, linear: saturated (low secondary channels), the tone mapper whitens only the hot core
  const COLD = { title: [0.04, 0.22, 1.0], frame: [0.50, 0.06, 1.0], code: [0.02, 0.92, 0.95] };
  const WARM = { neon: [1.0, 0.03, 0.30], sub: [1.0, 0.60, 0.26] };

  // ---------- cue sheet (filled once, in SETUP) ----------
  const CUES = []; G.CUES = CUES;
  // on twos the picture changes at multiples of 1/12: the sound lands on the first drawing that shows the event
  const cue = (t, k, g = 1, extra) => CUES.push(Object.assign({ t: +(Math.ceil(t * 12 - 1e-6) / 12).toFixed(3), k, g }, extra || {}));
  const cueD = (d, k, g = 1, extra) => cue(d / 12, k, g, extra);
  // the camera truck runs on ones: its whoosh snaps to the 1/24 frame grid
  const cue24 = (t, k, g = 1, extra) => CUES.push(Object.assign({ t: +(Math.ceil(t * 24 - 1e-6) / 24).toFixed(3), k, g }, extra || {}));

  // ---------- layout (world units = px at zoom 1; view A = camera (0, 0), view B = camera (DX, 0)) ----------
  const L = {};
  function buildSigns() {
    // title: one tube, «Мультик» + blackout swash + «кодом», a section per letter
    const h = 96, slant = 0.22;
    const w1 = GLY.SCRIPT['М'].w; void w1;
    const wordW = s => Array.from(s).reduce((a, ch) => a + GLY.SCRIPT[ch].w, 0) * h;
    const gap = 0.62 * h, total = wordW('Мультик') + gap + wordW('кодом');
    const x0 = -total / 2 - 18, base = -122;
    const A = GLY.scriptWord('Мультик', x0, base, h, { slant }), B = GLY.scriptWord('кодом', x0 + wordW('Мультик') + gap, base, h, { slant });
    const pieces = [];
    const addWord = (wd, secBase) => wd.letters.forEach((lt, i) => {
      const i1 = i + 1 < wd.letters.length ? wd.letters[i + 1].i0 : wd.pts.length - 1;
      pieces.push({ pts: wd.pts.slice(lt.i0, i1 + 1), sec: secBase + i });
    });
    addWord(A, 0);
    pieces.push({ pts: [A.pts[A.pts.length - 1], B.pts[0]], kind: 'black', dip: 0.55 * h });
    addWord(B, 7);
    L.title = new N.Tube('title', { color: COLD.title, r: 5.0, pieces, clipEvery: 165 });
    L.titleBox = { x0: x0, x1: x0 + total, base, cap: base - 1.7 * h };

    // code sign: violet rounded frame (one closed loop) + cyan prompt and code (one tube, a section per glyph)
    const fw = 900, fh = 196, fr = 48, fcx = 0, fcy = 152;
    const fx0 = fcx - fw / 2, fy0 = fcy - fh / 2;
    const arcp = (cx, cy, a0) => { const o = []; for (let k = 0; k <= 14; k++) { const a = a0 + Math.PI / 2 * k / 14; o.push([cx + fr * Math.cos(a), cy + fr * Math.sin(a)]); } return o; };
    const loop = [[fx0 + fr + 40, fy0 + fh]];
    loop.push(...arcp(fx0 + fr, fy0 + fh - fr, Math.PI / 2), ...arcp(fx0 + fr, fy0 + fr, Math.PI), ...arcp(fx0 + fw - fr, fy0 + fr, -Math.PI / 2), ...arcp(fx0 + fw - fr, fy0 + fh - fr, 0));
    loop.push([fx0 + fr + 58, fy0 + fh]);
    L.frame = new N.Tube('frame', { color: COLD.frame, r: 4.4, pieces: [{ pts: loop }], clipEvery: 190, crossings: false });
    const Hc = 74, str = '> hero.wave()';
    const lw = GLY.lineWidth(GLY.MONO, str, Hc);
    const cx0 = fcx - lw / 2 - 6, cbase = fcy + Hc / 2;
    const ln = GLY.strokeLine(GLY.MONO, str, cx0, cbase, Hc);
    // sections: prompt = 0, then the 11 characters of «hero.wave()» = 1..11 (glyph index 2.. in the string)
    L.code = new N.Tube('code', { color: COLD.code, r: 3.8, pieces: ln.strokes.map(s => ({ pts: s.pts, sec: s.gi === 0 ? 0 : s.gi - 1, dip: 0.28 * Hc })), clipEvery: 0 });
    L.codeBox = { x0: cx0, base: cbase, Hc };
    L.frameBox = { x0: fx0, y0: fy0, w: fw, h: fh };

    // view B: the hero on the left, «Неон» and the subtitle on the right
    const BX = DX - W / 2;                        // world x of the left edge of view B
    L.hero = HN.build(BX + 480, 402, 1.7);
    const hn = 140;
    const nw = Array.from('Неон').reduce((a, ch) => a + GLY.SCRIPT[ch].w, 0) * hn;
    const nx0 = BX + 1305 - nw / 2 - 30, nbase = 20;
    const NW = GLY.scriptWord('Неон', nx0, nbase, hn, { slant: 0.22 });
    L.neon = new N.Tube('neon', { color: WARM.neon, r: 6.0, pieces: NW.letters.map((lt, i) => ({ pts: NW.pts.slice(lt.i0, (i + 1 < NW.letters.length ? NW.letters[i + 1].i0 : NW.pts.length - 1) + 1), sec: i })), clipEvery: 170 });
    L.neonBox = { x0: nx0, base: nbase, cap: nbase - 1.71 * hn };
    const Hs = 54, sub = 'code-cartoon · ExampleProduct';
    const sw = GLY.lineWidth(GLY.SANS, sub, Hs);
    const sx0 = BX + 1305 - sw / 2, sbase = 160;
    const sl = GLY.strokeLine(GLY.SANS, sub, sx0, sbase, Hs);
    L.sub = new N.Tube('sub', { color: WARM.sub, r: 2.9, pieces: sl.strokes.map(s => ({ pts: s.pts, sec: s.gi, dip: 0.3 * Hs })), clipEvery: 0 });
    L.subBox = { x0: sx0, base: sbase, Hs, w: sw };

    const ht = L.hero.T;
    L.heroTubes = L.hero.order.map(n => ht[n]);
    L.all = [L.title, L.frame, L.code, ...L.heroTubes, ...L.hero.arms, ...L.hero.spats, L.neon, L.sub];
  }

  // ---------- timeline (all on twos: d = drawing number) ----------
  const STUT = [0, 1.0, 0.35, 1.0];                    // the classic stutter after an ignition sweep
  // ignition: sweep of n drawings from d0 (front runs from 0 to L, hot head), then the stutter, then steady
  function ignite(tube, d, d0, n, stut = STUT) {
    if (d < d0) return null;
    const k = d - d0;
    if (k < n) return { lv: 0.92, front: tube.L * (k + 1) / n, head: true };
    if (k < n + stut.length) return { lv: stut[k - n] };
    return { lv: 1 };
  }
  const charge = d => (d >= 50 && d <= 52 ? [1.06, 1.12, 1.2][d - 50] : 1);
  const SURGE = { 53: 3.4, 54: 2.2, 55: 1.55, 56: 1.22, 57: 1.08 };
  const FLASH = { 53: 0.9, 54: 0.36, 55: 0.13, 56: 0.04 };
  const scaleSt = (st, m) => (!st || m === 1 ? st : Object.assign({}, st, { lv: typeof st.lv === 'function' ? (sec => st.lv(sec) * m) : st.lv * m }));

  function titleState(d) {
    let st = ignite(L.title, d, 0, 8);
    if (!st) return null;
    if (d >= 12) {                                       // faulty «о» (letter 8): dies for two drawings, comes back
      const base = d === 55 ? 0.3 : 1;                   // stressed by the surge as the camera leaves
      st = { lv: sec => (sec === 8 && (d === 20 || d === 21) ? 0 : sec === 8 && d === 22 ? 0.45 : 1) * base };
    }
    return scaleSt(st, charge(d));
  }
  function frameState(d) {
    const st = ignite(L.frame, d, 29, 4, [0.15, 1.0]);
    return scaleSt(d === 56 && st ? { lv: 0.5 } : st, charge(d));
  }
  const TYPE0 = 36;                                      // «h» lights on drawing 36 (3.0 s), one glyph per drawing
  function codeState(d) {
    if (d < 33) return null;
    const st = { lv: sec => {
      if (sec === 0) return 1;                           // the prompt «>» comes on with the frame
      const di = TYPE0 + sec - 1;
      return d < di ? 0 : d === di ? 0.55 : 1;
    } };
    return scaleSt(st, charge(d));
  }
  // hero: pop-on order (drawing of the pop), pop = 2.0 then 1.35 then 1
  const POP = { body: 59, legs: 59, glasses: 60, eyes: 60, pupils: 61, mouth: 61, laurel: 62, toga: 62, badge: 63, H: 63, armL: 63, scroll: 63, scrollText: 64 };
  const ARM_POP = 64, WAVE0 = 66, WAVE1 = 82;
  const WAVE_SEQ = [1, 1, 2, 2, 1, 1, 0, 0];           // arm positions, two drawings each = 1.5 Hz
  const popLv = (d, dp) => (d < dp ? 0 : d === dp ? 2.0 : d === dp + 1 ? 1.35 : 1);
  function armPos(d) {
    if (d < ARM_POP) return -1;
    if (d < WAVE0 || d > WAVE1) return 1;               // upright before the wave and on the poster
    return WAVE_SEQ[(d - WAVE0) % WAVE_SEQ.length];
  }
  const NEON0 = 67, SUB0 = 75;

  // ---------- camera: static views, one truck on ones with a soft kick-off and a long landing ----------
  const MOVE_TAB = (() => {
    const n = 2000, v = new Float64Array(n + 1), e = new Float64Array(n + 1);
    for (let i = 0; i <= n; i++) { const k = i / n; v[i] = Math.min(1, k / 0.07) * Math.pow(1 - k, 2.2); }
    for (let i = 1; i <= n; i++) e[i] = e[i - 1] + (v[i] + v[i - 1]) / 2;
    for (let i = 0; i <= n; i++) e[i] /= e[n];
    return e;
  })();
  function moveK(t) {
    const k = K.clamp((t - MOVE0) / (MOVE1 - MOVE0));
    const f = k * 2000, i = Math.min(1999, Math.floor(f));
    return MOVE_TAB[i] + (MOVE_TAB[i + 1] - MOVE_TAB[i]) * (f - i);
  }
  const moving = t => t > MOVE0 && t < MOVE1;
  // s1-s2: a slow push-in on twos (steady neon has no boiling line: without it the steady burn is a frozen frame);
  // the truck unwinds it; view B (hero, poster) is framed at zoom 1
  const PUSH = 0.045, PUSH_Y = 34;
  function camAt(t) {
    if (t <= MOVE0) { const k = K.twos(t) / MOVE0; return { x: 0, y: PUSH_Y * k, zoom: 1 + PUSH * k }; }
    const e = moveK(t);
    return { x: DX * e, y: PUSH_Y * (1 - e), zoom: 1 + PUSH * (1 - e) };
  }

  // ---------- sparks of the surge (world space, drawn into the emission) ----------
  const SPARKS = [];
  function buildSparks() {
    const r = K.rngOf('sparks');
    // the surge arcs out of the electrodes: the frame's boots, the end of the code line, the title's end
    const fb = L.frameBox;
    const src = [[fb.x0 + 48 + 40, fb.y0 + fb.h], [fb.x0 + fb.w - 20, fb.y0 + 10], [fb.x0 + fb.w, fb.y0 + fb.h * 0.5],
      [L.codeBox.x0 + 12.6 * 0.62 * L.codeBox.Hc, L.codeBox.base - 34], [L.titleBox.x1 - 20, L.titleBox.base - 40]];
    const w = [3, 3, 2, 3, 1];
    for (let i = 0; i < 84; i++) {
      // pick a source by weight (all numbers drawn first, see pitfalls №6)
      const u = r(), a0 = r(), sp0 = r(), lf = r(), ht = r(), sz = r();
      let acc = 0, s = src[0]; const tot = w.reduce((x, y) => x + y, 0);
      for (let k = 0; k < src.length; k++) { acc += w[k] / tot; if (u <= acc) { s = src[k]; break; } }
      const a = -Math.PI / 2 + (a0 - 0.5) * 3.0, sp = 380 + 1150 * sp0, life = 0.2 + 0.32 * lf, hot = 0.65 + 0.35 * ht;
      SPARKS.push({ x: s[0], y: s[1], vx: Math.cos(a) * sp, vy: Math.sin(a) * sp, life, hot, w: 1.5 + 1.8 * sz });
    }
  }
  function drawSparks(ctx, tt) {
    const age = tt - TURN;
    if (age < 0 || age > 0.8) return;
    ctx.globalCompositeOperation = 'lighten'; ctx.lineCap = 'round';
    for (const p of SPARKS) {
      if (age > p.life) continue;
      const pos = a => [p.x + p.vx * a, p.y + p.vy * a + 0.5 * 1600 * a * a];
      const [x1, y1] = pos(age), [x0, y0] = pos(Math.max(0, age - 0.05));
      const k = Math.pow(1 - age / p.life, 0.7) * p.hot;
      // a spark cools along its trail: orange tail, yellow-white head
      ctx.strokeStyle = N.rgb([1.0, 0.55, 0.12], N.EMIT_SCALE * 1.6 * k); ctx.lineWidth = p.w;
      ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x1, y1); ctx.stroke();
      ctx.strokeStyle = N.rgb([1.0, 0.92, 0.65], N.EMIT_SCALE * 2.1 * k); ctx.lineWidth = p.w * 0.7;
      ctx.beginPath(); ctx.moveTo(x0 + (x1 - x0) * 0.7, y0 + (y1 - y0) * 0.7); ctx.lineTo(x1, y1); ctx.stroke();
    }
    // the arc flash at the electrodes on the hit itself: a white star of short arcs
    if (K.dOf(tt) === 53 || K.dOf(tt) === 54) {
      const r = K.rngOf('arc', K.dOf(tt));
      for (const s of [[L.frameBox.x0 + 88, L.frameBox.y0 + L.frameBox.h], [L.frameBox.x0 + L.frameBox.w - 20, L.frameBox.y0 + 10]]) {
        for (let k = 0; k < 7; k++) {
          const a = r() * Math.PI * 2, len = 18 + 46 * r(), jit = r();
          ctx.strokeStyle = N.rgb([0.85, 0.9, 1.0], N.EMIT_SCALE * (K.dOf(tt) === 53 ? 2.2 : 1.2)); ctx.lineWidth = 2.2;
          ctx.beginPath(); ctx.moveTo(s[0], s[1]);
          ctx.lineTo(s[0] + Math.cos(a + 0.3 * (jit - 0.5)) * len * 0.5, s[1] + Math.sin(a + 0.3 * (jit - 0.5)) * len * 0.5);
          ctx.lineTo(s[0] + Math.cos(a) * len, s[1] + Math.sin(a) * len); ctx.stroke();
        }
      }
    }
    ctx.globalCompositeOperation = 'source-over';
  }

  // ---------- the state of the whole picture at t ----------
  function stateAt(t) {
    const d = K.dOf(t), tt = K.twos(t);
    const cam = camAt(t);
    const st = new Map();
    st.set(L.title, titleState(d));
    st.set(L.frame, frameState(d));
    st.set(L.code, codeState(d));
    for (const [n, dp] of Object.entries(POP)) { const lv = popLv(d, dp); st.set(L.hero.T[n], lv > 0 ? { lv } : null); }
    const ap = armPos(d);
    L.hero.arms.forEach((tb, k) => st.set(tb, ap === k ? { lv: popLv(d, ARM_POP) || 1 } : null));
    L.hero.spats.forEach((tb, k) => st.set(tb, ap === k ? { lv: popLv(d, ARM_POP) || 1 } : null));
    st.set(L.neon, ignite(L.neon, d, NEON0, 5));
    st.set(L.sub, ignite(L.sub, d, SUB0, 5, [0.3, 1.0]));
    const surge = SURGE[d] || 1, flash = FLASH[d] || 0;
    // motion blur of the truck: camera travel during a 180° shutter (half a frame)
    const sh = 0.5 / 24;
    const blur = moving(t) ? Math.abs(camAt(t + sh / 2).x - camAt(t - sh / 2).x) * cam.zoom : 0;
    return { t, d, tt, cam, st, surge, flash, blur };
  }

  // ---------- 2D layers (software canvases: the same raster in every browser launch) ----------
  let cvG, cvS, cvE, gG, gS, gE, lastKey = null;
  function makeLayers() {
    const mk = (w, h) => { const c = document.createElement('canvas'); c.width = w; c.height = h; return c; };
    cvG = mk(W, H); cvS = mk(W / 2, H / 2); cvE = mk(W, H);
    gG = cvG.getContext('2d', { willReadFrequently: true });
    gS = cvS.getContext('2d', { willReadFrequently: true });
    gE = cvE.getContext('2d', { willReadFrequently: true });
    G.__layers = { G: cvG, S: cvS, E: cvE };          // for render/probe.py --layers (debug)
  }
  function layerKey(S) {
    const parts = [S.cam.x.toFixed(2), S.cam.zoom.toFixed(4)];
    for (const tb of L.all) {
      const s = S.st.get(tb);
      if (!s) { parts.push('0'); continue; }
      const lv = tb.sections.filter(sc => sc.kind !== 'black').map(sc => (typeof s.lv === 'function' ? s.lv(sc.sec) : s.lv).toFixed(3)).join(',');
      parts.push(lv + '|' + (s.front != null ? s.front.toFixed(1) : '') + (s.head ? 'h' : ''));
    }
    const age = S.tt - TURN;
    parts.push(age >= 0 && age <= 0.8 ? 'sp' + S.tt.toFixed(4) : '');
    return parts.join(';');
  }
  // 2D context state survives between frames: without a reset the first frame of a page draws with the defaults
  // (lineCap 'butt') and every later frame with whatever the previous one left ('round') -> renderAt depends on history
  function resetCtx(c) {
    if (typeof c.reset === 'function') c.reset();
    c.setTransform(1, 0, 0, 1, 0, 0); c.globalAlpha = 1; c.globalCompositeOperation = 'source-over';
    c.lineCap = 'round'; c.lineJoin = 'round'; c.lineWidth = 1; c.miterLimit = 10; c.setLineDash([]); c.filter = 'none';
  }
  function drawLayers(S) {
    const z = S.cam.zoom, tx = W / 2 - S.cam.x * z, ty = H / 2 - S.cam.y * z;
    resetCtx(gG); resetCtx(gS); resetCtx(gE);
    gG.setTransform(1, 0, 0, 1, 0, 0); gG.clearRect(0, 0, W, H);
    gS.setTransform(1, 0, 0, 1, 0, 0); gS.fillStyle = '#000'; gS.fillRect(0, 0, W / 2, H / 2);
    gE.setTransform(1, 0, 0, 1, 0, 0); gE.fillStyle = '#000'; gE.fillRect(0, 0, W, H);
    const vis = L.all.filter(tb => tb.visible(S.cam, W, H)).sort((a, b) => a.z - b.z);
    gG.setTransform(z, 0, 0, z, tx, ty);
    for (const tb of vis) tb.drawStandoffs(gG);
    for (const tb of vis) tb.drawGlass(gG, S.st.get(tb));
    gS.setTransform(z / 2, 0, 0, z / 2, tx / 2, ty / 2);
    for (const tb of vis) tb.drawShadow(gS);
    gE.setTransform(z, 0, 0, z, tx, ty);
    for (const tb of vis) tb.drawEmission(gE, S.st.get(tb));
    drawSparks(gE, S.tt);
  }

  // ---------- look constants ----------
  const LOOK = {
    gainE: 9.0, spill: 0.75, amb: 0.030, sheen: 0.9, exposure: 1.0, bloomK: 0.24, upW: 0.82, glassAmb: 1.3,
    street: [0.45 * 0.16, 0.55 * 0.16, 0.85 * 0.16], streetPos: [900, -1500, 1100], flashCol: [0.75, 0.82, 1.0],
  };
  for (const k of Object.keys(LOOK)) if (QS.has(k)) LOOK[k] = QS.get(k).includes(',') ? QS.get(k).split(',').map(Number) : +QS.get(k);
  G.LOOK = LOOK;

  let R = null;
  function renderAt(t) {
    const S = stateAt(t);
    const key = layerKey(S);
    let layers = null;
    if (key !== lastKey) { drawLayers(S); layers = { G: cvG, S: cvS, E: cvE }; lastKey = key; }
    const over = (S.surge - 1) / 2.4;                     // 0..1 share of the surge: the lens glow swells with it
    R.render({
      cam: S.cam, gainE: LOOK.gainE * S.surge, flash: S.flash, flashCol: LOOK.flashCol, spill: LOOK.spill, amb: LOOK.amb,
      sheen: LOOK.sheen, street: LOOK.street, streetPos: LOOK.streetPos, glassAmb: LOOK.glassAmb,
      flashPos: [L.frameBox.x0 + L.frameBox.w * 0.5, L.frameBox.y0 + L.frameBox.h * 0.3, 620],
      exposure: LOOK.exposure * (1 + 0.18 * S.flash), bloomK: LOOK.bloomK * (1 + 2.2 * over), upW: LOOK.upW,
      blurLen: S.blur, blurDir: [1, 0], groundY: (GROUND_Y - S.cam.y) * S.cam.zoom + H / 2,
    }, layers);
  }

  // ---------- cue sheet: every event that is drawn also writes its sound ----------
  function SETUP() {
    CUES.length = 0;
    // s1: the light writes the title (sweep 0..7), stutter 8..11, the faulty «о» 20..22
    cueD(0, 'ign', 1.0, { d: 0.67 }); cueD(0, 'hum', 0.5);
    [[8, 'flick_off'], [9, 'flick_on'], [10, 'flick_dim'], [11, 'flick_on']].forEach(([d, k]) => cueD(d, k, 0.9));
    cueD(20, 'flick_off', 0.55); cueD(22, 'flick_dim', 0.5); cueD(23, 'flick_on', 0.55);
    // s2: frame sweep 29..32, dip 33, on 34; prompt 33; typing 36..46; charge 50..52
    cueD(29, 'ign', 0.75, { d: 0.33 }); cueD(33, 'flick_dim', 0.7); cueD(33, 'tink', 0.8); cueD(34, 'flick_on', 0.8); cueD(34, 'hum', 0.65);
    for (let i = 0; i < 11; i++) cueD(TYPE0 + i, 'key', 1, { p: i });
    cueD(50, 'charge', 1);
    // the turn: Enter + surge + sparks; the whip pan; title and frame stressed
    cueD(53, 'click', 1); cueD(53, 'surge', 1); cueD(53, 'sparks', 1); cueD(53, 'hum', 1.0);
    cue24(MOVE0, 'whoosh', 1);
    cueD(55, 'flick_off', 0.45); cueD(56, 'flick_on', 0.4);
    // s3: the hero pops on, tube by tube (pitch rises), then the wave (an arm relay every switch)
    const pops = [...new Set([...Object.values(POP), ARM_POP])].sort((a, b) => a - b);
    pops.forEach((d, i) => cueD(d, 'pop', 1, { p: i }));
    cueD(59, 'hum', 0.85);
    let prev = armPos(WAVE0 - 1);
    for (let d = WAVE0; d <= WAVE1 + 1; d++) { const a = armPos(d); if (a !== prev) cueD(d, 'arm', 0.9, { p: a }); prev = a; }
    cueD(NEON0, 'ign', 1.0, { d: 0.42 }); [[NEON0 + 5, 'flick_off'], [NEON0 + 6, 'flick_on'], [NEON0 + 7, 'flick_dim'], [NEON0 + 8, 'flick_on']].forEach(([d, k]) => cueD(d, k, 0.85));
    cueD(SUB0, 'ign', 0.6, { d: 0.42 }); cueD(SUB0 + 5, 'flick_dim', 0.6); cueD(SUB0 + 6, 'flick_on', 0.6);
    cueD(NEON0 + 8, 'hum', 1.0);
    cueD(84, 'settle', 1);
  }

  function init() {
    buildSigns(); buildSparks(); makeLayers();
    R = G.NEONGL.make(document.getElementById('cv'), W, H);
    SETUP();
  }

  G.NEON_SCENE = { init, renderAt: t => renderAt(t), stateAt, L, camAt, TURN, LOOK };
  G.renderAt = t => renderAt(t);
  // frame copy key for render.py: a light state is held for two frames (twos); during the truck every frame differs
  G.frameKey = t => (moving(t) ? 'f' + Math.round(t * 24) : 'd' + K.dOf(t));
})(window);
