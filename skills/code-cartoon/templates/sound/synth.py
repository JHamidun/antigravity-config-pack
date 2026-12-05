"""Sound for the cartoon, written as code (methodology: «звук — тоже текст»): every effect is synthesised and placed at the
time the picture uses (the cue sheet window.CUES that render.py dumps), the music is a plucked-synth score whose bar line
falls on the anchor event (the turn), ducked under the voice; then loudness -15 LUFS, true peak -2.0 dBTP without a voice /
-1.5 with one (ffmpeg loudnorm, 2 passes), and the written file is measured again (the printed result is a measurement).
sfx_for(kind, cue) gets the whole cue, and every cue has its own seed: repeats of one kind differ (SFX_VARY); kinds in
SFX_NO_VARY or a cue field `vary` keep their exact pitch. Without a voice, when the peaks leave no room for the linear gain
(sharp hits), a true-peak limiter runs first — otherwise loudnorm silently switches to its dynamic mode and lands quieter
(-16.6 LUFS); a result outside -16..-14 LUFS prints a WARNING.

    python sound/synth.py <cues.json> <timing.json> <voice_final.wav | none> <out_mix.wav> [--music-only out_music.wav]
                          [--no-music] [--stems <dir>] [--style-module <file.py> | none]

Cue sheet without a full render (CUES are filled in SETUP, so a 2-frame render dumps all of them):
    python render/render.py pencil/index.html out/cues.mp4 --to 0.1 --workers 1        -> out/cues.cues.json
`none` instead of the voice = music + effects only (works on a draft timing from timing/fake_timing.py).
After a change of length or timing, rebuild the cue sheet and the mix — otherwise the sound drifts off the picture.
--stems <dir> also writes fx.wav, music.wav (and voice.wav) there: mono, at mix scale before post() and loudness (the
stems add up to the mix; their levels against each other are exact) — for qa_audio.py hit <dir> (effect vs bed).

STYLE MODULE — a style's own sound without forking this file: sound/style_sound.py next to synth.py is loaded when it
exists (or --style-module <path>; `--style-module none` ignores it). Every name in it is optional:
    sfx(kind, c, S)          -> signal | None: asked BEFORE the template recipes (None = fall through to them). S = this
                                synth module: S.rng is already seeded for this cue (read it at call time, never keep it),
                                S.noise / S.bp / S.lp / S.norm / S.pluck / S.bell / S.click / S.mix_at / S.add ... are yours.
                                Do not `import synth` in the module: run as a script it would be a second copy.
    music(timing, anchor, S) -> (buf, form, start) or buf: replaces the plucked score (form [(t, section)], start = first bar)
    post(mix, S, parts)      -> mix: last step on the mono mix before the soft end and loudness (tape or optical colour, a
                                bed, a side-chain); parts = {voice, fx, music (at mix scale), cues, timing}
    setup(S)                 called once after loading (patch anything else)
    GAIN {kind: gain} -> SFX_GAIN; EXEMPT {kinds} -> BOOST_EXEMPT; NO_VARY {kinds} -> SFX_NO_VARY (exact pitch);
    BPM, MIX (merged), TRUE_PEAK, TRUE_PEAK_VOICE, LOUDNESS_I, LRA, SFX_VARY, ANCHOR_CUE, MUSIC_FORM, PROGRESSIONS,
    FINAL_CHORD_LEAD, DUCK_DEPTH, LIMIT_HEADROOM, UNKNOWN_KIND override the constants of the same name below.
Without a module the output is the same as before the hook existed (byte-identical mixes).
"""
import json
import re
import subprocess
import sys
import zlib
from pathlib import Path

import numpy as np
import soundfile as sf

# ============================== configuration ==============================
SR = 48000
ANCHOR_CUE = 'click'           # cue kind whose time gets a bar line (the turn); fallback: timing.json "turn", then 40 % of length
LOUDNESS_I, LRA = -15.0, 11   # methodology: -16..-14 LUFS, peak <= -1 dB, measured on the MP4
TRUE_PEAK = -2.0               # target without a voice: AAC 192k lifts sharp synthetic peaks 0.5-2 dB above the WAV
                               # (pitfalls No 75, 137: -1.5 in the WAV gave -1.0..+0.7 dBTP in the MP4 of the style tests)
