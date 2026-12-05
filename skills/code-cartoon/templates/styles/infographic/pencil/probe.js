// probe.js — measurements before layout: font metrics (cap height, digit widths, string widths) and hero draw cost.
// python render/still.py pencil/infographic.html st/probe 1 land "scenes=probe.js"
'use strict';
let pen;
window.CUES = [];
function SETUP() {
  pen = new PEN.Pen(ctx, CW, CH, PAL);
  const fams = { sans: "'Sans'", hand: "'Hand'", code: "'Code'", handb: "'HandB'" };
  for (const [k, f] of Object.entries(fams)) {
    ctx.font = `100px ${f}`;
    const H = ctx.measureText('Н'), x = ctx.measureText('x'), d = [...'0123456789'].map(c => ctx.measureText(c).width.toFixed(1));
    console.log(`${k}: capН=${H.actualBoundingBoxAscent.toFixed(1)} desc(р)=${ctx.measureText('р').actualBoundingBoxDescent.toFixed(1)} digits=${d.join(',')} space=${ctx.measureText(' ').width.toFixed(1)} nnbsp=${ctx.measureText(' ').width.toFixed(1)}`);
  }
  const W = (s, size, f) => { ctx.font = `${size}px ${fams[f]}`; return ctx.measureText(s).width.toFixed(0); };
  console.log('widths: ' + [
    ['Мультик кодом', 150, 'sans'], ['Инфографика', 150, 'sans'], ['code-cartoon · ExampleProduct', 70, 'sans'],
    ['строки кода', 70, 'sans'], ['20 секунд мульта —', 70, 'sans'], ['24 кадра = 1 с', 70, 'sans'],
    ['12 рисунков по 2 кадра', 70, 'sans'], ['> hero.wave()', 80, 'code'], ['Мультик кодом', 70, 'sans'],
  ].map(([s, z, f]) => `${s}@${z}=${W(s, z, f)}`).join(' | '));
  // hero cost
  const t0 = performance.now();
  for (let i = 0; i < 5; i++) { pen.frame(i / 12); HERO.draw(pen, { x: 0, y: 300, s: 1.25, color: 1, id: 'hero' }); }
  const t1 = performance.now();
  for (let i = 0; i < 24; i++) { pen.frame(i / 12); HERO.draw(pen, { x: -800 + i * 70, y: 300, s: 0.2, color: 1, id: 'mini' + i }); }
  const t2 = performance.now();
  for (let i = 0; i < 24; i++) { pen.frame(i / 12); HERO.draw(pen, { x: -800 + i * 70, y: 300, s: 0.2, color: 1, id: 'mini' + i, laurel: false, airpods: false, scroll: false }); }
  const t3 = performance.now();
  console.log(`hero big ${((t1 - t0) / 5).toFixed(1)} ms; mini full ${((t2 - t1) / 24).toFixed(1)} ms; mini lite ${((t3 - t2) / 24).toFixed(1)} ms`);
}
function renderAt(t) {
  pen.frame(t);
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  K.applyCamera(ctx, CW, CH, { x: 0, y: 0, zoom: 1 }, 1);
  LIB.paperWorld(pen, { x: 0, y: 0, zoom: 1 }, 1);
  HERO.draw(pen, { x: -500, y: 300, s: 1.25, color: 1, id: 'hero', armR: { sh: -1.25, el: -0.55 } });
  for (let i = 0; i < 12; i++) HERO.draw(pen, { x: -100 + i * 80, y: 300, s: 0.2, color: 1, id: 'mini' + i, armR: { sh: -1.25 + 0.3 * Math.sin(i), el: -0.55 } });
  for (let i = 0; i < 12; i++) HERO.draw(pen, { x: -100 + i * 80, y: 100, s: 0.2, color: 1, id: 'mlite' + i, laurel: false, airpods: false, scroll: false, armR: { sh: -1.25 + 0.3 * Math.sin(i), el: -0.55 } });
  pen.text('Мультик кодом', -900, -300, { size: 150, font: 'sans', id: 'a' });
  pen.text('2 582 строки кода', -900, -100, { size: 104, font: 'sans', id: 'b' });
}
