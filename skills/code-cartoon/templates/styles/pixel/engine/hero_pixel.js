// hero_pixel.js — the channel mascot (fried-egg Socrates) as a pixel-art SPRITE for the «Пиксель-арт» style.
// Geometry = engine/hero_egg.js (same SVG paths, joints, props; copied because hero_egg keeps them private), rasterised
// at pixel centres on a 120x104 sprite at ~0.19 px per hero unit (~66 px tall = 396 px on the 1080p frame), then:
//   - flat PICO-8 colours with 2-3 tone ramps per material (light from the top-left: highlight band / base / shadow
//     crescent computed by shifting the region — no gradients, no anti-aliasing);
//   - face details placed by hand at integer pixels (midpoint circles for the glasses, 2x2 pupils, 1 px glints);
//   - a 1 px black outline around the whole silhouette = empty pixels 4-adjacent to it (PX.outline).
// Poses are separate rasters (cache by key), not scaled copies: wave frames, blink, landing squash. Anchor = between the
// feet on the ground line. HEROPX.get(cfg) -> sprite; HEROPX.WAVE = the 4 wave frames.
(function (G) {
  'use strict';
  const PX = G.PX, NONE = PX.NONE;
  const OX = 256, OY = 430;                                   // SVG point of the feet (hero_egg local origin)
  const D_OUTER = 'M 150 200 Q 130 175 145 145 Q 158 122 188 110 Q 215 100 245 105 Q 275 100 305 108 Q 332 117 350 138 Q 365 158 360 188 Q 372 215 365 240 Q 372 280 360 320 Q 345 360 320 385 Q 290 405 256 405 Q 222 405 195 388 Q 168 368 155 335 Q 142 305 148 270 Q 138 240 150 200 Z';
  const D_INNER = 'M 158 205 Q 142 182 158 156 Q 172 138 196 128 Q 220 120 246 124 Q 273 120 298 128 Q 322 138 338 156 Q 352 175 348 198 Q 358 220 352 246 Q 358 280 348 314 Q 335 350 312 374 Q 287 392 256 392 Q 224 392 200 376 Q 178 358 168 330 Q 156 302 162 272 Q 152 238 158 205 Z';
  const D_TOGA = 'M 168 296 Q 178 290 200 294 Q 220 296 240 294 Q 258 292 278 294 Q 300 297 322 295 Q 342 290 350 298 Q 354 320 350 348 Q 346 372 338 386 Q 320 398 290 394 Q 256 395 225 394 Q 195 396 178 386 Q 168 370 164 348 Q 162 322 168 296 Z';
  const C = { crisp: 4, crispHi: 9, crispLo: 2, white: 7, whiteLo: 15, toga: 6, togaLo: 13, trim: 10, trimLo: 9, badge: 12,
    badgeLo: 1, yolk: 9, yolkHi: 10, yolkLo: 4, pupil: 0, glass: 0, glint: 7, brow: 1, mouth: 2, tongue: 8, blush: 14,
    leaf: 11, leafLo: 3, olive: 2, parch: 15, parchLo: 9, roll: 4, ink: 4, inkHi: 12, wood: 4, woodLo: 2, metal: 6,
    metalLo: 5, outline: 0 };
  const DEF = { s: 0.193, squash: 0, blink: 0, mouth: 'smile', look: [0, 0], armR: { sh: -0.25, el: -0.3 }, spatAng: 0.1,
    armL: { sh: -2.35, el: 0.35 }, legs: [0, 0] };
  const SW = 120, SH = 104, AX = 60, AY = 100;
  const cache = new Map();

  function build(cfg0) {
    const c = Object.assign({}, DEF, cfg0);
    c.armR = Object.assign({}, DEF.armR, cfg0.armR); c.armL = Object.assign({}, DEF.armL, cfg0.armL);
    const spr = PX.sprite(SW, SH, AX, AY), put = PX.sput(spr);
    const qx = 1 + c.squash * 0.55, qy = 1 - c.squash;
    // hero units (SVG) -> sprite pixels
    const P = (x, y) => [AX + (x - OX) * c.s * qx, AY + (y - OY) * c.s * qy];
    const PL = (lx, ly) => [AX + lx * c.s * qx, AY + ly * c.s * qy];           // local units (origin at the feet)
    const poly = d => PX.svgPoly(d, 8).map(p => P(p[0], p[1]));
    // region masks (rasterised at pixel centres)
    const region = pts => { const m = new Uint8Array(SW * SH); PX.polyFill(pts, 1, (x, y) => { if (x >= 0 && y >= 0 && x < SW && y < SH) m[y * SW + x] = 1; }); return m; };
    const at = (m, x, y) => (x >= 0 && y >= 0 && x < SW && y < SH ? m[y * SW + x] : 0);
    const outer = region(poly(D_OUTER)), inner = region(poly(D_INNER)), toga = region(poly(D_TOGA));

    // ---- legs and feet (behind the body) ----
    for (const side of [-1, 1]) {
      const lift = side < 0 ? c.legs[0] : c.legs[1];
      const top = PL(side * 30, -40), foot = PL(side * 34, -8 - lift);
      for (let y = Math.round(top[1]); y <= Math.round(foot[1]); y++) { put(Math.round(foot[0]) - 1, y, C.white); put(Math.round(foot[0]), y, C.white); }
      PX.ellipseFill(foot[0] + side * 1.2, foot[1] + 0.6, 3.6, 2.1, C.crisp, put);
      put(Math.round(foot[0] + side * 1.2) - side * 1, Math.round(foot[1]) - 1, C.crispHi);
    }

    // ---- body: crisp ring (outer - inner) with a bevel, egg white with a shadow crescent ----
    for (let y = 0; y < SH; y++) for (let x = 0; x < SW; x++) {
      if (!at(outer, x, y)) continue;
      if (!at(inner, x, y)) {
        let col = C.crisp;
        if (!at(outer, x - 1, y - 1) || !at(outer, x - 1, y)) col = C.crispHi;          // top-left outer edge catches light
        if (!at(outer, x + 1, y + 1) || !at(outer, x + 1, y)) col = C.crispLo;          // bottom-right edge in shadow
        if (!at(outer, x, y - 1) && x < AX + 4) col = C.crispHi;
        put(x, y, col);
      } else {
        put(x, y, at(inner, x + 3, y + 2) ? C.white : C.whiteLo);                        // crescent: bottom-right
      }
    }
    // bumps of the fried crisp edge (hero_egg: 4 little circles) as single darker pixels on the ring
    for (const [bx, by] of [[148, 220], [365, 200], [144, 280], [362, 290]]) { const p = P(bx, by); put(Math.round(p[0]) + (bx < OX ? 1 : -1), Math.round(p[1]), C.crispLo); }

    // ---- toga: base, right-side shadow, folds, gold trim on top, greek-key hem, sash ----
    for (let y = 0; y < SH; y++) for (let x = 0; x < SW; x++) {
      if (!at(toga, x, y) || !at(outer, x, y)) continue;
      put(x, y, at(toga, x + 2, y + 1) && at(outer, x + 2, y + 1) ? C.toga : C.togaLo);
    }
    let trimRow = SH;
    for (let y = 0; y < SH && trimRow === SH; y++) for (let x = 0; x < SW; x++) if (at(toga, x, y)) { trimRow = y; break; }
    for (let x = 0; x < SW; x++) {
      if (at(toga, x, trimRow + 1) && at(outer, x, trimRow + 1)) put(x, trimRow + 1, C.trim);
      if (at(toga, x, trimRow + 2) && at(outer, x, trimRow + 2)) put(x, trimRow + 2, C.trimLo);
      if (at(toga, x, trimRow) && at(outer, x, trimRow)) put(x, trimRow, C.trim);
    }
    // sash: diagonal from the right shoulder down to the left hip (hero_egg D_SASH 300,296 -> 176,380)
    { const a = P(296, 304), b = P(184, 378); PX.line(a[0], a[1], b[0], b[1], C.togaLo, (x, y) => { if (at(toga, x, y)) put(x, y, C.togaLo); }); }
    // greek-key hem: a row of gold dashes two rows above the bottom of the toga
    let hem = 0;
    for (let y = SH - 1; y >= 0 && !hem; y--) for (let x = 0; x < SW; x++) if (at(toga, x, y) && at(outer, x, y)) { hem = y; break; }
    for (let x = 0; x < SW; x++) if (at(toga, x, hem - 2) && at(toga, x - 1, hem - 2) && at(toga, x + 1, hem - 2) && x % 3 !== 0) put(x, hem - 2, C.trim);

    // ---- H badge: 7x7 blue square with a navy rim, white H ----
    { const p = P(256, 335), bx = Math.round(p[0]) - 3, by = Math.round(p[1]) - 3;
      for (let j = 0; j < 7; j++) for (let i = 0; i < 7; i++) put(bx + i, by + j, (i === 0 || j === 0 || i === 6 || j === 6) ? C.badgeLo : C.badge);
      put(bx, by, C.toga); put(bx + 6, by, C.toga); put(bx, by + 6, C.toga); put(bx + 6, by + 6, C.togaLo);   // rounded corners
      for (let j = 2; j <= 4; j++) { put(bx + 2, j + by, C.white); put(bx + 4, j + by, C.white); }
      put(bx + 3, by + 3, C.white); }

    // ---- face ----
    const eyeY = Math.round(P(0, 195)[1]), eyeL = AX - 8, eyeR = AX + 8;
    // blush under the glasses
    for (const ex of [eyeL - 3, eyeR + 3]) { put(ex - 1, eyeY + 8, C.blush); put(ex, eyeY + 8, C.blush); }
    // mouth
    const my = Math.round(P(0, 268)[1]);
    if (c.mouth === 'open') {
      const rows = [[-4, 4], [-4, 4], [-3, 3], [-2, 2]];
      rows.forEach(([a, b], j) => { for (let i = a; i <= b; i++) put(AX + i, my + j, C.mouth); });
      for (let i = -2; i <= 2; i++) put(AX + i, my + 3, C.tongue); put(AX - 1, my + 2, C.tongue); put(AX, my + 2, C.tongue); put(AX + 1, my + 2, C.tongue);
      for (let i = -3; i <= 3; i++) put(AX + i, my, C.white);                                                     // teeth row
      put(AX - 4, my, C.mouth); put(AX + 4, my, C.mouth);
    } else {
      put(AX - 4, my, C.mouth); put(AX + 4, my, C.mouth);
      for (let i = -3; i <= 3; i++) put(AX + i, my + 1, C.mouth);
      put(AX - 1, my + 2, C.mouth); put(AX, my + 2, C.mouth); put(AX + 1, my + 2, C.mouth);
    }
    // eyes = yolks behind the glasses; blink = a closed lid line
    for (const ex of [eyeL, eyeR]) {
      if (c.blink >= 0.75) {
        for (let i = -4; i <= 4; i++) put(ex + i, eyeY + (Math.abs(i) > 2 ? 0 : 1), C.yolkLo);
      } else {
        PX.ellipseFill(ex + 0.5, eyeY + 0.5, 5.3, 5.3, C.yolk, put);
        PX.ellipseFill(ex + 0.5 - 1.6, eyeY + 0.5 - 1.6, 2.6, 2.4, C.yolkHi, put);           // highlight top-left
        for (let i = -3; i <= 3; i++) { put(ex + i, eyeY + 5, C.yolkLo); }                   // shaded bottom edge
        put(ex + 4, eyeY + 3, C.yolkLo); put(ex + 4, eyeY + 4, C.yolkLo); put(ex - 4, eyeY + 4, C.yolkLo);
        const lx = Math.round(c.look[0] * 2), ly = Math.round(c.look[1] * 2);
        for (const [i, j] of [[0, 0], [1, 0], [0, 1], [1, 1]]) put(ex + lx + i, eyeY + ly + j, C.pupil);
        put(ex + lx, eyeY + ly, C.glint);
      }
    }
    // glasses: midpoint circles r = 6, bridge, temples, lens glint
    const circle = (cx, cy, r, col) => {
      let x = r, y = 0, e = 1 - r;
      while (x >= y) {
        for (const [a, b] of [[x, y], [y, x], [-y, x], [-x, y], [-x, -y], [-y, -x], [y, -x], [x, -y]]) put(cx + a, cy + b, col);
        y++; if (e < 0) e += 2 * y + 1; else { x--; e += 2 * (y - x) + 1; }
      }
    };
    circle(eyeL, eyeY, 6, C.glass); circle(eyeR, eyeY, 6, C.glass);
    for (let i = eyeL + 7; i <= eyeR - 7; i++) put(i, eyeY - 1, C.glass);                    // bridge
    put(eyeL - 7, eyeY - 1, C.glass); put(eyeL - 8, eyeY - 2, C.glass);                     // temples
    put(eyeR + 7, eyeY - 1, C.glass); put(eyeR + 8, eyeY - 2, C.glass);
    if (c.blink < 0.75) { put(eyeL - 3, eyeY - 4, C.glint); put(eyeL - 4, eyeY - 3, C.glint); put(eyeR - 3, eyeY - 4, C.glint); put(eyeR - 4, eyeY - 3, C.glint); }
    // brows
    for (const ex of [eyeL, eyeR]) { const by = eyeY - 9; put(ex - 2, by + 1, C.brow); put(ex - 1, by, C.brow); put(ex, by, C.brow); put(ex + 1, by, C.brow); put(ex + 2, by + 1, C.brow); }

    // ---- laurel: a thin dark stem along the arc over the head, leaf pairs pointing up and out every 2 px, gold leaves
    //      between the green ones (hero_egg alternates leaf green and gold), a plum berry at the top ----
    { const arc = PX.svgPoly('M 170 142 Q 256 84 342 142', 40).map(p => P(p[0], p[1]));
      const seen = new Set(), pts = [];
      for (const p of arc) { const x = Math.round(p[0]), y = Math.round(p[1]), k = x + ',' + y; if (!seen.has(k)) { seen.add(k); pts.push([x, y]); } }
      for (const [x, y] of pts) put(x, y, C.leafLo);
      pts.forEach(([x, y], i) => {
        const side = x < AX ? -1 : 1, mid = Math.abs(x - AX) <= 1;
        if (mid || i % 2) return;
        const gold = (i / 2) % 3 === 1;
        put(x, y - 1, gold ? C.trim : C.leaf);                    // outer leaf: base above the stem, tip out
        put(x + side, y - 2, gold ? C.trim : C.leaf);
        put(x + side, y - 1, gold ? C.trimLo : C.leafLo);
        put(x, y + 1, C.leaf);                                    // inner leaf under the stem
        put(x + side, y + 1, C.leafLo);
      });
      const o = P(256, 92); const ox = Math.round(o[0]), oy = Math.round(o[1]);
      put(ox - 1, oy, C.olive); put(ox, oy, C.olive); put(ox - 1, oy + 1, C.olive); put(ox, oy + 1, C.olive); put(ox - 1, oy, C.blush); }

    // ---- arms and props ----
    const armPts = side => {
      const a = side === 'L' ? c.armL : c.armR, sh = side === 'L' ? PL(-86, -112) : PL(84, -120);
      const l1 = 46 * c.s, l2 = 42 * c.s;
      const el = [sh[0] + Math.cos(a.sh) * l1, sh[1] + Math.sin(a.sh) * l1], ang2 = a.sh + a.el;
      return { sh, el, ang2, hand: [el[0] + Math.cos(ang2) * l2, el[1] + Math.sin(ang2) * l2] };
    };
    const thick = (a, b, w, col) => {                    // thick segment = polygon at pixel centres
      const dx = b[0] - a[0], dy = b[1] - a[1], L = Math.hypot(dx, dy) || 1, nx = -dy / L * w / 2, ny = dx / L * w / 2;
      PX.polyFill([[a[0] + nx, a[1] + ny], [b[0] + nx, b[1] + ny], [b[0] - nx, b[1] - ny], [a[0] - nx, a[1] - ny]], col, put);
    };
    const rotPts = (pts, o, ang) => pts.map(([x, y]) => [o[0] + x * Math.cos(ang) - y * Math.sin(ang), o[1] + x * Math.sin(ang) + y * Math.cos(ang)]);
    // left: scroll behind the hand (hand grips its right edge)
    { const A = armPts('L'), s = c.s, hx = A.hand[0], hy = A.hand[1];
      const W0 = 78 * s, H0 = 88 * s, x0 = -W0 + 6 * s, y0 = -H0 / 2 - 4 * s;
      const body = rotPts([[x0, y0], [x0 + W0, y0], [x0 + W0, y0 + H0], [x0, y0 + H0]], [hx, hy], -0.12);
      PX.polyFill(body, C.parch, put);
      for (const yy of [y0, y0 + H0]) {
        const roll = rotPts([[x0 - 5 * s, yy - 6 * s], [x0 + W0 + 5 * s, yy - 6 * s], [x0 + W0 + 5 * s, yy + 6 * s], [x0 - 5 * s, yy + 6 * s]], [hx, hy], -0.12);
        PX.polyFill(roll, C.roll, put);
        const hi = rotPts([[x0 - 4 * s, yy - 5 * s], [x0 + W0 + 4 * s, yy - 5 * s], [x0 + W0 + 4 * s, yy - 1 * s], [x0 - 4 * s, yy - 1 * s]], [hx, hy], -0.12);
        PX.polyFill(hi, C.parchLo, put);
      }
      // three text lines «# prompt / $ AI / > hello»: 1 px ink lines, the last one blue
      [[0.18, 0.62, C.ink], [0.18, 0.42, C.ink], [0.18, 0.7, C.inkHi]].forEach(([u0, u1, col], i) => {
        const yy = y0 + H0 * (0.3 + i * 0.22);
        const a = rotPts([[x0 + W0 * u0, yy]], [hx, hy], -0.12)[0], b = rotPts([[x0 + W0 * u1, yy]], [hx, hy], -0.12)[0];
        PX.line(Math.round(a[0]), Math.round(a[1]), Math.round(b[0]), Math.round(b[1]), col, put);
      });
      thick(A.sh, A.el, 3.2, C.crisp); thick(A.el, A.hand, 3.0, C.crisp);
      PX.ellipseFill(A.hand[0], A.hand[1], 2.3, 2.2, C.crisp, put); put(Math.round(A.hand[0]) - 1, Math.round(A.hand[1]) - 1, C.crispHi); }
    // right: spatula (handle + slotted head) behind the hand
    { const A = armPts('R'), s = c.s, h = A.hand, ang = c.spatAng;
      const handle = rotPts([[-5 * s, -96 * s], [5 * s, -96 * s], [5 * s, 8 * s], [-5 * s, 8 * s]], h, ang);
      PX.polyFill(handle, C.wood, put);
      const head = rotPts([[-24 * s, -96 * s], [24 * s, -96 * s], [27 * s, -142 * s], [-27 * s, -142 * s]], h, ang);
      PX.polyFill(head, C.metal, put);
      const headLo = rotPts([[8 * s, -98 * s], [24 * s, -98 * s], [27 * s, -140 * s], [12 * s, -140 * s]], h, ang);
      PX.polyFill(headLo, C.metalLo, put);
      for (const sx of [-12, 0, 12]) { const a = rotPts([[sx * s, -106 * s], [sx * s, -132 * s]], h, ang); PX.line(Math.round(a[0][0]), Math.round(a[0][1]), Math.round(a[1][0]), Math.round(a[1][1]), C.metalLo, put); }
      thick(A.sh, A.el, 3.2, C.crisp); thick(A.el, A.hand, 3.0, C.crisp);
      PX.ellipseFill(A.hand[0], A.hand[1], 2.3, 2.2, C.crisp, put); put(Math.round(A.hand[0]) - 1, Math.round(A.hand[1]) - 1, C.crispHi); }

    PX.outline(spr, C.outline);
    return spr;
  }

  function get(cfg = {}) {
    const key = JSON.stringify(cfg);
    if (!cache.has(key)) cache.set(key, build(cfg));
    return cache.get(key);
  }
  // wave cycle: 4 frames (low, mid, high, mid) of the right forearm with the spatula; the face smiles open
  // the elbow stays out to the side, the forearm swings outward (never over the head): forearm angle -1.45 / -1.2 /
  // -0.95 rad, the spatula follows the forearm (+ pi/2) with a small wrist flick at the ends
  const WAVE = [
    { armR: { sh: -0.4, el: -1.05 }, spatAng: 0.1, mouth: 'open' },
    { armR: { sh: -0.4, el: -0.8 }, spatAng: 0.4, mouth: 'open' },
    { armR: { sh: -0.4, el: -0.55 }, spatAng: 0.7, mouth: 'open' },
    { armR: { sh: -0.4, el: -0.8 }, spatAng: 0.4, mouth: 'open' },
  ];
  G.HEROPX = { get, build, WAVE, C, DEF, SW, SH, AX, AY };
})(window);
