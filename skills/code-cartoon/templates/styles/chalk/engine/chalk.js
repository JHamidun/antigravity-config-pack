// chalk.js — chalk on a school blackboard, built on PEN (engine/pencil.js). Load after pencil.js, before the hero (engine/hero_chalk.js).
//  * ChalkPen = PEN.Pen with chalk textures: a coarse «tooth» grain (chalk sits only on the bumps of the slate), every stroke
//    = powder halo + wider crumbly second pass + the stroke itself; lettering = powder halo + double strike; hatching can lay
//    a powder haze under the strokes (side-of-chalk shading). All patterns are anchored to the WORLD (pattern transform
//    M^-1 * C, C = camera), so the grain never swims with a hero's local scale; the grain re-rolls on every drawing
//    (texture boil, 12 times a second, seeded by pen.d).
//  * makeBoard(): one unique slate canvas (mottling, old eraser haze, ghosts of an old lesson, frame shadow) used both as the
//    background and as the occlusion «paper»: pen.paper() shows exactly the board that is behind.
//  * wood frame + chalk tray with sticks and a felt eraser, a moving chalk stick, falling dust that settles on the tray.
// Everything is a pure function of time; randomness only from K.rngOf.
(function (G) {
  'use strict';
  const K = G.K, P = G.PEN;
  const cnv = (w, h) => { const c = document.createElement('canvas'); c.width = w; c.height = h; return c; };

  // ---------- geometry of the set (world units, zoom 1 = 1920 across) ----------
  const GEO = {
    board: { x0: -915, y0: -497, x1: 915, y1: 405 },      // the slate inside the frame
    frame: { x0: -1010, y0: -590, x1: 1010 },             // outer edge of the wood frame
    tray: { top: 405, lip: 436, face: 445, bottom: 482 },  // ledge: top face, front lip, front face, underside
    floor: [411, 433],                                     // where falling dust lands (on the top face of the tray)
  };

  // ---------- tileable value noise 0..1 (size must be a multiple of cell) ----------
  function vnoise(size, cell, seed) {
    const n = size / cell, r = K.rngOf('vn', seed, cell), lat = new Float32Array(n * n);
    for (let i = 0; i < n * n; i++) lat[i] = r();
    const out = new Float32Array(size * size);
    for (let y = 0; y < size; y++) {
      const gy = y / cell, y0 = Math.floor(gy), fy = gy - y0, sy = fy * fy * (3 - 2 * fy), ya = (y0 % n) * n, yb = ((y0 + 1) % n) * n;
      for (let x = 0; x < size; x++) {
        const gx = x / cell, x0 = Math.floor(gx), fx = gx - x0, sx = fx * fx * (3 - 2 * fx), xa = x0 % n, xb = (x0 + 1) % n;
        const top = lat[ya + xa] + (lat[ya + xb] - lat[ya + xa]) * sx, bot = lat[yb + xa] + (lat[yb + xb] - lat[yb + xa]) * sx;
        out[y * size + x] = top + (bot - top) * sy;
      }
    }
    return out;
  }
  // draw fn(x, y) at a point and its wrapped copies, so a tile stays seamless
  function wrapDraw(size, x, y, pad, fn) {
    for (const ox of [0, -size, size]) for (const oy of [0, -size, size]) {
      if (x + ox < -pad || x + ox > size + pad || y + oy < -pad || y + oy > size + pad) continue;
      fn(x + ox, y + oy);
    }
  }

  // chalk «tooth»: where the stick leaves powder. Clumps of 2-8 px, about a third of the slate stays bare, plus skips.
  function makeTooth(size, seed, density = 0.30) {
    const a = vnoise(size, 2, seed + 'a'), b = vnoise(size, 4, seed + 'b'), c = vnoise(size, 16, seed + 'c'), h8 = vnoise(size, 8, seed + 'h'), r = K.rngOf('tooth', seed);
    const cv = cnv(size, size), x = cv.getContext('2d'), img = x.createImageData(size, size);
    for (let i = 0; i < size * size; i++) {
      // mostly covered (pressed chalk), fine grain in the alpha, clumped bare pits where the slate is low
      const h = 0.5 * a[i] + 0.3 * b[i] + 0.2 * r();
      let v = K.clamp((h - (density - 0.1)) / 0.26);
      v = (0.45 + 0.55 * Math.pow(v, 0.7)) * (0.72 + 0.28 * c[i]);
      if (h8[i] < 0.26) v *= 0.3 + 0.7 * K.clamp((h8[i] - 0.14) / 0.12);   // pits: bigger, softer bare clumps
      if (r() < 0.035) v *= 0.15;                                          // single dropped specks
      img.data[i * 4] = img.data[i * 4 + 1] = img.data[i * 4 + 2] = 255;
      img.data[i * 4 + 3] = Math.round(255 * K.clamp(v));
    }
    x.putImageData(img, 0, 0);
    x.globalCompositeOperation = 'destination-out';                       // skips: the stick hopped over the slate
    for (let i = 0; i < 220; i++) {
      const px = r() * size, py = r() * size, L = 3 + r() * 10, ang = (r() - 0.5) * 1.2, al = 0.35 + r() * 0.55, th = 0.7 + r() * 1.4;
      wrapDraw(size, px, py, 12, (qx, qy) => { x.save(); x.translate(qx, qy); x.rotate(ang); x.globalAlpha = al; x.fillRect(-L / 2, -th / 2, L, th); x.restore(); });
    }
    return cv;
  }
  // side-of-chalk drag for big lettering: grainy base + long streaks in one direction + skips (no round «terrazzo» pits)
  function makeStreak(size, seed, ang = -0.42) {
    const a = vnoise(size, 2, seed + 'a'), r = K.rngOf('streak', seed);
    const cv = cnv(size, size), x = cv.getContext('2d'), img = x.createImageData(size, size);
    for (let i = 0; i < size * size; i++) {
      const v = 0.42 + 0.4 * a[i] + 0.12 * r();
      img.data[i * 4] = img.data[i * 4 + 1] = img.data[i * 4 + 2] = 255; img.data[i * 4 + 3] = Math.round(255 * K.clamp(v));
    }
    x.putImageData(img, 0, 0);
    const ca = Math.cos(ang), sa = Math.sin(ang);
    const streak = (op, n, a0, a1, l0, l1, t0, t1) => {
      x.globalCompositeOperation = op; x.fillStyle = '#fff';
      for (let i = 0; i < n; i++) {
        const px = r() * size, py = r() * size, L = l0 + r() * (l1 - l0), th = t0 + r() * (t1 - t0), al = a0 + r() * (a1 - a0);
        wrapDraw(size, px, py, l1, (qx, qy) => { x.save(); x.translate(qx, qy); x.transform(ca, sa, -sa, ca, 0, 0); x.globalAlpha = al; x.fillRect(-L / 2, -th / 2, L, th); x.restore(); });
      }
    };
    streak('source-over', 900, 0.25, 0.75, 10, 46, 0.8, 2.4);            // pressed drags
    streak('destination-out', 420, 0.35, 0.85, 6, 30, 0.7, 2.0);         // skips along the drag
    return cv;
  }
  // loose powder: sparse specks and faint clumps (halo around strokes, haze, dust clouds)
  function makeDust(size, seed) {
    const r = K.rngOf('dusttile', seed), b = vnoise(size, 8, seed + 'd'), c = vnoise(size, 2, seed + 'e');
    const cv = cnv(size, size), x = cv.getContext('2d'), img = x.createImageData(size, size);
    for (let i = 0; i < size * size; i++) {
      const s = r();
      let v = 0;
      if (s < 0.06) v = 0.35 + 0.65 * r();
      else if (b[i] > 0.62) v = (b[i] - 0.62) * 1.4 * c[i];
      img.data[i * 4] = img.data[i * 4 + 1] = img.data[i * 4 + 2] = 255;
      img.data[i * 4 + 3] = Math.round(255 * K.clamp(v));
    }
    x.putImageData(img, 0, 0);
    return cv;
  }

  // ---------- the pen ----------
  class ChalkPen extends P.Pen {
    constructor(ctx, W, H, pal, board) {
      super(ctx, W, H, pal);
      this.noise = makeTooth(256, 'chalk');
      this.dustTex = makeDust(256, 'chalk');
      this.streakTex = makeStreak(256, 'chalk');
      this.pats = new Map();
      this.wMul = 1.55;          // chalk is blunter than graphite
      this.grainBoil = 1;        // 1: grain re-rolls every drawing (texture boil); 0: grain fixed to the board
      this.grainScale = 1;       // texel size in world units
      this.camM = null;          // camera matrix, set by camera() every frame: patterns live in world space
      this.board = board;        // { canvas, x0, y0, res }
      this.paperPat = ctx.createPattern(board.canvas, 'no-repeat');
      this.chalk = true;         // false: plain PEN strokes (frame outlines, props)
    }
    worldT() { const M = this.ctx.getTransform(); return M.inverse().multiply(this.camM || M); }
    // color 'dust|#hex' = loose powder, 'streak|#hex' = side-of-chalk drags, 'flat|#hex' = plain colour, else chalk tooth
    pattern(color) {
      if (color.startsWith('flat|')) return color.slice(5);
      let tex = this.noise, c = color, boil = this.grainBoil;
      if (color.startsWith('dust|')) { tex = this.dustTex; c = color.slice(5); }
      else if (color.startsWith('streak|')) { tex = this.streakTex; c = color.slice(7); }
      let p = this.pats.get(color);
      if (!p) {
        const cv = cnv(tex.width, tex.height), x = cv.getContext('2d');
        x.fillStyle = c; x.fillRect(0, 0, cv.width, cv.height);
        x.globalCompositeOperation = 'destination-in'; x.drawImage(tex, 0, 0);
        p = this.ctx.createPattern(cv, 'repeat');
        this.pats.set(color, p);
      }
      let T = this.worldT();
      if (boil) { const r = K.rngOf('grain', this.d); T = T.translate(Math.floor(r() * 256 * boil), Math.floor(r() * 256 * boil)); }
      if (this.grainScale !== 1) T = T.scale(this.grainScale);
      p.setTransform(T);
      return p;
    }
    // occlusion: the board itself, exactly as it is behind (world-anchored, whatever the current transform is)
    paper(Pp) {
      const ctx = this.ctx, path = Pp instanceof Path2D ? Pp : P.toPath(Pp);
      this.paperPat.setTransform(this.worldT().translate(this.board.x0, this.board.y0).scale(1 / this.board.res));
      ctx.globalAlpha = this.alphaMul; ctx.fillStyle = this.paperPat; ctx.fill(path); ctx.globalAlpha = 1;
      return path;
    }
    // a chalk stroke: powder halo (wide, faint, sparse) + wider crumbly second pass + the stroke
    line(pts, o = {}) {
      if (!this.chalk || o.chalk === false) return super.line(pts, o);
      if (!pts || pts.length < 2) return;
      const a = o.alpha == null ? 0.9 : o.alpha, w = o.w == null ? 3 : o.w, col = o.color || this.pal.line, id = o.id || 'l';
      const halo = o.halo == null ? 0.17 : o.halo;
      if (halo > 0) super.line(pts, Object.assign({}, o, { color: 'dust|' + col, w: w * 2.3, alpha: a * halo, passes: 1, id: id + '~h', gaps: 0 }));
      super.line(pts, Object.assign({}, o, { color: col, w: w * 1.4, alpha: a * 0.3, passes: 1, id: id + '~w' }));
      super.line(pts, Object.assign({}, o, { color: col, alpha: a * 0.88, passes: 1 }));
    }
    // side-of-chalk shading. Same layout as PEN hatch (stable seed, ends boil), plus: o.haze = powder haze under the strokes;
    // while o.p < 1 the strokes land in a loose order (ragged front, each stroke grows along its length) instead of the
    // straight row-by-row wipe of PEN hatch. All random numbers are drawn before anything is skipped (stable layout).
    hatch(region, bb, o = {}) {
      if (!this.chalk) return super.hatch(region, bb, o);
      const ctx = this.ctx, prog = o.p == null ? 1 : o.p;
      if (prog <= 0) return;
      if (o.haze) {
        ctx.save(); ctx.clip(region); ctx.globalAlpha = o.haze * K.clamp(prog) * this.alphaMul;
        ctx.fillStyle = this.pattern('dust|' + (o.color || this.pal.line)); ctx.fillRect(bb.x - 4, bb.y - 4, bb.w + 8, bb.h + 8);
        ctx.restore();
      }
      const ang = o.angle == null ? -0.9 : o.angle, gap = o.gap || 7, wb = o.w || 1.6, alpha = o.alpha == null ? 0.7 : o.alpha;
      ctx.save(); ctx.clip(region);
      const id = o.id || 'h', rs = K.rngOf(id, 'stable'), rq = K.rngOf(id, 'reveal'), rb = K.rngOf(id, this.d);
      const cx = bb.x + bb.w / 2, cy = bb.y + bb.h / 2, R = Math.hypot(bb.w, bb.h) / 2 + 4;
      const dx = Math.cos(ang), dy = Math.sin(ang), nx = -dy, ny = dx;
      const buckets = [new Path2D(), new Path2D(), new Path2D()];
      const jit = (o.jitter == null ? 1 : o.jitter) * this.boilAmp;
      for (let off = -R; off < R; off += gap * (0.75 + rs() * 0.5)) {
        const row = (off + R) / (2 * R);
        let u = -R - rs() * 30;
        while (u < R) {
          const len = (o.len || 70) * (0.45 + rs() * 0.9), u2 = u + len;
          const j1 = (rb() - 0.5) * 1.6 * jit, j2 = (rb() - 0.5) * 1.6 * jit, bend = (rs() - 0.5) * 4 + (rb() - 0.5) * jit;
          const bi = Math.floor(rs() * 3), skip = rs() * (o.dash || 7), th = row * 0.62 + rq() * 0.38;
          const k = prog >= 1 ? 1 : K.clamp((prog - th * 0.85) / 0.15);
          if (k > 0) {
            const ue = u + len * k;
            const x1 = cx + dx * u + nx * (off + j1), y1 = cy + dy * u + ny * (off + j1);
            const x2 = cx + dx * ue + nx * (off + j2), y2 = cy + dy * ue + ny * (off + j2);
            const mx = (x1 + x2) / 2 + nx * bend, my = (y1 + y2) / 2 + ny * bend;
            buckets[bi].moveTo(x1, y1); buckets[bi].quadraticCurveTo(mx, my, x2, y2);
          }
          u = u2 + skip;
        }
      }
      ctx.strokeStyle = this.pattern(o.color || this.pal.line); ctx.lineCap = 'round'; ctx.globalAlpha = alpha * this.alphaMul;
      buckets.forEach((b, i) => { ctx.lineWidth = wb * (0.7 + i * 0.3); ctx.stroke(b); });
      ctx.restore(); ctx.globalAlpha = 1;
      if (o.cross) this.hatch(region, bb, Object.assign({}, o, { angle: ang + (o.crossAngle || 1.25), cross: false, id: id + 'x', alpha: alpha * 0.8, haze: 0 }));
    }
    // a powder smear: a region filled with loose powder (eraser haze, smudges)
    haze(region, alpha, color) {
      const ctx = this.ctx; ctx.save(); ctx.globalAlpha = alpha * this.alphaMul; ctx.fillStyle = this.pattern('dust|' + (color || this.pal.line));
      ctx.fill(region instanceof Path2D ? region : P.toPath(region)); ctx.restore();
    }
    fam(font) { return { hand: "'Hand'", handb: "'HandB'", code: "'Code'", codeb: "'CodeB'", sans: "'Sans'" }[font || 'hand']; }
    // glyph advance table: { x0, xs } (xs[i] = left of char i, xs[n] = total) for the write head and particles
    layout(str, x, size, font, align, letter = 0) {
      const ctx = this.ctx; ctx.font = `${size}px ${this.fam(font)}`;
      const chars = Array.from(str), xs = [0];
      for (let i = 1; i <= chars.length; i++) xs.push(ctx.measureText(chars.slice(0, i).join('')).width + letter * i);
      const total = xs[chars.length];
      const x0 = align === 'center' ? x - total / 2 : align === 'right' ? x - total : x;
      return { x0, xs, chars, total };
    }
    // chalk lettering: powder halo + letter + double strike; o.p write-on by letters, o.hold = per-letter alpha fn(i)
    text(str, x, y, o = {}) {
      if (!this.chalk || o.chalk === false) return super.text(str, x, y, o);
      const ctx = this.ctx, size = o.size || 48;
      const L = this.layout(str, x, size, o.font, o.align, o.letter || 0);
      const prog = o.p == null ? 1 : o.p, shown = prog * L.chars.length;
      const r = K.rngOf(o.id || str, this.d), boil = (o.boil == null ? 1 : o.boil) * this.boilAmp;
      const col = o.color || this.pal.line, a0 = (o.alpha == null ? 0.95 : o.alpha) * this.alphaMul;
      ctx.font = `${size}px ${this.fam(o.font)}`; ctx.textBaseline = 'alphabetic'; ctx.lineJoin = 'round';
      // o.big: poster lettering — the letter body is side-of-chalk drags, a crisp tooth outline goes around it
      const big = !!o.big;
      const main = this.pattern(big ? 'streak|' + col : col), halo = this.pattern('dust|' + col), edge = big ? this.pattern(col) : null;
      for (let i = 0; i < L.chars.length; i++) {
        const jx = (r() - 0.5) * size * 0.025 * boil, jy = (r() - 0.5) * size * 0.03 * boil, rot = (r() - 0.5) * 0.04 * boil;
        if (i >= shown) continue;                                           // numbers are drawn first: neighbours do not jump
        const part = Math.min(1, shown - i), a = a0 * (o.hold ? o.hold(i) : 1);
        if (a <= 0.003) continue;
        const cw = L.xs[i + 1] - L.xs[i];
        ctx.save();
        ctx.translate(L.x0 + L.xs[i] + jx, y + jy); ctx.rotate(rot);
        if (part < 1) { ctx.beginPath(); ctx.rect(-4, -size * 1.3, (cw + 8) * part, size * 1.8); ctx.clip(); }
        ctx.globalAlpha = a * (o.halo == null ? 0.2 : o.halo); ctx.strokeStyle = halo; ctx.lineWidth = size * (big ? 0.05 : 0.085); ctx.strokeText(L.chars[i], 0, 0);
        if (big) {
          ctx.globalAlpha = a * 0.95; ctx.fillStyle = main; ctx.fillText(L.chars[i], 0, 0);
          ctx.globalAlpha = a * 0.9; ctx.strokeStyle = edge; ctx.lineWidth = Math.max(2.5, size * 0.016); ctx.strokeText(L.chars[i], 0, 0);
        } else {
          ctx.globalAlpha = a * 0.9; ctx.fillStyle = main; ctx.fillText(L.chars[i], 0, 0);
          ctx.globalAlpha = a * 0.45; ctx.fillText(L.chars[i], size * 0.013, size * 0.01);
        }
        ctx.restore();
      }
      ctx.globalAlpha = 1;
      return { x: L.x0, w: L.total, h: size, xs: L.xs };
    }
  }

  // ---------- the slate ----------
  // R = GEO.board, res = canvas px per world unit; ghosts(x, tooth) draws an old lesson in world coordinates (before rubbing)
  function makeBoard(pal, R, res, ghosts) {
    const W = Math.round((R.x1 - R.x0) * res), H = Math.round((R.y1 - R.y0) * res);
    const c = cnv(W, H), x = c.getContext('2d'), r = K.rngOf('board', pal.name);
    x.fillStyle = pal.paper; x.fillRect(0, 0, W, H);
    x.setTransform(res, 0, 0, res, -R.x0 * res, -R.y0 * res);                 // draw in world units
    const BW = R.x1 - R.x0, BH = R.y1 - R.y0;
    // 1) mottling: big soft blotches, slightly lighter or darker
    for (let i = 0; i < 150; i++) {
      const cx = R.x0 + r() * BW, cy = R.y0 + r() * BH, rad = 60 + r() * 360, light = r() < 0.5, a = 0.012 + r() * 0.03;
      const g = x.createRadialGradient(cx, cy, 0, cx, cy, rad);
      g.addColorStop(0, light ? `rgba(196,220,206,${a})` : `rgba(0,12,6,${a * 1.5})`); g.addColorStop(1, 'rgba(0,0,0,0)');
      x.fillStyle = g; x.fillRect(cx - rad, cy - rad, rad * 2, rad * 2);
    }
    // 2) ghosts of the old lesson, then rubbed with felt
    const tooth = x.createPattern(makeTooth(256, 'ghost', 0.36), 'repeat');
    const dustP = x.createPattern(makeDust(256, 'boardhaze'), 'repeat');
    if (ghosts) ghosts(x, tooth, r);
    // 3) old eraser haze: wide sweeping arcs of powder with felt streaks
    const sweep = (x0, y0, x1, y1, bend, wid, a, seedk) => {
      const rr = K.rngOf('sweep', seedk), pts = [];
      const mx = (x0 + x1) / 2 + bend * (y1 - y0), my = (y0 + y1) / 2 - bend * (x1 - x0) * 0.3 - Math.abs(bend) * 60;
      for (let i = 0; i <= 40; i++) { const u = i / 40; pts.push([(1 - u) * (1 - u) * x0 + 2 * u * (1 - u) * mx + u * u * x1, (1 - u) * (1 - u) * y0 + 2 * u * (1 - u) * my + u * u * y1]); }
      const off = (d) => pts.map((p, i) => { const q = pts[Math.min(pts.length - 1, i + 1)], s = pts[Math.max(0, i - 1)]; let tx = q[0] - s[0], ty = q[1] - s[1]; const l = Math.hypot(tx, ty) || 1; return [p[0] - ty / l * d, p[1] + tx / l * d]; });
      const strokeP = (P2) => { x.beginPath(); x.moveTo(P2[0][0], P2[0][1]); for (const p of P2) x.lineTo(p[0], p[1]); x.stroke(); };
      x.lineCap = 'round'; x.lineJoin = 'round';
      for (let k = 0; k < 4; k++) { x.globalAlpha = a * 0.22; x.strokeStyle = 'rgb(206,224,214)'; x.lineWidth = wid * (1 - k * 0.22); strokeP(pts); }
      for (let s = 0; s < 16; s++) { x.globalAlpha = a * (0.4 + rr() * 1.1); x.strokeStyle = dustP; x.lineWidth = 2 + rr() * 9; strokeP(off((rr() - 0.5) * wid * 0.9)); }
      x.globalAlpha = 1;
    };
    for (let i = 0; i < 26; i++) {
      const cx = R.x0 + r() * BW, cy = R.y0 + 40 + r() * (BH - 80), len = 300 + r() * 900, ang = (r() - 0.5) * 0.5;
      sweep(cx - Math.cos(ang) * len / 2, cy - Math.sin(ang) * len / 2, cx + Math.cos(ang) * len / 2, cy + Math.sin(ang) * len / 2, (r() - 0.5) * 0.7, 120 + r() * 150, 0.022 + r() * 0.045, i);
    }
    // 4) powder settled along the bottom edge, frame shadow on the top and left edges, a soft light pool
    let g = x.createLinearGradient(0, R.y1 - 90, 0, R.y1);
    g.addColorStop(0, 'rgba(214,228,220,0)'); g.addColorStop(1, 'rgba(214,228,220,0.07)');
    x.fillStyle = g; x.fillRect(R.x0, R.y1 - 90, BW, 90);
    x.globalAlpha = 0.09; x.fillStyle = dustP; x.fillRect(R.x0, R.y1 - 40, BW, 40); x.globalAlpha = 1;
    g = x.createRadialGradient(-150, -120, 50, -150, -120, 1100);
    g.addColorStop(0, 'rgba(200,225,212,0.045)'); g.addColorStop(1, 'rgba(0,0,0,0)');
    x.fillStyle = g; x.fillRect(R.x0, R.y0, BW, BH);
    g = x.createLinearGradient(0, R.y0, 0, R.y0 + 52); g.addColorStop(0, 'rgba(0,0,0,0.55)'); g.addColorStop(1, 'rgba(0,0,0,0)');
    x.fillStyle = g; x.fillRect(R.x0, R.y0, BW, 52);
    g = x.createLinearGradient(R.x0, 0, R.x0 + 40, 0); g.addColorStop(0, 'rgba(0,0,0,0.45)'); g.addColorStop(1, 'rgba(0,0,0,0)');
    x.fillStyle = g; x.fillRect(R.x0, R.y0, 40, BH);
    g = x.createLinearGradient(R.x1 - 14, 0, R.x1, 0); g.addColorStop(0, 'rgba(0,0,0,0)'); g.addColorStop(1, 'rgba(0,0,0,0.22)');
    x.fillStyle = g; x.fillRect(R.x1 - 14, R.y0, 14, BH);
    // 5) fine grain of the slate, per pixel
    x.setTransform(1, 0, 0, 1, 0, 0);
    const img = x.getImageData(0, 0, W, H), d = img.data, rn = K.rngOf('slate', pal.name);
    for (let i = 0; i < W * H; i++) { const v = (rn() - 0.5) * 7 + (rn() < 0.006 ? 10 * rn() : 0); d[i * 4] += v; d[i * 4 + 1] += v; d[i * 4 + 2] += v; }
    x.putImageData(img, 0, 0);
    return { canvas: c, x0: R.x0, y0: R.y0, res };
  }

  // ---------- wood ----------
  function makeWood(w, h, seed, base) {
    const c = cnv(w, h), x = c.getContext('2d'), r = K.rngOf('wood', seed);
    x.fillStyle = base; x.fillRect(0, 0, w, h);
    for (let i = 0; i < 70; i++) {
      const y0 = r() * h, amp = 1.5 + r() * 5, f = 0.002 + r() * 0.005, ph = r() * 6.28, lw = 0.6 + r() * 2.4, dark = r() < 0.65;
      x.strokeStyle = dark ? `rgba(38,18,6,${0.10 + r() * 0.2})` : `rgba(255,214,160,${0.05 + r() * 0.08})`;
      x.lineWidth = lw; x.beginPath();
      for (let xx = -10; xx <= w + 10; xx += 8) { const yy = y0 + Math.sin(xx * f + ph) * amp + Math.sin(xx * f * 3.3 + ph * 2) * amp * 0.35; if (xx === -10) x.moveTo(xx, yy); else x.lineTo(xx, yy); }
      x.stroke();
    }
    for (let i = 0; i < 5; i++) {                                              // knots
      const kx = r() * w, ky = r() * h, rx = 8 + r() * 14;
      for (let k = 0; k < 5; k++) { x.strokeStyle = `rgba(40,18,6,${0.25 - k * 0.04})`; x.lineWidth = 1.2; x.beginPath(); x.ellipse(kx, ky, rx + k * 5, (rx + k * 5) * 0.35, 0, 0, 7); x.stroke(); }
    }
    const img = x.getImageData(0, 0, w, h), d = img.data;
    for (let i = 0; i < w * h; i++) { const v = (r() - 0.5) * 12; d[i * 4] += v; d[i * 4 + 1] += v * 0.8; d[i * 4 + 2] += v * 0.6; }
    x.putImageData(img, 0, 0);
    return c;
  }

  // ---------- frame + tray (static set; outlines boil a little) ----------
  function makeWall(size) {                                                  // dark painted classroom wall
    const c = cnv(size, size), x = c.getContext('2d'), r = K.rngOf('wall', 1), b = vnoise(size, 32, 'wall'), f = vnoise(size, 4, 'wallf');
    const img = x.createImageData(size, size), d = img.data;
    for (let i = 0; i < size * size; i++) { const v = 31 + (b[i] - 0.5) * 9 + (f[i] - 0.5) * 6 + (r() - 0.5) * 5; d[i * 4] = v * 0.86; d[i * 4 + 1] = v * 1.02; d[i * 4 + 2] = v * 0.94; d[i * 4 + 3] = 255; }
    x.putImageData(img, 0, 0);
    return c;
  }
  function makeSet(ctx) {
    return {
      wall: ctx.createPattern(makeWall(256), 'repeat'),
      wood: ctx.createPattern(makeWood(2100, 220, 'frame', '#7B4B29'), 'repeat'),
      woodV: ctx.createPattern(makeWood(1200, 220, 'frameV', '#77482A'), 'repeat'),
      tray: ctx.createPattern(makeWood(2100, 120, 'tray', '#8A5A33'), 'repeat'),
    };
  }
  function fillWood(pen, poly, pat, ox, oy, rot) {
    const ctx = pen.ctx;
    let T = pen.worldT().translate(ox, oy); if (rot) T = T.rotate(rot * 180 / Math.PI);   // DOMMatrix.rotate takes DEGREES
    pat.setTransform(T);
    ctx.fillStyle = pat; ctx.fill(P.toPath(poly));
  }
  function shadeRect(ctx, x0, y0, x1, y1, stops, vertical) {
    const g = vertical ? ctx.createLinearGradient(0, y0, 0, y1) : ctx.createLinearGradient(x0, 0, x1, 0);
    stops.forEach(([k, c]) => g.addColorStop(k, c)); ctx.fillStyle = g; ctx.fillRect(x0, y0, x1 - x0, y1 - y0);
  }
  // the wall + board + frame + tray, everything that does not move; call right after the camera is set
  function drawSet(pen, set) {
    const ctx = pen.ctx, B = GEO.board, F = GEO.frame, T = GEO.tray;
    ctx.save();
    set.wall.setTransform(pen.worldT()); ctx.fillStyle = set.wall; ctx.fillRect(-1700, -1100, 3400, 2200);   // wall
    shadeRect(ctx, F.x1, F.y0 + 20, F.x1 + 70, T.bottom, [[0, 'rgba(0,0,0,0.55)'], [1, 'rgba(0,0,0,0)']], false);  // frame shadow on the wall
    pen.paper(P.rect(B.x0 - 2, B.y0 - 2, B.x1 - B.x0 + 4, B.y1 - B.y0 + 4));               // the slate
    const top = [[F.x0, F.y0], [F.x1, F.y0], [B.x1, B.y0], [B.x0, B.y0]];
    const left = [[F.x0, F.y0], [B.x0, B.y0], [B.x0, T.top], [F.x0, T.top]];
    const right = [[F.x1, F.y0], [F.x1, T.top], [B.x1, T.top], [B.x1, B.y0]];
    fillWood(pen, top, set.wood, F.x0, F.y0, 0);                                   // one tile per bar: no seam
    fillWood(pen, left, set.woodV, F.x0 + 95, F.y0, Math.PI / 2);
    fillWood(pen, right, set.woodV, F.x1, F.y0, Math.PI / 2);
    // bevels: light from the top left
    ctx.save(); ctx.clip(P.toPath(top)); shadeRect(ctx, F.x0, F.y0, F.x1, B.y0, [[0, 'rgba(255,225,180,0.16)'], [0.55, 'rgba(0,0,0,0)'], [1, 'rgba(0,0,0,0.42)']], true); ctx.restore();
    ctx.save(); ctx.clip(P.toPath(left)); shadeRect(ctx, F.x0, F.y0, B.x0, T.top, [[0, 'rgba(255,225,180,0.14)'], [0.6, 'rgba(0,0,0,0)'], [1, 'rgba(0,0,0,0.38)']], false); ctx.restore();
    ctx.save(); ctx.clip(P.toPath(right)); shadeRect(ctx, B.x1, F.y0, F.x1, T.top, [[0, 'rgba(255,225,180,0.12)'], [0.5, 'rgba(0,0,0,0.05)'], [1, 'rgba(0,0,0,0.45)']], false); ctx.restore();
    // tray: top face (lit), lip, front face (dark), shadow under it
    const ty = [[F.x0 - 30, T.top], [F.x1 + 30, T.top], [F.x1 + 30, T.lip], [F.x0 - 30, T.lip]];
    fillWood(pen, ty, set.tray, F.x0 - 30, T.top, 0);
    shadeRect(ctx, F.x0 - 30, T.top, F.x1 + 30, T.lip, [[0, 'rgba(0,0,0,0.35)'], [0.18, 'rgba(255,230,190,0.10)'], [1, 'rgba(255,230,190,0.16)']], true);
    const lip = [[F.x0 - 30, T.lip], [F.x1 + 30, T.lip], [F.x1 + 30, T.face], [F.x0 - 30, T.face]];
    fillWood(pen, lip, set.tray, F.x0 - 50, T.lip - 60, 0);
    shadeRect(ctx, F.x0 - 30, T.lip, F.x1 + 30, T.face, [[0, 'rgba(255,232,196,0.30)'], [1, 'rgba(0,0,0,0.10)']], true);
    const face = [[F.x0 - 30, T.face], [F.x1 + 30, T.face], [F.x1 + 30, T.bottom], [F.x0 - 30, T.bottom]];
    fillWood(pen, face, set.tray, F.x0 - 45, T.face - 25, 0);
    shadeRect(ctx, F.x0 - 30, T.face, F.x1 + 30, T.bottom, [[0, 'rgba(0,0,0,0.30)'], [1, 'rgba(0,0,0,0.55)']], true);
    shadeRect(ctx, -1600, T.bottom, 1600, T.bottom + 110, [[0, 'rgba(0,0,0,0.55)'], [1, 'rgba(0,0,0,0)']], true);
    // hand-drawn outlines (dark, thin, slow boil)
    pen.chalk = false;
    const ol = (pts, w, a, id) => pen.line(pts, { w, color: 'flat|#1E1108', alpha: a, id, gaps: 0, passes: 1, boil: 0.5, taper: false });
    ol([[B.x0, B.y0], [B.x1, B.y0]], 2.2, 0.85, 'fr_it'); ol([[B.x0, B.y0], [B.x0, T.top]], 2.2, 0.85, 'fr_il'); ol([[B.x1, B.y0], [B.x1, T.top]], 2.2, 0.8, 'fr_ir');
    ol([[F.x0, F.y0], [B.x0, B.y0]], 1.6, 0.55, 'fr_m1'); ol([[F.x1, F.y0], [B.x1, B.y0]], 1.6, 0.55, 'fr_m2');
    ol([[F.x0 - 30, T.top], [F.x1 + 30, T.top]], 2.4, 0.9, 'tr_t'); ol([[F.x0 - 30, T.lip], [F.x1 + 30, T.lip]], 1.4, 0.5, 'tr_l');
    ol([[F.x0 - 30, T.face], [F.x1 + 30, T.face]], 1.8, 0.7, 'tr_f'); ol([[F.x0 - 30, T.bottom], [F.x1 + 30, T.bottom]], 2.2, 0.8, 'tr_b');
    pen.chalk = true;
    ctx.restore();
  }

  // ---------- props ----------
  // a solid object: flat colour + chalk grain in a lighter tone (so it is opaque, unlike chalk on the board)
  function solidObj(pen, path, base, grain, ga) {
    const ctx = pen.ctx; ctx.fillStyle = base; ctx.fill(path);
    ctx.globalAlpha = ga * pen.alphaMul; ctx.fillStyle = pen.pattern(grain); ctx.fill(path); ctx.globalAlpha = 1;
  }
  const STICK = { white: ['#E9E9E1', '#FFFFFF', '#B9BAB2'], yellow: ['#F2D35E', '#FFF1A8', '#BFA03C'], pink: ['#EE9DBE', '#FFD3E4', '#B86F8E'], blue: ['#8CCDEB', '#D2F0FF', '#5E9AB6'] };
  // chalk stick: tip = [x, y] world point touching the board, ang = direction tip -> butt, len, kind, lift 0..1 (shadow
  // distance from the board), o.lying = lying on the tray (shadow straight down, short)
  function stick(pen, tip, ang, len, kind, lift, id, o = {}) {
    const ctx = pen.ctx, [base, hi, lo] = STICK[kind] || STICK.white, rad = o.rad || 8.5;
    const dx = Math.cos(ang), dy = Math.sin(ang), nx = -dy, ny = dx;
    const tipR = rad * (o.flat ? 0.95 : 0.72);
    // capsule in (u along the stick from the tip, v across): worn round tip whose front point is the tip itself, flat butt
    const body = (ox, oy) => {
      const pts = [], pt = (u, v) => [tip[0] + ox + dx * u + nx * v, tip[1] + oy + dy * u + ny * v];
      for (let i = 0; i <= 10; i++) { const a = Math.PI / 2 + i / 10 * Math.PI; pts.push(pt(tipR + Math.cos(a) * tipR, Math.sin(a) * tipR)); }
      for (let i = 0; i <= 10; i++) { const a = -Math.PI / 2 + i / 10 * Math.PI; pts.push(pt(len + Math.cos(a) * rad * 0.35, Math.sin(a) * rad)); }
      return pts;
    };
    // shadow on the board
    const sx = o.lying ? 2 : 7 + lift * 34, sy = o.lying ? 6 : 10 + lift * 40;
    ctx.save(); ctx.globalAlpha = (o.lying ? 0.45 : 0.32 * (1 - 0.45 * lift)) * pen.alphaMul; ctx.fillStyle = '#050806';
    ctx.fill(P.toPath(body(sx, sy))); ctx.globalAlpha *= 0.5; ctx.fill(P.toPath(body(sx + 3, sy + 4))); ctx.restore();
    const pts = body(0, 0), path = P.toPath(pts);
    solidObj(pen, path, base, hi, 0.55);
    // shading: lit upper side, dark lower side (light from the top left)
    ctx.save(); ctx.clip(path);
    const side = (nx * -0.6 + ny * -0.8) > 0 ? 1 : -1;                         // the side of the stick that faces the light
    const mid = [tip[0] + dx * len / 2, tip[1] + dy * len / 2];
    const g = ctx.createLinearGradient(mid[0] + nx * rad * side, mid[1] + ny * rad * side, mid[0] - nx * rad * side, mid[1] - ny * rad * side);
    g.addColorStop(0, 'rgba(255,255,255,0.55)'); g.addColorStop(0.45, 'rgba(255,255,255,0)'); g.addColorStop(1, 'rgba(0,0,0,0.30)');
    ctx.globalAlpha = pen.alphaMul; ctx.fillStyle = g; ctx.fill(path);
    ctx.restore();
    // butt end and worn tip
    const bx = tip[0] + dx * len, by = tip[1] + dy * len;
    ctx.save(); ctx.globalAlpha = 0.9 * pen.alphaMul; ctx.fillStyle = hi; ctx.beginPath(); ctx.ellipse(bx, by, rad * 0.32, rad * 0.95, ang, 0, 7); ctx.fill(); ctx.restore();
    ctx.save(); ctx.globalAlpha = 0.5 * pen.alphaMul; ctx.fillStyle = pen.pattern('dust|' + hi); ctx.beginPath(); ctx.ellipse(tip[0] + dx * 6, tip[1] + dy * 6, rad * 1.2, rad * 1.2, 0, 0, 7); ctx.fill(); ctx.restore();
    pen.chalk = false;
    pen.shape(pts, { w: 1.3, color: 'flat|' + lo, alpha: 0.75, id: id + 'o', gaps: 0, passes: 1, boil: 0.45, over: false, taper: false });
    pen.chalk = true;
    return { tip, butt: [bx, by] };
  }
  // felt eraser. Face-on (pressed to the board): wood back w x h with the grey felt rim; o.tray = lying on the tray ledge
  function eraser(pen, x, y, ang, k, id, o = {}) {
    const ctx = pen.ctx;
    ctx.save(); ctx.translate(x, y); ctx.rotate(ang);
    if (o.tray) {                                                             // lying: felt down, wood up, seen from the front
      const w = 220, body = P.rect(-w / 2, -30, w, 22, 6), felt = P.rect(-w / 2 + 2, -9, w - 4, 10, 3);
      ctx.save(); ctx.globalAlpha = 0.5; ctx.fillStyle = '#050806'; ctx.fillRect(-w / 2 + 6, 0, w, 7); ctx.restore();
      solidObj(pen, P.toPath(felt), '#6F7377', '#C9CED0', 0.35);
      solidObj(pen, P.toPath(body), '#B98E5F', '#E6C49A', 0.25);
      ctx.save(); ctx.globalAlpha = 0.18; ctx.fillStyle = '#000'; ctx.fillRect(-w / 2, -14, w, 6); ctx.restore();
      pen.chalk = false;
      pen.shape(body, { w: 1.4, color: 'flat|#3B2412', alpha: 0.8, id: id + 'tb', gaps: 0, passes: 1, boil: 0.45, over: false, taper: false });
      pen.shape(felt, { w: 1.1, color: 'flat|#2E3134', alpha: 0.7, id: id + 'tf', gaps: 0, passes: 1, boil: 0.45, over: false, taper: false });
      pen.chalk = true;
    } else {
      const w = o.w || 236, h = o.h || 84, lift = o.lift || 0;
      ctx.save(); ctx.globalAlpha = 0.38 * (1 - 0.4 * lift); ctx.fillStyle = '#040605';
      ctx.fill(P.toPath(P.rect(-w / 2 + 8 + lift * 30, -h / 2 + 11 + lift * 36, w, h, 16))); ctx.restore();
      const rim = P.rect(-w / 2, -h / 2, w, h, 16), back = P.rect(-w / 2 + 9, -h / 2 + 9, w - 18, h - 18, 11);
      solidObj(pen, P.toPath(rim), '#7A7E82', '#D7DCDD', 0.45);                 // felt with chalk dust in it
      solidObj(pen, P.toPath(back), '#BE9262', '#EBCB9F', 0.22);
      ctx.save(); ctx.clip(P.toPath(back));
      const g = ctx.createLinearGradient(0, -h / 2, 0, h / 2); g.addColorStop(0, 'rgba(255,236,205,0.35)'); g.addColorStop(1, 'rgba(0,0,0,0.25)');
      ctx.fillStyle = g; ctx.fillRect(-w / 2, -h / 2, w, h);
      ctx.strokeStyle = 'rgba(70,40,15,0.35)'; ctx.lineWidth = 1.4;                // grain
      for (let i = 0; i < 6; i++) { const yy = -h / 2 + 16 + i * (h - 30) / 5; ctx.beginPath(); ctx.moveTo(-w / 2, yy); ctx.bezierCurveTo(-w / 6, yy + 4, w / 6, yy - 4, w / 2, yy + 2); ctx.stroke(); }
      ctx.restore();
      pen.chalk = false;
      pen.shape(rim, { w: 1.6, color: 'flat|#2A2D30', alpha: 0.85, id: id + 'r', gaps: 0, passes: 1, boil: 0.5, over: false, taper: false });
      pen.shape(back, { w: 1.4, color: 'flat|#4A2E14', alpha: 0.8, id: id + 'b', gaps: 0, passes: 1, boil: 0.5, over: false, taper: false });
      pen.chalk = true;
    }
    ctx.restore();
  }

  // ---------- dust: crumbs fall and settle on the tray, fine powder drifts and fades out ----------
  // emit(t0, x, y, n, o): o.crumb (share of crumbs, 0.4), o.vx (spread), o.vy (up kick), o.dx/o.dy (mean velocity),
  // o.rx/o.ry (start spread), o.st (time spread), o.size, o.k (drag), o.life (powder life, s), o.id.
  // Seeded per emission: adding an emission never shifts the others. Velocities in world units per second.
  class Dust {
    constructor() { this.parts = []; }
    emit(t0, x, y, n, o = {}) {
      const r = K.rngOf('dust', o.id || 'e', Math.round(t0 * 1200), Math.round(x * 3), Math.round(y * 3));
      for (let i = 0; i < n; i++) {
        const crumb = r() < (o.crumb == null ? 0.4 : o.crumb);
        const q = [r(), r(), r(), r(), r(), r(), r(), r(), r(), r(), r(), r()];   // all numbers first (pitfall 6)
        this.parts.push({
          t0: t0 + q[0] * (o.st || 0), x0: x + (q[1] - 0.5) * (o.rx || 6), y0: y + (q[2] - 0.5) * (o.ry || 6),
          vx: (o.dx || 0) + (q[3] - 0.5) * (o.vx == null ? 60 : o.vx), vy: (o.dy || 0) - q[4] * (o.vy == null ? 40 : o.vy),
          k: crumb ? (o.k || 1.4) * (0.7 + 0.6 * q[5]) : 2.6 * (0.7 + 0.6 * q[5]),
          g: crumb ? 1000 * (0.7 + 0.6 * q[6]) : 140 * (0.6 + 0.8 * q[6]),
          sz: crumb ? 1.6 + q[7] * (o.size || 1.8) : 1.0 + q[7] * 0.9, a: crumb ? 0.6 + q[8] * 0.35 : 0.25 + q[8] * 0.3,
          floor: GEO.floor[0] + q[9] * (GEO.floor[1] - GEO.floor[0]), ph: q[10] * 6.28, sw: 3 + q[11] * 9,
          keep: crumb && q[10] < 0.65, life: crumb ? Infinity : (o.life || 0.9) * (0.6 + 0.6 * q[11]),
        });
      }
    }
    pos(p, tt) {
      const dt = tt - p.t0, e = Math.exp(-p.k * dt), vt = p.g / p.k;
      const x = p.x0 + p.vx * (1 - e) / p.k + Math.sin(dt * 2.3 + p.ph) * p.sw * (1 - e);
      let y = p.y0 + vt * dt + (p.vy - vt) * (1 - e) / p.k, landed = false;
      if (y >= p.floor) { y = p.floor; landed = true; }
      return [x, y, landed];
    }
    draw(pen, tt, color) {
      const ctx = pen.ctx, buckets = [new Path2D(), new Path2D(), new Path2D()], al = [0.32, 0.6, 0.9];
      for (const p of this.parts) {
        if (tt < p.t0) continue;
        const dt = tt - p.t0;
        if (dt > p.life) continue;
        const [x, y, landed] = this.pos(p, tt);
        if (landed && !p.keep) continue;
        let a = landed ? p.a * 0.55 : p.a;
        if (p.life < Infinity) a *= 1 - K.inv(p.life * 0.5, p.life, dt);
        if (a < 0.08) continue;
        const b = a < 0.45 ? 0 : a < 0.72 ? 1 : 2, s = landed ? p.sz * 0.8 : p.sz;
        buckets[b].rect(x - s / 2, y - s / 2, s, s);
      }
      ctx.save(); ctx.fillStyle = color || pen.pal.line;
      buckets.forEach((bk, i) => { ctx.globalAlpha = al[i] * pen.alphaMul; ctx.fill(bk); });
      ctx.restore();
    }
  }

  G.CHALK = { GEO, ChalkPen, makeBoard, makeTooth, makeDust, makeStreak, makeWall, makeSet, drawSet, stick, eraser, solidObj, Dust, vnoise };
})(window);
