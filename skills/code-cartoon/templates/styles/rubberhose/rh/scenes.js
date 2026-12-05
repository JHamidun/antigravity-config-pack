// scenes.js — «Мульт 1930-х» style test (10 s, 16:9, no voice).
// Story in DRAWINGS (12/s, on twos): Art Deco title card behind an iris-in, letters bob to the beat, iris-out (d0–d28) ->
// intertitle card, hero.wave() typed on a typewriter, Enter (d29–d52) -> the turn d53: the card is torn open by a
// starburst and the rubber-hose hero pops out in a big take, lands, his laurel falls back, he dances the wave while
// «Мульт 1930-х» drops in (d53–d83) -> poster frozen from d84 (7.0 s): the drawing stops, only the film layer lives.
// Beat grid (the same in sound/rh_sound.py): quarter beats on drawings 5 + 8k (90 bpm), 2/4 bars on 5 + 16k.
// Everything that happens is drawn from the drawing number d and written to the cue sheet from the same constants.
const PAL = RH.PAL;
const CUES = []; window.CUES = CUES;
// the sound lands on the first drawing that shows the event: on twos that is ceil(t*12)/12 (pitfalls No 66, 129)
const cue = (t, k, g = 1, extra) => CUES.push(Object.assign({ t: +(Math.ceil(t * 12 - 1e-6) / 12).toFixed(3), k, g }, extra || {}));
const DD = n => n / 12;                                      // time of drawing n
const { lerp, clamp, inv, E } = K;
const T = {
  irisIn: [0, 5], irisOut: [23, 28], s2: 29, irisIn2: [29, 33],
  keys: [34, 35, 36, 38, 39, 41, 42, 43, 44, 46, 47], ding: 48, ret: 51, turn: 53,
  land: 56, laurel: 61, mult: 69, year: 73, brand: 77, tada: 81, freeze: 84,
};
const BEAT0 = 5, BEAT = 8;
const CODE = 'hero.wave()';
const TITLE1 = ['МУЛЬТИК', 'КОДОМ'];
const POSTER = 'Мульт 1930-х';
const BRAND = 'code-cartoon · ExampleProduct';
const HERO_AT = { x: 960, y: 985, s: 1.38 };
const IRIS_C = [960, 590];                                   // the iris closes and reopens on the same point (match cut)

// ---------------------------------------------------------------- beat
const beatPh = (d, ofs = 0) => ((((d - BEAT0 - ofs) % BEAT) + BEAT) % BEAT) / BEAT;
// rubber-hose bounce: down and squashed on the beat, up between beats, stretched on the way up and down
function bounce(d, ofs = 0, A = 1) {
  const p = beatPh(d, ofs), up = Math.sin(Math.PI * p);
  const sq = Math.max(0, 1 - Math.min(p, 1 - p) / 0.14);
  const st = Math.max(0, 1 - Math.abs(p - 0.25) / 0.14) + Math.max(0, 1 - Math.abs(p - 0.75) / 0.14);
  return { dy: -A * up, sx: 1 + 0.085 * sq - 0.03 * st, sy: 1 - 0.11 * sq + 0.05 * st, sq, p };
}

// ---------------------------------------------------------------- canvases
let D0, c0, D1, c1, SRC, cacheD = -1;
const FILM_ON = () => QS.get('film') !== '0';
const SOFT_ON = () => QS.get('soft') !== '0';

