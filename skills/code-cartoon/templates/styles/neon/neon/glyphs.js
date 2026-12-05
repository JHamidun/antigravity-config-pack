// glyphs.js — neon letters are bent from ONE tube along a monoline skeleton, so the text is not a font: every glyph is
// a centre line. Three sets:
//   SCRIPT — Russian cursive, one continuous line per word (copied from the thread kit, templates/styles/thread/thread/
//            glyphs.js, + capital Н and lowercase е drawn for «Неон»): control points in x-height units (baseline 0,
//            x-height -1, capitals -1.7, descenders +0.72; y grows down), a word = one centripetal Catmull-Rom.
//   MONO   — monospace lowercase for the code line «hero.wave()» + the prompt «>»: strokes in cap-height units
//            (ascender -1, x-height -0.70), advance 0.62.
//   SANS   — proportional geometric sans for «code-cartoon · ExampleProduct»: strokes in cap-height units (x-height -0.68).
// A stroke is a list of commands: ['M',x,y] ['L',x,y] ['A',cx,cy,rx,ry,a0,a1] (elliptic arc, angles in radians, y down,
// a = -PI/2 is the top) ['C',x,y] (a corner point: L with a rounded join is enough for neon bends).
(function (G) {
  'use strict';
  const PI = Math.PI;

  // ---------------- SCRIPT (x-height units) ----------------
  const SCRIPT = {
    'М': { w: 1.25, p: [[0.00, -0.05], [0.10, -0.08], [0.20, -0.45], [0.30, -1.10], [0.40, -1.62], [0.46, -1.70], [0.52, -1.55], [0.56, -1.00], [0.60, -0.55], [0.64, -0.50], [0.72, -1.00], [0.84, -1.55], [0.92, -1.70], [0.97, -1.58], [0.96, -1.00], [0.95, -0.35], [0.99, -0.04], [1.08, 0.00], [1.20, -0.16]] },
    'у': { w: 0.82, p: [[0.04, -0.92], [0.06, -0.55], [0.13, -0.12], [0.28, 0.00], [0.45, -0.18], [0.56, -0.60], [0.62, -0.96], [0.63, -0.55], [0.60, 0.10], [0.53, 0.55], [0.40, 0.72], [0.27, 0.62], [0.33, 0.36], [0.55, 0.12], [0.74, -0.05], [0.86, -0.18]] },
    'л': { w: 0.80, p: [[0.02, -0.10], [0.14, -0.22], [0.26, -0.55], [0.36, -0.88], [0.46, -1.00], [0.54, -0.92], [0.56, -0.55], [0.56, -0.12], [0.62, 0.00], [0.74, -0.16]] },
    'ь': { w: 0.78, p: [[0.06, -0.98], [0.08, -0.55], [0.08, -0.04], [0.10, -0.26], [0.22, -0.46], [0.44, -0.50], [0.58, -0.32], [0.50, -0.06], [0.30, 0.00], [0.14, -0.06], [0.26, -0.14], [0.48, -0.12], [0.70, -0.22]] },
    'т': { w: 1.02, p: [[0.02, -0.78], [0.08, -0.97], [0.15, -0.86], [0.15, -0.40], [0.14, 0.00], [0.16, -0.52], [0.26, -0.94], [0.36, -1.00], [0.44, -0.86], [0.45, -0.40], [0.44, 0.00], [0.46, -0.52], [0.56, -0.94], [0.66, -1.00], [0.74, -0.86], [0.75, -0.40], [0.76, -0.06], [0.84, 0.00], [0.96, -0.16]] },
    'и': { w: 0.82, p: [[0.04, -0.94], [0.06, -0.50], [0.10, -0.08], [0.22, 0.00], [0.36, -0.16], [0.50, -0.60], [0.57, -0.98], [0.58, -0.94], [0.57, -0.50], [0.57, -0.10], [0.64, 0.00], [0.76, -0.16]] },
    'к': { w: 0.74, p: [[0.05, -0.96], [0.06, -0.50], [0.06, 0.00], [0.07, -0.28], [0.14, -0.46], [0.32, -0.70], [0.46, -0.94], [0.40, -0.99], [0.26, -0.72], [0.15, -0.48], [0.28, -0.36], [0.40, -0.12], [0.50, 0.00], [0.62, -0.12]] },
    'о': { w: 0.76, p: [[0.30, 0.03], [0.55, -0.10], [0.64, -0.50], [0.56, -0.88], [0.36, -1.00], [0.14, -0.88], [0.05, -0.50], [0.13, -0.10], [0.33, 0.00], [0.55, -0.18], [0.63, -0.56], [0.58, -0.86], [0.47, -0.98], [0.42, -0.88], [0.58, -0.84], [0.76, -0.84]] },
    'д': { w: 0.84, p: [[0.30, -0.96], [0.55, -0.92], [0.38, -1.00], [0.15, -0.88], [0.05, -0.50], [0.14, -0.10], [0.34, 0.00], [0.52, -0.20], [0.60, -0.60], [0.63, -0.98], [0.62, -0.50], [0.60, 0.20], [0.52, 0.58], [0.36, 0.72], [0.24, 0.60], [0.34, 0.34], [0.60, 0.08], [0.82, -0.16]] },
    'м': { w: 0.96, p: [[0.16, -0.42], [0.13, -0.08], [0.06, -0.01], [0.05, -0.08], [0.14, -0.22], [0.25, -0.55], [0.33, -0.85], [0.40, -1.00], [0.43, -0.70], [0.44, -0.30], [0.44, -0.02], [0.46, -0.36], [0.55, -0.78], [0.63, -1.00], [0.66, -0.70], [0.67, -0.30], [0.68, -0.06], [0.78, 0.00], [0.92, -0.18]] },
    'н': { w: 0.84, p: [[0.03, -0.84], [0.08, -0.98], [0.10, -0.50], [0.09, 0.00], [0.10, -0.26], [0.15, -0.48], [0.34, -0.50], [0.52, -0.52], [0.58, -0.98], [0.59, -0.94], [0.58, -0.50], [0.58, -0.08], [0.66, 0.00], [0.78, -0.16]] },
    // new for «Неон»: capital Н = hooked left stem, retrace up to the bar, bar, right stem with a loop at the top
    'Н': { w: 1.06, p: [[0.02, -1.36], [0.10, -1.60], [0.22, -1.71], [0.30, -1.62], [0.27, -1.18], [0.20, -0.62], [0.14, -0.14], [0.08, 0.00], [0.03, -0.08], [0.10, -0.44], [0.16, -0.80], [0.34, -0.86], [0.56, -0.88], [0.72, -0.92], [0.82, -1.28], [0.90, -1.62], [0.96, -1.72], [0.98, -1.58], [0.90, -1.10], [0.84, -0.56], [0.82, -0.10], [0.88, 0.00], [1.00, -0.16]] },
    // lowercase е: bar-loop like the copybook «е»
    'е': { w: 0.74, p: [[0.00, -0.10], [0.12, -0.26], [0.32, -0.42], [0.50, -0.58], [0.56, -0.80], [0.44, -0.98], [0.24, -0.96], [0.08, -0.74], [0.04, -0.42], [0.12, -0.10], [0.32, 0.00], [0.52, -0.08], [0.66, -0.20]] },
  };

  // centripetal Catmull-Rom (alpha 0.5): no loops or overshoot on uneven spacing; ~1 sample per `step` world units
  function crc(C, step = 2.5) {
    const n = C.length, out = [C[0].slice()];
    if (n < 2) return out;
    const get = i => C[Math.max(0, Math.min(n - 1, i))];
    for (let i = 0; i < n - 1; i++) {
      let p0 = get(i - 1), p1 = get(i), p2 = get(i + 1), p3 = get(i + 2);
      if (i === 0) p0 = [2 * p1[0] - p2[0], 2 * p1[1] - p2[1]];
      if (i === n - 2) p3 = [2 * p2[0] - p1[0], 2 * p2[1] - p1[1]];
      const d = (a, b) => Math.max(1e-4, Math.pow(Math.hypot(b[0] - a[0], b[1] - a[1]), 0.5));
      const t0 = 0, t1 = t0 + d(p0, p1), t2 = t1 + d(p1, p2), t3 = t2 + d(p2, p3);
      const seg = Math.hypot(p2[0] - p1[0], p2[1] - p1[1]);
      const m = Math.max(2, Math.ceil(seg / step));
      for (let k = 1; k <= m; k++) {
        const t = t1 + (t2 - t1) * k / m, pt = [0, 0];
        for (let j = 0; j < 2; j++) {
          const A1 = (t1 - t) / (t1 - t0) * p0[j] + (t - t0) / (t1 - t0) * p1[j];
          const A2 = (t2 - t) / (t2 - t1) * p1[j] + (t - t1) / (t2 - t1) * p2[j];
          const A3 = (t3 - t) / (t3 - t2) * p2[j] + (t - t2) / (t3 - t2) * p3[j];
          const B1 = (t2 - t) / (t2 - t0) * A1 + (t - t0) / (t2 - t0) * A2;
          const B2 = (t3 - t) / (t3 - t1) * A2 + (t - t1) / (t3 - t1) * A3;
          pt[j] = (t2 - t) / (t2 - t1) * B1 + (t - t1) / (t2 - t1) * B2;
        }
        out.push(pt);
      }
    }
    return out;
  }

  // a written word as ONE centre line: { pts, letters: [{ch, i0, i1}] } (i0..i1 = indices of the letter's part of pts)
  function scriptWord(str, x0, y0, h, o = {}) {
    const slant = o.slant == null ? 0.22 : o.slant, track = o.track || 1, step = o.step || 2.5;
    const C = [], marks = [];
    let x = 0;
    for (const ch of Array.from(str)) {
      const g = SCRIPT[ch];
      if (!g) throw new Error('no script glyph for «' + ch + '»');
      const i0 = C.length;
      for (const [gx, gy] of g.p) C.push([x0 + (x + gx - gy * slant) * h, y0 + gy * h]);
      marks.push({ ch, c0: i0, c1: C.length - 1 });
      x += g.w * track;
    }
    // sample the spline segment by segment to know where each control point lands in the output (same curve as crc)
    const pts = [C[0].slice()], at = [0];
    for (let i = 0; i < C.length - 1; i++) {
      for (const p of crcSeg(C, i, step)) pts.push(p);
      at.push(pts.length - 1);
    }
    const letters = marks.map(m => ({ ch: m.ch, i0: at[m.c0], i1: at[m.c1] }));
    return { pts, letters, w: x * h };
  }
  // the spline piece between window[a] and window[a+1] with the true neighbours as tangent guides (same maths as crc)
  function crcSeg(C, a, step) {
    const n = C.length;
    const get = i => C[Math.max(0, Math.min(n - 1, i))];
    let p0 = get(a - 1), p1 = get(a), p2 = get(a + 1), p3 = get(a + 2);
    if (a === 0) p0 = [2 * p1[0] - p2[0], 2 * p1[1] - p2[1]];
    if (a + 2 > n - 1) p3 = [2 * p2[0] - p1[0], 2 * p2[1] - p1[1]];
    const d = (u, v) => Math.max(1e-4, Math.pow(Math.hypot(v[0] - u[0], v[1] - u[1]), 0.5));
    const t0 = 0, t1 = t0 + d(p0, p1), t2 = t1 + d(p1, p2), t3 = t2 + d(p2, p3);
    const seg = Math.hypot(p2[0] - p1[0], p2[1] - p1[1]);
    const m = Math.max(2, Math.ceil(seg / step)), out = [];
    for (let k = 1; k <= m; k++) {
      const t = t1 + (t2 - t1) * k / m, pt = [0, 0];
      for (let j = 0; j < 2; j++) {
        const A1 = (t1 - t) / (t1 - t0) * p0[j] + (t - t0) / (t1 - t0) * p1[j];
        const A2 = (t2 - t) / (t2 - t1) * p1[j] + (t - t1) / (t2 - t1) * p2[j];
        const A3 = (t3 - t) / (t3 - t2) * p2[j] + (t - t2) / (t3 - t2) * p3[j];
        const B1 = (t2 - t) / (t2 - t0) * A1 + (t - t0) / (t2 - t0) * A2;
        const B2 = (t3 - t) / (t3 - t1) * A2 + (t - t1) / (t3 - t1) * A3;
        pt[j] = (t2 - t) / (t2 - t1) * B1 + (t - t1) / (t2 - t1) * B2;
      }
      out.push(pt);
    }
    return out;
  }

  // ---------------- stroke glyphs (cap-height units) ----------------
  const A = (cx, cy, rx, ry, a0, a1) => ['A', cx, cy, rx, ry, a0, a1];
  const MONO = {
    '>': { w: 0.62, s: [[['M', 0.10, -0.64], ['C', 0.50, -0.35], ['L', 0.10, -0.06]]] },
    'h': { w: 0.62, s: [[['M', 0.12, -1.0], ['L', 0.12, 0.0]], [['M', 0.12, -0.42], A(0.31, -0.42, 0.19, 0.28, PI, 2 * PI), ['L', 0.50, 0.0]]] },
    'e': { w: 0.62, s: [[['M', 0.11, -0.36], ['L', 0.51, -0.36], A(0.31, -0.35, 0.20, 0.35, 0, -2 * PI + 0.9)]] },
    'r': { w: 0.62, s: [[['M', 0.16, -0.70], ['L', 0.16, 0.0]], [['M', 0.16, -0.40], A(0.38, -0.40, 0.22, 0.29, PI, 1.62 * PI), ['L', 0.54, -0.64]]] },
    'o': { w: 0.62, s: [[A(0.31, -0.35, 0.21, 0.35, PI, 3 * PI)]] },
    '.': { w: 0.62, s: [[A(0.31, -0.07, 0.06, 0.06, PI, 3 * PI)]] },
    'w': { w: 0.62, s: [[['M', 0.02, -0.70], ['C', 0.15, 0.0], ['C', 0.31, -0.50], ['C', 0.47, 0.0], ['L', 0.60, -0.70]]] },
    'a': { w: 0.62, s: [[A(0.31, -0.50, 0.19, 0.20, 1.18 * PI, 2 * PI), ['L', 0.50, 0.0]], [['M', 0.50, -0.37], ['L', 0.31, -0.37], A(0.31, -0.185, 0.20, 0.185, -PI / 2, -2 * PI + 0.45)]] },
    'v': { w: 0.62, s: [[['M', 0.05, -0.70], ['C', 0.31, 0.0], ['L', 0.57, -0.70]]] },
    '(': { w: 0.62, s: [[A(0.60, -0.40, 0.30, 0.68, -2.25, -4.033)]] },
    ')': { w: 0.62, s: [[A(0.02, -0.40, 0.30, 0.68, -0.89, 0.89)]] },
    ' ': { w: 0.62, s: [] },
  };
  const SANS = {
    'c': { w: 0.62, s: [[A(0.32, -0.34, 0.25, 0.34, -0.72, -2 * PI + 0.72)]] },
    'o': { w: 0.66, s: [[A(0.33, -0.34, 0.26, 0.34, PI, 3 * PI)]] },
    'd': { w: 0.66, s: [[A(0.30, -0.34, 0.25, 0.34, 0, 2 * PI)], [['M', 0.56, -1.0], ['L', 0.56, 0.0]]] },
    'e': { w: 0.66, s: [[['M', 0.08, -0.35], ['L', 0.58, -0.35], A(0.33, -0.34, 0.25, 0.34, 0, -2 * PI + 0.85)]] },
    '-': { w: 0.46, s: [[['M', 0.07, -0.36], ['L', 0.39, -0.36]]] },
    'a': { w: 0.66, s: [[A(0.30, -0.34, 0.25, 0.34, 0, 2 * PI)], [['M', 0.56, -0.68], ['L', 0.56, 0.0]]] },
    'r': { w: 0.44, s: [[['M', 0.08, -0.68], ['L', 0.08, 0.0]], [['M', 0.08, -0.40], A(0.30, -0.40, 0.22, 0.28, PI, 1.6 * PI), ['L', 0.40, -0.62]]] },
    't': { w: 0.42, s: [[['M', 0.17, -0.92], ['L', 0.17, -0.14], A(0.31, -0.14, 0.14, 0.14, PI, PI / 2)], [['M', 0.03, -0.66], ['L', 0.36, -0.66]]] },
    'n': { w: 0.62, s: [[['M', 0.08, -0.68], ['L', 0.08, 0.0]], [['M', 0.08, -0.40], A(0.29, -0.40, 0.21, 0.28, PI, 2 * PI), ['L', 0.50, 0.0]]] },
    '·': { w: 0.36, s: [[A(0.18, -0.36, 0.055, 0.055, PI, 3 * PI)]] },
    'V': { w: 0.74, s: [[['M', 0.03, -1.0], ['C', 0.37, 0.0], ['L', 0.71, -1.0]]] },
    'i': { w: 0.24, s: [[['M', 0.12, -0.68], ['L', 0.12, 0.0]], [A(0.12, -0.92, 0.05, 0.05, PI, 3 * PI)]] },
    'b': { w: 0.66, s: [[['M', 0.10, -1.0], ['L', 0.10, 0.0]], [A(0.36, -0.34, 0.25, 0.34, PI, 3 * PI)]] },
    'A': { w: 0.76, s: [[['M', 0.03, 0.0], ['C', 0.38, -1.0], ['L', 0.73, 0.0]], [['M', 0.16, -0.36], ['L', 0.60, -0.36]]] },
    'm': { w: 0.82, s: [[['M', 0.08, -0.68], ['L', 0.08, 0.0]], [['M', 0.08, -0.40], A(0.235, -0.40, 0.155, 0.27, PI, 2 * PI), ['L', 0.39, 0.0]], [['M', 0.39, -0.40], A(0.545, -0.40, 0.155, 0.27, PI, 2 * PI), ['L', 0.70, 0.0]]] },
    'y': { w: 0.62, s: [[['M', 0.04, -0.68], ['L', 0.31, -0.03]], [['M', 0.58, -0.68], ['L', 0.31, -0.03], ['L', 0.17, 0.30]]] },
    ' ': { w: 0.34, s: [] },
  };

  // one stroke -> points in world units (x0,y0 = glyph origin on the baseline, H = cap height in world units)
  function strokePts(cmds, x0, y0, H, step) {
    const out = [];
    const push = (x, y) => {
      const X = x0 + x * H, Y = y0 + y * H, l = out[out.length - 1];
      if (!l) { out.push([X, Y]); return; }
      const d = Math.hypot(X - l[0], Y - l[1]);
      if (d < 1e-6) return;
      const m = Math.max(1, Math.ceil(d / step));
      for (let k = 1; k <= m; k++) out.push([l[0] + (X - l[0]) * k / m, l[1] + (Y - l[1]) * k / m]);
    };
    for (const c of cmds) {
      if (c[0] === 'M' || c[0] === 'L' || c[0] === 'C') push(c[1], c[2]);
      else if (c[0] === 'A') {
        const [, cx, cy, rx, ry, a0, a1] = c;
        const len = Math.abs(a1 - a0) * Math.max(rx, ry) * H;
        const m = Math.max(8, Math.ceil(len / step));
        for (let k = 0; k <= m; k++) { const a = a0 + (a1 - a0) * k / m; push(cx + rx * Math.cos(a), cy + ry * Math.sin(a)); }
      }
    }
    return out;
  }
  // a line of stroke glyphs -> { strokes: [{pts, ch, gi}], w }  (gi = glyph index in the string)
  function strokeLine(set, str, x0, y0, H, o = {}) {
    const step = o.step || 2.0, track = o.track || 1;
    const strokes = [];
    let x = 0, gi = 0;
    for (const ch of Array.from(str)) {
      const g = set[ch];
      if (!g) throw new Error('no stroke glyph for «' + ch + '»');
      for (const s of g.s) strokes.push({ pts: strokePts(s, x0 + x * H, y0, H, step), ch, gi });
      x += g.w * track; gi++;
    }
    return { strokes, w: x * H };
  }
  function lineWidth(set, str, H, track = 1) { let x = 0; for (const ch of Array.from(str)) x += set[ch].w * track; return x * H; }

  G.NGLYPH = { SCRIPT, MONO, SANS, crc, scriptWord, strokeLine, lineWidth };
})(window);
