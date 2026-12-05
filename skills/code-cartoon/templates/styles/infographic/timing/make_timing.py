"""Timing for the 10-second infographic style test: no voice, no words — the phases are fixed beats.

    python timing/make_timing.py

Writes timing/timing.json (render.py, synth.py read it) and timing/timing.js (the page loads ../timing/timing.js).
Shape = what build_timing.py writes: fps, duration, lead, tail, words, scenes [{name, start, end, firstWord}], turn,
mouth (one value per frame, length = ceil(duration * fps) + 1, all zeros: the hero does not speak).
"""
import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent
FPS, DUR, TAIL = 24, 10.0, 3.0
# phase boundaries (s): count-up, code -> frames, the turn (hero), poster (last 3 s)
PHASES = [('p1_count', 0.0), ('p2_strip', 2.4), ('p3_turn', 4.4), ('p4_poster', 7.0)]
TURN = 4.4

scenes = []
for i, (name, start) in enumerate(PHASES):
    end = PHASES[i + 1][1] if i + 1 < len(PHASES) else DUR
    scenes.append({'name': name, 'start': start, 'end': end, 'firstWord': None})
data = {
    'fps': FPS, 'duration': DUR, 'lead': 0.0, 'tail': TAIL, 'draft': False, 'words': [],
    'scenes': scenes,
    'turn': {'word': '(click)', 'index': None, 't': TURN, 'pct': round(TURN / DUR * 100, 1)},
    'mouth': [0.0] * (math.ceil(DUR * FPS) + 1),
}
js = json.dumps(data, ensure_ascii=False)
(HERE / 'timing.json').write_text(js, encoding='utf-8')
(HERE / 'timing.js').write_text('window.TIMING = ' + js + ';\n', encoding='utf-8')
print(f"{DUR} s @ {FPS} fps, {len(data['mouth'])} mouth frames, turn {TURN} s = {data['turn']['pct']} %")
for s in scenes:
    print(f"  {s['name']:10} {s['start']:5.2f} - {s['end']:5.2f}")
