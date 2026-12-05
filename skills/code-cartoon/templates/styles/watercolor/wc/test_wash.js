// test_wash.js — engine bench: paper, letters with geodesic spread, a glaze, a bloom, a charge, a brush stroke.
// ?scenes=test_wash.js ; t picks the spread state (0..2)
'use strict';
const { clamp, lerp, inv, E, tw } = K;
let pen, lineCv, lctx;
const CUES = []; window.CUES = CUES;

function glyphPolys(str, x, base, size) {
  const g = GLYPHS, sc = size / g.upm;
  lctx.font = `${size}px 'Sans'`;
  const out = [];
  const chars = Array.from(str);
  for (let i = 0; i < chars.length; i++) {
    const ch = chars[i];
    if (ch === ' ') continue;
    const gx = x + lctx.measureText(chars.slice(0, i).join('')).width;
    const gl = g.glyphs[ch];
    out.push({ ch, i, contours: gl.contours.map(c => c.map(([u, v]) => [gx + u * sc, base - v * sc])) });
  }
  return out;
}

function SETUP() {
  lineCv = document.createElement('canvas'); lineCv.width = CW; lineCv.height = CH;
  lctx = lineCv.getContext('2d', { willReadFrequently: true });
  WC.init({ W: CW, H: CH, SW: CW, SH: CH, paper: '#F6F0E1' });
  const PALG = { name: 'g', line: '#55555C', guide: '#9FB3CF', paper: '#F6F0E1' };
  pen = new PEN.Pen(lctx, CW, CH, PALG);
}

function renderAt(t) {
  const tt = K.twos(t);
  pen.frame(tt);
  WC.frame(0, 0);
  lctx.setTransform(1, 0, 0, 1, 0, 0); lctx.clearRect(0, 0, CW, CH);
  const L = glyphPolys('Мультик', 160, 420, 250);
  const pigs = ['ultra', 'ultra', 'sap', 'ultra', 'ultra', 'sap', 'ultra'];
  L.forEach((g, i) => {
    for (let c = 0; c < g.contours.length; c++) pen.line(g.contours[c], { closed: true, w: 1.9, alpha: 0.5, id: 'gl' + i + '_' + c, gaps: 0, boil: 0.6 });
    const s0 = 0.1 + i * 0.12, R = 520 * E.outQ(clamp((tt - s0) / 0.7));
    const dry = clamp((tt - s0 - 0.6) / 0.6);
    const bb = PEN.bbox(g.contours.flat());
    WC.wash({ id: 'L' + i, pig: [[pigs[i], 1]], d: 0.52, polys: g.contours, offset: [3, 2], wobble: 3.5, soft: 0.15 * (1 - dry), shapeKey: 'L' + i,
      reveal: { type: 'geo', seeds: [[bb.x + bb.w * 0.3, bb.y + 10]], R, J: 16, front: 0.8 }, dry, rim: 1.1, rim2: 0.25, depl: 0.12, turb: 0.3, grav: [0, 1, 0.35],
      blooms: i === 1 ? [{ x: bb.x + bb.w * 0.5, y: bb.y + bb.h * 0.45, r: 38 * clamp((tt - s0 - 0.3) / 0.5) }] : [] });
    if (i === 3) WC.wash({ id: 'Lc' + i, pig: [['rose', 1]], d: 0.45, polys: [PEN.ellipse(bb.x + bb.w * 0.5, bb.y + bb.h * 0.7, 50, 60)], soft: 0.9, dry: 0.3,
      clipAfter: g.contours, clipKey: 'L' + i, offset: [3, 2], reveal: { type: 'radial', cx: bb.x + bb.w * 0.5, cy: bb.y + bb.h * 0.7, R: 90 * clamp((tt - 0.8) / 0.5), J: 12 } });
  });
  // glaze test: gamboge disc under an ultramarine disc
  WC.wash({ id: 'gA', pig: [['gamboge', 1]], d: 0.42, polys: [PEN.ellipse(420, 760, 170, 140)], dry: 1, rim: 1.0, rim2: 0.2 });
  WC.wash({ id: 'gB', pig: [['ultra', 1]], d: 0.36, polys: [PEN.ellipse(570, 800, 170, 140)], dry: 1, rim: 1.0, rim2: 0.2, depl: 0.2 });
  // rose with a big bloom
  WC.wash({ id: 'bl', pig: [['rose', 1]], d: 0.5, polys: [PEN.ellipse(960, 780, 200, 150)], dry: 1, rim: 1.0, rim2: 0.2,
    blooms: [{ x: 930, y: 770, r: 95, amp: 0.4, push: 0.6, rim: 1.1 }] });
  // sienna + ultramarine neutral, granulating
  WC.wash({ id: 'gr', pig: [['ultra', 0.6], ['sienna', 0.5]], d: 0.38, polys: [PEN.rect(1250, 640, 520, 300, 30)], dry: 1, rim: 0.8, turb: 0.3,
    reveal: { type: 'lin', dir: [1, 0], x0: 1250, y0: 0, R: 560 * clamp(tt / 1.2), J: 30, front: 0.5 } });
  pen.text('code-cartoon · ExampleProduct', 1250, 1010, { size: 66, font: 'hand', id: 'brand', alpha: 0.85 });
  WC.compose(ctx, lineCv);
  window.__stats = WC.stats();
}
