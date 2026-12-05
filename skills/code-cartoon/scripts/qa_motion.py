"""Motion between consecutive frames: mean abs difference (0..255) and the share of pixels that changed by > --thr levels,
on frames scaled to 1/4. Proves «nothing fast moves on the poster» (the last 3 s), finds jumps (a spike = a pop, a cut, a
frame that should not be there) and checks twos (every second frame 0.00). Generic version of the glass kit's
tools/motion_check.py: reads a video directly (no --keep needed) or kept JPEG frames.

    python qa_motion.py <out.mp4 | out.frames dir> [from_frame] [to_frame] [--fps 24] [--thr 8] [--limit <percent>] [--quiet]

from/to: frame numbers (inclusive; default = all). --limit P: FAIL (exit code 1) when a frame changes more than P % of its
pixels — the poster check of 3D styles with live water: from the poster start + 1 frame, <= 0.1 % of pixels > 8 levels
(low-poly test); boiling-line styles move on purpose: look at the mean instead. --quiet prints the summary only.
"""
import subprocess
import sys
from pathlib import Path

import numpy as np


def arg(name, default):
    return float(sys.argv[sys.argv.index(name) + 1]) if name in sys.argv else default


pos, skip = [], False
for i, x in enumerate(sys.argv[1:], 1):
    if skip:
        skip = False
        continue
    if x in ('--fps', '--thr', '--limit'):
        skip = True
    elif not x.startswith('--'):
        pos.append(x)
if not pos:
    raise SystemExit(__doc__)
src, fps, thr = Path(pos[0]), arg('--fps', 24), arg('--thr', 8)
a = int(pos[1]) if len(pos) > 1 else 0
b = int(pos[2]) if len(pos) > 2 else None


def frames_from_dir(d):
    from PIL import Image
    files = sorted(d.glob('f*.jpg'))
    if not files:
        raise SystemExit(f'{d}: no f*.jpg frames (render.py ... --keep)')
    last = int(files[-1].stem[1:])
    for f in range(a, (last if b is None else b) + 1):
        p = d / f'f{f:05d}.jpg'
        if p.exists():
            im = Image.open(p).convert('L')
            yield f, np.asarray(im.resize((im.width // 4, im.height // 4)), dtype=np.int16)


def frames_from_video(v):
    probe = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height',
                            '-of', 'csv=p=0', str(v)], capture_output=True, text=True).stdout.strip().split(',')
    w, h = int(probe[0]) // 4, int(probe[1]) // 4
    cmd = ['ffmpeg', '-v', 'error', '-ss', f'{a / fps:.6f}', '-i', str(v)]
    if b is not None:
        cmd += ['-frames:v', str(b - a + 1)]
    cmd += ['-vf', f'scale={w}:{h}:flags=area,format=gray', '-f', 'rawvideo', '-']
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    n = len(raw) // (w * h)
    for k in range(n):
        yield a + k, np.frombuffer(raw[k * w * h:(k + 1) * w * h], np.uint8).reshape(h, w).astype(np.int16)


gen = frames_from_dir(src) if src.is_dir() else frames_from_video(src)
prev, rows = None, []
for f, im in gen:
    if prev is not None:
        d = np.abs(im - prev)
        rows.append((f, float(d.mean()), float((d > thr).mean() * 100)))
    prev = im
if not rows:
    raise SystemExit('fewer than two frames in the range')
if '--quiet' not in sys.argv:
    for f, m, p in rows:
        print(f'f{f:05d} t={f / fps:7.3f}  mean {m:5.2f}  changed {p:6.2f}%  {"#" * min(60, int(m * 4))}')
fm, mm, _ = max(rows, key=lambda r: r[1])
fp, _, pp = max(rows, key=lambda r: r[2])
still = sum(1 for r in rows if r[2] == 0)
print(f'{len(rows)} frame steps f{rows[0][0] - 1}..f{rows[-1][0]}: max mean {mm:.2f} at f{fm}, max changed {pp:.2f} % (> {thr:g} levels) '
      f'at f{fp}; {still} steps with no pixel changed')
if '--limit' in sys.argv:
    lim = arg('--limit', 0.1)
    over = [r for r in rows if r[2] > lim]
    print(('PASS' if not over else 'FAIL') + f': {len(over)} frame(s) change more than {lim:g} % of the pixels'
          + (' — ' + ', '.join(f'f{f} {p:.2f} %' for f, _, p in over[:8]) if over else ''))
    sys.exit(1 if over else 0)
