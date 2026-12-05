"""Sound of the «Пиксель-арт» style test: the template sound/synth.py with the chip recipes and the chip score plugged in.

    python sound/synth_pixel.py <cues.json> <timing.json> none <out_mix.wav> [--music-only out_music.wav] [--no-music]

The template pipeline stays as is (cue sheet -> effects at their times, music, mix, limiter + loudnorm -15 LUFS, measured
result); only these module globals of synth.py are replaced: sfx_for (chip effects first, template recipes as fallback),
music (chip score), the gains, the true-peak target (-2.0 dBTP: AAC lifts square-wave peaks, pitfalls No 137), SFX_VARY = 0
(chip effects keep exact pitches: a game plays the same sample every time), BPM (printed only).
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import chip   # noqa: E402
import synth  # noqa: E402

_template_sfx = synth.sfx_for


def sfx_for(kind, c=None):
    x = chip.sfx(kind, c)
    return x if x is not None else _template_sfx(kind, c)


GAINS = {'build': 0.34, 'shine': 0.6, 'start': 0.42, 'whoosh': 1.8, 'open': 0.55, 'type': 0.55, 'arrow': 0.7,
         'enter': 0.48, 'click': 0.5, 'boom': 0.95, 'zap': 0.75, 'warp': 0.62, 'land': 0.75, 'swish': 1.0, 'drop': 0.85,
         'tick': 1.2, 'sparkle': 1.0}

synth.sfx_for = sfx_for
synth.music = chip.music
synth.SFX_GAIN.update(GAINS)
synth.BOOST_EXEMPT = set(synth.BOOST_EXEMPT) | set(GAINS)
synth.SFX_VARY = 0
synth.TRUE_PEAK = -2.0
synth.MIX = {'voice': 1.0, 'sfx': 0.9, 'music': 0.6}
try:                                                    # the printed tempo: one bar from the turn to the poster
    tm = json.load(open(sys.argv[2], encoding='utf-8'))
    sc = {s['name']: s for s in tm['scenes']}
    import math
    t_turn = math.ceil(sc['s3_turn']['start'] * 12 - 1e-6) / 12
    t_post = math.ceil(sc['s4_poster']['start'] * 12 - 1e-6) / 12
    synth.BPM = round(240 / (t_post - t_turn), 1)
except Exception:
    pass

if __name__ == '__main__':
    synth.main()
