// scenes.js — style test «Аниме» (code-cartoon, 05.10.2026): 10.0 s, 16:9, 24 fps, no voice.
// Story: 0–2.4 s the title «Мультик кодом» pops in like an anime series logo over a summer sky and flies into the
// header of an isekai «status window», where `hero.wave()` is typed (cold blue, 2.4–4.4 s). 4.417 s Enter = impact:
// one drawing black with white speed lines, one drawing white with the hero's black silhouette, then a warm sunburst,
// the egg-Socrates pops in (squash & stretch), glasses glint, waves, «ehehe» with a sweat drop; a light wipe opens the
// magic-hour sky and the camera pulls back to the eyecatch poster «Аниме» (7.0–10.0 s).
// Timing model (koma): drawings on twos (12/s) until the poster, the poster hold on threes (8/s: twinkles only); the
// camera moves with the drawings. Everything is a pure function of t; random only from K.rngOf; no state between
// frames (layers are cleared every frame, caches are filled in SETUP).
'use strict';
const { clamp, lerp, inv, E } = K;
const CUES = []; window.CUES = CUES;
// a cue snaps UP to the twos grid: the drawing it belongs to appears on the next 1/12 s, the sound never leads it
const cue = (t, k, g = 1, extra) => CUES.push(Object.assign({ t: +(Math.ceil(t * 12 - 1e-6) / 12).toFixed(3), k, g }, extra || {}));
const Dt = n => n / 12;                                       // drawing number -> seconds
const SC = TIMING.scenes;
// first drawing at or after a time, with a tolerance: timing.json keeps 6 decimals, 4.416667 * 12 = 53.000004 and a
// strict ceil gives drawing 54 (the impact frame landed one drawing late in round 1)
const dAtTol = t => Math.ceil(t * 12 - 1e-3);
const S2_D = dAtTol(SC[1].start), TURN_D = dAtTol(TIMING.turn.t), POSTER_D = dAtTol(SC[3].start);   // 29, 53, 84

// ---------------------------------------------------------------- timeline, in drawings (12 per second)
const T = {
  w1: -2, w2: 6,                     // first letters of «Мультик» / «кодом» (the cover frame already shows «Му»)
  sweep: 12, twinkle: 14,            // glint across the logo, sparkle on it
  fly0: 21, fly1: 27,                // the title flies into the window header
  open0: 23, open1: 25, unfold1: 28, // window: a light line opens, then the panel unfolds
  prompt: 30,
  keys: [31, 32, 33, 34, 36, 37, 38, 39, 40, 42, 43],   // h e r o . w a v e ( )
  pulse: 45, press: 50,              // Enter key glows, then goes down: the «tame» (溜め) before the hit
  turn: TURN_D, sil: TURN_D + 1, color: TURN_D + 2,     // 53 black impact, 54 white silhouette, 55 colour
  surprise: 56, push1: 63, glint: 62, blink: 66,
  wave0: 59, sweat0: 70, sweat1: 79,
  wipe0: 73, wipe1: 76, pull0: 73, pull1: 78,       // the pull-back is out before the logo letters land (no overlap)
  logo: 78, kana: 82, brand0: 81, brand1: 83,
  poster: POSTER_D,
};
const CODE_STR = '> hero.wave()';
const CODE_COL = ['#7FE3FF', '#7FE3FF', '#FFFFFF', '#FFFFFF', '#FFFFFF', '#FFFFFF', '#FFFFFF', '#FFE46E', '#FFE46E', '#FFE46E', '#FFE46E', '#FF92CF', '#FF92CF'];
const charDrawing = i => (i < 2 ? T.prompt : T.keys[i - 2]);

// ---------------------------------------------------------------- layout (world units = px at zoom 1, origin centre)
const TITLE = { w1: { cx: -80, by: -28 }, w2: { cx: 175, by: 190 } };
const WIN = { x: 0, y: 40, w: 1300, h: 440, head: 96 };
const WX0 = WIN.x - WIN.w / 2, WY0 = WIN.y - WIN.h / 2;        // -650, -180
const HEAD = { x: WX0 + 46, by: WY0 + 70, size: 74 };          // header «Мультик кодом»: cap 0.7 * 74 = 52 px
const CODE = { x: WX0 + 74, by: WY0 + WIN.head + 210, size: 104 };   // `> hero.wave()`: cap 0.73 * 104 = 76 px
const KEY = { x: WX0 + WIN.w - 172, y: WY0 + WIN.head + 172, w: 168, h: 128 };
const HERO = { x: -540, y: 335, s: 1.55 };                     // feet on the hilltop of the poster
const FACE = [HERO.x, HERO.y - (430 - 215) * HERO.s];          // (-540, 2)
// screen px: logo centre/baseline, brand baseline, kana right end/baseline — the logo and the brand inside the 10 % box
// (x 192..1728: titles and CTAs, frame-checks 3.3), round 3 had the logo out to x 1830
const POSTER = { lx: 1228, lby: 604, bby: 714, kx: 1690, kby: 396, brand: 68 };
const LIGHT = [0.6, -0.8];                                     // one light for the hero in s3 and s4 (upper right)

const LOGO_COOL = { font: 'Black', size: 229, cap: 0.7, skew: -0.14, align: 'left',
  fill: [[0, '#FFFFFF'], [0.52, '#FFFFFF'], [0.52, '#C2EDFF'], [1, '#5FBCFF']], inner: { w: 18, color: '#2468E8' },
  outer: { w: 40, color: '#121B48' }, shadow: { dx: 10, dy: 12, color: 'rgba(18,27,72,0.45)' } };
const LOGO_WARM = { font: 'Black', size: 262, cap: 0.7, skew: -0.14, align: 'center', rot: -0.035,
  fill: [[0, '#FFF9C9'], [0.5, '#FFE27A'], [0.5, '#FFB13D'], [1, '#FF5E7E']], inner: { w: 20, color: '#FFFFFF' },
  outer: { w: 42, color: '#3A1F5C' }, shadow: { dx: 11, dy: 13, color: 'rgba(58,31,92,0.6)' } };

