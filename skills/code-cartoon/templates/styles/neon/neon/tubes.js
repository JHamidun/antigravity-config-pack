// tubes.js — a neon sign is ONE continuous bent glass tube: a centre line resampled every STEP world units, split into
// sections (lit glass / blackout paint), with the electrode ends painted black and capped by rubber boots, mounting clips
// on standoffs along the way, and blackout windows where the tube passes behind itself (auto-detected crossings).
// Three 2D layers are drawn from it, all in world units under the camera transform:
//   glass   — what the tube looks like by reflected light (premultiplied reflectance: the shader multiplies it by the
//             local light, so unlit glass near a lit tube picks up its colour);
//   shadow  — coverage of tube, standoffs and boots (the shader offsets and blurs it into the street-light shadow);
//   emission— the light itself, max-composited ('lighten': a retraced stroke or a crossing never doubles), stored at
//             EMIT_SCALE of its value so a pop flash up to 1/EMIT_SCALE fits into 8 bits (the shader multiplies back).
(function (G) {
  'use strict';
  const STEP = 2.0;                 // resampling step, world units
  const EMIT_SCALE = 0.45;          // emission stored as level * colour * EMIT_SCALE (level up to 2.2 fits)
  const LEAD = 9;                   // painted electrode bend at each end, world units

  function resample(pts, step) {
    if (pts.length < 2) return pts.map(p => p.slice());
    const out = [pts[0].slice()];
    let carry = 0;
    for (let i = 1; i < pts.length; i++) {
      const a = pts[i - 1], b = pts[i];
      const d = Math.hypot(b[0] - a[0], b[1] - a[1]);
      if (d < 1e-9) continue;
      let u = step - carry;
      while (u <= d + 1e-9) { out.push([a[0] + (b[0] - a[0]) * u / d, a[1] + (b[1] - a[1]) * u / d]); u += step; }
      carry = d - (u - step);
    }
    const l = pts[pts.length - 1], o = out[out.length - 1];
    if (Math.hypot(l[0] - o[0], l[1] - o[1]) > step * 0.3) out.push(l.slice());
    return out;
  }
  // black connector between two pieces: a gentle curve that dips toward `dip` (world units, + = down)
  function connector(a, b, dip) {
    const mx = (a[0] + b[0]) / 2, my = (a[1] + b[1]) / 2 + dip;
    const out = [];
    const n = Math.max(4, Math.ceil(Math.hypot(b[0] - a[0], b[1] - a[1]) / STEP));
    for (let k = 0; k <= n; k++) {
      const u = k / n, v = 1 - u;
      out.push([v * v * a[0] + 2 * u * v * mx + u * u * b[0], v * v * a[1] + 2 * u * v * my + u * u * b[1]]);
    }
    return out;
  }
  const rgb = (c, k = 1) => `rgb(${Math.round(Math.min(1, Math.max(0, c[0] * k)) * 255)},${Math.round(Math.min(1, Math.max(0, c[1] * k)) * 255)},${Math.round(Math.min(1, Math.max(0, c[2] * k)) * 255)})`;
  const mixc = (a, b, k) => [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k];

  class Tube {
    // o: { color: [r,g,b] linear 0..1, r: radius (world), pieces: [{pts, kind: 'lit'|'black', sec}], dip, clipEvery,
    //      crossings: true, boots: true, z }
    constructor(id, o) {
      this.id = id; this.color = o.color; this.r = o.r || 5; this.z = o.z || 0;
      this.clipEvery = o.clipEvery == null ? 150 : o.clipEvery;
      const X = [], Y = [], kind = [], sec = [];
      let last = null;
      for (const pc of o.pieces) {
        let pts = resample(pc.pts, STEP);
        if (last && pts.length) {
          const a = last, b = pts[0];
          if (Math.hypot(b[0] - a[0], b[1] - a[1]) > 0.5) {
            const con = resample(connector(a, b, pc.dip == null ? (o.dip || 0) : pc.dip), STEP);
            for (let i = 1; i < con.length; i++) { X.push(con[i][0]); Y.push(con[i][1]); kind.push('black'); sec.push(-1); }
          }
          pts = pts.slice(1);
        }
        for (const p of pts) { X.push(p[0]); Y.push(p[1]); kind.push(pc.kind || 'lit'); sec.push(pc.sec == null ? 0 : pc.sec); }
        if (pts.length) last = pts[pts.length - 1];
      }
      this.N = X.length;
      this.X = Float64Array.from(X); this.Y = Float64Array.from(Y);
      this.S = new Float64Array(this.N);
      for (let i = 1; i < this.N; i++) this.S[i] = this.S[i - 1] + Math.hypot(X[i] - X[i - 1], Y[i] - Y[i - 1]);
      this.L = this.S[this.N - 1];
      // point i carries the kind of the segment i..i+1
      this.kind = kind; this.sec = sec;
      // electrode ends are painted (o.lead: 0 for tubes whose electrodes hide behind another tube, e.g. pupils)
      const lead = o.lead == null ? LEAD : o.lead;
      if (lead > 0) for (let i = 0; i < this.N; i++) if (this.S[i] < lead || this.S[i] > this.L - lead) this.kind[i] = 'black';
      this.black = [];                                   // extra blackout windows [s0, s1] (crossings)
      if (o.crossings !== false) this.findCrossings();
      this.buildSections();
      this.placeClips();
      this.boots = o.boots !== false;
      // bounding box (with the glow margin) for culling
      let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
      for (let i = 0; i < this.N; i++) { x0 = Math.min(x0, X[i]); x1 = Math.max(x1, X[i]); y0 = Math.min(y0, Y[i]); y1 = Math.max(y1, Y[i]); }
      this.bb = [x0, y0, x1, y1];
    }
    // the later of two lit strokes that cross at a real angle goes behind: blackout window on it
    findCrossings() {
      const N = this.N, X = this.X, Y = this.Y, S = this.S, w = 2.2 * this.r + 2.5;
      const seg = [];
      for (let i = 0; i < N - 1; i++) if (this.kind[i] === 'lit') seg.push(i);
      // uniform grid over segments
      const cell = 24, grid = new Map();
      const key = (cx, cy) => cx * 100003 + cy;
      for (const i of seg) {
        const cx = Math.floor(Math.min(X[i], X[i + 1]) / cell), cx2 = Math.floor(Math.max(X[i], X[i + 1]) / cell);
        const cy = Math.floor(Math.min(Y[i], Y[i + 1]) / cell), cy2 = Math.floor(Math.max(Y[i], Y[i + 1]) / cell);
        for (let a = cx; a <= cx2; a++) for (let b = cy; b <= cy2; b++) { const k = key(a, b); if (!grid.has(k)) grid.set(k, []); grid.get(k).push(i); }
      }
      const seen = new Set();
      for (const list of grid.values()) {
        for (let p = 0; p < list.length; p++) for (let q = p + 1; q < list.length; q++) {
          let i = list[p], j = list[q];
          if (i > j) [i, j] = [j, i];
          if (S[j] - S[i + 1] < 6 * this.r) continue;              // neighbours along the tube
          const pk = i * 1e6 + j;
          if (seen.has(pk)) continue;
          seen.add(pk);
          const ax = X[i], ay = Y[i], bx = X[i + 1], by = Y[i + 1], cx = X[j], cy = Y[j], dx = X[j + 1], dy = Y[j + 1];
          const r1x = bx - ax, r1y = by - ay, r2x = dx - cx, r2y = dy - cy;
          const den = r1x * r2y - r1y * r2x;
          if (Math.abs(den) < 1e-9) continue;
          const u = ((cx - ax) * r2y - (cy - ay) * r2x) / den, v = ((cx - ax) * r1y - (cy - ay) * r1x) / den;
          if (u < 0 || u > 1 || v < 0 || v > 1) continue;
          const ang = Math.abs(Math.asin(Math.max(-1, Math.min(1, den / (Math.hypot(r1x, r1y) * Math.hypot(r2x, r2y))))));
          if (ang < 0.35) continue;                                  // a retrace along itself, not a crossing
          const sj = S[j] + v * (S[j + 1] - S[j]);
          this.black.push([sj - w, sj + w]);
        }
      }
      for (const [a, b] of this.black) for (let i = 0; i < N; i++) if (S[i] >= a && S[i] <= b) this.kind[i] = 'black';
    }
    buildSections() {
      const out = [];
      let st = 0;
      for (let i = 1; i <= this.N - 1; i++) {
        const end = i === this.N - 1;
        if (end || this.kind[i] !== this.kind[st] || this.sec[i] !== this.sec[st]) {
          out.push({ i0: st, i1: i, s0: this.S[st], s1: this.S[i], kind: this.kind[st], sec: this.sec[st] });
          st = i;
        }
      }
      this.sections = out;
      for (const sc of out) sc.path = this.pathIdx(sc.i0, sc.i1);
      this.full = this.pathIdx(0, this.N - 1);
    }
    pathIdx(i0, i1) {
      const p = new Path2D();
      p.moveTo(this.X[i0], this.Y[i0]);
      for (let i = i0 + 1; i <= i1; i++) p.lineTo(this.X[i], this.Y[i]);
      return p;
    }
    // index of the segment containing arc length s, and the point at s
    at(s) {
      const S = this.S;
      let lo = 0, hi = this.N - 1;
      if (s <= 0) return [0, this.X[0], this.Y[0]];
      if (s >= this.L) return [this.N - 2, this.X[this.N - 1], this.Y[this.N - 1]];
      while (hi - lo > 1) { const m = (lo + hi) >> 1; if (S[m] <= s) lo = m; else hi = m; }
      const k = (s - S[lo]) / Math.max(1e-9, S[lo + 1] - S[lo]);
      return [lo, this.X[lo] + (this.X[lo + 1] - this.X[lo]) * k, this.Y[lo] + (this.Y[lo + 1] - this.Y[lo]) * k];
    }
    pathRange(s0, s1) {
      const [i0, x0, y0] = this.at(s0), [i1, x1, y1] = this.at(s1);
      const p = new Path2D();
      p.moveTo(x0, y0);
      for (let i = i0 + 1; i <= i1; i++) p.lineTo(this.X[i], this.Y[i]);
      p.lineTo(x1, y1);
      return p;
    }
    tangent(s) {
      const [i] = this.at(s);
      const a = Math.max(0, i - 3), b = Math.min(this.N - 1, i + 4);
      const tx = this.X[b] - this.X[a], ty = this.Y[b] - this.Y[a], l = Math.hypot(tx, ty) || 1;
      return [tx / l, ty / l];
    }
    placeClips() {
      this.clips = [];
      if (!this.clipEvery || this.L < 60) return;
      const bad = s => {
        if (s < 22 || s > this.L - 22) return true;
        for (const [a, b] of this.black) if (s > a - 3 * this.r && s < b + 3 * this.r) return true;
        const t1 = this.tangent(s - 9), t2 = this.tangent(s + 9);
        return t1[0] * t2[0] + t1[1] * t2[1] < 0.93;                 // on a tight bend
      };
      for (let s = this.clipEvery * 0.5; s < this.L - 20; s += this.clipEvery) {
        let ok = null;
        for (let d = 0; d <= 48; d += 6) { if (!bad(s + d)) { ok = s + d; break; } if (!bad(s - d)) { ok = s - d; break; } }
        if (ok == null) continue;
        const [, x, y] = this.at(ok), [tx, ty] = this.tangent(ok);
        this.clips.push({ s: ok, x, y, nx: -ty, ny: tx });
      }
    }

    // ---------- drawing (ctx already carries the camera transform; units = world) ----------
    // state: { lv: number | (sec) => number, front: arc length lit up to, head: bool }
    level(state, sc) {
      if (!state) return 0;
      const v = typeof state.lv === 'function' ? state.lv(sc.sec) : state.lv;
      return v || 0;
    }
    drawStandoffs(ctx) {
      const r = this.r;
      ctx.lineCap = 'round'; ctx.lineJoin = 'round';
      for (const c of this.clips) {
        ctx.fillStyle = 'rgba(70,74,82,0.95)';
        ctx.beginPath(); ctx.arc(c.x, c.y, 1.75 * r, 0, Math.PI * 2); ctx.fill();
        ctx.strokeStyle = 'rgba(20,20,24,0.9)'; ctx.lineWidth = 0.35 * r;
        ctx.beginPath(); ctx.arc(c.x, c.y, 1.62 * r, 0, Math.PI * 2); ctx.stroke();
        ctx.strokeStyle = 'rgba(210,215,225,0.55)'; ctx.lineWidth = 0.28 * r;
        ctx.beginPath(); ctx.arc(c.x, c.y, 1.45 * r, Math.PI * 1.05, Math.PI * 1.55); ctx.stroke();
      }
    }
    drawGlass(ctx, state) {
      const r = this.r;
      ctx.lineCap = 'round'; ctx.lineJoin = 'round';
      const hx = -0.30 * r, hy = -0.36 * r;
      // 1) blackout paint first: everything else lies over it (a retraced black return hides behind its lit stroke)
      for (const sc of this.sections) {
        if (sc.kind !== 'black') continue;
        ctx.strokeStyle = 'rgba(9,9,11,0.97)'; ctx.lineWidth = 2 * r; ctx.stroke(sc.path);
        ctx.save(); ctx.translate(hx, hy);
        ctx.strokeStyle = 'rgba(255,255,255,0.22)'; ctx.lineWidth = 0.30 * r; ctx.stroke(sc.path);
        ctx.restore();
      }
      // 2) glass: unlit = clear glass, lit = glass tinted by its gas
      for (const sc of this.sections) {
        if (sc.kind === 'black') continue;
        const lv = this.level(state, sc);
        const front = state && state.front != null ? state.front : Infinity;
        const litPath = lv > 0.04 && front > sc.s0 ? (front >= sc.s1 ? sc.path : this.pathRange(sc.s0, front)) : null;
        // clear glass everywhere (under the lit part too: the lit part only adds colour); at night dead glass shows
        // mostly as a thin specular line, so the body is faint
        ctx.strokeStyle = 'rgba(150,168,190,0.075)'; ctx.lineWidth = 2 * r; ctx.stroke(sc.path);
        ctx.strokeStyle = 'rgba(205,220,240,0.045)'; ctx.lineWidth = 0.9 * r; ctx.stroke(sc.path);
        if (litPath) { ctx.strokeStyle = rgb(this.color, 0.85).replace('rgb', 'rgba').replace(')', `,${Math.min(0.42, 0.42 * lv)})`); ctx.lineWidth = 2 * r; ctx.stroke(litPath); }
        ctx.save(); ctx.translate(hx, hy);
        ctx.strokeStyle = 'rgba(255,255,255,0.23)'; ctx.lineWidth = 0.30 * r; ctx.stroke(sc.path);
        ctx.restore();
        ctx.save(); ctx.translate(-hx * 1.1, -hy * 1.1);          // faint rim on the far side (the wall's bounce)
        ctx.strokeStyle = 'rgba(190,200,215,0.06)'; ctx.lineWidth = 0.22 * r; ctx.stroke(sc.path);
        ctx.restore();
      }
      // 3) clips over the tube
      for (const c of this.clips) {
        const ax = c.x - c.nx * 1.3 * r, ay = c.y - c.ny * 1.3 * r, bx = c.x + c.nx * 1.3 * r, by = c.y + c.ny * 1.3 * r;
        ctx.strokeStyle = 'rgba(30,31,36,0.95)'; ctx.lineWidth = 0.75 * r;
        ctx.beginPath(); ctx.moveTo(ax, ay); ctx.lineTo(bx, by); ctx.stroke();
        ctx.strokeStyle = 'rgba(175,182,195,0.85)'; ctx.lineWidth = 0.42 * r;
        ctx.beginPath(); ctx.moveTo(ax, ay); ctx.lineTo(bx, by); ctx.stroke();
        ctx.strokeStyle = 'rgba(255,255,255,0.6)'; ctx.lineWidth = 0.14 * r;
        ctx.beginPath(); ctx.moveTo(ax - 0.12 * r, ay - 0.14 * r); ctx.lineTo(bx - 0.12 * r, by - 0.14 * r); ctx.stroke();
      }
      // 4) electrode boots at both ends
      if (this.boots) for (const i of [0, this.N - 1]) this.drawBoot(ctx, this.X[i], this.Y[i]);
    }
    drawBoot(ctx, x, y) {
      const r = this.r;
      ctx.lineCap = 'round';
      ctx.fillStyle = 'rgba(7,7,9,0.98)';
      ctx.beginPath(); ctx.arc(x, y, 1.5 * r, 0, Math.PI * 2); ctx.fill();
      ctx.strokeStyle = 'rgba(255,255,255,0.20)'; ctx.lineWidth = 0.26 * r;
      ctx.beginPath(); ctx.arc(x, y, 1.18 * r, Math.PI * 1.0, Math.PI * 1.6); ctx.stroke();
      ctx.fillStyle = 'rgba(255,255,255,0.30)';
      ctx.beginPath(); ctx.arc(x - 0.5 * r, y - 0.55 * r, 0.22 * r, 0, Math.PI * 2); ctx.fill();
    }
    drawShadow(ctx) {
      ctx.lineCap = 'round'; ctx.lineJoin = 'round';
      ctx.strokeStyle = '#fff'; ctx.lineWidth = 2 * this.r; ctx.stroke(this.full);
      ctx.fillStyle = '#fff';
      for (const c of this.clips) { ctx.beginPath(); ctx.arc(c.x, c.y, 1.75 * this.r, 0, Math.PI * 2); ctx.fill(); }
      if (this.boots) for (const i of [0, this.N - 1]) { ctx.beginPath(); ctx.arc(this.X[i], this.Y[i], 1.5 * this.r, 0, Math.PI * 2); ctx.fill(); }
    }
    // emission: three nested strokes = a hot whitish core inside the coloured body of the discharge
    drawEmission(ctx, state) {
      if (!state) return;
      const r = this.r, c = this.color;
      const front = state.front != null ? state.front : Infinity;
      ctx.lineCap = 'round'; ctx.lineJoin = 'round';
      let any = false;
      for (const sc of this.sections) {
        if (sc.kind === 'black') continue;
        const lv = this.level(state, sc);
        if (lv <= 0.02 || front <= sc.s0) continue;
        const p = front >= sc.s1 ? sc.path : this.pathRange(sc.s0, front);
        const k = lv * EMIT_SCALE;
        ctx.globalCompositeOperation = 'lighten';
        ctx.strokeStyle = rgb(c, k * 0.55); ctx.lineWidth = 2.0 * r; ctx.stroke(p);
        ctx.strokeStyle = rgb(c, k * 0.85); ctx.lineWidth = 1.3 * r; ctx.stroke(p);
        ctx.strokeStyle = rgb(mixc(c, [1, 1, 1], 0.38), k); ctx.lineWidth = 0.55 * r; ctx.stroke(p);
        any = true;
      }
      // the hot head of the ignition front
      if (state.head && front > 0 && front < this.L) {
        const s0 = Math.max(0, front - 26);
        let litHere = false;
        for (const sc of this.sections) if (sc.kind !== 'black' && front > sc.s0 && front <= sc.s1) litHere = true;
        if (litHere) {
          ctx.globalCompositeOperation = 'lighten';
          ctx.strokeStyle = rgb(mixc(c, [1, 1, 1], 0.7), EMIT_SCALE * 1.9); ctx.lineWidth = 1.1 * r; ctx.stroke(this.pathRange(s0, front));
        }
      }
      // clips shade the discharge where they grip the glass
      if (any && this.clips.length) {
        ctx.globalCompositeOperation = 'source-over';
        ctx.strokeStyle = '#000'; ctx.lineWidth = 0.55 * r; ctx.lineCap = 'butt';
        for (const cl of this.clips) {
          ctx.beginPath(); ctx.moveTo(cl.x - cl.nx * 1.2 * r, cl.y - cl.ny * 1.2 * r); ctx.lineTo(cl.x + cl.nx * 1.2 * r, cl.y + cl.ny * 1.2 * r); ctx.stroke();
        }
        ctx.lineCap = 'round';
      }
      ctx.globalCompositeOperation = 'source-over';
    }
    visible(cam, W, H, margin = 260) {
      const z = cam.zoom, hw = W / 2 / z + margin, hh = H / 2 / z + margin;
      return !(this.bb[2] < cam.x - hw || this.bb[0] > cam.x + hw || this.bb[3] < cam.y - hh || this.bb[1] > cam.y + hh);
    }
  }

  G.NEON = { Tube, resample, connector, rgb, mixc, EMIT_SCALE, STEP };
})(window);
