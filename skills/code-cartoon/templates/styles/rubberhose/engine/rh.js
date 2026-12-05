// rh.js — «Мульт 1930-х» (rubber hose) kit for the code-cartoon engine.
// Drawing layer (on twos): clean ink outlines that boil a little per drawing (RH.d), flat cel greys, noodle limbs with
// no elbows, puffy white gloves, big black shoes, pie-cut eyes, a starburst, take lines, the iris, Art Deco ornaments
// and lettering with a block shadow; everything bobs to the beat through the caller's transforms.
// Film layer (on ONES, 24/s, seeded by the film frame f): grain, dust, hairs, scratches, flicker, gate weave, vignette and
// the rounded projector gate — the camera exposed every drawing on two different frames of film.
// Everything is a function of (drawing number, film frame): no Math.random, no clocks, no state between frames
// (the page's drawing cache is keyed by the drawing number and returns exactly what a fresh draw would).
(function (G) {
  'use strict';
  const K = G.K, P = G.PEN;

  // cel greys of a black-and-white cartoon on panchromatic film; ink slightly crushed, «white» is warm-neutral film white
  const PAL = {
    ink: '#121212', g1: '#3a3a38', g2: '#666561', g3: '#93928c', g4: '#bebdb6', g5: '#d9d8d1', paper: '#e9e8e1', white: '#f5f4ef',
    yolk: '#d3d1c4', black: '#060606',
  };
  const RH = { PAL, d: 0 };                 // RH.d: drawing number that seeds the boil (the page sets it per drawing)
  const TAU = Math.PI * 2;

  // ---------------------------------------------------------------- geometry
  // stadium (capsule) between a and b with radius r, as a closed polygon
  function capsule(a, b, r, n = 10) {
    const ang = Math.atan2(b[1] - a[1], b[0] - a[0]), out = [];
    for (let i = 0; i <= n; i++) { const t = ang - Math.PI / 2 + Math.PI * i / n; out.push([b[0] + Math.cos(t) * r, b[1] + Math.sin(t) * r]); }   // round tip at b
    for (let i = 0; i <= n; i++) { const t = ang + Math.PI / 2 + Math.PI * i / n; out.push([a[0] + Math.cos(t) * r, a[1] + Math.sin(t) * r]); }   // round end at a
    out.push(out[0]);
    return out;
  }
  function ell(cx, cy, rx, ry, rot = 0, n = 0) { return P.ellipse(cx, cy, rx, ry, rot, 0, TAU, n || Math.max(20, Math.round((rx + ry) / 2.2))); }
  // pointed leaf (lens) centred at (qx, qy), half-length len, half-width wd, angle a (from hero_egg.js)
  function lens(qx, qy, len, wd, a) {
    const ca = Math.cos(a), sa = Math.sin(a), out = [];
    const pt = (u, side) => { const x = u * len, y = side * wd * Math.sqrt(Math.max(0, 1 - u * u)) * (1 - 0.25 * u); return [qx + x * ca - y * sa, qy + x * sa + y * ca]; };
    for (let k = 0; k <= 16; k++) out.push(pt(k / 8 - 1, -1));
    for (let k = 15; k >= 1; k--) out.push(pt(k / 8 - 1, 1));
    out.push(out[0]);
    return out;
  }
  function polyLen(p) { let s = 0; for (let i = 1; i < p.length; i++) s += Math.hypot(p[i][0] - p[i - 1][0], p[i][1] - p[i - 1][1]); return s; }

  // ---------------------------------------------------------------- boil
  // a traced cel differs a little from drawing to drawing: points move along the normal by a periodic sum of two sines
  // whose phases come from (id, RH.d) — seamless on closed shapes, frozen when the page freezes RH.d (the poster)
  function jit(pts, id, amp) {
    if (!amp || pts.length < 3) return pts;
    const r = K.rngOf('jit', id, RH.d);
    const p1 = r() * TAU, p2 = r() * TAU, k1 = 2 + Math.floor(r() * 3), k2 = 6 + Math.floor(r() * 4);
    const L = polyLen(pts) || 1, n = pts.length, out = new Array(n);
    const closed = Math.abs(pts[0][0] - pts[n - 1][0]) < 1e-6 && Math.abs(pts[0][1] - pts[n - 1][1]) < 1e-6;
    let s = 0;
    for (let i = 0; i < n; i++) {
      if (i) s += Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]);
      const a = pts[i > 0 ? i - 1 : (closed ? n - 2 : 0)];
      const b = pts[i < n - 1 ? i + 1 : (closed ? 1 : n - 1)];
      let tx = b[0] - a[0], ty = b[1] - a[1]; const tl = Math.hypot(tx, ty) || 1; tx /= tl; ty /= tl;
      const u = s / L, o = amp * (Math.sin(TAU * k1 * u + p1) * 0.65 + Math.sin(TAU * k2 * u + p2) * 0.35);
      out[i] = [pts[i][0] - ty * o, pts[i][1] + tx * o];
    }
    return out;
  }

  // ---------------------------------------------------------------- ink
  function stroke(c, path, w, col) {
    c.lineWidth = w; c.strokeStyle = col || PAL.ink; c.lineJoin = 'round'; c.lineCap = 'round'; c.stroke(path);
  }
  // filled cel with an ink outline. o: fill, w (outline), id, boil (amplitude in current units), line (colour), open
  function shape(c, pts, o = {}) {
    const q = jit(pts, o.id || 'shape', o.boil == null ? 0.7 : o.boil);
    const path = P.toPath(q, !o.open);
    if (o.fill) { c.fillStyle = o.fill; c.fill(path); }
    if (o.w) stroke(c, path, o.w, o.line);
    return path;
  }
  function line(c, pts, o = {}) {
    const q = jit(pts, o.id || 'line', o.boil == null ? 0.5 : o.boil);
    stroke(c, P.toPath(q, false), o.w || 3, o.line);
  }
  // union silhouette of white parts: thick ink strokes of every part first, then the fills on top (inner outlines vanish),
  // then the detail lines — the cel look of gloves (a glove is 5 overlapping blobs with ONE outline)
  function silhouette(c, parts, fill, w, id, boil = 0.5) {
    const paths = parts.map((p, i) => P.toPath(jit(p, id + 'p' + i, boil), true));
    c.lineJoin = 'round'; c.lineCap = 'round';
    for (const p of paths) stroke(c, p, w * 2);
    c.fillStyle = fill;
    for (const p of paths) c.fill(p);
    return paths;
  }

  // ---------------------------------------------------------------- noodle limbs
  // cubic from a to b that bows sideways: bend = share of the chord (+ = to the left of a->b), bend2 for an S-curve
  function hosePts(a, b, bend, bend2 = bend, n = 26) {
    const dx = b[0] - a[0], dy = b[1] - a[1], L = Math.hypot(dx, dy) || 1, nx = -dy / L, ny = dx / L;
    const c1 = [a[0] + dx / 3 + nx * bend * L, a[1] + dy / 3 + ny * bend * L];
    const c2 = [a[0] + dx * 2 / 3 + nx * bend2 * L, a[1] + dy * 2 / 3 + ny * bend2 * L];
    const pts = [];
    for (let i = 0; i <= n; i++) {
      const u = i / n, v = 1 - u, A = v * v * v, B = 3 * v * v * u, C = 3 * v * u * u, D = u * u * u;
      pts.push([A * a[0] + B * c1[0] + C * c2[0] + D * b[0], A * a[1] + B * c1[1] + C * c2[1] + D * b[1]]);
    }
    return { pts, endAng: Math.atan2(b[1] - c2[1], b[0] - c2[0]) };
  }
  function hose(c, a, b, bend, w, id, bend2) {
    const h = hosePts(a, b, bend, bend2);
    line(c, h.pts, { w, id, boil: 0.45 });
    return h;
  }

  // ---------------------------------------------------------------- white glove
  // (x, y) = wrist, ang = direction wrist -> fingers, s = scale, kind 'open' (waving palm) | 'fist' (grips a handle that
  // runs along local y). Local frame: +x toward the fingers, +y toward the thumb (flip = mirror the thumb side).
  function glove(c, x, y, ang, s, kind, o = {}) {
    const id = o.id || 'glove', W = o.w || 3.4;
    c.save(); c.translate(x, y); c.rotate(ang); c.scale(s, s * (o.flip ? -1 : 1));
    const parts = [];
    const cuff = [[-2, -15], [12, -19], [15, -11], [15, 11], [12, 19], [-2, 15], [-5, 0], [-2, -15]];
    if (kind === 'open') {
      const sp = o.spread == null ? 1 : o.spread;
      parts.push(ell(30, 0, 17, 18));
      for (const a of [-0.46 * sp, 0, 0.46 * sp]) {
        const b0 = [33 + Math.cos(a) * 6, Math.sin(a) * 8], b1 = [33 + Math.cos(a) * 30, Math.sin(a) * 30 + Math.sin(a) * 4];
        parts.push(capsule(b0, b1, 6.4));
      }
      parts.push(capsule([24, 9], [30 + 8 * Math.cos(1.1), 9 + 20 * Math.sin(1.1)], 6.2));   // thumb
    } else {
      parts.push(ell(25, 0, 17, 17));
      for (const yy of [-10, -1, 8]) parts.push(ell(37, yy, 7.5, 6.2));                   // knuckles
      parts.push(capsule([16, 12], [33, 15], 6));                                          // thumb over the handle
    }
    silhouette(c, [cuff].concat(parts), PAL.white, W, id, 0.4);
    // cuff: the rolled edge
    line(c, [[12, -18], [14.5, 0], [12, 18]], { w: W * 0.8, id: id + 'cf', boil: 0.3 });
    if (kind === 'open') {
      for (const yy of [-6, 0, 6]) line(c, [[20, yy * 0.9], [28, yy]], { w: W * 0.62, id: id + 'bl' + yy, boil: 0.25 });  // the 3 back lines
    } else {
      line(c, [[30, -5.5], [36.5, -5.5]], { w: W * 0.6, id: id + 'k1', boil: 0.2 });
      line(c, [[30, 3.5], [36.5, 3.5]], { w: W * 0.6, id: id + 'k2', boil: 0.2 });
    }
    c.restore();
  }

  // big black shoe, (x, y) = where the leg meets it (sole on y + 6·s), dir +1 = toe to the right
  function shoe(c, x, y, s, dir, o = {}) {
    const id = o.id || 'shoe';
    c.save(); c.translate(x, y); c.scale(s * dir, s);
    const toe = ell(30, -2, 26, 17), heel = ell(2, 1, 15, 11), sole = P.rect(-12, 6, 66, 6, 3);
    for (const p of [heel, toe]) shape(c, p, { fill: PAL.ink, w: 2, id: id + p.length, boil: 0.35 });
    shape(c, sole, { fill: PAL.g1, w: 2.4, id: id + 'sole', boil: 0.3 });
    shape(c, lens(35, -10, 11, 3.8, -0.32), { fill: PAL.white, id: id + 'hi', boil: 0.25 });   // the shine
    c.restore();
  }

  // pie-cut eye: a tall black oval with a wedge cut from the upper right (the eye white shows through)
  function pieEye(c, cx, cy, rx, ry, o = {}) {
    const blink = K.clamp(o.blink || 0);
    if (blink > 0.6) { line(c, [[cx - rx * 1.4, cy], [cx, cy + ry * 0.35], [cx + rx * 1.4, cy]], { w: o.w || 4, id: (o.id || 'eye') + 'shut' }); return; }
    const ryb = ry * (1 - blink * 0.8);
    const path = P.toPath(jit(ell(cx, cy, rx, ryb, 0, 30), (o.id || 'eye') + 'p', o.boil == null ? 0.35 : o.boil), true);
    c.fillStyle = PAL.ink; c.fill(path);
    c.save(); c.clip(path);
    const ox = cx + rx * 0.12, oy = cy - ryb * 0.18, R = Math.max(rx, ryb) * 1.4;
    c.beginPath(); c.moveTo(ox, oy); c.arc(ox, oy, R, -1.42, -0.58); c.closePath();
    c.fillStyle = o.cut || PAL.white; c.fill();
    c.restore();
  }

  // starburst: 2n points, stable silhouette (id) + a little boil per drawing. o: rot, fill, w, id, jag (spike irregularity)
  function burst(c, cx, cy, rIn, rOut, n, o = {}) {
    const rs = K.rngOf('burst', o.id || 'b'), rb = K.rngOf('burstb', o.id || 'b', RH.d), pts = [];
    const jag = o.jag == null ? 0.26 : o.jag;
    for (let i = 0; i < 2 * n; i++) {
      const a = (o.rot || 0) + i * Math.PI / n + (rs() - 0.5) * 0.16;
      const r = (i % 2 === 0 ? rOut * (1 - jag + jag * rs()) : rIn * (0.86 + 0.14 * rs())) * (1 + (rb() - 0.5) * 0.04);
      pts.push([cx + Math.cos(a) * r, cy + Math.sin(a) * r]);
    }
    pts.push(pts[0]);
    const path = P.toPath(pts, true);
    if (o.fill) { c.fillStyle = o.fill; c.fill(path); }
    if (o.w) stroke(c, path, o.w);
    return path;
  }
  // short radial «take» strokes around a point, in an arc [a0, a1]
  function takeLines(c, cx, cy, r0, r1, n, a0, a1, w, id) {
    const rs = K.rngOf('take', id);
    for (let i = 0; i < n; i++) {
      const a = a0 + (a1 - a0) * (i + 0.5) / n + (rs() - 0.5) * 0.12, q0 = r0 * (0.92 + rs() * 0.16), q1 = r1 * (0.85 + rs() * 0.3);
      line(c, [[cx + Math.cos(a) * q0, cy + Math.sin(a) * q0], [cx + Math.cos(a) * q1, cy + Math.sin(a) * q1]], { w, id: id + i, boil: 0.6 });
    }
  }

  // the iris: black outside a circle with a soft 5 px edge (a camera effect: part of the photographed drawing)
  function iris(c, W, H, cx, cy, r) {
    if (r >= Math.hypot(Math.max(cx, W - cx), Math.max(cy, H - cy)) + 8) return;
    c.save(); c.setTransform(1, 0, 0, 1, 0, 0);
    const p = new Path2D(); p.rect(-20, -20, W + 40, H + 40); p.moveTo(cx + r, cy); p.arc(cx, cy, Math.max(0, r), 0, TAU, true);
    c.fillStyle = PAL.black; c.fill(p);
    if (r > 0) {
      const g = c.createRadialGradient(cx, cy, Math.max(0, r - 6), cx, cy, r + 0.5);
      g.addColorStop(0, 'rgba(6,6,6,0)'); g.addColorStop(1, 'rgba(6,6,6,1)');
      c.fillStyle = g; c.beginPath(); c.arc(cx, cy, r + 0.5, 0, TAU); c.fill();
    }
    c.restore();
  }

  // ---------------------------------------------------------------- Art Deco
  const DECO = {};
  // sunburst: alternating wedges around (cx, cy); rot in radians
  DECO.rays = (c, cx, cy, n, colA, colB, rot, R = 2600) => {
    c.fillStyle = colA; c.beginPath(); c.arc(cx, cy, R, 0, TAU); c.fill();
    c.fillStyle = colB; c.beginPath();
    for (let i = 0; i < n; i += 2) {
      const a0 = rot + i * TAU / n, a1 = rot + (i + 1) * TAU / n;
      c.moveTo(cx, cy); c.lineTo(cx + Math.cos(a0) * R, cy + Math.sin(a0) * R); c.lineTo(cx + Math.cos(a1) * R, cy + Math.sin(a1) * R); c.closePath();
    }
    c.fill();
  };
  // stepped-corner double border (notched corners with a filled square in each notch, diamonds at mid edges)
  DECO.frame = (c, x0, y0, x1, y1, o = {}) => {
    const col = o.col || PAL.ink, n = o.notch || 34, w = o.w || 7, g = o.gap || 15, w2 = o.w2 || 2.6;
    const ring = (a, k) => {                                  // notched rectangle inset by a, notch k
      const X0 = x0 + a, Y0 = y0 + a, X1 = x1 - a, Y1 = y1 - a;
      return [[X0 + k, Y0], [X1 - k, Y0], [X1 - k, Y0 + k], [X1, Y0 + k], [X1, Y1 - k], [X1 - k, Y1 - k], [X1 - k, Y1], [X0 + k, Y1],
        [X0 + k, Y1 - k], [X0, Y1 - k], [X0, Y0 + k], [X0 + k, Y0 + k], [X0 + k, Y0]];
    };
    c.lineJoin = 'miter';
    c.lineWidth = w; c.strokeStyle = col; c.stroke(P.toPath(ring(0, n), true));
    c.lineWidth = w2; c.stroke(P.toPath(ring(g, Math.max(6, n - g * 0.4)), true));
    c.fillStyle = col;
    for (const [x, y] of [[x0, y0], [x1 - n * 0.62, y0], [x0, y1 - n * 0.62], [x1 - n * 0.62, y1 - n * 0.62]]) c.fillRect(x + 4, y + 4, n * 0.62 - 8, n * 0.62 - 8);
    if (o.diamonds !== false) for (const [x, y] of [[(x0 + x1) / 2, y0], [(x0 + x1) / 2, y1], [x0, (y0 + y1) / 2], [x1, (y0 + y1) / 2]]) {
      const r = o.dia || 13;
      c.beginPath(); c.moveTo(x, y - r); c.lineTo(x + r, y); c.lineTo(x, y + r); c.lineTo(x - r, y); c.closePath(); c.fill();
    }
    c.lineJoin = 'round';
  };
  // fan (rising sun) ornament: half disc with rays, two rings
  DECO.fan = (c, cx, cy, r, n, o = {}) => {
    const col = o.col || PAL.ink, bg = o.bg || PAL.white;
    c.fillStyle = col; c.beginPath(); c.moveTo(cx - r, cy); c.arc(cx, cy, r, Math.PI, TAU); c.closePath(); c.fill();
    c.strokeStyle = bg; c.lineCap = 'butt';
    c.lineWidth = Math.max(2, r * 0.035);
    for (let i = 1; i < n; i++) { const a = Math.PI + Math.PI * i / n; c.beginPath(); c.moveTo(cx + Math.cos(a) * r * 0.34, cy + Math.sin(a) * r * 0.34); c.lineTo(cx + Math.cos(a) * r * 0.9, cy + Math.sin(a) * r * 0.9); c.stroke(); }
    c.lineWidth = Math.max(2, r * 0.04);
    c.beginPath(); c.arc(cx, cy, r * 0.28, Math.PI, TAU); c.stroke();
    c.fillStyle = bg; c.beginPath(); c.moveTo(cx - r * 0.18, cy); c.arc(cx, cy, r * 0.18, Math.PI, TAU); c.closePath(); c.fill();
    c.lineCap = 'round';
  };
  // ribbon banner centred at (cx, cy): folded tails behind a band
  DECO.ribbon = (c, cx, cy, w, h, o = {}) => {
    const tw = h * 1.05, dy = h * 0.32, id = o.id || 'rib';
    for (const s of [-1, 1]) {
      const x = cx + s * w / 2;
      const tail = [[x - s * h * 0.25, cy - h / 2 + dy], [x + s * tw, cy - h / 2 + dy], [x + s * tw * 0.7, cy + dy], [x + s * tw, cy + h / 2 + dy], [x - s * h * 0.25, cy + h / 2 + dy]];
      shape(c, tail.concat([tail[0]]), { fill: PAL.g3, w: 4, id: id + 't' + s, boil: 0.3 });
      shape(c, [[x, cy + h / 2], [x - s * h * 0.25, cy + h / 2 + dy], [x - s * h * 0.25, cy + h / 2], [x, cy + h / 2]], { fill: PAL.g1, w: 3, id: id + 'f' + s, boil: 0 });
    }
    shape(c, P.rect(cx - w / 2, cy - h / 2, w, h), { fill: PAL.white, w: 4.5, id: id + 'b', boil: 0.3 });
    c.strokeStyle = PAL.ink; c.lineWidth = 1.6;
    c.strokeRect(cx - w / 2 + 9, cy - h / 2 + 8, w - 18, h - 16);
  };
  // letters one by one: block shadow (extrusion) -> ink outline -> two-tone enamel face. bob(i) -> {dy, sx, sy, rot, a}
  // per letter (sx/sy squash about the letter's baseline centre). Returns [{x, w}] of the letters (screen of the caller).
  const fontOf = o => `${o.weight || ''} ${o.size}px '${o.font || 'Deco'}'`.trim();
  DECO.layout = (c, str, o) => {
    c.font = fontOf(o);
    const chars = Array.from(str), ws = chars.map(ch => c.measureText(ch).width), tr = o.track || 0;
    const total = ws.reduce((a, b) => a + b, 0) + tr * (chars.length - 1);
    let x = -total / 2; const out = [];
    chars.forEach((ch, i) => { out.push({ ch, x, w: ws[i] }); x += ws[i] + tr; });
    return { letters: out, total };
  };
  DECO.word = (c, str, cx, base, o = {}) => {
    const L = DECO.layout(c, str, o), size = o.size, cap = size * (o.capRatio || 0.718);
    const ext = o.ext == null ? Math.round(size * 0.07) : o.ext, ex = o.exDir || [0.62, 0.78], lw = o.lw || Math.max(4, size * 0.04);
    c.font = fontOf(o); c.textBaseline = 'alphabetic'; c.lineJoin = 'round';
    L.letters.forEach((le, i) => {
      if (le.ch === ' ') return;
      const b = o.bob ? o.bob(i, le) : null;
      if (b && b.a === 0) return;
      c.save();
      c.translate(cx + le.x + le.w / 2, base + (b ? b.dy || 0 : 0));
      if (b && b.rot) c.rotate(b.rot);
      if (b) c.scale(b.sx || 1, b.sy || 1);
      c.translate(-le.w / 2, 0);
      if (b && b.a != null) c.globalAlpha = b.a;
      // block shadow: a solid extrusion, 1 px steps (ink colour), then the outline and the face on top
      c.fillStyle = o.shadow || PAL.ink;
      for (let k = ext; k >= 1; k--) c.fillText(le.ch, ex[0] * k, ex[1] * k);
      c.strokeStyle = o.line || PAL.ink; c.lineWidth = lw * 2; c.strokeText(le.ch, 0, 0);
      const g = c.createLinearGradient(0, -cap, 0, 0);
      const f = o.face || [PAL.white, PAL.white, PAL.g5, PAL.g4];
      g.addColorStop(0, f[0]); g.addColorStop(0.54, f[1]); g.addColorStop(0.545, f[2]); g.addColorStop(1, f[3]);
      c.fillStyle = g; c.fillText(le.ch, 0, 0);
      c.restore();
    });
    return L;
  };

  // ---------------------------------------------------------------- film layer (on ones)
  const FILM = { ready: false };
  function gaussOf(r) { let u = 0, v = 0; while (u === 0) u = r(); v = r(); return Math.sqrt(-2 * Math.log(u)) * Math.cos(TAU * v); }
  FILM.init = (ctx, W, H, o = {}) => {
    FILM.W = W; FILM.H = H; FILM.opt = Object.assign({ grain: 0.34, flicker: 0.05, weaveX: 1.25, weaveY: 2.1 }, o);
    // grain tiles: seamless 512² gaussian noise, half white + half blurred (1-2 px clumps), mean 128
    const S = 512;
    FILM.tiles = [];
    for (let k = 0; k < 6; k++) {
      const r = K.rngOf('grain', k), a = new Float32Array(S * S), b = new Float32Array(S * S);
      for (let i = 0; i < S * S; i++) a[i] = gaussOf(r);
      for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) {           // 3x3 binomial blur, wrapped
        let s = 0;
        for (let j = -1; j <= 1; j++) for (let i = -1; i <= 1; i++) s += a[((y + j + S) % S) * S + ((x + i + S) % S)] * (i ? 1 : 2) * (j ? 1 : 2);
        b[y * S + x] = s / 16;
      }
      const cv = document.createElement('canvas'); cv.width = cv.height = S;
      const x2 = cv.getContext('2d'), img = x2.createImageData(S, S);
      for (let i = 0; i < S * S; i++) {
        const v = Math.max(0, Math.min(255, 128 + (0.18 * a[i] + 1.45 * b[i]) * 30));   // mostly 1-2 px clumps: film-like, and H.264 keeps it cheaper
        img.data[i * 4] = img.data[i * 4 + 1] = img.data[i * 4 + 2] = v; img.data[i * 4 + 3] = 255;
      }
      x2.putImageData(img, 0, 0);
      FILM.tiles.push(ctx.createPattern(cv, 'repeat'));
    }
    // vignette x rounded gate in ONE black-alpha canvas: drawn with source-over it multiplies the picture by v·g
    const cv = document.createElement('canvas'); cv.width = W; cv.height = H;
    const x = cv.getContext('2d'), img = x.createImageData(W, H), R = 30, cxm = W / 2, cym = H / 2, diag = Math.hypot(cxm, cym);
    for (let y = 0; y < H; y++) for (let xx = 0; xx < W; xx++) {
      const d = Math.hypot(xx + 0.5 - cxm, (y + 0.5 - cym) * 1.12) / diag;      // slightly taller falloff
      const v = 1 - 0.40 * Math.pow(K.clamp((d - 0.42) / 0.62), 1.7);              // centre 1 -> corners ~0.6
      // rounded gate: distance to the inner rounded rectangle (R) — soft 3 px edge
      const qx = Math.max(R - (xx + 0.5), (xx + 0.5) - (W - R), 0), qy = Math.max(R - (y + 0.5), (y + 0.5) - (H - R), 0);
      const out = Math.hypot(qx, qy) - R, gate = K.clamp(0.5 - out / 3);
      const edge = 1 - 0.18 * Math.max(0, 1 - Math.min(xx, y, W - 1 - xx, H - 1 - y) / 6);   // the gate edge is a little darker
      img.data[(y * W + xx) * 4 + 3] = Math.round(255 * (1 - v * gate * edge));
    }
    x.putImageData(img, 0, 0);
    FILM.vg = cv;
    // scratches and hairs: fixed events in film frames (none on the poster)
    FILM.scratches = o.scratches || [];
    FILM.hairs = (o.hairs || []).map(h => Object.assign({}, h, { pts: P.spline(h.pts, 8) }));   // a hair is a smooth curl, not a zigzag
    FILM.ready = true;
  };
  // per-frame offsets of the gate weave: a slow wander + jitter, whole pixels (no resampling blur)
  FILM.weave = (f, amt) => {
    if (!amt) return [0, 0];
    const r = K.rngOf('weave', f), o = FILM.opt;
    const x = (Math.sin(f * 0.71 + 1.3) * 0.55 + Math.sin(f * 1.93) * 0.25 + (r() - 0.5) * 0.9) * o.weaveX * amt;
    const y = (Math.sin(f * 0.47 + 0.4) * 0.5 + Math.sin(f * 1.37 + 2.0) * 0.25 + (r() - 0.5) * 1.0) * o.weaveY * amt;
    return [Math.round(x), Math.round(y)];
  };
  // env: { weave, flicker, dust, scratch, grain } multipliers 0..1
  FILM.compose = (ctx, src, f, env) => {
    const W = FILM.W, H = FILM.H, o = FILM.opt;
    ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.globalAlpha = 1; ctx.globalCompositeOperation = 'source-over';
    const [wx, wy] = FILM.weave(f, env.weave);
    if (wx || wy) { ctx.fillStyle = PAL.black; ctx.fillRect(0, 0, W, H); }
    ctx.drawImage(src, wx, wy);
    // scratches: vertical lines that live over a run of frames, drift a little and flicker per frame
    if (env.scratch > 0) for (const s of FILM.scratches) {
      if (f < s.f0 || f > s.f1) continue;
      const r = K.rngOf('scr', s.id, f);
      if (r() < 0.18) continue;                                           // drops out on some frames
      const x0 = s.x + (f - s.f0) * s.drift + (r() - 0.5) * 2.2, a = (0.35 + 0.5 * r()) * s.a * env.scratch;
      const y0 = r() < 0.4 ? r() * H * 0.5 : 0, y1 = r() < 0.4 ? H * (0.5 + r() * 0.5) : H;
      ctx.globalAlpha = a; ctx.strokeStyle = s.dark ? '#1a1a1a' : '#fbfbf6'; ctx.lineWidth = s.w * (0.7 + r() * 0.6);
      ctx.beginPath(); ctx.moveTo(x0, y0);
      for (let y = y0; y <= y1; y += 60) ctx.lineTo(x0 + Math.sin(y / 140 + s.id * 3) * 1.2, y);
      ctx.stroke(); ctx.globalAlpha = 1;
    }
    // dust: a few specks per frame, mostly black (dirt on the print), some white (dirt on the negative); hairs stay a few frames
    if (env.dust > 0) {
      const r = K.rngOf('dust', f), n = Math.floor(r() * 4.6 * env.dust + r() * 0.8 * env.dust);
      const xs = [];
      for (let i = 0; i < 6; i++) xs.push([r(), r(), r(), r(), r(), r()]);   // draw all random numbers first
      for (let i = 0; i < n; i++) {
        const [a, b, c2, d2, e2, g2] = xs[i];
        const x = a * W, y = b * H, rad = (0.9 + Math.pow(c2, 3) * 4.2) * (env.dust < 1 ? 0.8 : 1), white = d2 < 0.3;
        ctx.fillStyle = white ? 'rgba(250,250,244,0.85)' : 'rgba(14,14,14,0.85)';
        ctx.beginPath(); ctx.ellipse(x, y, rad, rad * (0.55 + e2 * 0.6), g2 * 3, 0, TAU); ctx.fill();
        if (c2 > 0.7) { ctx.beginPath(); ctx.moveTo(x + rad * 1.6, y + rad * 0.3); ctx.ellipse(x + rad * 1.1, y + rad * 0.3, rad * 0.6, rad * 0.45, 0, 0, TAU); ctx.fill(); }
      }
      for (const h of FILM.hairs) {
        if (f < h.f0 || f > h.f1) continue;
        const r2 = K.rngOf('hair', h.id, f);
        ctx.strokeStyle = h.white ? 'rgba(245,245,238,0.8)' : 'rgba(16,16,16,0.82)'; ctx.lineWidth = h.w; ctx.lineCap = 'round';
        const dx = Math.round((r2() - 0.5) * 3), dy = Math.round((r2() - 0.5) * 3);
        ctx.beginPath(); h.pts.forEach(([x, y], i) => (i ? ctx.lineTo(x + dx, y + dy) : ctx.moveTo(x + dx, y + dy))); ctx.stroke();
      }
    }
    // grain: one of 6 tiles at a random whole-pixel offset, overlay blend (strongest in the mid greys, blacks stay crushed)
    if (env.grain > 0) {
      const r = K.rngOf('grainf', env.gseed == null ? f : env.gseed), k = Math.floor(r() * FILM.tiles.length), ox = Math.floor(r() * 512), oy = Math.floor(r() * 512);
      const pat = FILM.tiles[k]; pat.setTransform(new DOMMatrix([1, 0, 0, 1, ox, oy]));
      ctx.globalCompositeOperation = 'overlay'; ctx.globalAlpha = o.grain * env.grain; ctx.fillStyle = pat; ctx.fillRect(0, 0, W, H);
      ctx.globalCompositeOperation = 'source-over'; ctx.globalAlpha = 1;
    }
    // flicker: the exposure breathes frame to frame (a slow wander + a jump now and then)
    if (env.flicker > 0) {
      const r = K.rngOf('flick', f), v = 0.5 + 0.5 * Math.sin(f * 0.9 + 0.7) * 0.6 + (r() - 0.5) * 0.8;
      const a = K.clamp(o.flicker * env.flicker * (0.35 + v));
      ctx.fillStyle = `rgba(0,0,0,${a.toFixed(4)})`; ctx.fillRect(0, 0, W, H);
    }
    ctx.drawImage(FILM.vg, 0, 0);                                           // vignette + rounded gate (does not weave)
  };

  G.RH = Object.assign(RH, { capsule, ell, lens, jit, stroke, shape, line, silhouette, hosePts, hose, glove, shoe, pieEye, burst, takeLines, iris, polyLen });
  G.DECO = DECO;
  G.FILM = FILM;
})(window);
