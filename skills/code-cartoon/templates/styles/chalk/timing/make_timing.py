"""Timing for the 10 s chalk style test (no voice): the same micro-story as every other style test.

    python timing/make_timing.py   ->  timing/timing.json + timing/timing.js

Beats (seconds): s1_title 0-2.4 (title written), s2_code 2.4-4.4 (code line typed), s3_turn 4.4-7.0 (the click: the hero
appears and waves), s4_poster 7.0-10.0 (static poster). No words (no voice), mouth = zeros, turn = 4.4 s (44 %).
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
FPS, DURATION = 24, 10.0
scenes = [('s1_title', 0.0, 2.4), ('s2_code', 2.4, 4.4), ('s3_turn', 4.4, 7.0), ('s4_poster', 7.0, 10.0)]
data = {
    'fps': FPS, 'duration': DURATION, 'lead': 0, 'tail': 3, 'draft': False, 'words': [],
    'scenes': [{'name': n, 'start': a, 'end': b, 'firstWord': 0} for n, a, b in scenes],
    'turn': {'word': '(click)', 'index': 0, 't': 4.4, 'pct': 44.0},
    'mouth': [0] * (int(DURATION * FPS) + 1),
}
js = json.dumps(data, ensure_ascii=False)
(HERE / 'timing.json').write_text(js, encoding='utf-8')
(HERE / 'timing.js').write_text('window.TIMING = ' + js + ';\n', encoding='utf-8')
print(f"{DURATION} s @ {FPS} fps, {len(data['mouth'])} mouth frames; scenes: " + ', '.join(f'{n} {a}-{b}' for n, a, b in scenes))
