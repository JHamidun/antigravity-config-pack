"""Timing for the 10 s neon style test (no voice): 4 beats, mouth zeros. Writes timing/timing.json + timing/timing.js
(render.py and synth.py read the json, the page loads the js: both are written from the same data)."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
FPS, DUR = 24, 10.0
TURN = 53 / 12                       # the Enter / power surge: drawing 53 on twos = 4.4167 s (44 % of the length)
scenes = [
    {'name': 's1_title', 'start': 0.0, 'end': 2.4},
    {'name': 's2_code', 'start': 2.4, 'end': TURN},
    {'name': 's3_hero', 'start': TURN, 'end': 7.0},
    {'name': 's4_poster', 'start': 7.0, 'end': 10.0},
]
data = {'fps': FPS, 'duration': DUR, 'lead': 0, 'tail': 3, 'draft': False, 'words': [], 'scenes': scenes,
        'turn': {'word': 'click', 't': round(TURN, 4), 'share': round(TURN / DUR, 3)}, 'mouth': [0] * (int(DUR * FPS) + 1)}
(HERE / 'timing.json').write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
(HERE / 'timing.js').write_text('window.TIMING = ' + json.dumps(data, ensure_ascii=False) + ';\n', encoding='utf-8')
print('timing: %.1f s, %d scenes, turn %.4f s (%.1f %%), mouth %d' % (DUR, len(scenes), TURN, TURN / DUR * 100, len(data['mouth'])))
