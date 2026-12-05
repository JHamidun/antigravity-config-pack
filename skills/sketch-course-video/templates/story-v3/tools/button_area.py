"""Link area for a story over the drawn CTA button — measured, not guessed.

    python tools/button_area.py <final.mp4> [<final2.mp4> ...] [--span 4.4] [--step 0.1] [--margin 0.4] [--json out.json]

Why: the story's link area (Telegram `MediaAreaUrl`, `x/y/w/h` in % of the frame, x/y = the CENTRE of the rectangle) is laid over the button that is
DRAWN in the video. The end-card button PULSES (bobs ~50 px), so a rectangle copied from one still covers only part of it: on 30.09–01.10 the constant
(centre 83.2 %, h 6.5 %) missed the bottom ~40 px of the button's resting position. This tool finds the coral button box in every sampled frame of the
last `--span` seconds and returns the UNION box + `--margin` % on each side.

Output per clip: {"cx":..,"cy":..,"w":..,"h":..} in % — feed it to the posting script (`MediaAreaCoordinates(x=cx, y=cy, w=w, h=h, rotation=0)`).
Assumes the series button colour #F4693F-ish coral on the end card and a 1080x1920 frame; change CORAL / the 120..960 column window for another design.
Run it on the FINAL file of each clip (the layout can differ between forks), not on a shared constant.
"""
import io
import json
import subprocess
import sys

import numpy as np
from PIL import Image

CORAL = np.array([244, 105, 63])
W, H = 1080, 1920


def dur(p):
    return float(subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', p], capture_output=True, text=True).stdout.strip())


def frame(p, t):
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-ss', f'{t:.3f}', '-i', p, '-frames:v', '1', '-f', 'image2pipe', '-vcodec', 'png', '-'],
                         capture_output=True, check=True, stdin=subprocess.DEVNULL).stdout
    return np.array(Image.open(io.BytesIO(raw)).convert('RGB')).astype(int)


def box(im):
    mask = np.abs(im - CORAL).sum(2) < 70
    rows = np.where(mask[:, 120:960].mean(1) > 0.5)[0]
    rows = rows[rows > H * 0.6]
    if not len(rows):
        return None
    runs = np.split(rows, np.where(np.diff(rows) > 3)[0] + 1)
    run = max(runs, key=len)
    y0, y1 = int(run[0]), int(run[-1])
    cols = np.where(mask[y0:y1 + 1].mean(0) > 0.5)[0]
    return int(cols[0]), int(cols[-1]), y0, y1


def area(p, span=4.4, step=0.1, margin=0.4):
    d = dur(p)
    boxes, t = [], d - span
    while t < d - 0.05:
        b = box(frame(p, t))
        if b:
            boxes.append(b)
        t += step
    if not boxes:
        raise SystemExit(f'{p}: no coral button found in the last {span}s (is the colour / layout the series one?)')
    x0, x1 = min(b[0] for b in boxes), max(b[1] for b in boxes)
    y0, y1 = min(b[2] for b in boxes), max(b[3] for b in boxes)
    return {'cx': round((x0 + x1) / 2 / W * 100, 1), 'cy': round((y0 + y1) / 2 / H * 100, 1),
            'w': round((x1 - x0) / W * 100 + 2 * margin, 1), 'h': round((y1 - y0) / H * 100 + 2 * margin, 1),
            '_px': {'x': [x0, x1], 'y': [y0, y1], 'frames': len(boxes)}}


if __name__ == '__main__':
    a = sys.argv[1:]
    opt = lambda k, d: float(a[a.index(k) + 1]) if k in a else d  # noqa: E731
    out = a[a.index('--json') + 1] if '--json' in a else None
    skip = {a[i + 1] for i, v in enumerate(a) if v in ('--span', '--step', '--margin', '--json') and i + 1 < len(a)}
    files = [v for v in a if not v.startswith('--') and v not in skip]
    res = {f: area(f, opt('--span', 4.4), opt('--step', 0.1), opt('--margin', 0.4)) for f in files}
    for f, r in res.items():
        print(f, r)
    if out:
        json.dump(res, open(out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
