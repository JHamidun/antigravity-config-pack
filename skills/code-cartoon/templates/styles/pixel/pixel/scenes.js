// pixel/scenes.js — style test «Пиксель-арт» (10 s, 16:9, no voice): an 8-bit game boots, takes a command, spawns a hero.
// The same micro-story as every style test, told in game language:
//   0-2.4   TITLE SCREEN at night: the logo «МУЛЬТИК / КОДОМ» is built from falling pixel blocks (frame 0 already shows
//           the first letters), a shine sweeps it, «PRESS START» blinks; START is pressed, the logo flies off;
//   2.4-4.4 the «PRESS START» line unrolls into an RPG dialog box, `hero.wave()` is typed with text blips, the ▼ prompt
//           bobs, Enter is pressed;
//   4.4     THE TURN: palette flash (white, then negative) + screen shake, the box collapses into a teleport beam that
//           strikes the spawn pad, debris and a shockwave fly, and DAWN spreads from the strike point through the Bayer
//           matrix (night palette -> sunrise palette; the moon becomes the sun by the same palette swap);
//           the egg-Socrates materialises (white silhouette -> dithered -> colour), lands, waves (4-frame cycle);
//   7.0-10  POSTER: «ПИКСЕЛЬ-АРТ» (tiles dropped letter by letter), «code-cartoon · ExampleProduct», the hero in front of
//           the rising sun; nothing moves.
// Rules kept: the picture depends only on the drawing number d = K.dOf(t) (12 game ticks per second = twos); every
// position is a whole logical pixel; randomness only K.rngOf with seeds; times from TIMING.scenes; sound cues on the
// twos grid; caption cap heights >= 8 logical px = 48 px; no text below the 85 % line (y >= 153 logical).
'use strict';
const { clamp, lerp, inv, E } = K;
const CUES = [];
window.CUES = CUES;
// the sound lands on the first drawing that shows the event: on twos that is ceil(t*12)/12, not t (pitfalls.md No 66)
const cue = (t, k, g = 1, extra) => CUES.push(Object.assign({ t: +(Math.ceil(t * 12 - 1e-6) / 12).toFixed(3), k, g }, extra || {}));
const cueD = (d, k, g, extra) => cue(d / 12, k, g, extra);
const dOfT = t => K.dAt(t);                          // first drawing at or after a scene boundary

// ---------- timing in drawings (12 per second), anchored on TIMING.scenes ----------
const D_S2 = dOfT(K.scene('s2_code').start);       // 29 = 2.417 s
const T = dOfT(K.scene('s3_turn').start);           // 53 = 4.417 s  THE TURN
const D_S4 = dOfT(K.scene('s4_poster').start);      // 84 = 7.000 s  the poster
const SHINE = 15, PS_ON = 18, START = D_S2 - 4;     // logo shine, PRESS START appears, START pressed (25)
const FLY = START + 1;                              // the logo flies off (26..29)
const OPEN = D_S2 - 1;                              // the PRESS START line unrolls into the box (28..31)
const TYPE0 = D_S2 + 3, TYPE_AT = [0, 1, 2, 3, 5, 6, 7, 8, 9, 11, 12];   // one char per drawing, a typist's rhythm
const CODE = 'hero.wave()';
const ARROW = T - 7, ENTER = T - 2, EXEC = T - 1;   // ▼ prompt (46), Enter pressed (51), the line highlighted (52)
const BEAM = T + 1, STRIKE = T + 2;                 // beam appears (54), hits the pad (55): debris, shockwave, dawn
const MAT_WHITE = T + 3, MAT_DITHER = T + 4, LAND = T + 5;   // hero: white silhouette (56), dithered (57), lands (58)
const BLINK = T + 8, WAVE0 = T + 10, WAVE1 = D_S4 - 1;       // blink (61-62), wave cycle (63..82)
const DROP0 = D_S4 - 16;                            // poster title letters land at DROP0 + i (68..78)
const BRAND0 = D_S4 - 8, BRAND_PER = 5;             // brand types 5 chars per drawing (76..81)
const TSHINE = D_S4 - 2;                            // shine across the title (82, 83)
const DAWN_R = [STRIKE, STRIKE + 8];                // dawn front radius 0 -> full in 8 drawings

