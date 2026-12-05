// paper_hero.js — the channel mascot (fried-egg Socrates, geometry of engine/hero_egg.js) as a layered paper puppet:
// every part is its own card (crisp ring, egg white, toga, sash, gold trim, badge + H, blush, brows, mouth variants, yolks,
// highlights, pupils, glasses raised on foam over the eyes, laurel, airpods), arms are two cards each on brass split pins
// (shoulder, elbow, hand), the scroll and the spatula hang on their own hand pins. Units: hero px of the 512 SVG box,
// origin between the feet, y UP (the SVG y is flipped); the caller scales the root (k units per hero px).
// Layer z (front face of each card, hero px) — back to front: tab -6, legs -3, feet 0, body 3, white 7, blush/brows/mouth 9..11,
// yolks 10..14, toga 11..17.5, glasses 22, scroll 22.5, spatula 24, upper arms 26, forearms 28, pins 30.
import * as THREE from 'three';
import * as P from './paper_engine.js';

const OX = 256, OY = 430;
const L = (x, y) => [x - OX, OY - y];                              // SVG -> hero px, y up
const S = (d, step = 3) => PEN.svgPts(d, step).map(p => L(p[0], p[1]));
const D_OUTER = 'M 150 200 Q 130 175 145 145 Q 158 122 188 110 Q 215 100 245 105 Q 275 100 305 108 Q 332 117 350 138 Q 365 158 360 188 Q 372 215 365 240 Q 372 280 360 320 Q 345 360 320 385 Q 290 405 256 405 Q 222 405 195 388 Q 168 368 155 335 Q 142 305 148 270 Q 138 240 150 200 Z';
const D_INNER = 'M 158 205 Q 142 182 158 156 Q 172 138 196 128 Q 220 120 246 124 Q 273 120 298 128 Q 322 138 338 156 Q 352 175 348 198 Q 358 220 352 246 Q 358 280 348 314 Q 335 350 312 374 Q 287 392 256 392 Q 224 392 200 376 Q 178 358 168 330 Q 156 302 162 272 Q 152 238 158 205 Z';
const D_TOGA = 'M 168 296 Q 178 290 200 294 Q 220 296 240 294 Q 258 292 278 294 Q 300 297 322 295 Q 342 290 350 298 Q 354 320 350 348 Q 346 372 338 386 Q 320 398 290 394 Q 256 395 225 394 Q 195 396 178 386 Q 168 370 164 348 Q 162 322 168 296 Z';
const D_TRIM = 'M 170 300 Q 200 296 240 298 Q 270 296 322 298 Q 342 296 350 304';
const D_SASH = 'M 300 296 Q 270 330 236 350 Q 205 368 176 380';
const D_LARC = 'M 168 138 Q 256 88 344 138';

export const COL = {
  crisp: '#C98A3C', crispEdge: '#E6B477', white: '#F5ECD6', toga: '#EEE6D4', sash: '#DCCDAE', yolk: '#F39A1E', yolkHi: '#FFD45A',
  pupil: '#211C18', badge: '#2D40D8', blush: '#F2A2B1', brow: '#3A2418', mouth: '#4A1A17', tongue: '#D9606E', leaf: '#7FA236',
  gold: '#D6AE48', glass: '#1E1E22', parch: '#E8CF93', roll: '#D7B672', wood: '#7A4A22', metal: '#B4BAC0', airpod: '#F6F6F2',
  legs: '#F3E8CF', tab: '#BE9466', olive: '#1B1F4A', brass: '#C9A23E',
};