const SKY_DAY = [[0, '#1C66E0'], [0.42, '#4A97FF'], [0.78, '#A2D6FF'], [1, '#DFF5FF']];
const SKY_DUSK = [[0, '#27317C'], [0.3, '#6A4EAD'], [0.56, '#E26B96'], [0.8, '#FFA463'], [1, '#FFD68A']];
const CL_DAY = { shade: '#9DB7E2', mid: '#DCE8F8', lit: '#FFFFFF', rim: '#FFFFFF', dark: '#7C96CA', light: [0.45, -0.7, 0.55] };
const CL_FAR = { shade: '#B9CDEE', mid: '#E3EDFA', lit: '#FFFFFF', rim: '#FFFFFF', dark: '#A3B8E0', light: [0.45, -0.7, 0.55], baseK: 0.5 };
const CL_DUSK = { shade: '#7A60A6', mid: '#DD86A4', lit: '#FFC493', rim: '#FFF0C4', dark: '#4C3E80', light: [0.85, -0.35, 0.4] };
const CL_DUSKFAR = { shade: '#8C70B0', mid: '#E596AC', lit: '#FFCB9C', rim: '#FFEFC8', dark: '#6A5694', light: [0.85, -0.35, 0.4], baseK: 0.45 };
const FLARE_DAY = { core: '#FFFFFF', halo: '#CDEBFF', ray: '#E8F6FF', ghosts: ['#9FE0FF', '#FFD9F0', '#B8FFE6', '#FFF0B0', '#C9C4FF'], seed: 3, rays: 10, rayLen: 260, rayA: 0.3 };
const FLARE_DUSK = { core: '#FFF6E0', halo: '#FFB070', ray: '#FFE2B0', ghosts: ['#FF9FB8', '#FFD27A', '#C7A6FF', '#FF8A5C'], seed: 4, rays: 12, rayLen: 340, rayA: 0.32 };
// clouds: [sprite key, world x, world y (anchor = bottom centre), scale, parallax 0..1]
const DAY_CLOUDS = [['f1', -560, -250, 1, 0.35], ['f2', 330, -330, 1, 0.35], ['m2', -640, 600, 1, 0.75], ['m1', 660, 560, 1, 0.8], ['n1', 40, 720, 1, 1]];
const DUSK_CLOUDS = [['df', 120, -300, 1, 0.4], ['db', -380, -110, 1, 0.65], ['da', 600, 560, 1, 0.85]];

let SPR = {}, W1 = 0, W2 = 0, WSP = 0;

function SETUP() {
  // baked once per page: clouds in two palettes (the same skies the scenes use)
  const spec = {
    f1: { seed: 11, w: 560, h: 150, n: 6, top: 1, edge: 7, base: 4, rise: 0.26 }, f2: { seed: 12, w: 460, h: 130, n: 6, top: 1, edge: 6, base: 4, rise: 0.24 },
    m1: { seed: 3, w: 1000, h: 560, n: 8, top: 4, rise: 0.55 }, m2: { seed: 4, w: 1150, h: 480, n: 9, top: 4, rise: 0.48 },
    n1: { seed: 5, w: 1700, h: 330, n: 11, top: 3, rise: 0.38, edge: 18, base: 7 },
    da: { seed: 6, w: 1150, h: 400, n: 9, top: 3, rise: 0.45 }, db: { seed: 7, w: 760, h: 270, n: 7, top: 3, rise: 0.42 },
    df: { seed: 8, w: 520, h: 140, n: 6, top: 1, edge: 7, base: 4, rise: 0.26 },
  };
  for (const k of ['f1', 'f2']) SPR[k] = CEL.cloudSprite(spec[k], CL_FAR);
  for (const k of ['m1', 'm2', 'n1']) SPR[k] = CEL.cloudSprite(spec[k], CL_DAY);
  SPR.da = CEL.cloudSprite(spec.da, CL_DUSK); SPR.db = CEL.cloudSprite(spec.db, CL_DUSK); SPR.df = CEL.cloudSprite(spec.df, CL_DUSKFAR);
  W1 = CEL.textWidth(ctx, 'Мультик', 'Black', LOGO_COOL.size); W2 = CEL.textWidth(ctx, 'кодом', 'Black', LOGO_COOL.size); WSP = CEL.textWidth(ctx, ' ', 'Black', LOGO_COOL.size);

  // ---- the cue sheet: every event that is drawn also writes its sound (same constants)
  Array.from('Мультик').forEach((ch, i) => { if (T.w1 + i >= 0) cue(Dt(T.w1 + i), 'pop', 0.55, { n: i }); });
  Array.from('кодом').forEach((ch, i) => cue(Dt(T.w2 + i), 'pop', 0.55, { n: i + 7 }));
  cue(Dt(T.sweep), 'shine', 0.5); cue(Dt(T.twinkle), 'twinkle', 0.45);
  cue(Dt(T.fly0), 'whoosh', 0.55); cue(Dt(T.open0), 'pling', 0.7);
  for (let i = 0; i < CODE_STR.length; i++) if (CODE_STR[i] !== ' ' && i !== 0) cue(Dt(charDrawing(i)), 'pip', 0.6, { n: i });
  cue(Dt(T.prompt), 'pip', 0.45, { n: 0 });
  cue(Dt(T.pulse), 'riser', 0.75, { d: Dt(T.turn - T.pulse) });
  cue(Dt(T.press), 'key', 0.7);
  cue(Dt(T.turn), 'click', 0.85); cue(Dt(T.turn), 'bam', 1.0); cue(Dt(T.turn), 'crash', 0.7);
  cue(Dt(T.sil), 'flash', 0.5);
  cue(Dt(T.color), 'boing', 0.75); cue(Dt(T.color), 'burst', 0.6);
  cue(Dt(T.surprise), 'surprise', 0.5);
  cue(Dt(T.glint), 'kirin', 0.85);
  for (const d of [63, 67, 71, 75, 79]) cue(Dt(d), 'swish', 0.32);
  cue(Dt(T.sweat0), 'drop', 0.5);
  cue(Dt(T.wipe0), 'wipe', 0.7);
  Array.from('Аниме').forEach((ch, i) => cue(Dt(T.logo + i), 'pop', 0.6, { n: i + 4 }));
  cue(Dt(T.kana), 'shing', 0.85); cue(Dt(T.brand0 + 1), 'swish', 0.4);
  cue(Dt(T.poster), 'chime', 0.75);
  for (const t of [7.75, 8.5, 9.25]) cue(t, 'twinkle', 0.3);   // poster twinkles: multiples of 1/4 s (twos AND threes grid)
}

