// core.js — deterministic helpers shared by every scene: seeded random, easing, timing lookups, camera.
// Everything is a function of time t. No Math.random, no clocks: a re-render gives the same pixels.
// Template version of ./video-jobs/cartoon-cc/engine/core.js: word() also strips leading quotes/brackets,
// plus K.firstTick / K.lastTick (first/last drawing of a scene on twos, for chained transitions) and
// K.dOf / K.dAt / K.at (events compared by drawing number instead of float seconds), K.pchip (monotone camera keys,
// + K.pchipStalls) and the rhythm helpers K.beat / K.beatPh / K.bounce (beats from bpm + an anchor time).
(function (G) {
  'use strict';

  function hashStr(s) {
    let h = 2166136261 >>> 0;
    for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); }
    return h >>> 0;
  }
  function hash(...parts) {
    let h = 0x811c9dc5;
    for (const p of parts) {
      const v = typeof p === 'number' ? (p * 2654435761) >>> 0 : hashStr(String(p));
      h = Math.imul(h ^ v, 0x01000193) >>> 0;
      h ^= h >>> 13;
    }
    return h >>> 0;
  }
  function mulberry32(a) {
    return function () {
      a |= 0; a = (a + 0x6D2B79F5) | 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  // seeded generator: same parts -> same sequence. Draw ALL numbers you need first, then skip invisible items
  // (drawing inside an `if` shifts the sequence and makes neighbours jump).
  const rngOf = (...parts) => mulberry32(hash(...parts));

  const clamp = (v, a = 0, b = 1) => Math.max(a, Math.min(b, v));
  const lerp = (a, b, k) => a + (b - a) * k;
  const inv = (a, b, v) => clamp((v - a) / (b - a));           // 0..1 progress of v in [a,b]
  const smooth = k => k * k * (3 - 2 * k);
  const E = {
    lin: k => k,
    inQ: k => k * k, outQ: k => 1 - (1 - k) * (1 - k), ioQ: k => (k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2),
    outC: k => 1 - Math.pow(1 - k, 3), inC: k => k * k * k, ioC: k => (k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2),
    outBack: k => { const c1 = 1.70158, c3 = c1 + 1; return 1 + c3 * Math.pow(k - 1, 3) + c1 * Math.pow(k - 1, 2); },
    outElastic: k => (k === 0 || k === 1 ? k : Math.pow(2, -10 * k) * Math.sin((k * 10 - 0.75) * (2 * Math.PI) / 3) + 1),
    smooth,
  };
  // progress of t inside [a, a+d] with easing
  const tw = (t, a, d, ease = E.ioQ) => ease(inv(a, a + d, t));
  // hand-drawn timing: animation pose changes only 12 times a second ("on twos" at 24 fps)
  const twos = t => Math.floor(t * 12 + 1e-3) / 12;   // 1e-3 drawing: absorbs JSON rounding (53/12 stored as 4.416667)
  // events by DRAWING NUMBER, not float seconds: `tt >= T + 2 / 12` can miss its drawing by float error
  // (53/12 + 2/12 < 55/12); `K.at(tt, T, 2)` cannot. dOf(t) = index of the drawing that shows t (= pen.d);
  // dAt(T) = first drawing at or after T — the one where cue(T) sounds (cue() snaps up the same way);
  // at(tt, T, n) = true from n drawings after dAt(T) on: the robust form of `tt >= T` (n = 0).
  const dOf = t => Math.floor(t * 12 + 1e-3);
  const dAt = t => Math.ceil(t * 12 - 1e-3);
  const at = (tt, T, n = 0) => dOf(tt) >= dAt(T) + n;

  // timing lookups from window.TIMING (built by timing/build_timing.py or timing/fake_timing.py)
  // word('кодом', 2) = the 2nd «кодом». A timing word keeps its punctuation ('Code.', 'вышло —', '«Привет'):
  // a bare query matches the word without leading quotes/brackets and trailing punctuation ('тоже' finds 'тоже' and
  // 'тоже.'), a query with punctuation matches only that exact token ('тоже.' skips a bare 'тоже'). Occurrence n counts
  // matching words only. timing/timing_common.py uses the same rule.
  const normWord = s => String(s).split(' ')[0].replace(/^[«"'(\[„“]+/, '').replace(/[.,:;!?…»"')\]—–-]+$/, '');
  function word(text, n = 1) {
    let k = 0;
    for (const w of G.TIMING.words) if (w.w === text || normWord(w.w) === text) { if (++k === n) return w; }
    throw new Error('word not in timing: ' + text + ' #' + n + ' (found ' + k + ')');
  }
  function scene(name) {
    const s = G.TIMING.scenes.find(x => x.name === name);
    if (!s) throw new Error('scene not in timing: ' + name);
    return s;
  }
  // first / last drawing (tick on twos) that renderAt shows for a scene: a camera move into the next scene must
  // finish by lastTick - 1/12 (on twos the last drawing is held for two frames), the next scene starts at firstTick
  const firstTick = name => twos(Math.ceil(scene(name).start * G.TIMING.fps - 1e-6) / G.TIMING.fps);
  const lastTick = name => twos((Math.ceil(scene(name).end * G.TIMING.fps - 1e-6) - 1) / G.TIMING.fps);
  function mouthAt(t) {
    const m = G.TIMING.mouth, i = Math.floor(twos(t) * G.TIMING.fps);
    return m[Math.max(0, Math.min(m.length - 1, i))] || 0;
  }

  // camera: world -> screen. zoom 1 in landscape == 1920 world units across the frame (1080 in portrait).
  function applyCamera(ctx, W, H, cam, base) {
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.translate(W / 2, H / 2);
    ctx.scale(base * cam.zoom, base * cam.zoom);
    if (cam.rot) ctx.rotate(cam.rot);
    ctx.translate(-cam.x, -cam.y);
  }
  // log-zoom + linear position. In a long dive the target drifts sideways mid-way; for deep dives slide the target
  // linearly in screen space instead (see gloss zoomTo).
  const lerpCam = (a, b, k) => ({ x: lerp(a.x, b.x, k), y: lerp(a.y, b.y, k), zoom: Math.exp(lerp(Math.log(a.zoom), Math.log(b.zoom), k)), rot: lerp(a.rot || 0, b.rot || 0, k) });

  // monotone cubic through camera keys (PCHIP, Fritsch-Butland): passes every key, never overshoots between keys, eases
  // in and out at the first and last key. keys = [[t, v], ...] sorted by t, v = a number or an array of numbers
  // (e.g. [x, y, z, lookX, lookY, lookZ]); returns the same shape. A key where EVERY component reverses direction gets a
  // zero tangent on all of them and the camera halts there for a moment (pitfall No 160): keep at least one component
  // monotone through each key; K.pchipStalls(keys) lists such keys.
  function pchipSlope(keys, k, d) {
    const n = keys.length;
    if (k === 0 || k === n - 1) return 0;
    const v = (i) => (Array.isArray(keys[i][1]) ? keys[i][1][d] : keys[i][1]);
    const h0 = keys[k][0] - keys[k - 1][0], h1 = keys[k + 1][0] - keys[k][0];
    const d0 = (v(k) - v(k - 1)) / h0, d1 = (v(k + 1) - v(k)) / h1;
    if (d0 * d1 <= 0) return 0;
    const w1 = 2 * h1 + h0, w2 = h1 + 2 * h0;
    return (w1 + w2) / (w1 / d0 + w2 / d1);
  }
  function pchip(keys, t) {
    const n = keys.length, vec = Array.isArray(keys[0][1]);
    const out = v => (vec ? v.slice() : v);
    if (t <= keys[0][0]) return out(keys[0][1]);
    if (t >= keys[n - 1][0]) return out(keys[n - 1][1]);
    let i = 0; while (t > keys[i + 1][0]) i++;
    const t0 = keys[i][0], h = keys[i + 1][0] - t0, s = (t - t0) / h, s2 = s * s, s3 = s2 * s;
    const at1 = (p0, p1, d) => { const m0 = pchipSlope(keys, i, d) * h, m1 = pchipSlope(keys, i + 1, d) * h;
      return (2 * s3 - 3 * s2 + 1) * p0 + (s3 - 2 * s2 + s) * m0 + (-2 * s3 + 3 * s2) * p1 + (s3 - s2) * m1; };
    return vec ? keys[i][1].map((p0, d) => at1(p0, keys[i + 1][1][d], d)) : at1(keys[i][1], keys[i + 1][1], 0);
  }
  // inner keys where all components get a zero tangent (the camera stops dead there): [{ i, t }]. A hold (the next key
  // repeats the value) is listed too — there the stop is meant.
  function pchipStalls(keys) {
    const dims = Array.isArray(keys[0][1]) ? keys[0][1].length : 1, out = [];
    for (let i = 1; i < keys.length - 1; i++) {
      let moving = false;
      for (let d = 0; d < dims; d++) if (pchipSlope(keys, i, d) !== 0) moving = true;
      if (!moving) out.push({ i, t: keys[i][0] });
    }
    return out;
  }

  // rhythm: beats of `bpm` with a beat ON `anchor` (seconds; sound/synth.py puts its bar line on the anchor cue, the turn,
  // so take the same time and the same BPM, e.g. one bar from the turn to the poster: bpm = 240 / (poster - turn), pitfall
  // No 138). Feed tt = K.twos(t) for hand-drawn motion on twos. beat(t, bpm, anchor) -> { n: beat index (0 = the beat on
  // the anchor, negative before it), ph: phase 0 on the beat .. 1 just before the next }; ofs shifts by a share of a beat
  // (a ripple through letters: ofs = i * 0.1).
  function beat(t, bpm, anchor = 0, ofs = 0) {
    const x = (t - anchor) * bpm / 60 - ofs, n = Math.floor(x + 1e-6);
    return { n, ph: Math.max(0, x - n) };
  }
  const beatPh = (t, bpm, anchor = 0, ofs = 0) => beat(t, bpm, anchor, ofs).ph;
  // rubber-hose bounce: down and squashed ON the beat, up between beats, stretched on the way up and down.
  // A = jump height (px); -> { dy (<= 0, up), sx, sy (squash and stretch scales, multiply the size), sq (0..1 squash), p }
  function bounce(t, bpm, anchor = 0, A = 1, ofs = 0) {
    const p = beatPh(t, bpm, anchor, ofs), up = Math.sin(Math.PI * p);
    const sq = Math.max(0, 1 - Math.min(p, 1 - p) / 0.14);
    const st = Math.max(0, 1 - Math.abs(p - 0.25) / 0.14) + Math.max(0, 1 - Math.abs(p - 0.75) / 0.14);
    return { dy: -A * up, sx: 1 + 0.085 * sq - 0.03 * st, sy: 1 - 0.11 * sq + 0.05 * st, sq, p };
  }

  G.K = { hash, hashStr, mulberry32, rngOf, clamp, lerp, inv, smooth, E, tw, twos, dOf, dAt, at, word, normWord, scene, firstTick, lastTick, mouthAt, applyCamera, lerpCam,
    pchip, pchipStalls, beat, beatPh, bounce };
})(window);