// ---------- layout (logical px, 320x180; text above y = 153) ----------
const GY = 156;                                     // ground line
const PAD = { x: 160, y: GY };                      // spawn pad = where the hero stands
const MOON = { x: 290, y: 118, r: 13 };             // night only: a small moon setting behind the far hills, right
const SUN = { x: 160, y: 126, r: 40 };              // dawn only: a big striped sun right behind the hero
const LOGO = { l1: 'МУЛЬТИК', l2: 'КОДОМ', s: 4, y1: 18, y2: 58 };   // inside the 10 % title-safe box (y >= 18)
const PS = { text: 'PRESS START', y: 98 };
const BOX = { x0: 34, x1: 286, y0: 46, y1: 104 };   // dialog box (bottom edge sits on the PRESS START line)
const TAB = { text: 'КОД', x: 44, y: 40 };
const CODE_XY = { x: 50, y: 66, s: 2 };
const TITLE = { text: 'ПИКСЕЛЬ-АРТ', y: 20, s: 3 };
const BRAND = { text: 'code-cartoon · ExampleProduct', y: 54 };
// colour roles: night (before the turn: only cool colours) and dawn (after: the warm half of the palette unlocks)
const NIGHT = { sky: [0, 1, 1, 2], hillFar: 1, hillFarRim: 13, hillNear: 0, hillNearRim: 1, grass: 13, grassLo: 5, soil: 1,
  mortar: 0, soilHi: 5, disc: 6, discHi: 7, discLo: 13, halo: 13, pad: 5, padHi: 6, padLight: 12 };
const DAWN = { sky: [1, 2, 8, 9, 9], hillFar: 2, hillFarRim: 14, hillNear: 3, hillNearRim: 11, grass: 11, grassLo: 3, soil: 4,
  mortar: 2, soilHi: 9, disc: 10, discHi: 7, discLo: 9, halo: 10, pad: 5, padHi: 6, padLight: 10 };

