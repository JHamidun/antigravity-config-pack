// hero_neon.js — the channel mascot (fried-egg Socrates, engine/hero_egg.js) re-bent as a skeleton neon sign: one tube
// per colour, geometry from the sticker (512 box, origin between the feet at SVG (256, 430)). The waving arm is classic
// neon animation: three pre-bent arm tubes and three spatula tubes; only one position is lit at a time, the other two
// stay visible as dead glass. Retraced returns (glasses, H) are blackout sections hidden behind the lit stroke.
(function (G) {
  'use strict';
  const N = G.NEON, P = G.PEN;
  const OX = 256, OY = 430;
  const D_OUTER = 'M 150 200 Q 130 175 145 145 Q 158 122 188 110 Q 215 100 245 105 Q 275 100 305 108 Q 332 117 350 138 Q 365 158 360 188 Q 372 215 365 240 Q 372 280 360 320 Q 345 360 320 385 Q 290 405 256 405 Q 222 405 195 388 Q 168 368 155 335 Q 142 305 148 270 Q 138 240 150 200 Z';
  const D_TRIM = 'M 170 300 Q 200 296 240 298 Q 270 296 322 298 Q 342 296 350 304';
  const D_SASH = 'M 300 296 Q 270 330 236 350 Q 205 368 176 380';
  const D_LAUREL = 'M 168 140 Q 256 86 344 140';

  const COL = {
    amber: [1.0, 0.30, 0.02], warmWhite: [1.0, 0.80, 0.52], yellow: [1.0, 0.72, 0.02], blue: [0.10, 0.30, 1.0],
    pink: [1.0, 0.05, 0.24], green: [0.16, 1.0, 0.07], white: [0.85, 0.90, 1.0], parch: [1.0, 0.55, 0.14],
    cyan: [0.02, 0.86, 1.0], silver: [0.66, 0.80, 1.0],
  };
  // three arm positions of the wave (upper arm shared, forearm swings): angles in radians, sticker units
  const SHOULDER = [346, 300], L1 = 46, L2 = 42, SH = -0.35;
  const FORE = [-1.58, -1.20, -0.82];

  function build(X0, Y0, s) {
    const W = ([x, y]) => [X0 + (x - OX) * s, Y0 + (y - OY) * s];
    const Wp = pts => pts.map(W);
    const svg = (d, step = 2) => Wp(P.svgPts(d, step));
    const ell = (cx, cy, rx, ry, a0, a1, n) => { const o = []; const m = n || Math.max(12, Math.ceil(Math.abs(a1 - a0) * Math.max(rx, ry) * s / 2)); for (let k = 0; k <= m; k++) { const a = a0 + (a1 - a0) * k / m; o.push([cx + rx * Math.cos(a), cy + ry * Math.sin(a)]); } return o; };
    const line = (...pts) => { const o = []; for (let i = 0; i < pts.length - 1; i++) { const a = pts[i], b = pts[i + 1], n = Math.max(2, Math.ceil(Math.hypot(b[0] - a[0], b[1] - a[1]) * s / 2)); for (let k = (i ? 1 : 0); k <= n; k++) o.push([a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n]); } return o; };
    const T = {};
    const tube = (name, color, r, pieces, o = {}) => { T[name] = new N.Tube('hero_' + name, Object.assign({ color, r, pieces }, o)); return T[name]; };

    // body: the crisp edge of the fried egg, one closed loop; electrodes at the bottom between the legs
    let outer = P.svgPts(D_OUTER, 2);
    let bi = 0, bd = 1e9;
    outer.forEach((p, i) => { const d = Math.hypot(p[0] - 256, p[1] - 405); if (d < bd) { bd = d; bi = i; } });
    outer = outer.slice(bi).concat(outer.slice(1, bi + 1));
    tube('body', COL.amber, 4.6, [{ pts: Wp(outer) }], { clipEvery: 170 });

    // legs: foot loop, leg up to the egg, blackout across behind the egg, leg down, foot loop
    const footL = ell(214, 427, 15, 7.5, Math.PI * 0.05, Math.PI * 2.05).reverse();
    const footR = ell(298, 427, 15, 7.5, Math.PI * 0.95, Math.PI * 2.95);
    tube('legs', COL.amber, 4.0, [
      { pts: Wp(footL.concat(line([226, 424], [228, 404]))) },
      { pts: Wp(line([228, 404], [284, 404])), kind: 'black' },
      { pts: Wp(line([284, 404], [286, 424]).concat(footR)) },
    ], { clipEvery: 0 });

    // glasses: temple, ring (lit loop + black retrace of its top half to reach the bridge), bridge, ring, temple
    const ringL = ell(213, 195, 32, 32, Math.PI, Math.PI * 3), ringLb = ell(213, 195, 32, 32, Math.PI * 3, Math.PI * 4);
    const ringR = ell(299, 195, 32, 32, Math.PI, Math.PI * 3), ringRb = ell(299, 195, 32, 32, Math.PI * 3, Math.PI * 4);
    tube('glasses', COL.warmWhite, 4.2, [
      { pts: Wp(line([164, 182], [181, 195])) }, { pts: Wp(ringL) }, { pts: Wp(ringLb), kind: 'black' },
      { pts: Wp(line([245, 195], [256, 186], [267, 195])) }, { pts: Wp(ringR) }, { pts: Wp(ringRb), kind: 'black' },
      { pts: Wp(line([331, 195], [348, 182])) },
    ], { clipEvery: 0, crossings: false });

    // eyes = yolks (yellow loops) and pupils (small blue loops, looking right toward the sign)
    // yolk loops start and end on their inner side: the blackout link runs behind the bridge, electrodes hidden there
    tube('eyes', COL.yellow, 3.6, [{ pts: Wp(ell(213, 197, 17, 17, 0, Math.PI * 2)) }, { pts: Wp(ell(299, 197, 17, 17, Math.PI, Math.PI * 3)), dip: -6 }], { clipEvery: 0, crossings: false, boots: false, lead: 3 });
    // pupils: a tight coil reads as a dot
    tube('pupils', COL.blue, 3.2, [{ pts: Wp(ell(218, 199, 2.6, 2.6, 0, Math.PI * 2.2)) }, { pts: Wp(ell(304, 199, 2.6, 2.6, 0, Math.PI * 2.2)), dip: 8 }], { clipEvery: 0, crossings: false, boots: false, lead: 0 });

    // mouth: an open «D» grin
    tube('mouth', COL.pink, 3.8, [{ pts: Wp(line([231, 263], [281, 263]).concat(ell(256, 263, 25, 24, 0, Math.PI))) }], { clipEvery: 0, crossings: false });

    // laurel: one green tube along the branch, a leaf loop at every station (outside, pointing up the branch)
    const br = P.svgPts(D_LAUREL, 1);
    const brLen = br.reduce((a, p, i) => i ? a + Math.hypot(p[0] - br[i - 1][0], p[1] - br[i - 1][1]) : 0, 0);
    const atLen = L => { let acc = 0; for (let i = 1; i < br.length; i++) { const d = Math.hypot(br[i][0] - br[i - 1][0], br[i][1] - br[i - 1][1]); if (acc + d >= L) { const k = (L - acc) / d; const x = br[i - 1][0] + (br[i][0] - br[i - 1][0]) * k, y = br[i - 1][1] + (br[i][1] - br[i - 1][1]) * k; return [x, y, Math.atan2(br[i][1] - br[i - 1][1], br[i][0] - br[i - 1][0]), i]; } acc += d; } const l = br[br.length - 1]; return [l[0], l[1], 0, br.length - 1]; };
    const stations = [0.06, 0.17, 0.28, 0.39, 0.61, 0.72, 0.83, 0.94];
    const lp = [];
    let prev = 0;
    for (const u of stations) {
      const [x, y, a, i] = atLen(u * brLen);
      for (let k = prev; k < i; k++) lp.push(br[k]);
      prev = i;
      // both halves point toward the crown (the top), tilted outward, away from the head
      const dir = u < 0.5 ? a - 0.62 : a + Math.PI + 0.62;
      const len = 23, wd = 7.6;
      const ca = Math.cos(dir), sa = Math.sin(dir);
      const leaf = [];
      for (let k = 0; k <= 12; k++) { const t = k / 12; const px = t * len, py = -wd * Math.sin(Math.PI * t); leaf.push([x + px * ca - py * sa, y + px * sa + py * ca]); }
      for (let k = 11; k >= 0; k--) { const t = k / 12; const px = t * len, py = wd * Math.sin(Math.PI * t); leaf.push([x + px * ca - py * sa, y + px * sa + py * ca]); }
      for (const q of leaf) lp.push(q);
    }
    for (let k = prev; k < br.length; k++) lp.push(br[k]);
    tube('laurel', COL.green, 3.0, [{ pts: Wp(lp) }], { clipEvery: 0, crossings: false });

    // toga: trim across the chest, blackout back along it, the sash down to the hip
    tube('toga', COL.white, 3.6, [{ pts: svg(D_TRIM) }, { pts: Wp(line([350, 304], [322, 298], [300, 296])), kind: 'black' }, { pts: svg(D_SASH) }], { clipEvery: 0, crossings: false });

    // H badge: blue rounded square + white H (stems joined by blackout retraces)
    const sq = [];
    const rr = (x, y, w, h, r) => { const o = []; const arc = (cx, cy, a0) => ell(cx, cy, r, r, a0, a0 + Math.PI / 2, 6); o.push(...line([x + r, y], [x + w - r, y]).slice(0, -1), ...arc(x + w - r, y + r, -Math.PI / 2), ...line([x + w, y + r], [x + w, y + h - r]).slice(1), ...arc(x + w - r, y + h - r, 0), ...line([x + w - r, y + h], [x + r, y + h]).slice(1), ...arc(x + r, y + h - r, Math.PI / 2), ...line([x, y + h - r], [x, y + r]).slice(1), ...arc(x + r, y + r, Math.PI)); return o; };
    sq.push(...rr(239, 318, 34, 34, 8));
    tube('badge', COL.blue, 3.0, [{ pts: Wp(sq) }], { clipEvery: 0, crossings: false });
    tube('H', COL.white, 2.8, [{ pts: Wp(line([247, 326], [247, 345])) }, { pts: Wp(line([247, 345], [247, 336])), kind: 'black' }, { pts: Wp(line([247, 336], [265, 336])) }, { pts: Wp(line([265, 336], [265, 326])), kind: 'black' }, { pts: Wp(line([265, 326], [265, 345])) }], { clipEvery: 0, crossings: false });

    // left arm (static) holding the scroll
    // the arm leaves the egg exactly on its outline (x 151 at this height), no hook inside
    const shL = [152, 314], elL = [131, 284], hdL = [120.3, 247.0];
    const armLpts = P.spline([shL, elL, hdL], 10).concat(ell(hdL[0], hdL[1], 8.5, 8.5, Math.PI * 0.42, Math.PI * 2.42));
    tube('armL', COL.amber, 4.2, [{ pts: Wp(armLpts) }], { clipEvery: 0, crossings: false });
    // scroll: body outline with curled rolls (rotated -0.12 about the hand), text lines in cyan
    const rot = (p, a, c) => { const co = Math.cos(a), si = Math.sin(a), x = p[0], y = p[1]; return [c[0] + x * co - y * si, c[1] + x * si + y * co]; };
    const RS = -0.12, x0 = -72, y0 = -48, SW = 78, SHh = 88;
    // the rolls are stadiums (rolled paper), not ellipses (an ellipse across the full width reads as a tin can's rim)
    const stadium = (cx, cy, w, h) => {
      const r = h / 2, xr = cx + w / 2 - r, xl = cx - w / 2 + r, o = [];
      o.push(...ell(xr, cy, r, r, 0, -Math.PI / 2, 8), ...line([xr, cy - r], [xl, cy - r]).slice(1), ...ell(xl, cy, r, r, -Math.PI / 2, -Math.PI * 1.5, 14).slice(1),
        ...line([xl, cy + r], [xr, cy + r]).slice(1), ...ell(xr, cy, r, r, Math.PI / 2, 0, 8).slice(1));
      return o;
    };
    const RW = SW + 16, RH = 13;
    const rs = p => Wp([p].map(q => rot(q, RS, hdL)))[0];
    const RP = pts => pts.map(rs);
    tube('scroll', COL.parch, 3.4, [
      { pts: RP(stadium(x0 + SW / 2, y0, RW, RH)) },                                                     // top roll
      { pts: RP(line([x0 + SW / 2 + RW / 2, y0], [x0, y0 + RH / 2])), kind: 'black' },
      { pts: RP(line([x0, y0 + RH / 2], [x0, y0 + SHh - RH / 2])) },                                     // left edge
      { pts: RP(line([x0, y0 + SHh - RH / 2], [x0 + SW / 2 + RW / 2, y0 + SHh])), kind: 'black' },
      { pts: RP(stadium(x0 + SW / 2, y0 + SHh, RW, RH)) },                                                // bottom roll
      { pts: RP(line([x0 + SW / 2 + RW / 2, y0 + SHh], [x0 + SW, y0 + SHh - RH / 2])), kind: 'black' },
      { pts: RP(line([x0 + SW, y0 + SHh - RH / 2], [x0 + SW, y0 + RH / 2])) },                           // right edge
    ], { clipEvery: 0, crossings: false });
    // three text lines written back and forth (boustrophedon): the blackout links are short hops at the line ends
    const tl = [[x0 + 12, y0 + 24, 48], [x0 + 12, y0 + 44, 32], [x0 + 12, y0 + 64, 42]];
    tube('scrollText', COL.cyan, 2.6, tl.map(([x, y, w], i) => ({ pts: line(...(i % 2 ? [[x + w, y], [x, y]] : [[x, y], [x + w, y]])).map(p => rs(p)), dip: 0 })), { clipEvery: 0, crossings: false });

    // right arm: three positions (upper arm shared, forearm swings) + three spatulas
    const elbow = [SHOULDER[0] + Math.cos(SH) * L1, SHOULDER[1] + Math.sin(SH) * L1];
    const arms = [], spats = [];
    FORE.forEach((a2, k) => {
      const hand = [elbow[0] + Math.cos(a2) * L2, elbow[1] + Math.sin(a2) * L2];
      const ap = P.spline([SHOULDER, elbow, hand], 10).concat(ell(hand[0], hand[1], 8.5, 8.5, a2 + Math.PI, a2 + Math.PI * 3));
      arms.push(tube('armR' + k, COL.amber, 4.2, [{ pts: Wp([[356, 296]].concat(ap)) }], { clipEvery: 0, crossings: false, z: 1 }));
      // spatula along the forearm: handle, head outline (rounded trapezoid), two slots
      const dir = [Math.cos(a2), Math.sin(a2)], nrm = [-dir[1], dir[0]];
      const P2 = (u, v) => [hand[0] + dir[0] * u + nrm[0] * v, hand[1] + dir[1] * u + nrm[1] * v];
      const head = [P2(90, -17), P2(128, -21), P2(132, 0), P2(128, 21), P2(90, 17), P2(90, -17)];
      spats.push(tube('spat' + k, COL.silver, 3.4, [
        { pts: Wp(line(P2(10, 0), P2(90, 0))) },
        { pts: Wp(P.spline(head, 8)) },
        { pts: Wp(line(P2(100, -7), P2(121, -7))), dip: 0 },
        { pts: Wp(line(P2(100, 7), P2(121, 7))), dip: 0 },
      ], { clipEvery: 0, crossings: false, z: 1 }));
    });
    return { T, arms, spats, COL, order: ['body', 'legs', 'toga', 'badge', 'H', 'mouth', 'eyes', 'pupils', 'glasses', 'laurel', 'armL', 'scroll', 'scrollText'] };
  }

  G.HERO_NEON = { build, COL, FORE };
})(window);
