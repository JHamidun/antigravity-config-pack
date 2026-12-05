// anime/cel.js — the anime (cel) look in code, style test «Аниме» (code-cartoon, 05.10.2026).
// A 2D cel painter on top of core.js (K: seeds, easing, twos) and the geometry helpers of pencil.js (PEN.svgPts,
// ellipse, rect, spline, resample). The pencil itself is not used: anime cels do not boil and are not hatched.
//  * a cel = flat colour + 1–2 hard shadow bands. The lit part is the shape intersected with its own copy moved toward
//    the light, so the shadow is the crescent the copy leaves uncovered: every shadow edge follows the form and is
//    crisp (an anime shadow is a designed shape, not a gradient). Highlights: shape minus its copy moved away;
//  * clean ink lines: constant-width contours with round joins, tapered open strokes (入り抜き), colour-trace lines
//    (色トレス) inside colour areas;
//  * painted background vs hard cels: sky gradients and cumulus sprites baked once per palette in SETUP;
//  * effects: concentration lines (集中線) re-drawn every drawing, 4-point sparkles, lens flare, impact frames, a
//    diffusion glow (撮影 «diffusion»: blurred highlights screened back) and a para gradient (パラ) over the cels.
(function (G) {
  'use strict';
  const K = G.K, P = G.PEN;
  const TAU = Math.PI * 2;
  const INK = '#2B1D33';                       // line colour: dark aubergine, never pure black (anime line art)

  const asPath = s => (s instanceof Path2D ? s : P.toPath(s));
  // matrix that moves a shape by (dx, dy) and scales it by sc around (cx, cy)
  const mv = (dx = 0, dy = 0, sc = 1, cx = 0, cy = 0) => new DOMMatrix().translate(cx + dx, cy + dy).scale(sc).translate(-cx, -cy);
  const canvas = (w, h, read) => {
    const c = document.createElement('canvas'); c.width = Math.max(1, Math.ceil(w)); c.height = Math.max(1, Math.ceil(h));
    const x = c.getContext('2d', read ? { willReadFrequently: true } : undefined);
    return { c, x };
  };
  const rgba = (hex, a) => {
    const n = parseInt(hex.slice(1), 16);
    return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
  };
  const mix = (h1, h2, k) => {
    const a = parseInt(h1.slice(1), 16), b = parseInt(h2.slice(1), 16);
    const ch = s => Math.round(((a >> s) & 255) * (1 - k) + ((b >> s) & 255) * k);
    return '#' + ((1 << 24) + (ch(16) << 16) + (ch(8) << 8) + ch(0)).toString(16).slice(1);
  };

  // ---------------------------------------------------------------- cel fill
  // shape: points or Path2D. o: lit, shade, shade2, mv1 = [dx, dy, sc, cx, cy] (copy toward the light: shape ∩ copy =
  // lit), mv2 (smaller move: the thin darkest band at the far edge), hi + hiMv (single-contour shapes only: highlight =
  // shape minus its copy moved by hiMv), line {w, color}, alpha.
  function cel(ctx, shape, o) {
    const path = asPath(shape);
    const a0 = ctx.globalAlpha;
    if (o.alpha != null) ctx.globalAlpha = a0 * o.alpha;
    ctx.fillStyle = o.shade2 || o.shade || o.lit; ctx.fill(path);
    if (o.shade || o.hi) {
      ctx.save(); ctx.clip(path);
      if (o.shade2 && o.shade) { const p2 = new Path2D(); p2.addPath(path, mv(...o.mv2)); ctx.fillStyle = o.shade; ctx.fill(p2); }
      if (o.shade) { const p1 = new Path2D(); p1.addPath(path, mv(...o.mv1)); ctx.fillStyle = o.lit; ctx.fill(p1); }
      if (o.hi) {
        const h = new Path2D(); h.rect(-1e5, -1e5, 2e5, 2e5); h.addPath(path, mv(...o.hiMv));
        ctx.clip(h, 'evenodd'); ctx.fillStyle = o.hi; ctx.fill(path);
      }
      ctx.restore();
    }
    if (o.line) stroke(ctx, path, o.line.w, o.line.color || INK);
    ctx.globalAlpha = a0;
    return path;
  }
  // band of a shape: the part NOT covered by its copy moved by m (single contour) — e.g. the top band of an iris
  function band(ctx, shape, m, color) {
    const path = asPath(shape);
    ctx.save(); ctx.clip(path);
    const h = new Path2D(); h.rect(-1e5, -1e5, 2e5, 2e5); h.addPath(path, mv(...m));
    ctx.clip(h, 'evenodd'); ctx.fillStyle = color; ctx.fill(path);
    ctx.restore();
  }
  function stroke(ctx, path, w, color = INK) {
    ctx.lineWidth = w; ctx.strokeStyle = color; ctx.lineJoin = 'round'; ctx.lineCap = 'round';
    ctx.stroke(asPath(path));
  }
  // open polyline, constant width, round caps
  function line(ctx, pts, w, color = INK) {
    if (!pts || pts.length < 2) return;
    ctx.beginPath(); ctx.moveTo(pts[0][0], pts[0][1]);
    for (let i = 1; i < pts.length; i++) ctx.lineTo(pts[i][0], pts[i][1]);
    ctx.lineWidth = w; ctx.strokeStyle = color; ctx.lineJoin = 'round'; ctx.lineCap = 'round'; ctx.stroke();
  }
  // tapered stroke (入り抜き): a filled ribbon, full width in the middle, t0 / t1 = share of the length used to taper
  // in / out, min = width left at the tips (share), press(u) = extra width profile
  function ribbon(ctx, pts, o) {
    const w = o.w, step = o.step || Math.max(1.2, w * 0.45);
    const Q = P.resample(pts, step), n = Q.length;
    if (n < 2) return;
    const t0 = o.t0 == null ? 0.3 : o.t0, t1 = o.t1 == null ? 0.3 : o.t1, mn = o.min == null ? 0.12 : o.min;
    const Lf = [], Rt = [];
    for (let i = 0; i < n; i++) {
      const a = Q[Math.max(0, i - 1)], b = Q[Math.min(n - 1, i + 1)];
      let tx = b[0] - a[0], ty = b[1] - a[1]; const tl = Math.hypot(tx, ty) || 1; tx /= tl; ty /= tl;
      const u = i / (n - 1);
      let pr = 1;
      if (t0 > 0) pr = Math.min(pr, u / t0);
      if (t1 > 0) pr = Math.min(pr, (1 - u) / t1);
      pr = mn + (1 - mn) * K.smooth(K.clamp(pr));
      const hw = w / 2 * pr * (o.press ? o.press(u) : 1);
      Lf.push([Q[i][0] - ty * hw, Q[i][1] + tx * hw]); Rt.push([Q[i][0] + ty * hw, Q[i][1] - tx * hw]);
    }
    ctx.beginPath(); ctx.moveTo(Lf[0][0], Lf[0][1]);
    for (let i = 1; i < n; i++) ctx.lineTo(Lf[i][0], Lf[i][1]);
    for (let i = n - 1; i >= 0; i--) ctx.lineTo(Rt[i][0], Rt[i][1]);
    ctx.closePath(); ctx.fillStyle = o.color || INK; ctx.fill();
  }
  const ellipsePath = (cx, cy, rx, ry, rot = 0) => { const p = new Path2D(); p.ellipse(cx, cy, rx, ry, rot, 0, TAU); return p; };

  // ---------------------------------------------------------------- painted background
  // sky: vertical gradient in screen space; stops [[offset, colour]], shift = parallax of the camera in px
  function sky(ctx, W, H, stops, shift = 0) {
    ctx.save(); ctx.setTransform(1, 0, 0, 1, 0, 0);
    const g = ctx.createLinearGradient(0, -shift, 0, H - shift);
    for (const [o, c] of stops) g.addColorStop(o, c);
    ctx.fillStyle = g; ctx.fillRect(0, 0, W, H);
    ctx.restore();
  }
  // cumulus sprite, baked once per palette (SETUP). The silhouette is a union of puffs (cauliflower top, row of
  // flattened puffs along the base); the shading is ONE light over the whole mass, not a sphere per puff: the mask is
  // blurred at two radii (volume 30 px + puff detail 8 px) into a height field, its gradient gives a normal, and
  // N·L is cut into three soft bands (shadow / mid / lit) plus a rim on the edges that face the sun and a darker flat
  // base. Painted background = soft bands; the cels in front stay hard.
  // spec: {seed, w, h, n, top, rise, peak}; pal: {shade, mid, lit, rim, dark, light: [lx, ly, lz]}; returns
  // {c, ax, ay, res}: (ax, ay) = sprite pixel of the anchor (bottom centre of the cloud).
  function cloudPuffs(spec) {
    const r = K.rngOf('cloud', spec.seed);
    const Wd = spec.w, Ht = spec.h, puffs = [];
    const n = spec.n || 8, rise = spec.rise || 0.5;
    for (let i = 0; i < n; i++) {                         // main row: a dome, biggest puffs in the middle
      const u = n === 1 ? 0.5 : i / (n - 1), ru = r(), rx = r(), ry = r();
      const dome = Math.pow(Math.sin(Math.PI * (0.05 + 0.9 * u)), spec.peak || 1.2);
      const rad = Ht * (0.13 + 0.25 * dome) * (0.8 + 0.4 * ru);
      const x = Wd * (0.06 + 0.88 * u) + (rx - 0.5) * Wd * 0.05;
      const y = Ht * 0.86 - rad * 0.55 - Ht * rise * dome * (0.7 + 0.45 * ry);
      puffs.push([x, y, rad, rad]);
    }
    const nt = spec.top == null ? 4 : spec.top;
    for (let i = 0; i < nt; i++) {                        // crown on the tallest part
      const ru = r(), rx = r(), ry = r();
      const u = 0.28 + 0.44 * (nt === 1 ? 0.5 : i / (nt - 1)) + (rx - 0.5) * 0.1;
      const dome = Math.sin(Math.PI * u);
      const rad = Ht * (0.1 + 0.12 * ru) * (0.75 + 0.45 * dome);
      puffs.push([Wd * u, Ht * (0.86 - rise - 0.3 * dome) + rad * (0.1 + 0.5 * ry), rad, rad]);
    }
    const main = puffs.slice();
    const ne = spec.edge == null ? 14 : spec.edge;
    for (let i = 0; i < ne; i++) {                        // small puffs on the upper contour: the cauliflower texture
      const pi = r(), ra = r(), rr = r();
      const nm = Math.min(main.length, n), [px, py, pr] = main[1 + Math.floor(pi * Math.max(1, nm - 2))];
      const a = -Math.PI + 0.35 + (Math.PI - 0.7) * ra, rad = pr * (0.22 + 0.22 * rr);
      puffs.push([px + Math.cos(a) * pr * 0.86, py + Math.sin(a) * pr * 0.86, rad, rad]);
    }
    const nb = spec.base == null ? 5 : spec.base;
    for (let i = 0; i < nb; i++) {                        // flattened puffs: the flat dark base of a cumulus
      const u = (i + 0.5) / nb, ru = r(), rx = r();
      const rad = Wd * (0.13 + 0.05 * ru) * Math.pow(Math.sin(Math.PI * (0.12 + 0.76 * u)), 0.5);
      puffs.push([Wd * (0.1 + 0.8 * u) + (rx - 0.5) * 20, Ht * 0.86, rad, Ht * 0.12 + rad * 0.14]);
    }
    puffs.push([Wd * 0.5, Ht * 0.78, Wd * 0.4, Ht * 0.2]);    // body that fills the gaps between the base and the dome
    return puffs;
  }
  // separable box blur on a float field, `passes` times (3 passes ≈ gaussian with sigma ≈ r)
  function blurF(src, W, H, r, passes = 3) {
    let a = Float32Array.from(src), b = new Float32Array(src.length);
    const d = 2 * r + 1;
    for (let p = 0; p < passes; p++) {
      for (let y = 0; y < H; y++) {                       // horizontal
        const o = y * W; let s = 0;
        for (let x = -r; x <= r; x++) s += a[o + Math.min(W - 1, Math.max(0, x))];
        for (let x = 0; x < W; x++) {
          b[o + x] = s / d;
          s += a[o + Math.min(W - 1, x + r + 1)] - a[o + Math.max(0, x - r)];
        }
      }
      for (let x = 0; x < W; x++) {                       // vertical
        let s = 0;
        for (let y = -r; y <= r; y++) s += b[Math.min(H - 1, Math.max(0, y)) * W + x];
        for (let y = 0; y < H; y++) {
          a[y * W + x] = s / d;
          s += b[Math.min(H - 1, y + r + 1) * W + x] - b[Math.max(0, y - r) * W + x];
        }
      }
    }
    return a;
  }
  function cloudSprite(spec, pal, res = 1) {
    const puffs = cloudPuffs(spec), Wd = spec.w, Ht = spec.h;
    let top = 0, lft = 0, rgt = Wd;
    for (const [px, py, rx, ry] of puffs) { top = Math.min(top, py - ry); lft = Math.min(lft, px - rx); rgt = Math.max(rgt, px + rx); }
    const m = 50, mt = m - top, ml = m - lft;               // margins grow to the puffs that rise above the box
    const SW = Math.ceil((rgt - lft + 2 * m) * res), SH = Math.ceil((Ht + m + mt) * res);
    const sil = new Path2D();
    for (const [px, py, rx, ry] of puffs) { sil.moveTo(px + rx, py); sil.ellipse(px, py, rx, ry, 0, 0, TAU); }
    const row = puffs.slice(0, spec.n || 8).sort((a, b) => a[0] - b[0]);
    sil.moveTo(row[0][0], Ht * 0.9); for (const q of row) sil.lineTo(q[0], q[1]); sil.lineTo(row[row.length - 1][0], Ht * 0.9); sil.closePath();
    const mask = canvas(SW, SH);
    mask.x.scale(res, res); mask.x.translate(ml, mt); mask.x.fillStyle = '#FFFFFF'; mask.x.fill(sil);
    const read = (src, blur) => {
      const t = canvas(SW, SH, true);
      if (blur) t.x.filter = `blur(${blur * res}px)`;
      t.x.drawImage(src, 0, 0);
      return t.x.getImageData(0, 0, SW, SH).data;
    };
    const A = read(mask.c, 0.9);
    // height field in float (an 8-bit blurred alpha gives terraced normals -> jagged bands): 3 box passes ≈ gaussian
    const M = new Float32Array(SW * SH);
    for (let i = 0; i < M.length; i++) M[i] = A[i * 4 + 3] / 255;
    const B0 = blurF(M, SW, SH, Math.round(46 * res)), B1 = blurF(M, SW, SH, Math.round(17 * res)), B2 = blurF(M, SW, SH, Math.round(5 * res));
    let [lx, ly, lz] = pal.light; const ln = Math.hypot(lx, ly, lz); lx /= ln; ly /= ln; lz /= ln;
    const out = canvas(SW, SH, true), img = out.x.createImageData(SW, SH), D = img.data;
    const hex = h => { const v = parseInt(h.slice(1), 16); return [(v >> 16) & 255, (v >> 8) & 255, v & 255]; };
    const cS = hex(pal.shade), cM = hex(pal.mid), cL = hex(pal.lit), cR = hex(pal.rim || pal.lit), cD = hex(pal.dark);
    const sm = (a, b, v) => { const k = K.clamp((v - a) / (b - a)); return k * k * (3 - 2 * k); };
    const H = j => 0.45 * B0[j] + 0.33 * B1[j] + 0.22 * B2[j];      // volume + lumps + puff edges
    const bands = pal.bands || [0.42, 0.66], bw = pal.bandW || 0.07;
    for (let y = 1; y < SH - 1; y++) {
      const v = (y / res - mt) / Ht;                      // 0 top .. 1 base of the cloud box
      const baseDark = sm(0.62, 0.98, v) * (pal.baseK == null ? 0.75 : pal.baseK);
      for (let x = 1; x < SW - 1; x++) {
        const j = y * SW + x, i = j * 4, a = A[i + 3];
        if (a === 0) continue;
        const dx = H(j + 1) - H(j - 1), dy = H(j + SW) - H(j - SW);
        let nx = -dx * 26, ny = -dy * 26, nz = 1; const nl = Math.hypot(nx, ny, nz); nx /= nl; ny /= nl; nz /= nl;
        const dt = nx * lx + ny * ly + nz * lz + (0.45 - v) * (pal.vK == null ? 0.42 : pal.vK);   // tops face the sky
        const kM = sm(bands[0] - bw, bands[0] + bw, dt), kL = sm(bands[1] - bw, bands[1] + bw, dt);
        const edge = 1 - nz, kR = sm(0.82, 0.92, dt) * sm(0.35, 0.6, edge);
        for (let ch = 0; ch < 3; ch++) {
          let col = cS[ch] + (cM[ch] - cS[ch]) * kM;
          col += (cL[ch] - col) * kL;
          col += (cR[ch] - col) * kR;
          col += (cD[ch] - col) * baseDark * (1 - kL * 0.6);
          D[i + ch] = col;
        }
        D[i + 3] = a;
      }
    }
    out.x.putImageData(img, 0, 0);
    return { c: out.c, ax: (ml + Wd / 2) * res, ay: (mt + Ht) * res, res };
  }
  // draw a baked cloud with its anchor at (x, y) in the current (world) transform, scale s
  function drawCloud(ctx, sp, x, y, s = 1, alpha = 1) {
    const a0 = ctx.globalAlpha; ctx.globalAlpha = a0 * alpha;
    const k = s / sp.res;
    ctx.drawImage(sp.c, x - sp.ax * k, y - sp.ay * k, sp.c.width * k, sp.c.height * k);
    ctx.globalAlpha = a0;
  }

  // ---------------------------------------------------------------- effects
  // concentration lines (集中線): n wedges from beyond the frame toward (cx, cy), tips at r0·(0.75..1.35), new random
  // set on every drawing (seed + d). Screen space. o: n, r0, wMin, wMax, color, alpha, seed, d, gap (empty sector)
  function speedLines(ctx, W, H, cx, cy, o) {
    const r = K.rngOf('sl', o.seed || 0, o.d || 0);
    const R = Math.hypot(Math.max(cx, W - cx), Math.max(cy, H - cy)) + 40;
    const p = new Path2D();
    for (let i = 0; i < o.n; i++) {
      const a = r() * TAU, rr = r(), ww = r(), jj = r();                      // all numbers first (pitfall 6)
      const r0 = o.r0 * (0.72 + 0.66 * rr);
      const w = o.wMin + (o.wMax - o.wMin) * ww * ww;
      const da = w / (2 * R) * (0.7 + 0.6 * jj);
      p.moveTo(cx + Math.cos(a) * r0, cy + Math.sin(a) * r0);
      p.lineTo(cx + Math.cos(a - da) * R, cy + Math.sin(a - da) * R);
      p.lineTo(cx + Math.cos(a + da) * R, cy + Math.sin(a + da) * R);
      p.closePath();
    }
    ctx.save(); ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.globalAlpha = o.alpha == null ? 1 : o.alpha; ctx.fillStyle = o.color || '#FFFFFF'; ctx.fill(p);
    ctx.restore();
  }
  // 4-point sparkle (キラキラ): concave star, taller than wide, white core, tinted glow
  function kira(ctx, x, y, R, o = {}) {
    if (R <= 0.3) return;
    ctx.save(); ctx.translate(x, y); ctx.rotate(o.rot || 0);
    const a0 = ctx.globalAlpha; ctx.globalAlpha = a0 * (o.alpha == null ? 1 : o.alpha);
    if (o.glow) {
      const g = ctx.createRadialGradient(0, 0, 0, 0, 0, R * 1.25);
      g.addColorStop(0, rgba(o.glow, 0.55)); g.addColorStop(0.35, rgba(o.glow, 0.2)); g.addColorStop(1, rgba(o.glow, 0));
      ctx.fillStyle = g; ctx.beginPath(); ctx.arc(0, 0, R * 1.25, 0, TAU); ctx.fill();
    }
    const rx = R * (o.wide || 0.62), k = o.thin || 0.1;
    ctx.beginPath();
    ctx.moveTo(0, -R); ctx.quadraticCurveTo(k * R, -k * R, rx, 0); ctx.quadraticCurveTo(k * R, k * R, 0, R);
    ctx.quadraticCurveTo(-k * R, k * R, -rx, 0); ctx.quadraticCurveTo(-k * R, -k * R, 0, -R); ctx.closePath();
    ctx.fillStyle = o.color || '#FFFFFF'; ctx.fill();
    if (o.cross) {                                            // thin diagonal cross: the twinkle of a bright star
      ctx.rotate(Math.PI / 4);
      ctx.beginPath();
      ctx.moveTo(0, -R * 0.5); ctx.quadraticCurveTo(k * R * 0.4, 0, 0, R * 0.5); ctx.quadraticCurveTo(-k * R * 0.4, 0, 0, -R * 0.5);
      ctx.moveTo(-R * 0.5, 0); ctx.quadraticCurveTo(0, k * R * 0.4, R * 0.5, 0); ctx.quadraticCurveTo(0, -k * R * 0.4, -R * 0.5, 0);
      ctx.fill();
    }
    ctx.globalAlpha = a0;
    ctx.restore();
  }
  // lens flare in screen space: halo, starburst rays, anamorphic streak, ghosts along the axis sun -> frame centre.
  // pal: {core, halo, ray, ghosts: [hex...]}, k = strength 0..1, seed fixes the ray lengths (the flare does not boil)
  function flare(ctx, W, H, sx, sy, k, pal) {
    if (k <= 0) return;
    ctx.save(); ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.globalCompositeOperation = 'lighter';
    const R = 420;
    let g = ctx.createRadialGradient(sx, sy, 0, sx, sy, R);
    g.addColorStop(0, rgba(pal.core, 0.95 * k)); g.addColorStop(0.07, rgba(pal.core, 0.7 * k)); g.addColorStop(0.2, rgba(pal.halo, 0.32 * k));
    g.addColorStop(0.55, rgba(pal.halo, 0.1 * k)); g.addColorStop(1, rgba(pal.halo, 0));
    ctx.fillStyle = g; ctx.fillRect(sx - R, sy - R, 2 * R, 2 * R);
    const r = K.rngOf('flare', pal.seed || 1);
    const nr = pal.rays == null ? 12 : pal.rays;
    for (let i = 0; i < nr; i++) {                            // starburst
      const a = i / nr * TAU + (r() - 0.5) * 0.22, len = 110 + r() * (pal.rayLen || 300), w = 1.2 + r() * 2.6;
      const gr = ctx.createLinearGradient(sx, sy, sx + Math.cos(a) * len, sy + Math.sin(a) * len);
      gr.addColorStop(0, rgba(pal.ray, (pal.rayA || 0.34) * k)); gr.addColorStop(1, rgba(pal.ray, 0));
      ctx.strokeStyle = gr; ctx.lineWidth = w; ctx.lineCap = 'round';
      ctx.beginPath(); ctx.moveTo(sx, sy); ctx.lineTo(sx + Math.cos(a) * len, sy + Math.sin(a) * len); ctx.stroke();
    }
    ctx.save(); ctx.translate(sx, sy); ctx.scale(1, 0.018);  // anamorphic streak
    g = ctx.createRadialGradient(0, 0, 0, 0, 0, 900);
    g.addColorStop(0, rgba(pal.ray, 0.55 * k)); g.addColorStop(0.4, rgba(pal.ray, 0.16 * k)); g.addColorStop(1, rgba(pal.ray, 0));
    ctx.fillStyle = g; ctx.beginPath(); ctx.arc(0, 0, 900, 0, TAU); ctx.fill();
    ctx.restore();
    const vx = W / 2 - sx, vy = H / 2 - sy;                   // ghosts
    const GH = [[0.3, 30, 0], [0.52, 58, 1], [0.76, 20, 2], [1.36, 38, 3]];
    GH.forEach(([u, rad, ci], i) => {
      const gx = sx + vx * u, gy = sy + vy * u, col = pal.ghosts[ci % pal.ghosts.length];
      const gg = ctx.createRadialGradient(gx, gy, rad * 0.55, gx, gy, rad);
      gg.addColorStop(0, rgba(col, 0.035 * k)); gg.addColorStop(0.85, rgba(col, 0.085 * k)); gg.addColorStop(1, rgba(col, 0));
      ctx.fillStyle = gg;
      ctx.beginPath();
      ctx.arc(gx, gy, rad, 0, TAU);
      ctx.fill();
    });
    ctx.restore();
  }
  // spiky burst shape (impact star): n spikes between r0 and r1, seeded (stable inside one drawing)
  function burstPath(x, y, r0, r1, n, seed) {
    const r = K.rngOf('burst', seed), p = new Path2D();
    for (let i = 0; i < n * 2; i++) {
      const a = i / (n * 2) * TAU + (r() - 0.5) * 0.2, rr = i % 2 ? r0 * (0.8 + 0.3 * r()) : r1 * (0.7 + 0.45 * r());
      const px = x + Math.cos(a) * rr, py = y + Math.sin(a) * rr;
      if (i) p.lineTo(px, py); else p.moveTo(px, py);
    }
    p.closePath();
    return p;
  }

  // ---------------------------------------------------------------- anime logo lettering
  // Letters with a hard drop shadow, a dark outer outline, a light inner outline and a two-tone fill (a hard step in the
  // gradient: the anime title «gloss»). Layers go across all letters (all shadows, then all outer strokes, …) so the
  // outlines of neighbours merge into one logo silhouette. stateOf(i) -> {s, a, flash, dy, rot} per letter (pop-ins).
  // o: font, size, cap (share of the size), fill [[offset, colour]] from cap top (0) to baseline (1), inner {w, color},
  // outer {w, color}, shadow {dx, dy, color}, skew, align, track (extra spacing, px)
  function logo(ctx, str, x, y, o, stateOf) {
    ctx.save(); ctx.translate(x, y);
    if (o.rot) ctx.rotate(o.rot);
    if (o.skew) ctx.transform(1, 0, o.skew, 1, 0, 0);
    ctx.font = `${o.size}px '${o.font}'`; ctx.textBaseline = 'alphabetic';
    const chars = Array.from(str), sp = o.track || 0, xs = [0];
    for (let i = 1; i <= chars.length; i++) xs.push(ctx.measureText(chars.slice(0, i).join('')).width + sp * i);
    const total = xs[chars.length] - sp;
    const x0 = o.align === 'center' ? -total / 2 : o.align === 'right' ? -total : 0;
    const capH = o.size * (o.cap || 0.7);
    const Ls = [];
    chars.forEach((ch, i) => {
      if (ch === ' ') return;
      const st = Object.assign({ s: 1, a: 1, flash: 0, dy: 0, rot: 0 }, stateOf ? stateOf(i) : {});
      if (st.a <= 0 || st.s <= 0.01) return;
      const w = ctx.measureText(ch).width;
      Ls.push({ ch, cx: x0 + xs[i] + w / 2, w, st });
    });
    const each = fn => Ls.forEach(l => {
      ctx.save(); ctx.translate(l.cx, l.st.dy - capH / 2); ctx.rotate(l.st.rot); ctx.scale(l.st.s, l.st.s); ctx.translate(0, capH / 2);
      const a0 = ctx.globalAlpha; ctx.globalAlpha = a0 * l.st.a;
      fn(l);
      ctx.globalAlpha = a0; ctx.restore();
    });
    ctx.lineJoin = 'round'; ctx.miterLimit = 2;
    if (o.shadow) each(l => {
      ctx.fillStyle = o.shadow.color; ctx.strokeStyle = o.shadow.color; ctx.lineWidth = o.outer ? o.outer.w : 0;
      ctx.translate(o.shadow.dx, o.shadow.dy);
      if (o.outer) ctx.strokeText(l.ch, -l.w / 2, 0);
      ctx.fillText(l.ch, -l.w / 2, 0);
    });
    if (o.outer) each(l => { ctx.strokeStyle = o.outer.color; ctx.lineWidth = o.outer.w; ctx.strokeText(l.ch, -l.w / 2, 0); });
    if (o.inner) each(l => { ctx.strokeStyle = o.inner.color; ctx.lineWidth = o.inner.w; ctx.strokeText(l.ch, -l.w / 2, 0); });
    const g = ctx.createLinearGradient(0, -capH, 0, 0);
    for (const [of, c] of o.fill) g.addColorStop(of, c);
    each(l => { ctx.fillStyle = g; ctx.fillText(l.ch, -l.w / 2, 0); });
    each(l => {
      if (l.st.flash <= 0) return;                            // flash frame: the letter is a white silhouette
      const a0 = ctx.globalAlpha; ctx.globalAlpha = a0 * l.st.flash;
      ctx.fillStyle = '#FFFFFF'; ctx.strokeStyle = '#FFFFFF'; ctx.lineWidth = o.inner ? o.inner.w : 4;
      ctx.strokeText(l.ch, -l.w / 2, 0); ctx.fillText(l.ch, -l.w / 2, 0);
      ctx.globalAlpha = a0;
    });
    ctx.restore();
    return { w: total, x0, capH };
  }
  function textWidth(ctx, str, font, size, track = 0) {
    ctx.save(); ctx.font = `${size}px '${font}'`;
    const w = ctx.measureText(str).width + track * (Array.from(str).length - 1);
    ctx.restore();
    return w;
  }
  // katakana from anime/kana.js (paths, em 1000) in the same layered style; k = size / 1000
  function kana(ctx, x, y, size, o, show = 1) {
    if (!G.KANA || show <= 0) return;
    ctx.save(); ctx.translate(x, y);
    if (o.rot) ctx.rotate(o.rot);
    const k = size / 1000, w = G.KANA.width * k;
    ctx.translate(o.align === 'center' ? -w / 2 : o.align === 'right' ? -w : 0, 0);
    ctx.scale(k, k);
    const paths = G.KANA.glyphs.slice(0, Math.ceil(show * G.KANA.glyphs.length - 1e-6)).map(g => new Path2D(g.d));
    ctx.lineJoin = 'round';
    if (o.shadow) { ctx.save(); ctx.translate(o.shadow.dx / k, o.shadow.dy / k); for (const p of paths) { ctx.fillStyle = o.shadow.color; ctx.fill(p); if (o.outer) { ctx.strokeStyle = o.shadow.color; ctx.lineWidth = o.outer.w / k; ctx.stroke(p); } } ctx.restore(); }
    if (o.outer) for (const p of paths) { ctx.strokeStyle = o.outer.color; ctx.lineWidth = o.outer.w / k; ctx.stroke(p); }
    if (o.inner) for (const p of paths) { ctx.strokeStyle = o.inner.color; ctx.lineWidth = o.inner.w / k; ctx.stroke(p); }
    for (const p of paths) { ctx.fillStyle = o.color || '#FFFFFF'; ctx.fill(p); }
    ctx.restore();
    return w;
  }

  // ---------------------------------------------------------------- compositing (撮影)
  // diffusion: the frame at 1/8 size, highlights above thr kept (soft knee), blurred, screened back with `amount`.
  // The small canvas is read every frame (willReadFrequently on IT only); a pure function of the frame's pixels.
  const DIF = {};
  function diffusion(ctx, W, H, o) {
    if (!o || o.amount <= 0) return;
    const w = Math.round(W / 8), h = Math.round(H / 8);
    if (!DIF.a || DIF.a.c.width !== w || DIF.a.c.height !== h) { DIF.a = canvas(w, h, true); DIF.b = canvas(w, h); DIF.m = canvas(W / 2, H / 2); }
    const m = DIF.m.x, a = DIF.a.x, b = DIF.b.x;
    m.imageSmoothingEnabled = true; m.imageSmoothingQuality = 'high';
    m.clearRect(0, 0, W / 2, H / 2); m.drawImage(ctx.canvas, 0, 0, W / 2, H / 2);     // two steps: an averaging downscale
    a.imageSmoothingEnabled = true; a.imageSmoothingQuality = 'high';
    a.clearRect(0, 0, w, h); a.drawImage(DIF.m.c, 0, 0, w, h);
    const im = a.getImageData(0, 0, w, h), d = im.data, thr = o.thr == null ? 0.7 : o.thr;
    for (let i = 0; i < d.length; i += 4) {
      const l = (d[i] * 0.299 + d[i + 1] * 0.587 + d[i + 2] * 0.114) / 255;
      const kk = K.clamp((l - thr) / (1 - thr));
      const q = kk * kk * (3 - 2 * kk);
      d[i] = d[i] * q; d[i + 1] = d[i + 1] * q; d[i + 2] = d[i + 2] * q;
    }
    a.putImageData(im, 0, 0);
    b.clearRect(0, 0, w, h); b.filter = `blur(${o.blur || 3}px)`; b.drawImage(DIF.a.c, 0, 0); b.filter = 'none';
    ctx.save(); ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.globalCompositeOperation = 'screen'; ctx.globalAlpha = o.amount;
    ctx.imageSmoothingEnabled = true; ctx.imageSmoothingQuality = 'high';
    ctx.drawImage(DIF.b.c, 0, 0, W, H);
    ctx.restore();
  }
  // para (パラ): a gradient laid over the finished cels in a blend mode — the light of the scene on the characters
  function para(ctx, W, H, o) {
    ctx.save(); ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.globalCompositeOperation = o.mode || 'soft-light'; ctx.globalAlpha = o.alpha == null ? 1 : o.alpha;
    const g = o.radial ? ctx.createRadialGradient(o.x0, o.y0, 0, o.x0, o.y0, o.r) : ctx.createLinearGradient(o.x0, o.y0, o.x1, o.y1);
    for (const [of, c] of o.stops) g.addColorStop(of, c);
    ctx.fillStyle = g; ctx.fillRect(0, 0, W, H);
    ctx.restore();
  }
  // a cached full-frame layer (characters are composited from a layer: silhouettes, tints)
  const LAYERS = {};
  function layer(name, W, H) {
    let l = LAYERS[name];
    if (!l || l.c.width !== W || l.c.height !== H) l = LAYERS[name] = canvas(W, H);
    l.x.setTransform(1, 0, 0, 1, 0, 0); l.x.globalCompositeOperation = 'source-over'; l.x.globalAlpha = 1;
    l.x.clearRect(0, 0, W, H);
    return l;
  }

  G.CEL = { INK, TAU, asPath, mv, canvas, rgba, mix, cel, band, stroke, line, ribbon, ellipsePath, sky, cloudSprite, drawCloud,
    speedLines, kira, flare, burstPath, logo, textWidth, kana, diffusion, para, layer };
})(window);
