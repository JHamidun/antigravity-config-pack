"""Find the frame whose pixels depend on render order: renders a sequence and saves every image, then diffs repeats.
    python render/det_probe.py <page> <t1,t2,...> <out_dir>
"""
import base64
import sys
from pathlib import Path

import numpy as np
from PIL import Image
from playwright.sync_api import sync_playwright

page, seq, out = Path(sys.argv[1]).resolve(), [float(x) for x in sys.argv[2].split(',')], Path(sys.argv[3])
out.mkdir(parents=True, exist_ok=True)
JS = "t => { renderAt(t); return document.getElementById('cv').toDataURL('image/png'); }"
with sync_playwright() as pw:
    b = pw.chromium.launch()
    pg = b.new_page(viewport={'width': 1920, 'height': 1080})
    pg.goto(page.as_uri() + '?fmt=land')
    pg.wait_for_function('window.__ready === true', timeout=60000)
    seen = {}
    for i, t in enumerate(seq):
        f = out / f'{i:02d}_{t:.4f}.png'
        f.write_bytes(base64.b64decode(pg.evaluate(JS, t).split(',', 1)[1]))
        if t in seen:
            a = np.asarray(Image.open(seen[t]).convert('L'), dtype=np.int16)
            c = np.asarray(Image.open(f).convert('L'), dtype=np.int16)
            d = np.abs(a - c) > 0
            ys, xs = np.nonzero(d)
            print(f'repeat t={t}: {int(d.sum())} px differ' + (f', bbox {xs.min()},{ys.min()} - {xs.max()},{ys.max()}' if len(xs) else ''))
        else:
            seen[t] = f
    b.close()
