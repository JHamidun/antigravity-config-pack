"""Pixel-art checks on exact PNG stills (render/still.py), not on JPEG/H.264 frames.

    python tools/px_check.py grid <still.png> [<still.png> ...]       palette and grid: unique colours (must be <= 16 and all
                                                                      PICO-8), share of 6x6 blocks that are one colour (100 %
                                                                      = true 320x180 picture scaled x6, no smoothing anywhere)
    python tools/px_check.py cap <still.png> x0,y0,x1,y1 <#hex[,#hex]> cap height of ONE capital letter in the box, by
                                                                      colour: rows that contain a face colour
    python tools/px_check.py capol <still.png> x0,y0,x1,y1            cap height by the black 1-logical-px outline: rows with
                                                                      black minus 2 outline rows (12 px)
    python tools/px_check.py jpg <frame.jpg>                          how far a JPEG/H.264 frame drifts from the palette
"""
import sys

import numpy as np
from PIL import Image

PAL = ['#000000', '#1D2B53', '#7E2553', '#008751', '#AB5236', '#5F574F', '#C2C3C7', '#FFF1E8',
       '#FF004D', '#FFA300', '#FFEC27', '#00E436', '#29ADFF', '#83769C', '#FF77A8', '#FFCCAA']
RGB = np.array([[int(h[i:i + 2], 16) for i in (1, 3, 5)] for h in PAL])
S = 6


def load(p):
    return np.asarray(Image.open(p).convert('RGB'), dtype=np.int16)


cmd = sys.argv[1] if len(sys.argv) > 1 else ''
if cmd == 'grid':
    for p in sys.argv[2:]:
        a = load(p)
        cols = np.unique(a.reshape(-1, 3), axis=0)
        in_pal = sum(1 for c in cols if (np.abs(RGB - c).sum(1) == 0).any())
        h, w = a.shape[0] // S, a.shape[1] // S
        blocks = a[:h * S, :w * S].reshape(h, S, w, S, 3)
        uni = (blocks == blocks[:, :1, :, :1, :]).all(axis=(1, 3, 4))
        print(f'{p}: {len(cols)} colours ({in_pal} of them PICO-8), {uni.mean() * 100:.3f} % of {h}x{w} blocks are one colour')
elif cmd == 'cap':
    a = load(sys.argv[2]); x0, y0, x1, y1 = (int(v) for v in sys.argv[3].split(','))
    faces = [np.array([int(h[i:i + 2], 16) for i in (1, 3, 5)]) for h in sys.argv[4].split(',')]   # one or more face colours
    m = np.zeros(a[y0:y1, x0:x1].shape[:2], bool)
    for face in faces:
        m |= (np.abs(a[y0:y1, x0:x1] - face).sum(2) == 0)
    rows = np.nonzero(m.sum(1) >= 2)[0]
    print(f'face {sys.argv[4]}: cap height {rows.max() - rows.min() + 1 if len(rows) else 0} px (rows {y0 + rows.min()}..{y0 + rows.max()})' if len(rows) else 'no face pixels')
elif cmd == 'capol':
    a = load(sys.argv[2]); x0, y0, x1, y1 = (int(v) for v in sys.argv[3].split(','))
    m = (a[y0:y1, x0:x1].sum(2) == 0)
    rows = np.nonzero(m.sum(1) >= 2)[0]
    print(f'outline rows {rows.max() - rows.min() + 1} px -> cap height {rows.max() - rows.min() + 1 - 2 * S} px' if len(rows) else 'no outline')
elif cmd == 'jpg':
    a = load(sys.argv[2]).reshape(-1, 3)
    d = np.abs(a[:, None, :] - RGB[None, :, :]).sum(2).min(1)
    print(f'{sys.argv[2]}: distance to the nearest palette colour (sum of |dRGB|): median {np.median(d):.0f}, 95th pct {np.percentile(d, 95):.0f}, max {d.max()}')
else:
    raise SystemExit(__doc__)
