"""Ink-style sound kinds and a sparse koto + drone score; imported by sound/synth.py (project copy).

sfx_ink(kind, c) -> numpy array or None. Kinds: brush, brush_long, drop, key, enter, click (deep woodblock + taiko boom:
the turn), splash, suck, thump, dab, stamp (seal thunk), swish, erode (dry crackle). c = the cue dict ({t, k, g, v}):
v varies pitch / length so repeated strokes do not sound like one sample.
ink_music(timing, anchor) -> (buffer, form, start): koto notes on the story beats, a low drone from the turn,
a final chord under the poster.
"""
import numpy as np

SR = 48000
_rng = np.random.default_rng(11)


def t_(d):
    return np.arange(int(d * SR)) / SR


def noise(d):
    return _rng.standard_normal(int(d * SR))


def bp(x, lo, hi):
    X = np.fft.rfft(x); f = np.fft.rfftfreq(len(x), 1 / SR)
    X[(f < lo) | (f > hi)] = 0
    return np.fft.irfft(X, len(x))


def norm(x, peak=1.0):
    m = np.max(np.abs(x)) or 1
    return x / m * peak


def mix_at(buf, x, t, g):
    i = int(round(t * SR))
    if i >= len(buf) or i + len(x) <= 0:
        return
    j = min(len(buf), i + len(x))
    buf[max(0, i):j] += g * x[max(0, -i):j - i]


def var(c, k=0):
    """0..1 variation from the cue's v (stable)."""
    v = (c or {}).get('v', 0) + 17 * k
    return ((v * 0.6180339) % 1.0)


def brush(d=0.22, lo=500, hi=4800, seed=0.0):
    t = t_(d); x = bp(noise(d), lo, hi)
    env = np.minimum(1, t / 0.015) * (1 - t / d) ** 1.6 * (0.6 + 0.4 * np.sin(np.pi * t / d))
    grain = 0.55 + 0.45 * (_rng.random(len(x)) < 0.35)
    sweep = 0.75 + 0.25 * np.sin(2 * np.pi * (3 + 4 * seed) * t)       # the bristles drag unevenly
    return norm(x * env * grain * sweep, 0.5)


def drop(f0=1500, f1=480, d=0.12):
    t = t_(d); f = f1 + (f0 - f1) * np.exp(-t * 60)
    x = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 32) * np.minimum(1, t / 0.002)
    x += 0.25 * bp(noise(d), 2000, 8000) * np.exp(-t * 400)
    return norm(x, 0.7)


def click(f=2200, d=0.035, body=0.0):
    t = t_(d); x = np.sin(2 * np.pi * f * t) * np.exp(-t * 170) + 0.5 * bp(noise(d), 2000, 9000) * np.exp(-t * 320)
    if body:
        x += body * np.sin(2 * np.pi * 150 * t) * np.exp(-t * 70)
    return norm(x, 0.9)


def thud(f=85, d=0.25):
    t = t_(d)
    return norm(np.sin(2 * np.pi * f * t * (1 - 0.25 * t / d)) * np.exp(-t * 18) + 0.3 * bp(noise(d), 40, 400) * np.exp(-t * 35), 0.9)


def woodblock(f=235, d=0.45):
    """deep woodblock: two hollow modes + a sharp mallet transient."""
    t = t_(d)
    x = np.sin(2 * np.pi * f * t) * np.exp(-t * 22) + 0.6 * np.sin(2 * np.pi * f * 2.63 * t) * np.exp(-t * 34)
    x += 0.35 * np.sin(2 * np.pi * f * 4.1 * t) * np.exp(-t * 60)
    x += 0.5 * bp(noise(d), 1200, 5000) * np.exp(-t * 500)
    return norm(x * np.minimum(1, t / 0.0015), 0.95)


