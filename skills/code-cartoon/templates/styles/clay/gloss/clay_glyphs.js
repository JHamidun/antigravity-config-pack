// clay_glyphs.js — letters as SKELETONS (centre lines) for rolled plasticine snakes: a snake is laid along the line and
// rolls out from its start, so the stroke order and direction below are also the order in which the clay is laid.
// Cyrillic title glyphs follow the stroke skeletons of the ink kit (templates/styles/ink/pencil/inkfont.js), re-drawn as
// continuous snakes where a hand would bend one roll (М, и, к, л, д, м, П); П а с н and the Latin monoline set (code and
// subtitle) are new. Units: baseline y = 0, x-height -72, cap -100, ascender -106, descender +26..30 (y DOWN), w = advance.
// Stroke kinds: {c: pts} smooth curve (centripetal Catmull-Rom), {l: pts} polyline with rounded corners (fillet radius
// o.round), {ring: [cx, cy, rx, ry]} closed ellipse written like an «о» (from the upper left, counter-clockwise on screen,
// 18° overlap), {arc: [cx, cy, rx, ry, a0, a1]} open elliptical arc (degrees, y down), {dot: [x, y]} a ball.
(function (G) {
  'use strict';
  const GL = {
    // ---- Cyrillic (titles) ----
    'М': { w: 104, s: [{ l: [[6, 0], [8, -50], [10, -97], [31, -56], [52, -18], [73, -56], [94, -97], [96, -48], [98, 0]] }] },
    'у': { w: 74, s: [{ l: [[4, -72], [20, -38], [37, -6]] }, { c: [[70, -72], [52, -30], [34, 8], [18, 24], [2, 25]] }] },
    'л': { w: 74, s: [{ l: [[0, -3], [11, -9], [18, -38], [21, -71], [44, -73], [65, -72], [65, -36], [67, 0]] }] },
    'ь': { w: 62, s: [{ l: [[10, -73], [9, -36], [10, 0]] }, { c: [[11, -44], [38, -46], [56, -30], [50, -6], [30, 0], [12, 0]] }] },
    'т': { w: 70, s: [{ l: [[2, -71], [36, -73], [68, -72]] }, { l: [[35, -70], [35, -36], [36, 0]] }] },
    'и': { w: 74, s: [{ l: [[9, -72], [8, -36], [9, 0], [37, -36], [65, -72], [65, -36], [66, 0]] }] },
    'к': { w: 68, s: [{ l: [[9, -73], [8, -36], [9, 0]] }, { l: [[62, -72], [32, -43], [14, -38], [32, -31], [66, 0]] }] },
    'о': { w: 74, s: [{ ring: [37, -36, 30, 36] }] },
    'д': { w: 82, s: [{ l: [[12, -4], [21, -38], [24, -72], [44, -73], [64, -72], [65, -36], [66, 0]] }, { l: [[2, 24], [4, 0], [40, -1], [78, 0], [80, 24]] }] },
    'м': { w: 88, s: [{ l: [[5, 0], [7, -36], [8, -72], [26, -40], [44, -10], [62, -40], [79, -72], [81, -36], [83, 0]] }] },
    'П': { w: 92, s: [{ l: [[9, 0], [9, -50], [10, -99], [46, -101], [82, -99], [83, -50], [84, 0]] }] },
    'а': { w: 74, s: [{ ring: [32, -36, 27, 35] }, { l: [[62, -72], [61, -30], [64, 0]] }] },
    'с': { w: 66, s: [{ arc: [36, -36, 30, 36, -38, -322] }] },
    'н': { w: 74, s: [{ l: [[9, -72], [8, -36], [9, 0]] }, { l: [[65, -72], [64, -36], [66, 0]] }, { l: [[10, -37], [37, -38], [64, -37]] }] },
    ' ': { w: 34, s: [] },
    // ---- Latin monoline (code card, subtitle) ----
    'h': { w: 70, s: [{ l: [[10, -106], [10, 0]] }, { c: [[10, -44], [20, -64], [36, -72], [52, -66], [60, -48], [60, 0]] }] },
    'e': { w: 70, s: [{ c: [[10, -36], [60, -36], [58, -56], [46, -70], [30, -71], [14, -60], [8, -38], [12, -14], [28, -1], [46, 0], [60, -8]] }] },
    'r': { w: 58, s: [{ l: [[10, -72], [10, 0]] }, { c: [[10, -42], [20, -62], [36, -72], [54, -68]] }] },
    'o': { w: 70, s: [{ ring: [35, -36, 27, 35] }] },
    '.': { w: 36, s: [{ dot: [16, -7] }] },
    'w': { w: 88, s: [{ l: [[4, -72], [23, 0], [44, -58], [65, 0], [84, -72]] }] },
    'a': { w: 70, s: [{ ring: [31, -36, 26, 35] }, { l: [[58, -72], [58, -24], [62, 0]] }] },
    'v': { w: 68, s: [{ l: [[4, -72], [34, 0], [64, -72]] }] },
    '(': { w: 42, s: [{ c: [[34, -106], [16, -72], [10, -36], [16, 0], [34, 30]] }] },
    ')': { w: 42, s: [{ c: [[8, -106], [26, -72], [32, -36], [26, 0], [8, 30]] }] },
    'c': { w: 64, s: [{ arc: [35, -36, 27, 35, -42, -318] }] },
    'd': { w: 70, s: [{ ring: [31, -36, 26, 35] }, { l: [[58, -106], [58, -30], [60, 0]] }] },
    '-': { w: 54, s: [{ l: [[10, -36], [44, -36]] }] },
    't': { w: 56, s: [{ c: [[22, -96], [22, -30], [24, -8], [34, 0], [48, -2]] }, { l: [[6, -70], [46, -70]] }] },
    'n': { w: 70, s: [{ l: [[10, -72], [10, 0]] }, { c: [[10, -44], [20, -64], [36, -72], [52, -66], [60, -48], [60, 0]] }] },
    '·': { w: 40, s: [{ dot: [20, -40] }] },
    'V': { w: 84, s: [{ l: [[4, -100], [42, 0], [80, -100]] }] },
    'i': { w: 32, s: [{ l: [[16, -72], [16, 0]] }, { dot: [16, -98] }] },
    'b': { w: 70, s: [{ l: [[10, -106], [10, 0]] }, { ring: [38, -36, 26, 35] }] },
    'A': { w: 84, s: [{ l: [[4, 0], [42, -100], [80, 0]] }, { l: [[19, -34], [65, -34]] }] },
    'y': { w: 68, s: [{ l: [[4, -72], [34, -4]] }, { c: [[64, -72], [40, -14], [24, 22], [8, 30]] }] },
    'm': { w: 100, s: [{ l: [[10, -72], [10, 0]] }, { c: [[10, -44], [18, -64], [30, -72], [44, -66], [50, -48], [50, 0]] }, { c: [[50, -44], [58, -64], [70, -72], [84, -66], [90, -48], [90, 0]] }] },
    'H': { w: 76, s: [{ l: [[10, -100], [10, 0]] }, { l: [[66, -100], [66, 0]] }, { l: [[10, -50], [66, -50]] }] },
    '↵': { w: 80, s: [{ l: [[64, -86], [64, -34], [16, -34]] }, { l: [[34, -54], [14, -34], [34, -14]] }] },
  };

  // ---------- geometry helpers (font units) ----------
  const dist = (a, b) => Math.hypot(b[0] - a[0], b[1] - a[1]);
  function polyLen(P) { let L = 0; for (let i = 1; i < P.length; i++) L += dist(P[i - 1], P[i]); return L; }
  // resample a polyline uniformly by arc length (step in font units), keeps both ends
  function resample(P, step) {
    const L = polyLen(P), n = Math.max(2, Math.ceil(L / step) + 1), out = [];
    let seg = 0, acc = 0;
    for (let k = 0; k < n; k++) {
      const target = L * k / (n - 1);
      while (seg < P.length - 2 && acc + dist(P[seg], P[seg + 1]) < target) { acc += dist(P[seg], P[seg + 1]); seg++; }
      const sl = dist(P[seg], P[seg + 1]) || 1e-9, u = Math.min(1, Math.max(0, (target - acc) / sl));
      out.push([P[seg][0] + (P[seg + 1][0] - P[seg][0]) * u, P[seg][1] + (P[seg + 1][1] - P[seg][1]) * u]);
    }
    return out;
  }
  // centripetal Catmull-Rom through the points, dense
  function catmull(P, per = 16) {
    if (P.length < 3) return P.slice();
    const ext = [[2 * P[0][0] - P[1][0], 2 * P[0][1] - P[1][1]], ...P, [2 * P[P.length - 1][0] - P[P.length - 2][0], 2 * P[P.length - 1][1] - P[P.length - 2][1]]];
    const out = [];
    for (let i = 1; i < ext.length - 2; i++) {
      const p0 = ext[i - 1], p1 = ext[i], p2 = ext[i + 1], p3 = ext[i + 2];
      const t01 = Math.pow(dist(p0, p1), 0.5) || 1e-4, t12 = Math.pow(dist(p1, p2), 0.5) || 1e-4, t23 = Math.pow(dist(p2, p3), 0.5) || 1e-4;
      for (let k = 0; k < per; k++) {
        const t = k / per;
        const m1 = [0, 1].map(j => (p2[j] - p1[j] + t12 * ((p1[j] - p0[j]) / t01 - (p2[j] - p0[j]) / (t01 + t12))));
        const m2 = [0, 1].map(j => (p2[j] - p1[j] + t12 * ((p3[j] - p2[j]) / t23 - (p3[j] - p1[j]) / (t12 + t23))));
        const t2 = t * t, t3 = t2 * t;
        out.push([0, 1].map(j => (2 * t3 - 3 * t2 + 1) * p1[j] + (t3 - 2 * t2 + t) * m1[j] + (-2 * t3 + 3 * t2) * p2[j] + (t3 - t2) * m2[j]));
      }
    }
    out.push(P[P.length - 1].slice());
    return out;
  }
  // polyline with rounded corners: every inner your-server becomes a quadratic arc of radius ~R (clamped to the segments)
  function fillet(P, R) {
    if (P.length < 3) return P.slice();
    const out = [P[0].slice()];
    for (let i = 1; i < P.length - 1; i++) {
      const A = P[i - 1], B = P[i], C = P[i + 1];
      const la = dist(A, B), lc = dist(B, C);
      const u = [(A[0] - B[0]) / la, (A[1] - B[1]) / la], v = [(C[0] - B[0]) / lc, (C[1] - B[1]) / lc];
      const cos = Math.max(-0.999, Math.min(0.999, u[0] * v[0] + u[1] * v[1])), th = Math.acos(cos);
      let tdist = R / Math.tan(th / 2);
      tdist = Math.min(tdist, 0.45 * la, 0.45 * lc);
      const P1 = [B[0] + u[0] * tdist, B[1] + u[1] * tdist], P2 = [B[0] + v[0] * tdist, B[1] + v[1] * tdist];
      for (let k = 0; k <= 8; k++) {
        const t = k / 8, a = (1 - t) * (1 - t), b = 2 * (1 - t) * t, c = t * t;
        out.push([a * P1[0] + b * B[0] + c * P2[0], a * P1[1] + b * B[1] + c * P2[1]]);
      }
    }
    out.push(P[P.length - 1].slice());
    return out;
  }
  function ellipseArc(cx, cy, rx, ry, a0, a1, n) {
    const out = [];
    for (let k = 0; k <= n; k++) { const a = (a0 + (a1 - a0) * k / n) * Math.PI / 180; out.push([cx + rx * Math.cos(a), cy + ry * Math.sin(a)]); }
    return out;
  }

  // one stroke -> {pts (font units, uniformly resampled) | dot}
  function strokePts(s, o) {
    const step = o.step || 2.5, R = o.round == null ? 9 : o.round;
    if (s.dot) return { dot: s.dot.slice() };
    let P;
    if (s.c) P = catmull(s.c, 20);
    else if (s.l) P = fillet(s.l, R);
    else if (s.ring) { const [cx, cy, rx, ry] = s.ring; P = ellipseArc(cx, cy, rx, ry, -118, -118 - 378, 96); }   // -118° = upper left, decreasing = counter-clockwise on screen (y down)
    else if (s.arc) { const [cx, cy, rx, ry, a0, a1] = s.arc; P = ellipseArc(cx, cy, rx, ry, a0, a1, 72); }
    return { pts: resample(P, step), closed: !!s.ring };
  }

  // layout(str, o): o.track (units between letters), o.mono (fixed advance: glyph centred in the cell), o.align
  // -> { glyphs: [{ch, x0, w, strokes: [{pts|dot, closed, len}]}], width } in font units (y down, baseline 0)
  function layout(str, o = {}) {
    const track = o.track == null ? 10 : o.track, chars = Array.from(str), glyphs = [];
    let x = 0;
    chars.forEach((ch, ci) => {
      const g = GL[ch];
      if (!g) throw new Error('clay_glyphs: no glyph «' + ch + '»');
      const adv = o.mono || g.w, dx = o.mono ? (o.mono - g.w) / 2 : 0;
      const strokes = g.s.map(s => {
        const sp = strokePts(s, o);
        if (sp.pts) { sp.pts = sp.pts.map(([px, py]) => [x + dx + px, py]); sp.len = polyLen(sp.pts); }
        if (sp.dot) { sp.dot = [x + dx + sp.dot[0], sp.dot[1]]; sp.len = 0; }
        return sp;
      });
      glyphs.push({ ch, x0: x, w: adv, strokes });
      x += adv + (ci < chars.length - 1 ? (o.mono ? 0 : track) : 0);
    });
    const width = x, sh = o.align === 'center' ? -width / 2 : o.align === 'right' ? -width : 0;
    if (sh) glyphs.forEach(g => { g.x0 += sh; g.strokes.forEach(s => { if (s.pts) s.pts = s.pts.map(([px, py]) => [px + sh, py]); if (s.dot) s.dot = [s.dot[0] + sh, s.dot[1]]; }); });
    return { glyphs, width };
  }

  G.CLAYFONT = { GL, layout, resample, polyLen, catmull, fillet };
})(window);
