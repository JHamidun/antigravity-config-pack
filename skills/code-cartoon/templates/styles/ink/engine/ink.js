// ink.js — bold black ink (sumi) on white paper for code-cartoon. Extends PEN.Pen (engine/pencil.js): same twos
// (pen.frame(t) -> pen.d = drawing index), same seeded randomness K.rngOf(id, pen.d), same paper()/alphaMul contract.
//  * pen.brush(pts, o): a brush stroke = solid core ribbon (touch-down head, pressure, ragged edge, faint bleed halo)
//    + bristle strands that run dry along the stroke (kasure / dry-brush streaks); o.erode dissolves a stroke into streaks;
//  * pen.splat(cx, cy, R, o): ink splash — lobed blob with spikes, flying drops, specks (stable layout, burst progress o.k);
//  * pen.wash(P, o): flat grey ink wash with a pooled edge; pen.seal(): red hanko stamp with negative letters;
//  * pattern(color) returns dense sumi ink instead of graphite, so the inherited line/hatch/text/solid draw in ink too.
(function (G) {
  'use strict';
  const K = G.K, P = G.PEN;
  const OFFS = s => [[0, 0], [-s, 0], [s, 0], [0, -s], [0, s], [-s, -s], [s, s], [-s, s], [s, -s]];

  // washi-like paper: warm white, faint mottling, per-pixel grain, long kozo fibres; wrapped so the tile has no seam
  function makeWashi(size, pal) {
    const c = document.createElement('canvas'); c.width = c.height = size;
    const x = c.getContext('2d'), r = K.rngOf('washi', pal.name);
    x.fillStyle = pal.paper; x.fillRect(0, 0, size, size);
    for (let i = 0; i < 36; i++) {
      const cx = r() * size, cy = r() * size, rad = 50 + r() * 130, a = 0.004 + r() * 0.007, dark = r() < 0.5;
      for (const [ox, oy] of OFFS(size)) {
        const g = x.createRadialGradient(cx + ox, cy + oy, 0, cx + ox, cy + oy, rad);
        g.addColorStop(0, dark ? `rgba(140,118,86,${a})` : `rgba(255,255,255,${a * 2.5})`); g.addColorStop(1, 'rgba(0,0,0,0)');
        x.fillStyle = g; x.fillRect(cx + ox - rad, cy + oy - rad, rad * 2, rad * 2);
      }
    }
    const img = x.getImageData(0, 0, size, size);
    for (let i = 0; i < size * size; i++) { const g = (r() - 0.5) * 6 + (r() < 0.006 ? -14 * r() : 0); img.data[i * 4] += g; img.data[i * 4 + 1] += g; img.data[i * 4 + 2] += g * 0.85; }
    x.putImageData(img, 0, 0);
    x.lineCap = 'round';
    for (let i = 0; i < 110; i++) {
      const x0 = r() * size, y0 = r() * size, a = r() * 6.283, l = 18 + r() * 80, bend = (r() - 0.5) * 34, light = r() < 0.3;
      x.strokeStyle = light ? `rgba(255,255,255,${0.35 + r() * 0.35})` : `rgba(118,100,74,${0.045 + r() * 0.055})`; x.lineWidth = 0.5 + r() * 0.9;
      for (const [ox, oy] of OFFS(size)) {
        x.beginPath(); x.moveTo(x0 + ox, y0 + oy);
        x.quadraticCurveTo(x0 + ox + Math.cos(a) * l * 0.5 - Math.sin(a) * bend, y0 + oy + Math.sin(a) * l * 0.5 + Math.cos(a) * bend, x0 + ox + Math.cos(a) * l, y0 + oy + Math.sin(a) * l);
        x.stroke();
      }
    }
    return c;
  }
  // sumi: nearly opaque ink with rare lighter specks and a few white paper-tooth nicks
  function makeSumi(size, seed) {
    const c = document.createElement('canvas'); c.width = c.height = size;
    const x = c.getContext('2d'), img = x.createImageData(size, size), r = K.rngOf('sumi', seed);
    for (let i = 0; i < size * size; i++) { const v = r(); img.data[i * 4 + 3] = Math.round(255 * (v < 0.035 ? 0.55 + r() * 0.3 : 0.92 + 0.08 * r())); }
    x.putImageData(img, 0, 0);
    x.globalCompositeOperation = 'destination-out';
    for (let i = 0; i < 110; i++) { x.globalAlpha = 0.25 + r() * 0.5; x.fillRect(r() * size, r() * size, 1 + r() * 3, 0.6 + r() * 0.8); }
    return c;
  }

  class InkPen extends P.Pen {
    constructor(ctx, W, H, pal) {
      super(ctx, W, H, pal);
      this.sumi = makeSumi(256, 3);
      this.paperPat = ctx.createPattern(makeWashi(512, pal), 'repeat');
      this.ipats = new Map();
    }
    pattern(color) {                       // inherited line/hatch/text/solid now draw in dense ink
      color = color || this.pal.line;
      let p = this.ipats.get(color);
      if (p) return p;
      const c = document.createElement('canvas'); c.width = c.height = 256;
      const x = c.getContext('2d');
      x.fillStyle = color; x.fillRect(0, 0, 256, 256);
      x.globalCompositeOperation = 'destination-in'; x.drawImage(this.sumi, 0, 0);
      p = this.ctx.createPattern(c, 'repeat'); this.ipats.set(color, p);
      return p;
    }

    // ---------- the brush stroke ----------
    // o: w (max width), id, p (draw-on), color, alpha, boil, dry (where the brush starts running dry, 0..1 of length),
    //    dryAmt (how broken the tail gets), head (touch-down bulge), taper0/taper1, tail (min width share at the end),
    //    press(u) width profile, bristles, erode (0..1 dissolves the stroke into streaks), bend (stable hand curve), step
    brush(pts, o = {}) {
      if (!pts || pts.length < 2) return null;
      const prog = o.p == null ? 1 : o.p;
      if (prog <= 0.001) return null;
      const ctx = this.ctx, id = o.id || 'b', w = o.w == null ? 24 : o.w;
      const step = o.step || Math.max(1.5, Math.min(6, w * 0.16));
      const P0 = P.resample(pts, step), L = P0.length;
      if (L < 2) return null;
      const n = prog < 1 ? Math.max(2, Math.round(L * prog)) : L;
      const rs = K.rngOf(id, 'stable'), rb = K.rngOf(id, this.d);
      const boil = (o.boil == null ? 1 : o.boil) * this.boilAmp, erode = o.erode || 0;
      const dry = o.dry == null ? 0.62 : o.dry, dryAmt = o.dryAmt == null ? 0.75 : o.dryAmt;
      const head = o.head == null ? 0.22 : o.head, t0 = o.taper0 == null ? 0.06 : o.taper0, t1 = o.taper1 == null ? 0.3 : o.taper1;
      const tail = o.tail == null ? 0.3 : o.tail, bendA = o.bend == null ? 1 : o.bend;
      const sb = rs() * 6.283, sf = 0.004 + rs() * 0.004, ph = rs() * 6.283;
      const q1 = rb() * 6.283, q2 = rb() * 6.283, f1 = 0.012 + rb() * 0.01, f2 = 0.04 + rb() * 0.03;
      const C = [], N = [], HW = [];
      let s = 0;
      for (let i = 0; i < n; i++) {
        const a = P0[Math.max(0, i - 1)], b = P0[Math.min(L - 1, i + 1)];
        let tx = b[0] - a[0], ty = b[1] - a[1]; const tl = Math.hypot(tx, ty) || 1; tx /= tl; ty /= tl;
        const nx = -ty, ny = tx;
        if (i) s += step;
        const u = i / (L - 1);
        const off = Math.sin(s * sf + sb) * w * 0.05 * bendA + boil * 0.9 * (Math.sin(s * f1 + q1) * 0.6 + Math.sin(s * f2 + q2) * 0.4);
        const tpa = K.smooth(Math.min(1, u / t0)), tpb = K.smooth(Math.min(1, (1 - u) / t1));
        const bulge = 1 + head * Math.exp(-Math.pow((u - 0.05) / 0.06, 2));
        const press = (o.press ? o.press(u) : 1) * (0.88 + 0.12 * Math.sin(s * 0.011 + ph));
        HW.push(Math.max(0.4, w / 2 * (0.5 + 0.5 * tpa) * bulge * (tail + (1 - tail) * tpb) * press));
        C.push([P0[i][0] + nx * off, P0[i][1] + ny * off]); N.push([nx, ny]);
      }
      const alpha = (o.alpha == null ? 1 : o.alpha) * this.alphaMul, color = o.color || this.pal.line, ink = this.pattern(color);
      const inkAt = u => (u < dry ? 1 : 1 - dryAmt * K.smooth((u - dry) / (1 - dry))) - erode * 1.3;
      // core ribbon: solid, ragged edge, thins out into the strands where the brush runs dry
      const coreEnd = Math.min(n, Math.round((dry + (1 - dry) * 0.3) * (L - 1)) + 1);
      const coreA = alpha * K.clamp(1 - erode * 2.6);
      if (coreA > 0.01 && coreEnd >= 2) {
        const lf = [], rt = [];
        for (let i = 0; i < coreEnd; i++) {
          const e1 = (rs() - 0.5) * 0.16 * HW[i] + (rb() - 0.5) * 0.1 * HW[i] * boil;
          const e2 = (rs() - 0.5) * 0.16 * HW[i] + (rb() - 0.5) * 0.1 * HW[i] * boil;
          const shr = coreEnd < n && i > coreEnd - 8 ? (coreEnd - i) / 8 : 1;
          lf.push([C[i][0] + N[i][0] * (HW[i] * shr + e1), C[i][1] + N[i][1] * (HW[i] * shr + e1)]);
          rt.push([C[i][0] - N[i][0] * (HW[i] * shr + e2), C[i][1] - N[i][1] * (HW[i] * shr + e2)]);
        }
        const path = new Path2D();
        path.moveTo(lf[0][0], lf[0][1]);
        for (const q of lf) path.lineTo(q[0], q[1]);
        for (let i = rt.length - 1; i >= 0; i--) path.lineTo(rt[i][0], rt[i][1]);
        path.closePath();
        const caps = new Path2D();                         // separate path: opposite winding would punch holes
        caps.ellipse(C[0][0], C[0][1], HW[0] * 0.98, HW[0] * 0.92, 0, 0, Math.PI * 2);            // blunt touch-down
        if (prog < 1) { caps.moveTo(C[n - 1][0] + HW[n - 1], C[n - 1][1]); caps.ellipse(C[n - 1][0], C[n - 1][1], HW[n - 1] * 0.95, HW[n - 1] * 0.95, 0, 0, Math.PI * 2); }   // wet head
        ctx.save();
        ctx.globalAlpha = coreA * 0.2; ctx.strokeStyle = color; ctx.lineWidth = Math.max(1.6, w * 0.07); ctx.lineJoin = 'round'; ctx.stroke(path);   // bleed
        ctx.globalAlpha = coreA; ctx.fillStyle = ink; ctx.fill(path); ctx.fill(caps);
        ctx.restore();
      }
      // bristle strands: full in the wet part (ragged edges), breaking into streaks where the ink runs out
      const NB = o.bristles || Math.max(8, Math.min(24, Math.round(w / 2)));
      const bk = [new Path2D(), new Path2D(), new Path2D()];
      for (let k = 0; k < NB; k++) {
        const r = K.rngOf(id, 'br', k), rk = K.rngOf(id, 'br', k, this.d);
        const lat = -1 + 2 * (k + 0.5) / NB + (r() - 0.5) * 1.1 / NB;
        const cap = (0.62 + 0.38 * r()) * (1 - 0.42 * lat * lat);
        const nsc = (o.streak || 1) * (22 + r() * 48), b = Math.min(2, Math.floor(r() * 3));
        const kn = []; const nk = Math.ceil(L * step / nsc) + 3;
        for (let j = 0; j < nk; j++) kn.push(r());
        const sh = (rk() - 0.5) * 0.3 * boil;
        let on = false;
        for (let i = 0; i < n; i++) {
          const u = i / (L - 1), sp = Math.max(0, i * step / nsc + sh), j = Math.floor(sp), f = K.smooth(sp - j);
          const nz = kn[Math.min(nk - 1, j)] * (1 - f) + kn[Math.min(nk - 1, j + 1)] * f;
          if (inkAt(u) * cap + (nz - 0.5) * 0.75 > 0.3) {
            const x = C[i][0] + N[i][0] * lat * HW[i] * 0.94, y = C[i][1] + N[i][1] * lat * HW[i] * 0.94;
            if (on) bk[b].lineTo(x, y); else { bk[b].moveTo(x, y); on = true; }
          } else on = false;
        }
      }
      ctx.save();
      ctx.strokeStyle = ink; ctx.lineCap = 'round'; ctx.lineJoin = 'round'; ctx.globalAlpha = alpha;
      bk.forEach((pth, i) => { ctx.lineWidth = Math.max(0.8, w / NB * (1.05 + i * 0.4)); ctx.stroke(pth); });
      ctx.restore();
      return { head: C[n - 1], hw: HW[n - 1], pts: C };
    }

    // ---------- ink splash ----------
    // blob outline sampled by angle (NP points) — shared by splat() and the splash -> hero morph
    splatBlob(cx, cy, R, k, id, NP = 360) {
      const r = K.rngOf(id, 'blob'), rb = K.rngOf(id, 'blobb', this.d);
      const lobes = []; for (let j = 0; j < 7; j++) lobes.push([2 + Math.floor(r() * 7), r() * 6.283, 0.025 + r() * 0.05]);
      const spikes = []; for (let j = 0; j < 20; j++) spikes.push([r() * 6.283, 0.1 + Math.pow(r(), 1.6) * 0.6, 0.022 + r() * 0.04]);
      const grow = K.E.outC(K.clamp(k / 0.55)), spk = K.E.outC(K.clamp((k - 0.05) / 0.6));
      const out = [];
      for (let i = 0; i < NP; i++) {
        const a = i / NP * Math.PI * 2;
        let rr = 1;
        for (const [m, p0, amp] of lobes) rr += Math.sin(m * a + p0) * amp;
        for (const [sa, len, wd] of spikes) { let d = Math.abs(a - sa) % 6.283; d = Math.min(d, 6.283 - d); rr += len * spk * Math.exp(-Math.pow(d / wd, 2)); }
        rr = R * (0.25 + 0.75 * grow) * rr + (rb() - 0.5) * R * 0.012;
        out.push([cx + Math.cos(a) * rr, cy + Math.sin(a) * rr]);
      }
      return { pts: out, spikes, grow, spk };
    }
    // o: id, k (burst 0..1), drops, specks, color, alpha, dir/bias (spread more towards dir), blob (false = drops only)
    splat(cx, cy, R, o = {}) {
      const k = o.k == null ? 1 : o.k;
      if (k <= 0) return null;
      const ctx = this.ctx, id = o.id || 'sp', color = o.color || this.pal.line, ink = this.pattern(color);
      const alpha = (o.alpha == null ? 1 : o.alpha) * this.alphaMul;
      const r = K.rngOf(id, 'drops'), rb = K.rngOf(id, 'dropsb', this.d);
      const ND = o.drops == null ? 42 : o.drops, NS = o.specks == null ? 110 : o.specks, dir = o.dir || 0, bias = o.bias || 0;
      const drops = [], specks = [];
      for (let j = 0; j < ND; j++) { const a = r() * 6.283, d = 1.12 + Math.pow(r(), 1.7) * 2.7; drops.push([a, d, (0.022 + r() * 0.085) * (1.5 - d * 0.28), 1 + r() * 1.5 * (d / 3), r()]); }
      for (let j = 0; j < NS; j++) specks.push([r() * 6.283, 0.9 + Math.pow(r(), 0.8) * 3.6, 0.004 + r() * 0.011, r()]);
      ctx.save(); ctx.globalAlpha = alpha; ctx.fillStyle = ink;
      let blob = null;
      if (o.blob !== false) {
        blob = this.splatBlob(cx, cy, R, k, id);
        const path = P.toPath(blob.pts);
        ctx.save(); ctx.globalAlpha = alpha * 0.2; ctx.strokeStyle = color; ctx.lineWidth = Math.max(2, R * 0.02); ctx.stroke(path); ctx.restore();
        ctx.fill(path);
        for (const [sa, len] of blob.spikes) if (len > 0.42) {         // a drop detaches from each long spike
          const d = R * (0.25 + 0.75 * blob.grow) * (1 + len * blob.spk) * 1.08 + R * 0.05, rr = R * 0.04 * blob.spk;
          if (rr > 0.5) { ctx.beginPath(); ctx.ellipse(cx + Math.cos(sa) * d, cy + Math.sin(sa) * d, rr * 1.3, rr, sa, 0, 6.283); ctx.fill(); }
        }
      }
      const path = new Path2D();
      // o.retract 0..1: the ink flows back into the centre (every o.keep-th drop stays where it landed)
      const keepIf = o.keepIf || (() => true);
      const ret = (del, j, every, x, y) => (o.retract && !(every && j % every === 0 && keepIf(x, y)) ? K.E.inQ(K.clamp((o.retract - del * 0.35) / 0.65)) : 0);
      drops.forEach(([a, d, rad, el, del], jj) => {
        const kk = K.E.outC(K.clamp((k - del * 0.3) / 0.6)), j = (rb() - 0.5) * 0.6, fd = d * (1 + bias * Math.cos(a - dir)) * R;
        const rt = ret(del, jj, o.keep || 4, cx + Math.cos(a) * fd, cy + Math.sin(a) * fd);
        if (kk <= 0 || rt > 0.97) return;
        const dd = d * (1 + bias * Math.cos(a - dir)) * R * kk * (1 - rt * 0.9), rr = rad * R * (0.6 + 0.4 * kk) * (1 - 0.5 * rt);
        const ex = cx + Math.cos(a) * dd + j, ey = cy + Math.sin(a) * dd + j;
        path.moveTo(ex + Math.cos(a) * rr * el, ey + Math.sin(a) * rr * el);      // no connecting line between drops
        path.ellipse(ex, ey, rr * el, rr, a, 0, 6.283);
      });
      specks.forEach(([a, d, rad, del], jj) => {
        const kk = K.E.outC(K.clamp((k - del * 0.35) / 0.6)), fd = d * (1 + bias * Math.cos(a - dir)) * R, rt = ret(del, jj, 3, cx + Math.cos(a) * fd, cy + Math.sin(a) * fd);
        if (kk <= 0 || rt > 0.97) return;
        const dd = d * (1 + bias * Math.cos(a - dir)) * R * kk * (1 - rt * 0.9), rr = Math.max(0.7, rad * R);
        path.moveTo(cx + Math.cos(a) * dd + rr, cy + Math.sin(a) * dd);
        path.arc(cx + Math.cos(a) * dd, cy + Math.sin(a) * dd, rr, 0, 6.283);
      });
      ctx.fill(path);
      ctx.restore();
      return blob;
    }

    // flat grey wash with a pooled (darker) edge; o: color, alpha, edge
    wash(Pts, o = {}) {
      const ctx = this.ctx, path = Pts instanceof Path2D ? Pts : P.toPath(Pts), a = (o.alpha == null ? 0.2 : o.alpha) * this.alphaMul;
      ctx.save(); ctx.globalAlpha = a; ctx.fillStyle = this.pattern(o.color); ctx.fill(path);
      if (o.edge !== false) { ctx.globalAlpha = a * 0.9; ctx.strokeStyle = this.pattern(o.color); ctx.lineWidth = o.edgeW || 2.2; ctx.stroke(path); }
      ctx.restore();
      return path;
    }

    // red hanko seal: rough square, white inner border, negative letters, uneven stamp transfer. o: id, text, font, color,
    // k (stamp-in 0..1: scales down onto the paper), rot
    seal(cx, cy, size, o = {}) {
      const k = o.k == null ? 1 : o.k;
      if (k <= 0) return;
      const ctx = this.ctx, id = o.id || 'seal', r = K.rngOf(id, 'seal'), rb = K.rngOf(id, this.d);
      const sc = 1 + (1 - K.E.outQ(k)) * 0.35, h = size / 2;
      ctx.save(); ctx.translate(cx, cy); ctx.rotate(o.rot || -0.05); ctx.scale(sc, sc);
      ctx.globalAlpha = this.alphaMul * K.clamp(k * 3);
      const edge = [];
      const corners = [[-h, -h], [h, -h], [h, h], [-h, h]];
      for (let c = 0; c < 4; c++) {
        const [x0, y0] = corners[c], [x1, y1] = corners[(c + 1) % 4];
        for (let i = 0; i < 14; i++) { const u = i / 14; edge.push([x0 + (x1 - x0) * u + (r() - 0.5) * size * 0.018, y0 + (y1 - y0) * u + (r() - 0.5) * size * 0.018]); }
      }
      const sq = P.toPath(edge);
      ctx.fillStyle = this.pattern(o.color || '#C8251D'); ctx.fill(sq);
      ctx.fillStyle = this.paperPat; ctx.strokeStyle = this.paperPat;
      ctx.lineWidth = size * 0.045; ctx.strokeRect(-h * 0.8, -h * 0.8, h * 1.6, h * 1.6);
      ctx.font = `${Math.round(size * (o.fs || 0.56))}px ${o.font || "'Sans'"}`; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      ctx.fillText(o.text || 'VA', 0, size * 0.04);
      for (let i = 0; i < 70; i++) {                     // stamp transfer gaps: paper shows through, more near one corner
        const x = (Math.pow(r(), 0.7) - 0.15) * size * 0.95 - h * 0.6, y = (Math.pow(r(), 0.7) - 0.15) * size * 0.95 - h * 0.6, rr = 0.6 + r() * size * 0.012;
        ctx.beginPath(); ctx.arc(x, y, rr, 0, 6.283); ctx.fill();
      }
      ctx.globalAlpha = this.alphaMul * 0.12 * K.clamp(k * 3) * (0.8 + 0.2 * rb());
      ctx.lineWidth = size * 0.02; ctx.strokeStyle = this.pattern(o.color || '#C8251D'); ctx.stroke(sq);    // paste squeezed out at the rim
      ctx.restore();
    }
  }

  // frame clear for the ink style: washi over the visible world (no grid, no tint)
  // The paper is filled in screen pixels at an integer offset (it pans with the camera but does not scale with zoom):
  // a pattern fill under a fractional camera scale made still.py --det fail by 1 grey level in 1 pixel, depending on
  // the order the frames were rendered in (Skia state). The faint grain not scaling on a 6 % push-in is invisible.
  function paperWorld(pen, cam) {
    const ctx = pen.ctx, base = G.CW / (G.FMT === 'port' ? 1080 : 1920);
    const ox = Math.round(-cam.x * base * cam.zoom), oy = Math.round(-cam.y * base * cam.zoom);
    ctx.save(); ctx.setTransform(1, 0, 0, 1, ox, oy);
    ctx.fillStyle = pen.paperPat; ctx.fillRect(-ox, -oy, G.CW, G.CH);
    ctx.restore();
  }
  function vignette(ctx, a = 0.1) {
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    const g = ctx.createRadialGradient(G.CW / 2, G.CH / 2, Math.min(G.CW, G.CH) * 0.5, G.CW / 2, G.CH / 2, Math.hypot(G.CW, G.CH) * 0.62);
    g.addColorStop(0, 'rgba(0,0,0,0)'); g.addColorStop(1, `rgba(40,30,18,${a})`);
    ctx.fillStyle = g; ctx.fillRect(0, 0, G.CW, G.CH);
  }
  // star-shaped polygon resampled by angle around (cx, cy): lets a splash blob morph into any outline
  function radial(poly, cx, cy, NP = 180) {
    const pa = poly.map(([x, y]) => [Math.atan2(y - cy, x - cx), Math.hypot(x - cx, y - cy)]).map(([a, d]) => [a < 0 ? a + 6.283185 : a, d]).sort((m, n) => m[0] - n[0]);
    const out = [];
    for (let i = 0; i < NP; i++) {
      const a = i / NP * Math.PI * 2;
      let j = pa.findIndex(q => q[0] >= a);
      const A = j <= 0 ? pa[pa.length - 1] : pa[j - 1], B = j < 0 ? [pa[0][0] + 6.283185, pa[0][1]] : j === 0 ? pa[0] : pa[j];
      const a0 = j <= 0 && A[0] > a ? A[0] - 6.283185 : A[0], f = B[0] === a0 ? 0 : (a - a0) / (B[0] - a0);
      const d = A[1] + (B[1] - A[1]) * K.clamp(f);
      out.push([cx + Math.cos(a) * d, cy + Math.sin(a) * d]);
    }
    return out;
  }

  G.INK = { InkPen, paperWorld, vignette, radial, makeWashi };
})(window);
