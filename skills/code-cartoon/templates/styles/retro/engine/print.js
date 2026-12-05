// print.js — retro print in code: CMYK ink plates, halftone screens, knockouts, misregistration, newsprint.
//
// The frame is a printed sheet. Scenes never paint colour: they put INK on PLATES.
//   * every layer has 4 plates (c, m, y, k); every plate has a `solid` canvas (100 % ink, crisp edges, full res) and two
//     tone canvases (`fine`, `coarse`, half res) where alpha = ink coverage 0..1;
//   * tone canvases are screened into round dots on a lattice with the classic angles C 15°, M 75°, Y 0°, K 45°,
//     radius from coverage (area law with overlap, table R_OF_C); the lattice is anchored to the paper (world), so the
//     camera films a printed sheet; dots smaller than MIN_DOT px drop out (they shimmer in H.264);
//   * each plate is coloured with its ink and multiplied over the paper and over the other plates: C×Y = green,
//     M×Y = red, C×M = blue — overprints come for free, as on a press;
//   * misregistration: each plate is offset by whole pixels (crisp dots), the offsets come from K.rngOf(..., pen.d)
//     and change on twos; the scene decides the amplitude (and the landing offsets of the money shot);
//   * `knock(draw)` is paper: it erases ink of every plate of the current layer under the shape (occlusion, the
//     equivalent of pen.paper); a layer with a mask records its knocks + keylines = its silhouette, which can knock
//     the layer below (`knockWith`), grown by a few px = a white «sticker» border;
//   * ink texture: specks where newsprint did not take the ink + uneven density, fixed to the paper.
// Determinism: no Math.random; paper, specks and dot jitter are seeded; renderAt(t) stays a pure function of t.
(function (G) {
  'use strict';
  const K = G.K;
  const INKS = ['c', 'm', 'y', 'k'];

  const PR = {
    INKS,
    // vintage process inks on newsprint (tuned by eye on stills; multiply over the paper)
    INK: { c: '#1C9DD6', m: '#E0337D', y: '#F6CA1F', k: '#24201E' },
    PAPER: '#F3E9D2',
    // screen per ink: [angle deg, pitch px at zoom 1]; fine = drawings and tints, coarse = pop-art Ben-Day backgrounds
    SCREENS: {
      fine: { c: [15, 9], m: [75, 9], y: [0, 9], k: [45, 9] },
      coarse: { c: [15, 19], m: [75, 19], y: [0, 19], k: [45, 19] },
    },
    TONE_RES: 0.5,      // tone canvases at half resolution: the lattice samples every 9+ px anyway
    MIN_DOT: 0.8,       // px: smaller dots drop out (highlight dropout)
    DOT_JITTER: 0.09,   // stable per-dot radius spread (ink spread on newsprint)
    stats: { dots: 0, screens: 0 },
  };

  // r/p of a round dot for coverage c (0..255) on a square lattice: dots touch at 78.5 %, paper holes close at r = p/sqrt2
  const R_OF_C = (() => {
    const N = 40, rs = [], cov = [];
    for (let k = 0; k <= 280; k++) rs.push(0.72 * k / 280);
    for (const r of rs) {
      let inside = 0;
      for (let a = 0; a < N; a++) for (let b = 0; b < N; b++) {
        const x = (a + 0.5) / N, y = (b + 0.5) / N;    // a point of the unit cell, dot centres on its corners
        const d = Math.min(Math.hypot(x, y), Math.hypot(1 - x, y), Math.hypot(x, 1 - y), Math.hypot(1 - x, 1 - y));
        if (d <= r) inside++;
      }
      cov.push(inside / (N * N));
    }
    const tab = new Float32Array(256);
    for (let i = 0; i < 256; i++) { const c = i / 255; let k = 0; while (k < cov.length - 1 && cov[k] < c) k++; tab[i] = rs[k]; }
    return tab;
  })();
  PR.R_OF_C = R_OF_C;

  function canvas(w, h, read) {
    const c = document.createElement('canvas');
    c.width = Math.round(w); c.height = Math.round(h);
    c.x = c.getContext('2d', read ? { willReadFrequently: true } : undefined);
    return c;
  }
  function hash2(i, j, s) {
    let h = Math.imul(i | 0, 0x27d4eb2d) ^ Math.imul(j | 0, 0x165667b1) ^ s;
    h = Math.imul(h ^ (h >>> 15), 0x85ebca6b); h ^= h >>> 13; h = Math.imul(h, 0xc2b2ae35); h ^= h >>> 16;
    return (h >>> 0) / 4294967296;
  }

  // ---------- textures (seamless 512 tiles) ----------
  // wrapped value noise: grid g cells across the tile
  function valueNoise(size, g, r) {
    const v = []; for (let i = 0; i < g * g; i++) v.push(r());
    const at = (x, y) => v[((y % g + g) % g) * g + ((x % g + g) % g)];
    const out = new Float32Array(size * size), s = g / size;
    for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) {
      const fx = x * s, fy = y * s, x0 = Math.floor(fx), y0 = Math.floor(fy), u = K.smooth(fx - x0), w = K.smooth(fy - y0);
      out[y * size + x] = K.lerp(K.lerp(at(x0, y0), at(x0 + 1, y0), u), K.lerp(at(x0, y0 + 1), at(x0 + 1, y0 + 1), u), w);
    }
    return out;
  }
  function makeNewsprint(size) {
    const c = canvas(size, size), x = c.x, r = K.rngOf('newsprint');
    x.fillStyle = PR.PAPER; x.fillRect(0, 0, size, size);
    const big = valueNoise(size, 4, r), mid = valueNoise(size, 16, r), img = x.getImageData(0, 0, size, size), d = img.data;
    for (let i = 0; i < size * size; i++) {
      const m = (big[i] - 0.5) * 10 + (mid[i] - 0.5) * 6;          // mottled, uneven newsprint
      const g = (r() - 0.5) * 7 + (r() < 0.004 ? -26 * r() : 0);    // grain + rare dark specks
      d[i * 4] += m + g; d[i * 4 + 1] += m + g; d[i * 4 + 2] += (m + g) * 0.85;
    }
    x.putImageData(img, 0, 0);
    x.lineCap = 'round';
    for (let i = 0; i < 260; i++) {                                // fibres, wrapped across the tile edges
      const x0 = r() * size, y0 = r() * size, a = r() * 6.28, l = 5 + r() * 28, dark = r() < 0.55;
      x.strokeStyle = dark ? `rgba(125,95,55,${0.07 + r() * 0.08})` : `rgba(255,252,240,${0.25 + r() * 0.25})`;
      x.lineWidth = 0.5 + r() * 0.7;
      for (const [ox, oy] of [[0, 0], [-size, 0], [size, 0], [0, -size], [0, size]]) {
        x.beginPath(); x.moveTo(x0 + ox, y0 + oy);
        x.quadraticCurveTo(x0 + ox + Math.cos(a) * l * 0.5 + 2, y0 + oy + Math.sin(a) * l * 0.5 - 2, x0 + ox + Math.cos(a) * l, y0 + oy + Math.sin(a) * l);
        x.stroke();
      }
    }
    return c;
  }
  // alpha = how much ink is missing: specks (paper did not take ink) + uneven density + grain
  function makeInkTexture(size) {
    const c = canvas(size, size), x = c.x, r = K.rngOf('inktex');
    const low = valueNoise(size, 8, r), img = x.createImageData(size, size), d = img.data;
    for (let i = 0; i < size * size; i++) {
      const a = Math.max(0, (low[i] - 0.55)) * 0.32 + r() * 0.07;
      d[i * 4 + 3] = Math.round(255 * Math.min(1, a));
    }
    x.putImageData(img, 0, 0);
    for (let i = 0; i < 900; i++) {                                // specks 0.6-2.2 px
      const px = r() * size, py = r() * size, rad = 0.6 + Math.pow(r(), 2) * 1.6;
      x.fillStyle = `rgba(0,0,0,${0.55 + r() * 0.45})`;
      for (const [ox, oy] of [[0, 0], [-size, 0], [size, 0], [0, -size], [0, size]]) { x.beginPath(); x.arc(px + ox, py + oy, rad, 0, 6.2832); x.fill(); }
    }
    return c;
  }

  // ---------- state ----------
  let W = 0, H = 0, TR = 0.5, HALF = null, M0 = null, M = null, stack = [], cur = null, pen = null;
  const layers = {};
  let plate = null, grow = null, paperPat = null, inkPat = null;
  const INK_TEX_OFF = { c: [0, 0], m: [173, 61], y: [311, 227], k: [59, 389] };

  class Layer {
    constructor(name, withMask) {
      this.name = name; this.solid = {}; this.fine = {}; this.coarse = {};
      for (const i of INKS) {
        this.solid[i] = canvas(W, H);
        this.fine[i] = canvas(W * TR, H * TR, true); this.fine[i].half = true;
        this.coarse[i] = canvas(W * TR, H * TR, true); this.coarse[i].half = true;
      }
      this.mask = withMask ? canvas(W, H) : null;
      this.dirty = new Set(); this.maskDirty = false;
    }
    clear() {
      for (const cv of this.dirty) { cv.x.setTransform(1, 0, 0, 1, 0, 0); cv.x.globalCompositeOperation = 'source-over'; cv.x.clearRect(0, 0, cv.width, cv.height); }
      this.dirty.clear();
      if (this.mask && this.maskDirty) { this.mask.x.setTransform(1, 0, 0, 1, 0, 0); this.mask.x.clearRect(0, 0, W, H); }
      this.maskDirty = false;
    }
  }

  PR.init = (w, h, penObj) => {
    W = w; H = h; TR = PR.TONE_RES; HALF = new DOMMatrix([TR, 0, 0, TR, 0, 0]);
    pen = penObj;
    pen.pattern = color => color;           // ink plates are masks: the pen fills with flat colour (no graphite grain)
    pen.alphaMul = 1;
    layers.page = new Layer('page', false);
    layers.hero = new Layer('hero', true);
    plate = canvas(W, H); grow = canvas(W, H);
    const ctx = document.createElement('canvas').getContext('2d');
    paperPat = ctx.createPattern(makeNewsprint(512), 'repeat');
    inkPat = ctx.createPattern(makeInkTexture(512), 'repeat');
    M0 = new DOMMatrix(); M = M0;
  };

  // new drawing: camera -> base matrix, clear every layer
  PR.begin = (cam, base = 1) => {
    M0 = new DOMMatrix().translate(W / 2, H / 2).scale(base * cam.zoom).rotate((cam.rot || 0) * 180 / Math.PI).translate(-cam.x, -cam.y);
    M = M0; stack = [];
    for (const L of Object.values(layers)) L.clear();
    cur = layers.page;
    PR.stats.dots = 0; PR.stats.screens = 0;
  };
  PR.layer = name => { cur = layers[name]; };
  PR.save = () => { stack.push(M); };
  PR.restore = () => { M = stack.pop(); };
  PR.translate = (x, y) => { M = M.translate(x, y); };
  PR.scale = (sx, sy) => { M = M.scale(sx, sy == null ? sx : sy); };
  PR.rotate = a => { M = M.rotate(a * 180 / Math.PI); };
  PR.matrix = () => M;
  PR.screenPt = (x, y) => { const p = M.transformPoint(new DOMPoint(x, y)); return [p.x, p.y]; };

  function prep(cv) {
    const c = cv.x;
    c.setTransform(cv.half ? HALF.multiply(M) : M);
    c.globalCompositeOperation = 'source-over'; c.globalAlpha = 1;
    return c;
  }
  // ink on one plate of the current layer: target 'solid' (100 % ink) | 'fine' | 'coarse' (tint, coverage = alpha)
  // draw(c) fills/strokes in world coordinates; fillStyle/strokeStyle are preset to the coverage (a gradient may replace them)
  PR.paint = (target, ink, cov, draw) => {
    if (!(cov > 0)) return;
    const cv = cur[target][ink], c = prep(cv), st = `rgba(0,0,0,${Math.min(1, cov)})`;
    c.fillStyle = st; c.strokeStyle = st;
    draw(c);
    cur.dirty.add(cv);
    if (cur.mask && target === 'solid' && ink === 'k') { const m = prep(cur.mask); m.fillStyle = m.strokeStyle = '#000'; draw(m); cur.maskDirty = true; }
  };
  // fill a path (points or Path2D) with a tint spec {c: 0.3, y: 1, ...}: 1 = solid, (0,1) = fine tint, {cov, coarse}
  PR.inks = (path, spec, o = {}) => {
    const P = path instanceof Path2D ? path : G.PEN.toPath(path);
    for (const i of INKS) {
      const v = spec[i];
      if (v == null || v === 0) continue;
      const cov = typeof v === 'number' ? v : v.cov, scr = typeof v === 'object' && v.coarse ? 'coarse' : 'fine';
      if (cov >= 0.999) PR.paint('solid', i, 1, c => c.fill(P));
      else PR.paint(scr, i, cov, c => c.fill(P));
    }
    return P;
  };
  // linear gradient tint: from (x0,y0) coverage a to (x1,y1) coverage b, clipped to the path
  PR.grad = (path, ink, x0, y0, a, x1, y1, b, scr = 'fine') => {
    const P = path instanceof Path2D ? path : G.PEN.toPath(path);
    PR.paint(scr, ink, 1, c => {
      const g = c.createLinearGradient(x0, y0, x1, y1);
      g.addColorStop(0, `rgba(0,0,0,${a})`); g.addColorStop(1, `rgba(0,0,0,${b})`);
      c.fillStyle = g; c.fill(P);
    });
    return P;
  };
  PR.radial = (path, ink, cx, cy, r0, a, r1, b, scr = 'fine') => {
    const P = path instanceof Path2D ? path : G.PEN.toPath(path);
    PR.paint(scr, ink, 1, c => {
      const g = c.createRadialGradient(cx, cy, r0, cx, cy, r1);
      g.addColorStop(0, `rgba(0,0,0,${a})`); g.addColorStop(1, `rgba(0,0,0,${b})`);
      c.fillStyle = g; c.fill(P);
    });
    return P;
  };
  // paper: erase the ink of every plate of the current layer under the shape (occlusion); recorded in the layer mask
  PR.knock = draw => {
    if (typeof draw !== 'function') { const P = draw instanceof Path2D ? draw : G.PEN.toPath(draw); draw = c => c.fill(P); }
    for (const cv of cur.dirty) { const c = prep(cv); c.globalCompositeOperation = 'destination-out'; c.fillStyle = c.strokeStyle = '#000'; draw(c); c.globalCompositeOperation = 'source-over'; }
    if (cur.mask) { const m = prep(cur.mask); m.fillStyle = m.strokeStyle = '#000'; draw(m); cur.maskDirty = true; }
  };
  // brush keyline (pen ribbon: taper, pressure, boil on twos) into the solid plate of an ink
  PR.line = (ink, pts, o = {}) => {
    if (!pts || pts.length < 2) return;
    const oo = Object.assign({ alpha: 1, passes: 1, gaps: 0, boil: 0.5, color: '#000' }, o);
    const cv = cur.solid[ink];
    pen.ctx = prep(cv); pen.line(pts, oo); cur.dirty.add(cv);
    if (cur.mask && ink === 'k') { pen.ctx = prep(cur.mask); pen.line(pts, oo); cur.maskDirty = true; }
  };
  PR.shape = (ink, pts, o = {}) => PR.line(ink, pts, Object.assign({ closed: true }, o));

  // ---------- screening ----------
  // dots of one tone canvas into `path` (screen px): world lattice -> screen through the camera matrix M0
  function screenInto(path, cv, ink, scr, seedTag) {
    const [deg, pitch] = PR.SCREENS[scr][ink];
    const tw = cv.width, th = cv.height, img = cv.x.getImageData(0, 0, tw, th).data;
    const a = deg * Math.PI / 180, ca = Math.cos(a), sa = Math.sin(a), m = M0;
    const ax = (m.a * ca + m.c * sa) * pitch, ay = (m.b * ca + m.d * sa) * pitch;
    const bx = (m.a * -sa + m.c * ca) * pitch, by = (m.b * -sa + m.d * ca) * pitch;
    const Tx = m.e, Ty = m.f, pS = Math.hypot(ax, ay), det = ax * by - ay * bx;
    let i0 = 1e9, i1 = -1e9, j0 = 1e9, j1 = -1e9;
    for (const [x, y] of [[0, 0], [W, 0], [0, H], [W, H]]) {
      const dx = x - Tx, dy = y - Ty, i = (dx * by - dy * bx) / det, j = (ax * dy - ay * dx) / det;
      if (i < i0) i0 = i; if (i > i1) i1 = i; if (j < j0) j0 = j; if (j > j1) j1 = j;
    }
    i0 = Math.floor(i0) - 1; i1 = Math.ceil(i1) + 1; j0 = Math.floor(j0) - 1; j1 = Math.ceil(j1) + 1;
    const seed = K.hash('dots', ink, scr, seedTag || '') | 0, jit = PR.DOT_JITTER, minR = PR.MIN_DOT;
    let n = 0;
    for (let j = j0; j <= j1; j++) {
      for (let i = i0; i <= i1; i++) {
        const x = Tx + i * ax + j * bx, y = Ty + i * ay + j * by;
        if (x < -pS || y < -pS || x > W + pS || y > H + pS) continue;
        let sx = (x * TR) | 0, sy = (y * TR) | 0;
        if (sx < 0) sx = 0; else if (sx >= tw) sx = tw - 1;
        if (sy < 0) sy = 0; else if (sy >= th) sy = th - 1;
        const al = img[(sy * tw + sx) * 4 + 3];
        if (al < 3) continue;
        const h = hash2(i, j, seed);
        const r = R_OF_C[al] * pS * (1 + jit * (h * 2 - 1));
        if (r < minR) continue;
        const h2 = hash2(j, i, seed ^ 0x5bd1e995), px = x + (h2 - 0.5) * 0.5, py = y + (h - 0.5) * 0.5;
        path.moveTo(px + r, py); path.arc(px, py, r, 0, 6.283185307);
        n++;
      }
    }
    PR.stats.dots += n; PR.stats.screens++;
  }

  // silhouette of layer `src` (its knocks + K keylines), grown by `px`, knocks the plates of layer `dst`
  PR.knockWith = (dst, src, px = 0) => {
    const S = layers[src], D = layers[dst];
    if (!S.maskDirty) return;
    let m = S.mask;
    if (px > 0) {
      const g = grow.x; g.setTransform(1, 0, 0, 1, 0, 0); g.globalCompositeOperation = 'source-over'; g.clearRect(0, 0, W, H);
      for (let k = 0; k < 16; k++) { const an = k / 16 * Math.PI * 2; g.drawImage(m, Math.cos(an) * px, Math.sin(an) * px); }
      g.drawImage(m, 0, 0); m = grow;
    }
    for (const cv of D.dirty) {
      const c = cv.x; c.setTransform(1, 0, 0, 1, 0, 0); c.globalCompositeOperation = 'destination-out';
      c.drawImage(m, 0, 0, cv.width, cv.height); c.globalCompositeOperation = 'source-over';
    }
  };

  // paper of the sheet, anchored to the world (moves with the camera like the dots do)
  PR.paper = ctx => {
    ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.globalCompositeOperation = 'source-over'; ctx.globalAlpha = 1;
    paperPat.setTransform(M0);
    ctx.fillStyle = paperPat; ctx.fillRect(0, 0, W, H);
  };
  // layer -> ink plates -> screened, textured, coloured, multiplied over the sheet with per-ink offsets
  // o.off = {c: [dx, dy], ...} whole px; o.show = {c: true, ...} (absent = shown)
  PR.composite = (ctx, name, o = {}) => {
    const L = layers[name], off = o.off || {}, show = o.show || {};
    for (const ink of INKS) {
      if (show[ink] === false) continue;
      const sd = L.dirty.has(L.solid[ink]), fd = L.dirty.has(L.fine[ink]), cd = L.dirty.has(L.coarse[ink]);
      if (!sd && !fd && !cd) continue;
      const dx = Math.round((off[ink] || [0, 0])[0]), dy = Math.round((off[ink] || [0, 0])[1]);
      const p = plate.x;
      p.setTransform(1, 0, 0, 1, 0, 0); p.globalCompositeOperation = 'source-over'; p.globalAlpha = 1; p.clearRect(0, 0, W, H);
      if (sd) p.drawImage(L.solid[ink], 0, 0);
      if (fd || cd) {
        const dots = new Path2D();
        if (fd) screenInto(dots, L.fine[ink], ink, 'fine', name);
        if (cd) screenInto(dots, L.coarse[ink], ink, 'coarse', name);
        p.fillStyle = '#000'; p.fill(dots);
      }
      // ink texture fixed to the paper: shift it back by the plate offset
      const to = INK_TEX_OFF[ink];
      inkPat.setTransform(new DOMMatrix().translate(-dx, -dy).multiply(M0).translate(to[0], to[1]));
      p.globalCompositeOperation = 'destination-out'; p.fillStyle = inkPat; p.fillRect(0, 0, W, H);
      p.globalCompositeOperation = 'source-in'; p.fillStyle = PR.INK[ink]; p.fillRect(0, 0, W, H);
      ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.globalCompositeOperation = 'multiply'; ctx.globalAlpha = 1;
      ctx.drawImage(plate, dx, dy);
      ctx.globalCompositeOperation = 'source-over';
    }
  };
  // whole-pixel misregistration of the 4 plates for drawing d: amp px for C/M/Y, kAmp for K (the key plate)
  PR.reg = (tag, d, amp, kAmp = amp * 0.4) => {
    const out = {};
    for (const ink of INKS) {
      const r = K.rngOf('reg', tag, ink, d), A = ink === 'k' ? kAmp : amp;
      out[ink] = [Math.round((r() * 2 - 1) * A), Math.round((r() * 2 - 1) * A)];
    }
    return out;
  };
  // aged sheet: foxing stains (world) + warm vignette (screen), multiplied
  PR.age = (ctx, stains) => {
    ctx.globalCompositeOperation = 'multiply';
    ctx.setTransform(M0);
    for (const s of stains || []) {
      const g = ctx.createRadialGradient(s[0], s[1], 0, s[0], s[1], s[2]);
      g.addColorStop(0, `rgba(196,150,90,${s[3]})`); g.addColorStop(0.7, `rgba(206,165,105,${s[3] * 0.45})`); g.addColorStop(1, 'rgba(255,255,255,0)');
      ctx.fillStyle = g; ctx.fillRect(s[0] - s[2], s[1] - s[2], s[2] * 2, s[2] * 2);
    }
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    const v = ctx.createRadialGradient(W / 2, H / 2, Math.min(W, H) * 0.42, W / 2, H / 2, Math.hypot(W, H) * 0.6);
    v.addColorStop(0, 'rgba(255,255,255,0)'); v.addColorStop(1, 'rgba(176,132,78,0.42)');
    ctx.fillStyle = v; ctx.fillRect(0, 0, W, H);
    ctx.globalCompositeOperation = 'source-over';
  };

  G.PR = PR;
})(window);
