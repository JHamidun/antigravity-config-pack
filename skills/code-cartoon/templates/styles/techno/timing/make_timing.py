"""Timing for the 10 s techno style test (no voice): 4 beats, mouth zeros. Writes timing/timing.json + timing/timing.js."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
FPS, DUR = 24, 10.0
scenes = [
    {'name': 's1_title', 'start': 0.0, 'end': 2.4},
    {'name': 's2_terminal', 'start': 2.4, 'end': 4.4},
    {'name': 's3_hero', 'start': 4.4, 'end': 7.0},
    {'name': 's4_poster', 'start': 7.0, 'end': 10.0},
]
data = {'fps': FPS, 'duration': DUR, 'lead': 0, 'tail': 3, 'draft': False, 'words': [], 'scenes': scenes,
        'turn': {'word': 'click', 't': 4.4, 'share': 0.44}, 'mouth': [0] * (int(DUR * FPS) + 1)}
(HERE / 'timing.json').write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
(HERE / 'timing.js').write_text('window.TIMING = ' + json.dumps(data, ensure_ascii=False) + ';\n', encoding='utf-8')
print('timing: %.1f s, %d scenes, mouth %d' % (DUR, len(scenes), len(data['mouth'])))