function SETUP() {
  D0 = document.createElement('canvas'); D0.width = CW; D0.height = CH; c0 = D0.getContext('2d');
  D1 = document.createElement('canvas'); D1.width = CW; D1.height = CH; c1 = D1.getContext('2d');
  // film events in film frames (24/s): scratches and hairs, none after 6.6 s (the poster stays clean)
  FILM.init(ctx, CW, CH, {
    scratches: [
      { id: 1, f0: 14, f1: 46, x: 1452, drift: -0.35, w: 1.6, a: 0.55 },
      { id: 2, f0: 64, f1: 92, x: 318, drift: 0.22, w: 1.3, a: 0.5, dark: true },
      { id: 3, f0: 118, f1: 152, x: 1640, drift: -0.5, w: 1.5, a: 0.45 },
    ],
    hairs: [
      { id: 1, f0: 30, f1: 36, white: false, w: 1.6, pts: [[1690, 120], [1712, 132], [1720, 158], [1704, 176], [1716, 204], [1741, 214]] },
      { id: 2, f0: 96, f1: 101, white: true, w: 1.4, pts: [[140, 860], [168, 850], [180, 872], [205, 868], [214, 846]] },
    ],
  });
  // ---- cue sheet: every event that is drawn writes its sound from the same constants
  cue(0, 'iris', 0.8);                                       // iris opens on the title card
  cue(DD(T.irisOut[0]), 'slide_down', 1);                    // iris closes: slide whistle down
  cue(DD(T.irisIn2[0]), 'pop', 0.9);                         // iris opens on the intertitle: cork pop
  T.keys.forEach((k, i) => cue(DD(k), 'key', 1, { v: i }));  // typewriter, one key per drawing
  cue(DD(T.ding), 'ding', 1);                                // typewriter bell + sparkle
  cue(DD(T.ret), 'zip', 1);                                  // carriage return = Enter, the card squashes
  cue(DD(T.turn), 'click', 1);                               // THE TURN: cymbal crash + boom (music bar line)
  cue(DD(T.turn), 'whistle_up', 1);                          // the take: slide whistle up while he stretches
  cue(DD(T.turn), 'rip', 0.8);                               // the card is torn open
  cue(DD(T.land), 'bonk', 1);                                // lands squashed: woodblock + thump
  cue(DD(T.laurel), 'plink', 1);                             // the laurel falls back on his head
  cue(DD(T.mult), 'tok_lo', 1.1);                            // «Мульт» lands
  cue(DD(T.year), 'tok_hi', 1.1);                            // «1930-х» lands
  cue(DD(T.brand), 'pop', 1);                                // the brand plaque pops
  cue(DD(T.tada), 'tada', 1);                                // final pose
}

// ---------------------------------------------------------------- render
function filmEnv(t) {
  const k = 1 - E.ioQ(inv(6.45, 7.0, t));                    // the film settles into the poster
  return { weave: k, flicker: 0.4 + 0.6 * k, dust: 0.22 + 0.78 * k, scratch: k, grain: 1 };
}
function renderAt(t) {
  const f = Math.round(t * 24), d = Math.min(K.dOf(t), T.freeze);
  if (d !== cacheD) { drawDrawing(d); cacheD = d; }           // the cache returns exactly what a fresh draw would
  if (!FILM_ON()) { ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.globalAlpha = 1; ctx.globalCompositeOperation = 'source-over'; ctx.drawImage(SRC, 0, 0); return; }
  const env = filmEnv(t);
  // grain is seeded per DRAWING (12/s, the raw drawing number: it keeps living on the frozen poster); weave, flicker, dust
  // and scratches per FILM FRAME (24/s). Per-frame grain was tried: 48.3 MB instead of ~33 MB for the same look (?grain=f)
  if (QS.get('grain') !== 'f') env.gseed = 'd' + K.dOf(t);
  FILM.compose(ctx, SRC, f, env);
}
function drawDrawing(d) {
  RH.d = d;
  const c = c0;
  c.setTransform(1, 0, 0, 1, 0, 0); c.globalAlpha = 1; c.globalCompositeOperation = 'source-over'; c.filter = 'none';
  c.fillStyle = PAL.black; c.fillRect(0, 0, CW, CH);
  if (d <= 28) s1(c, d); else if (d < T.turn) s2(c, d); else s3(c, d);
  c.setTransform(1, 0, 0, 1, 0, 0);
  if (SOFT_ON()) {                                            // old lens: a touch of softness, once per drawing
    c1.setTransform(1, 0, 0, 1, 0, 0); c1.filter = 'blur(0.65px)'; c1.drawImage(D0, 0, 0); c1.filter = 'none';
    SRC = D1;
  } else SRC = D0;
}