TRUE_PEAK_VOICE = -1.5         # target with a voice (reference: -1.5 in the WAV -> -1.3 dBTP after AAC 192k)
LIMIT_HEADROOM = 0.3           # dB under TRUE_PEAK left by the peak limiter (runs without a voice, only when needed)
UNKNOWN_KIND = 'warn'          # cue kind without a recipe in sfx_for(): 'warn' = skip it and say so, 'error' = stop
SFX_VARY = 0.04                # every cue draws its noise from its own seed (kind, time, repeat) and plays up to ±4 % faster
                               # or slower (pitch and length): 34 strokes are not one sample, and an edit of one cue never
                               # changes the others. 0 = the old way: one noise stream in cue order, no shift
SFX_NO_VARY = set()            # kinds that keep their exact pitch and length (own seed still): tonal notes, chip melodies,
                               # a run that must end with its motion. Per cue: field `vary` (0 = exact, 0.02 = ±2 %) wins
BPM = 100
# music form: None = automatic from the scenes — A intro, B build-up (from the scene start nearest to half-way to the
# anchor), C after the anchor, D from the second-to-last scene, E (outro) from the last scene; empty sections are skipped.
# Or a list [(start, section)], start = seconds | scene name | '@anchor', sections 'A'..'E'.
MUSIC_FORM = None
PROGRESSIONS = {'A': ['Am', 'F', 'C', 'G'], 'B': ['Am', 'F', 'C', 'G'], 'C': ['C', 'G', 'Am', 'F'], 'D': ['F', 'G', 'Em', 'Am'], 'E': ['C', 'F', 'G', 'C']}
FINAL_CHORD_LEAD = 1.0         # the final chord rings from the first bar line >= (end - tail - this), under the poster
MIX = {'voice': 1.0, 'sfx': 0.9, 'music': 0.62}
DUCK_DEPTH = 0.55              # music dips under the voice by up to this share
# per-kind gain; the recipes are in sfx_for(). Kinds in BOOST_EXEMPT play as is, the rest get x1.8 (reference balance).
SFX_GAIN = {'pencil_long': 0.22, 'cross': 0.35, 'scribble': 0.35, 'chalk': 0.28, 'color_fill': 0.3, 'type_run': 0.28, 'tick': 0.35,
            'pop': 0.35, 'clank': 0.3, 'paper': 0.35, 'whir': 0.3, 'lever': 0.4, 'whoosh': 0.32, 'unroll': 0.35, 'hop': 0.3,
            'land': 0.45, 'shutter': 0.35, 'ding': 0.32, 'zoom': 0.3, 'zoom_out': 0.28, 'click': 0.75, 'shine': 0.4, 'scan': 0.35,
            'chop': 0.45, 'slide': 0.3, 'snap': 0.35, 'chime': 0.4, 'sparkle': 0.35}
BOOST_EXEMPT = {'click', 'chop'}
STYLE_MODULE = 'style_sound.py'  # the style module next to this file, loaded when it exists (docstring: STYLE MODULE)
# ===========================================================================

rng = np.random.default_rng(7)
STYLE = None                   # the loaded style module, or None
STYLE_NAMES = ('ANCHOR_CUE', 'LOUDNESS_I', 'LRA', 'TRUE_PEAK', 'TRUE_PEAK_VOICE', 'LIMIT_HEADROOM', 'UNKNOWN_KIND', 'SFX_VARY',
               'BPM', 'MUSIC_FORM', 'PROGRESSIONS', 'FINAL_CHORD_LEAD', 'DUCK_DEPTH')


