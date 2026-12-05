// chalk_theme.js — the «chalkboard» palette of the chalk kit (style test 05.10): a deeper green slate, warm-white chalk,
// three coloured chalks (yellow, pink, light blue). Loaded by pencil/chalk.html right after lib.js: the theme is added to
// THEMES at run time, so the skill's pencil/lib.js stays untouched. It becomes the page default; ?pal=<theme> in the URL
// (render.py --extra "pal=chalk") still picks another theme from lib.js. Recolour the film here, by roles.
(function (G) {
  'use strict';
  G.THEMES.chalkboard = {
    name: 'chalkboard', dark: true, glow: 0.6, paper: '#23352D', line: '#F2F2EA', soft: '#AFB9B2', guide: '#7D9A8F',
    grid: null, accent1: '#9DD7F5', accent2: '#BFE59A', accent3: '#F6A6C6', warm: '#FFE27A', warm2: '#FFC074',
    warmTint: '#3B4A2E', vignette: 'rgba(0,0,0,0.46)',
    blue: '#9DD7F5', cyan: '#9EE6E0', red: '#F6A6C6', green: '#BFE59A', yellow: '#FFE27A', orange: '#FFC074',
    pink: '#F6A6C6', brown: '#D8B48A', violet: '#C9B6F2', warmPaper: '#2E3B2E',
  };
  // lib.js already filled PAL from ?pal (when it named one of its own themes) or from its default: replace it in place
  // (lib.js keeps a reference to the same object) unless the URL asked for another existing theme
  const want = new URLSearchParams(location.search).get('pal');
  if (!want || want === 'chalkboard' || !G.THEMES[want]) Object.assign(G.PAL, G.THEMES.chalkboard);
})(window);
