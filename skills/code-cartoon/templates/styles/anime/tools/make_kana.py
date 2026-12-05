"""Outlines of the katakana «アニメ» (anime) from Yu Gothic Bold -> anime/kana.js (SVG path data, y down, cap = 1000).

    python tools/make_kana.py [--font <a CJK font with katakana: .ttc / .otf / .ttf>]

The poster draws the word as paths (CEL.kana), so the page does not depend on a CJK web font: a .ttc in @font-face is
not reliable in Chromium, and a missing glyph would silently render as tofu boxes. The font: --font <file>, else Yu
Gothic Bold from the Windows fonts folder (%WINDIR%/Fonts/YuGothB.ttc); on macOS / Linux pass any CJK font, e.g.
Noto Sans CJK JP Bold (the glyph shapes differ a little: check the poster frame).
"""
import os
import sys
from pathlib import Path

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTCollection, TTFont

ROOT = Path(__file__).resolve().parent.parent
TEXT = 'アニメ'
WINDIR = os.environ.get('WINDIR') or os.environ.get('SystemRoot')
FONT = Path(sys.argv[sys.argv.index('--font') + 1]) if '--font' in sys.argv else (
    Path(WINDIR) / 'Fonts' / 'YuGothB.ttc' if WINDIR else None)
if FONT is None or not FONT.is_file():
    raise SystemExit(f'font not found: {FONT}; pass a CJK font with katakana: python tools/make_kana.py --font <file>')
font = TTCollection(str(FONT)).fonts[0] if FONT.suffix.lower() == '.ttc' else TTFont(str(FONT))
upm = font['head'].unitsPerEm
cmap = font.getBestCmap()
gs = font.getGlyphSet()
hmtx = font['hmtx']
# scale so that the em box is 1000 high, flip y (font y up -> canvas y down), baseline at y = 0
k = 1000 / upm
glyphs, x = [], 0.0
for ch in TEXT:
    g = cmap[ord(ch)]
    pen = SVGPathPen(gs)
    gs[g].draw(TransformPen(pen, (k, 0, 0, -k, x, 0)))
    adv = hmtx[g][0] * k
    glyphs.append({'ch': ch, 'd': pen.getCommands(), 'x': round(x, 1), 'adv': round(adv, 1)})
    x += adv
js = 'window.KANA = ' + repr({'text': TEXT, 'em': 1000, 'width': round(x, 1), 'glyphs': glyphs}).replace("'", '"') + ';\n'
(ROOT / 'anime').mkdir(exist_ok=True)
(ROOT / 'anime' / 'kana.js').write_text(js, encoding='utf-8')
print(f'{TEXT}: {len(glyphs)} glyphs, width {x:.0f} / em 1000, {len(js)} bytes -> anime/kana.js')