// ---------- precomputed world (all seeded) ----------
let STARS, HILL_FAR, HILL_NEAR, DEBRIS, LOGO_BLOCKS;
function SETUP() {
  const r = K.rngOf('stars'); STARS = [];
  for (let i = 0; i < 60; i++) {
    const x = Math.floor(r() * 320), y = Math.floor(r() * 118), big = r() < 0.18, ph = Math.floor(r() * 8), sp = 6 + Math.floor(r() * 5);
    if (Math.hypot(x - MOON.x, y - MOON.y) < MOON.r + 6) continue;
    STARS.push({ x, y, big, ph, sp });
  }
  // hills: sums of sines per world column (with a margin for the shake)
  HILL_FAR = {}; HILL_NEAR = {};
  for (let x = -16; x < 336; x++) {
    HILL_FAR[x] = Math.round(131 - 9 * Math.sin(x * 0.021 + 0.6) - 5 * Math.sin(x * 0.057 + 2.1) - 2 * Math.sin(x * 0.13));
    HILL_NEAR[x] = Math.round(143 - 6 * Math.sin(x * 0.034 + 4.0) - 3 * Math.sin(x * 0.09 + 1.3));
  }
  // debris of the strike: drawn numbers first, all of them (pitfalls No 6)
  const q = K.rngOf('debris'); DEBRIS = [];
  for (let i = 0; i < 28; i++) {
    const a = -Math.PI * (0.08 + 0.84 * q()), v = 3.2 + q() * 4.2, life = 11 + Math.floor(q() * 6), size = q() < 0.3 ? 2 : 1;
    DEBRIS.push({ vx: Math.cos(a) * v * 1.15, vy: Math.sin(a) * v, life, size, c: [10, 9, 7, 8, 15][Math.floor(q() * 5)] });
  }
  // logo blocks: [x, y, size, letter, row] + landing drawing (bottom rows first, letters left to right)
  const j = K.rngOf('logo'); LOGO_BLOCKS = [];
  const b1 = PX.blocks(LOGO.l1, 160, LOGO.y1, { scale: LOGO.s, align: 'center' });
  const b2 = PX.blocks(LOGO.l2, 160, LOGO.y2, { scale: LOGO.s, align: 'center' }).map(b => [b[0], b[1], b[2], b[3] + 7, b[4]]);
  for (const b of b1.concat(b2)) {
    const li = b[3], line = li < 7 ? 1 : 2;
    // line 1 is (almost) built when the film starts — frame 0 is the cover; line 2 rains in during 0..0.9 s
    const land = line === 1 ? -17 + li * 1.6 + (7 - b[4]) * 0.55 + j() * 1.2 : -3 + (li - 7) * 2.0 + b[4] * 0.6 + j() * 1.2;   // line 2: top rows first (blocks rise from below into empty space)
    LOGO_BLOCKS.push({ b, line, land: Math.round(land) });
  }

  // ---------- the cue sheet (sound and picture share these constants) ----------
  cueD(0, 'build', 1.0, { n: 14 });                                   // one blip per drawing while blocks land (0..13)
  cueD(SHINE, 'shine', 0.9);
  cueD(START, 'start', 1.0);
  cueD(FLY, 'whoosh', 0.7);
  cueD(OPEN + 1, 'open', 0.9);
  TYPE_AT.forEach((k, i) => cueD(TYPE0 + k, 'type', 0.8, { p: [523, 587, 659, 587, 784, 659, 698, 659, 587, 880, 1047][i] }));
  cueD(ARROW, 'arrow', 0.7);
  cueD(ENTER, 'enter', 1.0);
  cueD(T, 'click', 0.6); cueD(T, 'boom', 1.0);
  cueD(BEAM, 'zap', 0.9);
  cueD(MAT_WHITE, 'warp', 0.9);
  cueD(LAND, 'land', 0.9);
  cueD(WAVE0 + 4, 'swish', 0.45);                                    // the first wave peak only (later peaks fall under the title drops)
  [...TITLE.text].forEach((ch, i) => cueD(DROP0 + i, 'drop', 0.75, { p: [523, 587, 659, 698, 784, 880, 988, 1047, 1175, 1319, 1568][i] }));
  for (let d = BRAND0; d < BRAND0 + Math.ceil(BRAND.text.length / BRAND_PER); d++) if (d > DROP0 + TITLE.text.length - 1) cueD(d, 'tick', 0.5);   // not under a letter drop
  cueD(TSHINE, 'sparkle', 0.8);
}

