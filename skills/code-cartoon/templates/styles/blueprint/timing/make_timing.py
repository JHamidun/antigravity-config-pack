"""Timing for the 10-second style test «Чертёж» (blueprint): no voice, no words — the phases are fixed beats.

    python timing/make_timing.py

Writes timing/timing.json (render.py, synth.py read it) and timing/timing.js (the page loads ../timing/timing.js).
Shape = what build_timing.py writes: fps, duration, lead, tail, words, scenes [{name, start, end, firstWord}], turn,
mouth (one value per frame, length = ceil(duration * fps) + 1, all zeros: the hero does not speak).
The turn is put on a drawing boundary: 53/12 s = frame 106 (the stamp lands there, its sound too).
"""
import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent
FPS, DUR, TAIL = 24, 10.0, 3.0
TURN = 53 / 12                      # 4.41667 s: Enter -> the stamp «УТВЕРЖДАЮ» lands (44 % of the length)
# phases (s): title, callout with hero.wave(), the drawing comes alive, static poster (last 3 s)
PHASES = [('s1_title', 0.0), ('s2_callout', 2.4), ('s3_alive', TURN), ('s4_poster', DUR - TAIL)]

scenes = []
for i, (name, start) in enumerate(PHASES):
    end = PHASES[i + 1][1] if i + 1 < len(PHASES) else DUR
    scenes.append({'name': name, 'start': round(start, 6), 'end': round(end, 6), 'firstWord': None})
data = {
    'fps': FPS, 'duration': DUR, 'lead': 0.0, 'tail': TAIL, 'draft': False, 'words': [],
    'scenes': scenes,
    'turn': {'word': '(stamp)', 'index': None, 't': round(TURN, 6), 'pct': round(TURN / DUR * 100, 1)},
    'mouth': [0.0] * (math.ceil(DUR * FPS) + 1),
}
js = json.dumps(data, ensure_ascii=False)
(HERE / 'timing.json').write_text(js, encoding='utf-8')
(HERE / 'timing.js').write_text('window.TIMING = ' + js + ';\n', encoding='utf-8')
print(f"{DUR} s @ {FPS} fps, {len(data['mouth'])} mouth frames, turn {TURN:.4f} s = {data['turn']['pct']} %")
for s in scenes:
    print(f"  {s['name']:11} {s['start']:7.4f} - {s['end']:7.4f}")
