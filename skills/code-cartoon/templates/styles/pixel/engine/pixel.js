// pixel.js — 8-bit pixel-art engine for code-cartoon (style test «Пиксель-арт», 05.10.2026).
// A true low-res picture: an INDEXED framebuffer 320x180 (one byte = one of 16 palette colours), integer-scaled x6 with
// nearest neighbour to 1920x1080 at present time (imageSmoothingEnabled = false: no smoothing anywhere).
//   - palette: PICO-8 (16 colours); palette effects (flash, negative, fades) are lookup maps applied at present time,
//     exactly how consoles did them — the indexed picture itself never changes for a flash;
//   - gradients only by ordered dithering (Bayer 4x4), anchored to world pixels (they shake with the world);
//   - text: own bold bitmap font (cap height 8 px, 2 px stems) with Latin, Cyrillic (upper and lower case), digits,
//     punctuation and game symbols; scaled only by integers;
//   - shapes are rasterised at pixel centres (no anti-aliasing), outlines = empty pixels 4-adjacent to the shape
//     (gives clean 1 px «pixel-perfect» outlines without double corners).
// Everything is deterministic: no Math.random, no clocks. Works with window.K (core.js) for seeds.
(function (G) {
  'use strict';
  const W = 320, H = 180, S = 6;                 // logical canvas, integer scale -> 1920x1080 (6 is even: 4:2:0 chroma
                                                 // blocks of the H.264 never straddle a logical pixel)
  // PICO-8 palette (Lexaloffle): 0 black, 1 dark blue, 2 dark purple, 3 dark green, 4 brown, 5 dark grey, 6 light grey,
  // 7 white, 8 red, 9 orange, 10 yellow, 11 green, 12 blue, 13 lavender, 14 pink, 15 peach
  const PAL = ['#000000', '#1D2B53', '#7E2553', '#008751', '#AB5236', '#5F574F', '#C2C3C7', '#FFF1E8',
    '#FF004D', '#FFA300', '#FFEC27', '#00E436', '#29ADFF', '#83769C', '#FF77A8', '#FFCCAA'];
  const RGB = PAL.map(h => [parseInt(h.slice(1, 3), 16), parseInt(h.slice(3, 5), 16), parseInt(h.slice(5, 7), 16)]);
  const C = { black: 0, navy: 1, plum: 2, forest: 3, brown: 4, slate: 5, silver: 6, white: 7, red: 8, orange: 9, yellow: 10,
    green: 11, blue: 12, lav: 13, pink: 14, peach: 15 };
  const NONE = 255;                              // transparent pixel in sprites

  // Bayer 4x4 ordered-dither matrix (0..15): threshold of pixel (x, y)
  const BAYER = [0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5];
  const bayer = (x, y) => BAYER[((y & 3) << 2) | (x & 3)];
  // dither between a and b: share k (0..1) of the pixels take b, in Bayer order (16 levels)
  const dith = (x, y, a, b, k) => (bayer(x, y) < Math.round(k * 16) ? b : a);

  // ---------- framebuffer + camera offset (screen shake moves everything by whole pixels) ----------
  const fb = new Uint8Array(W * H);
  const mask = new Uint8Array(W * H);           // scratch mask for text / logo compositing
  const cam = { x: 0, y: 0 };                    // world -> screen offset in whole logical pixels
  const FB = { w: W, h: H, d: fb };

  function clear(c) { fb.fill(c); }
  function pset(x, y, c) {
    x = (x + cam.x) | 0; y = (y + cam.y) | 0;
    if (x < 0 || y < 0 || x >= W || y >= H) return;
    fb[y * W + x] = c;
  }
  function pget(x, y) {
    x = (x + cam.x) | 0; y = (y + cam.y) | 0;
    if (x < 0 || y < 0 || x >= W || y >= H) return -1;
    return fb[y * W + x];
  }
  function rect(x, y, w, h, c) { for (let j = y; j < y + h; j++) for (let i = x; i < x + w; i++) pset(i, j, c); }
  // rect dithered between a and b (k = share of b)
  function rectD(x, y, w, h, a, b, k) { for (let j = y; j < y + h; j++) for (let i = x; i < x + w; i++) pset(i, j, dith(i, j, a, b, k)); }
  function hline(x0, x1, y, c) { for (let i = Math.min(x0, x1); i <= Math.max(x0, x1); i++) pset(i, y, c); }
  function vline(x, y0, y1, c) { for (let j = Math.min(y0, y1); j <= Math.max(y0, y1); j++) pset(x, j, c); }
  function line(x0, y0, x1, y1, c, put = pset) {     // Bresenham: 1 px line, no doubled corners
    x0 |= 0; y0 |= 0; x1 |= 0; y1 |= 0;
    const dx = Math.abs(x1 - x0), dy = -Math.abs(y1 - y0), sx = x0 < x1 ? 1 : -1, sy = y0 < y1 ? 1 : -1;
    let e = dx + dy;
    for (;;) {
      put(x0, y0, c);
      if (x0 === x1 && y0 === y1) break;
      const e2 = 2 * e;
      if (e2 >= dy) { e += dy; x0 += sx; }
      if (e2 <= dx) { e += dx; y0 += sy; }
    }
  }
  // filled ellipse by pixel-centre test; put(x, y) receives every covered pixel
  function ellipseFill(cx, cy, rx, ry, c, put = pset) {
    for (let y = Math.floor(cy - ry - 1); y <= Math.ceil(cy + ry + 1); y++) {
      for (let x = Math.floor(cx - rx - 1); x <= Math.ceil(cx + rx + 1); x++) {
        const u = (x + 0.5 - cx) / rx, v = (y + 0.5 - cy) / ry;
        if (u * u + v * v <= 1) put(x, y, c);
      }
    }
  }
  // polygon fill at pixel centres, even-odd rule, scanline
  function polyFill(pts, c, put = pset) {
    let y0 = Infinity, y1 = -Infinity;
    for (const p of pts) { y0 = Math.min(y0, p[1]); y1 = Math.max(y1, p[1]); }
    for (let y = Math.floor(y0); y <= Math.ceil(y1); y++) {
      const yc = y + 0.5, xs = [];
      for (let i = 0, n = pts.length; i < n; i++) {
        const a = pts[i], b = pts[(i + 1) % n];
        if ((a[1] <= yc) !== (b[1] <= yc)) xs.push(a[0] + (yc - a[1]) / (b[1] - a[1]) * (b[0] - a[0]));
      }
      xs.sort((p, q) => p - q);
      for (let k = 0; k + 1 < xs.length; k += 2) {
        for (let x = Math.ceil(xs[k] - 0.5); x <= Math.floor(xs[k + 1] - 0.5); x++) put(x, y, c);
      }
    }
  }

  // ---------- sprites: {w, h, d (NONE = transparent), ax, ay = anchor} ----------
  function sprite(w, h, ax = 0, ay = 0) { const d = new Uint8Array(w * h); d.fill(NONE); return { w, h, d, ax, ay }; }
  const sput = spr => (x, y, c) => { if (x >= 0 && y >= 0 && x < spr.w && y < spr.h) spr.d[y * spr.w + x] = c; };
  const sget = (spr, x, y) => (x >= 0 && y >= 0 && x < spr.w && y < spr.h ? spr.d[y * spr.w + x] : NONE);
  // 1 px outline: empty pixels 4-adjacent to any filled pixel (clean diagonals, no doubled corners)
  function outline(spr, c) {
    const add = [];
    for (let y = 0; y < spr.h; y++) for (let x = 0; x < spr.w; x++) {
      if (spr.d[y * spr.w + x] !== NONE) continue;
      if (sget(spr, x - 1, y) !== NONE || sget(spr, x + 1, y) !== NONE || sget(spr, x, y - 1) !== NONE || sget(spr, x, y + 1) !== NONE) add.push(y * spr.w + x);
    }
    for (const i of add) spr.d[i] = c;
    return spr;
  }
  // draw a sprite with its anchor at world (x, y). o.map: palette remap; o.flat: every pixel -> one colour;
  // o.dissolve: {k, c} — share k of pixels (Bayer order, world-anchored) show the sprite, the rest colour c;
  // o.flip: mirror horizontally
  function blit(spr, x, y, o = {}) {
    const x0 = Math.round(x - (o.flip ? spr.w - 1 - spr.ax : spr.ax)), y0 = Math.round(y - spr.ay);
    for (let j = 0; j < spr.h; j++) for (let i = 0; i < spr.w; i++) {
      let c = spr.d[j * spr.w + (o.flip ? spr.w - 1 - i : i)];
      if (c === NONE) continue;
      const X = x0 + i, Y = y0 + j;
      if (o.flat != null) c = o.flat;
      else if (o.dissolve) { if (bayer(X, Y) >= Math.round(o.dissolve.k * 16)) c = o.dissolve.c; }
      if (o.map) c = o.map[c];
      pset(X, Y, c);
    }
  }

  // ---------- palette maps (applied at present time) ----------
  const ID = [...Array(16).keys()];
  const MAP_WHITE = ID.map(c => (c === 0 || c === 1 ? 6 : 7));              // the flash: everything white, darks grey
  // negative: dark <-> light inside the palette (luma order), hue roughly kept
  const MAP_NEG = [7, 15, 11, 14, 12, 6, 5, 0, 12, 1, 2, 8, 9, 10, 3, 1];
  // PICO-8 style fade-to-dark table: each colour -> the next darker one (applied n times)
  const DARKER = [0, 0, 1, 1, 2, 1, 5, 6, 2, 4, 9, 3, 13, 1, 13, 14];
  function fadeMap(n) { return ID.map(c => { for (let k = 0; k < n; k++) c = DARKER[c]; return c; }); }

  // ---------- present: indexed fb -> RGBA 320x180 -> x6 nearest neighbour to the output canvas ----------
  let off = null, offCtx = null, img = null;
  function present(ctx, map = ID) {
    if (!off) {
      off = document.createElement('canvas'); off.width = W; off.height = H;
      offCtx = off.getContext('2d'); img = offCtx.createImageData(W, H);
    }
    const px = img.data;
    for (let i = 0, n = W * H; i < n; i++) {
      const rgb = RGB[map[fb[i]]];
      px[i * 4] = rgb[0]; px[i * 4 + 1] = rgb[1]; px[i * 4 + 2] = rgb[2]; px[i * 4 + 3] = 255;
    }
    offCtx.putImageData(img, 0, 0);
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.imageSmoothingEnabled = false;
    ctx.drawImage(off, 0, 0, W * S, H * S);
  }

  // ---------- bitmap font «PX8»: bold, cap height 8, x-height 6, descender 2, cell 7 px + 1 px spacing ----------
  // Rows are listed from the cap line (row 0) down; '^n' as the first row = the glyph starts n rows ABOVE the cap line
  // (accents of Ё, Й, ё, й). Lowercase glyphs start at row 0 too (ascenders), so x-height letters begin with 2 empty rows.
  const GL = {
    // ---- Latin upper case ----
    'A': ['..###..', '.##.##.', '##...##', '##...##', '#######', '##...##', '##...##', '##...##'],
    'B': ['######.', '##...##', '##...##', '######.', '##...##', '##...##', '##...##', '######.'],
    'C': ['.#####.', '##...##', '##.....', '##.....', '##.....', '##.....', '##...##', '.#####.'],
    'D': ['#####..', '##..##.', '##...##', '##...##', '##...##', '##...##', '##..##.', '#####..'],
    'E': ['#######', '##.....', '##.....', '######.', '##.....', '##.....', '##.....', '#######'],
    'F': ['#######', '##.....', '##.....', '######.', '##.....', '##.....', '##.....', '##.....'],
    'G': ['.#####.', '##...##', '##.....', '##.....', '##.####', '##...##', '##...##', '.#####.'],
    'H': ['##...##', '##...##', '##...##', '#######', '##...##', '##...##', '##...##', '##...##'],
    'I': ['######', '..##..', '..##..', '..##..', '..##..', '..##..', '..##..', '######'],
    'J': ['.....##', '.....##', '.....##', '.....##', '.....##', '##...##', '##...##', '.#####.'],
    'K': ['##...##', '##..##.', '##.##..', '####...', '####...', '##.##..', '##..##.', '##...##'],
    'L': ['##.....', '##.....', '##.....', '##.....', '##.....', '##.....', '##.....', '#######'],
    'M': ['##...##', '###.###', '#######', '##.#.##', '##...##', '##...##', '##...##', '##...##'],
    'N': ['##...##', '###..##', '####.##', '##.####', '##..###', '##...##', '##...##', '##...##'],
    'O': ['.#####.', '##...##', '##...##', '##...##', '##...##', '##...##', '##...##', '.#####.'],
    'P': ['######.', '##...##', '##...##', '##...##', '######.', '##.....', '##.....', '##.....'],
    'Q': ['.#####.', '##...##', '##...##', '##...##', '##...##', '##.#.##', '##..##.', '.###.##'],
    'R': ['######.', '##...##', '##...##', '##...##', '######.', '##.##..', '##..##.', '##...##'],
    'S': ['.#####.', '##...##', '##.....', '.#####.', '.....##', '.....##', '##...##', '.#####.'],
    'T': ['######', '..##..', '..##..', '..##..', '..##..', '..##..', '..##..', '..##..'],
    'U': ['##...##', '##...##', '##...##', '##...##', '##...##', '##...##', '##...##', '.#####.'],
    'V': ['##...##', '##...##', '##...##', '##...##', '.##.##.', '.##.##.', '..###..', '...#...'],
    'W': ['##...##', '##...##', '##...##', '##.#.##', '##.#.##', '#######', '###.###', '##...##'],
    'X': ['##...##', '##...##', '.##.##.', '..###..', '..###..', '.##.##.', '##...##', '##...##'],
    'Y': ['##..##', '##..##', '##..##', '.####.', '..##..', '..##..', '..##..', '..##..'],
    'Z': ['#######', '.....##', '....##.', '...##..', '..##...', '.##....', '##.....', '#######'],
    // ---- digits ----
    '0': ['.####.', '##..##', '##..##', '##.###', '###.##', '##..##', '##..##', '.####.'],
    '1': ['..##..', '.###..', '####..', '..##..', '..##..', '..##..', '..##..', '######'],
    '2': ['.#####.', '##...##', '.....##', '....##.', '..###..', '.##....', '##.....', '#######'],
    '3': ['.#####.', '##...##', '.....##', '..####.', '.....##', '.....##', '##...##', '.#####.'],
    '4': ['...###.', '..####.', '.##.##.', '##..##.', '#######', '....##.', '....##.', '....##.'],
    '5': ['#######', '##.....', '##.....', '######.', '.....##', '.....##', '##...##', '.#####.'],
    '6': ['.#####.', '##...##', '##.....', '######.', '##...##', '##...##', '##...##', '.#####.'],
    '7': ['#######', '##...##', '....##.', '...##..', '..##...', '..##...', '..##...', '..##...'],
    '8': ['.#####.', '##...##', '##...##', '.#####.', '##...##', '##...##', '##...##', '.#####.'],
    '9': ['.#####.', '##...##', '##...##', '##...##', '.######', '.....##', '##...##', '.#####.'],
    // ---- Cyrillic upper case (shapes shared with Latin are aliased below) ----
    'Б': ['#######', '##.....', '##.....', '######.', '##...##', '##...##', '##...##', '######.'],
    'Г': ['#######', '##.....', '##.....', '##.....', '##.....', '##.....', '##.....', '##.....'],
    'Д': ['..####.', '.##.##.', '.##.##.', '.##.##.', '.##.##.', '.##.##.', '#######', '##...##'],
    'Ё': ['^2', '.##.##.', '.......', '#######', '##.....', '##.....', '######.', '##.....', '##.....', '##.....', '#######'],
    'Ж': ['#..#..#', '##.#.##', '.#.#.#.', '..###..', '..###..', '.#.#.#.', '##.#.##', '#..#..#'],
    'З': ['.#####.', '##...##', '.....##', '..####.', '.....##', '.....##', '##...##', '.#####.'],
    'И': ['##...##', '##...##', '##..###', '##.####', '####.##', '###..##', '##...##', '##...##'],
    'Й': ['^2', '.#...#.', '..###..', '##...##', '##...##', '##..###', '##.####', '####.##', '###..##', '##...##', '##...##'],
    'Л': ['...####', '..##.##', '..##.##', '..##.##', '..##.##', '..##.##', '.##..##', '##...##'],
    'П': ['#######', '##...##', '##...##', '##...##', '##...##', '##...##', '##...##', '##...##'],
    'У': ['##...##', '##...##', '.##..##', '..##.##', '...####', '....##.', '...##..', '####...'],
    'Ф': ['...#...', '.#####.', '##.#.##', '##.#.##', '##.#.##', '.#####.', '...#...', '...#...'],
    'Ц': ['##..##.', '##..##.', '##..##.', '##..##.', '##..##.', '##..##.', '##..##.', '#######', '.....##'],
    'Ч': ['##...##', '##...##', '##...##', '##...##', '.######', '.....##', '.....##', '.....##'],
    'Ш': ['##.#.##', '##.#.##', '##.#.##', '##.#.##', '##.#.##', '##.#.##', '##.#.##', '#######'],
    'Щ': ['##.#.##', '##.#.##', '##.#.##', '##.#.##', '##.#.##', '##.#.##', '##.#.##', '#######', '.....##'],
    'Ъ': ['###....', '.##....', '.##....', '.#####.', '.##..##', '.##..##', '.##..##', '.#####.'],
    'Ы': ['#....##', '#....##', '#....##', '####.##', '#..#.##', '#..#.##', '#..#.##', '####.##'],
    'Ь': ['##.....', '##.....', '##.....', '######.', '##...##', '##...##', '##...##', '######.'],
    'Э': ['.#####.', '##...##', '.....##', '..#####', '.....##', '.....##', '##...##', '.#####.'],
    'Ю': ['#..###.', '#.#...#', '#.#...#', '###...#', '#.#...#', '#.#...#', '#.#...#', '#..###.'],
    'Я': ['.######', '##...##', '##...##', '##...##', '.######', '...####', '..##.##', '##...##'],
    // ---- Latin lower case ----
    'a': ['.......', '.......', '.#####.', '.....##', '.######', '##...##', '##...##', '.######'],
    'b': ['##.....', '##.....', '######.', '##...##', '##...##', '##...##', '##...##', '######.'],
    'c': ['.......', '.......', '.#####.', '##...##', '##.....', '##.....', '##...##', '.#####.'],
    'd': ['.....##', '.....##', '.######', '##...##', '##...##', '##...##', '##...##', '.######'],
    'e': ['.......', '.......', '.#####.', '##...##', '#######', '##.....', '##...##', '.#####.'],
    'f': ['...###', '..##..', '..##..', '######', '..##..', '..##..', '..##..', '..##..'],
    'g': ['.......', '.......', '.######', '##...##', '##...##', '##...##', '##...##', '.######', '.....##', '.#####.'],
    'h': ['##.....', '##.....', '######.', '##...##', '##...##', '##...##', '##...##', '##...##'],
    'i': ['.##.', '....', '###.', '.##.', '.##.', '.##.', '.##.', '####'],
    'j': ['....##', '......', '...###', '....##', '....##', '....##', '....##', '....##', '##..##', '.####.'],
    'k': ['##.....', '##.....', '##..##.', '##.##..', '####...', '####...', '##.##..', '##..##.'],
    'l': ['###.', '.##.', '.##.', '.##.', '.##.', '.##.', '.##.', '####'],
    'm': ['.......', '.......', '###.##.', '##.#.##', '##.#.##', '##.#.##', '##.#.##', '##.#.##'],
    'n': ['.......', '.......', '######.', '##...##', '##...##', '##...##', '##...##', '##...##'],
    'o': ['.......', '.......', '.#####.', '##...##', '##...##', '##...##', '##...##', '.#####.'],
    'p': ['.......', '.......', '######.', '##...##', '##...##', '##...##', '##...##', '######.', '##.....', '##.....'],
    'q': ['.......', '.......', '.######', '##...##', '##...##', '##...##', '##...##', '.######', '.....##', '.....##'],
    'r': ['......', '......', '##.###', '###..#', '##....', '##....', '##....', '##....'],
    's': ['.......', '.......', '.######', '##.....', '.#####.', '.....##', '.....##', '######.'],
    't': ['.##...', '.##...', '######', '.##...', '.##...', '.##...', '.##...', '..####'],
    'u': ['.......', '.......', '##...##', '##...##', '##...##', '##...##', '##...##', '.######'],
    'v': ['.......', '.......', '##...##', '##...##', '##...##', '.##.##.', '..###..', '...#...'],
    'w': ['.......', '.......', '##...##', '##.#.##', '##.#.##', '##.#.##', '##.#.##', '.##.##.'],
    'x': ['.......', '.......', '##...##', '.##.##.', '..###..', '..###..', '.##.##.', '##...##'],
    'y': ['.......', '.......', '##...##', '##...##', '##...##', '##...##', '##...##', '.######', '.....##', '.#####.'],
    'z': ['.......', '.......', '#######', '....##.', '...##..', '..##...', '.##....', '#######'],
    // ---- Cyrillic lower case (x-height letters are small caps; shared shapes aliased below) ----
    'б': ['..#####', '.##....', '##.....', '######.', '##...##', '##...##', '##...##', '.#####.'],
    'в': ['.......', '.......', '######.', '##...##', '######.', '##...##', '##...##', '######.'],
    'г': ['......', '......', '######', '##....', '##....', '##....', '##....', '##....'],
    'д': ['.......', '.......', '..####.', '.##.##.', '.##.##.', '.##.##.', '.##.##.', '#######', '##...##'],
    'ё': ['.##.##.', '.......', '.#####.', '##...##', '#######', '##.....', '##...##', '.#####.'],
    'ж': ['.......', '.......', '##.#.##', '.#.#.#.', '..###..', '..###..', '.#.#.#.', '##.#.##'],
    'з': ['.......', '.......', '.#####.', '##...##', '...###.', '.....##', '##...##', '.#####.'],
    'и': ['.......', '.......', '##...##', '##..###', '##.####', '####.##', '###..##', '##...##'],
    'й': ['.#...#.', '..###..', '##...##', '##..###', '##.####', '####.##', '###..##', '##...##'],
    'к': ['......', '......', '##..##', '##.##.', '####..', '####..', '##.##.', '##..##'],
    'л': ['.......', '.......', '..#####', '.##..##', '.##..##', '.##..##', '.##..##', '##...##'],
    'м': ['.......', '.......', '##...##', '###.###', '##.#.##', '##...##', '##...##', '##...##'],
    'н': ['.......', '.......', '##...##', '##...##', '#######', '##...##', '##...##', '##...##'],
    'п': ['.......', '.......', '#######', '##...##', '##...##', '##...##', '##...##', '##...##'],
    'т': ['......', '......', '######', '..##..', '..##..', '..##..', '..##..', '..##..'],
    'ф': ['...#...', '...#...', '.#####.', '##.#.##', '##.#.##', '##.#.##', '##.#.##', '.#####.', '...#...', '...#...'],
    'ц': ['.......', '.......', '##..##.', '##..##.', '##..##.', '##..##.', '##..##.', '#######', '.....##'],
    'ч': ['.......', '.......', '##...##', '##...##', '##...##', '.######', '.....##', '.....##'],
    'ш': ['.......', '.......', '##.#.##', '##.#.##', '##.#.##', '##.#.##', '##.#.##', '#######'],
    'щ': ['.......', '.......', '##.#.##', '##.#.##', '##.#.##', '##.#.##', '##.#.##', '#######', '.....##'],
    'ъ': ['.......', '.......', '###....', '.##....', '.#####.', '.##..##', '.##..##', '.#####.'],
    'ы': ['.......', '.......', '#....##', '#....##', '####.##', '#..#.##', '#..#.##', '####.##'],
    'ь': ['......', '......', '##....', '##....', '#####.', '##..##', '##..##', '#####.'],
    'э': ['.......', '.......', '.#####.', '##...##', '..#####', '.....##', '##...##', '.#####.'],
    'ю': ['.......', '.......', '#..###.', '#.#...#', '###...#', '#.#...#', '#.#...#', '#..###.'],
    'я': ['.......', '.......', '.######', '##...##', '##...##', '.######', '..##.##', '##...##'],
    // ---- punctuation and game symbols ----
    ' ': ['....'],
    '.': ['..', '..', '..', '..', '..', '..', '##', '##'],
    ',': ['..', '..', '..', '..', '..', '..', '##', '##', '.#', '#.'],
    ':': ['..', '..', '##', '##', '..', '..', '##', '##'],
    ';': ['..', '..', '##', '##', '..', '..', '##', '##', '.#', '#.'],
    '!': ['##', '##', '##', '##', '##', '..', '##', '##'],
    '?': ['.#####.', '##...##', '.....##', '...###.', '..##...', '.......', '..##...', '..##...'],
    '-': ['.....', '.....', '.....', '#####', '#####', '.....', '.....', '.....'],
    '_': ['.......', '.......', '.......', '.......', '.......', '.......', '.......', '#######'],
    '(': ['..##', '.##.', '##..', '##..', '##..', '##..', '.##.', '..##'],
    ')': ['##..', '.##.', '..##', '..##', '..##', '..##', '.##.', '##..'],
    '[': ['####', '##..', '##..', '##..', '##..', '##..', '##..', '####'],
    ']': ['####', '..##', '..##', '..##', '..##', '..##', '..##', '####'],
    '<': ['.....', '...##', '..##.', '.##..', '##...', '.##..', '..##.', '...##'],
    '>': ['.....', '##...', '.##..', '..##.', '...##', '..##.', '.##..', '##...'],
    '/': ['.....##', '.....##', '....##.', '...##..', '..##...', '.##....', '##.....', '##.....'],
    '=': ['......', '......', '######', '......', '......', '######', '......', '......'],
    '+': ['......', '..##..', '..##..', '######', '######', '..##..', '..##..', '......'],
    "'": ['##', '##', '.#'],
    '"': ['##.##', '##.##', '.#..#'],
    '·': ['..', '..', '..', '##', '##', '..', '..', '..'],
    '©': ['.#####.', '#.....#', '#.###.#', '#.#...#', '#.#...#', '#.###.#', '#.....#', '.#####.'],
    '▼': ['.......', '.......', '#######', '.#####.', '..###..', '...#...', '.......', '.......'],
    '►': ['#.....', '###...', '#####.', '######', '#####.', '###...', '#.....', '......'],
    '♥': ['.......', '.##.##.', '#######', '#######', '.#####.', '..###..', '...#...', '.......'],
    '★': ['...#...', '..###..', '#######', '.#####.', '..###..', '.##.##.', '##...##', '.......'],
    '✦': ['...#...', '...#...', '..###..', '#######', '..###..', '...#...', '...#...', '.......'],
    '█': ['#######', '#######', '#######', '#######', '#######', '#######', '#######', '#######'],
  };
  // Cyrillic letters that look exactly like Latin ones
  const ALIAS = { 'А': 'A', 'В': 'B', 'Е': 'E', 'К': 'K', 'М': 'M', 'Н': 'H', 'О': 'O', 'Р': 'P', 'С': 'C', 'Т': 'T', 'Х': 'X',
    'а': 'a', 'е': 'e', 'о': 'o', 'р': 'p', 'с': 'c', 'у': 'y', 'х': 'x', '—': '-', '–': '-', '«': '"', '»': '"' };

  // parse: glyph -> {w, y0, rows: array of bit arrays, l, r (ink columns)}
  const FONT = {};
  function glyph(ch) {
    if (FONT[ch]) return FONT[ch];
    let src = GL[ch] || GL[ALIAS[ch]];
    if (!src) src = GL['?'];
    let y0 = 0, rows = src;
    if (rows[0][0] === '^') { y0 = -parseInt(rows[0].slice(1), 10); rows = rows.slice(1); }
    const w = Math.max(...rows.map(r => r.length));
    let l = w, r = -1;
    const bits = rows.map(row => { const b = []; for (let i = 0; i < w; i++) { const on = row[i] === '#'; b.push(on); if (on) { l = Math.min(l, i); r = Math.max(r, i); } } return b; });
    if (r < 0) { l = 0; r = w - 1; }                         // space: keeps its width
    return (FONT[ch] = { w, y0, rows: bits, l, r, ink: r - l + 1 });
  }
  const CHARS = () => Object.keys(GL).concat(Object.keys(ALIAS));
  // advance of a glyph: proportional (ink width + spacing) or monospace (cell 8)
  const adv = (g, mono, sp) => (mono ? 8 : (g.ink + sp));
  function measure(str, o = {}) {
    const s = o.scale || 1, sp = o.spacing == null ? 1 : o.spacing;
    let w = 0;
    for (const ch of str) w += adv(glyph(ch), o.mono, sp) * s;
    return w - sp * s;                                    // no spacing after the last glyph
  }
  // every lit font pixel of a string as a block: [x, y, size, letterIndex, row] (world px, top-left of the block)
  function blocks(str, x, y, o = {}) {
    const s = o.scale || 1, sp = o.spacing == null ? 1 : o.spacing, out = [];
    let cx = x;
    if (o.align === 'center') cx = Math.round(x - measure(str, o) / 2);
    else if (o.align === 'right') cx = Math.round(x - measure(str, o));
    let li = 0;
    for (const ch of str) {
      const g = glyph(ch);
      const left = o.mono ? Math.floor((7 - g.ink) / 2) - g.l : -g.l;   // mono: centre the ink in the 7 px cell
      g.rows.forEach((row, ry) => row.forEach((on, rx) => { if (on) out.push([cx + (rx + left) * s, y + (ry + g.y0) * s, s, li, ry + g.y0]); }));
      cx += adv(g, o.mono, sp) * s;
      if (ch !== ' ') li++;
    }
    return out;
  }

  // ---------- mask compositing: logo text with dithered gradient fill, outline, drop shadow ----------
  function maskClear() { mask.fill(0); }
  function maskBlock(x, y, s) {
    x = (x + cam.x) | 0; y = (y + cam.y) | 0;
    for (let j = y; j < y + s; j++) for (let i = x; i < x + s; i++) if (i >= 0 && j >= 0 && i < W && j < H) mask[j * W + i] = 1;
  }
  const mk = (x, y) => (x >= 0 && y >= 0 && x < W && y < H ? mask[y * W + x] : 0);
  // paint the mask: o.fill (colour) or o.ramp [colours top..bottom] over world rows o.y0..o.y1 (Bayer-dithered
  // transitions, o.hard = solid bands with a dithered seam of o.seam px); o.outline colour (empty pixels 4-adjacent to
  // the mask); o.shadow {dx, dy, c} = the outlined shape shifted by (dx, dy), drawn first
  function maskPaint(o) {
    const sh = o.shadow, ol = o.outline;
    const isOl = (x, y) => !mk(x, y) && (mk(x - 1, y) || mk(x + 1, y) || mk(x, y - 1) || mk(x, y + 1));
    const shape = (x, y) => mk(x, y) || (ol != null && isOl(x, y));
    if (sh) {
      for (let y = H - 1; y >= 0; y--) for (let x = W - 1; x >= 0; x--) {
        const sx = x - sh.dx, sy = y - sh.dy;
        if (shape(sx, sy) && !shape(x, y)) fb[y * W + x] = sh.c;
      }
    }
    if (ol != null) for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) if (isOl(x, y)) fb[y * W + x] = ol;
    const ramp = o.ramp || [o.fill], n = ramp.length;
    const y0 = (o.y0 == null ? 0 : o.y0 + cam.y), y1 = (o.y1 == null ? H : o.y1 + cam.y);
    for (let y = 0; y < H; y++) {
      // screen row -> ramp position; world-anchored Bayer (x - cam.x, y - cam.y)
      const v = n === 1 ? 0 : Math.max(0, Math.min(n - 1 - 1e-9, (y - y0) / Math.max(1, (y1 - y0)) * (n - 1)));
      const i = Math.floor(v);
      let f = v - i;
      if (o.hard) { const band = (y1 - y0) / Math.max(1, n - 1), seam = (o.seam || 2) / band; f = Math.max(0, Math.min(1, (f - (1 - seam)) / seam)); }
      for (let x = 0; x < W; x++) {
        if (!mask[y * W + x]) continue;
        let c = n === 1 ? ramp[0] : (bayer(x - cam.x, y - cam.y) < Math.round(f * 16) ? ramp[Math.min(n - 1, i + 1)] : ramp[i]);
        fb[y * W + x] = c;
      }
    }
  }
  // one-call text: plain colour (o.color) with optional shadow/outline, or a logo (o.ramp ...); typed: str already sliced
  function text(str, x, y, o = {}) {
    maskClear();
    for (const b of blocks(str, x, y, o)) maskBlock(b[0], b[1], b[2]);
    maskPaint(Object.assign({ fill: o.color == null ? 7 : o.color }, o, { y0: o.y0 == null ? y : o.y0, y1: o.y1 == null ? y + 8 * (o.scale || 1) : o.y1 }));
  }

  // ---------- SVG path (M/Q/L/Z) -> polygon points, for rasterising vector shapes at pixel centres ----------
  function svgPoly(d, steps = 6) {
    const tok = d.match(/[MQLZ]|-?\d*\.?\d+/g), pts = [];
    let i = 0, cx = 0, cy = 0, cmd = '';
    while (i < tok.length) {
      if (/[MQLZ]/.test(tok[i])) cmd = tok[i++];
      if (cmd === 'M' || cmd === 'L') { cx = +tok[i++]; cy = +tok[i++]; pts.push([cx, cy]); }
      else if (cmd === 'Q') {
        const qx = +tok[i++], qy = +tok[i++], ex = +tok[i++], ey = +tok[i++];
        for (let k = 1; k <= steps; k++) { const u = k / steps, a = (1 - u) * (1 - u), b = 2 * u * (1 - u), c = u * u; pts.push([a * cx + b * qx + c * ex, a * cy + b * qy + c * ey]); }
        cx = ex; cy = ey;
      } else if (cmd === 'Z') { /* closed */ }
    }
    return pts;
  }

  G.PX = { W, H, S, PAL, RGB, C, NONE, BAYER, bayer, dith, fb, FB, mask, cam, clear, pset, pget, rect, rectD, hline, vline, line,
    ellipseFill, polyFill, sprite, sput, sget, outline, blit, ID, MAP_WHITE, MAP_NEG, DARKER, fadeMap, present, GL, ALIAS, glyph,
    CHARS, measure, blocks, maskClear, maskBlock, maskPaint, text, svgPoly };
})(window);
