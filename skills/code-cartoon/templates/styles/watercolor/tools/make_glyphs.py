"""Glyph outlines for the watercolor titles: fonts/Manrope-ExtraBold.ttf -> engine/glyphs.js (window.GLYPHS).

    python tools/make_glyphs.py

Canvas cannot give glyph outlines, and file:// pages cannot fetch() a TTF, so the contours are extracted here once
(fontTools) and flattened to polylines in font units (y up). The page places glyphs with canvas measureText of the
string prefix (browser shaping = the font's own kerning) and scales by size / upm, flipping y.
Used for: wash masks inside letters (fill, nonzero) and the pencil underdrawing around them (Pen.line on each contour).
"""
import json
import math
from pathlib import Path

from fontTools.pens.basePen import BasePen
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parent.parent
FONT = ROOT / 'fonts' / 'Manrope-ExtraBold.ttf'
TEXTS = ['Мультик', 'кодом', 'Акварель', 'Мультик кодом']
STEP = 14.0          # flattening step in font units (upm 2000 -> ~1.3 px at 190 px size)


class FlatPen(BasePen):
    def __init__(self, glyphset):
        super().__init__(glyphset)
        self.contours, self.cur, self.last = [], None, None

    def _moveTo(self, p):
        self.cur = [list(p)]
        self.last = p

    def _lineTo(self, p):
        a = self.last
        n = max(1, int(math.hypot(p[0] - a[0], p[1] - a[1]) / (STEP * 3)))   # long straight edges: a few points (for wobble)
        for i in range(1, n + 1):
            self.cur.append([a[0] + (p[0] - a[0]) * i / n, a[1] + (p[1] - a[1]) * i / n])
        self.last = p

    def _qCurveToOne(self, p1, p2):
        a = self.last
        L = math.hypot(p1[0] - a[0], p1[1] - a[1]) + math.hypot(p2[0] - p1[0], p2[1] - p1[1])
        n = max(2, int(L / STEP))
        for i in range(1, n + 1):
            t = i / n
            x = (1 - t) ** 2 * a[0] + 2 * (1 - t) * t * p1[0] + t * t * p2[0]
            y = (1 - t) ** 2 * a[1] + 2 * (1 - t) * t * p1[1] + t * t * p2[1]
            self.cur.append([x, y])
        self.last = p2

    def _curveToOne(self, p1, p2, p3):
        a = self.last
        L = math.hypot(p1[0] - a[0], p1[1] - a[1]) + math.hypot(p2[0] - p1[0], p2[1] - p1[1]) + math.hypot(p3[0] - p2[0], p3[1] - p2[1])
        n = max(2, int(L / STEP))
        for i in range(1, n + 1):
            t = i / n
            mt = 1 - t
            x = mt ** 3 * a[0] + 3 * mt * mt * t * p1[0] + 3 * mt * t * t * p2[0] + t ** 3 * p3[0]
            y = mt ** 3 * a[1] + 3 * mt * mt * t * p1[1] + 3 * mt * t * t * p2[1] + t ** 3 * p3[1]
            self.cur.append([x, y])
        self.last = p3

    def _closePath(self):
        if self.cur and len(self.cur) > 2:
            if self.cur[0] == self.cur[-1]:
                self.cur.pop()
            self.contours.append([[round(x, 1), round(y, 1)] for x, y in self.cur])
        self.cur = None

    _endPath = _closePath


def main():
    f = TTFont(str(FONT))
    upm = f['head'].unitsPerEm
    cmap = f.getBestCmap()
    gs = f.getGlyphSet()
    hmtx = f['hmtx']
    os2 = f['OS/2']
    chars = sorted(set(''.join(TEXTS)) - {' '})
    out = {'font': FONT.name, 'upm': upm, 'capHeight': getattr(os2, 'sCapHeight', None), 'xHeight': getattr(os2, 'sxHeight', None), 'glyphs': {}}
    for ch in chars:
        name = cmap.get(ord(ch))
        if name is None:
            raise SystemExit(f'no glyph for {ch!r} in {FONT.name}')
        pen = FlatPen(gs)
        gs[name].draw(pen)
        out['glyphs'][ch] = {'adv': hmtx[name][0], 'contours': pen.contours}
    js = 'window.GLYPHS = ' + json.dumps(out, ensure_ascii=False, separators=(',', ':')) + ';\n'
    dst = ROOT / 'engine' / 'glyphs.js'
    dst.write_text(js, encoding='utf-8')
    npts = sum(len(c) for g in out['glyphs'].values() for c in g['contours'])
    print(f'{dst}: {len(chars)} glyphs, {npts} points, upm {upm}, capHeight {out["capHeight"]}, {len(js) // 1024} KB')


if __name__ == '__main__':
    main()