// ---------------------------------------------------------------- camera
function setCam(c, sh = [0, 0]) {
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.translate(CW / 2 + sh[0], CH / 2 + sh[1]);
  ctx.scale(c.zoom, c.zoom);
  if (c.rot) ctx.rotate(c.rot);
  ctx.translate(-c.x, -c.y);
}
function toScreen(c, p, sh = [0, 0]) {
  const cs = Math.cos(c.rot || 0), sn = Math.sin(c.rot || 0), dx = p[0] - c.x, dy = p[1] - c.y;
  return [CW / 2 + sh[0] + (dx * cs - dy * sn) * c.zoom, CH / 2 + sh[1] + (dx * sn + dy * cs) * c.zoom];
}
const lerpCam = (a, b, k) => ({ x: lerp(a.x, b.x, k), y: lerp(a.y, b.y, k), zoom: Math.exp(lerp(Math.log(a.zoom), Math.log(b.zoom), k)), rot: lerp(a.rot || 0, b.rot || 0, k) });
// pre-turn: a slow push, then the «tame»: a faster push toward the Enter key
function camPre(d) {
  let z = 1 + 0.035 * clamp(d / 44), x = 0;
  const y = lerp(0, 30, E.ioQ(inv(19, 29, d)));
  if (d > 44) { const k = E.inQ(inv(44, 52, d)); z = lerp(1.035, 1.11, k); x = lerp(0, 150, k); }
  return { x, y, zoom: z };
}
const SHOT_B0 = { x: FACE[0] + 20, y: FACE[1] + 40, zoom: 1.13, rot: 0.06 };
const SHOT_B1 = { x: FACE[0], y: FACE[1] + 10, zoom: 1.5, rot: 0 };
const WIDE = { x: 0, y: 0, zoom: 1, rot: 0 };
function camHero(d) {
  let c = lerpCam(SHOT_B0, SHOT_B1, E.outC(inv(T.sil, T.push1, d)));
  c = lerpCam(c, { x: FACE[0], y: FACE[1] + 4, zoom: 1.53, rot: 0 }, inv(T.push1, T.pull0, d) * 0.6);   // a slow creep while he waves
  if (d > T.pull0) c = lerpCam(c, WIDE, E.ioC(inv(T.pull0, T.pull1, d)));
  return c;
}
// screen shake after the hit: whole pixels, decaying (on twos)
const SHAKE = { 53: [22, -10], 54: [-15, 8], 55: [9, -4], 56: [-5, 3], 57: [3, -1], 58: [-1, 1] };
const shakeAt = d => SHAKE[d] || [0, 0];

// ---------------------------------------------------------------- backgrounds
function clouds(list, cam, drift) {
  for (const [k, x, y, s, p] of list) {
    setCam({ x: cam.x * p, y: cam.y * p, zoom: 1 + (cam.zoom - 1) * p, rot: (cam.rot || 0) * p }, cam.sh || [0, 0]);
    CEL.drawCloud(ctx, SPR[k], x + drift * p, y, s);
  }
}
function daySky(cam, d) {
  CEL.sky(ctx, CW, CH, SKY_DAY, cam.y * 0.15);
  clouds(DAY_CLOUDS, cam, d * 2.2);                           // drift 26 px/s at parallax 1 (on twos)
}
function duskWorld(cam) {
  CEL.sky(ctx, CW, CH, SKY_DUSK, cam.y * 0.15);
  // the low sun behind the big cloud: its glow first, the flare streaks come last (over everything)
  const sun = toScreen({ x: cam.x * 0.85, y: cam.y * 0.85, zoom: 1 + (cam.zoom - 1) * 0.85 }, [880, 300]);
  ctx.save(); ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.globalCompositeOperation = 'lighter';
  const g = ctx.createRadialGradient(sun[0], sun[1], 0, sun[0], sun[1], 620);
  g.addColorStop(0, 'rgba(255,236,190,0.95)'); g.addColorStop(0.12, 'rgba(255,200,130,0.6)'); g.addColorStop(0.5, 'rgba(255,140,110,0.18)'); g.addColorStop(1, 'rgba(255,120,120,0)');
  ctx.fillStyle = g; ctx.fillRect(0, 0, CW, CH); ctx.restore();
  clouds(DUSK_CLOUDS, cam, 0);
  setCam(cam, cam.sh || [0, 0]);
  hill();
}
// the hill of the poster: a dusk-purple mass with a warm rim on the ridge and grass tufts (cel: flat + one band)
function hill() {
  const ridge = PEN.spline([[-1200, 470], [-960, 400], [-760, 352], [-540, 336], [-330, 352], [-60, 420], [300, 520], [760, 640]], 10);
  const p = PEN.toPath(ridge.concat([[900, 900], [-1300, 900]]));
  const far = PEN.toPath(PEN.spline([[-200, 600], [200, 540], [600, 500], [1000, 520], [1300, 560]], 8).concat([[1400, 900], [-300, 900]]));
  ctx.fillStyle = '#5B4486'; ctx.fill(far);
  ctx.save(); ctx.clip(far); ctx.fillStyle = '#FFAE73'; const fr = new Path2D(); fr.rect(-2000, -2000, 4000, 4000); fr.addPath(far, CEL.mv(-6, 7)); ctx.clip(fr, 'evenodd'); ctx.fillRect(-1500, 0, 3000, 1000); ctx.restore();
  ctx.fillStyle = '#3A2C5E'; ctx.fill(p);
  ctx.save(); ctx.clip(p);                                   // rim light on the ridge facing the sun
  const rim = new Path2D(); rim.rect(-2000, -2000, 4000, 4000); rim.addPath(p, CEL.mv(-10, 9));
  ctx.clip(rim, 'evenodd'); ctx.fillStyle = '#FF9F6A'; ctx.fillRect(-1500, 0, 3000, 1000);
  ctx.restore();
  CEL.stroke(ctx, PEN.toPath(ridge, false), 3, '#24183E');
  const r = K.rngOf('grass');
  for (let i = 0; i < 46; i++) {                              // tufts along the ridge (fixed: the hill does not boil)
    const u = r(), h = 14 + r() * 26, lean = (r() - 0.5) * 0.6, w = 5 + r() * 4;
    const q = ridge[Math.floor(u * (ridge.length - 1))];
    if (Math.abs(q[0] - HERO.x) < 70) continue;               // keep the feet clear
    const blade = [[q[0] - w, q[1] + 4], [q[0] + Math.sin(lean) * h, q[1] - Math.cos(lean) * h], [q[0] + w * 0.6, q[1] + 4]];
    ctx.fillStyle = '#3A2C5E'; ctx.fill(PEN.toPath(blade));
    CEL.line(ctx, [[q[0] + 1, q[1] + 2], [q[0] + Math.sin(lean) * h * 0.92, q[1] - Math.cos(lean) * h * 0.92]], 1.6, '#FF9F6A');
  }
}
// warm sunburst behind the hero after the hit: radial gradient + slowly turning light wedges + concentration lines
function sunburst(cx, cy, d, lineA) {
  ctx.save(); ctx.setTransform(1, 0, 0, 1, 0, 0);
  const g = ctx.createRadialGradient(cx, cy, 0, cx, cy, 1350);
  g.addColorStop(0, '#FFF8D2'); g.addColorStop(0.16, '#FFE07C'); g.addColorStop(0.42, '#FFA24C'); g.addColorStop(0.72, '#FF6C6C'); g.addColorStop(1, '#D9437F');
  ctx.fillStyle = g; ctx.fillRect(0, 0, CW, CH);
  const rot = d * 0.035, p = new Path2D();
  for (let i = 0; i < 18; i++) { const a = rot + i / 18 * CEL.TAU; p.moveTo(cx, cy); p.arc(cx, cy, 2400, a, a + CEL.TAU / 36); p.closePath(); }
  ctx.fillStyle = 'rgba(255,255,255,0.12)'; ctx.fill(p);
  ctx.restore();
  if (lineA > 0) CEL.speedLines(ctx, CW, CH, cx, cy, { n: 120, r0: 380, wMin: 3, wMax: 30, color: '#FFFFFF', alpha: lineA, seed: 7, d });
}