// centerline -> closed strip polygon (half width hw, number or function of u)
function strip(C, hw) {
  const Lf = [], Rt = [];
  for (let i = 0; i < C.length; i++) {
    const a = C[Math.max(0, i - 1)], b = C[Math.min(C.length - 1, i + 1)];
    let tx = b[0] - a[0], ty = b[1] - a[1]; const tl = Math.hypot(tx, ty) || 1; tx /= tl; ty /= tl;
    const w = typeof hw === 'function' ? hw(i / (C.length - 1)) : hw;
    Lf.push([C[i][0] - ty * w, C[i][1] + tx * w]); Rt.push([C[i][0] + ty * w, C[i][1] - tx * w]);
  }
  return Lf.concat(Rt.reverse());
}
// rounded strip: strip + round caps (capsule along a polyline)
function capsule(C, hw) {
  // left side a -> b, round cap around b (clockwise), right side b -> a, round cap around a: one closed outline
  const n = C.length, body = strip(C, hw), a = C[0], b = C[n - 1];
  const d0 = Math.atan2(C[1][1] - a[1], C[1][0] - a[0]), d1 = Math.atan2(b[1] - C[n - 2][1], b[0] - C[n - 2][0]);
  const arc = (c, s0) => { const out = []; for (let i = 1; i < 10; i++) { const ang = s0 - (i / 10) * Math.PI; out.push([c[0] + Math.cos(ang) * hw, c[1] + Math.sin(ang) * hw]); } return out; };
  return body.slice(0, n).concat(arc(b, d1 + Math.PI / 2), body.slice(n), arc(a, d0 - Math.PI / 2));
}
const ell = (cx, cy, rx, ry, rot = 0, n = 0) => PEN.ellipse(cx, cy, rx, ry, rot, 0, Math.PI * 2, n || 0).slice(0, -1);
const flipY = P0 => P0.map(([x, y]) => [x, -y]);

