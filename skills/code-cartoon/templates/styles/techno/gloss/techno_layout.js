// techno_layout.js — one place for the layout (16:9 layout px: origin = frame centre, y down; 1 world unit = 100 px)
// and for every time of the story. Beat boundaries come from TIMING.scenes, the rest is relative to them.
const K = window.K;
export const FPS = TIMING.fps, DUR = TIMING.duration;
export const U = 100, X = x => x / U, Y = y => -y / U;
export const VW = 19.2, VH = 10.8, FOV = 30, D0 = (VH / 2) / Math.tan(FOV / 2 * Math.PI / 180);   // 20.15

const S1 = K.scene('s1_title'), S2 = K.scene('s2_terminal'), S3 = K.scene('s3_hero'), S4 = K.scene('s4_poster');
export const TURN = S3.start;                       // 4.4 s: Enter, the pulse
export const STILL = S4.start;                      // 7.0 s: the poster, only slow drift from here

// ---- layout (px) ----
export const TITLE = { str: 'Мультик кодом', font: "'Sans'", size: 172, cx: 0, base: 58 };          // cap ~124 px
export const TERM = { cx: 330, cy: -6, w: 1000, h: 404, r: 28, head: 70 };                          // terminal window
export const CODE = { prompt: '❯ ', str: 'hero.wave()', font: "'CodeB'", size: 84,                   // cap ~61 px
  x: TERM.cx - TERM.w / 2 + 64, base: TERM.cy + 92 };
export const HERO = { x: -478, y: 334, s: 1.6 };    // feet (layout px), layout px per hero unit (~340 units tall)
export const HERO_C = { x: HERO.x - 5 * HERO.s, y: HERO.y - 178 * HERO.s };   // centre of the egg body
// subtitle = parts on one line: mono «code-cartoon» + proportional «· ExampleProduct» (all mono ran past the 5 % margin)
export const POSTER = { str: 'Техно-моушн', font: "'Sans'", size: 144, x: -196, base: 4,              // cap ~104 px
  sub: [{ s: 'code-cartoon', f: "'Code'", c: '#FFC57A' }, { s: ' · ExampleProduct', f: "'SansM'", c: '#E6ECF6' }],
  subSize: 68, subBase: 112 };                                                                       // cap ~49 px
export const FLOOR_Y = -3.75;                        // world y of the grid floor (hero feet stand on it)

// ---- times (s) ----
const turn = TURN;
export const T = {
  cloud: S1.start,
  form0: S1.start + 0.04, wipe0: 1.12, wipe1: 1.52,            // title: particles converge, crisp letters wipe in
  out0: S1.end - 0.46, out1: S1.end - 0.04,                    // title dissolves into the stream (1.94 .. 2.36)
  term0: S1.end - 0.45,                                         // stream departs to the terminal
  type0: S2.start + 0.62, type1: S2.start + 1.5,                // hero.wave() typed (3.02 .. 3.9)
  charge0: turn - 0.42,                                         // the swarm charges before the click
  turn, kick: 0.13, pulseV: 3200,                               // front speed px/s
  lock: turn + 0.98, wave0: turn + 1.02, wave1: S4.start - 0.42, waveEnd: S4.start - 0.06,
  ring0: S4.start - 1.25,                                       // ring unspools into the poster title (5.75)
  pwipe0: S4.start - 0.56, pwipe1: S4.start - 0.16,             // crisp poster title (6.44 .. 6.84)
  sub0: S4.start - 0.42, sub1: S4.start - 0.04,                 // subtitle typed (6.58 .. 6.96)
  still: STILL,
};
// code typing: one character per ~80 ms with a seeded human rhythm
export const TYPE_T = (() => {
  const r = K.rngOf('typing'), n = CODE.str.length, out = [];
  let acc = 0; const w = [];
  for (let i = 0; i < n; i++) { const v = 0.75 + r() * 0.5 + (CODE.str[i] === '.' || CODE.str[i] === '(' ? 0.35 : 0); w.push(v); acc += v; }
  let t = T.type0;
  for (let i = 0; i < n; i++) { out.push(t); t += (T.type1 - T.type0) * w[i] / acc; }
  return out;
})();
