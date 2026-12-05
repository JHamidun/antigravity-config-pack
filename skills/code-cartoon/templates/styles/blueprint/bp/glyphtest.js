'use strict';
let PAPERC;
function SETUP() { PAPERC = BPP.paper(); }
function renderAt(t) {
  ctx.setTransform(1, 0, 0, 1, 960, 540);
  ctx.drawImage(PAPERC, BPP.PAPER.x0, BPP.PAPER.y0);
  BPP.grid(ctx, { x0: -900, y0: -500, x1: 924, y1: 516 }, 1);
  const rows = ['АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ', 'абвгдеёжзийклмнопрстуфхцчшщъыьэюя', 'abdfghijklmnqrstuvwz DFGILNQRSUVWYZ', '0123456789 .,:;-—·()<>_×Ø°/№=+±#$', 'Мультик кодом  ЧЕРТЁЖ  > hero.wave()', 'code-cartoon · ExampleProduct  Ø52 R32 46° ЛАВР 7×2'];
  rows.forEach((s, i) => {
    const L = GOST.layout(s, -880, -380 + i * 140, i < 4 ? 58 : 70, {});
    for (const st of L.strokes) PLOT.strokeLine(ctx, st, PLOT.sty('ink', { w: i < 4 ? 4.6 : 5.6 }));
  });
  BPP.vignette(ctx, CW, CH);
}