// ---------------------------------------------------------------- s1: Art Deco title card
function titleCard(c, d) {
  // light card, slow sunburst from under the title, notched double frame, fan on top
  DECO.rays(c, 960, 1240, 40, '#d4d3cc', '#c6c5be', -Math.PI / 2 + 0.006 * d);
  const g = c.createRadialGradient(960, 520, 120, 960, 520, 1100);
  g.addColorStop(0, 'rgba(255,255,250,0.30)'); g.addColorStop(1, 'rgba(60,60,58,0.22)');
  c.fillStyle = g; c.fillRect(0, 0, CW, CH);
  // three Deco rings rising behind the ribbon (a sunrise), light so the ribbon and the title stay on top
  for (const [r, col] of [[500, '#a9a8a1'], [430, '#c9c8c1'], [360, '#8e8d87'], [300, '#b9b8b1']]) { c.fillStyle = col; c.beginPath(); c.arc(960, 1090, r, Math.PI, 2 * Math.PI); c.fill(); }
  DECO.frame(c, 46, 40, 1874, 1040, { w: 8, gap: 16, notch: 40, dia: 14 });
  const fb = bounce(d, 2, 1);
  c.save(); c.translate(960, 52); c.scale(1 + 0.05 * fb.sq, 1 - 0.04 * fb.sq);
  DECO.fan(c, 0, 0 + 70, 118, 11, { bg: '#d4d3cc' });
  c.restore();
  // title, letter by letter, a ripple of bounces to the beat
  const size = 196;
  TITLE1.forEach((w, li) => {
    DECO.word(c, w, 960, li ? 712 : 476, {
      size, font: 'Deco', track: 14, ext: 15, lw: 6,
      bob: i => { const b = bounce(d, i * 0.75 + li * 2.5, 16); return { dy: b.dy, sx: b.sx, sy: b.sy }; },
    });
  });
  // ribbon: «звуковой мультфильм» (the band is as wide as the words + margins)
  const rb = bounce(d, 5, 9);
  c.font = "68px 'Card'";
  const tw = c.measureText('ЗВУКОВОЙ МУЛЬТФИЛЬМ').width;
  c.save(); c.translate(960, 850 + rb.dy); c.scale(rb.sx, rb.sy);
  DECO.ribbon(c, 0, 0, tw + 96, 92, { id: 'rib' });
  c.font = "68px 'Card'"; c.textAlign = 'center'; c.textBaseline = 'alphabetic'; c.fillStyle = PAL.ink;
  c.fillText('ЗВУКОВОЙ МУЛЬТФИЛЬМ', 0, 24);
  c.textAlign = 'left';
  c.restore();
}
function s1(c, d) {
  titleCard(c, d);
  let r = 2000, cy = 560;
  if (d <= T.irisIn[1]) r = lerp(620, 1200, E.outQ(inv(T.irisIn[0], T.irisIn[1], d)));
  if (d >= T.irisOut[0]) { r = lerp(1200, 46, E.ioQ(inv(T.irisOut[0], T.irisOut[1], d))); cy = IRIS_C[1]; }
  RH.iris(c, CW, CH, IRIS_C[0], cy, r);
}