// ---------- helpers ----------
const SHAKE = { [T]: [3, -2], [T + 1]: [-3, 2], [T + 2]: [2, -1], [T + 3]: [-2, 1], [T + 4]: [1, 0] };
function dawnK(d) { return d < DAWN_R[0] ? 0 : E.outQ(inv(DAWN_R[0], DAWN_R[1], d)); }
// is world pixel (x, y) already in the dawn? A dithered front expanding from the strike point (Bayer threshold)
function isDay(x, y, d) {
  const k = dawnK(d);
  if (k <= 0) return false;
  if (k >= 1) return true;
  const R = k * 360, dist = Math.hypot(x - PAD.x, (y - PAD.y) * 1.25);
  const p = clamp((R - dist) / 28);
  return PX.bayer(x, y) < Math.round(p * 16);
}
function skyColor(x, y, ramp) {             // vertical dithered gradient over rows 0..138
  const n = ramp.length, v = clamp(y / 138) * (n - 1), i = Math.min(n - 2, Math.floor(v)), f = v - i;
  return PX.bayer(x, y) < Math.round(f * 16) ? ramp[i + 1] : ramp[i];
}
function bgPixel(x, y, day) {
  const R = day ? DAWN : NIGHT;
  if (y >= GY) {                                                        // ground: grass + brick soil
    const gy = y - GY;
    if (gy === 0) return R.grass;
    if (gy === 1) return ((x * 7) % 5 === 0) ? R.grassLo : R.grass;
    if (gy === 2) return ((x * 3) % 7 < 2) ? R.grass : R.soil;
    const by = gy - 3, row = Math.floor(by / 7), bx = x + (row % 2) * 8;
    if (by % 7 === 6 || ((bx % 16) + 16) % 16 === 15) return R.mortar;
    if (by % 7 === 0 || ((bx % 16) + 16) % 16 === 0) return R.soilHi;
    return R.soil;
  }
  const hn = HILL_NEAR[x] != null ? HILL_NEAR[x] : 143, hf = HILL_FAR[x] != null ? HILL_FAR[x] : 131;
  if (y >= hn) return y === hn ? R.hillNearRim : R.hillNear;
  // night: a small moon with craters; dawn: a big sun behind the hero with synthwave stripes in its lower half
  // (both sit behind the near hills, in front of the far hills)
  if (!day) {
    if (y >= hf) return y === hf ? R.hillFarRim : R.hillFar;
    const dx = x + 0.5 - MOON.x, dy = y + 0.5 - MOON.y, dd = Math.hypot(dx, dy);
    if (dd <= MOON.r) {
      if (Math.hypot(dx + 4, dy + 3) < 2.4 || Math.hypot(dx - 4, dy - 2) < 2.0 || Math.hypot(dx + 1, dy - 6) < 1.5) return R.discLo;
      if (dd > MOON.r - 1) return R.discLo;
      return (dx + dy < -7) ? R.discHi : R.disc;
    }
    if (dd <= MOON.r + 6 && PX.bayer(x, y) < Math.round((1 - (dd - MOON.r) / 6) * 5)) return R.halo;
    return skyColor(x, y, R.sky);
  }
  const dx = x + 0.5 - SUN.x, dy = y + 0.5 - SUN.y, dd = Math.hypot(dx, dy);
  if (dd <= SUN.r) {
    const rel = y - SUN.y;
    if (rel > 3) {                                                      // stripes: gaps widen toward the horizon
      const band = Math.floor((rel - 4) / 6), within = (rel - 4) % 6;
      if (within < 1 + Math.floor(band * 0.7)) { if (y >= hf) return y === hf ? R.hillFarRim : R.hillFar; return skyColor(x, y, R.sky); }
    }
    if (dd > SUN.r - 1.5) return R.discLo;
    if (Math.hypot(dx + 16, dy + 16) < 9 && PX.bayer(x, y) < 10) return R.discHi;
    return R.disc;
  }
  if (y >= hf) return y === hf ? R.hillFarRim : R.hillFar;
  if (dd <= SUN.r + 10 && PX.bayer(x, y) < Math.round((1 - (dd - SUN.r) / 10) * 9)) return R.halo;
  return skyColor(x, y, R.sky);
}
function drawWorld(d) {
  const fb = PX.fb;
  for (let sy = 0; sy < 180; sy++) for (let sx = 0; sx < 320; sx++) {
    const x = sx - PX.cam.x, y = sy - PX.cam.y;
    fb[sy * 320 + sx] = bgPixel(x, y, isDay(x, y, d));
  }
  // stars (night only): twinkle by palette cycling, period sp drawings
  for (const s of STARS) {
    if (isDay(s.x, s.y, d)) continue;
    const ph = (Math.floor(d / 2) + s.ph) % s.sp;
    const c = ph === 0 ? 7 : ph === 1 ? 6 : ph < 4 ? 13 : 6;
    PX.pset(s.x, s.y, c);
    if (s.big && ph < 2) { PX.pset(s.x - 1, s.y, 13); PX.pset(s.x + 1, s.y, 13); PX.pset(s.x, s.y - 1, 13); PX.pset(s.x, s.y + 1, 13); }
  }
  // spawn pad: metal step with a light (blinks at night, faster after the code is typed; steady warm by day)
  const day = isDay(PAD.x, PAD.y - 2, d), R = day ? DAWN : NIGHT;
  PX.rect(PAD.x - 10, PAD.y - 2, 21, 1, R.padHi); PX.rect(PAD.x - 11, PAD.y - 1, 23, 2, R.pad);
  PX.pset(PAD.x - 11, PAD.y - 2, 0); PX.pset(PAD.x + 11, PAD.y - 2, 0);
  const period = d >= ARROW ? 2 : 6;
  const lit = day || (d % period) < period / 2;
  PX.rect(PAD.x - 2, PAD.y - 2, 5, 1, lit ? R.padLight : R.pad);
}