export function buildHero(o = {}) {
  const RES = o.res || 2.6, TILE = o.tile || 150, TH = o.thick || 1.6, env = o.env;
  const root = new THREE.Group();                  // origin between the feet
  const body = new THREE.Group(); root.add(body);   // everything but the tab (the rock pivots the root)
  const card = (pts, color, z, extra = {}) => {
    const m = P.piece(Object.assign({ pts, color, depth: TH, res: RES, tile: TILE, seed: color + z + pts.length, bump: 0.6 }, extra));
    m.position.z = z; return m;
  };
  const parts = {};
  const add = (name, mesh, parent = body) => { parent.add(mesh); parts[name] = mesh; return mesh; };

  // tab: the paper strip the pop-up stands on (hidden behind the grass)
  add('tab', card([[-9, -260], [9, -260], [9, 8], [-9, 8]], COL.tab, -6), root);
  // legs + feet
  for (const s of [-1, 1]) {
    const leg = strip([[s * 30, 34], [s * 33, 20], [s * 36, 6]], 6.5);
    add('leg' + s, card(leg, COL.legs, -3, { edge: '#FFF8EA' }));
    add('foot' + s, card(ell(s * 42, 4, 17, 8), COL.crisp, 0));
  }
  // body: crisp ring card with toasted speckles, egg white on top
  const outer = S(D_OUTER, 3), inner = S(D_INNER, 3);
  add('outer', card(P.wobble(outer, 0.35, 'outer', 2, 40), COL.crisp, 3, {
    print: (x, T) => {                              // toasted edge: darker mottled band + a few bubbles, printed on the card
      const r = K.rngOf('toast'), pts = outer;
      x.save(); x.globalAlpha = 0.16; x.fillStyle = '#7A4A1C';
      for (let i = 0; i < 70; i++) { const p = pts[Math.floor(r() * pts.length)], rr = (2 + r() * 5) * T.s / 2.6; x.beginPath(); x.ellipse(T.px(p[0] + (r() - 0.5) * 8), T.py(p[1] + (r() - 0.5) * 8), rr * 1.4, rr, r() * 3, 0, Math.PI * 2); x.fill(); }
      x.globalAlpha = 0.5; x.strokeStyle = '#8A5A22'; x.lineWidth = 1.2 * T.s / 2.6;
      for (const [bx, by, br] of [[148, 220, 4], [365, 200, 5], [144, 280, 5], [362, 290, 4]]) { const q = L(bx, by); x.beginPath(); x.arc(T.px(q[0]), T.py(q[1]), br * T.s, 0, Math.PI * 2); x.stroke(); }
      x.restore();
    },
  }));
  add('inner', card(inner, COL.white, 7, {
    print: (x, T) => {                              // a soft printed shade crescent (bottom right), the way the sticker has it
      const g = x.createRadialGradient(T.px(-30), T.py(150), 10 * T.s, T.px(0), T.py(120), 170 * T.s);
      g.addColorStop(0, 'rgba(184,154,98,0)'); g.addColorStop(0.62, 'rgba(184,154,98,0)'); g.addColorStop(1, 'rgba(184,154,98,0.32)');
      x.fillStyle = g; x.fillRect(0, 0, T.W, T.H);
    },
  }));
  // face pieces on the white
  for (const bx of [180, 332]) add('blush' + bx, card(ell(...L(bx, 250), 15, 8), COL.blush, 9, { bump: 0.4 }));
  const brow = (pts) => strip(pts.map(p => L(...p)), 2.6);
  add('browL', card(brow([[197, 170], [213, 161], [229, 167]]), COL.brow, 9.5));
  add('browR', card(brow([[283, 167], [299, 161], [315, 170]]), COL.brow, 9.5));
  // mouths: smile (closed curve), open (D-shape + tongue), o (surprise)
  const mc = L(256, 268);
  const smileC = PEN.spline([[mc[0] - 26, mc[1] + 1], [mc[0], mc[1] - 12], [mc[0] + 26, mc[1] + 1]], 8);
  add('mouthSmile', card(capsule(smileC, 2.6), COL.mouth, 9.5));
  const top = PEN.spline([[mc[0] - 26, mc[1] + 2], [mc[0], mc[1] - 3], [mc[0] + 26, mc[1] + 2]], 8);
  const bot = PEN.spline([[mc[0] + 26, mc[1] + 2], [mc[0], mc[1] - 22], [mc[0] - 26, mc[1] + 2]], 8);
  add('mouthOpen', card(top.concat(bot.slice(1, -1)), COL.mouth, 9.5));
  add('tongue', card(ell(mc[0], mc[1] - 13, 12, 5.5), COL.tongue, 11));
  add('mouthO', card(ell(mc[0], mc[1] - 5, 11, 14), COL.mouth, 9.5));
  // eyes: yolk, highlight, pupil, catchlight; closed variant
  for (const [ex, side] of [[213, 'L'], [299, 'R']]) {
    const e = L(ex, 195);
    add('yolk' + side, card(ell(e[0], e[1], 26, 26), COL.yolk, 10, { edge: '#FFC56B' }));
    add('yolkHi' + side, card(ell(e[0] - 8, e[1] + 9, 9, 6, 0.4), COL.yolkHi, 11.5, { bump: 0.3 }));
    const pg = new THREE.Group(); pg.position.set(e[0], e[1], 0); body.add(pg); parts['pupilG' + side] = pg;
    add('pupil' + side, card(ell(0, 0, 9.5, 9.5), COL.pupil, 13), pg);
    add('catch' + side, card(ell(-3, 3, 3, 3), '#FFFDF6', 14.5, { bump: 0 }), pg);
    add('lid' + side, card(capsule(PEN.spline([[e[0] - 22, e[1] + 1], [e[0], e[1] - 6], [e[0] + 22, e[1] + 1]], 8), 2.4), COL.brow, 13));
    add('yolkShut' + side, card(ell(e[0], e[1] - 1, 26, 7), COL.yolk, 10));
  }
  // glasses on foam: 8 px above the pupils -> they cast a small shadow on the yolks
  const ring = (cx, cy) => { const o2 = ell(cx, cy, 34.6, 34.6, 0, 72), i2 = ell(cx, cy, 29.2, 29.2, 0, 72).reverse(); return [o2, i2]; };
  const [o1, h1] = ring(...L(213, 195)), [o2, h2] = ring(...L(299, 195));
  const glassShapes = [P.shapeOf(o1, [h1]), P.shapeOf(o2, [h2]),
    P.shapeOf(capsule([L(245, 191), L(256, 187), L(267, 191)], 2.6)),
    P.shapeOf(capsule([L(181, 188), L(165, 183)], 2.0)), P.shapeOf(capsule([L(331, 188), L(347, 183)], 2.0))];
  add('glasses', card(o1.concat(o2), COL.glass, 22, { shapes: glassShapes, edge: '#3A3A42', bump: 0.3 }));
  // airpods
  for (const ax of [156, 356]) {
    const bud = ell(...L(ax, 200), 9, 11), stem = PEN.rect(...L(ax - 3, 221), 6, 15, 3).slice(0, -1);
    add('pod' + ax, card(bud, COL.airpod, 8.5, { edge: '#FFFFFF', bump: 0.3 }));
    add('podS' + ax, card(stem, COL.airpod, 8.5, { edge: '#FFFFFF', bump: 0.3 }));
  }
  // laurel: gold arc strip, green and gold leaves (two multi-shape cards), olive
  add('larc', card(strip(S(D_LARC, 3), 1.6), COL.gold, 8.5, { metal: 0.65, rough: 0.34, env, bump: 0.2 }));
  const leaves = [[176, 148, 6, -40], [184, 138, 7, -35], [194, 128, 7, -28], [206, 118, 8, -20], [219, 110, 8, -12], [232, 104, 8, -6], [246, 100, 8, -2]];
  const green = [], goldL = [];
  leaves.forEach(([x, y, rx, a], i) => {
    for (const side of [1, -1]) {
      const lx = side > 0 ? x : 512 - x, la = (side > 0 ? a : -a) * Math.PI / 180;
      const c = L(lx, y), len = rx * 1.45, wd = 5.2, ca = Math.cos(-la), sa = Math.sin(-la), lf = [];
      for (let k = 0; k <= 16; k++) { const u = k / 8 - 1, yy = -wd * Math.sqrt(Math.max(0, 1 - u * u)) * (1 - 0.25 * u); lf.push([u * len, yy]); }
      for (let k = 15; k >= 1; k--) { const u = k / 8 - 1, yy = wd * Math.sqrt(Math.max(0, 1 - u * u)) * (1 - 0.25 * u); lf.push([u * len, yy]); }
      (i % 2 ? goldL : green).push(lf.map(([px, py]) => [c[0] + px * ca - py * sa, c[1] + px * sa + py * ca]));
    }
  });
  add('leafG', card(green.flat(), COL.leaf, 10, { shapes: green.map(s => P.shapeOf(s)), edge: '#A9C766' }));
  add('leafY', card(goldL.flat(), COL.gold, 10.5, { shapes: goldL.map(s => P.shapeOf(s)), metal: 0.65, rough: 0.34, env, bump: 0.2 }));
  add('olive', card(ell(...L(256, 96), 5.5, 5.5), COL.olive, 11));
  // toga, sash, trim, badge, H
  const toga = S(D_TOGA, 3);
  add('toga', card(P.wobble(toga, 0.35, 'toga', 2, 40), COL.toga, 11, {
    print: (x, T) => {                              // greek key along the hem, printed in gold ink; two soft folds
      x.save(); x.strokeStyle = '#B8902F'; x.lineWidth = 1.8 * T.s; x.lineJoin = 'miter'; x.globalAlpha = 0.9;
      for (let k = 0; k < 8; k++) {
        const x0 = 180 + k * 20, q = [[x0, 384], [x0 + 6, 384], [x0 + 6, 378], [x0 + 3, 378], [x0 + 3, 382], [x0 + 7, 382]].map(p => L(...p));
        x.beginPath(); q.forEach((p, i) => (i ? x.lineTo(T.px(p[0]), T.py(p[1])) : x.moveTo(T.px(p[0]), T.py(p[1])))); x.stroke();
      }
      x.globalAlpha = 0.18; x.strokeStyle = '#6E5A3A'; x.lineWidth = 1.4 * T.s;
      for (const [x0, x1] of [[200, 200], [282, 284], [322, 320]]) { const q = [L(x0, 312), L(x0 + 5, 345), L(x1, 380)]; x.beginPath(); x.moveTo(T.px(q[0][0]), T.py(q[0][1])); x.quadraticCurveTo(T.px(q[1][0]), T.py(q[1][1]), T.px(q[2][0]), T.py(q[2][1])); x.stroke(); }
      x.restore();
    },
  }));
  add('sash', card(strip(S(D_SASH, 3), 3.6), COL.sash, 13.5));
  add('trim', card(strip(S(D_TRIM, 3), 2.4), COL.gold, 13.5, { metal: 0.65, rough: 0.34, env, bump: 0.2 }));
  add('badge', card(PEN.rect(...L(239, 352), 34, 34, 8).slice(0, -1), COL.badge, 15.5, { edge: '#6A78F0' }));
  const H = [P.shapeOf(PEN.rect(...L(246, 346), 3.4, 21, 1).slice(0, -1)), P.shapeOf(PEN.rect(...L(262.6, 346), 3.4, 21, 1).slice(0, -1)),
    P.shapeOf(PEN.rect(...L(246, 337.7), 20, 3.4, 1).slice(0, -1))];
  add('H', card([L(246, 325), L(266, 325), L(266, 346), L(246, 346)], '#F7F1E3', 17.5, { shapes: H, bump: 0.2 }));

  // arms on split pins. Angles: y-up radians. hero_egg defaults (y-down): R {sh -0.25, el -0.3}, L {sh -2.35, el 0.35}.
  const L1 = 46, L2 = 42;
  const brassMat = new THREE.MeshStandardMaterial({ color: COL.brass, metalness: 0.85, roughness: 0.3, envMap: env, envMapIntensity: 1.1 });
  const pinGeo = new THREE.SphereGeometry(1, 28, 14, 0, Math.PI * 2, 0, Math.PI / 2);
  const pin = (r) => { const m = new THREE.Mesh(pinGeo, brassMat); m.rotation.x = Math.PI / 2; m.scale.set(r, r * 0.42, r); m.castShadow = true; m.receiveShadow = true; return m; };
  const arm = (side) => {
    const sh = side === 'R' ? L(340, 310) : L(170, 318);
    const g = new THREE.Group(); g.position.set(sh[0], sh[1], 0); body.add(g);
    const up = card(capsule([[0, 0], [L1, 0]], 7.4), COL.crisp, 26, { edge: COL.crispEdge }); g.add(up);
    const pS = pin(4.6); pS.position.set(0, 0, 26 + 0.2); g.add(pS);
    const e = new THREE.Group(); e.position.set(L1, 0, 0); g.add(e);
    const fo = card(capsule([[0, 0], [L2, 0]], 6.2), COL.crisp, 28, { edge: COL.crispEdge }); e.add(fo);
    const hand = card(ell(L2, 0, 9.8, 9.3), COL.crisp, 28.2, { edge: COL.crispEdge }); e.add(hand);
    const pE = pin(3.9); pE.position.set(0, 0, 28 + 0.2); e.add(pE);
    const h = new THREE.Group(); h.position.set(L2, 0, 0); e.add(h);   // hand pin: the prop hangs here
    const pH = pin(3.2); pH.position.set(0, 0, 28.4 + 0.2); h.add(pH);
    return { g, e, h, up, fo, hand };
  };
  const AR = arm('R'), AL = arm('L');
  parts.armR = AR; parts.armL = AL;
  // spatula on the right hand pin: handle (wood) + head (silver card with three slots); local y-up: handle along +y
  const spat = new THREE.Group(); AR.h.add(spat);
  spat.add(Object.assign(card(PEN.rect(-5, -8, 10, 104, 4).slice(0, -1), COL.wood, 24, { edge: '#9B6A3E' }), {}));
  const head = [[-24, 96], [24, 96], [27, 142], [-27, 142]];
  const slots = [-12, 0, 12].map(sx => capsule([[sx, 106], [sx * 1.05, 132]], 1.9).reverse());
  spat.add(card(head, COL.metal, 24.6, { holes: slots, metal: 0.55, rough: 0.36, env, envI: 0.9, edge: '#D5DADF', bump: 0.15 }));
  parts.spat = spat;
  // scroll on the left hand pin: parchment card (printed prompt) + two rolled ends (real half-cylinders)
  const scroll = new THREE.Group(); AL.h.add(scroll);
  const SW = 78, SH = 88, sx0 = -SW + 6, sy0 = -SH / 2 + 4;       // y-up: the hand grips the right edge
  scroll.add(card(PEN.rect(sx0, sy0, SW, SH, 3).slice(0, -1), COL.parch, 22.5, {
    print: (x, T) => {
      x.save(); x.font = `${13 * T.s}px 'CodeB'`; x.textBaseline = 'alphabetic';
      ['# prompt', '$ AI', '> hello'].forEach((ln, i) => { x.fillStyle = i === 2 ? '#1F8FC4' : '#3A2A18'; x.fillText(ln, T.px(sx0 + 8), T.py(sy0 + SH - 22 - i * 18)); });
      x.restore();
    },
  }));
  const rollMat = new THREE.MeshStandardMaterial({ color: COL.roll, roughness: 0.85 });
  for (const yy of [sy0, sy0 + SH]) {
    const cyl = new THREE.Mesh(new THREE.CylinderGeometry(6, 6, SW + 10, 24, 1, false), rollMat);
    cyl.rotation.z = Math.PI / 2; cyl.scale.set(1, 1, 0.55); cyl.position.set(sx0 + SW / 2, yy, 21.5);
    cyl.castShadow = cyl.receiveShadow = true; scroll.add(cyl);
  }
  parts.scroll = scroll;

  // ---------- pose ----------
  // st: { armR: {sh, el} (y-up), armL, spatAbs (absolute angle of the spatula, y-up), scrollAbs, blink 0/1, mouth
  //       'smile' | 'open' | 'o', look [x, y] in -1..1 }
  function pose(st) {
    const aR = st.armR, aL = st.armL;
    AR.g.rotation.z = aR.sh; AR.e.rotation.z = aR.el; AL.g.rotation.z = aL.sh; AL.e.rotation.z = aL.el;
    spat.rotation.z = st.spatAbs - (aR.sh + aR.el);
    scroll.rotation.z = st.scrollAbs - (aL.sh + aL.el);
    const shut = st.blink > 0.5;
    for (const s of ['L', 'R']) {
      parts['yolk' + s].visible = parts['yolkHi' + s].visible = parts['pupilG' + s].visible = !shut;
      parts['lid' + s].visible = parts['yolkShut' + s].visible = shut;
      parts['pupilG' + s].position.x = (s === 'L' ? L(213, 195)[0] : L(299, 195)[0]) + (st.look ? st.look[0] * 9 : 0);
      parts['pupilG' + s].position.y = L(0, 195)[1] + (st.look ? st.look[1] * 8 : 0);
    }
    parts.mouthSmile.visible = st.mouth === 'smile';
    parts.mouthOpen.visible = parts.tongue.visible = st.mouth === 'open';
    parts.mouthO.visible = st.mouth === 'o';
  }
  return { root, body, parts, pose, L };
}
