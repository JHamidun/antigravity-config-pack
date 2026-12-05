"""Per-frame motion of the rendered frames: mean abs diff (0..255) between consecutive JPEG frames + the share of pixels that
changed by > 8 levels. Used to prove «nothing fast moves in the last 3 s» and to find jumps (a spike = a pop / a cut).
    python tools/motion_check.py out/lowpoly_land_v1.frames [from_frame] [to_frame]   (render.py ... --keep)"""
import sys
from pathlib import Path

import numpy as np
from PIL import Image

d = Path(sys.argv[1])
a = int(sys.argv[2]) if len(sys.argv) > 2 else 0
b = int(sys.argv[3]) if len(sys.argv) > 3 else 239
prev = None
rows = []
for f in range(a, b + 1):
    im = np.asarray(Image.open(d / f'f{f:05d}.jpg').convert('L').resize((480, 270)), dtype=np.int16)
    if prev is not None:
        diff = np.abs(im - prev)
        rows.append((f, diff.mean(), (diff > 8).mean() * 100))
    prev = im
for f, m, p in rows:
    bar = '#' * min(60, int(m * 4))
    print(f'f{f:03d} t={f / 24:6.3f}  mean {m:5.2f}  changed {p:5.1f}%  {bar}')