def load_style(path):
    """Import a style module from a file and apply its tables and constants to this module; returns a one-line note."""
    import importlib.util
    global STYLE
    path = Path(path)
    if not path.exists():
        raise SystemExit(f'style module not found: {path}')
    spec = importlib.util.spec_from_file_location(f'style_sound_{path.stem}', str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    S, notes = sys.modules[__name__], []
    for name in STYLE_NAMES:
        if hasattr(mod, name):
            setattr(S, name, getattr(mod, name)); notes.append(f'{name}={getattr(mod, name)!r}'[:40])
    if hasattr(mod, 'MIX'):
        MIX.update(mod.MIX); notes.append(f'MIX={MIX}')
    for name, table in (('GAIN', SFX_GAIN), ('EXEMPT', BOOST_EXEMPT), ('NO_VARY', SFX_NO_VARY)):
        if hasattr(mod, name):
            table.update(getattr(mod, name)); notes.append(f'{name} {len(getattr(mod, name))}')
    STYLE = mod
    if hasattr(mod, 'setup'):
        mod.setup(S)
    hooks = [h for h in ('sfx', 'music', 'post', 'setup') if callable(getattr(mod, h, None))]
    return f"style module: {path} — hooks {', '.join(hooks) or 'none'}" + (f"; {'; '.join(notes)}" if notes else '')


def t_(d):
    return np.arange(int(d * SR)) / SR


def noise(d):
    return rng.standard_normal(int(d * SR))


def bp(x, lo, hi):
    X = np.fft.rfft(x); f = np.fft.rfftfreq(len(x), 1 / SR)
    X[(f < lo) | (f > hi)] = 0
    return np.fft.irfft(X, len(x))


def lp(x, hi):
    return bp(x, 0, hi)


def norm(x, peak=1.0):
    m = np.max(np.abs(x)) or 1
    return x / m * peak


def mix_at(buf, x, t, g):
    i = int(round(t * SR))
    if i >= len(buf) or i + len(x) <= 0:
        return
    j = min(len(buf), i + len(x))
    buf[max(0, i):j] += g * x[max(0, -i):j - i]


def add(*xs):
    """Sum signals of different lengths (zero-padded): a plain + fails with a broadcast error."""
    out = np.zeros(max(len(x) for x in xs))
    for x in xs:
        out[:len(x)] += x
    return out


# ---------- effects ----------
def pencil(d, rate=9.0, bright=1.0):
    n = noise(d); x = bp(n, 1800, 7000 * bright)
    t = t_(d)[:len(x)]
    strokes = 0.5 + 0.5 * np.sin(2 * np.pi * rate * t + np.sin(2 * np.pi * 1.3 * t) * 2)
    grain = (rng.random(len(x)) < 0.25) * 0.6 + 0.4
    e = np.minimum(1, t / 0.04) * np.minimum(1, (d - t) / 0.08)
    return norm(x * strokes ** 2 * grain * e, 0.5)


def click(f=2400, d=0.035, body=0.0):
    t = t_(d); x = np.sin(2 * np.pi * f * t) * np.exp(-t * 160) + 0.5 * bp(noise(d), 2000, 9000) * np.exp(-t * 300)
    if body:
        x += body * np.sin(2 * np.pi * 180 * t) * np.exp(-t * 60)
    return norm(x, 0.9)


def pop(f0=320, f1=1000, d=0.09):
    t = t_(d); f = f0 + (f1 - f0) * (t / d) ** 0.6
    return norm(np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 30) * np.minimum(1, t / 0.004), 0.8)


def whoosh(d=0.45, f0=400, f1=3000, up=True):
    x = noise(d); out = np.zeros_like(x); seg = 1024
    for i in range(0, len(x), seg):
        k = i / len(x); fc = f0 + (f1 - f0) * (k if up else 1 - k)
        out[i:i + seg] = bp(x[i:i + seg], fc * 0.6, fc * 1.6)
    t = t_(d)[:len(out)]
    return norm(out * np.sin(np.pi * t / d) ** 2, 0.6)


def bell(f=1320, d=1.0, partials=((1, 1), (2.01, 0.5), (3.02, 0.25), (4.1, 0.12))):
    t = t_(d)
    return norm(sum(a * np.sin(2 * np.pi * f * m * t) * np.exp(-t * (3 + 2 * m)) for m, a in partials) * np.minimum(1, t / 0.003), 0.7)


def thud(f=90, d=0.18):
    t = t_(d)
    return norm(np.sin(2 * np.pi * f * t * (1 - 0.3 * t / d)) * np.exp(-t * 22) + 0.3 * lp(noise(d), 400) * np.exp(-t * 40), 0.9)


def metal(d=0.5):
    t = t_(d); fs = [520, 1310, 1870, 2450, 3330]
    return norm(sum(np.sin(2 * np.pi * f * t + i) * np.exp(-t * (6 + i)) for i, f in enumerate(fs)) + 0.4 * bp(noise(d), 2000, 6000) * np.exp(-t * 30), 0.6)


