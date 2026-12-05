"""Timing for the 10 s style test «Аниме» (no voice): fixed beats from the brief, mouth closed.

    python timing/make_timing.py   -> timing/timing.json (render.py, synth.py) + timing/timing.js (the page)

Beats (brief, 05.10): title 0-2.4, status window with `hero.wave()` 2.4-4.4, the turn (Enter = impact frame) on drawing 53
= 4.41667 s (44 %), the hero bursts in and waves until 7.0, static poster («eyecatch») 7.0-10.0.
The turn sits exactly on a drawing (53/12 s): a turn at 4.4 s would fall inside drawing 52 (4.4 * 12 = 52.8) and the
scene cut would split a pair of frames. render.py reads the length from timing.json, the page reads timing.js: write both.
"""
import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent
FPS, DUR, TAIL = 24, 10.0, 3.0
TURN = 53 / 12                       # drawing 53 on twos = frame 106
data = {
    'fps': FPS, 'duration': DUR, 'lead': 0.0, 'tail': TAIL, 'draft': False, 'words': [],
    'scenes': [
        {'name': 's1_title', 'start': 0.0, 'end': 2.4},
        {'name': 's2_status', 'start': 2.4, 'end': round(TURN, 6)},
        {'name': 's3_hero', 'start': round(TURN, 6), 'end': DUR - TAIL},
        {'name': 's4_poster', 'start': DUR - TAIL, 'end': DUR},
    ],
    'turn': {'word': '(enter)', 'index': -1, 't': round(TURN, 6), 'pct': round(TURN / DUR * 100, 1)},
    'mouth': [0.0] * (math.ceil(DUR * FPS) + 1),
}
js = json.dumps(data, ensure_ascii=False)
(HERE / 'timing.json').write_text(js, encoding='utf-8')
(HERE / 'timing.js').write_text('window.TIMING = ' + js + ';\n', encoding='utf-8')
print(f"timing: {DUR} s, {len(data['mouth'])} mouth frames, turn {TURN:.5f} s = {data['turn']['pct']} %, scenes "
      + ', '.join(f"{s['name']} {s['start']}-{s['end']}" for s in data['scenes']))