// ---------- s1: the logo built from falling blocks ----------
function logoOffsetY(d) {                          // the logo flies off after START
  if (d <= FLY) return 0;
  return -[0, 8, 26, 60, 110, 180][Math.min(5, d - FLY)];
}
function drawLogo(d) {
  const oy = logoOffsetY(d);
  if (oy <= -180) return;
  const shine = d >= SHINE && d < SHINE + 3 ? (d - SHINE) : -1;      // diagonal sweep position
  for (const line of [1, 2]) {
    PX.maskClear();
    let any = false;
    for (const L of LOGO_BLOCKS) {
      if (L.line !== line) continue;
      const k = L.land - d;                                            // drawings until it lands
      if (k > 3) continue;
      // line 1 rains down from above; line 2 flies UP into place (falling blocks would cross «МУЛЬТИК»)
      const fall = k > 0 ? (line === 1 ? -1 : 1) * [0, 6, 22, 48][k] : 0;
      PX.maskBlock(L.b[0], L.b[1] + fall + oy, L.b[2]);
      any = true;
    }
    if (!any) continue;
    const y0 = (line === 1 ? LOGO.y1 : LOGO.y2) + oy;
    PX.maskPaint({ ramp: [7, 7, 6, 12], y0, y1: y0 + 8 * LOGO.s, outline: 0, shadow: { dx: 0, dy: 3, c: 0 } });
    if (shine >= 0) {                                                  // shine: logo pixels inside a moving diagonal band
      const x0 = 70 + shine * 85;
      for (let y = 0; y < 180; y++) for (let x = 0; x < 320; x++) {
        if (!PX.mask[y * 320 + x]) continue;
        const u = (x - PX.cam.x) + (y - PX.cam.y) * 0.8 - x0;
        if (u > 0 && u < 14) PX.fb[y * 320 + x] = u < 4 || u > 10 ? 12 : 7;
        if (u >= 4 && u <= 10) PX.fb[y * 320 + x] = 7;
      }
    }
  }
}
function drawPressStart(d) {
  if (d < PS_ON || d >= OPEN) return;
  let vis = ((d - PS_ON) % 6) < 4, col = 7;
  if (d >= START) { vis = true; col = (d - START) % 2 ? 12 : 7; }       // pressed: fast colour flash
  if (vis) PX.text(PS.text, 160, PS.y, { align: 'center', color: col, outline: 0 });
}