def sfx_for(kind, c=None):
    """Recipe per cue kind; None = no recipe (see UNKNOWN_KIND). c = the whole cue {t, k, g, p?, ...}: a recipe may read
    its own fields (snap: c['p'] = pitch of the pluck in Hz). rng is already seeded for this cue (cue_sound).
    A style module's sfx() is asked first (docstring: STYLE MODULE)."""
    c = c or {}
    if STYLE is not None and callable(getattr(STYLE, 'sfx', None)):
        x = STYLE.sfx(kind, c, sys.modules[__name__])
        if x is not None:
            return x
    if kind == 'snap' and c.get('p'):                       # a pitched snap: + a pluck at c.p Hz
        return add(sfx_for('snap'), 0.9 * norm(pluck(c['p'], 0.5, 0.7), 0.9))
    if kind == 'pencil_long': return pencil(1.3)
    if kind == 'cross': return pencil(0.28, rate=4, bright=1.2)
    if kind == 'scribble': return pencil(0.45, rate=16, bright=1.1)
    if kind == 'chalk': return pencil(1.0, rate=7, bright=0.7) * 0.9
    if kind == 'color_fill': return pencil(0.55, rate=14, bright=0.8) * 0.8
    if kind == 'type_run':
        out = np.zeros(int(1.6 * SR))
        for k in range(18):
            mix_at(out, click(f=1700 + 500 * rng.random(), d=0.03), k * 0.085 + 0.02 * rng.random(), 0.5 + 0.4 * rng.random())
        return out
    if kind == 'tick': return click(2600, 0.03)
    if kind == 'pop': return pop()
    if kind == 'clank': return metal(0.5)
    if kind == 'paper': return norm(lp(noise(0.12), 5000) * np.exp(-t_(0.12) * 25), 0.4)
    if kind == 'whir':
        t = t_(0.5); saw = 2 * ((t * 110) % 1) - 1
        return norm((0.4 * saw + 0.6 * bp(noise(0.5), 300, 1500)) * np.sin(np.pi * t / 0.5), 0.45)
    if kind == 'lever':
        out = np.zeros(int(0.45 * SR))
        for k in range(5): mix_at(out, click(1200, 0.025), k * 0.05, 0.6)
        mix_at(out, thud(140, 0.15), 0.27, 0.8); return out
    if kind == 'whoosh': return whoosh(0.45)
    if kind == 'unroll': return add(whoosh(0.6, 200, 1500) * 0.8, pencil(0.6, rate=20) * 0.3)
    if kind == 'hop':
        t = t_(0.28); f = 220 + 480 * (t / 0.28) + 25 * np.sin(2 * np.pi * 18 * t)
        return norm(np.sin(2 * np.pi * np.cumsum(f) / SR) * np.sin(np.pi * t / 0.28), 0.5)
    if kind == 'land': return thud(100, 0.15)
    if kind == 'shutter':
        out = np.zeros(int(0.1 * SR)); mix_at(out, click(3000, 0.02), 0, 0.8); mix_at(out, click(2200, 0.03), 0.045, 0.6); return out
    if kind == 'ding': return bell(1568, 0.9)
    if kind == 'zoom': return whoosh(0.55, 300, 4000)
    if kind == 'zoom_out': return whoosh(0.7, 4000, 300, up=True)
    if kind == 'click':                                   # the turn: a crisp key press + low body
        out = np.zeros(int(0.3 * SR)); mix_at(out, click(2000, 0.04, body=0.8), 0, 1.0); mix_at(out, click(3200, 0.02), 0.012, 0.5); return out
    if kind == 'shine':
        out = np.zeros(int(1.2 * SR))
        for k, f in enumerate([1047, 1319, 1568, 2093, 2637]): mix_at(out, bell(f, 0.9), k * 0.06, 0.45)
        return out
    if kind == 'scan':
        t = t_(1.7)
        return norm(np.sin(2 * np.pi * (300 + 200 * t / 1.7) * t) * 0.3 * np.sin(np.pi * t / 1.7) + 0.15 * bp(noise(1.7), 3000, 6000) * np.sin(np.pi * t / 1.7), 0.25)
    if kind == 'chop':
        out = np.zeros(int(0.25 * SR)); mix_at(out, thud(160, 0.12), 0, 0.9); mix_at(out, click(3500, 0.02), 0.005, 0.6); return out
    if kind == 'slide': return whoosh(0.3, 800, 2500) * 0.6
    if kind == 'snap':
        out = np.zeros(int(0.4 * SR)); mix_at(out, click(2800, 0.025), 0, 0.8); mix_at(out, bell(2093, 0.35), 0.01, 0.4); return out
    if kind == 'chime':
        out = np.zeros(int(1.6 * SR)); mix_at(out, bell(1047, 1.4), 0, 0.6); mix_at(out, bell(1568, 1.2), 0.14, 0.5); return out
    if kind == 'sparkle':
        out = np.zeros(int(1.0 * SR))
        for k in range(7): mix_at(out, bell(2000 + 900 * rng.random(), 0.4), k * 0.07, 0.3)
        return out
    return None