def koto(f, d=2.2, bright=0.55):
    """plucked koto-like string: stretched partials, upper ones die first, a small pitch drop after the pluck."""
    t = t_(d); bend = 1 + 0.006 * np.exp(-t * 18)
    x = sum((bright ** (k - 1)) / k * np.sin(2 * np.pi * f * k * (1 + 0.0015 * k * k) * np.cumsum(bend) / SR + k)
            * np.exp(-t * (1.6 + 1.5 * k)) for k in range(1, 8))
    pick =np.zeros_like(x); pn = bp(noise(0.015), 2500, 8000) * np.exp(-t_(0.015) * 300); pick[:len(pn)] = pn
    return x * np.minimum(1, t / 0.003) + 0.12 * pick


def sfx_ink(kind, c=None):
    if kind == 'brush':
        v = var(c); return brush(0.17 + 0.12 * v, 450 + 300 * v, 4200 + 1600 * var(c, 1), v)
    if kind == 'brush_long':
        d = 0.55; t = t_(d); x = np.zeros(len(t)); seg = 1024; n = noise(d)
        for i in range(0, len(n), seg):
            k = i / len(n); fc = 700 + 2600 * k
            x[i:i + seg] = bp(n[i:i + seg], fc * 0.5, fc * 1.7)
        env = np.minimum(1, t / 0.03) * (1 - t / d) ** 1.2
        grain = 0.5 + 0.5 * (_rng.random(len(x)) < 0.3)
        return norm(x * env * grain, 0.55)
    if kind == 'drop':
        v = var(c); return drop(1300 + 700 * v, 420 + 200 * v)
    if kind == 'key':
        v = var(c); out = np.zeros(int(0.08 * SR)); mix_at(out, click(1700 + 900 * v, 0.03, body=0.3), 0, 1.0)
        mix_at(out, click(3000 + 500 * v, 0.015), 0.018, 0.35); return out
    if kind == 'enter':
        out = np.zeros(int(0.25 * SR)); mix_at(out, click(1500, 0.04, body=0.9), 0, 1.0); mix_at(out, thud(120, 0.15), 0.004, 0.5)
        mix_at(out, click(2600, 0.02), 0.03, 0.4); return out
    if kind == 'click':                                     # THE TURN: deep woodblock knock + taiko-like boom
        out = np.zeros(int(1.4 * SR)); mix_at(out, woodblock(235), 0, 1.0); mix_at(out, thud(62, 1.1), 0, 0.9)
        return norm(out, 0.95)
    if kind == 'splash':
        d = 0.6; t = t_(d); out = norm(bp(noise(d), 120, 3200) * np.exp(-t * 9) * np.minimum(1, t / 0.004), 0.7)
        for k in range(14):
            mix_at(out, drop(900 + 1400 * _rng.random(), 350 + 300 * _rng.random(), 0.1), 0.02 + 0.5 * _rng.random() ** 1.5, 0.25 + 0.25 * _rng.random())
        return out
    if kind == 'suck':
        d = 0.42; t = t_(d); x = bp(noise(d), 300, 2600) * (t / d) ** 2.2
        out = np.zeros(int(0.6 * SR)); mix_at(out, norm(x, 0.5), 0, 1.0)
        tp = t_(0.12); plop = np.sin(2 * np.pi * np.cumsum(260 + 500 * np.exp(-tp * 40)) / SR) * np.exp(-tp * 30)
        mix_at(out, norm(plop, 0.7), d - 0.01, 0.9); return out
    if kind == 'thump':
        out = np.zeros(int(0.35 * SR)); mix_at(out, thud(92, 0.3), 0, 1.0); mix_at(out, bp(noise(0.05), 800, 4000) * np.exp(-t_(0.05) * 90), 0, 0.3); return out
    if kind == 'dab':
        v = var(c); d = 0.09; t = t_(d)
        out = norm(bp(noise(d), 700 + 400 * v, 3200) * np.exp(-t * 45) * np.minimum(1, t / 0.004), 0.5)
        mix_at(out, 0.3 * thud(160 + 60 * v, 0.06), 0, 1.0); return out
    if kind == 'stamp':                                     # the seal: heavy thunk + wood + paper slap + squish
        out = np.zeros(int(0.7 * SR)); mix_at(out, thud(68, 0.5), 0, 1.0); mix_at(out, woodblock(170, 0.25), 0.002, 0.45)
        mix_at(out, bp(noise(0.06), 900, 5000) * np.exp(-t_(0.06) * 70), 0, 0.5)
        mix_at(out, bp(noise(0.12), 300, 1500) * np.exp(-t_(0.12) * 30) * 0.4, 0.05, 1.0); return norm(out, 0.95)
    if kind == 'swish':
        d = 0.38; t = t_(d); x = np.zeros(len(t)); seg = 1024; n = noise(d)
        for i in range(0, len(n), seg):
            k = i / len(n); fc = 500 + 2000 * k
            x[i:i + seg] = bp(n[i:i + seg], fc * 0.6, fc * 1.6)
        return norm(x * np.sin(np.pi * t / d) ** 2, 0.45)
    if kind == 'erode':
        d = 0.4; t = t_(d); x = bp(noise(d), 2500, 9500) * (0.25 + 0.75 * (_rng.random(len(t)) < 0.06))
        return norm(x * np.sin(np.pi * t / d), 0.45)
    return None


