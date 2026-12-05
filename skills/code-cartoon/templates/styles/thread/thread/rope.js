// rope.js — the red thread renderer and the needle that pulls it.
// The thread is a filled ribbon (not ctx.stroke): left/right edges from the centre line, drawn in chunks so that every
// chunk can carry its own strength (the past path fades to a lighter red) and the turn's pulse (brighter, wider).
// Fibre look, three layers: deep-red ribbon -> slanted twist marks (a twisted cord) -> a dashed highlight on the lit side.
// Everything is a pure function of the points and pen.d (boil seed): no state between frames.
(function (G) {
  'use strict';
  const K = G.K;
  const PAPER = [244, 238, 226];
  const BASE = [204, 58, 40], TWIST = [142, 37, 22], HOT = [255, 112, 72];
  const mix = (a, b, k) => [0, 1, 2].map(j => Math.round(a[j] + (b[j] - a[j]) * k));
  const css = (c, a = 1) => `rgba(${c[0]},${c[1]},${c[2]},${a})`;
  const LIGHT = [-0.6, -0.8];                       // light from the top left (same as the pencil style)

  // resample a polyline to a uniform step; returns { P, S } (points, arc length of each point)
  function resample(pts, step) {
    const P = [pts[0].slice()], S = [0];
    let carry = 0, acc = 0;
    for (let i = 1; i < pts.length; i++) {
      const [x0, y0] = pts[i - 1], [x1, y1] = pts[i];
      const dx = x1 - x0, dy = y1 - y0, seg = Math.hypot(dx, dy);
      if (seg < 1e-9) continue;
      let u = step - carry;
      while (u <= seg) { P.push([x0 + dx * u / seg, y0 + dy * u / seg]); acc += step; S.push(acc); u += step; }
      carry = seg - (u - step);
    }
    const last = pts[pts.length - 1], pl = P[P.length - 1], rest = Math.hypot(last[0] - pl[0], last[1] - pl[1]);
    if (rest > step * 0.25) { P.push(last.slice()); S.push(acc + rest); }
    return { P, S };
  }
  function normals(P) {
    const N = [];
    for (let i = 0; i < P.length; i++) {
      const a = P[Math.max(0, i - 1)], b = P[Math.min(P.length - 1, i + 1)];
      let tx = b[0] - a[0], ty = b[1] - a[1]; const l = Math.hypot(tx, ty) || 1; tx /= l; ty /= l;
      N.push([-ty, tx, tx, ty]);
    }
    return N;
  }

  // D: { P: points, S: rest arc length per point, str: strength 0..1 per point, hot: pulse 0..1 per point }
  // o: { w: width in world units, zoom: camera zoom (detail layers only when big enough on screen), id, boil }
  function draw(pen, D, o) {
    const ctx = pen.ctx, P = D.P, n = P.length;
    if (n < 2) return;
    const w = o.w, boil = (o.boil == null ? 0.6 : o.boil) * pen.boilAmp;
    const r = K.rngOf(o.id || 'thread', pen.d);
    const q1 = r() * 6.283, q2 = r() * 6.283, f1 = 0.010 + r() * 0.010, f2 = 0.033 + r() * 0.025;
    const amp = 1.25 * boil;                             // boil: centre line shifts along the normal (world units)
    const Nn = normals(P);
    const C = new Array(n), Lf = new Array(n), Rt = new Array(n);
    for (let i = 0; i < n; i++) {
      const s = D.S[i], nx = Nn[i][0], ny = Nn[i][1];
      const off = amp * (Math.sin(s * f1 + q1) * 0.65 + Math.sin(s * f2 + q2) * 0.35);
      const hot = D.hot ? D.hot[i] : 0;
      const hw = w * 0.5 * (1 + 0.9 * hot) * (0.93 + 0.07 * Math.sin(s * 0.21 + q2));
      const x = P[i][0] + nx * off, y = P[i][1] + ny * off;
      C[i] = [x, y]; Lf[i] = [x + nx * hw, y + ny * hw]; Rt[i] = [x - nx * hw, y - ny * hw];
    }
    const alpha = (o.alpha == null ? 1 : o.alpha) * pen.alphaMul;
    const CH = 14;
    // 1) the ribbon, chunk by chunk (opaque colours mixed with paper: no darker seams where chunks overlap)
    for (let a = 0; a < n - 1; a += CH) {
      const b = Math.min(n - 1, a + CH + 1), m = Math.min(n - 1, (a + b) >> 1);
      const st = D.str ? D.str[m] : 1, hot = D.hot ? D.hot[m] : 0;
      const col = mix(mix(PAPER, BASE, Math.max(st, hot)), HOT, hot * 0.9);
      ctx.globalAlpha = alpha; ctx.fillStyle = css(col);
      ctx.beginPath(); ctx.moveTo(Lf[a][0], Lf[a][1]);
      for (let i = a + 1; i <= b; i++) ctx.lineTo(Lf[i][0], Lf[i][1]);
      for (let i = b; i >= a; i--) ctx.lineTo(Rt[i][0], Rt[i][1]);
      ctx.closePath(); ctx.fill();
    }
    const scr = w * (o.zoom || 1);                       // ribbon width on screen, px
    if (scr >= 3.2) {
      // 2) twist marks: slanted short strokes across the ribbon every `pitch` (a twisted cord), from left edge to the
      //    right edge a little further along
      const pitch = w * 1.55, step = D.S[1] - D.S[0] || 3;
      const lag = Math.max(1, Math.round(pitch * 0.55 / step));
      ctx.lineCap = 'round'; ctx.lineWidth = Math.max(0.6 / (o.zoom || 1), w * 0.16);
      for (let a = 0; a < n - 1; a += CH) {
        const b = Math.min(n - 1, a + CH), m = Math.min(n - 1, (a + b) >> 1);
        const st = D.str ? D.str[m] : 1, hot = D.hot ? D.hot[m] : 0;
        ctx.strokeStyle = css(mix(mix(PAPER, TWIST, st), HOT, hot * 0.5), 0.55 * alpha * Math.min(1, (scr - 3.2) / 2));
        ctx.beginPath();
        for (let i = a; i < b; i++) {
          const k0 = Math.floor(D.S[i] / pitch), k1 = Math.floor(D.S[i + 1] / pitch);
          if (k1 === k0) continue;
          const j = Math.min(n - 1, i + lag);
          ctx.moveTo(Lf[i][0] * 0.88 + C[i][0] * 0.12, Lf[i][1] * 0.88 + C[i][1] * 0.12);
          ctx.lineTo(Rt[j][0] * 0.88 + C[j][0] * 0.12, Rt[j][1] * 0.88 + C[j][1] * 0.12);
        }
        ctx.stroke();
      }
      // 3) highlight: a dashed light line on the lit side of the cord, between the twist marks
      ctx.lineWidth = Math.max(0.5 / (o.zoom || 1), w * 0.15);
      for (let a = 0; a < n - 1; a += CH) {
        const b = Math.min(n - 1, a + CH), m = Math.min(n - 1, (a + b) >> 1);
        const st = D.str ? D.str[m] : 1;
        ctx.strokeStyle = css([255, 222, 206], 0.5 * st * alpha);
        ctx.beginPath();
        let on = false;
        for (let i = a; i <= b; i++) {
          const ph = (D.S[i] / pitch) % 1, vis = ph > 0.18 && ph < 0.62;
          const lit = Nn[i][0] * LIGHT[0] + Nn[i][1] * LIGHT[1];
          const hx = C[i][0] + Nn[i][0] * w * 0.27 * lit, hy = C[i][1] + Nn[i][1] * w * 0.27 * lit;
          if (vis) { if (!on) ctx.moveTo(hx, hy); else ctx.lineTo(hx, hy); on = true; } else on = false;
        }
        ctx.stroke();
      }
    }
    ctx.globalAlpha = 1;
  }

  // the needle: graphite outline, pale metal, the eye at the thread end; tip = thread end, dir = unit vector forward
  function needle(pen, tip, dir, o = {}) {
    const ctx = pen.ctx, s = o.s || 1, id = o.id || 'needle';
    const [ux, uy] = dir, vx = -uy, vy = ux;
    const T = (x, y) => [tip[0] + (ux * x + vx * y) * s, tip[1] + (uy * x + vy * y) * s];
    const body = [[-11, 0], [-9, -3.0], [8, -3.5], [40, -2.7], [64, -1.3], [86, 0], [64, 1.3], [40, 2.7], [8, 3.5], [-9, 3.0], [-11, 0]].map(([x, y]) => T(x, y));
    const eye = PEN.ellipse(0, 0, 6.5, 1.25, 0, 0, Math.PI * 2, 24).map(([x, y]) => T(x + 1, y));
    const bp = PEN.toPath(body), ep = PEN.toPath(eye);
    const hole = new Path2D(); hole.addPath(bp); hole.addPath(ep);
    ctx.save();
    ctx.globalAlpha = 1; ctx.fillStyle = pen.paperPat; ctx.fill(hole, 'evenodd');                 // metal body over the paper
    ctx.globalAlpha = 0.9; ctx.fillStyle = 'rgba(205,210,214,1)'; ctx.fill(hole, 'evenodd');
    ctx.globalAlpha = 1; ctx.restore();
    pen.hatch(bp, PEN.bbox(body), { color: pen.pal.line, alpha: 0.28, gap: 2.2 * s, w: 0.9, len: 18, id: id + 'h', angle: Math.atan2(uy, ux) + 0.35 });
    pen.line(body, { w: 1.25 * s, color: '#2E2B29', alpha: 0.95, id: id + 'o', gaps: 0, passes: 1, boil: 0.5, taper: false });
    pen.line(eye, { w: 0.9 * s, color: '#2E2B29', alpha: 0.9, id: id + 'e', gaps: 0, passes: 1, boil: 0.4, taper: false });
    pen.line([T(12, -1.6), T(52, -1.2)], { w: 1.1 * s, color: '#FFFFFF', alpha: 0.85, id: id + 'hl', gaps: 0, passes: 1, boil: 0.3 });
  }

  G.THREAD = { draw, needle, resample, normals, mix, css, PAPER, BASE };
})(window);
