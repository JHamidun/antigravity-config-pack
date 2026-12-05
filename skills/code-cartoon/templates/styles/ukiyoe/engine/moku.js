// moku.js — a woodblock print (mokuhanga, ukiyo-e) in code.
//
// The frame is a sheet of washi printed from carved blocks. Scenes never paint colour: they cut BLOCKS.
//   * a block = one pigment of one layer: a canvas whose alpha is the ink density (0..1). Bokashi = a density gradient,
//     a carved key line = a filled ribbon, a flat colour area = a filled path;
//   * layers in depth order (top first): what a layer knocks out (MK.knock — the block was carved away there = paper)
//     hides every layer below it; inside a layer the painter's order holds (a knock erases what the layer drew before);
//   * the composite is per pixel and subtractive: paper x PRODUCT over blocks of (1 - density x (1 - pigment)), so
//     overprints mix like water-based pigment on paper (Prussian blue over ochre = olive), order does not matter;
//   * every block carries the texture of its plank: wood grain (rings along the plank), goma-zuri speckle (sesame dots
//     where the baren pressed lightly) and uneven inking; the texture belongs to the block and moves with it;
//   * registration: each colour block is offset by WHOLE pixels (kento slop); the key block (sumi) is the reference.
//     The scene passes the offsets per drawing (on twos) — landing offsets settle when a block is first printed;
//   * MK.paint(..., reveal) limits a new impression to a baren path (the colour soaks in where the baren has rubbed).
// Determinism: no Math.random; textures are seeded; the camera only shakes by whole pixels. renderAt(t) stays pure.
(function (G) {
  'use strict';
  const K = G.K;
  // limited ukiyo-e palette (pigment masstone on washi; tints = dilution = lower density):
  //   sumi  — carbon ink of the key block, a warm black (never pure #000 on washi)
  //   ai    — indigo, the dull grey-violet blue of aizuri-e (blue-printed pictures)
  //   bero  — Prussian blue (bero-ai), the vivid deep blue of Hokusai's Great Wave, made for bokashi
  //   shu   — vermilion (cinnabar), orange-red: sun, seal, accents — the warm payoff after the turn
  //   odo   — yellow ochre (earth), golden at full strength, cream when diluted: wood, sand, crust, cartouche ground
  const MK = {
    PIG: { sumi: '#231F1C', ai: '#2B3E5C', bero: '#1C4A86', shu: '#D9452B', odo: '#D19A35' },
    PAPER: '#F3EBD8',
    ORDER: ['odo', 'shu', 'bero', 'ai', 'sumi'],
    stats: { ms: 0, px: 0 },
  };
  const PIGS = MK.ORDER;
  const INV255 = 1 / 255;

  let W = 0, H = 0, M0 = null, M = null, stack = [], cur = null, shake = [0, 0], clips = [];
  const LAYERS = [];               // top -> bottom
  const BYNAME = {};
  let scratch = null, scratch2 = null;
  let paperRGB = null, PM = 24;    // paper with a margin of PM px (camera shake)
  let fR, fG, fB, vis, outImg;
  const KCOL = {};
  let GR = null, SP = null, UN = null;   // texture tiles: grain 1024^2, speckle 512^2, uneven 512^2

  function canvas(w, h) {
    const c = document.createElement('canvas'); c.width = w; c.height = h;
    c.x = c.getContext('2d', { willReadFrequently: true });
    return c;
  }
  const hex = h => [parseInt(h.slice(1, 3), 16), parseInt(h.slice(3, 5), 16), parseInt(h.slice(5, 7), 16)];

  // ---------- textures ----------
  // seamless value noise on an n x n tile, g cells across
  function vnoise(n, g, r) {
    const v = new Float32Array(g * g); for (let i = 0; i < g * g; i++) v[i] = r();
    const out = new Float32Array(n * n), s = g / n;
    for (let y = 0; y < n; y++) {
      const fy = y * s, y0 = Math.floor(fy), wy = K.smooth(fy - y0), ya = (y0 % g) * g, yb = ((y0 + 1) % g) * g;
      for (let x = 0; x < n; x++) {
        const fx = x * s, x0 = Math.floor(fx), wx = K.smooth(fx - x0), xa = x0 % g, xb = (x0 + 1) % g;
        out[y * n + x] = K.lerp(K.lerp(v[ya + xa], v[ya + xb], wx), K.lerp(v[yb + xa], v[yb + xb], wx), wy);
      }
    }
    return out;
  }
  // wood grain of a flat-sawn cherry plank: rings along x, waved by slow noise, thin dark latewood + soft earlywood
  function makeGrain(n) {
    const r = K.rngOf('grain'), w1 = vnoise(n, 4, r), w2 = vnoise(n, 16, r), c1 = vnoise(n, 8, r), knot = vnoise(n, 2, r);
    const out = new Float32Array(n * n), rings = 146;                         // 1024 / 146 = 7.0 px per ring
    for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) {
      const i = y * n + x;
      const warp = (w1[i] - 0.5) * 64 + (w2[i] - 0.5) * 9 + (knot[i] - 0.5) * 40;
      const ph = (y + warp) / n * rings;
      const v = 0.5 + 0.5 * Math.cos(ph * 2 * Math.PI);
      const late = Math.pow(v, 7);                                           // thin dark line
      const amt = 0.35 + 0.65 * c1[i];                                       // ring contrast varies along the plank
      out[i] = 0.5 + amt * (late * 0.85 + v * 0.25 - 0.33);
    }
    return out;
  }
  // goma-zuri: sesame-seed dots where the pigment did not transfer fully
  function makeSpeckle(n) {
    const c = canvas(n, n), x = c.x, r = K.rngOf('speckle');
    for (let i = 0; i < 2600; i++) {
      const px = r() * n, py = r() * n, rad = 0.55 + Math.pow(r(), 2) * 1.3, a = 0.45 + r() * 0.55;
      x.fillStyle = `rgba(0,0,0,${a})`;
      for (const [ox, oy] of [[0, 0], [-n, 0], [n, 0], [0, -n], [0, n]]) { x.beginPath(); x.ellipse(px + ox, py + oy, rad * (1 + r() * 0.6), rad, r() * 3, 0, 6.2832); x.fill(); }
    }
    const d = x.getImageData(0, 0, n, n).data, out = new Float32Array(n * n);
    for (let i = 0; i < n * n; i++) out[i] = d[i * 4 + 3] * INV255;
    return out;
  }
  function makeUneven(n) {
    const r = K.rngOf('uneven'), a = vnoise(n, 4, r), b = vnoise(n, 16, r), c = vnoise(n, 48, r);
    const out = new Float32Array(n * n);
    for (let i = 0; i < n * n; i++) out[i] = K.clamp(a[i] * 0.55 + b[i] * 0.3 + c[i] * 0.15);
    return out;
  }
  // washi (kozo), unbleached: mottling, long fibres (lighter and darker), rare bark specks (chiri)
  function makePaper(w, h) {
    const c = canvas(w, h), x = c.x, r = K.rngOf('washi');
    x.fillStyle = MK.PAPER; x.fillRect(0, 0, w, h);
    const big = vnoise(512, 6, r), mid = vnoise(512, 24, r);
    const img = x.getImageData(0, 0, w, h), d = img.data;
    for (let y = 0; y < h; y++) for (let xx = 0; xx < w; xx++) {
      const t = ((y & 511) << 9) + (xx & 511), i = (y * w + xx) * 4;
      const m = (big[t] - 0.5) * 7 + (mid[t] - 0.5) * 4 + (r() - 0.5) * 4.5;
      d[i] += m; d[i + 1] += m; d[i + 2] += m * 0.9;
    }
    x.putImageData(img, 0, 0);
    x.lineCap = 'round';
    const fibre = (n, col, wmin, wmax, lmin, lmax) => {
      for (let i = 0; i < n; i++) {
        const x0 = r() * w, y0 = r() * h, a = r() * 6.283, l = lmin + r() * (lmax - lmin), bend = (r() - 0.5) * l * 0.5;
        x.strokeStyle = col(r()); x.lineWidth = wmin + r() * (wmax - wmin);
        x.beginPath(); x.moveTo(x0, y0);
        x.quadraticCurveTo(x0 + Math.cos(a) * l * 0.5 - Math.sin(a) * bend, y0 + Math.sin(a) * l * 0.5 + Math.cos(a) * bend, x0 + Math.cos(a) * l, y0 + Math.sin(a) * l);
        x.stroke();
      }
    };
    fibre(900, v => `rgba(255,253,246,${0.28 + v * 0.3})`, 0.5, 1.3, 18, 90);     // white kozo fibres
    fibre(520, v => `rgba(150,124,88,${0.06 + v * 0.08})`, 0.4, 0.9, 10, 60);      // darker fibres
    for (let i = 0; i < 70; i++) { x.fillStyle = `rgba(90,70,45,${0.22 + r() * 0.3})`; x.beginPath(); x.ellipse(r() * w, r() * h, 0.6 + r() * 1.4, 0.5 + r() * 0.8, r() * 3, 0, 6.2832); x.fill(); }
    const pd = x.getImageData(0, 0, w, h).data, out = new Float32Array(w * h * 3);
    for (let i = 0, j = 0; i < w * h; i++, j += 4) { out[i * 3] = pd[j]; out[i * 3 + 1] = pd[j + 1]; out[i * 3 + 2] = pd[j + 2]; }
    return out;
  }

  // ---------- layers and blocks ----------
  class Block {
    constructor(layer, pig) { this.layer = layer; this.pig = pig; this.cv = canvas(W, H); this.used = false; this.bb = [W, H, 0, 0]; this.tex = layer.tex[pig] || {}; }
  }
  class Layer {
    constructor(name, tex) { this.name = name; this.tex = tex || {}; this.blocks = {}; this.mask = canvas(W, H); this.mask.used = false; this.mask.bb = [W, H, 0, 0]; }
    block(pig) { return this.blocks[pig] || (this.blocks[pig] = new Block(this, pig)); }
  }
  const grow = (bb, b) => { bb[0] = Math.min(bb[0], b[0]); bb[1] = Math.min(bb[1], b[1]); bb[2] = Math.max(bb[2], b[2]); bb[3] = Math.max(bb[3], b[3]); };
  // world box -> screen box through the current matrix, + margin px, clipped to the frame
  function screenBox(bw, pad = 3) {
    if (!bw) return [0, 0, W, H];
    let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
    for (const [x, y] of [[bw[0], bw[1]], [bw[2], bw[1]], [bw[0], bw[3]], [bw[2], bw[3]]]) {
      const sx = M.a * x + M.c * y + M.e, sy = M.b * x + M.d * y + M.f;
      if (sx < x0) x0 = sx; if (sx > x1) x1 = sx; if (sy < y0) y0 = sy; if (sy > y1) y1 = sy;
    }
    return [Math.max(0, Math.floor(x0 - pad)), Math.max(0, Math.floor(y0 - pad)), Math.min(W, Math.ceil(x1 + pad)), Math.min(H, Math.ceil(y1 + pad))];
  }
  const boxOf = (P, pad = 0) => { let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9; for (const [x, y] of P) { if (x < x0) x0 = x; if (y < y0) y0 = y; if (x > x1) x1 = x; if (y > y1) y1 = y; } return [x0 - pad, y0 - pad, x1 + pad, y1 + pad]; };
  MK.boxOf = boxOf;

  // layers: [[name, {pig: {ga, sa, ua}}], ...] top first. ga = grain amplitude, sa = speckle, ua = uneven inking
  MK.init = (w, h, layers) => {
    W = w; H = h;
    for (const [name, tex] of layers) { const L = new Layer(name, tex); LAYERS.push(L); BYNAME[name] = L; }
    scratch = canvas(W, H); scratch2 = canvas(W, H);
    for (const p of PIGS) { const c = hex(MK.PIG[p]); KCOL[p] = [1 - c[0] / 255, 1 - c[1] / 255, 1 - c[2] / 255]; }
    GR = makeGrain(1024); SP = makeSpeckle(512); UN = makeUneven(512);
    paperRGB = makePaper(W + 2 * PM, H + 2 * PM);
    fR = new Float32Array(W * H); fG = new Float32Array(W * H); fB = new Float32Array(W * H); vis = new Float32Array(W * H);
    outImg = new ImageData(W, H);
    M0 = new DOMMatrix(); M = M0;
  };

  MK.begin = (cam) => {
    shake = [Math.round(cam.x || 0), Math.round(cam.y || 0)];
    M0 = new DOMMatrix().translate(W / 2 + shake[0], H / 2 + shake[1]); M = M0; stack = []; clips = [];
    for (const L of LAYERS) {
      for (const b of Object.values(L.blocks)) if (b.used) { const [x0, y0, x1, y1] = b.bb; b.cv.x.setTransform(1, 0, 0, 1, 0, 0); b.cv.x.globalCompositeOperation = 'source-over'; b.cv.x.clearRect(x0, y0, x1 - x0, y1 - y0); b.used = false; b.bb = [W, H, 0, 0]; }
      if (L.mask.used) { const [x0, y0, x1, y1] = L.mask.bb; L.mask.x.setTransform(1, 0, 0, 1, 0, 0); L.mask.x.clearRect(x0, y0, x1 - x0, y1 - y0); L.mask.used = false; L.mask.bb = [W, H, 0, 0]; }
    }
    cur = LAYERS[LAYERS.length - 1];
  };
  MK.layer = name => { cur = BYNAME[name]; };
  MK.save = () => { stack.push(M); };
  MK.restore = () => { M = stack.pop(); };
  MK.translate = (x, y) => { M = M.translate(x, y); };
  MK.scale = (sx, sy) => { M = M.scale(sx, sy == null ? sx : sy); };
  MK.rotate = a => { M = M.rotate(a * 180 / Math.PI); };       // DOMMatrix.rotate takes DEGREES (pitfalls No 146)
  MK.matrix = () => M;
  MK.toScreen = (x, y) => [M.a * x + M.c * y + M.e, M.b * x + M.d * y + M.f];

  function prep(cv) { const c = cv.x; c.setTransform(M); c.globalCompositeOperation = 'source-over'; c.globalAlpha = 1; return c; }
  // clip stack: MK.pushClip(points | Path2D) limits every following paint / knock to that shape (in the coordinates of the
  // matrix at push time) until MK.popClip(); used to break a printed object into shards
  MK.pushClip = P => { clips.push({ path: P instanceof Path2D ? P : (() => { const p = new Path2D(); p.moveTo(P[0][0], P[0][1]); for (let i = 1; i < P.length; i++) p.lineTo(P[i][0], P[i][1]); p.closePath(); return p; })(), m: M }); };
  MK.popClip = () => { clips.pop(); };
  function clipped(c, draw) {
    if (!clips.length) { draw(c); return; }
    c.save(); for (const cl of clips) { c.setTransform(cl.m); c.clip(cl.path); } c.setTransform(M); draw(c); c.restore();
  }

  // ink on the block `pig` of the current layer. draw(c) fills / strokes in world units; fill/stroke style preset to the
  // density (a gradient may replace it). bw = world box [x0, y0, x1, y1] (null = whole frame).
  // reveal(c) = optional mask of this impression (baren path), drawn in world units: only what it covers is printed.
  MK.paint = (pig, dens, draw, bw, reveal) => {
    if (!(dens > 0)) return;
    const b = cur.block(pig), sb = screenBox(bw);
    if (sb[2] <= sb[0] || sb[3] <= sb[1]) return;
    const st = `rgba(0,0,0,${Math.min(1, dens)})`;
    if (!reveal) {
      const c = prep(b.cv); c.fillStyle = st; c.strokeStyle = st; clipped(c, draw);
    } else {
      // the mask is drawn on its own canvas first (union of all its strokes), then applied with ONE destination-in:
      // destination-in is unbounded in Chromium, so every extra op drawn in that mode would intersect the previous ones
      const bw2 = sb[2] - sb[0], bh2 = sb[3] - sb[1];
      const s = scratch.x; s.setTransform(1, 0, 0, 1, 0, 0); s.globalCompositeOperation = 'source-over'; s.clearRect(sb[0], sb[1], bw2, bh2);
      prep(scratch); s.fillStyle = st; s.strokeStyle = st; clipped(s, draw);
      const m = scratch2.x; m.setTransform(1, 0, 0, 1, 0, 0); m.globalCompositeOperation = 'source-over'; m.globalAlpha = 1; m.clearRect(sb[0], sb[1], bw2, bh2);
      m.setTransform(M); m.fillStyle = '#000'; m.strokeStyle = '#000'; reveal(m); m.globalAlpha = 1;
      s.setTransform(1, 0, 0, 1, 0, 0); s.globalCompositeOperation = 'destination-in';
      s.drawImage(scratch2, sb[0], sb[1], bw2, bh2, sb[0], sb[1], bw2, bh2);
      s.globalCompositeOperation = 'source-over';
      const c = b.cv.x; c.setTransform(1, 0, 0, 1, 0, 0); c.globalCompositeOperation = 'source-over';
      c.drawImage(scratch, sb[0], sb[1], bw2, bh2, sb[0], sb[1], bw2, bh2);
    }
    b.used = true; grow(b.bb, sb);
  };
  // one impression for a whole block: limit everything the current layer printed on block `pig` so far to the reveal
  // mask (one mask per frame instead of one per element: a pass prints one block, so its mask can be applied once)
  MK.revealBlock = (pig, reveal) => {
    const b = cur.blocks[pig]; if (!b || !b.used || !reveal) return;
    const [x0, y0, x1, y1] = b.bb, w = x1 - x0, h = y1 - y0; if (w <= 0 || h <= 0) return;
    const m = scratch2.x; m.setTransform(1, 0, 0, 1, 0, 0); m.globalCompositeOperation = 'source-over'; m.globalAlpha = 1; m.clearRect(x0, y0, w, h);
    m.setTransform(M); m.fillStyle = '#000'; m.strokeStyle = '#000'; reveal(m); m.globalAlpha = 1;
    const c = b.cv.x; c.setTransform(1, 0, 0, 1, 0, 0); c.globalCompositeOperation = 'destination-in';
    c.drawImage(scratch2, x0, y0, w, h, x0, y0, w, h); c.globalCompositeOperation = 'source-over';
  };
  const pathOf = (P, closed = true) => { if (P instanceof Path2D) return P; const p = new Path2D(); p.moveTo(P[0][0], P[0][1]); for (let i = 1; i < P.length; i++) p.lineTo(P[i][0], P[i][1]); if (closed) p.closePath(); return p; };
  MK.path = pathOf;
  // flat colour areas: spec {odo: 0.8, shu: 0.3} (density per pigment)
  MK.fill = (P, spec, reveal) => {
    const path = pathOf(P), bw = P instanceof Path2D ? null : boxOf(P, 2);
    for (const pig of PIGS) if (spec[pig] > 0) MK.paint(pig, spec[pig], c => c.fill(path), bw, reveal);
    return path;
  };
  // bokashi: density gradient from (x0,y0) a to (x1,y1) b, inside the path; stops = [[t, a], ...] (optional)
  MK.bokashi = (P, pig, x0, y0, a, x1, y1, b, stops, reveal) => {
    const path = pathOf(P), bw = P instanceof Path2D ? null : boxOf(P, 2);
    MK.paint(pig, 1, c => {
      const g = c.createLinearGradient(x0, y0, x1, y1);
      (stops || [[0, a], [1, b]]).forEach(([t, v]) => g.addColorStop(t, `rgba(0,0,0,${K.clamp(v)})`));
      c.fillStyle = g; c.fill(path);
    }, bw, reveal);
    return path;
  };
  MK.radial = (P, pig, cx, cy, r0, a, r1, b, reveal) => {
    const path = pathOf(P), bw = P instanceof Path2D ? null : boxOf(P, 2);
    MK.paint(pig, 1, c => { const g = c.createRadialGradient(cx, cy, r0, cx, cy, r1); g.addColorStop(0, `rgba(0,0,0,${a})`); g.addColorStop(1, `rgba(0,0,0,${b})`); c.fillStyle = g; c.fill(path); }, bw, reveal);
  };
  // paper: the block was carved away here. Erases what the current layer printed before under the shape and records the
  // shape in the layer mask, which hides every layer below.
  MK.knock = (P, bw) => {
    const draw = typeof P === 'function' ? P : (path => c => c.fill(path))(pathOf(P));
    if (!bw && !(typeof P === 'function') && !(P instanceof Path2D)) bw = boxOf(P, 2);
    const sb = screenBox(bw);
    for (const b of Object.values(cur.blocks)) if (b.used) { const c = prep(b.cv); c.globalCompositeOperation = 'destination-out'; c.fillStyle = c.strokeStyle = '#000'; clipped(c, draw); c.globalCompositeOperation = 'source-over'; }
    const m = prep(cur.mask); m.fillStyle = m.strokeStyle = '#000'; clipped(m, draw);
    cur.mask.used = true; grow(cur.mask.bb, sb);
  };

  // ---------- carved lines ----------
  function resample(pts, step) {
    const out = [pts[0]]; let carry = 0;
    for (let i = 1; i < pts.length; i++) {
      const [x0, y0] = pts[i - 1], [x1, y1] = pts[i], dx = x1 - x0, dy = y1 - y0, seg = Math.hypot(dx, dy);
      if (seg < 1e-6) continue;
      let u = step - carry;
      while (u <= seg) { out.push([x0 + dx * u / seg, y0 + dy * u / seg]); u += step; }
      carry = seg - (u - step);
    }
    const last = pts[pts.length - 1], pl = out[out.length - 1];
    if (Math.hypot(last[0] - pl[0], last[1] - pl[1]) > step * 0.3) out.push(last);
    return out;
  }
  MK.resample = resample;
  // ribbon polygon of a carved line. The width varies along the line by a STABLE profile (one carved block prints the
  // same line on every impression): w * (1 + 0.15 sin + 0.07 sin) and tapers; the edges carry a small chisel wobble.
  // o: w, id, taper [start share, end share] | false, closed, p (draw-on share), tip (end width share), wob
  function ribbon(pts, o) {
    const w = o.w == null ? 3 : o.w, step = o.step || Math.max(1.6, Math.min(6, w * 0.9));
    let P = resample(o.closed ? pts.concat([pts[0]]) : pts, step);
    const prog = o.p == null ? 1 : o.p;
    if (prog < 1) P = P.slice(0, Math.max(2, Math.round(P.length * prog)));
    const L = P.length; if (L < 2) return null;
    const r = K.rngOf('carve', o.id || 'l'), ph1 = r() * 6.28, ph2 = r() * 6.28, ph3 = r() * 6.28, ph4 = r() * 6.28;
    const f1 = 0.018 + r() * 0.012, f2 = 0.06 + r() * 0.04, wob = (o.wob == null ? 0.07 : o.wob) * w;
    const tp0 = o.taper === false ? 0 : (o.taper ? o.taper[0] : 0.12), tp1 = o.taper === false ? 0 : (o.taper ? o.taper[1] : 0.16), tip = o.tip == null ? 0.25 : o.tip;
    const left = [], right = []; let s = 0;
    for (let i = 0; i < L; i++) {
      const a = P[Math.max(0, i - 1)], b = P[Math.min(L - 1, i + 1)];
      let tx = b[0] - a[0], ty = b[1] - a[1]; const tl = Math.hypot(tx, ty) || 1; tx /= tl; ty /= tl;
      const nx = -ty, ny = tx; if (i) s += step;
      const u = i / (L - 1);
      let t = 1;
      if (!o.closed) { if (tp0 > 0 && u < tp0) t = Math.min(t, tip + (1 - tip) * K.smooth(u / tp0)); if (tp1 > 0 && u > 1 - tp1) t = Math.min(t, tip + (1 - tip) * K.smooth((1 - u) / tp1)); }
      const wv = 1 + 0.15 * Math.sin(s * f1 + ph1) + 0.07 * Math.sin(s * f2 + ph2);
      const hw = Math.max(0.35, w * wv * t) / 2;
      const eL = wob * Math.sin(s * 0.21 + ph3) * Math.sin(s * 0.047 + ph4), eR = wob * Math.sin(s * 0.19 + ph4) * Math.sin(s * 0.053 + ph3);
      left.push([P[i][0] + nx * (hw + eL), P[i][1] + ny * (hw + eL)]); right.push([P[i][0] - nx * (hw + eR), P[i][1] - ny * (hw + eR)]);
    }
    const poly = left.concat(right.reverse());
    return { poly, box: boxOf(poly, 1) };
  }
  MK.ribbon = ribbon;
  // carved line into a block (default the key block, sumi, full density); o.bleed: soft ink halo of the key block
  MK.carve = (pts, o = {}) => {
    const rb = ribbon(pts, o); if (!rb) return;
    const path = pathOf(rb.poly), pig = o.pig || 'sumi', d = o.d == null ? 1 : o.d;
    MK.paint(pig, d, c => c.fill(path), rb.box, o.reveal);
    if (o.bleed !== false && pig === 'sumi') MK.paint(pig, 0.16 * d, c => { c.lineWidth = 1.5; c.lineJoin = 'round'; c.stroke(path); }, rb.box, o.reveal);
    return rb.poly;
  };
  MK.carveShape = (pts, o = {}) => MK.carve(pts, Object.assign({ closed: true }, o));
  // text into a block (fillText); o: font, size, pig, d, align
  MK.text = (str, x, y, o = {}) => {
    const size = o.size || 60, font = `${o.weight || ''} ${size}px ${o.font || "'CodeB'"}`.trim();
    scratch.x.font = font; const w = scratch.x.measureText(str).width;
    const x0 = o.align === 'center' ? x - w / 2 : o.align === 'right' ? x - w : x;
    MK.paint(o.pig || 'sumi', o.d == null ? 1 : o.d, c => { c.font = font; c.textBaseline = 'alphabetic'; c.fillText(str, x0, y); }, [x0 - 4, y - size, x0 + w + 4, y + size * 0.35], o.reveal);
    return { x0, w };
  };
  MK.measure = (str, size, font = "'CodeB'") => { scratch.x.font = `${size}px ${font}`; return scratch.x.measureText(str).width; };

  // baren path mask: zig-zag strokes over the box [x0, y0, x1, y1] (world), rows of height sh, overlapped; dir 'down'
  // (rows top -> bottom, strokes along x) or 'right' (columns left -> right, strokes along y). p = share done.
  // Returns reveal(c) for MK.paint. The leading edge is soft: a wider pass at half strength runs ahead.
  // The baren is a round pad rubbed in small circles while it travels the zig-zag, so the mask is a chain of overlapping
  // discs (radius sh/2 +- 12 %, centres wobbling on a small circle): the frontier is scalloped, never a straight wipe.
  // Each disc is soft at its rim (radial gradient) — the half-pressed ring where the colour is still speckled.
  MK.baren = (box, p, o = {}) => {
    const [x0, y0, x1, y1] = box, dir = o.dir || 'down', sh = o.sh || 120, ov = o.ov || 0.62;
    const along = dir === 'down' ? x1 - x0 : y1 - y0, across = dir === 'down' ? y1 - y0 : x1 - x0;
    const n = Math.max(1, Math.ceil(across / (sh * ov)));
    const pts = [];
    for (let k = 0; k <= n; k++) {
      const c = Math.min(across, k * sh * ov), a = k % 2 ? along : 0, b = k % 2 ? 0 : along;
      const P = (u, v) => dir === 'down' ? [x0 + u, y0 + v] : [x0 + v, y0 + u];
      pts.push(P(a, c)); pts.push(P(b, c));
    }
    const path = resample(pts, sh * 0.22), N = path.length, upto = K.clamp(p) * (N - 1);
    const r = K.rngOf('baren', x0 | 0, y0 | 0, dir, sh | 0), discs = [];
    for (let i = 0; i < N; i++) {
      const a = i * 1.9 + r() * 0.6, rad = sh * 0.5 * (0.88 + r() * 0.24), wob = sh * 0.12;
      discs.push([path[i][0] + Math.cos(a) * wob, path[i][1] + Math.sin(a) * wob, rad]);
    }
    return c => {
      if (p >= 1) { c.fillRect(x0 - 2, y0 - 2, x1 - x0 + 4, y1 - y0 + 4); return; }
      if (p <= 0) return;
      const last = Math.floor(upto);
      for (let i = 0; i <= last + 1 && i < N; i++) {
        const [cx, cy, rad] = discs[i], f = i <= last ? 1 : upto - last;
        if (f <= 0.02) continue;
        const g = c.createRadialGradient(cx, cy, rad * 0.74, cx, cy, rad);
        g.addColorStop(0, `rgba(0,0,0,${f})`); g.addColorStop(1, 'rgba(0,0,0,0)');
        c.fillStyle = g; c.beginPath(); c.moveTo(cx + rad, cy); c.arc(cx, cy, rad, 0, 6.2832); c.fill();
      }
      c.fillStyle = '#000';
    };
  };

  // ---------- composite ----------
  // o.reg(layerName, pig) -> [dx, dy] whole px; o.show(layerName, pig) -> false hides a block (not printed yet)
  MK.composite = (ctx, o = {}) => {
    const t0 = performance.now();
    fR.fill(1); fG.fill(1); fB.fill(1); vis.fill(1);
    let px = 0;
    const shx = shake[0], shy = shake[1];
    for (const L of LAYERS) {
      for (const pig of PIGS) {
        const b = L.blocks[pig]; if (!b || !b.used) continue;
        if (o.show && o.show(L.name, pig) === false) continue;
        const off = o.reg ? o.reg(L.name, pig) : null, dx = off ? Math.round(off[0]) : 0, dy = off ? Math.round(off[1]) : 0;
        const [bx0, by0, bx1, by1] = b.bb, bw = bx1 - bx0, bh = by1 - by0;
        if (bw <= 0 || bh <= 0) continue;
        const A = b.cv.x.getImageData(bx0, by0, bw, bh).data, k = KCOL[pig], T = b.tex;
        const ga = (T.ga == null ? 0.16 : T.ga) * 2, sa = T.sa == null ? 0.14 : T.sa, ua = T.ua == null ? 0.12 : T.ua;
        const sd = K.rngOf('tex', L.name, pig), gx = (sd() * 1024) | 0, gy = (sd() * 1024) | 0, spx = (sd() * 512) | 0, spy = (sd() * 512) | 0, ux = (sd() * 512) | 0, uy = (sd() * 512) | 0;
        const k0 = k[0], k1 = k[1], k2 = k[2];
        const x0 = Math.max(0, bx0 + dx), x1 = Math.min(W, bx1 + dx), y0 = Math.max(0, by0 + dy), y1 = Math.min(H, by1 + dy);
        for (let y = y0; y < y1; y++) {
          const sy = y - dy, row = (sy - by0) * bw - bx0, ty = sy - shy;
          const gRow = ((ty + gy) & 1023) << 10, sRow = ((ty + spy) & 511) << 9, uRow = ((ty + uy) & 511) << 9;
          let p = y * W + x0;
          for (let x = x0; x < x1; x++, p++) {
            const sx = x - dx, a = A[((row + sx) << 2) + 3];
            if (a === 0) continue;
            const v = vis[p]; if (v <= 0) continue;
            const tx = sx - shx;
            let d = a * INV255 * v * (1 - ga * (GR[gRow + ((tx + gx) & 1023)] - 0.5)) * (1 - sa * SP[sRow + ((tx + spx) & 511)]) * (1 - ua * UN[uRow + ((tx + ux) & 511)]);
            if (d > 1) d = 1;
            fR[p] *= 1 - d * k0; fG[p] *= 1 - d * k1; fB[p] *= 1 - d * k2;
          }
        }
        px += (x1 - x0) * (y1 - y0);
      }
      if (L.mask.used) {
        const [mx0, my0, mx1, my1] = L.mask.bb, mw = mx1 - mx0, mh = my1 - my0;
        if (mw > 0 && mh > 0) {
          const A = L.mask.x.getImageData(mx0, my0, mw, mh).data;
          for (let y = my0; y < my1; y++) {
            let p = y * W + mx0, q = ((y - my0) * mw) * 4 + 3;
            for (let x = mx0; x < mx1; x++, p++, q += 4) { const a = A[q]; if (a) vis[p] *= 1 - a * INV255; }
          }
        }
      }
    }
    const out = outImg.data, PW = W + 2 * PM;
    for (let y = 0; y < H; y++) {
      let p = y * W, q = ((y - shy + PM) * PW + (PM - shx)) * 3, i = p * 4;
      for (let x = 0; x < W; x++, p++, q += 3, i += 4) {
        out[i] = paperRGB[q] * fR[p]; out[i + 1] = paperRGB[q + 1] * fG[p]; out[i + 2] = paperRGB[q + 2] * fB[p]; out[i + 3] = 255;
      }
    }
    ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.globalCompositeOperation = 'source-over'; ctx.globalAlpha = 1;
    ctx.putImageData(outImg, 0, 0);
    MK.stats.ms = performance.now() - t0; MK.stats.px = px;
  };
  // whole-pixel registration of the colour blocks for drawing d (key block = reference, never moves)
  MK.reg = (tag, pig, d, amp) => {
    if (pig === 'sumi') return [0, 0];
    const r = K.rngOf('reg', tag, pig, d);
    return [Math.round((r() * 2 - 1) * amp), Math.round((r() * 2 - 1) * amp)];
  };

  G.MK = MK;
})(window);
