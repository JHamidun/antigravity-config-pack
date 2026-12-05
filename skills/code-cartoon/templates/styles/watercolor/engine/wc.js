// wc.js — watercolor engine for code-cartoon (style test «Акварель», 05.10.2026).
// The frame is a window (camX, camY) into a paper SHEET (SW x SH px). Everything that lies ON the paper is a transparent
// medium and is composited physically (Beer–Lambert): every pigment has an optical density per RGB channel
// od = -ln(masstone / 255); a wash adds density d(x) * od to three per-pixel accumulators, pencil and ink from the line
// canvas are converted to optical density too (multiply over white), and the pixel is paper * shade * exp(-A).
// So glazes mix subtractively (ultramarine over gamboge = green), lines stay visible under washes, order does not matter.
//
// One wash = id + pigment mix + shape (polygons, sheet coords) + parameters; per pixel inside its bbox:
//   M  = raster of the shape (offset = paint bleeding past the pencil line)
//   S  = gauss(M, sigma)                      -> soft distance proxy, rounds corners like surface tension
//   C  = smoothstep(-ew, ew, S - 0.5 + grow + wobble * fbm)       -> organic, irregular edge (crisp when dry, soft when wet)
//   C *= 1 - smoothstep(R - fw, R + fw, arrival + J * fbm)         -> the wash SPREADS: noisy front, geodesic inside the shape
//   D  = d * C * (1 + turb * fbm_low) * gravity + rim * (C - gauss(C)) + front ring + blooms (cauliflowers)
//   per pigment: D * (1 + gran * (0.55 - paperHeight) * 2.4 + floc * speckle)   -> granulation sits in the paper valleys
// Static washes are cached by sp.key (their OD arrays), masks by shapeKey, arrival fields by id: a later frame only adds.
// Deterministic: noise tiles and paper come from K.rngOf seeds; no Math.random, no clocks.
(function (G) {
  'use strict';
  const K = G.K;
  const clamp01 = v => (v < 0 ? 0 : v > 1 ? 1 : v);
  const sstep = (a, b, v) => { let k = (v - a) / (b - a); k = k < 0 ? 0 : k > 1 ? 1 : k; return k * k * (3 - 2 * k); };
  const hex2rgb = h => { const n = parseInt(h.slice(1), 16); return [(n >> 16) & 255, (n >> 8) & 255, n & 255]; };

  // ---------- the palette: 5 pigments (masstone = full-strength wash on white at d = 1) ----------
  // gran = granulation (settles in paper valleys), floc = flocculation speckle. Ultramarine and burnt sienna granulate;
  // gamboge and rose are smooth staining pigments.
  const PIG = {
    ultra:   { name: 'Ultramarine Blue',  hex: '#2E4FA3', gran: 0.62, floc: 0.50 },
    sap:     { name: 'Sap Green',         hex: '#4E7F2A', gran: 0.24, floc: 0.14 },
    gamboge: { name: 'New Gamboge',       hex: '#F0A30A', gran: 0.05, floc: 0.00 },
    rose:    { name: 'Quinacridone Rose', hex: '#D23C6E', gran: 0.10, floc: 0.05 },
    sienna:  { name: 'Burnt Sienna',      hex: '#A9481F', gran: 0.46, floc: 0.32 },
  };
  let gi = 0;
  for (const k in PIG) { const p = PIG[k]; p.rgb = hex2rgb(p.hex); p.od = p.rgb.map(v => -Math.log(Math.max(v, 1) / 255)); p.gi = gi++; }

  // ---------- state ----------
  let W, H, SW, SH, camX = 0, camY = 0, paperRGB;
  let PH, PS, VIG;                 // sheet height 0..1, sheet shade (emboss), screen vignette
  let T_LO, T_MID, T_HI;           // 512x512 periodic fbm tiles, -1..1
  let Ar, Ag, Ab, Wm, CEL, CELB;   // per-frame screen buffers
  let outImg = null, rcv = null, rctx = null, tmpA = null, tmpB = null;
  const EXP = new Float32Array(4097), LN = new Float32Array(256);
  const cache = new Map(), shapeCache = new Map(), arrCache = new Map();
  let queue = [];
  const ST = { washes: 0, computed: 0, cached: 0, px: 0, msWash: 0, msComp: 0 };
  const NM = 511;

  function nz(T, x, y) {           // bilinear sample of a 512 periodic tile (negative coords wrap)
    const ix = Math.floor(x), iy = Math.floor(y), fx = x - ix, fy = y - iy;
    const x0 = ix & NM, y0 = iy & NM, x1 = (x0 + 1) & NM, y1 = (y0 + 1) & NM;
    const a = T[(y0 << 9) | x0], b = T[(y0 << 9) | x1], c = T[(y1 << 9) | x0], d = T[(y1 << 9) | x1];
    return a + (b - a) * fx + (c - a + (a - b - c + d) * fx) * fy;
  }

  // periodic value-noise fbm; base = lattice cells per tile side for the first octave
  function fbmTile(seed, base, octaves, pers = 0.5) {
    const S = 512, out = new Float32Array(S * S), r = K.rngOf('wc-noise', seed);
    let amp = 1;
    for (let o = 0; o < octaves; o++) {
      const L = base << o;
      if (L > S / 2) break;
      const lat = new Float32Array(L * L);
      for (let i = 0; i < L * L; i++) lat[i] = r() * 2 - 1;
      const cell = S / L;
      for (let y = 0; y < S; y++) {
        const fy = y / cell, iy = Math.floor(fy); let ty = fy - iy; ty = ty * ty * ty * (ty * (ty * 6 - 15) + 10);
        const y0 = (iy % L) * L, y1 = ((iy + 1) % L) * L;
        for (let x = 0; x < S; x++) {
          const fx = x / cell, ix = Math.floor(fx); let tx = fx - ix; tx = tx * tx * tx * (tx * (tx * 6 - 15) + 10);
          const x0 = ix % L, x1 = (ix + 1) % L;
          const a = lat[y0 + x0], b = lat[y0 + x1], c = lat[y1 + x0], d = lat[y1 + x1];
          out[y * S + x] += amp * (a + (b - a) * tx + (c - a + (a - b - c + d) * tx) * ty);
        }
      }
      amp *= pers;
    }
    let m = 1e-9; for (let i = 0; i < out.length; i++) m = Math.max(m, Math.abs(out[i]));
    for (let i = 0; i < out.length; i++) out[i] /= m;
    return out;
  }

  // cold-press paper height tile (periodic 1024): domain-warped Worley mounds ~12 px + fine tooth ~5 px + fbm grain,
  // softened (a cell pattern with hard creases reads as pebbled leather, not paper)
  function paperTile(seed) {
    const S = 1024, h = new Float32Array(S * S);
    const wxA = new Float32Array(S * S), wyA = new Float32Array(S * S);
    for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) {          // periodic warp (T_MID has period 512 -> x * 0.5)
      wxA[y * S + x] = nz(T_MID, x * 0.5 + 13, y * 0.5 + 71) * 4.0;
      wyA[y * S + x] = nz(T_MID, x * 0.5 + 211, y * 0.5 + 5) * 4.0;
    }
    const layer = (cells, amp, warpK) => {
      const c = S / cells, r = K.rngOf('wc-paper', seed, cells), n = cells * cells;
      const px = new Float32Array(n), py = new Float32Array(n), ph = new Float32Array(n);
      for (let i = 0; i < n; i++) { px[i] = r(); py[i] = r(); ph[i] = 0.45 + 0.55 * r(); }
      for (let y = 0; y < S; y++) {
        for (let x = 0; x < S; x++) {
          const xw = x + wxA[y * S + x] * warpK, yw = y + wyA[y * S + x] * warpK;
          const gx = Math.floor(xw / c), gy = Math.floor(yw / c);
          let best = 1e18, bh = 0;
          for (let dy = -1; dy <= 1; dy++) {
            const cy = gy + dy, wy = ((cy % cells) + cells) % cells;
            for (let dx = -1; dx <= 1; dx++) {
              const cx = gx + dx, wx = ((cx % cells) + cells) % cells, ci = wy * cells + wx;
              const fx = (cx + px[ci]) * c - xw, fy = (cy + py[ci]) * c - yw, d2 = fx * fx + fy * fy;
              if (d2 < best) { best = d2; bh = ph[ci]; }
            }
          }
          const d2n = best / (c * c);
          const v = Math.max(0, 1 - d2n / 0.85);                    // paraboloid mound, soft top
          h[y * S + x] += amp * bh * v;
        }
      }
    };
    layer(86, 1.0, 1.0);         // mounds ~11.9 px
    layer(205, 0.42, 0.5);       // fine tooth ~5 px
    const r = K.rngOf('wc-grain', seed);
    for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) h[y * S + x] += 0.28 * nz(T_HI, x * 0.5 + 7, y * 0.5 + 3) + (r() - 0.5) * 0.06;
    // soften: one 3x3 pass (periodic)
    const g = new Float32Array(S * S);
    for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) {
      let s = 0;
      for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) s += h[((y + dy) & 1023) * S + ((x + dx) & 1023)] * (dx && dy ? 1 : dx || dy ? 2 : 4);
      g[y * S + x] = s / 16;
    }
    let lo = 1e9, hi = -1e9; for (let i = 0; i < g.length; i++) { lo = Math.min(lo, g[i]); hi = Math.max(hi, g[i]); }
    for (let i = 0; i < g.length; i++) g[i] = (g[i] - lo) / (hi - lo);
    return g;
  }

  // ---------- separable gaussian (3 box passes, zero padding) ----------
  function boxW(sigma) {
    const n = 3, wIdeal = Math.sqrt((12 * sigma * sigma / n) + 1);
    let wl = Math.floor(wIdeal); if (wl % 2 === 0) wl--;
    const wu = wl + 2, m = Math.round((12 * sigma * sigma - n * wl * wl - 4 * n * wl - 3 * n) / (-4 * wl - 4));
    return [0, 1, 2].map(i => ((i < m ? wl : wu) - 1) / 2);
  }
  function boxH(src, dst, w, h, r) {
    const inv = 1 / (2 * r + 1);
    for (let y = 0; y < h; y++) {
      const o = y * w; let acc = 0;
      const lim = Math.min(r, w);
      for (let x = 0; x < lim; x++) acc += src[o + x];
      for (let x = 0; x < w; x++) {
        const a = x + r; if (a < w) acc += src[o + a];
        const s = x - r - 1; if (s >= 0) acc -= src[o + s];
        dst[o + x] = acc * inv;
      }
    }
  }
  function boxV(src, dst, w, h, r) {
    const inv = 1 / (2 * r + 1);
    for (let x = 0; x < w; x++) {
      let acc = 0;
      const lim = Math.min(r, h);
      for (let y = 0; y < lim; y++) acc += src[y * w + x];
      for (let y = 0; y < h; y++) {
        const a = y + r; if (a < h) acc += src[a * w + x];
        const s = y - r - 1; if (s >= 0) acc -= src[s * w + x];
        dst[y * w + x] = acc * inv;
      }
    }
  }
  function ensureTmp(n) {
    if (!tmpA || tmpA.length < n) { tmpA = new Float32Array(Math.ceil(n * 1.25)); tmpB = new Float32Array(Math.ceil(n * 1.25)); }
  }
  // returns a NEW Float32Array with the blurred copy
  function gauss(src, w, h, sigma) {
    const n = w * h, out = new Float32Array(n);
    if (sigma < 0.4) { out.set(src.subarray(0, n)); return out; }
    ensureTmp(n);
    const rs = boxW(sigma).map(v => Math.max(0, Math.round(v)));
    const a = tmpA.subarray(0, n), b = tmpB.subarray(0, n);
    a.set(src.subarray(0, n));
    for (const r of rs) { if (!r) continue; boxH(a, b, w, h, r); boxV(b, a, w, h, r); }
    out.set(a);
    return out;
  }

  // ---------- init ----------
  function init(o) {
    W = o.W; H = o.H; SW = o.SW || W; SH = o.SH || H;
    paperRGB = hex2rgb(o.paper || '#F6F0E1');
    const t0 = performance.now();
    T_LO = fbmTile(1, 4, 5, 0.52);     // first octave cell 128 tile px
    T_MID = fbmTile(2, 16, 5, 0.55);   // cell 32
    T_HI = fbmTile(3, 64, 3, 0.6);     // cell 8
    const tile = paperTile(7);
    PH = new Float32Array(SW * SH); PS = new Float32Array(SW * SH);
    for (let y = 0; y < SH; y++) {
      const ty = (y & 1023) << 10;
      for (let x = 0; x < SW; x++) PH[y * SW + x] = tile[ty | (x & 1023)];
    }
    // shade: emboss lit from the top-left + ambient occlusion in the valleys + slow mottling of the sheet
    const ke = o.emboss == null ? 0.10 : o.emboss, kao = o.ao == null ? 0.04 : o.ao;
    for (let y = 0; y < SH; y++) {
      const ym = Math.max(0, y - 1), yp = Math.min(SH - 1, y + 1);
      for (let x = 0; x < SW; x++) {
        const xm = Math.max(0, x - 1), xp = Math.min(SW - 1, x + 1);
        const gx = PH[y * SW + xp] - PH[y * SW + xm], gy = PH[yp * SW + x] - PH[ym * SW + x];
        const mott = nz(T_LO, x * 0.11 + 31, y * 0.11 + 57);
        PS[y * SW + x] = 1 + ke * (gx + gy) + kao * (PH[y * SW + x] - 0.6) + 0.012 * mott;
      }
    }
    VIG = new Float32Array(W * H);
    const R0 = Math.hypot(W / 2, H / 2);
    for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
      const r = Math.hypot((x - W / 2) * 0.92, y - H / 2) / R0;
      VIG[y * W + x] = 1 - 0.07 * sstep(0.5, 1.12, r);
    }
    for (let i = 0; i <= 4096; i++) EXP[i] = Math.exp(-i / 512);
    for (let i = 0; i < 256; i++) LN[i] = -Math.log(Math.max(i, 0.5) / 255);
    Ar = new Float32Array(W * H); Ag = new Float32Array(W * H); Ab = new Float32Array(W * H);
    Wm = new Float32Array(W * H); CEL = new Float32Array(W * H); CELB = new Float32Array(W * H);
    rcv = document.createElement('canvas'); rcv.width = 1024; rcv.height = 1024;
    rctx = rcv.getContext('2d', { willReadFrequently: true });
    ST.msInit = Math.round(performance.now() - t0);
  }

  let celUsed = false;
  function frame(cx, cy) {
    camX = Math.round(cx); camY = Math.round(cy);
    Ar.fill(0); Ag.fill(0); Ab.fill(0); Wm.fill(0);
    if (celUsed) { CEL.fill(0); CELB.fill(0); celUsed = false; }
    queue = [];
    ST.washes = ST.computed = ST.cached = ST.px = 0; ST.msWash = ST.msComp = 0;
  }

  // ---------- shapes ----------
  function polyBBox(polys) {
    let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
    for (const P of polys) for (const p of P) { if (p[0] < x0) x0 = p[0]; if (p[1] < y0) y0 = p[1]; if (p[0] > x1) x1 = p[0]; if (p[1] > y1) y1 = p[1]; }
    return { x0, y0, x1, y1 };
  }
  function addPoly(path, P) { path.moveTo(P[0][0], P[0][1]); for (let i = 1; i < P.length; i++) path.lineTo(P[i][0], P[i][1]); path.closePath(); }
  function ensureRaster(w, h) {
    if (rcv.width < w || rcv.height < h) {
      rcv.width = Math.max(rcv.width, Math.ceil(w / 256) * 256); rcv.height = Math.max(rcv.height, Math.ceil(h / 256) * 256);
      rctx = rcv.getContext('2d', { willReadFrequently: true });
    }
  }
  function raster(sp, bb) {
    const skey = sp.shapeKey ? sp.shapeKey + '|' + bb.x + ',' + bb.y + ',' + bb.w + ',' + bb.h : null;
    if (skey && shapeCache.has(skey)) return shapeCache.get(skey);
    ensureRaster(bb.w, bb.h);
    const c = rctx;
    c.setTransform(1, 0, 0, 1, 0, 0); c.globalCompositeOperation = 'source-over'; c.globalAlpha = 1;
    c.clearRect(0, 0, bb.w, bb.h);
    const off = sp.offset || [0, 0];
    c.translate(-bb.x + off[0], -bb.y + off[1]);
    c.fillStyle = '#fff';
    if (sp.draw) sp.draw(c);
    else { const p = new Path2D(); for (const P of sp.polys) addPoly(p, P); c.fill(p, sp.rule || 'nonzero'); }
    if (sp.holes && sp.holes.length) {
      c.globalCompositeOperation = 'destination-out';
      const p = new Path2D(); for (const P of sp.holes) addPoly(p, P); c.fill(p, 'nonzero');
      c.globalCompositeOperation = 'source-over';
    }
    if (sp.holesDraw) { c.globalCompositeOperation = 'destination-out'; sp.holesDraw(c); c.globalCompositeOperation = 'source-over'; }
    if (sp.clipPolys) {                          // keep only what is inside these (a charge of color inside a letter)
      c.globalCompositeOperation = 'destination-in';
      const p = new Path2D(); for (const P of sp.clipPolys) addPoly(p, P); c.fill(p, 'nonzero');
      c.globalCompositeOperation = 'source-over';
    }
    c.setTransform(1, 0, 0, 1, 0, 0);
    const data = c.getImageData(0, 0, bb.w, bb.h).data, M = new Float32Array(bb.w * bb.h);
    for (let k = 0, q = 3; k < M.length; k++, q += 4) M[k] = data[q] / 255;
    if (skey) shapeCache.set(skey, M);
    return M;
  }

  // ---------- arrival fields (when the spreading water reaches a pixel), px ----------
  function arrival(sp, bb, M) {
    const rv = sp.reveal, key = 'arr|' + (rv.key || sp.id) + '|' + bb.x + ',' + bb.y + ',' + bb.w + ',' + bb.h;
    if (arrCache.has(key)) return arrCache.get(key);
    const n = bb.w * bb.h, F = new Float32Array(n);
    if (rv.type === 'radial') {                  // from a point; ax = stretch factor to the left (slower < 1 < faster)
      const axL = rv.axL || 1, axR = rv.axR || 1, ay = rv.ay || 1;
      for (let j = 0; j < bb.h; j++) {
        const dy = (bb.y + j - rv.cy) / ay;
        for (let i = 0; i < bb.w; i++) {
          const dx = bb.x + i - rv.cx;
          F[j * bb.w + i] = Math.hypot(dx / (dx < 0 ? axL : axR), dy);
        }
      }
    } else if (rv.type === 'lin') {              // a brush stroke: along a direction from a start line
      const [ux, uy] = rv.dir, x0 = rv.x0, y0 = rv.y0;
      for (let j = 0; j < bb.h; j++) for (let i = 0; i < bb.w; i++) F[j * bb.w + i] = (bb.x + i - x0) * ux + (bb.y + j - y0) * uy;
    } else {                                     // geodesic inside the (dilated) shape, Dial's algorithm on a 1/4 grid
      const s = 4, gw = Math.ceil(bb.w / s), gh = Math.ceil(bb.h / s), g = new Uint8Array(gw * gh);
      for (let j = 0; j < bb.h; j++) for (let i = 0; i < bb.w; i++) if (M[j * bb.w + i] > 0.12) g[((j / s) | 0) * gw + ((i / s) | 0)] = 1;
      for (let pass = 0; pass < 2; pass++) {     // dilate 2 cells: thin joints stay connected, bleeding edges get a time
        const g2 = g.slice();
        for (let y = 0; y < gh; y++) for (let x = 0; x < gw; x++) {
          if (g[y * gw + x]) continue;
          let on = 0;
          for (let dy = -1; dy <= 1 && !on; dy++) for (let dx = -1; dx <= 1; dx++) {
            const xx = x + dx, yy = y + dy;
            if (xx >= 0 && yy >= 0 && xx < gw && yy < gh && g[yy * gw + xx]) { on = 1; break; }
          }
          if (on) g2[y * gw + x] = 1;
        }
        g.set(g2);
      }
      const INF = 1 << 30, d = new Int32Array(gw * gh).fill(INF), buckets = [[], [], [], [], [], [], [], []];
      let live = 0;
      for (const [sx, sy] of rv.seeds) {
        let cx = Math.max(0, Math.min(gw - 1, Math.floor((sx - bb.x) / s))), cy = Math.max(0, Math.min(gh - 1, Math.floor((sy - bb.y) / s)));
        if (!g[cy * gw + cx]) {                  // snap to the nearest cell inside
          let best = 1e9, bx = cx, by = cy;
          for (let y = 0; y < gh; y++) for (let x = 0; x < gw; x++) if (g[y * gw + x]) { const q = (x - cx) ** 2 + (y - cy) ** 2; if (q < best) { best = q; bx = x; by = y; } }
          cx = bx; cy = by;
        }
        const c = cy * gw + cx;
        if (d[c] !== 0) { d[c] = 0; buckets[0].push(c); live++; }
      }
      let cur = 0, maxd = 0;
      while (live > 0) {
        const b = buckets[cur & 7];
        if (!b.length) { cur++; continue; }
        const c = b.pop(); live--;
        if (d[c] !== cur) continue;
        maxd = cur;
        const x = c % gw, y = (c / gw) | 0;
        for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
          if (!dx && !dy) continue;
          const xx = x + dx, yy = y + dy;
          if (xx < 0 || yy < 0 || xx >= gw || yy >= gh) continue;
          const nb = yy * gw + xx;
          if (!g[nb]) continue;
          const nd = cur + (dx && dy ? 7 : 5);
          if (nd < d[nb]) { d[nb] = nd; buckets[nd & 7].push(nb); live++; }
        }
      }
      const df = new Float32Array(gw * gh);
      for (let i = 0; i < df.length; i++) df[i] = (d[i] >= INF ? maxd + 10 : d[i]) * s / 5;
      for (let j = 0; j < bb.h; j++) {
        const fy = Math.min(gh - 1.001, Math.max(0, j / s - 0.5)), y0 = fy | 0, ty = fy - y0;
        for (let i = 0; i < bb.w; i++) {
          const fx = Math.min(gw - 1.001, Math.max(0, i / s - 0.5)), x0 = fx | 0, tx = fx - x0;
          const a = df[y0 * gw + x0], b = df[y0 * gw + x0 + 1], c = df[(y0 + 1) * gw + x0], e = df[(y0 + 1) * gw + x0 + 1];
          F[j * bb.w + i] = a + (b - a) * tx + (c - a + (a - b - c + e) * tx) * ty;
        }
      }
      F.maxd = maxd * s / 5;
    }
    arrCache.set(key, F);
    return F;
  }
  function arrivalMax(sp) {   // largest geodesic arrival of a wash (px) — to know when its spread is complete
    for (const [k, F] of arrCache) if (k.startsWith('arr|' + ((sp.reveal && sp.reveal.key) || sp.id) + '|')) return F.maxd || 0;
    return null;
  }

  function mixOf(pig) {
    const out = [];
    for (const [k, w] of pig) {
      const p = PIG[k];
      if (!p) throw new Error('unknown pigment ' + k);
      out.push({ od: p.od, w, gran: p.gran, floc: p.floc, gi: p.gi });
    }
    return out;
  }

  // ---------- one wash ----------
  // sp: id, pig [[key, weight]], d, polys | draw, holes, offset [dx,dy], grow px, wobble px, wobScale px, soft 0..1,
  //     sigma, edgeW px, reveal {type 'geo'|'radial'|'lin', seeds | cx,cy | dir,x0,y0, R, J, fw, front, key},
  //     dry 0..1, rim, rimW px, turb, turbScale px, grav [ux, uy, amount], gran (x pigment granulation), blooms [{x,y,r,amp,push,rim}],
  //     boil (seed for edge/turbulence noise), wetDark, layer 'bg' (masked by the hero cel), key (cache when static),
  //     depl (depletion just inside the rim), alpha (overall multiplier)
  function computeWash(sp, bb) {
    const t0 = performance.now();
    const w = bb.w, h = bb.h, n = w * h;
    const soft = sp.soft || 0, dry = sp.dry == null ? 1 : sp.dry, wet = 1 - dry;
    const sig = sp.sigma != null ? sp.sigma : 2.6 + 6.5 * soft;
    const M = raster(sp, bb);
    const S = gauss(M, w, h, sig);
    const k25 = 1 / (2.5 * sig);
    const grow = (sp.grow || 0) * k25, wob = (sp.wobble == null ? 3.5 : sp.wobble) * k25;
    const ew = Math.max(0.5, sp.edgeW == null ? 0.9 + 6 * soft : sp.edgeW) * k25;
    const seed = K.hash(sp.nid || sp.id, sp.boil == null ? 0 : sp.boil);
    const ox = (seed & 1023) * 0.731, oy = ((seed >>> 10) & 1023) * 0.613, ox2 = ((seed >>> 20) & 1023) * 0.37 + 100;
    const sseed = K.hash(sp.id);   // turbulence stays put (paper-anchored) unless boil shifts it a little
    const tx0 = (sseed & 1023) * 0.47 + (sp.boil == null ? 0 : (seed & 7) * 0.6), ty0 = ((sseed >>> 10) & 1023) * 0.53;
    const fw = 32 / (sp.wobScale || 20), fj = 32 / ((sp.reveal && sp.reveal.jScale) || 46), ft = 128 / (sp.turbScale || 170);
    const rv = sp.reveal || null;
    const AR = rv ? arrival(sp, bb, M) : null;
    const db = sp.dryBrush || null;              // {x0, y0, ux, uy, len, from, amt, edge}
    const C = new Float32Array(n);
    const FR = rv && rv.front ? new Float32Array(n) : null;
    const R = rv ? rv.R : 0, J = rv ? (rv.J == null ? 18 : rv.J) : 0, frw = rv ? (rv.fw || 5) : 1, fwr = rv ? (rv.fwr || 7) : 1;
    const J2 = rv ? (rv.J2 || 0) : 0, fj2 = 128 / ((rv && rv.j2Scale) || 260);
    let any = false;
    for (let j = 0; j < h; j++) {
      const sy = bb.y + j;
      for (let i = 0; i < w; i++) {
        const k = j * w + i, sx = bb.x + i, sv = S[k];
        if (sv < 0.004) { C[k] = 0; continue; }
        const fall = sv < 0.22 ? sv / 0.22 : sv > 0.78 ? (1 - sv) / 0.22 : 1;     // wobble only near the edge: no islands
        const s = sv - 0.5 + grow + wob * fall * nz(T_MID, sx * fw + ox, sy * fw + oy);
        let c = s <= -ew ? 0 : s >= ew ? 1 : sstep(-ew, ew, s);
        if (db && c > 0) {   // dry brush: toward the end of a stroke (and along its sides) the brush skips the paper peaks
          const u = ((sx - db.x0) * db.ux + (sy - db.y0) * db.uy) / db.len;
          const thr = 1.3 - db.amt * sstep(db.from, 1, u) - (db.edge || 0) * (1 - sstep(0.5, 0.9, sv));
          const hh = PH[sy * SW + sx];
          if (hh > thr - 0.07) c *= 1 - sstep(thr - 0.07, thr + 0.07, hh);
        }
        if (c > 0 && AR) {
          let a = AR[k] + J * nz(T_MID, sx * fj + ox2, sy * fj + oy);
          if (J2) a += J2 * nz(T_LO, sx * fj2 + oy, sy * fj2 + ox2);   // big lobes of the front (a flood is not a circle)
          const v = a <= R - frw ? 1 : a >= R + frw ? 0 : 1 - sstep(R - frw, R + frw, a);
          if (FR && v > 0) { const q = (a - R) / fwr; FR[k] = Math.exp(-q * q) * c; }
          c *= v;
        }
        C[k] = c;
        if (c > 0) any = true;
      }
    }
    const res = { bb, odR: null, odG: null, odB: null, wetA: null, layer: sp.layer };
    if (!any) { ST.msWash += performance.now() - t0; return res; }
    if (sp.clipAfter) {                          // hard limit AFTER the soft edge: a charge stays inside its (wet) letter
      const CM = raster({ polys: sp.clipAfter, offset: sp.offset, shapeKey: sp.clipKey }, bb);
      for (let k = 0; k < n; k++) C[k] *= CM[k];
    }
    const rimW = sp.rimW || 2.6;
    const B = gauss(C, w, h, rimW);                                  // narrow: the crisp dark line at the edge
    const Bw = (sp.depl || sp.rim2) ? gauss(C, w, h, rimW * 3.4) : null;   // wide: depletion inside / broad darkening
    const d0 = (sp.d == null ? 0.6 : sp.d) * (sp.alpha == null ? 1 : sp.alpha);
    const rimAmt = (sp.rim == null ? 0.9 : sp.rim) * (0.2 + 0.8 * dry);
    const rim2 = (sp.rim2 || 0) * (0.2 + 0.8 * dry), depl = (sp.depl || 0) * dry;
    const turb = sp.turb == null ? 0.22 : sp.turb;
    const grav = sp.grav || null, frontAmt = rv && rv.front ? rv.front : 0;
    const gx = grav ? grav[0] : 0, gy = grav ? grav[1] : 0, ga = grav ? grav[2] : 0;
    const gcx = bb.x + w / 2, gcy = bb.y + h / 2, gden = grav ? Math.max(1, Math.abs(gx) * w / 2 + Math.abs(gy) * h / 2) : 1;
    const wetDark = 1 + (sp.wetDark == null ? 0.16 : sp.wetDark) * wet - 0.08 * dry;   // wet paint is darker; dries lighter
    const gmul = sp.gran == null ? 1 : sp.gran;
    const comps = mixOf(sp.pig);
    const blooms = sp.blooms || [];
    const odR = new Float32Array(n), odG = new Float32Array(n), odB = new Float32Array(n);
    const wetA = wet > 0.004 ? new Float32Array(n) : null;
    for (let j = 0; j < h; j++) {
      const sy = bb.y + j, prow = sy * SW;
      for (let i = 0; i < w; i++) {
        const k = j * w + i, c = C[k];
        const fr = FR ? FR[k] : 0;
        if (c < 0.003 && fr < 0.003) continue;
        const sx = bb.x + i;
        const tn = nz(T_LO, sx * ft + tx0, sy * ft + ty0) * 0.65 + nz(T_LO, sx * ft * 2.7 + ty0, sy * ft * 2.7 + tx0) * 0.35;
        let D = d0 * c * (1 + turb * tn);
        if (ga) D *= 1 + ga * (((sx - gcx) * gx + (sy - gcy) * gy) / gden);
        let rim = c - B[k];
        if (rim > 0) {                       // edge darkening, stronger where more pigment pooled (patchy along the edge)
          rim *= 2; if (rim > 1) rim = 1;
          const pool = 0.62 + 0.55 * nz(T_MID, sx * 0.55 + tx0, sy * 0.55 + ty0);
          D += d0 * rimAmt * rim * rim * pool;
        }
        if (Bw) {
          const dw = c - Bw[k];
          if (rim2 && dw > 0) D += d0 * rim2 * Math.min(1, dw * 2) * c;
          if (depl) { const dp = Bw[k] - B[k]; if (dp > 0) D -= d0 * depl * Math.min(1, dp * 3) * c; }
        }
        if (fr > 0) D += d0 * frontAmt * fr * wet;
        for (let b = 0; b < blooms.length; b++) {
          const bl = blooms[b];
          if (bl.r <= 0.5) continue;
          const dx = sx - bl.x, dy = sy - bl.y, lim = bl.r * 1.9 + 6;
          if (dx > lim || dx < -lim || dy > lim || dy < -lim) continue;
          const sc = 32 / Math.max(6, bl.r * 0.5);
          const n1 = nz(T_MID, sx * sc + 17 * b + 3, sy * sc + 41 * b);
          const n2 = nz(T_HI, sx * 0.72 + 9 * b, sy * 0.72 + 23 * b), ridge = 1 - Math.abs(n2) * 2;
          const dist = Math.sqrt(dx * dx + dy * dy) + bl.r * (bl.amp == null ? 0.34 : bl.amp) * (0.84 * n1 + 0.16 * ridge);
          const u = dist / bl.r;
          if (u < 1) {                                               // pale inside, slowly darker toward the edge
            const push = bl.push == null ? 0.55 : bl.push;
            D *= 1 - push * (1 - 0.55 * u * u);
          } else if (u < 1.35) { const e = (u - 1.08) / 0.12; D *= 1 + 0.22 * Math.exp(-e * e); }   // the pushed pigment just outside
          const q = dist - bl.r, wq = q < 0 ? (bl.wIn || 1.7) : (bl.wOut || 4.2);
          D += d0 * (bl.rim == null ? 1.25 : bl.rim) * Math.exp(-(q / wq) * (q / wq)) * c;
        }
        if (D <= 0) continue;
        D *= wetDark;
        const hh = PH[prow + sx];
        const gmod = 0.65 + 0.35 * nz(T_LO, sx * 0.9 + 77, sy * 0.9 + 19);   // granulation is patchy, not uniform
        let r = 0, g = 0, bl = 0;
        for (let m = 0; m < comps.length; m++) {
          const cp = comps[m];
          // valleys of the paper hold pigment + an independent fine grain (pigment particles), so the texture is not
          // just the paper's cell network
          const fine = nz(T_HI, sx * 0.83 + cp.gi * 31, sy * 0.83 + cp.gi * 17);
          let gr = 1 + cp.gran * gmul * gmod * ((0.5 - hh) * 1.15 + fine * 0.55);
          if (cp.floc > 0) { const sp2 = nz(T_HI, sx * 1.6 + cp.gi * 97, sy * 1.6 + cp.gi * 53) - 0.3; if (sp2 > 0) gr += cp.floc * gmul * gmod * sp2 * 1.4; }
          if (gr < 0) gr = 0;
          const dd = D * cp.w * gr;
          r += dd * cp.od[0]; g += dd * cp.od[1]; bl += dd * cp.od[2];
        }
        odR[k] = r; odG[k] = g; odB[k] = bl;
        if (wetA) wetA[k] = wet * c;
      }
    }
    res.odR = odR; res.odG = odG; res.odB = odB; res.wetA = wetA;
    ST.px += n; ST.computed++;
    ST.msWash += performance.now() - t0;
    return res;
  }

  function bboxFor(sp) {
    let bx;
    if (sp.bbox) bx = { x0: sp.bbox[0], y0: sp.bbox[1], x1: sp.bbox[0] + sp.bbox[2], y1: sp.bbox[1] + sp.bbox[3] };
    else bx = polyBBox(sp.polys);
    // the margin uses the LARGEST softness the wash will have (softMax), so its bbox — and with it the cached mask and
    // arrival field — stays the same while it dries from soft to crisp
    const soft = Math.max(sp.soft || 0, sp.softMax || 0), sig = sp.sigma != null ? sp.sigma : 2.6 + 6.5 * soft;
    const off = sp.offset || [0, 0];
    const m = Math.ceil(sig * 3 + (sp.wobble == null ? 3.5 : sp.wobble) * 2 + Math.max(0, sp.grow || 0) + (sp.rimW || 4.5) * 2 + 6);
    const x0 = Math.max(0, Math.floor(bx.x0 + Math.min(0, off[0]) - m)), y0 = Math.max(0, Math.floor(bx.y0 + Math.min(0, off[1]) - m));
    const x1 = Math.min(SW, Math.ceil(bx.x1 + Math.max(0, off[0]) + m)), y1 = Math.min(SH, Math.ceil(bx.y1 + Math.max(0, off[1]) + m));
    return { x: x0, y: y0, w: Math.max(1, x1 - x0), h: Math.max(1, y1 - y0) };
  }

  function accumulate(res) {
    if (!res.odR) return;
    const bb = res.bb;
    const x0 = Math.max(bb.x, camX), x1 = Math.min(bb.x + bb.w, camX + W);
    const y0 = Math.max(bb.y, camY), y1 = Math.min(bb.y + bb.h, camY + H);
    if (x0 >= x1 || y0 >= y1) return;
    const masked = res.layer === 'bg' && celUsed;
    for (let sy = y0; sy < y1; sy++) {
      let k = (sy - bb.y) * bb.w + (x0 - bb.x), o = (sy - camY) * W + (x0 - camX);
      for (let sx = x0; sx < x1; sx++, k++, o++) {
        let m = 1;
        if (masked) {
          const c = CEL[o];
          if (c > 0 || CELB[o] > 0) { let e = (CELB[o] - c) * 2.2; e = e < 0 ? 0 : e > 1 ? 1 : e; m = (1 - c) * (1 + 0.9 * e); }
        }
        Ar[o] += res.odR[k] * m; Ag[o] += res.odG[k] * m; Ab[o] += res.odB[k] * m;
        if (res.wetA) { const v = res.wetA[k] * (m > 1 ? 1 : m); if (v > Wm[o]) Wm[o] = v; }
      }
    }
  }

  function visible(bb) { return !(bb.x >= camX + W || bb.x + bb.w <= camX || bb.y >= camY + H || bb.y + bb.h <= camY); }

  // queue a wash (computed in compose, after the cel mask of this frame is known)
  function wash(sp) { queue.push(sp); }

  // the hero cel: background washes (layer 'bg') are cleared under it, with a thin irregular paper gap + painted-around rim
  function cel(polys, o = {}) {
    if (!polys.length) return;
    const gap = o.gap == null ? 6 : o.gap;
    const bx = polyBBox(polys), m = Math.ceil(gap * 3 + 12);
    const bb = { x: Math.max(0, Math.floor(bx.x0 - m)), y: Math.max(0, Math.floor(bx.y0 - m)) };
    bb.w = Math.min(SW, Math.ceil(bx.x1 + m)) - bb.x; bb.h = Math.min(SH, Math.ceil(bx.y1 + m)) - bb.y;
    const M = raster({ polys }, bb);
    const S = gauss(M, bb.w, bb.h, Math.max(1, gap * 0.6));
    const seed = K.hash(o.id || 'cel', o.boil || 0), ox = (seed & 1023) * 0.71, oy = ((seed >>> 10) & 1023) * 0.37;
    const Cm = new Float32Array(bb.w * bb.h);
    for (let j = 0; j < bb.h; j++) for (let i = 0; i < bb.w; i++) {
      const k = j * bb.w + i, s = S[k] - 0.16 + 0.07 * nz(T_MID, (bb.x + i) * 1.2 + ox, (bb.y + j) * 1.2 + oy);
      Cm[k] = sstep(-0.03, 0.03, s);
    }
    const Bm = gauss(Cm, bb.w, bb.h, 3.2);
    const x0 = Math.max(bb.x, camX), x1 = Math.min(bb.x + bb.w, camX + W), y0 = Math.max(bb.y, camY), y1 = Math.min(bb.y + bb.h, camY + H);
    for (let sy = y0; sy < y1; sy++) for (let sx = x0; sx < x1; sx++) {
      const k = (sy - bb.y) * bb.w + (sx - bb.x), q = (sy - camY) * W + (sx - camX);
      if (Cm[k] > CEL[q]) CEL[q] = Cm[k];
      if (Bm[k] > CELB[q]) CELB[q] = Bm[k];
    }
    celUsed = true;
  }

  // compute queued washes, convert the line canvas, composite into ctx
  function compose(ctx, lineCv, o = {}) {
    const tW = performance.now();
    for (const sp of queue) {
      const bb = bboxFor(sp);
      ST.washes++;
      let res = sp.key ? cache.get(sp.key) : null;
      if (res) ST.cached++;
      else {
        if (!visible(bb)) continue;
        res = computeWash(sp, bb);
        if (sp.key) cache.set(sp.key, res);
      }
      res.layer = sp.layer;
      accumulate(res);
    }
    queue = [];
    ST.msWash = Math.round(performance.now() - tW);
    const t0 = performance.now();
    const L = lineCv.getContext('2d').getImageData(0, 0, W, H).data;
    if (!outImg) outImg = ctx.createImageData(W, H);
    const out = outImg.data, pr = paperRGB[0], pg = paperRGB[1], pb = paperRGB[2];
    const sheen = o.sheen == null ? 1 : o.sheen;
    for (let y = 0; y < H; y++) {
      const srow = (y + camY) * SW + camX, row = y * W;
      for (let x = 0; x < W; x++) {
        const i = row + x, q = i << 2;
        let ar = Ar[i], ag = Ag[i], ab = Ab[i];
        const a = L[q + 3];
        if (a) {
          ar += LN[255 - ((a * (255 - L[q])) / 255 | 0)];
          ag += LN[255 - ((a * (255 - L[q + 1])) / 255 | 0)];
          ab += LN[255 - ((a * (255 - L[q + 2])) / 255 | 0)];
        }
        const sh = PS[srow + x] * VIG[i];
        let gl = 0;
        const wt = Wm[i];
        if (wt > 0.003) {
          ar += wt * 0.055; ag += wt * 0.05; ab += wt * 0.04;          // wet paper is darker
          const e = PS[srow + x] - 1.0;
          gl = sheen * wt * (5 + (e > 0.012 ? (e - 0.012) * (e - 0.012) * 26000 : 0));   // glossy glints on the tooth
        }
        out[q] = pr * sh * EXP[ar < 7.99 ? (ar * 512) | 0 : 4095] + gl;
        out[q + 1] = pg * sh * EXP[ag < 7.99 ? (ag * 512) | 0 : 4095] + gl;
        out[q + 2] = pb * sh * EXP[ab < 7.99 ? (ab * 512) | 0 : 4095] + gl * 1.02;
        out[q + 3] = 255;
      }
    }
    ctx.putImageData(outImg, 0, 0);
    ST.msComp = Math.round(performance.now() - t0);
  }

  function stats() { return Object.assign({}, ST, { cacheN: cache.size, shapeN: shapeCache.size, arrN: arrCache.size }); }
  // compute (and cache) the arrival field of a wash up front, in SETUP: returns the largest arrival distance, px.
  // Scenes need it to time a spread; reading it lazily from the cache would make frames depend on render order.
  function prepArrival(sp) { const bb = bboxFor(sp); const F = arrival(sp, bb, raster(sp, bb)); return F.maxd != null ? F.maxd : null; }
  function paperAt(x, y) { return PH[Math.max(0, Math.min(SH - 1, y | 0)) * SW + Math.max(0, Math.min(SW - 1, x | 0))]; }

  G.WC = { PIG, init, frame, wash, cel, compose, stats, gauss, raster, arrivalMax, prepArrival, paperAt, nz: (which, x, y) => nz(which === 'lo' ? T_LO : which === 'hi' ? T_HI : T_MID, x, y),
    get cam() { return [camX, camY]; }, sstep, clamp01 };
})(window);
