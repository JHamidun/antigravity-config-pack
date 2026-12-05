// pen_text_ar.js — makes PEN.Pen.text() (engine/pencil.js: handwriting drawn CHARACTER BY CHARACTER) safe for Arabic.
// Include AFTER engine/pencil.js and engine/i18n.js:   <script src="../engine/pen_text_ar.js"></script>
// Non-Arabic strings go through the original method untouched (the ru render stays identical). An Arabic string is drawn whole-word by
// whole-word (joined letters, browser shaping, direction rtl), with the same per-drawing boil (jitter / tilt per WORD instead of per
// letter) and the same write-on parameter `o.p` (0..1) — which reveals in READING ORDER, i.e. from the right to the left.
// Same options and return value as the original: text(str, x, y, {size, font:'hand'|'handb'|'code'|'codeb'|'sans', color, align:'left'|'center'|'right',
// p, id, boil, alpha, stable, letter}) -> {x, w, h}.  `align` is physical: 'left' = left edge of the visual box at x.
// `stable` (or pen.stable) seeds the jitter without the drawing number, exactly like Pen.text; `letter` (extra spacing) is ignored
// for Arabic on purpose: spacing between joined letters breaks the joins.
(function (G) {
  'use strict';
  const PEN = G.PEN;
  if (!PEN || !PEN.Pen || !G.I18N) { console.error('pen_text_ar.js: include after pencil.js and i18n.js'); return; }
  const proto = PEN.Pen.prototype;
  const orig = proto.text;
  const FAM = { hand: "'Hand'", handb: "'HandB'", code: "'Code'", codeb: "'CodeB'", sans: "'Sans'" };
  proto.text = function (str, x, y, o = {}) {
    if (!G.I18N.isArabic(str)) return orig.call(this, str, x, y, o);
    const ctx = this.ctx, size = o.size || 48;
    ctx.font = `${size}px ${FAM[o.font || 'hand']}`;
    ctx.textBaseline = 'alphabetic';
    ctx.direction = 'rtl';
    ctx.textAlign = 'left';
    const total = ctx.measureText(str).width;
    let x0 = x;
    if (o.align === 'center') x0 = x - total / 2; else if (o.align === 'right') x0 = x - total;
    const words = G.I18N.words(ctx, str);                  // [{text, x0, x1}] relative to x0, logical order = right to left
    const prog = o.p == null ? 1 : o.p;
    const K = G.K;
    const r = K.rngOf(o.id || str, (o.stable == null ? this.stable : o.stable) ? 'stable' : this.d), boil = (o.boil == null ? 1 : o.boil) * this.boilAmp;
    ctx.fillStyle = this.pattern(o.color || this.pal.line);
    ctx.globalAlpha = (o.alpha == null ? 0.95 : o.alpha) * this.alphaMul;
    const shown = prog * words.length;                      // words appear one after another; the current one is revealed from its right edge
    for (let i = 0; i < words.length && i < shown; i++) {
      const part = Math.min(1, shown - i), w = words[i];
      const jx = (r() - 0.5) * size * 0.03 * boil, jy = (r() - 0.5) * size * 0.035 * boil, rot = (r() - 0.5) * 0.03 * boil;
      const ww = w.x1 - w.x0, cx = x0 + w.x0 + ww / 2;
      ctx.save();
      ctx.translate(cx + jx, y + jy); ctx.rotate(rot);
      if (part < 1) { ctx.beginPath(); ctx.rect(ww / 2 - (ww + 4) * part, -size * 1.2, (ww + 4) * part + 2, size * 1.8); ctx.clip(); }
      ctx.direction = 'rtl'; ctx.textAlign = 'left';
      ctx.fillText(w.text, -ww / 2, 0);
      ctx.restore();
    }
    ctx.globalAlpha = 1;
    ctx.direction = 'ltr';
    return { x: x0, w: total, h: size };
  };
  const origW = proto.textW;
  proto.textW = function (str, size, font = 'hand') {
    if (!G.I18N.isArabic(str)) return origW.call(this, str, size, font);
    this.ctx.font = `${size}px ${FAM[font]}`;
    return G.I18N.width(this.ctx, str);
  };
})(window);
