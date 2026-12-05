// collage.js — the paper cut-out collage look in code (style «Коллаж из вырезок», skill code-cartoon).
//  * Every element is a rigid paper PIECE: a torn outline (multi-octave noise along the normal + notches) with the white
//    paper core showing between the printed layer and the tear (3–6 px) and fibres crossing that border; scissor-cut
//    sides (edges: 0) have no core.
//  * A piece is rendered ONCE into a sprite (paper does not boil); per drawing it only MOVES: stop-motion jitter
//    (±1.5 px, ±0.8°, seeded by its id + the drawing number, so every piece shakes on its own) and entrances in hops.
//  * Soft drop shadow per piece: a pre-blurred silhouette; offset and extra blur grow with the lift (a piece in the air).
//  * Procedural print: newsprint columns, halftone (photo / duotone), grid paper, kraft board, sugar paper, bond paper,
//    masking tape, sunburst. No image files: everything comes from seeded random numbers (K.rngOf).
(function (G) {
  'use strict';
  const K = G.K, PEN = G.PEN;
  const TAU = Math.PI * 2, DEG = Math.PI / 180;
  const LIGHT = [0.6, 0.8];                 // shadow direction: light from the top-left
  const CORE = '#FBF8EF';                   // the white of the paper body seen along a tear
  const mk = (w, h) => { const c = document.createElement('canvas'); c.width = Math.max(1, Math.ceil(w)); c.height = Math.max(1, Math.ceil(h)); return c; };

  // ---------------- noise ----------------
  // periodic 1D value noise on u in [0,1): n lattice values, Catmull-Rom between them (closed outlines need a loop)
  function loopNoise(r, n) {
    const v = []; for (let i = 0; i < n; i++) v.push(r() * 2 - 1);
    return u => {
      const x = (((u % 1) + 1) % 1) * n, i = Math.floor(x), f = x - i;
      const p0 = v[(i - 1 + n) % n], p1 = v[i % n], p2 = v[(i + 1) % n], p3 = v[(i + 2) % n];
      return 0.5 * (2 * p1 + (-p0 + p2) * f + (2 * p0 - 5 * p1 + 4 * p2 - p3) * f * f + (-p0 + 3 * p1 - 3 * p2 + p3) * f * f * f);
    };
  }
  function smoothArr(a, k, closed) {
    if (k < 1) return a.slice();
    const n = a.length, out = new Array(n);
    for (let i = 0; i < n; i++) {
      let s = 0, c = 0;
      for (let j = -k; j <= k; j++) { let q = i + j; if (closed) q = (q + n) % n; else if (q < 0 || q >= n) continue; s += a[q]; c++; }
      out[i] = s / c;
    }
    return out;
  }
  function smoothPts(P, k) {
    const xs = smoothArr(P.map(p => p[0]), k, true), ys = smoothArr(P.map(p => p[1]), k, true);
    return xs.map((x, i) => [x, ys[i]]);
  }
  function signedArea(P) { let a = 0; for (let i = 0; i < P.length; i++) { const p = P[i], q = P[(i + 1) % P.length]; a += p[0] * q[1] - q[0] * p[1]; } return a / 2; }
  // outward unit normals of a closed polygon (y down)
  function normals(P) {
    const n = P.length, sg = signedArea(P) > 0 ? 1 : -1, N = [];
    for (let i = 0; i < n; i++) {
      const a = P[(i - 1 + n) % n], b = P[(i + 1) % n];
      let tx = b[0] - a[0], ty = b[1] - a[1]; const l = Math.hypot(tx, ty) || 1; tx /= l; ty /= l;
      N.push([ty * sg, -tx * sg]);
    }
    return N;
  }
  function resampleClosed(P, step) {
    const out = [];
    for (let e = 0; e < P.length; e++) {
      const a = P[e], b = P[(e + 1) % P.length], len = Math.hypot(b[0] - a[0], b[1] - a[1]), k = Math.max(1, Math.round(len / step));
      for (let i = 0; i < k; i++) out.push([a[0] + (b[0] - a[0]) * i / k, a[1] + (b[1] - a[1]) * i / k]);
    }
    return out;
  }

  // ---------------- the torn outline ----------------
  // P0: closed polygon (local units). o: id (seed), edges (per side of P0: 1 torn, 0 scissor cut; default all torn),
  // wander (px of the slow wobble, 5), jag (fine octaves x, 1), core (white core width px, 4.2 -> 3..6), notch (bites x, 1).
  // -> { outer, inner, env (0 cut .. 1 torn per point), N (normals of outer), core (width per point) }
  function torn(P0, o = {}) {
    const step = o.step || 2.4, r = K.rngOf(o.id || 'piece', 'torn');
    const P = [], mode = [];
    for (let e = 0; e < P0.length; e++) {
      const a = P0[e], b = P0[(e + 1) % P0.length];
      const m = o.edges ? o.edges[e % o.edges.length] : 1;
      const k = Math.max(1, Math.round(Math.hypot(b[0] - a[0], b[1] - a[1]) / step));
      for (let i = 0; i < k; i++) { P.push([a[0] + (b[0] - a[0]) * i / k, a[1] + (b[1] - a[1]) * i / k]); mode.push(m); }
    }
    const L = P.length, total = L * step;
    const env = smoothArr(mode, Math.max(1, Math.round(8 / step)), true);
    const N0 = normals(smoothPts(P, Math.max(1, Math.round(5 / step))));
    const wander = o.wander == null ? 5 : o.wander, jag = o.jag == null ? 1 : o.jag;
    // draw every random number first (pitfalls #6), then use them
    const oct = [[wander, 120], [2.2 * jag, 26], [1.0 * jag, 7.5], [0.5 * jag, 3.1]].map(([A, lam]) => [A, loopNoise(r, Math.max(3, Math.round(total / lam)))]);
    const cutW = loopNoise(r, Math.max(3, Math.round(total / 220)));
    const coreN0 = loopNoise(r, Math.max(3, Math.round(total / 140)));   // where the tear sloped: the band widens or vanishes
    const coreN1 = loopNoise(r, Math.max(3, Math.round(total / 38))), coreN2 = loopNoise(r, Math.max(3, Math.round(total / 6)));
    const notches = [], nn = Math.round(total / 280 * (o.notch == null ? 1 : o.notch));
    for (let k = 0; k < nn; k++) notches.push([r(), 2 + r() * 4.5, (5 + r() * 12) / total]);
    const core = o.core == null ? 4.2 : o.core;
    const outer = [], cw = [];
    for (let i = 0; i < L; i++) {
      const u = i / L;
      let d = 0;
      for (const [A, f] of oct) d += A * f(u);
      for (const [nu, dep, hw] of notches) { let du = Math.abs(u - nu); du = Math.min(du, 1 - du); d -= dep * Math.exp(-(du / hw) * (du / hw)); }
      d = env[i] * d + (1 - env[i]) * 0.9 * cutW(u);
      outer.push([P[i][0] + N0[i][0] * d, P[i][1] + N0[i][1] * d]);
      const slope = K.clamp(0.62 + 0.75 * coreN0(u), 0.15, 1.35);       // 0.15..1.35 of the nominal width
      cw.push(env[i] * Math.max(0.8, Math.min(core + 3, core * slope + 1.3 * coreN1(u) + 0.8 * coreN2(u))));
    }
    const N = normals(smoothPts(outer, 2));
    const inner = outer.map((p, i) => [p[0] - N[i][0] * cw[i], p[1] - N[i][1] * cw[i]]);
    return { outer, inner, env, N, core: cw, step };
  }

  // ---------------- shared tiles ----------------
  let FIBRE = null, SPECK = null;
  function tiles() {
    if (FIBRE) return;
    // fibre tile: light and dark paper fibres + specks on transparent (overlaid on any paper)
    FIBRE = mk(384, 384);
    { const x = FIBRE.getContext('2d'), r = K.rngOf('tile', 'fibre'), S = 384; x.lineCap = 'round';
      for (let i = 0; i < 420; i++) {
        const x0 = r() * S, y0 = r() * S, a = r() * TAU, l = 3 + r() * 16, bend = (r() - 0.5) * 6, dark = r() < 0.45;
        x.strokeStyle = dark ? `rgba(90,70,45,${0.05 + r() * 0.1})` : `rgba(255,255,255,${0.12 + r() * 0.25})`; x.lineWidth = 0.4 + r() * 0.8;
        for (const [ox, oy] of [[0, 0], [-S, 0], [S, 0], [0, -S], [0, S]]) {
          x.beginPath(); x.moveTo(x0 + ox, y0 + oy);
          x.quadraticCurveTo(x0 + ox + Math.cos(a) * l / 2 - Math.sin(a) * bend, y0 + oy + Math.sin(a) * l / 2 + Math.cos(a) * bend, x0 + ox + Math.cos(a) * l, y0 + oy + Math.sin(a) * l); x.stroke();
        }
      }
      for (let i = 0; i < 900; i++) { x.fillStyle = r() < 0.6 ? `rgba(60,45,30,${0.06 + r() * 0.12})` : `rgba(255,255,255,${0.2 + r() * 0.3})`; x.fillRect(r() * S, r() * S, 0.6 + r() * 1.2, 0.6 + r() * 1.2); }
    }
    // speck tile: ink starvation / dust for print (used with destination-out on glyph canvases)
    SPECK = mk(256, 256);
    { const x = SPECK.getContext('2d'), r = K.rngOf('tile', 'speck');
      for (let i = 0; i < 700; i++) { x.fillStyle = `rgba(0,0,0,${0.25 + r() * 0.6})`; const s = 0.5 + r() * 1.8; x.beginPath(); x.arc(r() * 256, r() * 256, s, 0, TAU); x.fill(); }
    }
  }
  const fibrePattern = (x, scale = 1) => { tiles(); const p = x.createPattern(FIBRE, 'repeat'); if (scale !== 1) p.setTransform(new DOMMatrix().scale(scale)); return p; };

  // smooth low-frequency blotches (bilinear upscaled random grid): mottling of papers and the board
  function blotches(x, bx, by, bw, bh, seed, cells, alpha, light = '#FFFFFF', dark = '#000000') {
    const gw = Math.max(2, Math.round(cells)), gh = Math.max(2, Math.round(cells * bh / bw));
    const g = mk(gw, gh), gx = g.getContext('2d'), r = K.rngOf('blot', seed), img = gx.createImageData(gw, gh);
    for (let i = 0; i < gw * gh; i++) { const v = r(); img.data[i * 4 + 3] = Math.round(255 * Math.abs(v - 0.5) * 2); img.data[i * 4] = img.data[i * 4 + 1] = img.data[i * 4 + 2] = v > 0.5 ? 255 : 0; }
    gx.putImageData(img, 0, 0);
    x.save(); x.imageSmoothingEnabled = true; x.imageSmoothingQuality = 'high'; x.globalAlpha *= alpha;
    x.drawImage(g, bx, by, bw, bh); x.restore();
  }

  // ---------------- painters: the printed side of a piece (local units, clipped by the caller) ----------------
  function paintSolid(x, b, color, o = {}) {
    x.fillStyle = color; x.fillRect(b.x - 4, b.y - 4, b.w + 8, b.h + 8);
    blotches(x, b.x - 4, b.y - 4, b.w + 8, b.h + 8, o.seed || color, Math.max(3, b.w / 90), o.mottle == null ? 0.07 : o.mottle);
    x.save(); x.globalAlpha = o.fibre == null ? 0.55 : o.fibre; x.fillStyle = fibrePattern(x); x.fillRect(b.x - 4, b.y - 4, b.w + 8, b.h + 8); x.restore();
  }
  // halftone screen: tone(x, y) -> 0..1 ink coverage; pitch >= 6 px on screen (finer dots shimmer in H.264)
  function paintHalftone(x, b, o) {
    if (o.bg) paintSolid(x, b, o.bg, { seed: o.seed, mottle: 0.05, fibre: 0.35 });
    const layers = o.layers || [{ ink: o.ink, angle: o.angle == null ? 0.26 : o.angle, tone: o.tone, pitch: o.pitch }];
    for (const L of layers) {
      const p = L.pitch || o.pitch || 7, ca = Math.cos(L.angle), sa = Math.sin(L.angle);
      const cx = b.x + b.w / 2, cy = b.y + b.h / 2, R = Math.hypot(b.w, b.h) / 2 + p;
      x.fillStyle = L.ink; x.globalAlpha = L.alpha == null ? 1 : L.alpha;
      x.beginPath();
      for (let v = -R; v <= R; v += p) for (let u = -R; u <= R; u += p) {
        const px = cx + u * ca - v * sa, py = cy + u * sa + v * ca;
        if (px < b.x - p || px > b.x + b.w + p || py < b.y - p || py > b.y + b.h + p) continue;
        const tn = L.tone(px, py);
        if (tn <= 0.015) continue;
        const rad = p * 0.56 * Math.sqrt(Math.min(1.25, tn));
        x.moveTo(px + rad, py); x.arc(px, py, rad, 0, TAU);
      }
      x.fill(); x.globalAlpha = 1;
    }
  }
  // tone fields
  const toneRadial = (cx, cy, r0, r1, a = 0, b = 1) => (px, py) => K.lerp(a, b, K.smooth(K.inv(r0, r1, Math.hypot(px - cx, py - cy))));
  const toneLinear = (x0, y0, x1, y1, a = 0, b = 1) => (px, py) => { const dx = x1 - x0, dy = y1 - y0, l2 = dx * dx + dy * dy || 1; return K.lerp(a, b, K.clamp(((px - x0) * dx + (py - y0) * dy) / l2)); };
  // a «photo»: soft blobs + a horizon gradient, deterministic from the seed
  function tonePhoto(seed, b, k = 1) {
    const r = K.rngOf('photo', seed), blobs = [];
    for (let i = 0; i < 7; i++) blobs.push([b.x + r() * b.w, b.y + r() * b.h, (0.12 + r() * 0.3) * Math.max(b.w, b.h), (r() - 0.35) * 0.9]);
    const hz = b.y + b.h * (0.35 + r() * 0.3);
    return (px, py) => {
      let v = 0.25 + 0.35 * K.smooth(K.inv(hz - b.h * 0.25, hz + b.h * 0.3, py));
      for (const [bx, by, br, a] of blobs) { const d = Math.hypot(px - bx, py - by) / br; v += a * Math.exp(-d * d * 2); }
      return K.clamp(v * k);
    };
  }

  // a b/w «landscape photo»: sky gradient, a white sun, dark mountain ridge (reads as a photo even when cut small)
  function toneLandscape(seed, b) {
    const r = K.rngOf('land', seed), n = 14, ridge = [];
    for (let i = 0; i <= n; i++) ridge.push(b.y + b.h * (0.45 + r() * 0.2 - (i === 6 ? 0.18 : 0)));
    const sx = b.x + b.w * (0.62 + r() * 0.15), sy = b.y + b.h * 0.27, sr = Math.min(b.w, b.h) * 0.11;
    return (px, py) => {
      const u = K.clamp((px - b.x) / b.w, 0, 0.9999) * n, i = Math.floor(u), f = u - i, ry = ridge[i] + (ridge[i + 1] - ridge[i]) * f;
      if (py > ry) return 0.72 + 0.25 * K.clamp((py - ry) / (b.h * 0.4));
      const ds = Math.hypot(px - sx, py - sy);
      if (ds < sr) return 0;
      return K.clamp(0.42 - 0.3 * (py - b.y) / b.h + (ds < sr * 1.8 ? -0.15 * (1 - (ds - sr) / (sr * 0.8)) : 0));
    };
  }

  const SYL = ['ко', 'на', 'ра', 'то', 'ли', 'ст', 'во', 'ни', 'пр', 'ед', 'ме', 'ло', 'ка', 'ре', 'сп', 'ти', 'ог', 'ма', 'де', 'ро', 'ва', 'ен', 'ск', 'ос', 'ть', 'ия', 'ор', 'бо', 'за', 'па', 'се', 'ди', 'мо', 'ле', 'ны', 'го', 'ве', 'по', 'ча', 'ру', 'ши', 'ем', 'ой', 'ую', 'ые'];
  const fakeWord = (r, n) => { let s = ''; const k = n || 1 + Math.floor(r() * 3.4); for (let i = 0; i < k; i++) s += SYL[Math.floor(r() * SYL.length)]; return s; };
  const HEADS = ['НОВОСТИ', 'КУЛЬТУРА', 'ВЕЧЕРНИЙ ВЫПУСК', 'ПОГОДА', 'ВСЁ О КИНО', 'ЭКСПРЕСС', 'НАУКА И ЖИЗНЬ', 'РЕКЛАМА', 'СПОРТ', 'АНОНС'];
  // newspaper: columns of justified pseudo-Russian text, rules, a headline, maybe a halftone photo
  function paintNewsprint(x, b, o = {}) {
    const r = K.rngOf('news', o.seed || 'n');
    paintSolid(x, b, o.bg || '#E9E3D3', { seed: 'np' + (o.seed || ''), mottle: 0.06, fibre: 0.45 });
    const ink = o.ink || '#34302B', size = o.size || 9.5, lh = size * 1.28, cols = o.cols || Math.max(1, Math.round(b.w / 210));
    const pad = 14, gut = 12, cw = (b.w - pad * 2 - gut * (cols - 1)) / cols;
    let y0 = b.y + pad;
    if (o.head !== false) {
      const head = o.head || HEADS[Math.floor(r() * HEADS.length)], hs = o.headSize || Math.min(64, b.w / Math.max(6, head.length) * 1.5);
      x.fillStyle = ink; x.font = `${hs}px CLHead`; x.textBaseline = 'alphabetic';
      x.fillText(head, b.x + pad, y0 + hs * 0.9); y0 += hs * 1.15;
      x.fillRect(b.x + pad, y0, b.w - pad * 2, 1.6); y0 += 8;
    }
    x.font = `${size}px CLNews`; x.fillStyle = ink; x.textBaseline = 'alphabetic';
    const spaceW = x.measureText(' ').width;
    const photoCol = o.photo === false ? -1 : Math.floor(r() * cols), photoAt = r() * 0.5, photoH = 0.22 + r() * 0.2;
    for (let c = 0; c < cols; c++) {
      const cx = b.x + pad + c * (cw + gut);
      if (c > 0) { x.globalAlpha = 0.5; x.fillRect(cx - gut / 2, y0, 0.8, b.h); x.globalAlpha = 1; }
      let y = y0 + lh, para = 0;
      while (y < b.y + b.h + lh) {
        if (c === photoCol && y > y0 + (b.h - y0 + b.y) * photoAt && y < y0 + (b.h - y0 + b.y) * (photoAt + photoH)) {
          const ph = (b.h - y0 + b.y) * photoH, pb = { x: cx, y, w: cw, h: ph - lh };
          x.save(); x.beginPath(); x.rect(pb.x, pb.y, pb.w, pb.h); x.clip();
          paintHalftone(x, pb, { ink: '#2E2A26', pitch: 4.2, angle: 0.785, tone: tonePhoto((o.seed || 'n') + c, pb, 0.95) });
          x.restore(); x.fillStyle = ink; y += ph + lh * 0.4; continue;
        }
        if (r() < 0.06) { x.font = `bold ${size * 1.25}px CLNews`; x.fillText(fakeWord(r, 3).toUpperCase(), cx, y); x.font = `${size}px CLNews`; y += lh * 1.35; para = 0; continue; }
        const words = []; let w = para === 0 ? size * 1.5 : 0;
        while (true) { const wd = fakeWord(r), ww = x.measureText(wd).width; if (w + ww > cw && words.length) break; words.push([wd, ww]); w += ww + spaceW; if (words.length > 14) break; }
        const last = r() < 0.12, used = words.reduce((s, q) => s + q[1], 0) + (para === 0 ? size * 1.5 : 0);
        const gap = last || words.length < 2 ? spaceW : (cw - used) / (words.length - 1);
        let px = cx + (para === 0 ? size * 1.5 : 0);
        for (const [wd, ww] of words) { x.fillText(wd, px, y); px += ww + gap; }
        y += lh; para = last ? 0 : para + 1;
      }
    }
  }
  function paintGrid(x, b, o = {}) {
    paintSolid(x, b, o.bg || '#F6F4EC', { seed: 'grid' + (o.seed || ''), mottle: 0.04, fibre: 0.4 });
    const st = o.step || 24; x.strokeStyle = o.color || 'rgba(70,125,190,0.42)'; x.lineWidth = o.lw || 1.1;
    x.beginPath();
    for (let gx = Math.floor(b.x / st) * st; gx < b.x + b.w; gx += st) { x.moveTo(gx, b.y); x.lineTo(gx, b.y + b.h); }
    for (let gy = Math.floor(b.y / st) * st; gy < b.y + b.h; gy += st) { x.moveTo(b.x, gy); x.lineTo(b.x + b.w, gy); }
    x.stroke();
    if (o.margin != null) { x.strokeStyle = 'rgba(214,60,60,0.65)'; x.lineWidth = 1.6; x.beginPath(); x.moveTo(o.margin, b.y); x.lineTo(o.margin, b.y + b.h); x.stroke(); }
  }
  function paintStripes(x, b, o) {
    paintSolid(x, b, o.bg, { seed: o.seed, mottle: 0.05 });
    x.save(); x.translate(b.x + b.w / 2, b.y + b.h / 2); x.rotate(o.angle || 0.6); x.fillStyle = o.ink;
    const R = Math.hypot(b.w, b.h); for (let k = -R; k < R; k += o.step * 2) x.fillRect(k, -R, o.step, 2 * R);
    x.restore();
  }
  function paintSunburst(x, b, o) {
    const cx = o.cx || 0, cy = o.cy || 0, n = o.rays || 28, R = Math.hypot(b.w, b.h);
    paintSolid(x, b, o.c1, { seed: o.seed, mottle: 0.06, fibre: 0.4 });
    x.fillStyle = o.c2;
    for (let i = 0; i < n; i++) {
      const a0 = (i / n) * TAU + (o.rot || 0), a1 = a0 + TAU / n / 2;
      x.beginPath(); x.moveTo(cx, cy); x.lineTo(cx + Math.cos(a0) * R, cy + Math.sin(a0) * R); x.lineTo(cx + Math.cos(a1) * R, cy + Math.sin(a1) * R); x.closePath(); x.fill();
    }
    if (o.dots) paintHalftone(x, b, { ink: o.dots, pitch: o.pitch || 8, angle: 0.26, tone: toneRadial(cx, cy, (o.r || 300) * 0.35, o.r || 300, 0, 0.75) });
  }
  // light shading across a piece + glossy streak
  function shade(x, path, bb, k) {
    if (k <= 0) return;
    const g = x.createLinearGradient(bb.x, bb.y, bb.x + bb.w, bb.y + bb.h);
    g.addColorStop(0, `rgba(255,252,240,${0.10 * k})`); g.addColorStop(0.45, 'rgba(255,255,255,0)'); g.addColorStop(1, `rgba(40,25,10,${0.10 * k})`);
    x.save(); x.clip(path); x.fillStyle = g; x.fillRect(bb.x, bb.y, bb.w, bb.h); x.restore();
  }
  function gloss(x, bb, k, seed) {
    const r = K.rngOf('gloss', seed), a = -0.9 + r() * 0.5, cx = bb.x + bb.w * (0.25 + r() * 0.5), cy = bb.y + bb.h * (0.25 + r() * 0.5);
    x.save(); x.translate(cx, cy); x.rotate(a);
    const L = Math.hypot(bb.w, bb.h), w = L * (0.12 + r() * 0.1);
    const g = x.createLinearGradient(0, -w, 0, w);
    g.addColorStop(0, 'rgba(255,255,255,0)'); g.addColorStop(0.5, `rgba(255,255,255,${0.32 * k})`); g.addColorStop(1, 'rgba(255,255,255,0)');
    x.fillStyle = g; x.fillRect(-L, -w, 2 * L, 2 * w); x.restore();
  }
  // fibres: white paper hairs crossing the printed edge along the tear, fuzz past the outer edge, flecks of print
  function fibres(x, geo, color, r, printColor) {
    const { outer, inner, N, env, core } = geo;
    x.save(); x.lineCap = 'round';
    for (let i = 0; i < outer.length; i++) {
      const e = env[i]; const a = r(), b = r(), c = r(), d = r(), f = r(), g = r();
      if (e < 0.5) continue;
      const n = N[i], t = [-n[1], n[0]];
      if (a < 0.62) {                           // hair across the printed edge
        const l0 = 0.6 + b * 2.2, l1 = 1 + c * (core[i] + 0.6), sw = (d - 0.5) * 1.4;
        const p0 = [inner[i][0] - n[0] * l0, inner[i][1] - n[1] * l0];
        const p1 = [inner[i][0] + (n[0] + t[0] * sw) * l1, inner[i][1] + (n[1] + t[1] * sw) * l1];
        x.strokeStyle = color; x.globalAlpha = 0.75 + f * 0.25; x.lineWidth = 0.45 + g * 0.7;
        x.beginPath(); x.moveTo(p0[0], p0[1]); x.lineTo(p1[0], p1[1]); x.stroke();
      }
      if (b < 0.16) {                           // fuzz past the outer edge
        const l = 0.7 + c * 1.8, sw = (f - 0.5) * 1.6;
        x.strokeStyle = color; x.globalAlpha = 0.55; x.lineWidth = 0.45;
        x.beginPath(); x.moveTo(outer[i][0] - n[0] * 0.4, outer[i][1] - n[1] * 0.4); x.lineTo(outer[i][0] + (n[0] + t[0] * sw) * l, outer[i][1] + (n[1] + t[1] * sw) * l); x.stroke();
      }
      if (printColor && c < 0.07) {             // a fleck of print left on the white core
        const k = 0.3 + d * 0.6;
        x.fillStyle = printColor; x.globalAlpha = 0.45;
        x.beginPath(); x.arc(inner[i][0] + n[0] * core[i] * k, inner[i][1] + n[1] * core[i] * k, 0.5 + g * 0.7, 0, TAU); x.fill();
      }
    }
    x.restore();
  }

  // ---------------- the piece ----------------
  class Piece {
    // o: id, poly (closed polygon in local units; origin = pivot), res (sprite px per unit), torn {edges, wander, jag, core,
    // notch}, paint(x, innerBBox, key, piece) (printed side, clipped to the inner outline), print (fleck colour), gloss,
    // curl (shading 0..1), shadow {h, blur, alpha}, alpha (whole piece: tape), noCore (tape, plastic), jit (role amplitude)
    constructor(o) {
      tiles();
      this.o = o; this.id = o.id; this.res = o.res || 1.5;
      this.geo = torn(o.poly, Object.assign({ id: o.id }, o.torn || {}));
      if (o.noCore) this.geo.inner = this.geo.outer;
      const bb = PEN.bbox(this.geo.outer), pad = 5;
      this.bb = bb;
      this.box = { x: bb.x - pad, y: bb.y - pad, w: bb.w + 2 * pad, h: bb.h + 2 * pad };
      this.R = Math.hypot(bb.w, bb.h) / 2;
      this.variants = new Map();
      this.shadow = this.buildShadow();
    }
    sprite(key = '') { let s = this.variants.get(key); if (!s) { s = this.render(key); this.variants.set(key, s); } return s; }
    render(key) {
      const { res, box, geo, o } = this;
      const c = mk(box.w * res, box.h * res), x = c.getContext('2d');
      x.setTransform(res, 0, 0, res, -box.x * res, -box.y * res);
      x.imageSmoothingQuality = 'high';
      const outer = PEN.toPath(geo.outer), inner = PEN.toPath(geo.inner), ib = PEN.bbox(geo.inner);
      if (!o.noCore) {
        x.fillStyle = o.coreColor || CORE; x.fill(outer);
        x.save(); x.clip(outer); x.globalAlpha = 0.5; x.fillStyle = fibrePattern(x); x.fillRect(box.x, box.y, box.w, box.h); x.restore();
      }
      x.save(); x.clip(outer); x.clip(inner);          // outer too: at sharp corners the inset outline can fold outside
      o.paint(x, ib, key, this);
      if (o.gloss) gloss(x, ib, o.gloss, o.id);
      x.restore();
      if (!o.noCore) fibres(x, geo, o.coreColor || CORE, K.rngOf(o.id, 'fib'), o.print);
      shade(x, outer, this.bb, o.curl == null ? 1 : o.curl);
      if (!o.noEdge) { x.lineWidth = 0.6; x.strokeStyle = 'rgba(70,50,30,0.25)'; x.stroke(outer); }
      return c;
    }
    buildShadow() {
      const sh = this.o.shadow || {}, blur = sh.blur == null ? 4.5 : sh.blur, res = Math.min(this.res, 0.8), pad = blur * 2.6 + 3;
      const box = { x: this.box.x - pad, y: this.box.y - pad, w: this.box.w + 2 * pad, h: this.box.h + 2 * pad };
      const a = mk(box.w * res, box.h * res), ax = a.getContext('2d');
      ax.setTransform(res, 0, 0, res, -box.x * res, -box.y * res); ax.fillStyle = sh.color || '#24160A'; ax.fill(PEN.toPath(this.geo.outer));
      const b = mk(a.width, a.height), bx = b.getContext('2d');
      bx.filter = `blur(${(blur * res).toFixed(2)}px)`; bx.drawImage(a, 0, 0);
      return { c: b, box, h: sh.h == null ? 6 : sh.h, alpha: sh.alpha == null ? 0.42 : sh.alpha };
    }
    // stop-motion jitter of this piece on drawing d: its own seed, so neighbours never shake in sync
    jitter(d, amp) {
      if (!(amp > 0)) return [0, 0, 0];
      const r = K.rngOf(this.id, 'jit', d);
      const amax = Math.min(0.8 * DEG, Math.atan(2.6 / Math.max(1, this.R)));   // big sheets turn less: corners move <= ~2.6 px
      return [(r() * 2 - 1) * 1.5 * amp, (r() * 2 - 1) * 1.5 * amp, (r() * 2 - 1) * amax * amp];
    }
    // p: x, y, rot, s, lift (0 on the board .. 1 high), alpha, jit (1 = ±1.5 px ±0.8°), d (drawing), key, zoom (camera,
    // for the blur in screen px), shadowK, after(x, piece) (drawn in the piece frame on top of the sprite)
    draw(ctx, p) {
      const s = p.s == null ? 1 : p.s, lift = K.clamp(p.lift || 0, 0, 1.5), al = p.alpha == null ? 1 : p.alpha;
      if (al <= 0.002 || s <= 0.002) return;
      const [jx, jy, ja] = this.jitter(p.d || 0, p.jit == null ? 1 : p.jit);
      const x = p.x + jx, y = p.y + jy, rot = (p.rot || 0) + ja;
      const S = this.shadow, h = S.h + lift * 60;
      if (!p.noShadow) {
        // a piece in the air (perspective drop) is drawn bigger and displaced; its shadow stays on the board where it lands
        const sx = p.shadowAt ? p.shadowAt[0] + jx : x, sy = p.shadowAt ? p.shadowAt[1] + jy : y, ss = p.shadowS || s;
        ctx.save();
        ctx.translate(sx + LIGHT[0] * h, sy + LIGHT[1] * h); ctx.rotate(rot); ctx.scale(ss, ss);
        const eb = lift * 16 * (p.zoom || 1);                 // higher = softer, but still clearly there
        if (eb > 0.6) ctx.filter = `blur(${eb.toFixed(1)}px)`;
        ctx.globalAlpha = al * S.alpha * (1 - 0.28 * Math.min(1, lift)) * (p.shadowK == null ? 1 : p.shadowK);
        ctx.drawImage(S.c, S.box.x, S.box.y, S.box.w, S.box.h);
        ctx.restore();
      }
      ctx.save();
      ctx.translate(x, y); ctx.rotate(rot); ctx.scale(s, s);
      ctx.globalAlpha = al * (this.o.alpha == null ? 1 : this.o.alpha);
      ctx.drawImage(this.sprite(p.key || ''), this.box.x, this.box.y, this.box.w, this.box.h);
      if (p.after) { ctx.globalAlpha = al; p.after(ctx, this); }
      ctx.restore();
      return [x, y, rot];
    }
  }

  // ---------------- masking tape ----------------
  // a strip L x w with serrated torn ends (slanted), crepe texture, translucent
  function tapePiece(id, L, w, o = {}) {
    const r = K.rngOf(id, 'tape'), h = w / 2, P = [];
    const s1 = (r() - 0.5) * 0.5, s2 = (r() - 0.5) * 0.5;             // end slant (dx per dy)
    const end = (xc, slant, from, to, dir) => {
      const n = Math.max(5, Math.round(Math.abs(to - from) / 3.6));
      for (let i = 0; i <= n; i++) { const y = from + (to - from) * i / n, tooth = (i % 2 ? 2.4 : -0.6) + (r() - 0.5) * 1.8; P.push([xc + slant * y + dir * tooth, y]); }
    };
    end(L / 2, s2, -h, h, 1);
    end(-L / 2, s1, h, -h, -1);
    const col = o.color || '#E8DCB0';
    return new Piece({ id, poly: P, res: o.res || 1.5, noCore: true, alpha: o.alpha == null ? 0.84 : o.alpha, noEdge: true, curl: 0.5,
      torn: { edges: [0], wander: 0 }, shadow: { h: 1.6, blur: 1.6, alpha: 0.3 },
      paint: (x, b) => {
        x.fillStyle = col; x.fillRect(b.x - 2, b.y - 2, b.w + 4, b.h + 4);
        const rr = K.rngOf(id, 'crepe');
        x.lineWidth = 0.7;
        for (let k = b.x; k < b.x + b.w; k += 1.6 + rr() * 2.4) { x.strokeStyle = rr() < 0.5 ? 'rgba(255,255,255,0.22)' : 'rgba(120,100,60,0.13)'; x.beginPath(); x.moveTo(k + (rr() - 0.5) * 2, b.y); x.lineTo(k + (rr() - 0.5) * 2, b.y + b.h); x.stroke(); }
        x.fillStyle = 'rgba(120,95,50,0.16)'; x.fillRect(b.x, b.y, b.w, 1.4); x.fillRect(b.x, b.y + b.h - 1.4, b.w, 1.4);
        x.save(); x.globalAlpha = 0.4; x.fillStyle = fibrePattern(x); x.fillRect(b.x, b.y, b.w, b.h); x.restore();
        if (rr() < 0.7) { const cx = b.x + b.w * (0.2 + rr() * 0.6); x.strokeStyle = 'rgba(255,255,255,0.35)'; x.lineWidth = 1.2; x.beginPath(); x.moveTo(cx, b.y); x.lineTo(cx + (rr() - 0.5) * 30, b.y + b.h); x.stroke(); }
      } });
  }

  // ---------------- polygons ----------------
  // rectangle with jittered corners (hand-cut): w x h centred on (cx, cy)
  function quad(w, h, jit, seed, cx = 0, cy = 0) {
    const r = K.rngOf('quad', seed), j = () => (r() - 0.5) * 2 * jit;
    return [[cx - w / 2 + j(), cy - h / 2 + j()], [cx + w / 2 + j(), cy - h / 2 + j()], [cx + w / 2 + j(), cy + h / 2 + j()], [cx - w / 2 + j(), cy + h / 2 + j()]];
  }
  const circle = (R, n = 96, cx = 0, cy = 0) => { const P = []; for (let i = 0; i < n; i++) { const a = i / n * TAU; P.push([cx + Math.cos(a) * R, cy + Math.sin(a) * R]); } return P; };

  // ---------------- outline of a drawing (cut around anything painted on a canvas) ----------------
  // src canvas -> closed polygon in src px around everything with alpha, dilated by margin and closed (concavities
  // narrower than ~2*close are bridged, like scissors and fingers do). cell = grid px.
  function outlineOf(src, o = {}) {
    const cell = o.cell || 4, margin = o.margin == null ? 16 : o.margin, close = o.close == null ? 24 : o.close;
    const padC = Math.ceil((margin + close) / cell) + 3;
    const gw = Math.ceil(src.width / cell) + padC * 2, gh = Math.ceil(src.height / cell) + padC * 2;
    const sm = mk(Math.ceil(src.width / cell), Math.ceil(src.height / cell)), sx = sm.getContext('2d');
    sx.imageSmoothingEnabled = true; sx.imageSmoothingQuality = 'high';
    sx.drawImage(src, 0, 0, sm.width, sm.height);
    const a = sx.getImageData(0, 0, sm.width, sm.height).data;
    const M = new Uint8Array(gw * gh);
    for (let y = 0; y < sm.height; y++) for (let x = 0; x < sm.width; x++) if (a[(y * sm.width + x) * 4 + 3] > 6) M[(y + padC) * gw + x + padC] = 1;
    const dist = (mask, inv) => {            // chamfer 3-4 distance to the nearest cell where mask == (inv ? 0 : 1)
      const D = new Float32Array(gw * gh), INF = 1e9;
      for (let i = 0; i < gw * gh; i++) D[i] = (inv ? !mask[i] : mask[i]) ? 0 : INF;
      for (let y = 0; y < gh; y++) for (let x = 0; x < gw; x++) {
        const i = y * gw + x; let v = D[i];
        if (x > 0) v = Math.min(v, D[i - 1] + 3);
        if (y > 0) { v = Math.min(v, D[i - gw] + 3); if (x > 0) v = Math.min(v, D[i - gw - 1] + 4); if (x < gw - 1) v = Math.min(v, D[i - gw + 1] + 4); }
        D[i] = v;
      }
      for (let y = gh - 1; y >= 0; y--) for (let x = gw - 1; x >= 0; x--) {
        const i = y * gw + x; let v = D[i];
        if (x < gw - 1) v = Math.min(v, D[i + 1] + 3);
        if (y < gh - 1) { v = Math.min(v, D[i + gw] + 3); if (x < gw - 1) v = Math.min(v, D[i + gw + 1] + 4); if (x > 0) v = Math.min(v, D[i + gw - 1] + 4); }
        D[i] = v;
      }
      return D;
    };
    const d1 = dist(M, false), big = new Uint8Array(gw * gh), R1 = (margin + close) / cell * 3;
    for (let i = 0; i < gw * gh; i++) big[i] = d1[i] <= R1 ? 1 : 0;
    const d2 = dist(big, true), fin = new Uint8Array(gw * gh), R2 = close / cell * 3;
    for (let i = 0; i < gw * gh; i++) fin[i] = d2[i] > R2 ? 1 : 0;
    // largest 4-connected component
    const lab = new Int32Array(gw * gh); let best = 0, bestN = 0, cur = 0;
    for (let i = 0; i < gw * gh; i++) {
      if (!fin[i] || lab[i]) continue;
      cur++; let n = 0; const st = [i]; lab[i] = cur;
      while (st.length) { const j = st.pop(); n++; const x = j % gw, y = (j - x) / gw;
        for (const k of [x > 0 ? j - 1 : -1, x < gw - 1 ? j + 1 : -1, y > 0 ? j - gw : -1, y < gh - 1 ? j + gw : -1]) if (k >= 0 && fin[k] && !lab[k]) { lab[k] = cur; st.push(k); } }
      if (n > bestN) { bestN = n; best = cur; }
    }
    const inside = (x, y) => x >= 0 && y >= 0 && x < gw && y < gh && lab[y * gw + x] === best;
    // Moore-neighbour tracing of the outer boundary (clockwise, y down)
    let s0 = -1; for (let i = 0; i < gw * gh; i++) if (lab[i] === best) { s0 = i; break; }
    const DIRS = [[1, 0], [1, 1], [0, 1], [-1, 1], [-1, 0], [-1, -1], [0, -1], [1, -1]];
    const sx0 = s0 % gw, sy0 = (s0 - sx0) / gw;
    const pts = [[sx0, sy0]];
    let cx = sx0, cy = sy0, back = 4;            // we entered the start from the west (raster scan)
    for (let guard = 0; guard < gw * gh * 4; guard++) {
      let found = -1;
      for (let k = 1; k <= 8; k++) { const dIdx = (back + k) % 8; if (inside(cx + DIRS[dIdx][0], cy + DIRS[dIdx][1])) { found = dIdx; break; } }
      if (found < 0) break;
      cx += DIRS[found][0]; cy += DIRS[found][1];
      back = (found + 4) % 8;                    // direction pointing back to where we came from
      if (cx === sx0 && cy === sy0) break;
      pts.push([cx, cy]);
    }
    let P = pts.map(([x, y]) => [(x - padC + 0.5) * cell, (y - padC + 0.5) * cell]);
    P = smoothPts(P, 2);
    return resampleClosed(P, o.step || 3);
  }

  // ---------------- board, light ----------------
  let BOARD = null;
  function makeBoard(o) {
    const ext = o.ext || [-1700, -1150, 3400, 2300];               // world rect the camera can ever see
    const low = mk(ext[2] / 8, ext[3] / 8), lx = low.getContext('2d');
    lx.fillStyle = o.color; lx.fillRect(0, 0, low.width, low.height);
    blotches(lx, 0, 0, low.width, low.height, 'board1', 18, 0.045);
    blotches(lx, 0, 0, low.width, low.height, 'board2', 60, 0.035);
    const T = 512, fine = mk(T, T), fx = fine.getContext('2d'), r = K.rngOf('board', 'fine');
    fx.lineCap = 'round';
    for (let i = 0; i < 1100; i++) {                                // kraft fibres: short, fine, mostly one direction
      const x0 = r() * T, y0 = r() * T, a = 0.15 + (r() - 0.5) * 0.7, l = 4 + r() * 16, dark = r() < 0.7;
      fx.strokeStyle = dark ? `rgba(80,52,25,${0.05 + r() * 0.1})` : `rgba(255,236,200,${0.04 + r() * 0.07})`; fx.lineWidth = 0.4 + r() * 0.8;
      for (const [ox, oy] of [[0, 0], [-T, 0], [T, 0], [0, -T], [0, T]]) { fx.beginPath(); fx.moveTo(x0 + ox, y0 + oy); fx.lineTo(x0 + ox + Math.cos(a) * l, y0 + oy + Math.sin(a) * l); fx.stroke(); }
    }
    for (let i = 0; i < 2600; i++) { fx.fillStyle = r() < 0.7 ? `rgba(60,38,18,${0.1 + r() * 0.25})` : `rgba(255,240,210,${0.15 + r() * 0.25})`; const s = 0.6 + r() * 1.6; fx.fillRect(r() * T, r() * T, s, s * (0.6 + r())); }
    BOARD = { low, fine, ext, color: o.color };
  }
  function board(ctx, cam) {
    const b = BOARD, hw = G.CW / 2 / cam.zoom + 60, hh = G.CH / 2 / cam.zoom + 60;
    ctx.fillStyle = b.color; ctx.fillRect(cam.x - hw, cam.y - hh, hw * 2, hh * 2);
    ctx.save(); ctx.imageSmoothingEnabled = true; ctx.drawImage(b.low, b.ext[0], b.ext[1], b.ext[2], b.ext[3]); ctx.restore();
    const p = ctx.createPattern(b.fine, 'repeat');
    ctx.fillStyle = p; ctx.fillRect(cam.x - hw, cam.y - hh, hw * 2, hh * 2);
  }
  // desk lamp + vignette + stop-motion exposure flicker (one value per drawing)
  function light(ctx, d, o = {}) {
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    const W = G.CW, H = G.CH;
    const g = ctx.createRadialGradient(W * 0.32, H * 0.22, Math.min(W, H) * 0.1, W * 0.5, H * 0.55, Math.hypot(W, H) * 0.66);
    g.addColorStop(0, 'rgba(255,244,215,0.10)'); g.addColorStop(0.55, 'rgba(0,0,0,0)'); g.addColorStop(1, 'rgba(30,15,0,0.30)');
    ctx.fillStyle = g; ctx.fillRect(0, 0, W, H);
    const f = (K.rngOf('flicker', d)() * 2 - 1) * (o.flicker == null ? 1 : o.flicker);
    ctx.fillStyle = f > 0 ? `rgba(255,248,230,${(0.035 * f).toFixed(4)})` : `rgba(25,12,0,${(-0.03 * f).toFixed(4)})`;
    ctx.fillRect(0, 0, W, H);
  }

  // ---------------- stop-motion timing ----------------
  // hop poses: keys = [[drawing offset, pose], ...]; returns the pose held at drawing d (no in-betweens)
  function hop(d, d0, keys) {
    let cur = null;
    for (const [k, pose] of keys) if (d >= d0 + k) cur = pose;
    return cur;
  }

  G.CL = { Piece, torn, tapePiece, quad, circle, outlineOf, makeBoard, board, light, hop, mk, LIGHT, CORE, DEG,
    paintSolid, paintHalftone, paintNewsprint, paintGrid, paintStripes, paintSunburst, toneRadial, toneLinear, tonePhoto, toneLandscape,
    fakeWord, fibrePattern, blotches, tiles: () => { tiles(); return { FIBRE, SPECK }; }, resampleClosed, smoothPts };
})(window);
