"""Cap height of glowing type: rows in the box with >= 2 pixels whose luma >= thr (absolute, 0-255). The halo of a neon
tube fills any box measured against its median (qa_frames.py cap saturates at the box height), the core does not.

    python render/cap_core.py <frame.png> x0,y0,x1,y1 [thr ...]
"""
import sys
import numpy as np
from PIL import Image
a = np.asarray(Image.open(sys.argv[1]).convert('L'), dtype=np.int16)
x0, y0, x1, y1 = (int(v) for v in sys.argv[2].split(','))
b = a[y0:y1, x0:x1]
for thr in [int(v) for v in sys.argv[3:]] or [200, 230]:
    rows = np.nonzero((b >= thr).sum(1) >= 2)[0]
    h = int(rows.max() - rows.min() + 1) if len(rows) else 0
    print(f'thr {thr}: core height {h} px' + (f' (y {y0 + rows.min()}..{y0 + rows.max()})' if len(rows) else ''))