def cue_sound(c, repeats):
    """sfx_for() for one cue. With SFX_VARY the cue gets its own seed from (kind, time, n-th cue of that kind at that
    time) for every noise and random choice in its recipe, then plays up to ±SFX_VARY faster or slower — except kinds in
    SFX_NO_VARY (exact pitch and length) and cues with a field `vary` (their own amount, 0 = exact)."""
    global rng
    if not SFX_VARY:
        return sfx_for(c['k'], c)
    key = f"{c['k']}|{float(c['t']):.3f}"
    repeats[key] = repeats.get(key, 0) + 1
    seed = zlib.crc32(f'{key}|{repeats[key]}'.encode())
    rng = np.random.default_rng(seed)
    x = sfx_for(c['k'], c)
    vary = float(c['vary']) if c.get('vary') is not None else 0.0 if c['k'] in SFX_NO_VARY else SFX_VARY
    if x is None or len(x) < 2 or not vary:
        return x
    rate = 1 + vary * (2 * np.random.default_rng(seed + 1).random() - 1)
    return np.interp(np.arange(0, len(x) - 1, rate), np.arange(len(x)), x)


def tp_limit(x, ceiling_db, look=0.005, hold=0.02):
    """Look-ahead true-peak limiter: peaks found 4x oversampled (as the true-peak meter does), the gain dips under every
    peak above ceiling_db (dBFS), held `hold` s around it and ramped over 2*`look` s, never above the gain a sample needs."""
    from scipy.ndimage import minimum_filter1d, uniform_filter1d
    from scipy.signal import resample_poly
    up = np.abs(resample_poly(x, 4, 1, axis=0))
    pk = (up.max(1) if up.ndim > 1 else up)[:4 * len(x)].reshape(-1, 4).max(1)
    need = np.minimum(1.0, 10 ** (ceiling_db / 20) / np.maximum(pk, 1e-12))
    L, H = int(look * SR), int(hold * SR)
    g = uniform_filter1d(minimum_filter1d(need, 2 * (L + H) + 1), 2 * L + 1)   # a box mean of window minima stays <= need
    return x * (g[:, None] if x.ndim > 1 else g)


# ---------- music: plucked-synth score, bar line on the anchor ----------
NOTE = {n: i for i, n in enumerate(['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'])}
CH = {'Am': [('A', 3), ('C', 4), ('E', 4)], 'F': [('F', 3), ('A', 3), ('C', 4)], 'C': [('C', 4), ('E', 4), ('G', 4)],
      'G': [('G', 3), ('B', 3), ('D', 4)], 'Em': [('E', 3), ('G', 3), ('B', 3)], 'Dm': [('D', 3), ('F', 3), ('A', 3)]}


def hz(name, octv):
    return 440.0 * 2 ** ((NOTE[name] + 12 * (octv + 1) - 69) / 12)


def pluck(f, d, bright=0.6):
    t = t_(d)
    x = sum((bright ** (k - 1)) / k * np.sin(2 * np.pi * f * k * t + k) * np.exp(-t * (2.5 + 1.8 * k)) for k in range(1, 7))
    return x * np.minimum(1, t / 0.004)


def pad(freqs, d):
    t = t_(d); x = sum(np.sin(2 * np.pi * f * t) + 0.3 * np.sin(2 * np.pi * f * 2.003 * t) for f in freqs)
    return x * np.minimum(1, t / 0.4) * np.minimum(1, (d - t) / 0.5) / len(freqs)


