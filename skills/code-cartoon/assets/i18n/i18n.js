// i18n.js — language layer for the cartoon21 localisation (installed into every style as engine/i18n.js).
// Include it FIRST in the page (before core.js / the scenes):   <script src="../engine/i18n.js"></script>
// then your own strings:                                          <script src="../engine/strings.js"></script>
//
//   ?lang=ru|ar|fr   (default ru = the original film)
//   LANG, RTL                     current language, true for Arabic
//   S(key)                        string of the current language from window.STR = {ru:{...}, ar:{...}, fr:{...}}; a missing
//                                 key in ar/fr logs console.error (render.py aborts on it) and falls back to the ru string
//   I18N.alias({Hand: 'Lemonada', ...})  makes the page's existing canvas font aliases Arabic-capable: for lang=ar an extra
//                                 @font-face with the SAME alias name but an Arabic font and unicode-range = Arabic blocks, so
//                                 Latin/digits keep using the page's own face and Arabic letters use the Arabic face; the faces
//                                 are preloaded (document.fonts.ready waits for them). Call it right after including this file.
//   I18N.draw(ctx, str, x, y, o)  draws a WHOLE string with correct Arabic shaping (never char by char!) — see below
//   I18N.width(ctx, str)          measureText width of a whole string
//   I18N.words(str)               [{text, x0, x1}] word boxes of a whole string in the current ctx.font (for per-word effects)
//
// Fonts live in ../fonts/ (lang.css + TTFs installed by tools/install_i18n.py). Arabic fonts: Cairo (sans), Lemonada (hand,
// friendly), Aref Ruqaa (calligraphic), Lalezar / Changa (display), Reem Kufi (kufi), Katibeh, El Messiri, Amiri (serif).
(function (G) {
  'use strict';
  const Q = new URLSearchParams(location.search);
  const LANG = (Q.get('lang') || 'ru').toLowerCase();
  G.LANG = LANG;
  G.RTL = LANG === 'ar';
  G.STR = G.STR || { ru: {}, ar: {}, fr: {} };
  const AR_RE = /[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]/;
  const AR_RANGE = 'U+0600-06FF,U+0750-077F,U+FB50-FDFF,U+FE70-FEFF,U+200C-200F,U+061F,U+060C';

  G.S = function (key) {
    const t = G.STR[LANG] && G.STR[LANG][key];
    if (t !== undefined) return t;
    if (LANG !== 'ru') console.error('i18n: missing string "' + key + '" for lang ' + LANG);
    const r = G.STR.ru && G.STR.ru[key];
    if (r === undefined) console.error('i18n: unknown string key "' + key + '"');
    return r === undefined ? key : r;
  };

  const I18N = G.I18N = { LANG, RTL: G.RTL, isArabic: s => AR_RE.test(s || ''), pending: [] };

  // alias: {pageFontAlias: 'ArabicFamilyName'}  (family names as in fonts/lang.css, e.g. 'Cairo', 'Lemonada', 'Aref Ruqaa')
  // The weight argument (default 700) selects the face; bold aliases should pass 700/900.
  I18N.alias = function (map, weights) {
    if (!G.RTL) return;
    const base = new URL('../fonts/', location.href).href;
    const css = [];
    const file = { 'Cairo': { 400: 'Cairo-400-all.ttf', 700: 'Cairo-700-all.ttf', 900: 'Cairo-900-all.ttf' },
      'Lemonada': { 400: 'Lemonada-400-all.ttf', 700: 'Lemonada-700-all.ttf' },
      'Aref Ruqaa': { 400: 'ArefRuqaa-400-all.ttf', 700: 'ArefRuqaa-700-all.ttf' },
      'Lalezar': { 400: 'Lalezar-400-all.ttf' }, 'Reem Kufi': { 400: 'ReemKufi-400-all.ttf', 700: 'ReemKufi-700-all.ttf' },
      'Katibeh': { 400: 'Katibeh-400-all.ttf' }, 'Changa': { 500: 'Changa-500-all.ttf', 700: 'Changa-700-all.ttf', 800: 'Changa-800-all.ttf' },
      'El Messiri': { 700: 'ElMessiri-700-all.ttf' }, 'Amiri': { 400: 'Amiri-400-all.ttf', 700: 'Amiri-700-all.ttf' },
      'Tajawal': { 500: 'Tajawal-500-all.ttf', 700: 'Tajawal-700-all.ttf', 900: 'Tajawal-900-all.ttf' },
      'Mada': { 500: 'Mada-500-all.ttf', 700: 'Mada-700-all.ttf', 900: 'Mada-900-all.ttf' },
      'Rakkas': { 400: 'Rakkas-400-all.ttf' }, 'Harmattan': { 400: 'Harmattan-400-all.ttf', 700: 'Harmattan-700-all.ttf' } };
    Object.keys(map).forEach(alias => {
      let fam = map[alias], w = (weights && weights[alias]) || 700;
      if (Array.isArray(fam)) { w = fam[1]; fam = fam[0]; }
      const f = file[fam] && (file[fam][w] || file[fam][Object.keys(file[fam])[0]]);
      if (!f) { console.error('i18n.alias: unknown Arabic font ' + fam + ' ' + w); return; }
      css.push("@font-face{font-family:'" + alias + "';src:url('" + base + f + "');unicode-range:" + AR_RANGE + "}");
      // an alias used in bold/italic canvas fonts still maps to the same face: also declare weight variants
      css.push("@font-face{font-family:'" + alias + "';font-weight:700;src:url('" + base + f + "');unicode-range:" + AR_RANGE + "}");
    });
    const st = document.createElement('style'); st.textContent = css.join('\n'); document.head.appendChild(st);
    Object.keys(map).forEach(alias => {
      I18N.pending.push(document.fonts.load("40px '" + alias + "'", 'كرتون بالكود').catch(() => console.error('i18n: Arabic face not loaded for ' + alias)));
      I18N.pending.push(document.fonts.load("bold 40px '" + alias + "'", 'كرتون بالكود').catch(() => {}));
    });
  };
  I18N.ready = () => Promise.all(I18N.pending).then(() => document.fonts.ready);

  I18N.width = (ctx, str) => { ctx.save(); if (AR_RE.test(str)) ctx.direction = 'rtl'; const w = ctx.measureText(str).width; ctx.restore(); return w; };

  // draw a whole string. o: {align:'left'|'center'|'right' (PHYSICAL), progress: 0..1 write-on (Arabic reveals from the RIGHT, others
  // from the left), fill, stroke, lineWidth, rot (rad, about the anchor), alpha}. Returns {x0, x1, w}.
  I18N.draw = function (ctx, str, x, y, o = {}) {
    const ar = AR_RE.test(str);
    ctx.save();
    ctx.direction = ar ? 'rtl' : 'ltr';
    ctx.textAlign = 'left';
    ctx.textBaseline = o.baseline || 'alphabetic';
    const w = ctx.measureText(str).width;
    const x0 = o.align === 'center' ? x - w / 2 : o.align === 'right' ? x - w : x;
    if (o.alpha != null) ctx.globalAlpha *= o.alpha;
    if (o.rot) { ctx.translate(x, y); ctx.rotate(o.rot); ctx.translate(-x, -y); }
    const p = o.progress == null ? 1 : o.progress;
    if (p < 1) {
      const h = (o.size || 100) * 1.6;
      ctx.beginPath();
      if (ar) ctx.rect(x0 + w * (1 - p), y - h * 0.8, w * p + 2, h); else ctx.rect(x0 - 2, y - h * 0.8, w * p + 2, h);
      ctx.clip();
    }
    // with direction 'rtl' and textAlign 'left' the string's visual box starts at x0 (left edge) in all browsers we render with
    if (o.stroke) { ctx.strokeStyle = o.stroke; ctx.lineWidth = o.lineWidth || 2; ctx.lineJoin = 'round'; ctx.strokeText(str, x0, y); }
    if (o.fill !== null) { if (o.fill) ctx.fillStyle = o.fill; ctx.fillText(str, x0, y); }
    ctx.restore();
    return { x0, x1: x0 + w, w };
  };

  // word boxes of a whole string (visual left->right x ranges) for per-word jitter / reveal of Arabic text
  I18N.words = function (ctx, str) {
    const ar = AR_RE.test(str);
    ctx.save(); ctx.direction = ar ? 'rtl' : 'ltr'; ctx.textAlign = 'left';
    const parts = str.split(' '), total = ctx.measureText(str).width, spaceW = ctx.measureText(' ').width;
    const out = [];
    if (ar) {                       // logical order = right to left; consecutive Latin/digit words form ONE left-to-right run (bidi), placed as a unit
      let xr = total, i = 0;
      const isLat = p => !AR_RE.test(p) && /[A-Za-z0-9]/.test(p);
      while (i < parts.length) {
        if (isLat(parts[i])) {
          let j = i; while (j < parts.length && isLat(parts[j])) j++;
          const run = parts.slice(i, j);
          ctx.direction = 'ltr';
          const wRun = ctx.measureText(run.join(' ')).width, sp = ctx.measureText(' ').width;
          let xl = xr - wRun;
          run.forEach(p => { const w = ctx.measureText(p).width; out.push({ text: p, x0: xl, x1: xl + w }); xl += w + sp; });
          ctx.direction = 'rtl';
          xr -= wRun + spaceW; i = j;
        } else {
          const p = parts[i], w = ctx.measureText(p).width;
          out.push({ text: p, x0: xr - w, x1: xr }); xr -= w + spaceW; i++;
        }
      }
    } else {
      let xl = 0;
      parts.forEach(p => { const w = ctx.measureText(p).width; out.push({ text: p, x0: xl, x1: xl + w }); xl += w + spaceW; });
    }
    ctx.restore();
    return out;
  };
})(window);
