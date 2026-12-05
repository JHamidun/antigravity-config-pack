// inkfont.js — brush lettering: Cyrillic letters as stroke skeletons (stroke order + direction), written by pen.brush.
// A glyph font gives letters that ARE brush strokes (head at the start, dry tail at the end) — a filled outline font
// can only be revealed by a mask. Units: baseline y = 0, x-height -72, cap height -100, descender +26; w = advance.
// INKFONT.plan(str, size, o) -> strokes in local px + [a, b] time share of each; INKFONT.write(pen, plan, x, y, prog, o).
(function (G) {
  'use strict';
  const K = G.K, P = G.PEN;
  const GL = {
    'М': { w: 104, s: [[[10, -98], [8, -50], [5, 0]], [[14, -99], [34, -55], [52, -14], [70, -56], [90, -99]], [[92, -98], [95, -48], [99, 0]]] },
    'у': { w: 74, s: [[[4, -72], [18, -40], [36, -8]], [[70, -72], [52, -30], [34, 8], [18, 26], [2, 26]]] },
    'л': { w: 74, s: [[[20, -70], [44, -73], [64, -72], [65, -36], [67, 0]], [[21, -70], [18, -36], [11, -8], [0, -2]]] },
    'ь': { w: 62, s: [[[10, -73], [9, -36], [10, 0]], [[11, -44], [38, -46], [56, -30], [50, -6], [30, 0], [11, 0]]] },
    'т': { w: 70, s: [[[2, -71], [36, -73], [68, -72]], [[35, -72], [35, -36], [36, 0]]] },
    'и': { w: 74, s: [[[9, -72], [8, -36], [9, 0]], [[10, -2], [36, -36], [64, -72]], [[65, -72], [64, -36], [66, 0]]] },
    'к': { w: 68, s: [[[9, -73], [8, -36], [9, 0]], [[62, -72], [40, -50], [12, -36]], [[24, -40], [44, -20], [66, 0]]] },
    'о': { w: 74, ring: [37, -36, 31, 37] },
    'д': { w: 82, s: [[[24, -72], [44, -73], [64, -72], [65, -36], [66, 2]], [[24, -72], [21, -38], [12, -4]], [[2, 24], [4, 1], [40, -1], [78, 0], [80, 24]]] },
    'м': { w: 88, s: [[[8, -72], [7, -36], [5, 0]], [[11, -72], [28, -40], [44, -10], [60, -40], [77, -72]], [[79, -72], [81, -36], [83, 0]]] },
    'Т': { w: 92, s: [[[0, -98], [46, -101], [92, -99]], [[46, -100], [46, -50], [47, 0]]] },
    'ш': { w: 96, s: [[[9, -72], [8, -36], [9, 0]], [[48, -72], [47, -36], [48, 0]], [[87, -72], [86, -36], [87, 0]], [[6, 0], [48, 1], [90, 0]]] },
    ' ': { w: 34, s: [] },
  };

  // plan: o.track (units between letters), o.slant (italic), o.overlap (0 = one stroke after another, 0.6 = the next
  // starts when 40 % of the previous is left), o.align ('left' | 'center' | 'right'). Strokes in px relative to (x, y).
  function plan(str, size, o = {}) {
    const sc = size / 100, track = o.track == null ? 14 : o.track, slant = o.slant == null ? 0.1 : o.slant;
    const chars = Array.from(str);
    let adv = 0;
    const strokes = [];
    chars.forEach((ch, ci) => {
      const g = GL[ch];
      if (!g) throw new Error('inkfont: no glyph «' + ch + '»');
      const tf = ([px, py]) => [(adv + px - py * slant) * sc, py * sc];
      if (g.ring) {
        const [cx, cy, rx, ry] = g.ring, a0 = -1.15;
        const pts = P.ellipse(cx, cy, rx, ry, 0, a0, a0 - Math.PI * 2 - 0.45, 48).map(tf);
        strokes.push({ pts, ci, si: 0 });
      } else g.s.forEach((s, si) => strokes.push({ pts: P.spline(s, 8).map(tf), ci, si }));
      adv += g.w + (ci < chars.length - 1 ? track : 0);
    });
    const width = adv * sc;
    const dx = o.align === 'center' ? -width / 2 : o.align === 'right' ? -width : 0;
    strokes.forEach(s => { s.pts = s.pts.map(([x, y]) => [x + dx, y]); s.len = P.polyLen(s.pts); });
    // time shares: a stroke lasts in proportion to 0.55 + its length / size; neighbours overlap by o.overlap
    const ov = o.overlap == null ? 0.45 : o.overlap;
    let t = 0;
    const dur = strokes.map(s => 0.55 + s.len / size);
    strokes.forEach((s, i) => { s.a = t; s.b = t + dur[i]; t += dur[i] * (1 - ov); });
    const end = strokes.length ? strokes[strokes.length - 1].b : 1;
    strokes.forEach(s => { s.a /= end; s.b /= end; });
    return { strokes, width, size, sc };
  }

  // write a planned word at (x, y): prog 0..1 over the whole word; o: w (brush px), id, erode, color, alpha, boil
  // per-stroke dryness is seeded (some strokes wet, some run dry) — real brush lettering is never uniform
  function write(pen, pl, x, y, prog, o = {}) {
    const id = o.id || 'word';
    const ctx = pen.ctx; ctx.save(); ctx.translate(x, y);
    pl.strokes.forEach((s, i) => {
      const p = K.inv(s.a, s.b, prog);
      const r = K.rngOf(id, 'st', i);
      const dry = 0.42 + r() * 0.3, dryAmt = 0.55 + r() * 0.4;
      const q0 = s.pts[0], q1 = s.pts[s.pts.length - 1], hz = Math.abs(q1[0] - q0[0]) / (Math.abs(q1[0] - q0[0]) + Math.abs(q1[1] - q0[1]) + 1e-6);
      const wv = (0.9 + r() * 0.2) * (1.12 - 0.42 * hz);          // calligraphic contrast: downstrokes heavy, bars light
      if (p > 0) pen.brush(s.pts, { w: (o.w || 30) * wv, id: id + i, p, dry, dryAmt, erode: o.erode ? o.erode(i, s) : 0, color: o.color, alpha: o.alpha, boil: o.boil, head: 0.28 });
    });
    ctx.restore();
  }

  G.INKFONT = { GL, plan, write };
})(window);