def music_form(timing, anchor_t):
    """[(start_seconds, section)] sorted, non-decreasing."""
    sc = timing['scenes']
    if MUSIC_FORM:
        def at(v):
            if v == '@anchor':
                return anchor_t
            if isinstance(v, str):
                return next(s['start'] for s in sc if s['name'] == v)
            return float(v)
        return sorted((at(v), s) for v, s in MUSIC_FORM)
    inner = [s['start'] for s in sc if 0 < s['start'] < anchor_t]
    b = min(inner, key=lambda x: abs(x - anchor_t / 2)) if inner else anchor_t / 2
    d = max(anchor_t, sc[-2]['start']) if len(sc) >= 3 else anchor_t
    e = max(d, sc[-1]['start']) if len(sc) >= 2 else d
    return [(0.0, 'A'), (b, 'B'), (anchor_t, 'C'), (d, 'D'), (e, 'E')]


def music(timing, anchor_t):
    total, tail = timing['duration'], timing.get('tail', 3.0)
    form = music_form(timing, anchor_t)
    section = lambda t: [s for st, s in form if t >= st - 0.01][-1]
    beat = 60 / BPM; bar = 4 * beat
    start = anchor_t - round(anchor_t / bar) * bar
    while start < 0:
        start += bar
    final_t = total - tail - FINAL_CHORD_LEAD
    buf = np.zeros(int((total + 5) * SR))
    t, b = start, 0
    while t < total - 0.2:
        sec = section(t)
        ch = PROGRESSIONS[sec][b % len(PROGRESSIONS[sec])]
        notes = [hz(n, o) for n, o in CH[ch]]
        if t >= final_t:                                         # final chord rings out under the poster
            for f in notes + [notes[0] * 2]: mix_at(buf, pluck(f, 4.0, 0.5), t, 0.16)
            mix_at(buf, pad(notes, min(4.5, total - t + 1)), t, 0.10)
            mix_at(buf, bell(notes[0] * 4, 2.5), t, 0.06)
            break
        pattern = [0, 1, 2, 1] if sec in 'AB' else [0, 2, 1, 2, 0, 2, 1, 2]    # pizzicato, denser after the turn
        step = bar / len(pattern)
        for k, idx in enumerate(pattern):
            g = 0.10 if sec == 'A' else 0.12 if sec == 'B' else 0.13
            mix_at(buf, pluck(notes[idx] * (2 if sec in 'CDE' and k % 4 == 3 else 1), 0.9), t + k * step, g)
        mix_at(buf, pluck(notes[0] / 2, 1.8, 0.4), t, 0.16 if sec != 'A' else 0.1)          # bass
        if sec in 'CDE':
            mix_at(buf, pad(notes, bar), t, 0.05)
            melody = [notes[2] * 2, notes[1] * 2, notes[0] * 2, notes[1] * 2]
            for k in range(2): mix_at(buf, bell(melody[(b + k) % 4], 0.8), t + k * 2 * beat + beat, 0.035)
        if sec in 'BCD':                                            # soft brush shaker on 8ths
            for k in range(8):
                sh = bp(noise(0.05), 5000, 11000) * np.exp(-t_(0.05) * 70)
                mix_at(buf, sh, t + k * beat / 2, 0.025 if k % 2 else 0.04)
        t += bar; b += 1
    return buf[:int(total * SR)], form, start


def ebur128(path):
    """(integrated LUFS, true peak dBTP) by ffmpeg ebur128 — the same meter as qa_audio.py loud, 0.1 dB steps."""
    r = subprocess.run(['ffmpeg', '-hide_banner', '-nostats', '-i', str(path), '-af', 'ebur128=peak=true', '-f', 'null', '-'],
                       capture_output=True, text=True, encoding='utf-8', errors='replace').stderr
    tail = r[r.rfind('Summary:'):]
    li, tp = re.search(r'I:\s+(-?[\d.]+|-inf) LUFS', tail), re.search(r'Peak:\s+(-?[\d.]+|-inf) dBFS', tail)
    if not (li and tp):
        raise SystemExit(f'ffmpeg ebur128 gave no summary for {path}: ' + r.strip()[-600:])
    return float(li.group(1)), float(tp.group(1))


