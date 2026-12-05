"""Timing for the voiceless 10 s clay style test: 4 beats on fixed seconds (no voice -> no words, mouth all zeros).
Writes timing/timing.json (render.py, synth.py) and timing/timing.js (the page) from ONE dict, so they cannot drift
(pitfall 134). The turn is drawing 53 on twos = 53/12 = 4.4167 s (44 %), the same moment as the nine earlier tests."""
import json
from pathlib import Path

FPS, DUR = 24, 10.0
TURN = 53 / 12
T = {
    'fps': FPS, 'duration': DUR, 'lead': 0.0, 'tail': 3.0, 'draft': False,
    'words': [],
    'scenes': [
        {'name': 's1_title', 'start': 0.0, 'end': 2.4},     # clay snakes roll out into «Мультик кодом» on the felt wall
        {'name': 's2_code', 'start': 2.4, 'end': 4.4},      # hero.wave() is pressed onto a clay card, letter by letter
        {'name': 's3_hero', 'start': 4.4, 'end': 7.0},      # Enter: a lump splats into a fried egg, stands up, waves
        {'name': 's4_poster', 'start': 7.0, 'end': 10.0},   # static poster «Пластилин»
    ],
    'turn': {'t': round(TURN, 4), 'w': 'splat'},
    'mouth': [0] * (int(DUR * FPS) + 1),
}
d = Path(__file__).resolve().parent
(d / 'timing.json').write_text(json.dumps(T, ensure_ascii=False), encoding='utf-8')
(d / 'timing.js').write_text('window.TIMING = ' + json.dumps(T, ensure_ascii=False) + ';\n', encoding='utf-8')
print('timing.json + timing.js:', DUR, 's,', len(T['scenes']), 'scenes, turn', round(TURN, 4), 's, mouth', len(T['mouth']))