// ---------- s2: the dialog box ----------
function boxRect(d) {                               // the PRESS START line unrolls into the box, bottom edge stays put
  const w0 = PX.measure(PS.text), cx = 160;
  if (d < OPEN) return null;
  if (d === OPEN) return { x0: Math.round(cx - w0 / 2) - 2, x1: Math.round(cx + w0 / 2) + 2, y0: BOX.y1 - 1, y1: BOX.y1 };
  if (d === OPEN + 1) return { x0: BOX.x0, x1: BOX.x1, y0: BOX.y1 - 1, y1: BOX.y1 };
  if (d === OPEN + 2) return { x0: BOX.x0, x1: BOX.x1, y0: BOX.y1 - 22, y1: BOX.y1 };
  return { x0: BOX.x0, x1: BOX.x1, y0: BOX.y0, y1: BOX.y1 };
}
function drawBoxFrame(b, border) {
  const { x0, x1, y0, y1 } = b;
  if (y1 - y0 <= 1) { PX.hline(x0, x1, y1, border); PX.hline(x0, x1, y1 - 1, 7); return; }
  // fill: blue -> navy dithered gradient (cool; Final-Fantasy-like window)
  const ramp = [12, 1, 1, 1, 0];
  for (let y = y0 + 2; y <= y1 - 2; y++) {
    const v = clamp((y - y0) / Math.max(1, y1 - y0)) * (ramp.length - 1), i = Math.min(ramp.length - 2, Math.floor(v)), f = v - i;
    for (let x = x0 + 2; x <= x1 - 2; x++) PX.pset(x, y, PX.bayer(x, y) < Math.round(f * 16) ? ramp[i + 1] : ramp[i]);
  }
  // borders: black outside, white, silver inner; cut corners
  PX.hline(x0 + 1, x1 - 1, y0, border); PX.hline(x0 + 1, x1 - 1, y1, border); PX.vline(x0, y0 + 1, y1 - 1, border); PX.vline(x1, y0 + 1, y1 - 1, border);
  PX.hline(x0 + 2, x1 - 2, y0 + 1, 6); PX.hline(x0 + 2, x1 - 2, y1 - 1, 5); PX.vline(x0 + 1, y0 + 2, y1 - 2, 6); PX.vline(x1 - 1, y0 + 2, y1 - 2, 5);
  PX.hline(x0, x1, y0 - 1, 0); PX.hline(x0, x1, y1 + 1, 0); PX.vline(x0 - 1, y0, y1, 0); PX.vline(x1 + 1, y0, y1, 0);
  PX.pset(x0, y0, 0); PX.pset(x1, y0, 0); PX.pset(x0, y1, 0); PX.pset(x1, y1, 0);
}
function typedCount(d) { let n = 0; TYPE_AT.forEach(k => { if (d >= TYPE0 + k) n++; }); return n; }
function drawDialog(d) {
  const b = boxRect(d);
  if (!b || d >= T + 1) return;
  if (d === T) {                                                       // the turn: the box collapses into a line
    const cy = Math.round((BOX.y0 + BOX.y1) / 2);
    PX.hline(BOX.x0, BOX.x1, cy, 7); PX.hline(BOX.x0 + 8, BOX.x1 - 8, cy - 1, 10); PX.hline(BOX.x0 + 8, BOX.x1 - 8, cy + 1, 10);
    return;
  }
  const border = d === ENTER ? 12 : 7;
  drawBoxFrame(b, border);
  if (d < OPEN + 3) return;
  // name tab
  PX.rect(TAB.x - 4, TAB.y - 3, PX.measure(TAB.text) + 9, 13, 0);
  PX.rect(TAB.x - 3, TAB.y - 2, PX.measure(TAB.text) + 7, 11, 1);
  PX.text(TAB.text, TAB.x, TAB.y, { color: 12 });
  // the prompt and the typed code (monospace, x2); EXEC: the line highlighted
  const n = typedCount(d), s = CODE.slice(0, n);
  PX.text('>', CODE_XY.x - 2, CODE_XY.y + 4, { color: 13 });
  const tx = CODE_XY.x + 14;
  if (d === EXEC) {
    PX.rect(tx - 3, CODE_XY.y - 3, PX.measure(CODE, { scale: 2, mono: true }) + 6, 22, 7);
    PX.text(s, tx, CODE_XY.y, { scale: 2, mono: true, color: 1 });
  } else {
    PX.text(s, tx, CODE_XY.y, { scale: 2, mono: true, color: 7, shadow: { dx: 1, dy: 1, c: 0 } });
  }
  // cursor block: solid while typing, blinks after (3 on / 3 off)
  const typing = n < CODE.length;
  const cx = tx + n * 16;
  if ((typing || ((d - TYPE0) % 6) < 3) && d < EXEC) PX.rect(cx + 1, CODE_XY.y + 1, 12, 15, typing ? 7 : 12);
  // ▼ prompt bobbing in the corner; pressed on ENTER
  if (d >= ARROW && d < T) {
    const bob = d >= ENTER ? 1 : ((d - ARROW) % 4 < 2 ? 0 : 1);
    PX.text('▼', BOX.x1 - 16, BOX.y1 - 13 + bob, { color: d >= ENTER ? 12 : 7 });
  }
}