// ---------------------------------------------------------------- the title, the window, the code
const popState = (d, d0) => {
  const k = d - d0;
  if (k < 0) return { a: 0 };
  const S = [1.34, 0.9, 1.07, 0.98], DY = [-22, 7, -2, 0];
  return k < 4 ? { s: S[k], dy: DY[k], flash: k === 0 ? 1 : 0, a: 1 } : { s: 1, dy: 0, flash: 0, a: 1 };
};
function drawWord(word, i0, d, x, by, s, sweepK) {
  ctx.save(); ctx.translate(x, by); ctx.scale(s, s);
  CEL.logo(ctx, word, 0, 0, LOGO_COOL, i => popState(d, i0 + i));
  ctx.restore();
}
// title: two staggered words (s1) flying into the header (end of s1, s2); the glint sweep runs on a layer
function title(d, cam) {
  const k1 = E.ioC(inv(T.fly0, T.fly1 - 1, d)), k2 = E.ioC(inv(T.fly0 + 1, T.fly1, d)), s = HEAD.size / LOGO_COOL.size;
  const a = { x: lerp(TITLE.w1.cx - W1 / 2, HEAD.x, k1), by: lerp(TITLE.w1.by, HEAD.by, k1), s: lerp(1, s, k1) };
  const b = { x: lerp(TITLE.w2.cx - W2 / 2, HEAD.x + (W1 + WSP) * s, k2), by: lerp(TITLE.w2.by, HEAD.by, k2), s: lerp(1, s, k2) };
  const sweep = d >= T.sweep && d < T.sweep + 5;
  if (!sweep) {
    drawWord('Мультик', T.w1, d, a.x, a.by, a.s); drawWord('кодом', T.w2, d, b.x, b.by, b.s);
  } else {                                                    // a diagonal glint crosses the letters (layer + source-atop)
    const L = CEL.layer('title', CW, CH), main = window.ctx;
    window.ctx = L.x; setCam(cam);
    drawWord('Мультик', T.w1, d, a.x, a.by, a.s); drawWord('кодом', T.w2, d, b.x, b.by, b.s);
    window.ctx = main;
    const u = (d - T.sweep) / 4, bx = lerp(-200, CW + 300, u);
    L.x.setTransform(1, 0, 0, 1, 0, 0); L.x.globalCompositeOperation = 'source-atop';
    const g = L.x.createLinearGradient(bx - 140, 0, bx + 140, 0);
    g.addColorStop(0, 'rgba(255,255,255,0)'); g.addColorStop(0.45, 'rgba(255,255,255,0.85)'); g.addColorStop(0.55, 'rgba(255,255,255,0.85)'); g.addColorStop(1, 'rgba(255,255,255,0)');
    L.x.fillStyle = g; L.x.transform(1, 0, -0.35, 1, 0, 0); L.x.fillRect(-400, 0, CW + 1200, CH);
    ctx.save(); ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.drawImage(L.c, 0, 0); ctx.restore();
    setCam(cam);
  }
  if (d >= T.twinkle && d < T.fly0) {                         // sparkles on the logo corners
    const k = d - T.twinkle, R = [0.5, 1, 0.8, 0.55, 0.35, 0.2, 0.1][Math.min(6, k)];
    CEL.kira(ctx, TITLE.w1.cx - W1 / 2 + 8, TITLE.w1.by - 168, 64 * R, { glow: '#BFF0FF', rot: 0.15, cross: true });
    const k2 = d - T.twinkle - 2;
    if (k2 >= 0) CEL.kira(ctx, TITLE.w2.cx + W2 / 2 + 22, TITLE.w2.by - 150, 48 * [0.6, 1, 0.7, 0.4, 0.2][Math.min(4, k2)], { glow: '#FFE9FF', rot: -0.2 });
  }
}
function winShape(x0, y0, w, h, cut) {
  const p = new Path2D();
  p.moveTo(x0 + cut, y0); p.lineTo(x0 + w - 12, y0); p.lineTo(x0 + w, y0 + 12); p.lineTo(x0 + w, y0 + h - cut);
  p.lineTo(x0 + w - cut, y0 + h); p.lineTo(x0 + 12, y0 + h); p.lineTo(x0, y0 + h - 12); p.lineTo(x0, y0 + cut); p.closePath();
  return p;
}
function statusWindow(d) {
  const open = E.outC(inv(T.open0 - 1, T.open1, d)), unfold = E.outBack(inv(T.open1, T.unfold1, d));
  if (open <= 0) return;
  const w = WIN.w * open, h = lerp(8, WIN.h, clamp(unfold, 0, 1.05)), x0 = WIN.x - w / 2, y0 = WIN.y - h / 2, cut = 30 * clamp(unfold);
  const sh = winShape(x0, y0, w, h, cut);
  ctx.lineJoin = 'round';
  for (const [lw, a] of [[26, 0.08], [14, 0.16], [7, 0.32]]) { ctx.strokeStyle = `rgba(120,225,255,${a})`; ctx.lineWidth = lw; ctx.stroke(sh); }
  const g = ctx.createLinearGradient(0, y0, 0, y0 + h);
  g.addColorStop(0, 'rgba(14,36,98,0.88)'); g.addColorStop(1, 'rgba(28,74,168,0.82)');
  ctx.fillStyle = g; ctx.fill(sh);
  ctx.save(); ctx.clip(sh);
  ctx.fillStyle = 'rgba(150,225,255,0.05)';
  for (let y = y0 + 3; y < y0 + h; y += 7) ctx.fillRect(x0, y, w, 2);   // hologram scan lines
  if (unfold > 0.2) {
    const hh = WIN.head * clamp(unfold);
    ctx.fillStyle = 'rgba(6,16,52,0.6)'; ctx.fillRect(x0, y0, w, hh);
    ctx.fillStyle = '#7FE6FF'; ctx.fillRect(x0, y0 + hh - 3, w, 3);
    for (let i = 0; i < 3; i++) {                            // three diamonds in the header
      const cx = x0 + w - 60 - i * 40, cy = y0 + hh / 2;
      ctx.fillStyle = i === 0 ? '#FF92CF' : '#7FE6FF'; ctx.beginPath(); ctx.moveTo(cx, cy - 11); ctx.lineTo(cx + 11, cy); ctx.lineTo(cx, cy + 11); ctx.lineTo(cx - 11, cy); ctx.closePath(); ctx.fill();
    }
  }
  if (unfold >= 1 && d >= T.unfold1) {                       // hologram scan line through the body, once a second (on twos)
    const yy = WY0 + WIN.head + ((d - T.unfold1) % 12) / 12 * (WIN.h - WIN.head);
    const gs = ctx.createLinearGradient(0, yy - 38, 0, yy);
    gs.addColorStop(0, 'rgba(140,230,255,0)'); gs.addColorStop(1, 'rgba(140,230,255,0.16)');
    ctx.fillStyle = gs; ctx.fillRect(x0, yy - 38, w, 38);
    ctx.fillStyle = 'rgba(190,245,255,0.35)'; ctx.fillRect(x0, yy, w, 3);
  }
  const sg = ctx.createLinearGradient(x0, y0, x0 + w * 0.5, y0 + h);   // glass sheen
  sg.addColorStop(0, 'rgba(255,255,255,0.10)'); sg.addColorStop(0.35, 'rgba(255,255,255,0.0)');
  ctx.fillStyle = sg; ctx.fillRect(x0, y0, w, h);
  ctx.restore();
  ctx.strokeStyle = '#A6F0FF'; ctx.lineWidth = 3.5; ctx.stroke(sh);
  if (unfold > 0.6) {                                         // corner brackets
    const L = 46, o = 14;
    ctx.strokeStyle = '#E8FBFF'; ctx.lineWidth = 5; ctx.lineCap = 'round';
    for (const [cx, cy, sx, sy] of [[x0 - o, y0 - o, 1, 1], [x0 + w + o, y0 - o, -1, 1], [x0 - o, y0 + h + o, 1, -1], [x0 + w + o, y0 + h + o, -1, -1]]) {
      ctx.beginPath(); ctx.moveTo(cx, cy + sy * L); ctx.lineTo(cx, cy); ctx.lineTo(cx + sx * L, cy); ctx.stroke();
    }
  }
}
function codeLine(d) {
  if (d < T.prompt) return null;
  ctx.save();
  ctx.font = `${CODE.size}px 'CodeB'`; ctx.textBaseline = 'alphabetic';
  const cw = ctx.measureText('M').width;
  let n = 0;
  for (let i = 0; i < CODE_STR.length; i++) if (d >= charDrawing(i)) n = i + 1;
  for (let i = 0; i < n; i++) {
    const ch = CODE_STR[i]; if (ch === ' ') continue;
    const k = d - charDrawing(i), s = k === 0 ? 1.3 : k === 1 ? 0.94 : 1;
    const x = CODE.x + i * cw + cw / 2, y = CODE.by;
    ctx.save(); ctx.translate(x, y - CODE.size * 0.36); ctx.scale(s, s); ctx.translate(-cw / 2, CODE.size * 0.36);
    ctx.shadowColor = 'rgba(110,215,255,0.95)'; ctx.shadowBlur = 16; ctx.fillStyle = CODE_COL[i]; ctx.fillText(ch, 0, 0);
    ctx.shadowBlur = 0; ctx.fillText(ch, 0, 0);
    ctx.restore();
  }
  const lastKey = T.keys[T.keys.length - 1];
  const typing = d <= lastKey, on = typing || Math.floor((d - lastKey) / 3) % 2 === 1;
  const cx = CODE.x + n * cw + 6;
  if (on && d < T.press) { ctx.fillStyle = 'rgba(127,227,255,0.9)'; ctx.fillRect(cx, CODE.by - CODE.size * 0.76, cw * 0.62, CODE.size * 0.9); }
  ctx.restore();
  return { x1: cx, cw };
}
function enterKey(d) {
  const ap = E.outBack(inv(T.unfold1 - 1, T.unfold1 + 1, d));
  if (ap <= 0) return;
  const press = d >= T.press ? 1 : 0, glow = d >= T.pulse ? (d >= T.press ? 1 : 0.45 + 0.55 * ((d - T.pulse) % 2)) : 0;
  ctx.save(); ctx.translate(KEY.x, KEY.y + press * 9); ctx.scale(ap, ap);
  const w = KEY.w, h = KEY.h, body = new Path2D(); body.roundRect(-w / 2, -h / 2, w, h, 24);
  if (glow > 0) for (const [lw, a] of [[34, 0.12], [18, 0.25], [8, 0.5]]) { ctx.strokeStyle = `rgba(255,240,170,${a * glow})`; ctx.lineWidth = lw; ctx.stroke(body); }
  ctx.fillStyle = '#0E2462'; ctx.save(); ctx.translate(0, 12 - press * 9); ctx.fill(body); ctx.restore();   // key side
  const g = ctx.createLinearGradient(0, -h / 2, 0, h / 2); g.addColorStop(0, press ? '#5C86FF' : '#3E66D8'); g.addColorStop(1, press ? '#2D4FC0' : '#21419E');
  ctx.fillStyle = g; ctx.fill(body);
  ctx.strokeStyle = glow > 0 ? '#FFF4C0' : '#A6F0FF'; ctx.lineWidth = 4; ctx.stroke(body);
  ctx.strokeStyle = '#FFFFFF'; ctx.lineWidth = 11; ctx.lineCap = 'round'; ctx.lineJoin = 'round';   // ⏎
  ctx.beginPath(); ctx.moveTo(38, -34); ctx.lineTo(38, 14); ctx.lineTo(-30, 14); ctx.stroke();
  ctx.beginPath(); ctx.moveTo(-8, -8); ctx.lineTo(-32, 14); ctx.lineTo(-8, 36); ctx.stroke();
  ctx.restore();
}

