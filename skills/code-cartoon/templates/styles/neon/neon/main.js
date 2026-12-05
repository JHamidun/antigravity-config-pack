// main.js — boot (a module script: it makes render/pagekit.py serve the page over http with the GPU flags).
// Builds the signs, the WebGL pipeline and the cue sheet, draws the first frame, then flags the page ready.
try {
  window.NEON_SCENE.init();
  window.renderAt(0);
  window.__ready = true;
} catch (e) {
  window.__fail((e && e.stack) || String(e));
}