// ---------- s3: beam, strike, hero ----------
function drawBeam(d) {
  const cy = Math.round((BOX.y0 + BOX.y1) / 2);
  if (d === BEAM) {                                                    // the line has shrunk to a point; the beam drops
    PX.hline(150, 170, cy, 7); PX.rect(158, cy, 5, PAD.y - cy - 2, 7); PX.rect(157, cy, 1, PAD.y - cy - 2, 10); PX.rect(163, cy, 1, PAD.y - cy - 2, 10);
  } else if (d === STRIKE) {
    PX.rect(156, 0, 9, PAD.y - 2, 9); PX.rect(157, 0, 7, PAD.y - 2, 10); PX.rect(158, 0, 5, PAD.y - 2, 7);
  } else if (d === STRIKE + 1) {
    PX.rect(158, 0, 5, PAD.y - 2, 10); PX.rect(159, 0, 3, PAD.y - 2, 7);
  }
}
function drawStrike(d) {
  const k = d - STRIKE;
  if (k < 0) return;
  // starburst at the pad (2 drawings)
  if (k <= 1) {
    const r = k === 0 ? 1 : 1.6;
    for (let a = 0; a < 8; a++) {
      const ang = a * Math.PI / 4 + (k ? Math.PI / 8 : 0), ca = Math.cos(ang), sa = Math.sin(ang);
      for (let s = 4; s < 16 * r; s++) if (s % 5 !== 4) PX.pset(Math.round(PAD.x + ca * s * 1.4), Math.round(PAD.y - 3 + sa * s), s < 9 ? 7 : 10);
    }
    PX.ellipseFill(PAD.x, PAD.y - 3, 6 * r, 4 * r, 7);
  }
  // shockwave ring along the ground (6 drawings, dithers out)
  if (k <= 6) {
    const rx = 10 + 16 * k, ry = rx / 4.5;
    for (let a = 0; a < 720; a++) {
      const t = a / 720 * Math.PI * 2, x = Math.round(PAD.x + Math.cos(t) * rx), y = Math.round(PAD.y - 1 + Math.sin(t) * ry);
      if (k >= 3 && PX.bayer(x, y) >= (7 - k) * 4) continue;
      PX.pset(x, y, k < 2 ? 7 : k < 4 ? 10 : 9);
    }
  }
  // debris: ballistic per drawing, one bounce on the ground, flicker in the last 2 drawings
  for (const p of DEBRIS) {
    if (k > p.life) continue;
    if (k > p.life - 2 && k % 2) continue;
    let x = p.vx * k, y = p.vy * k + 0.55 * k * k;
    if (PAD.y - 4 + y > GY - 1) {                                      // bounce: reflect the part below the ground
      const over = PAD.y - 4 + y - (GY - 1);
      y -= over * 1.55;
    }
    PX.rect(Math.round(PAD.x + x), Math.round(PAD.y - 4 + y), p.size, p.size, p.c);
  }
}
function heroPose(d) {
  if (d < MAT_WHITE) return null;
  if (d === LAND) return { cfg: { squash: 0.1 } };
  if (d >= BLINK && d < BLINK + 2) return { cfg: { blink: 1 } };
  if (d >= WAVE0 && d < WAVE1) return { cfg: HEROPX.WAVE[Math.floor((d - WAVE0) / 2) % 4] };
  return { cfg: {} };
}
function drawHero(d) {
  const p = heroPose(d);
  if (!p) return;
  // dithered ground shadow (50 % black) once the hero has landed
  if (d >= LAND) PX.ellipseFill(PAD.x, PAD.y - 1, 18, 2.6, 0, (x, y) => { if (PX.bayer(x, y) % 2 === 0) PX.pset(x, y, 0); });
  const spr = HEROPX.get(p.cfg);
  if (d === MAT_WHITE) PX.blit(spr, PAD.x, PAD.y - 2, { flat: 7 });
  else if (d === MAT_DITHER) PX.blit(spr, PAD.x, PAD.y - 2, { dissolve: { k: 0.5, c: 7 } });
  else PX.blit(spr, PAD.x, PAD.y - 2);
}