// ---------------------------------------------------------------- the hero
function wavePhase(d) {                                       // 1.5 Hz on twos: one swing every 4 drawings
  const amp = inv(T.wave0 - 1, T.wave0 + 3, d) * (1 - E.ioQ(inv(79, 83, d)));
  return { amp, s: Math.sin((d - T.wave0) / 8 * CEL.TAU) };
}
function heroCfg(d) {
  const c = { x: HERO.x, y: HERO.y, s: HERO.s, light: LIGHT, look: [0.08, 0], eyes: 'open', mouth: 'open', open: 0.8, brow: 0.3, shine: 1, blush: 1 };
  const k = d - T.color;                                     // squash & stretch on the entrance (55..58)
  const SY = [1.26, 0.83, 1.07, 1], SX = [0.85, 1.15, 0.97, 1], DY = [-34, 0, -8, 0];
  if (k >= 0 && k < 4) { c.sy = SY[k]; c.sx = SX[k]; c.y += DY[k]; c.ground = k === 0 ? 0.5 : 1; }
  if (d <= T.color + 2) {                                    // surprised «ta-da»: arms up, mouth «o», brows up
    c.armL = { sh: -2.75, el: 0.15 }; c.armR = { sh: -0.75, el: -0.8 }; c.spatAng = 0.35; c.mouth = 'o'; c.brow = 1; c.look = [0.25, -0.7]; c.shine = 0;
  } else {
    const w = wavePhase(d);
    c.armL = { sh: -2.38, el: 0.32 };
    // the forearm swings OUTWARD (el -0.8 .. +0.1): the raised arm never crosses the face
    c.armR = { sh: -1.0 + 0.1 * w.amp * Math.sin((d - T.wave0) / 8 * CEL.TAU + 0.6), el: -0.42 + 0.48 * w.amp * w.s };
    c.spatAng = 0.18 + 0.42 * w.amp * Math.sin((d - T.wave0) / 8 * CEL.TAU - 0.5);
  }
  if (d >= T.surprise && d < T.surprise + 4) c.surprise = [0.6, 1, 0.8, 0.35][d - T.surprise];
  if (d >= T.glint && d < T.glint + 4) c.glint = [0.65, 1, 0.75, 0.3][d - T.glint];
  if (d >= T.blink && d < T.blink + 2) c.blink = [0.85, 1][d - T.blink];
  if (d >= T.sweat0 && d < T.sweat1) {                       // «ehehe»: happy eyes, small open smile, sweat drop
    const j = d - T.sweat0;
    c.eyes = j < 8 ? 'happy' : 'open'; c.open = 0.42; c.brow = 0.75;
    c.sweat = j === 0 ? 0.55 : j < 7 ? 1 : j === 7 ? 0.6 : 0.25; c.sweatSlide = clamp((j - 1) / 6);
  }
  return c;
}
// the hero on a layer: needed for the impact silhouette and for the poster light (para) — cel drawn by HERO_A.draw
function drawHero(cam, sh, cfg, mode) {
  const L = CEL.layer('hero', CW, CH), main = window.ctx;
  L.x.save();
  L.x.setTransform(1, 0, 0, 1, 0, 0); L.x.translate(CW / 2 + sh[0], CH / 2 + sh[1]); L.x.scale(cam.zoom, cam.zoom); if (cam.rot) L.x.rotate(cam.rot); L.x.translate(-cam.x, -cam.y);
  window.ctx = L.x;
  const a = HERO_A.draw(L.x, cfg);
  window.ctx = main;
  L.x.restore();
  if (mode === 'silhouette') {
    L.x.globalCompositeOperation = 'source-in'; L.x.fillStyle = '#140C1C'; L.x.fillRect(0, 0, CW, CH); L.x.globalCompositeOperation = 'source-over';
  }
  ctx.save(); ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.drawImage(L.c, 0, 0);
  if (mode && mode.rim > 0) {
    // rim light of the low sun (リムライト): a band 8..15 px inside the silhouette on the sun side, so the ink line stays
    // dark: H(x) and H(x + 8) and not H(x + 15), shifted along the light direction, painted warm on top
    const R = CEL.layer('rim', CW, CH), z = cam.zoom, [ux, uy] = mode.dir || [0.94, -0.34];
    R.x.drawImage(L.c, 0, 0);
    R.x.globalCompositeOperation = 'destination-out'; R.x.drawImage(L.c, -ux * 15 * z, -uy * 15 * z);
    R.x.globalCompositeOperation = 'destination-in'; R.x.drawImage(L.c, -ux * 8 * z, -uy * 8 * z);
    R.x.globalCompositeOperation = 'source-in'; R.x.fillStyle = mode.color || '#FFE2B4'; R.x.fillRect(0, 0, CW, CH);
    ctx.globalAlpha = mode.rim; ctx.drawImage(R.c, 0, 0); ctx.globalAlpha = 1;
  }
  ctx.restore();
  return a;
}
// world position of the spatula tip for a pose (motion arcs follow it)
function spatTip(c, along = 140) {
  const ap = HERO_A.armPts(Object.assign({}, HERO_A.DEF, c), 'R'), h = ap.hand, a = c.spatAng || 0;
  const lx = h[0] + Math.sin(a) * along, ly = h[1] - Math.cos(a) * along;
  return [HERO.x + lx * HERO.s, HERO.y + ly * HERO.s];
}
// motion arcs (anime «swish» lines) behind the waving spatula: the path of the tip between the last drawing and this one
function motionArcs(d, color) {
  if (d < T.wave0 + 1 || d > 80) return;
  const c0 = heroCfg(d - 1), c1 = heroCfg(d);
  for (const [along, w, a] of [[150, 7, 0.9], [118, 5, 0.6]]) {
    const pts = [];
    for (let k = 0; k <= 8; k++) {
      const u = k / 8, ci = { armR: { sh: lerp(c0.armR.sh, c1.armR.sh, u), el: lerp(c0.armR.el, c1.armR.el, u) }, spatAng: lerp(c0.spatAng, c1.spatAng, u) };
      pts.push(spatTip(ci, along));
    }
    const len = Math.hypot(pts[8][0] - pts[0][0], pts[8][1] - pts[0][1]);
    if (len < 25) continue;
    ctx.globalAlpha = a; CEL.ribbon(ctx, pts, { w, color, t0: 0.85, t1: 0.05, min: 0.05 }); ctx.globalAlpha = 1;
  }
}

