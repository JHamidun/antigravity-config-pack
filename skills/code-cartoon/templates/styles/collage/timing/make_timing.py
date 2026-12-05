"""Timing for the 10-second collage style test (no voice): fixed beats instead of words.

    python timing/make_timing.py

Writes timing/timing.json (render.py, synth.py) and timing/timing.js (the page loads ../timing/timing.js).
Beats (from the brief): title 0-2.4 s, code line 2.4-4.4 s, the turn (slap) at 4.4 s -> on the twos grid 53/12 = 4.4167 s,
wave until 7.0 s, static poster 7.0-10.0 s. words = [] (no voice), mouth = zeros (241 frames = 10 s * 24 + 1).
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
FPS, DUR = 24, 10.0
TURN = 53 / 12                      # the slap lands on drawing 53 (twos grid); 4.4 s itself is not a frame boundary
data = {
    'fps': FPS, 'duration': DUR, 'lead': 0.0, 'tail': 3.0, 'draft': False, 'voice': None,
    'words': [],
    'scenes': [
        {'name': 's1_title', 'start': 0.0, 'end': 2.4},
        {'name': 's2_code', 'start': 2.4, 'end': 4.4},
        {'name': 's3_hero', 'start': 4.4, 'end': 7.0},
        {'name': 's4_poster', 'start': 7.0, 'end': DUR},
    ],
    'turn': {'word': '(slap)', 't': round(TURN, 4), 'pct': round(TURN / DUR * 100, 1)},
    'mouth': [0] * (int(DUR * FPS) + 1),
}
js = json.dumps(data, ensure_ascii=False)
(HERE / 'timing.json').write_text(js, encoding='utf-8')
(HERE / 'timing.js').write_text('window.TIMING = ' + js + ';\n', encoding='utf-8')
print(f"timing: {DUR} s @ {FPS} fps, {len(data['mouth'])} mouth frames, turn {TURN:.4f} s = {TURN / DUR * 100:.1f} %")
print('scenes: ' + ', '.join(f"{s['name']} {s['start']}-{s['end']}" for s in data['scenes']))
