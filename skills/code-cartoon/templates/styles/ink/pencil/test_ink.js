// test_ink.js — engine sheet: brush strokes (wet/dry/eroded), lettering, splash, hero (ink + HERO.draw with ink pen), seal.
'use strict';
const PALI = { name: 'ink', dark: false, paper: '#F7F4EC', line: '#151311', guide: '#9A948C' };
let pen;
function SETUP() { pen = new INK.InkPen(ctx, CW, CH, PALI); }
function renderAt(t) {
  pen.frame(t);
  const cam = { x: 0, y: 0, zoom: 1 };
  K.applyCamera(ctx, CW, CH, cam, 1);
  INK.paperWorld(pen, cam);
  // row 1: strokes
  pen.brush([[-900, -460], [-700, -470], [-500, -455]], { w: 34, id: 'a' });
  pen.brush([[-900, -380], [-700, -390], [-500, -375]], { w: 34, id: 'b', dry: 0.3, dryAmt: 0.95 });
  pen.brush([[-900, -300], [-700, -310], [-500, -295]], { w: 34, id: 'c', erode: 0.35 });
  pen.brush(PEN.ellipse(-700, -100, 120, 120, 0, -2.0, -2.0 + Math.PI * 2 + 0.4, 60), { w: 30, id: 'enso', dry: 0.45, dryAmt: 0.98, tail: 0.6 });
  // lettering
  const pl = INKFONT.plan('Мультик кодом', 120, { align: 'left' });
  INKFONT.write(pen, pl, -420, -330, 1, { w: 19, id: 'tt' });
  const p2 = INKFONT.plan('Тушь', 200, { align: 'left' });
  INKFONT.write(pen, p2, -420, -60, 1, { w: 30, id: 't2' });
  // splash
  pen.splat(650, -280, 120, { id: 'sp', k: 1 });
  // heroes
  HEROI.draw(pen, { x: -60, y: 470, s: 1.25, laurel: 1, armR: { sh: -1.9, el: -0.5 }, look: [0.5, -0.3] });
  HERO.draw(pen, { x: 380, y: 470, s: 1.0, scroll: false, spatula: false, airpods: false, id: 'pen_hero' });
  pen.seal(760, 260, 170, { id: 'seal', text: 'VA' });
  INK.vignette(ctx);
}
