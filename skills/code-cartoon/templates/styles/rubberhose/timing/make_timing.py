"""Timing of the 10 s «Мульт 1930-х» (rubber hose) style test (no voice): 4 scenes on fixed seconds, no words, mouth zeros.

    python timing/make_timing.py   ->  timing/timing.json (render.py, synth.py) + timing/timing.js (the page)

Both files are written from ONE dict, so they cannot drift (pitfalls No 134). The scene starts are seconds; the page turns
them into drawings (12/s): s3_turn starts on the first drawing at/after 4.4 s = drawing 53 = 4.4167 s (the turn, 44 %).
The music grid of rh/scenes.js and sound/rh_sound.py: an 8th = 4 drawings (90 bpm quarters, 2/4 bars of 16 drawings),
bar lines on drawings 5, 21, 37, 53 (turn), 69, 85.
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
FPS, DUR = 24, 10.0
data = {
    'fps': FPS, 'duration': DUR, 'lead': 0, 'tail': 3, 'words': [],
    'turn': {'t': 53 / 12, 'share': round(53 / 12 / DUR, 3)},
    'scenes': [
        {'name': 's1_title', 'start': 0.0, 'end': 2.4},     # Art Deco title card, iris-in, letters bob to the beat, iris-out
        {'name': 's2_code', 'start': 2.4, 'end': 4.4},      # intertitle card, hero.wave() typed, Enter
        {'name': 's3_turn', 'start': 4.4, 'end': 7.0},      # starburst take, the hero dances the wave, title drops in
        {'name': 's4_poster', 'start': 7.0, 'end': 10.0},   # static poster (drawing frozen, only the film layer lives)
    ],
    'mouth': [0] * (int(DUR * FPS) + 1),
}
js = json.dumps(data, ensure_ascii=False)
(HERE / 'timing.json').write_text(js, encoding='utf-8')
(HERE / 'timing.js').write_text('window.TIMING = ' + js + ';\n', encoding='utf-8')
print(f"{DUR} s @ {FPS} fps, {len(data['mouth'])} mouth frames; turn {data['turn']['t']:.4f} s ({data['turn']['share'] * 100:.1f} %); scenes: "
      + ', '.join(f"{s['name']} {s['start']}-{s['end']}" for s in data['scenes']))