SFX_GAIN_INK = {'brush': 0.32, 'brush_long': 0.4, 'drop': 0.35, 'key': 0.4, 'enter': 0.55, 'click': 0.95, 'splash': 0.75,
                'suck': 0.45, 'thump': 0.55, 'dab': 0.35, 'stamp': 0.9, 'swish': 0.3, 'erode': 0.35}
EXEMPT_INK = {'click', 'splash', 'stamp'}

NOTE = {n: i for i, n in enumerate(['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'])}


def hz(name):
    n, o = name[:-1], int(name[-1])
    return 440.0 * 2 ** ((NOTE[n] + 12 * (o + 1) - 69) / 12)


def ink_music(timing, anchor):
    """koto on the story beats (A minor pentatonic), a low drone from the turn, the final chord under the poster."""
    total = timing['duration']
    buf = np.zeros(int((total + 3) * SR))
    tick = lambda n: n / 12
    score = [(0.0, 'A3', 0.20), (tick(6), 'C4', 0.16), (tick(11), 'E4', 0.16), (tick(16), 'D4', 0.15), (tick(19), 'A3', 0.14),
             (tick(29), 'E3', 0.15), (tick(46), 'G3', 0.13),
             (tick(60), 'A3', 0.15), (tick(60) + 0.06, 'C4', 0.13), (tick(60) + 0.12, 'E4', 0.13),
             (tick(66), 'E4', 0.12), (tick(70), 'G4', 0.12), (tick(74), 'A4', 0.12), (tick(78), 'C5', 0.11)]
    for t, n, g in score:
        mix_at(buf, koto(hz(n), 2.4), t, g)
    final = anchor + 2.5 if anchor else total - 3.1                    # the seal (6.917) ~ turn 4.417 + 2.5
    for k, n in enumerate(['A2', 'E3', 'A3', 'C4', 'E4']):
        mix_at(buf, koto(hz(n), 3.6, 0.5), final + k * 0.045, 0.16)
    tb = t_(total - anchor + 0.1) if anchor else t_(0.1)
    if anchor:                                                          # drone: A1 + E2, slow swell, fades with the end
        dr = (np.sin(2 * np.pi * 55 * tb) + 0.6 * np.sin(2 * np.pi * 82.41 * tb + 0.3 * np.sin(2 * np.pi * 0.4 * tb))
              + 0.25 * np.sin(2 * np.pi * 110 * tb))
        env = np.minimum(1, tb / 0.6) * np.clip((total - anchor - tb) / 1.5, 0, 1)
        mix_at(buf, dr * env * 0.05, anchor, 1.0)
    return buf[:int(total * SR)], [(0.0, 'koto')], 0.0
