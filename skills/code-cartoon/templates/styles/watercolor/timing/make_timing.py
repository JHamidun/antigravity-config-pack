"""Timing for the 10-second watercolor style test (no voice): writes timing/timing.json and timing/timing.js.

    python timing/make_timing.py

Same shape as timing/build_timing.py output, so render.py, synth.py and core.js work unchanged:
fps 24, duration 10, lead 0, tail 3, no words, 4 scenes, mouth = 241 zeros (one value per frame incl. the end).
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FPS, DUR = 24, 10.0
T = {
    'fps': FPS, 'duration': DUR, 'lead': 0.0, 'tail': 3.0, 'draft': False,
    'words': [],
    'scenes': [
        {'name': 's1_title', 'start': 0.0, 'end': 2.4},
        {'name': 's2_code', 'start': 2.4, 'end': 4.4},
        {'name': 's3_turn', 'start': 4.4, 'end': 7.0},
        {'name': 's4_poster', 'start': 7.0, 'end': DUR},
    ],
    'turn': {'t': 4.4, 'word': None, 'share': 0.44},
    'mouth': [0] * (int(DUR * FPS) + 1),
}
(ROOT / 'timing').mkdir(exist_ok=True)
(ROOT / 'timing' / 'timing.json').write_text(json.dumps(T, ensure_ascii=False, indent=1), encoding='utf-8')
(ROOT / 'timing' / 'timing.js').write_text('window.TIMING = ' + json.dumps(T, ensure_ascii=False) + ';\n', encoding='utf-8')
print('timing.json + timing.js:', DUR, 's,', len(T['mouth']), 'mouth values,', [s['name'] for s in T['scenes']])