// ---------------------------------------------------------------- scenes
function preTurn(d) {                                         // s1 + s2: drawings 0..52
  const cam = camPre(d);
  daySky(cam, d);
  setCam(cam);
  statusWindow(d);
  title(d, cam);
  const cl = codeLine(d);
  enterKey(d);
  if (cl && d >= T.prompt && d <= T.keys[T.keys.length - 1] + 1) {   // a tiny cyan spark at the cursor per key
    const r = K.rngOf('pip', d);
    CEL.kira(ctx, cl.x1 + 10, CODE.by - CODE.size * 0.95 + r() * 20, 18, { glow: '#9FEFFF', rot: r() });
  }
  if (d >= T.pulse) {                                         // the tame: rings contract into the key
    const k = (d - T.pulse) / (T.turn - T.pulse);
    for (let i = 0; i < 2; i++) {
      const rr = lerp(420, 90, (k + i * 0.5) % 1);
      ctx.strokeStyle = `rgba(255,244,190,${0.55 * (1 - ((k + i * 0.5) % 1))})`; ctx.lineWidth = 6;
      ctx.beginPath(); ctx.arc(KEY.x, KEY.y, rr, 0, CEL.TAU); ctx.stroke();
    }
  }
  CEL.flare(ctx, CW, CH, 1720 - cam.x * 0.2, 70 - cam.y * 0.2, 1, FLARE_DAY);
  CEL.diffusion(ctx, CW, CH, { amount: 0.5, thr: 0.74, blur: 3 });
}
function impactBlack(d) {                                     // drawing 53: black frame, white lines, the window cracks
  const cam = camPre(T.press + 2), sh = shakeAt(d);
  ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.fillStyle = '#0E0816'; ctx.fillRect(0, 0, CW, CH);
  const kp = toScreen(cam, [KEY.x, KEY.y], sh);
  CEL.speedLines(ctx, CW, CH, kp[0], kp[1], { n: 120, r0: 210, wMin: 4, wMax: 38, color: '#FFFFFF', alpha: 1, seed: 3, d });
  setCam(cam, sh);
  const shp = winShape(WX0, WY0, WIN.w, WIN.h, 30);
  ctx.strokeStyle = '#FFFFFF'; ctx.lineWidth = 9; ctx.lineJoin = 'round'; ctx.stroke(shp);
  ctx.fillStyle = '#FFFFFF'; ctx.fillRect(WX0, WY0 + WIN.head - 4, WIN.w, 7);
  ctx.font = `${CODE.size}px 'CodeB'`; ctx.fillText(CODE_STR, CODE.x, CODE.by);
  const r = K.rngOf('crack');
  for (let i = 0; i < 9; i++) {                               // cracks from the key
    const a = i / 9 * CEL.TAU + r() * 0.4, pts = [[KEY.x, KEY.y]];
    let x = KEY.x, y = KEY.y;
    for (let j = 0; j < 5; j++) { const aa = a + (r() - 0.5) * 0.7, l = 60 + r() * 90; x += Math.cos(aa) * l; y += Math.sin(aa) * l; pts.push([x, y]); }
    CEL.ribbon(ctx, pts, { w: 9, color: '#FFFFFF', t0: 0, t1: 0.9, min: 0.1 });
  }
  ctx.fillStyle = '#FFFFFF'; ctx.fill(CEL.burstPath(KEY.x, KEY.y, 95, 300, 14, 'impactA'));
}
function impactWhite(d) {                                     // drawing 54: white frame, black lines, the hero's silhouette
  const cam = camHero(d), sh = shakeAt(d);
  ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.fillStyle = '#FFFDF6'; ctx.fillRect(0, 0, CW, CH);
  const fp = toScreen(cam, FACE, sh);
  CEL.speedLines(ctx, CW, CH, fp[0], fp[1], { n: 140, r0: 330, wMin: 3, wMax: 28, color: '#140C1C', alpha: 1, seed: 4, d });
  const cfg = heroCfg(T.color); cfg.y -= 26; cfg.sy = 1.2; cfg.sx = 0.86; cfg.ground = 0;
  const a = drawHero(cam, sh, cfg, 'silhouette');
  setCam(cam, sh);
  for (const e of [a.eyeL, a.eyeR]) { ctx.fillStyle = '#FFFFFF'; ctx.fill(CEL.ellipsePath(e[0], e[1] - 6, 23, 30)); }
  CEL.kira(ctx, a.eyeR[0] + 36, a.eyeR[1] - 40, 70, { color: '#FFFFFF', rot: 0.1, thin: 0.08 });
}
function heroScene(d) {                                       // drawings 55..83
  const cam = camHero(d), sh = shakeAt(d);
  cam.sh = sh;
  const fp = toScreen(cam, FACE, sh);
  const wiped = d >= T.wipe0 ? (d - T.wipe0 + 1) / (T.wipe1 - T.wipe0 + 1) : 0;   // 0.25 .. 1
  if (wiped > 0) duskWorld(cam);
  if (wiped < 1) {
    // the boundary of the light wipe: a slanted line moving left -> right; the sunburst stays to its right
    const bx = lerp(-260, CW + 520, wiped), slant = 0.42;
    ctx.save(); ctx.setTransform(1, 0, 0, 1, 0, 0);
    if (wiped > 0) { const clip = new Path2D(); clip.moveTo(bx + slant * CH * 0.5, 0); clip.lineTo(CW + 600, 0); clip.lineTo(CW + 600, CH); clip.lineTo(bx - slant * CH * 0.5, CH); clip.closePath(); ctx.clip(clip); }
    const la = d < 66 ? 0.8 : lerp(0.8, 0.28, inv(66, 73, d));
    sunburst(fp[0], fp[1], d, la);
    ctx.restore();
    if (wiped > 0) {                                          // the light band itself
      ctx.save(); ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.transform(1, 0, -slant, 1, slant * CH * 0.5, 0);
      const g = ctx.createLinearGradient(bx - 190, 0, bx + 30, 0);
      g.addColorStop(0, 'rgba(255,255,255,0)'); g.addColorStop(0.7, 'rgba(255,250,230,0.92)'); g.addColorStop(1, 'rgba(255,255,255,1)');
      ctx.fillStyle = g; ctx.fillRect(bx - 190, 0, 220, CH);
      ctx.restore();
      const r = K.rngOf('wipe', d);
      for (let i = 0; i < 6; i++) { const y = r() * CH, x = bx - slant * (y - CH / 2) - r() * 120; CEL.kira(ctx, x, y, 22 + r() * 34, { glow: '#FFF3B0', rot: r() }); }
    }
  }
  // landing ring + dust on the squash (56..59): an anime «touch-down» accent behind the feet
  setCam(cam, sh);
  if (d >= T.color + 1 && d < T.color + 5) {
    const k = (d - T.color - 1) / 4, rx = 110 + 230 * E.outC(k);
    ctx.strokeStyle = `rgba(255,255,255,${0.95 * (1 - k)})`; ctx.lineWidth = 12 * (1 - k) + 2;
    ctx.beginPath(); ctx.ellipse(HERO.x, HERO.y + 6, rx, rx * 0.2, 0, 0, CEL.TAU); ctx.stroke();
    for (let i = 0; i < 6; i++) {
      const sd = i < 3 ? -1 : 1, j = i % 3, x = HERO.x + sd * (90 + 150 * E.outC(k) + j * 40), y = HERO.y - 6 - j * 14 - 20 * k;
      ctx.fillStyle = `rgba(255,250,235,${0.9 * (1 - k)})`; ctx.beginPath(); ctx.arc(x, y, (18 - j * 4) * (1 - 0.5 * k), 0, CEL.TAU); ctx.fill();
    }
  }
  // the hero (+ the warm rim once the magic-hour world is in), motion arcs behind the spatula
  const cfg = heroCfg(d);
  motionArcs(d, wiped > 0 ? '#FFE7C4' : '#FFFFFF');
  const a = drawHero(cam, sh, cfg, wiped > 0 ? { rim: 0.85 * Math.min(1, wiped * 1.3) } : null);
  setCam(cam, sh);
  // sparkle burst on the entrance (55..64): 12 stars fly out and shrink
  if (d >= T.color && d < T.color + 10) {
    const k = (d - T.color) / 9, r = K.rngOf('burst');
    for (let i = 0; i < 12; i++) {
      const ang = i / 12 * CEL.TAU + r() * 0.3, dist = 250 + (480 + r() * 260) * E.outC(k), R = (34 + r() * 26) * (1 - k * 0.85), rot = r() * 2;   // starts outside the face
      CEL.kira(ctx, a.body[0] + Math.cos(ang) * dist, a.body[1] - 120 + Math.sin(ang) * dist * 0.8, R, { glow: i % 3 ? '#FFF3A8' : '#FFC7EC', rot: rot + k, cross: i % 2 === 0 });
    }
  }
  // poster lettering (screen space, like a composited title): «Аниме», katakana, brand line
  posterText(d);
  if (wiped > 0) duskGrade(Math.min(1, wiped * 1.2));
  else CEL.para(ctx, CW, CH, { radial: true, x0: fp[0], y0: fp[1], r: 1100, mode: 'soft-light', alpha: 0.55, stops: [[0, 'rgba(255,240,180,0.9)'], [1, 'rgba(255,90,110,0.7)']] });
  if (wiped > 0) CEL.flare(ctx, CW, CH, toScreen(cam, [880, 300])[0], toScreen(cam, [880, 300])[1], wiped, FLARE_DUSK);
  CEL.diffusion(ctx, CW, CH, { amount: 0.45, thr: 0.72, blur: 3 });
}
function duskGrade(k) {                                       // para of the magic hour: warm from the sun side, violet away
  CEL.para(ctx, CW, CH, { x0: CW, y0: CH * 0.45, x1: 0, y1: CH * 0.55, mode: 'soft-light', alpha: 0.7 * k,
    stops: [[0, 'rgba(255,170,90,1)'], [0.55, 'rgba(255,140,150,0.6)'], [1, 'rgba(110,80,190,0.8)']] });
}
function posterText(d, tw = 0) {
  if (d < T.logo) return;
  ctx.save(); ctx.setTransform(1, 0, 0, 1, 0, 0);
  CEL.logo(ctx, 'Аниме', POSTER.lx, POSTER.lby, LOGO_WARM, i => popState(d, T.logo + i));
  if (d >= T.kana) {                                          // katakana «アニメ» over the logo's right end
    const k = d - T.kana, s = k === 0 ? 1.25 : 1;
    ctx.save(); ctx.translate(POSTER.kx - 110, POSTER.kby - 30); ctx.scale(s, s); ctx.translate(-(POSTER.kx - 110), -(POSTER.kby - 30));
    CEL.kana(ctx, POSTER.kx, POSTER.kby, 74, { align: 'right', color: '#FFFFFF', inner: { w: 7, color: '#FF5E8E' }, outer: { w: 15, color: '#3A1F5C' }, rot: -0.035 });
    ctx.restore();
  }
  if (d >= T.brand0) {                                        // brand line slides in from the right with speed streaks
    const k = E.outC(inv(T.brand0, T.brand1, d)), x = POSTER.lx + (1 - k) * 700;
    ctx.save(); ctx.globalAlpha = clamp(k * 1.6);
    ctx.font = `${POSTER.brand}px 'Sans'`; ctx.textAlign = 'center'; ctx.textBaseline = 'alphabetic'; ctx.lineJoin = 'round';
    ctx.strokeStyle = 'rgba(58,31,92,0.55)'; ctx.lineWidth = 14; ctx.strokeText('code-cartoon · ExampleProduct', x + 5, POSTER.bby + 6);
    ctx.strokeStyle = '#3A1F5C'; ctx.lineWidth = 12; ctx.strokeText('code-cartoon · ExampleProduct', x, POSTER.bby);
    ctx.fillStyle = '#FFFFFF'; ctx.fillText('code-cartoon · ExampleProduct', x, POSTER.bby);
    ctx.restore();
    if (k < 1) for (let i = 0; i < 5; i++) { const y = POSTER.bby - 50 + i * 14; ctx.fillStyle = `rgba(255,255,255,${0.5 * (1 - k)})`; ctx.fillRect(x + 520 + i * 30, y, 260 * (1 - k), 4); }
  }
  ctx.restore();
}
function poster(t) {                                          // 7.0..10.0: the eyecatch, a hold on threes
  const tt3 = Math.floor(t * 8 + 1e-6) / 8, d = T.poster;     // drawings frozen at the poster pose
  const cam = Object.assign({}, WIDE); cam.sh = [0, 0];
  duskWorld(cam);
  setCam(cam);
  const cfg = heroCfg(83);
  const tw = k => 0.5 + 0.5 * Math.cos(CEL.TAU * (tt3 - k) / 1.5);
  cfg.shine = 0.55 + 0.45 * tw(9.25);
  drawHero(cam, [0, 0], cfg, { rim: 0.85 });
  posterText(d + 10);
  duskGrade(1);
  CEL.flare(ctx, CW, CH, toScreen(cam, [880, 300])[0], toScreen(cam, [880, 300])[1], 1, FLARE_DUSK);
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  CEL.kira(ctx, POSTER.lx - 425, POSTER.lby - 192, 30 + 26 * tw(7.75), { glow: '#FFF3B0', rot: 0.1, cross: true });
  CEL.kira(ctx, 1560, 170, 16 + 16 * tw(8.5), { glow: '#FFE0F0', rot: -0.2 });
  CEL.kira(ctx, 760, 250, 12 + 12 * tw(8.0), { glow: '#FFF3B0', rot: 0.4 });
  CEL.diffusion(ctx, CW, CH, { amount: 0.45, thr: 0.72, blur: 3 });
}

// ---------------------------------------------------------------- scene table and the render entry
const SCENES = { s1_title: 'preTurn', s2_status: 'preTurn', s3_hero: 'heroScene', s4_poster: 'poster' };
const sceneOfD = d => (d < S2_D ? 's1_title' : d < TURN_D ? 's2_status' : d < POSTER_D ? 's3_hero' : 's4_poster');
// render.py: a frame with the same key as the frame before is copied. Twos until the poster (key = drawing), the
// poster changes on threes (key = third of the 8/s grid). Nothing here is drawn from the raw t.
window.frameKey = t => { const d = K.dOf(t); return d < POSTER_D ? 'A' + d : 'P' + Math.floor(t * 8 + 1e-6); };
function renderAt(t) {
  const d = K.dOf(t);
  ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.globalAlpha = 1; ctx.globalCompositeOperation = 'source-over';
  if (d < TURN_D) preTurn(d);
  else if (d === T.turn) impactBlack(d);
  else if (d === T.sil) impactWhite(d);
  else if (d < POSTER_D) heroScene(d);
  else poster(t);
  ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.globalAlpha = 1; ctx.globalCompositeOperation = 'source-over';
}