// ---------------------------------------------------------------- s2: intertitle, typewriter
function intertitleCard(c, d, withText) {
  const typed = T.keys.filter(k => d >= k).length;
  const strike = T.keys.indexOf(d);                          // a key hits on this drawing
  const sq = d === T.ret ? 1 : d === T.ret + 1 ? 1.6 : 0;    // Enter: the card squashes before the burst
  c.fillStyle = '#141413'; c.fillRect(-60, -60, CW + 120, CH + 120);
  c.save();
  c.translate(960, 540 + (strike >= 0 ? 3 : 0));
  c.scale(1 + 0.03 * sq, 1 - 0.055 * sq);
  c.translate(-960, -540);
  // the card: soft spotlight on black, white notched border, Deco rules above and below the line
  const g = c.createRadialGradient(960, 560, 60, 960, 560, 900);
  g.addColorStop(0, 'rgba(70,70,66,0.55)'); g.addColorStop(1, 'rgba(0,0,0,0)');
  c.fillStyle = g; c.fillRect(0, 0, CW, CH);
  DECO.frame(c, 96, 84, 1824, 996, { col: PAL.white, w: 6, gap: 15, notch: 36, dia: 12 });
  const rule = (y, r) => {
    c.strokeStyle = PAL.white; c.lineWidth = 3;
    c.beginPath(); c.moveTo(960 - r, y); c.lineTo(960 - 30, y); c.moveTo(960 + 30, y); c.lineTo(960 + r, y); c.stroke();
    c.fillStyle = PAL.white; c.beginPath(); c.moveTo(960, y - 14); c.lineTo(974, y); c.lineTo(960, y + 14); c.lineTo(946, y); c.closePath(); c.fill();
  };
  const rb = bounce(d, 0, 1);
  rule(392 - 4 * rb.sq, 330); rule(738 + 4 * rb.sq, 330);
  if (withText) {
    // the line: Courier New Bold, typed one key per drawing; a struck letter jumps up a little (the type bar)
    const size = 148;
    c.font = `${size}px 'Type'`; c.textBaseline = 'alphabetic';
    const cw = c.measureText('M').width, x0 = 960 - cw * CODE.length / 2, base = 612;
    for (let i = 0; i < typed; i++) {
      const hit = T.keys[i] === d, b = bounce(d, i * 0.5, 5);
      c.save(); c.translate(x0 + cw * (i + 0.5), base + (hit ? -9 : b.dy)); c.scale(hit ? 1.1 : b.sx, hit ? 1.1 : b.sy);
      c.fillStyle = '#f2f1ea'; c.textAlign = 'center'; c.fillText(CODE[i], 0, 0); c.textAlign = 'left';
      c.restore();
    }
    // cursor: an underscore after the last typed key, blinking 3 times a second (hidden on a strike)
    if (strike < 0 && d < T.ret && Math.floor((d - T.s2) / 2) % 2 === 0) {
      c.fillStyle = '#f2f1ea'; c.fillRect(x0 + cw * typed + 6, base + 14, cw - 12, 10);
    }
    // the bell: a little four-point sparkle at the end of the line
    if (d >= T.ding && d < T.ding + 3) {
      const k = d - T.ding, sx = x0 + cw * CODE.length + 52, sy = base - 112, r = [34, 46, 24][k];
      c.fillStyle = PAL.white; c.beginPath();
      for (let i = 0; i < 8; i++) { const a = i * Math.PI / 4, rr = i % 2 ? r * 0.22 : r; c.lineTo(sx + Math.cos(a) * rr, sy + Math.sin(a) * rr); }
      c.closePath(); c.fill();
    }
  }
  c.restore();
}
function s2(c, d) {
  intertitleCard(c, d, true);
  if (d <= T.irisIn2[1]) RH.iris(c, CW, CH, IRIS_C[0], IRIS_C[1], lerp(46, 1200, E.outQ(inv(T.irisIn2[0], T.irisIn2[1], d))));
}

