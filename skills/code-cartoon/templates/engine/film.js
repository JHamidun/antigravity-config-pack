// film.js — a reusable film look for 2D canvas pages: grain, dust, hairs, scratches, gate weave, exposure flicker,
// vignette with a rounded gate, iris in / out. Lifted from the rubber-hose style test (./video-jobs/2026-10-05-style-
// rubberhose/engine/rh.js, FILM + RH.iris), with the style taken out. Deterministic: every random number comes from
// K.rngOf(seed, frame or drawing number) and nothing is kept between frames, so renderAt can run in any order
// (still.py --det). Load after core.js: ?js=../engine/film.js on the pencil page, or a <script> in your own page.
//
//   SETUP:     F = FILM.make(ctx, CW, CH, { scratches: [...], hairs: [...] })     // ~0.3 s: grain tiles + vignette
//   renderAt:  ...draw the frame into ctx...;  F.apply(ctx, t)                       // in place, on the finished frame
//              or draw into an offscreen canvas and F.apply(ctx, t, { src })         // compose src -> ctx
//              env multiplies each effect for this moment (0..1): F.apply(ctx, t, { env: { scratch: 0, dust: 0.3 } })
//   iris:      FILM.iris(ctx, CW, CH, cx, cy, r) — black outside a circle with a soft edge; r = FILM.irisFull(CW, CH,
//              cx, cy) is fully open, 0 closed. Draw it as part of the picture (before F.apply): the iris is a camera move.
//
// Options of FILM.make (all optional; numbers are the rubber-hose test's):
//   seed: 'film'           another seed = another take of the same effects (grain tiles, dust, weave, flicker)
//   fps: 24                film frame f = round(t * fps): weave, flicker, dust, scratches and hairs change per film frame
//   grain: 0.34            overlay strength (0 = off); grainPer: 'drawing' (default: a new grain 12 times a second, also on
//                          a frozen poster) | 'frame' (24/s: livelier, but H.264 needs far more bits: 48 MB instead of ~33 MB
//                          on the 10 s test — grain is the main lever of the file size, together with render.py --crf)
//   grainMix: [0.18, 1.45] fine (1 px) vs clumped (blurred 2-3 px) noise; grainContrast: 30; grainTiles: 6 (seamless 512²)
//   weave: [1.25, 2.1]     gate weave amplitude x, y in px (whole-pixel shifts: no resampling blur); [0, 0] = off
//   flicker: 0.05          exposure breathing: darkest frame = this much black on top
//   dust: 1                specks per frame (~0..5 at 1); dustWhite: 0.3 share of white specks (dirt on the negative)
//   scratches: [{ id, f0, f1, x, drift, w, a, dark }]   vertical scratches living from film frame f0 to f1, drifting by
//                          `drift` px per frame, width w, alpha a, dark (print) or light (negative); FILM.scratchEvents()
//                          makes a seeded list
//   hairs: [{ id, f0, f1, pts, w, white }]               curly hairs in the gate (pts = control points, smoothed)
//   vignette: 0.40         corner darkening (0 = off), from vignetteStart: 0.42 of the half-diagonal
//   gate: 30               corner radius of the rounded gate in px (0 = square frame, no gate); gateEdge: 0.18 darker rim
(function (G) {
  'use strict';
  const K = G.K, TAU = Math.PI * 2;
  const DEF = { seed: 'film', fps: 24, grain: 0.34, grainPer: 'drawing', grainMix: [0.18, 1.45], grainContrast: 30, grainTiles: 6,
    weave: [1.25, 2.1], flicker: 0.05, dust: 1, dustWhite: 0.3, scratches: [], hairs: [], vignette: 0.40, vignetteStart: 0.42,
    gate: 30, gateEdge: 0.18 };

  function gaussOf(r) { let u = 0; while (u === 0) u = r(); const v = r(); return Math.sqrt(-2 * Math.log(u)) * Math.cos(TAU * v); }
  // Catmull-Rom through the control points of a hair (a smooth curl, not a zigzag)
  function smoothPts(C, n = 8) {
    if (G.PEN && G.PEN.spline) return G.PEN.spline(C, n);
    const out = [];
    for (let i = 0; i < C.length - 1; i++) {
      const p0 = C[Math.max(0, i - 1)], p1 = C[i], p2 = C[i + 1], p3 = C[Math.min(C.length - 1, i + 2)];
      for (let k = 0; k < n; k++) {
        const t = k / n, t2 = t * t, t3 = t2 * t;
        out.push([0, 1].map(j => 0.5 * (2 * p1[j] + (-p0[j] + p2[j]) * t + (2 * p0[j] - 5 * p1[j] + 4 * p2[j] - p3[j]) * t2 + (-p0[j] + 3 * p1[j] - 3 * p2[j] + p3[j]) * t3)));
      }
    }
    out.push(C[C.length - 1]);
    return out;
  }
  const canvas2d = (w, h) => { const c = document.createElement('canvas'); c.width = w; c.height = h; return c; };

  function make(ctx, W, H, opts = {}) {
    const o = Object.assign({}, DEF, opts);
    const F = { W, H, opt: o };
    // grain tiles: seamless 512² gaussian noise, fine + 3x3-binomial-blurred (1-2 px clumps), mean 128 (overlay-neutral)
    const S = 512;
    F.tiles = [];
    if (o.grain > 0) for (let k = 0; k < o.grainTiles; k++) {
      const r = K.rngOf(o.seed, 'grain', k), a = new Float32Array(S * S), b = new Float32Array(S * S);
      for (let i = 0; i < S * S; i++) a[i] = gaussOf(r);
      for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) {
        let s = 0;
        for (let j = -1; j <= 1; j++) for (let i = -1; i <= 1; i++) s += a[((y + j + S) % S) * S + ((x + i + S) % S)] * (i ? 1 : 2) * (j ? 1 : 2);
        b[y * S + x] = s / 16;
      }
      const cv = canvas2d(S, S), x2 = cv.getContext('2d'), img = x2.createImageData(S, S);
      for (let i = 0; i < S * S; i++) {
        const v = Math.max(0, Math.min(255, 128 + (o.grainMix[0] * a[i] + o.grainMix[1] * b[i]) * o.grainContrast));
        img.data[i * 4] = img.data[i * 4 + 1] = img.data[i * 4 + 2] = v; img.data[i * 4 + 3] = 255;
      }
      x2.putImageData(img, 0, 0);
      F.tiles.push(ctx.createPattern(cv, 'repeat'));
    }
    // vignette x rounded gate in ONE black-alpha canvas: drawn with source-over it multiplies the picture by v·gate
    if (o.vignette > 0 || o.gate > 0) {
      const cv = canvas2d(W, H), x = cv.getContext('2d'), img = x.createImageData(W, H), R = o.gate, cxm = W / 2, cym = H / 2, diag = Math.hypot(cxm, cym);
      for (let y = 0; y < H; y++) for (let xx = 0; xx < W; xx++) {
        const dd = Math.hypot(xx + 0.5 - cxm, (y + 0.5 - cym) * 1.12) / diag;                  // slightly taller falloff
        const v = 1 - o.vignette * Math.pow(K.clamp((dd - o.vignetteStart) / 0.62), 1.7);
        let gate = 1, edge = 1;
        if (R > 0) {                                                                         // distance to the rounded rect, soft 3 px edge
          const qx = Math.max(R - (xx + 0.5), (xx + 0.5) - (W - R), 0), qy = Math.max(R - (y + 0.5), (y + 0.5) - (H - R), 0);
          gate = K.clamp(0.5 - (Math.hypot(qx, qy) - R) / 3);
          edge = 1 - o.gateEdge * Math.max(0, 1 - Math.min(xx, y, W - 1 - xx, H - 1 - y) / 6);
        }
        img.data[(y * W + xx) * 4 + 3] = Math.round(255 * (1 - v * gate * edge));
      }
      x.putImageData(img, 0, 0);
      F.vg = cv;
    }
    F.scratches = o.scratches.slice();
    F.hairs = o.hairs.map(h => Object.assign({}, h, { pts: smoothPts(h.pts, 8) }));
    let buf = null;                                                                       // copy of the frame for in-place weave

    // per-frame offsets of the gate weave: a slow wander + jitter, whole pixels
    F.weave = (f, amt = 1) => {
      if (!amt || !(o.weave[0] || o.weave[1])) return [0, 0];
      const r = K.rngOf(o.seed, 'weave', f);
      const x = (Math.sin(f * 0.71 + 1.3) * 0.55 + Math.sin(f * 1.93) * 0.25 + (r() - 0.5) * 0.9) * o.weave[0] * amt;
      const y = (Math.sin(f * 0.47 + 0.4) * 0.5 + Math.sin(f * 1.37 + 2.0) * 0.25 + (r() - 0.5) * 1.0) * o.weave[1] * amt;
      return [Math.round(x), Math.round(y)];
    };

    // t: seconds; a.src: canvas holding the picture (default: ctx's own canvas, in place); a.env: per-effect multipliers
    F.apply = (c, t, a = {}) => {
      const env = Object.assign({ grain: 1, weave: 1, flicker: 1, dust: 1, scratch: 1 }, a.env || {});
      const f = Math.round(t * o.fps);
      c.save();
      c.setTransform(1, 0, 0, 1, 0, 0); c.globalAlpha = 1; c.globalCompositeOperation = 'source-over'; c.filter = 'none';
      const [wx, wy] = F.weave(f, env.weave);
      let src = a.src || null;
      if (!src && (wx || wy)) {                                   // in place + weave: keep a copy, then redraw it shifted
        if (!buf || buf.width !== W || buf.height !== H) buf = canvas2d(W, H);
        const bx = buf.getContext('2d'); bx.setTransform(1, 0, 0, 1, 0, 0); bx.globalAlpha = 1; bx.globalCompositeOperation = 'copy';
        bx.drawImage(c.canvas, 0, 0); bx.globalCompositeOperation = 'source-over';
        src = buf;
      }
      if (src) {
        if (wx || wy) { c.fillStyle = '#000'; c.fillRect(0, 0, W, H); }
        c.drawImage(src, wx, wy);
      }
      // scratches: vertical lines that live over a run of frames, drift a little and flicker per frame
      if (env.scratch > 0) for (const s of F.scratches) {
        if (f < s.f0 || f > s.f1) continue;
        const r = K.rngOf(o.seed, 'scr', s.id, f);
        if (r() < 0.18) continue;                                 // drops out on some frames
        const x0 = s.x + (f - s.f0) * (s.drift || 0) + (r() - 0.5) * 2.2, al = (0.35 + 0.5 * r()) * (s.a == null ? 0.5 : s.a) * env.scratch;
        const y0 = r() < 0.4 ? r() * H * 0.5 : 0, y1 = r() < 0.4 ? H * (0.5 + r() * 0.5) : H;
        c.globalAlpha = al; c.strokeStyle = s.dark ? '#1a1a1a' : '#fbfbf6'; c.lineWidth = (s.w || 1.4) * (0.7 + r() * 0.6);
        c.beginPath(); c.moveTo(x0, y0);
        for (let y = y0; y <= y1; y += 60) c.lineTo(x0 + Math.sin(y / 140 + (s.id || 0) * 3) * 1.2, y);
        c.stroke(); c.globalAlpha = 1;
      }
      // dust: a few specks per frame, mostly black (dirt on the print), some white; hairs stay a few frames
      if (env.dust > 0 && o.dust > 0) {
        const r = K.rngOf(o.seed, 'dust', f), dens = o.dust * env.dust, n = Math.floor(r() * 4.6 * dens + r() * 0.8 * dens);
        const xs = [];
        for (let i = 0; i < Math.max(6, n); i++) xs.push([r(), r(), r(), r(), r(), r()]);   // draw all random numbers first
        for (let i = 0; i < n; i++) {
          const [a1, b1, c2, d2, e2, g2] = xs[i];
          const x = a1 * W, y = b1 * H, rad = (0.9 + Math.pow(c2, 3) * 4.2) * (env.dust < 1 ? 0.8 : 1), white = d2 < o.dustWhite;
          c.fillStyle = white ? 'rgba(250,250,244,0.85)' : 'rgba(14,14,14,0.85)';
          c.beginPath(); c.ellipse(x, y, rad, rad * (0.55 + e2 * 0.6), g2 * 3, 0, TAU); c.fill();
          if (c2 > 0.7) { c.beginPath(); c.moveTo(x + rad * 1.6, y + rad * 0.3); c.ellipse(x + rad * 1.1, y + rad * 0.3, rad * 0.6, rad * 0.45, 0, 0, TAU); c.fill(); }
        }
        for (const h of F.hairs) {
          if (f < h.f0 || f > h.f1) continue;
          const r2 = K.rngOf(o.seed, 'hair', h.id, f);
          c.strokeStyle = h.white ? 'rgba(245,245,238,0.8)' : 'rgba(16,16,16,0.82)'; c.lineWidth = h.w || 1.2; c.lineCap = 'round';
          const dx = Math.round((r2() - 0.5) * 3), dy = Math.round((r2() - 0.5) * 3);
          c.beginPath(); h.pts.forEach(([x, y], i) => (i ? c.lineTo(x + dx, y + dy) : c.moveTo(x + dx, y + dy))); c.stroke();
        }
      }
      // grain: one tile at a seeded whole-pixel offset, overlay (strongest in the mid greys, blacks stay crushed)
      if (env.grain > 0 && F.tiles.length) {
        const gseed = a.grainSeed != null ? a.grainSeed : o.grainPer === 'frame' ? 'f' + f : 'd' + K.dOf(t);
        const r = K.rngOf(o.seed, 'grainf', gseed), k = Math.floor(r() * F.tiles.length), ox = Math.floor(r() * 512), oy = Math.floor(r() * 512);
        const pat = F.tiles[k]; pat.setTransform(new DOMMatrix([1, 0, 0, 1, ox, oy]));
        c.globalCompositeOperation = 'overlay'; c.globalAlpha = o.grain * env.grain; c.fillStyle = pat; c.fillRect(0, 0, W, H);
        c.globalCompositeOperation = 'source-over'; c.globalAlpha = 1;
      }
      // flicker: the exposure breathes frame to frame (a slow wander + a jump now and then)
      if (env.flicker > 0 && o.flicker > 0) {
        const r = K.rngOf(o.seed, 'flick', f), v = 0.5 + 0.5 * Math.sin(f * 0.9 + 0.7) * 0.6 + (r() - 0.5) * 0.8;
        const al = K.clamp(o.flicker * env.flicker * (0.35 + v));
        c.fillStyle = `rgba(0,0,0,${al.toFixed(4)})`; c.fillRect(0, 0, W, H);
      }
      if (F.vg) c.drawImage(F.vg, 0, 0);                         // vignette + rounded gate (does not weave)
      c.restore();
    };
    return F;
  }

  // a seeded list of scratches: about `perSecond` per second between t0 and t1 (keep the poster clean: t1 = poster start)
  function scratchEvents(seed, t0, t1, o = {}) {
    const fps = o.fps || 24, W = o.W || 1920, r = K.rngOf(seed, 'scratch-events'), out = [];
    const n = Math.round((t1 - t0) * (o.perSecond == null ? 0.6 : o.perSecond));
    for (let i = 0; i < n; i++) {
      const vals = [r(), r(), r(), r(), r(), r()];             // all numbers first: changing one field keeps the others
      const f0 = Math.round((t0 + vals[0] * (t1 - t0)) * fps), len = 3 + Math.round(vals[1] * 18);
      out.push({ id: i + 1, f0, f1: Math.min(Math.round(t1 * fps) - 1, f0 + len), x: 40 + vals[2] * (W - 80), drift: (vals[3] - 0.5) * 1.6,
        w: 1 + vals[4] * 1.6, a: 0.35 + vals[5] * 0.4, dark: vals[5] < 0.6 });
    }
    return out;
  }

  // iris: black outside a circle with a soft edge (soft px); a camera effect, drawn as part of the picture
  function irisFull(W, H, cx, cy) { return Math.hypot(Math.max(cx, W - cx), Math.max(cy, H - cy)) + 8; }
  function iris(c, W, H, cx, cy, r, o = {}) {
    if (r >= irisFull(W, H, cx, cy)) return;
    const col = o.color || '#060606', soft = o.soft == null ? 6 : o.soft;
    c.save(); c.setTransform(1, 0, 0, 1, 0, 0); c.globalAlpha = 1; c.globalCompositeOperation = 'source-over';
    const p = new Path2D(); p.rect(-20, -20, W + 40, H + 40); p.moveTo(cx + Math.max(0, r), cy); p.arc(cx, cy, Math.max(0, r), 0, TAU, true);
    c.fillStyle = col; c.fill(p);
    if (r > 0 && soft > 0) {
      const g = c.createRadialGradient(cx, cy, Math.max(0, r - soft), cx, cy, r + 0.5);
      const rgb = col.length === 7 ? [1, 3, 5].map(i => parseInt(col.slice(i, i + 2), 16)).join(',') : '6,6,6';
      g.addColorStop(0, `rgba(${rgb},0)`); g.addColorStop(1, `rgba(${rgb},1)`);
      c.fillStyle = g; c.beginPath(); c.arc(cx, cy, r + 0.5, 0, TAU); c.fill();
    }
    c.restore();
  }

  G.FILM = { make, scratchEvents, iris, irisFull, DEF };
})(window);
