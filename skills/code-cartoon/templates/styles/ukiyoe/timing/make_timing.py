"""Timing of the 10-second ukiyo-e style test (no voice): writes timing/timing.json and timing/timing.js.

    python timing/make_timing.py

The same micro-story as every style test: title 0-2.4 s, the code line is carved into a votive plaque 2.4-4.4 s, the turn
(Enter = the Great Wave) at 4.4 s = 44 % of the length (methodology window 35-45 %), the hero is printed and waves until
7.0 s, static poster 7.0-10.0 s (tail 3 s). Scenes take every time from TIMING.scenes (K.firstTick), never from literal
seconds in scenes.js. On twos: s2 starts at drawing 29 (2.4167 s), the turn at drawing 53 (4.4167 s), the poster at 84.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FPS, DUR, TAIL = 24, 10.0, 3.0
scenes = [
    {'name': 's1_title', 'start': 0.0, 'end': 2.4},
    {'name': 's2_code', 'start': 2.4, 'end': 4.4},
    {'name': 's3_turn', 'start': 4.4, 'end': 7.0},
    {'name': 's4_poster', 'start': 7.0, 'end': DUR},
]
data = {'fps': FPS, 'duration': DUR, 'lead': 0.0, 'tail': TAIL, 'draft': False, 'words': [], 'scenes': scenes,
        'turn': {'t': 4.4, 'share': 0.44}, 'mouth': [0.0] * (int(DUR * FPS) + 1)}
(ROOT / 'timing' / 'timing.json').write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
(ROOT / 'timing' / 'timing.js').write_text('window.TIMING = ' + json.dumps(data, ensure_ascii=False) + ';\n', encoding='utf-8')
print(f"timing: {DUR} s, {len(scenes)} scenes, turn {data['turn']['t']} s ({data['turn']['share']:.0%}), mouth {len(data['mouth'])} frames")