// ---------------------------------------------------------------- s3: the turn, the dance, the poster
const SHAKE = { 53: [16, -11], 54: [-11, 8], 55: [6, -4], 56: [-3, 2] };
const BURST = { 53: 790, 54: 720, 55: 560 };                     // the white star behind the hero, gone when he lands
const HOLE = { 53: 760, 54: 1380 };                               // the torn hole in the intertitle card
function stage(c, d) {
  DECO.rays(c, 960, 590, 32, '#b6b5ae', '#a5a49d', -Math.PI / 2 + 0.0045 * (Math.min(d, T.tada) - T.turn));
  const g = c.createRadialGradient(960, 600, 80, 960, 600, 1050);
  g.addColorStop(0, 'rgba(255,255,250,0.32)'); g.addColorStop(1, 'rgba(40,40,38,0.30)');
  c.fillStyle = g; c.fillRect(0, 0, CW, CH);
  // stage floor with a spotlight pool
  c.fillStyle = '#7b7a74'; c.fillRect(0, 900, CW, 180);
  const pb = d >= T.laurel && d < T.tada ? bounce(d, 0, 1).sq * (1 - E.ioQ(inv(T.brand, T.tada, d))) : 0;
  c.fillStyle = '#9b9a94'; c.beginPath(); c.ellipse(960, 990, 470 * (1 + 0.04 * pb), 62 * (1 + 0.04 * pb), 0, 0, Math.PI * 2); c.fill();
  c.fillStyle = PAL.ink; c.fillRect(0, 896, CW, 6);
}
// hero pose for drawing d
function heroPose(d) {
  const base = Object.assign({}, HERO_AT, { id: 'hero' });
  const k = d - T.turn;
  if (k <= 2) {                                             // the take: stretched, eyes popping, glasses and laurel flying
    return Object.assign(base, {
      sy: [1.3, 1.27, 1.16][k], sx: [0.8, 0.82, 0.9][k], dy: [-58, -66, -40][k], take: 1, mouth: 'o', brow: 1,
      eye: { s: [1.55, 1.5, 1.34][k], pop: [20, 18, 10][k], look: [0, -0.2] }, glassesLift: [70, 84, 62][k],
      laurelLift: [64, 88, 104][k], laurelRot: [-0.22, -0.34, -0.42][k],
      armR: { h: [128, -326], bend: -0.14, glove: 'open', gAng: -0.1, spread: 1.25 },
      armL: { h: [-138, -318], bend: 0.14, glove: 'fist', spatAng: -0.2 },
      legL: { a: [-18, -6], bend: 0.05 }, legR: { a: [18, -6], bend: -0.05 },
    });
  }
  if (k <= 7) {                                             // lands squashed, overshoots, settles; the laurel falls back
    const j = k - 3;                                        // d56..d60
    const sy = [0.74, 1.1, 0.95, 1.0, 1.0][j], sxx = [1.24, 0.94, 1.04, 1.0, 1.0][j];
    return Object.assign(base, {
      sy, sx: sxx, dy: [0, -10, 0, 0, 0][j], brow: [0.7, 0.5, 0.3, 0.2, 0.1][j], mouth: 'smile',
      laurelLift: [112, 98, 68, 30, 8][j], laurelRot: [-0.4, -0.3, -0.18, -0.08, -0.02][j],
      armR: { h: [[176, -150], [160, -196], [156, -236], [152, -272], [150, -296]][j], bend: -0.3, glove: 'open' },
      armL: { h: [[-176, -140], [-168, -160], [-164, -168], [-164, -170], [-164, -170]][j], bend: 0.28, glove: 'fist', spatAng: -0.1 },
      legL: { a: [[-62, -12], [-46, -14], [-44, -14], [-44, -14], [-44, -14]][j], bend: 0.28 },
      legR: { a: [[62, -12], [46, -14], [44, -14], [44, -14], [44, -14]][j], bend: -0.28 },
      eye: { s: 1, look: [0, 0], blink: j === 2 ? 0.7 : 0 },
    });
  }
  if (d < T.tada) {                                         // the dance: bounce on the beats, wave, sway, feet tap
    const decay = 1 - E.ioQ(inv(T.brand, T.tada, d));
    const b = bounce(d, 0, 22 * decay), ph = (d - T.laurel) / BEAT;
    const sw = Math.sin(Math.PI * 2 * ph);                  // one swing of the wave per beat
    const lean = 0.075 * Math.sin(Math.PI * ph) * decay;
    const footL = (Math.floor(ph) % 2 === 0) ? 1 : 0, lift = 20 * Math.max(0, Math.sin(Math.PI * (ph % 1))) * decay;
    return Object.assign(base, {
      sy: b.sy, sx: b.sx, dy: b.dy, lean, mouth: d % 8 < 4 ? 'grin' : 'smile', brow: 0.15,
      armR: { h: [150 + 44 * sw, -322 + 12 * Math.abs(Math.cos(Math.PI * 2 * ph))], bend: -0.32 * sw - 0.08, glove: 'open', gAng: 0.38 * sw, spread: 1.1 },
      armL: { h: [-166, -172 + 10 * b.sq], bend: 0.28, glove: 'fist', spatAng: -0.1 + 0.1 * sw },
      legL: { a: [-44, -14 - lift * footL], bend: 0.28 }, legR: { a: [44, -14 - lift * (1 - footL)], bend: -0.28 },
      eye: { s: 1, look: [0.15 * sw, 0], blink: d === 66 ? 1 : 0 },
    });
  }
  const j = Math.min(3, d - T.tada);                        // d81..d84: «та-да!» pose, settles; frozen from d84
  return Object.assign(base, {
    sy: [1.07, 0.97, 1.0, 1.0][j], sx: [0.95, 1.02, 1.0, 1.0][j], dy: [-10, 0, 0, 0][j], lean: -0.035, mouth: 'grin', brow: 0.35,
    armR: { h: [196, -318], bend: -0.24, glove: 'open', gAng: -0.2, spread: 1.15 },
    armL: { h: [-190, -222], bend: 0.3, glove: 'fist', spatAng: 0.16 },
    legL: { a: [-50, -14], bend: 0.3 }, legR: { a: [50, -14], bend: -0.3 },
    eye: { s: 1, look: [0, 0.1] },
  });
}
// a word drops from above and lands squashed on drawing `land`, then bobs with the beat until the poster
function dropBob(d, land, i) {
  const k = d - land;
  if (k < -3) return { a: 0 };
  if (k < 0) return { dy: [-430, -290, -125][k + 3], sx: 0.94, sy: 1.12 };
  if (k <= 3) return { dy: [0, -12, 0, 0][k], sx: [1.13, 0.95, 1.02, 1][k], sy: [0.8, 1.08, 0.97, 1][k] };
  const decay = 1 - E.ioQ(inv(T.brand + 1, T.tada + 1, d));
  const b = bounce(d, i * 0.6, 8 * decay);
  return { dy: b.dy, sx: 1 + (b.sx - 1) * decay, sy: 1 + (b.sy - 1) * decay };
}
function posterText(c, d) {
  if (d < T.mult - 3) return;
  const word2 = POSTER.indexOf(' ') + 1;
  DECO.word(c, POSTER, 960, 250, {
    size: 200, font: 'Deco', track: 6, ext: 14, lw: 6,
    bob: i => (i < word2 ? dropBob(d, T.mult, i) : dropBob(d, T.year, i)),
  });
  // brand plaque pops
  const k = d - T.brand;
  if (k >= 0) {
    const sc = [1.25, 0.93, 1.02][k] || 1;
    c.save(); c.translate(960, 326); c.scale(sc, sc);
    c.font = "70px 'Card'";
    const w = c.measureText(BRAND).width + 64;
    RH.shape(c, PEN.rect(-w / 2, -45, w, 90, 10), { fill: PAL.white, w: 5, id: 'plq', boil: 0.3 });
    c.strokeStyle = PAL.ink; c.lineWidth = 1.8; c.strokeRect(-w / 2 + 9, -36, w - 18, 72);
    c.fillStyle = PAL.ink; c.textAlign = 'center'; c.textBaseline = 'alphabetic'; c.fillText(BRAND, 0, 25); c.textAlign = 'left';
    c.restore();
  }
}
// landing: two little dust clouds roll out from the shoes and fade (d56-d58)
function puffs(c, d) {
  const k = d - T.land;
  if (k < 0 || k > 2) return;
  for (const sd of [-1, 1]) {
    const x = 960 + sd * (150 + 70 * k), y = 975 - 8 * k, s = [0.8, 1.05, 1.2][k], a = [1, 0.85, 0.5][k];
    c.save(); c.globalAlpha = a; c.translate(x, y); c.scale(s * sd, s);
    const blobs = [[0, 0, 30], [-30, 8, 22], [26, 10, 20], [8, -20, 20]];
    const parts = blobs.map(([bx, by, r]) => RH.ell(bx, by, r, r * 0.86));
    RH.silhouette(c, parts, PAL.white, 4, 'puff' + sd);
    c.restore();
  }
}
function s3(c, d) {
  const sh = SHAKE[d] || [0, 0];
  c.save(); c.translate(sh[0], sh[1]);
  stage(c, d);
  if (BURST[d]) {
    const r = BURST[d];
    RH.burst(c, 960, 600, r * 0.56, r, 16, { fill: PAL.white, w: 13, id: 'burst', rot: 0.1 });
    RH.burst(c, 960, 600, r * 0.36, r * 0.62, 12, { fill: PAL.g5, w: 6, id: 'burst2', rot: 0.35 });
  }
  DECO.frame(c, 34, 30, 1886, 1050, { w: 8, gap: 16, notch: 40, dia: 14 });
  puffs(c, d);
  const hp = heroPose(d);
  HERO_RH.draw(c, hp);
  posterText(c, d);                                         // text over the hero: legibility wins if they ever meet
  if (HOLE[d]) {                                            // the intertitle card torn open: a starburst hole, white torn rim
    const r = HOLE[d], hole = RH.burst(c, 960, 590, r * 0.6, r, 14, { id: 'hole', rot: 0.25, jag: 0.34 });
    c.save();
    const outside = new Path2D(); outside.rect(-80, -80, CW + 160, CH + 160); outside.addPath(hole);
    c.clip(outside, 'evenodd');
    intertitleCard(c, T.ret + 1, false);
    c.restore();
    RH.stroke(c, hole, 22, PAL.ink); RH.stroke(c, hole, 12, PAL.white);
  }
  c.restore();
}