// ---------- s3/s4: the poster title and brand ----------
function drawTitle(d) {
  if (d < DROP0 - 3) return;
  const blocks = PX.blocks(TITLE.text, 160, TITLE.y, { scale: TITLE.s, align: 'center' });
  PX.maskClear();
  for (const b of blocks) {
    const i = b[3], k = (DROP0 + i) - Math.min(d, D_S4);
    if (k > 3) continue;
    const off = k > 0 ? -[0, 5, 18, 40][k] : (k === -1 ? -2 : 0);
    PX.maskBlock(b[0], b[1] + off, b[2]);
  }
  PX.maskPaint({ ramp: [10, 10, 9, 8], y0: TITLE.y, y1: TITLE.y + 8 * TITLE.s, outline: 0, shadow: { dx: 0, dy: 3, c: 2 } });
  if (d >= TSHINE && d < TSHINE + 2) {
    const x0 = 30 + (d - TSHINE) * 130;
    for (let y = 0; y < 180; y++) for (let x = 0; x < 320; x++) {
      if (!PX.mask[y * 320 + x]) continue;
      const u = x + y * 0.7 - x0;
      if (u > 0 && u < 12) PX.fb[y * 320 + x] = (u < 3 || u > 9) ? 10 : 7;
    }
  }
}
function drawBrand(d) {
  if (d < BRAND0) return;
  const n = Math.min(BRAND.text.length, (Math.min(d, D_S4) - BRAND0 + 1) * BRAND_PER);
  const full = PX.measure(BRAND.text), x0 = Math.round(160 - full / 2);
  PX.text(BRAND.text.slice(0, n), x0, BRAND.y, { color: 7, outline: 0 });
}

// ---------- frame ----------
let lastD = null;
function renderAt(t) {
  const d = Math.min(K.dOf(t), Math.round(TIMING.duration * 12) - 1);
  if (d === lastD) return;                      // the second frame of a drawing: the canvas already shows it
  const sh = SHAKE[d] || [0, 0];
  PX.cam.x = sh[0]; PX.cam.y = sh[1];
  drawWorld(d);
  if (d < D_S2 + 3) drawLogo(d);
  drawPressStart(d);
  if (d === ENTER) PX.cam.y += 1;                // Enter: the whole dialog is pressed down 1 px for one drawing
  drawDialog(d);
  if (d === ENTER) PX.cam.y -= 1;
  drawBeam(d);
  drawHero(d);
  drawStrike(d);
  drawTitle(d);
  drawBrand(d);
  const map = d === T ? PX.MAP_WHITE : d === T + 1 ? PX.MAP_NEG : PX.ID;
  PX.present(ctx, map);
  lastD = d;
}
window.frameKey = t => Math.min(K.dOf(t), Math.round(TIMING.duration * 12) - 1);
