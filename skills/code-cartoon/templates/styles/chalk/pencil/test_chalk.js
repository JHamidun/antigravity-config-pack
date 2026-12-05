// test_chalk.js — the chalk lab: board, frame, tray, props, strokes, lettering, hatching, the hero. One still to judge the
// textures before the story is built:  python render/still.py pencil/chalk.html st/lab 0.5 land "scenes=test_chalk.js"
'use strict';
let pen, set, dust;
const GEO = CHALK.GEO;
window.CUES = [];

function ghosts(x, tooth, r) {
  x.save(); x.fillStyle = tooth; x.strokeStyle = tooth; x.lineCap = 'round';
  const gt = (str, X, Y, size, font, a, ra) => { x.save(); x.translate(X, Y); x.rotate(ra || 0); x.globalAlpha = a; x.font = `${size}px ${font}`; x.fillText(str, 0, 0); x.globalAlpha = a * 0.5; x.fillText(str, 1.5, 1); x.restore(); };
  gt('a² + b² = c²', 300, -395, 66, "'Hand'", 0.16, -0.03);
  gt('S = πr²', 560, -240, 56, "'Hand'", 0.12, 0.02);
  gt('2x + 3 = 11', -420, 345, 46, "'Hand'", 0.11, -0.01);
  x.lineWidth = 4;
  const ln = (pts, a) => { x.globalAlpha = a; x.beginPath(); x.moveTo(pts[0][0], pts[0][1]); for (const p of pts) x.lineTo(p[0], p[1]); x.stroke(); };
  ln([[660, -60], [860, -60], [660, -230], [660, -60]], 0.12);                  // a right triangle
  ln([[700, -60], [700, -95], [660, -95]], 0.1);
  ln([[560, 330], [890, 330]], 0.1); ln([[600, 360], [600, 120]], 0.1);        // axes + parabola
  const par = []; for (let i = 0; i <= 30; i++) { const u = i / 30, px = 610 + u * 260; par.push([px, 320 - Math.pow((u - 0.5) * 2, 2) * -1 * 0 - (1 - Math.pow((u - 0.5) * 2, 2)) * 170]); }
  ln(par, 0.11);
  x.restore();
  // rubbed with felt: wide passes of the board colour over the old lesson
  x.save(); x.lineCap = 'round';
  for (let i = 0; i < 16; i++) {
    const cx = -900 + r() * 1800, cy = -480 + r() * 860, ang = (r() - 0.5) * 0.9, L = 200 + r() * 500;
    x.globalAlpha = 0.25 + r() * 0.35; x.strokeStyle = PAL.paper; x.lineWidth = 50 + r() * 90;
    x.beginPath(); x.moveTo(cx - Math.cos(ang) * L / 2, cy - Math.sin(ang) * L / 2); x.lineTo(cx + Math.cos(ang) * L / 2, cy + Math.sin(ang) * L / 2); x.stroke();
  }
  x.restore();
}

function SETUP() {
  const board = CHALK.makeBoard(PAL, GEO.board, 1.25, ghosts);
  pen = new CHALK.ChalkPen(ctx, CW, CH, PAL, board);
  set = CHALK.makeSet(ctx);
  dust = new CHALK.Dust();
  dust.emit(0, -300, -120, 40, { vx: 120, vy: 80, id: 'lab1', st: 0.3 });
  dust.emit(0, 100, 0, 30, { vx: 60, vy: 30, id: 'lab2', st: 0.5 });
}

function renderAt(t) {
  pen.frame(t);
  const tt = K.twos(t);
  K.applyCamera(ctx, CW, CH, { x: 0, y: 0, zoom: 1 }, CW / 1920);
  pen.camM = ctx.getTransform();
  CHALK.drawSet(pen, set);
  // lettering
  pen.text('Мультик кодом', -800, -330, { size: 128, font: 'handb', id: 'tt' });
  // a terminal card
  const R = PEN.rect(-800, -200, 860, 330, 26);
  pen.shape(R, { w: 3.2, id: 'card', gaps: 1 });
  pen.line([[-800, -120], [60, -120]], { w: 2.6, id: 'bar', gaps: 0 });
  [0, 1, 2].forEach(i => pen.shape(PEN.ellipse(-755 + i * 40, -160, 11, 11), { w: 2.4, id: 'dot' + i, gaps: 0, color: [PAL.accent3, PAL.warm, PAL.accent2][i] }));
  pen.text('>', -760, 50, { size: 80, font: 'code', id: 'pr' });
  pen.text('hero.wave()', -700, 50, { size: 80, font: 'code', id: 'code', color: PAL.accent1 });
  // stroke and hatch swatches
  pen.line([[-760, 250], [-560, 230], [-380, 262]], { w: 2, id: 's1' });
  pen.line([[-760, 300], [-560, 280], [-380, 312]], { w: 3.4, id: 's2', color: PAL.warm });
  pen.line([[-760, 350], [-560, 330], [-380, 362]], { w: 6, id: 's3', color: PAL.accent3 });
  const sw = PEN.rect(-300, 220, 220, 140, 14);
  pen.hatch(PEN.toPath(sw), PEN.bbox(sw), { color: PAL.warm, alpha: 0.7, gap: 6, w: 4, len: 60, id: 'sw', haze: 0.12 });
  pen.shape(sw, { w: 2.4, id: 'swo', gaps: 0 });
  LIB.glow(pen, () => pen.line([[-40, 280], [180, 270]], { w: 6, color: PAL.warm, id: 'gl', gaps: 0 }), PAL.warm, 18);
  // the hero
  HERO.draw(pen, { x: 600, y: 330, s: 1.7, color: 1, id: 'hero', armR: { sh: -1.25, el: -0.55 }, look: [-0.3, 0.1] });
  // props
  CHALK.stick(pen, [-820, 421], 0.05, 86, 'white', 0, 'ts1', { lying: true });
  CHALK.stick(pen, [-720, 423], -0.08, 58, 'yellow', 0, 'ts2', { lying: true });
  CHALK.stick(pen, [640, 421], 0.06, 70, 'pink', 0, 'ts3', { lying: true });
  CHALK.stick(pen, [730, 424], -0.04, 52, 'blue', 0, 'ts4', { lying: true });
  CHALK.eraser(pen, -450, 433, 0, 1, 'tre', { tray: true });
  CHALK.stick(pen, [80, 40], -0.95, 96, 'white', 0.1, 'ws');
  CHALK.eraser(pen, 260, -330, 0.15, 1, 'bre', { lift: 0.3 });
  dust.draw(pen, tt);
  LIB.vignette(ctx);
}