def loudnorm_stats(path, af='loudnorm=print_format=json', out=None):
    """Run ffmpeg loudnorm with print_format=json and return its stats; out = also write the result there (at SR)."""
    dest = ['-ar', str(SR), '-y', str(out)] if out else ['-f', 'null', '-']
    r = subprocess.run(['ffmpeg', '-hide_banner', '-i', str(path), '-af', af] + dest, capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f'ffmpeg loudnorm failed on {path}: ' + r.stderr.strip()[-600:])
    return json.loads(r.stderr[r.stderr.rindex('{'):r.stderr.rindex('}') + 1])


def main():
    global rng
    args = [a for a in sys.argv[1:]]
    pos, opt = [], {}
    while args:
        a = args.pop(0)
        if a in ('--music-only', '--stems', '--style-module'):
            if not args:
                raise SystemExit(f'{a} needs a value\n' + __doc__)
            opt[a] = args.pop(0)
        elif not a.startswith('--'):
            pos.append(a)
    if len(pos) < 4:
        raise SystemExit(__doc__)
    style = opt.get('--style-module')
    if style is None and (Path(__file__).resolve().parent / STYLE_MODULE).exists():
        style = str(Path(__file__).resolve().parent / STYLE_MODULE)
    if style and style.lower() != 'none':
        print(load_style(style))
    cues = json.load(open(pos[0], encoding='utf-8'))
    timing = json.load(open(pos[1], encoding='utf-8'))
    out = Path(pos[3])
    out.parent.mkdir(parents=True, exist_ok=True)
    total = timing['duration']
    n = int(total * SR)
    v = np.zeros(n)
    if pos[2].lower() != 'none':
        voice, vsr = sf.read(pos[2])
        voice = voice.mean(1) if voice.ndim > 1 else voice
        if vsr != SR:
            from scipy.signal import resample_poly
            voice = resample_poly(voice, SR, vsr)
        v[:min(n, len(voice))] = voice[:n]
    fx = np.zeros(n)
    skipped, repeats = {}, {}
    for c in cues:
        x = cue_sound(c, repeats)
        if x is None:
            if UNKNOWN_KIND == 'error':
                raise SystemExit(f"cue kind {c['k']!r} has no recipe in sfx_for() (t = {c['t']})")
            skipped[c['k']] = skipped.get(c['k'], 0) + 1
            continue
        boost = 1.0 if c['k'] in BOOST_EXEMPT else 1.8
        mix_at(fx, x, c['t'], SFX_GAIN.get(c['k'], 0.3) * c.get('g', 1) * boost)
    for k, cnt in skipped.items():
        print(f'WARNING: {cnt} cue(s) of kind {k!r} skipped: no recipe in sfx_for()')
    if SFX_VARY:                                                    # the music's noise does not depend on the cue sheet
        rng = np.random.default_rng(7)
    anchor = next((c['t'] for c in cues if c['k'] == ANCHOR_CUE), None)
    src = f'cue {ANCHOR_CUE!r}'
    if anchor is None and timing.get('turn'):
        anchor, src = timing['turn']['t'], 'timing.json turn'
    if anchor is None:
        anchor, src = total * 0.4, '40 % of the length'
    mu = np.zeros(n)
    if '--no-music' not in sys.argv:
        if STYLE is not None and callable(getattr(STYLE, 'music', None)):
            r = STYLE.music(timing, anchor, sys.modules[__name__])
            mu, form, mstart = r if isinstance(r, tuple) else (r, [], 0.0)
            src += '; music by the style module'
        else:
            mu, form, mstart = music(timing, anchor)
        mu = np.pad(mu, (0, max(0, n - len(mu))))[:n]
        print(f'music: {BPM} bpm, bar line on {anchor:.2f} s ({src}), starts {mstart:.2f} s; form ' + ', '.join(f'{s}@{t:.2f}' for t, s in form))
        if v.any():                                                 # duck the music under the voice (smoothed envelope)
            ve = np.abs(v); win = int(0.12 * SR)
            ve = np.convolve(ve, np.ones(win) / win, mode='same')
            duck = 1 - DUCK_DEPTH * np.clip(ve / (np.percentile(ve, 90) + 1e-9), 0, 1)
            mu *= np.convolve(duck, np.ones(win) / win, mode='same')
        if '--music-only' in opt:
            sf.write(opt['--music-only'], mu, SR)
    mix = v * MIX['voice'] + fx * MIX['sfx'] + mu * MIX['music']
    if '--stems' in opt:                                            # mono, mix scale, before post() and loudness
        sd = Path(opt['--stems']); sd.mkdir(parents=True, exist_ok=True)
        stems = {'fx': fx * MIX['sfx'], 'music': mu * MIX['music']} | ({'voice': v * MIX['voice']} if v.any() else {})
        for name, s in stems.items():
            sf.write(sd / f'{name}.wav', s, SR, subtype='FLOAT')
        print(f"stems: {', '.join(f'{k}.wav' for k in stems)} in {sd} (mono, mix scale before loudness)")
    if STYLE is not None and callable(getattr(STYLE, 'post', None)):
        parts = {'voice': v * MIX['voice'], 'fx': fx * MIX['sfx'], 'music': mu * MIX['music'], 'cues': cues, 'timing': timing}
        mix = np.asarray(STYLE.post(mix, sys.modules[__name__], parts), dtype=np.float64)
        mix = np.pad(mix, (0, max(0, n - len(mix))))[:n]
    fade = min(n, int(0.6 * SR))
    mix[n - fade:] *= np.linspace(1, 0, fade)                        # soft end
    raw = out.with_suffix('.raw.wav')
    st = np.stack([mix, mix], 1) * 0.5
    sf.write(raw, st, SR)
    TP = TRUE_PEAK_VOICE if v.any() else TRUE_PEAK                  # AAC lifts synthetic peaks more: -2.0 without a voice
    target = f'loudnorm=I={LOUDNESS_I}:TP={TP}:LRA={LRA}'
    js = loudnorm_stats(raw, target + ':print_format=json')
    # Without a voice: linear loudnorm needs room — measured true peak + gain <= TRUE_PEAK (and LRA <= its target), else
    # ffmpeg switches to its dynamic mode, which lands quieter on sharp hits over a quiet bed (-16.6 LUFS). So the peaks
    # are limited first, and the gain is taken from the ebur128 reading: loudnorm's own input_i reads 0.6 dB low on such
    # 10 s mixes (-15.87 vs -15.22; pyloudnorm -15.22). Mixes with a voice keep the old path (reference: dynamic, -15.06).
    lra = LRA
    if not v.any():
        for k in range(6):
            js['input_i'] = f'{ebur128(raw)[0]:.2f}'
            over = float(js['input_tp']) + LOUDNESS_I - float(js['input_i']) - (TP - LIMIT_HEADROOM)
            if k == 5 or not 0 < over < 60:                           # fits (or silence: -inf)
                break
            st = tp_limit(st, float(js['input_tp']) - over - 0.1)
            sf.write(raw, st, SR)
            js = loudnorm_stats(raw, target + ':print_format=json')
            print(f"limiter: peaks {over:.1f} dB down -> raw true peak {js['input_tp']} dBTP")
        lra = max(LRA, min(50, np.ceil(float(js['input_lra']) + 1)))
    af = (f"loudnorm=I={LOUDNESS_I}:TP={TP}:LRA={lra:g}:measured_I={js['input_i']}:measured_TP={js['input_tp']}"
          f":measured_LRA={js['input_lra']}:measured_thresh={js['input_thresh']}:offset={js['target_offset']}:linear=true")
    mode = loudnorm_stats(raw, af + ':print_format=json', out=out).get('normalization_type', '?')
    raw.unlink()
    li, tp = ebur128(out)                                             # measure what was written, as qa_audio.py loud does
    print(f"{out.name}: {total:.2f} s, {len(cues)} cues, voice: {'yes' if v.any() else 'none'}; "
          f"result {li} LUFS, true peak {tp} dBTP (target {LOUDNESS_I} / {TP}; loudnorm {mode})")
    if not -16.0 <= li <= -14.0 or tp > -1.0 or (mode != 'linear' and not v.any()):
        print('!' * 100)
        print(f"WARNING: {out.name}: {li} LUFS, true peak {tp} dBTP (methodology: -16..-14 LUFS, peak <= -1), loudnorm {mode}."
              " Look for a cue far louder than the rest (lower its g / SFX_GAIN) or long quiet stretches (raise MIX['music']).")
        print('!' * 100)


if __name__ == '__main__':
    main()
