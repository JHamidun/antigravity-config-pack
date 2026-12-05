// plot.js — the pen plotter of the blueprint style. A Program is the plotter's job: strokes in the order one pen draws
// them, pen-up travels in between (servo: accelerate, cruise, brake). Everything is a pure function of time:
//   prog.draw(ctx, tt, filter)  — every stroke that has started by tt, the current one cut at the pen tip;
//   prog.penAt(tt)              — where the pen is, whether it is down, how high it is lifted (for the pen sprite);
//   prog.activity(d)            — what the plotter does during drawing d (for the cue sheet: scratch, motor, clicks).
// Lines do not boil: a plotter line is mechanical. Line weights follow ГОСТ 2.303 (thick S, thin S/2.5, dash-dot axes).
(function (G) {
  'use strict';
  const K = G.K;

  // ---------- line styles (ГОСТ 2.303 roles on blueprint paper) ----------
  const STY = {
    ink: { w: 4.2, color: '#F3F9FF', alpha: 0.97, halo: 3.4, haloA: 0.16 },              // основная сплошная толстая
    thin: { w: 1.7, color: '#DDF0FF', alpha: 0.92, halo: 2.2, haloA: 0.10 },             // сплошная тонкая: размеры, выноски, штриховка
    cons: { w: 1.25, color: '#8DCBF4', alpha: 0.55, halo: 0, haloA: 0 },                 // построение (тонкая, бледная)
    axis: { w: 1.5, color: '#CFE8FF', alpha: 0.82, halo: 0, haloA: 0, dash: [30, 6, 3, 6] },   // штрихпунктирная тонкая
    hidden: { w: 1.6, color: '#CFE8FF', alpha: 0.8, halo: 0, haloA: 0, dash: [11, 7] },  // штриховая
  };
  const sty = (base, over) => Object.assign({}, STY[base] || base, over || {});

  function lengths(P) { const S = [0]; for (let i = 1; i < P.length; i++) S.push(S[i - 1] + Math.hypot(P[i][0] - P[i - 1][0], P[i][1] - P[i - 1][1])); return S; }
  // the polyline cut at arc length l (exact end point by interpolation)
  function cut(P, S, l) {
    if (l >= S[S.length - 1]) return P;
    const out = [P[0]];
    let i = 1;
    while (i < P.length && S[i] < l) { out.push(P[i]); i++; }
    if (i < P.length) { const k = (l - S[i - 1]) / Math.max(1e-9, S[i] - S[i - 1]); out.push([P[i - 1][0] + (P[i][0] - P[i - 1][0]) * k, P[i - 1][1] + (P[i][1] - P[i - 1][1]) * k]); }
    return out;
  }
  function pointAt(P, S, l) { const c = cut(P, S, Math.max(0, l)); return c[c.length - 1]; }

  // one stroke of a style: soft halo (the print bleeds a little), then the line itself
  function strokeLine(ctx, P, st, a = 1) {
    a *= G.PLOT.mul;                                     // global multiplier (the light pass flares the lines)
    if (P.length < 2 || a <= 0) return;
    ctx.beginPath(); ctx.moveTo(P[0][0], P[0][1]);
    for (let i = 1; i < P.length; i++) ctx.lineTo(P[i][0], P[i][1]);
    ctx.lineCap = st.cap || 'round'; ctx.lineJoin = 'round';
    ctx.setLineDash(st.dash || []);
    if (st.halo) { ctx.globalAlpha = st.haloA * a; ctx.strokeStyle = st.haloColor || st.color; ctx.lineWidth = st.w + st.halo; ctx.stroke(); }
    ctx.globalAlpha = st.alpha * a; ctx.strokeStyle = st.color; ctx.lineWidth = st.w; ctx.stroke();
    ctx.globalAlpha = 1; ctx.setLineDash([]);
  }
  function fillPoly(ctx, P, st, a = 1) {
    a *= G.PLOT.mul;
    ctx.beginPath(); ctx.moveTo(P[0][0], P[0][1]); for (let i = 1; i < P.length; i++) ctx.lineTo(P[i][0], P[i][1]); ctx.closePath();
    ctx.globalAlpha = st.alpha * a; ctx.fillStyle = st.color; ctx.fill(); ctx.globalAlpha = 1;
  }

  // ГОСТ arrowhead: narrow filled triangle, tip at `tip`, pointing along `dir` (unit vector), length ~ 5 S
  function arrowHead(tip, dir, len = 19, half = 3.6) {
    const [dx, dy] = dir, nx = -dy, ny = dx, bx = tip[0] - dx * len, by = tip[1] - dy * len;
    return [[bx + nx * half, by + ny * half], tip, [bx - nx * half, by - ny * half], [bx + dx * len * 0.18, by + dy * len * 0.18], [bx + nx * half, by + ny * half]];
  }

  class Program {
    // o: t (clock start), pos (pen start), speed (px/s drawing), vmax / acc (pen-up travel servo)
    constructor(o = {}) {
      this.items = []; this.t = o.t || 0; this.pos = (o.pos || [0, 0]).slice(); this.start = this.pos.slice();
      this.speed = o.speed || 2600; this.vmax = o.vmax || 6500; this.acc = o.acc || 52000;
    }
    travelTime(d) {                                         // trapezoid velocity profile of a servo
      if (d < 0.5) return 0;
      const dAcc = this.vmax * this.vmax / this.acc;        // distance to reach vmax and to stop again
      return d < dAcc ? 2 * Math.sqrt(d / this.acc) : d / this.vmax + this.vmax / this.acc;
    }
    moveTo(p) {
      const d = Math.hypot(p[0] - this.pos[0], p[1] - this.pos[1]), tr = this.travelTime(d);
      if (tr > 0) this.items.push({ type: 'travel', a: this.pos.slice(), b: p.slice(), t0: this.t, t1: this.t + tr });
      this.t += tr; this.pos = p.slice();
    }
    // a pen stroke. o: speed, id, fill (closed polygon filled once the pen has gone round it), fade [t0, t1, alpha],
    // kind ('cons' straight lines tick the ruler in the cue sheet), layer
    stroke(pts, st, o = {}) {
      if (!pts || pts.length < 2) return null;
      this.moveTo(pts[0]);
      const S = lengths(pts), L = S[S.length - 1];
      const dur = Math.max(1 / 90, L / (o.speed || st.speed || this.speed));
      const it = { type: 'stroke', pts, S, L, st, t0: this.t, t1: this.t + dur, fill: !!o.fill, fade: o.fade || null, kind: o.kind || '', layer: o.layer || 0, id: o.id || '' };
      this.items.push(it); this.t += dur; this.pos = pts[pts.length - 1].slice();
      return it;
    }
    text(str, x, y, h, st, o = {}) {
      const L = G.GOST.layout(str, x, y, h, o);
      const its = L.strokes.map(s => this.stroke(s, st, o)).filter(Boolean);
      L.items = its;
      return L;
    }
    wait(dt) { this.t += dt; }
    // run fn at clock t0 and squeeze (or stretch) everything it added to end exactly at t1: the beats of the film are
    // fixed, the plotter speed adapts. Returns the added items.
    block(t0, t1, fn) {
      const i0 = this.items.length;
      this.t = t0; fn(this);
      const T = this.t, k = (t1 - t0) / Math.max(1e-6, T - t0), its = this.items.slice(i0);
      for (const it of its) { it.t0 = t0 + (it.t0 - t0) * k; it.t1 = t0 + (it.t1 - t0) * k; }
      this.t = t1;
      return its;
    }
    sort() { this.items.sort((a, b) => a.t0 - b.t0); this.strokes = this.items.filter(i => i.type === 'stroke'); }

    // draw every stroke started by tt; filter(item) -> false skips it (layers)
    draw(ctx, tt, filter) {
      for (const it of this.strokes) {
        if (it.t0 >= tt) break;
        if (filter && !filter(it)) continue;
        const p = K.clamp((tt - it.t0) / (it.t1 - it.t0));
        let a = 1;
        if (it.fade) a = K.lerp(1, it.fade[2], K.E.ioQ(K.inv(it.fade[0], it.fade[1], tt)));
        if (it.fill && p >= 1) { fillPoly(ctx, it.pts, it.st, a); continue; }
        strokeLine(ctx, p >= 1 ? it.pts : cut(it.pts, it.S, it.L * p), it.st, a);
      }
    }
    // pen state at tt: {x, y, down, lift 0..1}
    penAt(tt) {
      let last = null;
      for (const it of this.items) {
        if (it.t0 > tt) break;
        last = it;
        if (tt < it.t1) {
          const k = (tt - it.t0) / (it.t1 - it.t0);
          if (it.type === 'stroke') { const q = pointAt(it.pts, it.S, it.L * k); return { x: q[0], y: q[1], down: true, lift: 0 }; }
          const e = K.E.ioQ(k), lift = K.clamp(Math.min(k, 1 - k) * 6);
          return { x: K.lerp(it.a[0], it.b[0], e), y: K.lerp(it.a[1], it.b[1], e), down: false, lift };
        }
      }
      if (!last) return { x: this.start[0], y: this.start[1], down: false, lift: 1 };
      const end = last.type === 'stroke' ? last.pts[last.pts.length - 1] : last.b;
      return { x: end[0], y: end[1], down: false, lift: K.clamp((tt - last.t1) / 0.06) };
    }
    // what the plotter does inside [a, b): seconds pen-down, seconds travelling, distance drawn and travelled
    activity(a, b) {
      let down = 0, trav = 0, dDown = 0, dTrav = 0, starts = 0, consStarts = 0;
      for (const it of this.items) {
        if (it.t1 <= a) continue;
        if (it.t0 >= b) break;
        const o = Math.min(b, it.t1) - Math.max(a, it.t0), share = o / Math.max(1e-9, it.t1 - it.t0);
        if (it.type === 'stroke') { down += o; dDown += it.L * share; if (it.t0 >= a) { starts++; if (it.kind === 'cons') consStarts++; } }
        else { trav += o; dTrav += Math.hypot(it.b[0] - it.a[0], it.b[1] - it.a[1]) * share; }
      }
      return { down, trav, dDown, dTrav, starts, consStarts };
    }
  }

  G.PLOT = { STY, sty, Program, strokeLine, fillPoly, arrowHead, lengths, cut, pointAt, mul: 1 };
})(window);
