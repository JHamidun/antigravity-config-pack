"""Timing for the voiceless 10 s style test «Бумажная диорама»: 4 beats on fixed seconds (no voice -> no words, mouth all
zeros). Writes timing/timing.json (render.py, synth.py) and timing/timing.js (the page) from ONE dict, so they cannot drift.
The turn is frame 106 = 4.4167 s (44 %), the same frame as in the other nine style tests (53 drawings on twos)."""
import json
from pathlib import Path

FPS, DUR = 24, 10.0
TURN = 106 / FPS
T = {
    'fps': FPS, 'duration': DUR, 'lead': 0.0, 'tail': 3.0, 'draft': False,
    'words': [],
    'scenes': [
        {'name': 's1_title', 'start': 0.0, 'end': 2.4},     # night diorama, the title pops up letter by letter
        {'name': 's2_code', 'start': 2.4, 'end': TURN},     # a paper sign rises, hero.wave() lands char by char
        {'name': 's3_hero', 'start': TURN, 'end': 7.0},     # Enter: the spread pops up, day comes, the puppet waves
        {'name': 's4_poster', 'start': 7.0, 'end': DUR},    # static poster
    ],
    'turn': {'t': TURN, 'w': 'click'},
    'mouth': [0] * (int(DUR * FPS) + 1),
}
d = Path(__file__).resolve().parent
(d / 'timing.json').write_text(json.dumps(T, ensure_ascii=False), encoding='utf-8')
(d / 'timing.js').write_text('window.TIMING = ' + json.dumps(T, ensure_ascii=False) + ';\n', encoding='utf-8')
print('timing.json + timing.js:', DUR, 's,', len(T['scenes']), 'scenes, turn', round(TURN, 4), 's, mouth', len(T['mouth']))
