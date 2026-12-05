// test_sheet.js — QA sheets for the pixel engine (not part of the film): ?scenes=test_sheet.js
//   t = 0: palette + the whole bitmap font (every glyph), t = 1: hero poses (idle, wave 0-3, blink, squash, open mouth),
//   t = 2: the title logo treatments (cold / warm ramps, outline, shadow) and the dialog box.
'use strict';
const CUES = []; window.CUES = CUES;
function SETUP() {}
function renderAt(t) {
  PX.cam.x = 0; PX.cam.y = 0;
  const page = Math.round(t);
  PX.clear(1);
  if (page === 0) {
    for (let i = 0; i < 16; i++) { PX.rect(4 + i * 19, 3, 17, 10, i); }
    const chars = PX.CHARS();
    let x = 4, y = 18;
    for (const ch of chars) {
      if (x > 308) { x = 4; y += 13; }
      PX.text(ch, x, y, { color: 7, mono: true });
      x += 9;
    }
    PX.text('МУЛЬТИК КОДОМ · ПИКСЕЛЬ-АРТ', 4, y + 16, { color: 10 });
    PX.text('Мультик кодом: hero.wave()', 4, y + 30, { color: 12 });
    PX.text('code-cartoon · ExampleProduct', 4, y + 44, { color: 7 });
  } else if (page === 1 || page === 3) {
    const poses = page === 1 ? [{}, HEROPX.WAVE[0], HEROPX.WAVE[1]] : [HEROPX.WAVE[2], { blink: 1 }, { squash: 0.12 }];
    poses.forEach((p, i) => { PX.rect(i * 107, 0, 106, 180, i % 2 ? 1 : 2); PX.blit(HEROPX.get(p), 53 + i * 107, 150); });
    PX.text(page === 1 ? 'idle  w0  w1' : 'w2  blink  squash', 4, 160, { color: 7 });
  } else {
    for (let y = 0; y < 180; y++) for (let x = 0; x < 320; x++) PX.pset(x, y, y < 90 ? (PX.bayer(x, y) < y / 6 ? 1 : 0) : (PX.bayer(x, y) < (y - 90) / 6 ? 9 : 8));
    PX.text('МУЛЬТИК', 160, 6, { scale: 4, align: 'center', ramp: [7, 7, 6, 12], outline: 0, extrude: { dy: 4, c: 13, lo: 1, edge: 1 } });
    PX.text('КОДОМ', 160, 48, { scale: 4, align: 'center', ramp: [7, 7, 6, 12], outline: 0, extrude: { dy: 4, c: 12, lo: 1, edge: 1 } });
    PX.text('ПИКСЕЛЬ-АРТ', 160, 100, { scale: 3, align: 'center', ramp: [10, 10, 9, 8], outline: 0, extrude: { dy: 4, c: 2, lo: 0, edge: 0 } });
    PX.text('ПИКСЕЛЬ-АРТ', 160, 140, { scale: 3, align: 'center', ramp: [10, 10, 9, 8], outline: 0, extrude: { dy: 4, c: 4, lo: 2, edge: 2 } });
  }
  PX.present(ctx);
}
