// brushfont.js — Cyrillic capitals as brush-stroke skeletons for the carved cartouche lettering of the ukiyo-e test.
// No font with Cyrillic on this machine looks like brush calligraphy cut into a key block (pitfalls No 150), so the
// letters of «МУЛЬТИК КОДОМ» and «УКИЁ-Э» are drawn here: kaisho-like strokes with a pressed entry, a stop (tome) or a
// sweep (harai), verticals heavier than horizontals, and a small chisel wobble on the edges (the line was cut, not drawn).
// Glyph box: cap height 100 (y 0 = top of the capital, 100 = baseline), advance w. Stroke = [points, start, end, weight].
//   start: 'press' — the brush lands (a blob +30 %); 'thin' — a joined start (55 % -> 100 %)
//   end:   'tome' — stop with a small bulge, round; 'harai' — sweep to a point; 'round' — plain round end
// API: BF.glyph(ch) | BF.strokes(ch, ox, oy, size, id) -> [polygon, ...] in world units | BF.column(str, cx, top, size, gap,
//      id) -> [{ch, polys, box}] stacked vertically (letters upright, as on a Japanese sign) | BF.row(...) horizontally.
(function (G) {
  'use strict';
  const K = G.K, P = G.PEN;
  const GL = {
    'М': { w: 104, s: [[[[13, 8], [12, 55], [9, 100]], 'press', 'tome', 1], [[[15, 8], [33, 46], [51, 80]], 'thin', 'round', 0.78],
      [[[51, 80], [70, 44], [88, 7]], 'thin', 'round', 0.7], [[[89, 7], [91, 55], [93, 100]], 'press', 'tome', 1]] },
    'У': { w: 96, s: [[[[10, 7], [30, 40], [50, 66]], 'press', 'round', 0.86], [[[90, 5], [70, 45], [48, 80], [22, 101]], 'press', 'harai', 1]] },
    'Л': { w: 96, s: [[[[34, 9], [60, 7], [85, 8]], 'press', 'tome', 1], [[[36, 10], [34, 50], [24, 82], [6, 100]], 'thin', 'harai', 1],
      [[[85, 8], [86, 55], [88, 100]], 'press', 'tome', 1]] },
    'Ь': { w: 84, s: [[[[16, 7], [15, 53], [16, 100]], 'press', 'tome', 1], [[[18, 48], [52, 44], [76, 55], [80, 76], [66, 96], [18, 99]], 'thin', 'round', 0.92]] },
    'Т': { w: 100, s: [[[[5, 12], [48, 8], [95, 11]], 'press', 'tome', 1], [[[50, 11], [50, 56], [50, 101]], 'press', 'tome', 1]] },
    'И': { w: 100, s: [[[[13, 7], [12, 54], [12, 100]], 'press', 'tome', 1], [[[16, 93], [50, 52], [85, 10]], 'thin', 'round', 0.78],
      [[[88, 6], [88, 54], [88, 100]], 'press', 'tome', 1]] },
    'К': { w: 94, s: [[[[14, 7], [14, 54], [14, 100]], 'press', 'tome', 1], [[[80, 7], [50, 30], [19, 54]], 'press', 'round', 0.86],
      [[[34, 46], [62, 72], [92, 101]], 'thin', 'harai', 1]] },
    'О': { w: 96, s: [[[[44, 6], [20, 16], [8, 52], [24, 91], [52, 99], [80, 90], [94, 50], [80, 13], [54, 5], [38, 8]], 'thin', 'round', 1]] },
    'Д': { w: 102, s: [[[[26, 9], [52, 7], [77, 9]], 'press', 'tome', 1], [[[28, 9], [27, 48], [18, 82]], 'thin', 'round', 0.95],
      [[[77, 9], [78, 48], [79, 82]], 'press', 'tome', 1], [[[4, 84], [52, 82], [98, 84]], 'press', 'tome', 1],
      [[[8, 84], [6, 104]], 'thin', 'round', 0.8], [[[94, 84], [96, 104]], 'thin', 'round', 0.8]] },
    'Ё': { w: 90, top: -22, s: [[[[16, 8], [16, 54], [16, 100]], 'press', 'tome', 1], [[[18, 9], [52, 6], [84, 9]], 'thin', 'tome', 1],
      [[[18, 53], [46, 51], [74, 53]], 'thin', 'tome', 1], [[[18, 99], [54, 97], [88, 100]], 'thin', 'tome', 1],
      [[[33, -19], [37, -8]], 'press', 'round', 1.15], [[[63, -19], [67, -8]], 'press', 'round', 1.15]] },
    'Э': { w: 92, s: [[[[12, 18], [44, 4], [80, 16], [93, 50], [81, 85], [46, 98], [10, 86]], 'press', 'tome', 1], [[[36, 52], [63, 51], [92, 52]], 'thin', 'tome', 1]] },
    '-': { w: 64, s: [[[[10, 52], [32, 50], [54, 52]], 'press', 'tome', 1]] },
  };
  const BASE = 17.5;      // width of a vertical stroke at cap 100 (heavy kaisho); horizontals come out ~62 % of it

  // one stroke -> polygon in glyph units
  function strokePoly(ctrl, start, end, wf, seed) {
    const C = ctrl.length > 2 ? P.spline(ctrl, 12) : ctrl;
    const S = MK.resample(C, 2.2), L = S.length;
    if (L < 2) return null;
    const r = K.rngOf('bf', seed), ph1 = r() * 6.28, ph2 = r() * 6.28, ph3 = r() * 6.28;
    const left = [], right = [], ang = [];
    let s = 0, total = 0;
    for (let i = 1; i < L; i++) total += Math.hypot(S[i][0] - S[i - 1][0], S[i][1] - S[i - 1][1]);
    for (let i = 0; i < L; i++) {
      const a = S[Math.max(0, i - 1)], b = S[Math.min(L - 1, i + 1)];
      let tx = b[0] - a[0], ty = b[1] - a[1]; const tl = Math.hypot(tx, ty) || 1; tx /= tl; ty /= tl;
      if (i) s += Math.hypot(S[i][0] - S[i - 1][0], S[i][1] - S[i - 1][1]);
      const u = total ? s / total : 0;
      const dirW = 1 - 0.33 * Math.pow(Math.abs(tx), 1.6);                       // horizontal -> thinner
      let prof = 1;
      if (start === 'press') prof *= 0.92 + 0.08 * K.smooth(Math.min(1, u / 0.04)) + 0.11 * Math.exp(-Math.pow((u - 0.06) / 0.07, 2));
      else prof *= 0.7 + 0.3 * K.smooth(Math.min(1, u / 0.16));
      if (end === 'tome') prof *= 1 + 0.06 * Math.exp(-Math.pow((u - 0.92) / 0.06, 2));
      if (end === 'harai') prof *= u < 0.5 ? 1 : 0.07 + 0.93 * (1 - K.smooth((u - 0.5) / 0.5));
      const hw = BASE * wf * dirW * prof / 2;
      const nx = -ty, ny = tx, wl = hw * (1 + 0.05 * Math.sin(s * 0.33 + ph1) + 0.03 * Math.sin(s * 0.9 + ph3)), wr = hw * (1 + 0.05 * Math.sin(s * 0.29 + ph2) + 0.03 * Math.sin(s * 0.8 + ph1));
      left.push([S[i][0] + nx * wl, S[i][1] + ny * wl]); right.push([S[i][0] - nx * wr, S[i][1] - ny * wr]);
      ang.push([tx, ty, hw]);
    }
    // round caps: half-discs at the ends (a harai end stays pointed)
    const cap = (i, dir) => {
      const [tx, ty, hw] = ang[i], c = S[i], out = [];
      const a0 = Math.atan2(ty * dir, tx * dir);
      // sweep from the left side (+n) around the end to the right side (-n): the polygon walks left -> cap -> right
      for (let k = 1; k < 8; k++) { const a = a0 + Math.PI / 2 - k / 8 * Math.PI; out.push([c[0] + Math.cos(a) * hw, c[1] + Math.sin(a) * hw]); }
      return out;
    };
    const endCap = end === 'harai' ? [] : cap(L - 1, 1), startCap = cap(0, -1);
    return left.concat(endCap, right.reverse(), startCap);
  }

  function strokes(ch, ox, oy, size, id) {
    const g = GL[ch]; if (!g) throw new Error('brushfont: no glyph ' + ch);
    const s = size / 100, out = [];
    g.s.forEach(([pts, a, b, wf], i) => {
      const poly = strokePoly(pts, a, b, wf, id + '|' + ch + '|' + i);
      if (poly) out.push(poly.map(([x, y]) => [ox + x * s, oy + y * s]));
    });
    return out;
  }
  // letters stacked top -> bottom, centred on cx; returns per letter its polygons and box (for reveal order)
  function column(str, cx, top, size, gap, id) {
    const s = size / 100, out = []; let y = top;
    Array.from(str).forEach((ch, i) => {
      const g = GL[ch], up = (g.top || 0) * s, h = ch === '-' ? size * 0.42 : size;
      if (up) y -= up;                                        // room for the dots of Ё
      const oy = ch === '-' ? y - size * 0.3 : y;
      const polys = strokes(ch, cx - g.w * s / 2, oy, size, id + i);
      out.push({ ch, polys, box: [cx - g.w * s / 2, oy + up, cx + g.w * s / 2, oy + size * 1.04] });
      y += h + gap;
    });
    return out;
  }
  function row(str, x0, base, size, track, id) {
    const s = size / 100, out = []; let x = x0;
    Array.from(str).forEach((ch, i) => {
      if (ch === ' ') { x += size * 0.4; return; }
      const g = GL[ch];
      out.push({ ch, polys: strokes(ch, x, base - size, size, id + i), box: [x, base - size, x + g.w * s, base] });
      x += g.w * s + track * size;
    });
    return out;
  }
  const colHeight = (str, size, gap) => Array.from(str).reduce((h, ch) => h + (ch === '-' ? size * 0.42 : size) - (GL[ch].top || 0) * size / 100 + gap, -gap);
  G.BF = { GL, glyph: ch => GL[ch], strokes, column, row, colHeight };
})(window);
