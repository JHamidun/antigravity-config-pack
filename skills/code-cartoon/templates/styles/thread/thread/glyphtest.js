// glyphtest.js — static sheet of the cursive words (?scenes=glyphtest.js): tune glyphs before the film.
'use strict';
let pen;
window.CUES = [];
const PALT = { name: 'thread', paper: '#F4EEE2', line: '#34302C', guide: '#B8B0A4' };
function SETUP() { pen = new PEN.Pen(ctx, CW, CH, PALT); }
function renderAt(t) {
  pen.frame(t);
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.fillStyle = pen.paperPat; ctx.fillRect(0, 0, CW, CH);
  const dbg = QS.get('dbg') === '1';
  const rows = [['Мультик кодом', 120, 330, 100], ['Красная нить', 120, 760, 100]];
  for (const [str, x, y, h] of rows) {
    // copybook ruling: baseline and x-height
    for (const yy of [y, y - h]) pen.line([[60, yy], [1860, yy]], { w: 1.2, color: PALT.guide, alpha: 0.7, id: 'g' + yy, gaps: 0, passes: 1, boil: 0.4 });
    const wc = CURSIVE.wordCtrl(str, x, y, h);
    const pts = CURSIVE.crc(wc.C, 2.5);
    const R = THREAD.resample(pts, 3);
    THREAD.draw(pen, { P: R.P, S: R.S }, { w: 7, zoom: 1, id: str });
    if (dbg) wc.C.forEach(([cx, cy], i) => { ctx.fillStyle = i % 2 ? '#2266DD' : '#11AA44'; ctx.fillRect(cx - 2.5, cy - 2.5, 5, 5); });
  }
}
