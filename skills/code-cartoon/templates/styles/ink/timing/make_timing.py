"""Timing of the 10 s ink style test (no voice): 4 scenes on fixed seconds, no words, mouth all zeros.

    python timing/make_timing.py   ->  timing/timing.json (render.py, synth.py) + timing/timing.js (the page)

The style test kept these two files by hand; this script writes the same content from ONE dict, so they cannot drift.
For a film with a voice use timing/fake_timing.py / build_timing.py with the same scene names (s1_title ... s4_poster).
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
FPS, DUR = 24, 10.0
data = {
    'fps': FPS, 'duration': DUR, 'lead': 0, 'tail': 3, 'words': [],
    'turn': {'t': 4.4, 'share': 0.44},
    'scenes': [
        {'name': 's1_title', 'start': 0.0, 'end': 2.4},     # the title is brushed stroke by stroke
        {'name': 's2_code', 'start': 2.4, 'end': 4.4},      # the code card is brushed, hero.wave() typed
        {'name': 's3_turn', 'start': 4.4, 'end': 7.0},      # the splash turns into the hero, he waves, «Тушь» + seal
        {'name': 's4_poster', 'start': 7.0, 'end': 10.0},   # static poster
    ],
    'mouth': [0] * (int(DUR * FPS) + 1),
}
js = json.dumps(data, ensure_ascii=False)
(HERE / 'timing.json').write_text(js, encoding='utf-8')
(HERE / 'timing.js').write_text('window.TIMING = ' + js + ';\n', encoding='utf-8')
print(f"{DUR} s @ {FPS} fps, {len(data['mouth'])} mouth frames; scenes: " + ', '.join(f"{s['name']} {s['start']}-{s['end']}" for s in data['scenes']))
