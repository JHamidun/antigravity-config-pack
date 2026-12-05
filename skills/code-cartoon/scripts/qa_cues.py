"""Cue sheet vs the drawing grid. On twos a drawing changes only at multiples of 1/12 s, so an event placed at time t
becomes visible at ceil(t*12)/12 and its sound (placed at t) comes EARLY by up to 83 ms.

    python qa_cues.py <out.cues.json> [--tol 0.040] [--grid 12|24|<rate>:<from>-<to>,...]
Prints how many cues lead their picture by more than the tolerance and the worst ones. A cue already snapped to the
grid and rounded by toFixed(3) (71/12 -> 5.917, 0.33 ms past the tick) counts as on the grid, not as 83 ms early.
--grid = picture changes per second: 12 (on twos, default) or 24 for full-frame-rate styles (glass, particles), where
the picture changes every frame and the twos grid would give false alarms of up to 42 ms.
Mixed timing (twos, then a hold on threes): one grid per segment, ticks counted from the segment start —
--grid 12:0-7,8:7-10 = 12 drawings/s from 0 to 7 s, 8/s (threes at 24 fps) from 7 to 10 s. A cue outside every segment
uses the nearest one."""
import json
import math
import sys

SLACK = 0.01                        # in ticks (0.83 ms at 12/s): toFixed(3) rounding of a grid time stays on that tick
if len(sys.argv) < 2 or sys.argv[1].startswith('--'):
    raise SystemExit(__doc__)
cues = json.load(open(sys.argv[1], encoding='utf-8'))
if not cues:
    raise SystemExit('empty cue sheet: the page defines no window.CUES')
tol = float(sys.argv[sys.argv.index('--tol') + 1]) if '--tol' in sys.argv else 0.040
spec = sys.argv[sys.argv.index('--grid') + 1] if '--grid' in sys.argv else '12'
if ':' not in spec:                 # one grid for the whole sheet (ticks from 0), as always
    grid = int(spec)
    lead = [(math.ceil(c['t'] * grid - SLACK) / grid - c['t'], c) for c in cues]
    label = f'grid 1/{grid} s'
else:
    segs = []
    for part in spec.split(','):
        rate, rng = part.split(':')
        a, b = (float(x) for x in rng.split('-'))
        segs.append((a, b, float(rate)))

    def seg_of(t):
        inside = [s for s in segs if s[0] <= t < s[1]] or [s for s in segs if t == s[1]]
        return inside[0] if inside else min(segs, key=lambda s: min(abs(t - s[0]), abs(t - s[1])))
    lead = []
    for c in cues:
        a, _, g = seg_of(c['t'])
        lead.append((a + math.ceil((c['t'] - a) * g - SLACK) / g - c['t'], c))
    label = 'grids ' + ', '.join(f'1/{g:g} s from {a:g} to {b:g} s' for a, b, g in segs)
bad = sorted([x for x in lead if x[0] > tol], key=lambda x: -x[0])
print(f'{len(cues)} cues, {label}, {len(bad)} lead the drawing by > {tol * 1000:.0f} ms, max lead {max(l for l, _ in lead) * 1000:.0f} ms')
for l, c in bad[:12]:
    print(f"  t={c['t']:7.3f}  {c['k']:12s} sound {l * 1000:3.0f} ms before the drawing changes")
