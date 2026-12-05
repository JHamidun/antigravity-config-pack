"""Timing for the 10 s style test «Одна красная нить» (no voice): fixed beats from the brief, mouth closed.

    python timing/make_timing.py   -> timing/timing.json (render.py, synth.py) + timing/timing.js (the page)

Beats (brief, 05.10): title 0-2.4, code card 2.4-4.4, turn at 4.4 (hero drawn in one sweep, waves until 7.0),
static poster 7.0-10.0. render.py reads the length from timing.json, the page reads timing.js: write both.
"""
import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent
FPS, DUR, TAIL = 24, 10.0, 3.0
TURN = 4.4
data = {
    'fps': FPS, 'duration': DUR, 'lead': 0.0, 'tail': TAIL, 'draft': False, 'words': [],
    'scenes': [
        {'name': 's1_title', 'start': 0.0, 'end': 2.4},
        {'name': 's2_code', 'start': 2.4, 'end': TURN},
        {'name': 's3_hero', 'start': TURN, 'end': DUR - TAIL},
        {'name': 's4_poster', 'start': DUR - TAIL, 'end': DUR},
    ],
    'turn': {'word': '(click)', 'index': -1, 't': TURN, 'pct': round(TURN / DUR * 100, 1)},
    'mouth': [0.0] * (math.ceil(DUR * FPS) + 1),
}
js = json.dumps(data, ensure_ascii=False)
(HERE / 'timing.json').write_text(js, encoding='utf-8')
(HERE / 'timing.js').write_text('window.TIMING = ' + js + ';\n', encoding='utf-8')
print(f"timing: {DUR} s, {len(data['mouth'])} mouth frames, turn {TURN} s = {data['turn']['pct']} %, scenes "
      + ', '.join(f"{s['name']} {s['start']}-{s['end']}" for s in data['scenes']))
