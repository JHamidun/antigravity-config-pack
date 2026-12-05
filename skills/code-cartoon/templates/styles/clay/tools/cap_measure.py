"""Cap height of ONE letter by COLOUR distance (qa_frames.py cap uses grey levels: a red clay «П» on the teal felt has
nearly the same luminance as the wall — 118 vs 130 — and is invisible to it). Rows with 2+ pixels whose RGB distance
from the box median exceeds thr count as ink; soft shadows on the felt stay under the threshold.
    python tools/cap_measure.py <frame> x0,y0,x1,y1 [label] [--thr 70]"""
import sys

import numpy as np
from PIL import Image

thr = float(sys.argv[sys.argv.index('--thr') + 1]) if '--thr' in sys.argv else 70.0
pos = [a for a in sys.argv[1:] if not a.startswith('--') and a != str(thr)]
img, box = pos[0], [int(v) for v in pos[1].split(',')]
label = pos[2] if len(pos) > 2 else ''
a = np.asarray(Image.open(img).convert('RGB'), dtype=np.float32)[box[1]:box[3], box[0]:box[2]]
med = np.median(a.reshape(-1, 3), axis=0)
ink = np.linalg.norm(a - med, axis=2) > thr
rows = np.nonzero(ink.sum(1) >= 2)[0]
h = int(rows.max() - rows.min() + 1) if len(rows) else 0
print(f'{label:28s} ink height {h} px (rows {box[1] + (rows.min() if len(rows) else 0)}..{box[1] + (rows.max() if len(rows) else 0)}), median bg {med.astype(int).tolist()}')
