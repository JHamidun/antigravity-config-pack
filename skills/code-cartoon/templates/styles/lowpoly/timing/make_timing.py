"""Timing for the voiceless 10 s style test: 4 beats on fixed seconds (no voice -> no words, mouth all zeros).
Writes timing/timing.json (render.py, synth.py) and timing/timing.js (the page) from ONE dict, so they cannot drift."""
import json
from pathlib import Path

FPS, DUR = 24, 10.0
T = {
    'fps': FPS, 'duration': DUR, 'lead': 0.0, 'tail': 3.0, 'draft': False,
    'words': [],
    'scenes': [
        {'name': 's1_title', 'start': 0.0, 'end': 2.4},    # chrome title catches the light
        {'name': 's2_code', 'start': 2.4, 'end': 4.4},     # hero.wave() types itself on the glass panel
        {'name': 's3_hero', 'start': 4.4, 'end': 7.0},     # the turn: hot glass -> glass hero, waves
        {'name': 's4_poster', 'start': 7.0, 'end': 10.0},  # static poster, camera settles
    ],
    'turn': {'t': 4.4, 'w': 'click'},
    'mouth': [0] * (int(DUR * FPS) + 1),
}
d = Path(__file__).resolve().parent
(d / 'timing.json').write_text(json.dumps(T, ensure_ascii=False), encoding='utf-8')
(d / 'timing.js').write_text('window.TIMING = ' + json.dumps(T, ensure_ascii=False) + ';\n', encoding='utf-8')
print('timing.json + timing.js:', DUR, 's,', len(T['scenes']), 'scenes, mouth', len(T['mouth']))
