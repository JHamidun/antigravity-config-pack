"""Is every effect heard over everything else at its moment? (stems, before loudnorm; the gain is linear, so the ratio holds)

    python sound/fx_vs_bed.py out/cues.cues.json timing/timing.json [--w 0.08]

For each cue: RMS of that cue alone in [t, t+w] vs RMS of the rest of the mix (music + all other cues) in the same window,
with the gains of sound/synth_pixel.py. qa_audio.py hit compares with the 100 ms BEFORE the cue, which says nothing in a
cluster of chip effects 83 ms apart (the turn: boom, beam, materialise, land) — this compares with what plays AT THE SAME
TIME, the thing that masks.
"""
import json
import sys
from pathlib import Path

import numpy as np

sys.argv = [sys.argv[0]] + sys.argv[1:]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import synth_pixel  # noqa: E402,F401  (patches synth)
import synth        # noqa: E402

w = float(sys.argv[sys.argv.index('--w') + 1]) if '--w' in sys.argv else 0.08
cues = json.load(open(sys.argv[1], encoding='utf-8'))
timing = json.load(open(sys.argv[2], encoding='utf-8'))
SR, n = synth.SR, int(timing['duration'] * synth.SR)
stems, rep = [], {}
for c in cues:
    x = synth.cue_sound(c, rep)
    s = np.zeros(n)
    if x is not None:
        synth.mix_at(s, x, c['t'], synth.SFX_GAIN.get(c['k'], 0.3) * c.get('g', 1) * (1.0 if c['k'] in synth.BOOST_EXEMPT else 1.8) * synth.MIX['sfx'])
    stems.append(s)
anchor = next(c['t'] for c in cues if c['k'] == synth.ANCHOR_CUE)
mu = synth.music(timing, anchor)[0]
mu = np.pad(mu, (0, max(0, n - len(mu))))[:n] * synth.MIX['music']
total = sum(stems) + mu
db = lambda v: 20 * np.log10(np.sqrt(np.mean(v ** 2)) + 1e-12)
worst = []
for c, s in zip(cues, stems):
    a, b = int(c['t'] * SR), int((c['t'] + w) * SR)
    me, rest = db(s[a:b]), db((total - s)[a:b])
    worst.append(me - rest)
    print(f"t={c['t']:6.3f} {c['k']:8s} cue {me:6.1f} dB  rest {rest:6.1f} dB  -> {me - rest:+5.1f} dB")
print(f"{sum(1 for x in worst if x < 3)} of {len(worst)} cues under +3 dB over the rest; min {min(worst):+.1f} dB")
