"""Ukiyo-e sound kinds for sound/synth.py (project copy imports this module and asks it first).

sfx_uk(kind, c, rng) -> numpy array (48 kHz mono) or None. c = the cue {t, k, g, p?, d?, v?, dt?, long?}; rng = the
numpy Generator synth.py has already seeded for this cue (every cue its own noise).
The score is part of the cue sheet: koto and shamisen notes are cues with a pitch p (Hz), placed on story events.

Kinds:
  koto      Karplus-Strong string (lfilter comb + averaging lowpass), pluck near the bridge, wooden body, a small pitch
            drop after the pluck (oshide); c.long = longer decay (final chord); c.dt = delay inside the cue (strum)
  shami     shamisen: brighter, shorter KS string + sawari buzz + the bachi striking the skin
  gliss     koto glissando up the in-scale (E F A B C) over 0.3 s — the wave
  taiko     big drum: membrane modes sweeping down, stick attack, hall tail — the turn
  click     the turn's anchor: hyoshigi KAN (big wooden clappers)
  hyoshigi  kizami clacks of the kabuki clappers speeding up into the turn (c.v = index)
  tsuke     kabuki tsuke: clappers on a board, «ba-tan» (two hits 26 ms apart) — the mie pose
  tok       wood block (c.p = pitch of the hollow mode)
  carve     a knife cut into the plaque: rasp + small tok
  baren     rubbing the back of the paper: band noise with circular strokes for c.d seconds
  paper     a paper slip laid down: flap + rustle
  swing     the plaque drops on its cord: whoosh down, cord creak, knock
  rumble    the sea draws back: low swelling noise for c.d seconds, ends at the turn
  wave      the Great Wave crashes: noise swell + body + low thump + hiss tail
  spray     drops falling: hissing fizz
  whoosh    the cartouche shrinks: soft air
  stamp     the seal: heavy thunk + wood + paper slap
  rin       a bowl bell under the poster, slow beating, decays through the last 3 s
Bursts of Karplus-Strong noise are low-passed at 7 kHz with a 4 ms ramp (pitfalls No 137: AAC lifts sharp peaks).
"""
import numpy as np
from scipy.signal import lfilter, butter, sosfilt, fftconvolve

SR = 48000


def t_(d):
    return np.arange(int(d * SR)) / SR


def bp(x, lo, hi, order=4):
    lo = max(lo, 10); hi = min(hi, SR / 2 - 100)
    return sosfilt(butter(order, [lo, hi], btype='band', fs=SR, output='sos'), x)


def lp(x, hi, order=4):
    return sosfilt(butter(order, min(hi, SR / 2 - 100), btype='low', fs=SR, output='sos'), x)


def hp(x, lo, order=4):
    return sosfilt(butter(order, lo, btype='high', fs=SR, output='sos'), x)


def norm(x, peak=1.0):
    m = np.max(np.abs(x)) or 1
    return x / m * peak


def mix_at(buf, x, t, g=1.0):
    i = int(round(t * SR))
    if i >= len(buf) or i + len(x) <= 0:
        return
    j = min(len(buf), i + len(x))
    buf[max(0, i):j] += g * x[max(0, -i):j - i]


def ks(f, d, rng, decay=0.997, bright=0.5, pick=0.13, bend=0.0):
    """Karplus-Strong: excitation = soft noise burst (7 kHz LP, 4 ms ramp), plucked at `pick` of the string length
    (comb), then the loop y[n] = x[n] + decay * (y[n-N] + y[n-N-1]) / 2. bend: pitch drop (share) after the pluck
    is faked by reading the output slightly faster at the start."""
    N = max(2, int(round(SR / f - 0.5)))
    n = int(d * SR)
    ex = rng.standard_normal(N * 2)
    ex = lp(ex, 2500 + 4500 * bright)
    ex *= np.minimum(1, np.arange(len(ex)) / (0.004 * SR))
    P = max(1, int(N * pick)); ex[P:] -= ex[:-P] * 0.9                     # pluck position comb
    x = np.zeros(n); x[:len(ex)] = ex[:n]
    a = np.zeros(N + 2); a[0] = 1; a[N] = -decay * 0.5; a[N + 1] = -decay * 0.5
    y = lfilter([1.0], a, x)
    if bend:
        tt = t_(d)[:n]
        warp = np.cumsum(1 + bend * np.exp(-tt * 14)) - 1
        y = np.interp(np.clip(warp, 0, n - 1), np.arange(n), y)
    return y


def body(x, f0=180, q=4.0, g=0.35):
    """a wooden body resonance added to a string"""
    return x + g * bp(x, f0 / (1 + 1 / q), f0 * (1 + 1 / q), 2)


def koto(f, rng, long=False):
    d = 4.2 if long else 2.6
    y = ks(f, d, rng, decay=0.9985 if long else 0.9975, bright=0.62, pick=0.11, bend=0.006)
    y = body(y, 210, 3, 0.4)
    tt = t_(d)[:len(y)]
    y *= np.minimum(1, (d - tt) / 0.4)                                      # no click at the end
    return norm(y, 0.8)


def shami(f, rng):
    d = 1.5
    y = ks(f, d, rng, decay=0.993, bright=0.85, pick=0.07)
    tt = t_(d)[:len(y)]
    saw = hp(np.tanh(6 * y) - np.tanh(2 * y), 900) * np.exp(-tt * 4.5)     # sawari: the string buzzes on the neck
    skin = bp(rng.standard_normal(len(y)), 600, 3800) * np.exp(-tt * 70) + 0.8 * np.sin(2 * np.pi * 160 * tt) * np.exp(-tt * 45)
    y = norm(y, 0.75) + 0.28 * norm(saw, 1) + 0.35 * norm(skin, 1) * np.minimum(1, tt / 0.002)
    y *= np.minimum(1, (d - tt) / 0.3)
    return norm(y, 0.85)


def wood(f, d, rng, ratio=2.42, damp=26.0, click=0.5):
    tt = t_(d)
    x = np.sin(2 * np.pi * f * tt) * np.exp(-tt * damp) + 0.55 * np.sin(2 * np.pi * f * ratio * tt) * np.exp(-tt * damp * 1.7)
    x += 0.3 * np.sin(2 * np.pi * f * 4.1 * tt) * np.exp(-tt * damp * 2.6)
    x += click * lp(rng.standard_normal(len(tt)), 6000) * np.exp(-tt * 600)
    return x * np.minimum(1, tt / 0.0012)


def clap(rng, f=(1850, 2920, 4150), d=0.18, damp=55.0):
    """two hardwood bars struck together: a bright crack of inharmonic modes"""
    tt = t_(d)
    x = sum(np.sin(2 * np.pi * fi * tt + i) * np.exp(-tt * damp * (1 + 0.35 * i)) / (1 + 0.4 * i) for i, fi in enumerate(f))
    x += 0.9 * bp(rng.standard_normal(len(tt)), 1500, 7000) * np.exp(-tt * 320)
    return x * np.minimum(1, tt / 0.0008)


def room(x, rng, rt=0.6, wet=0.22):
    """a cheap hall: convolution with exponentially decaying noise"""
    ir = rng.standard_normal(int(rt * SR)) * np.exp(-np.arange(int(rt * SR)) / SR * 6.9 / rt)
    ir = lp(ir, 5000) * 0.02
    out = fftconvolve(x, ir)[:len(x) + len(ir) // 2]
    y = np.zeros(len(out)); y[:len(x)] += x
    return y + wet * out / (np.max(np.abs(out)) or 1) * np.max(np.abs(x))


IN_SCALE = [164.81, 174.61, 220.0, 246.94, 261.63, 329.63, 349.23, 440.0, 493.88, 523.25, 659.26]


def sfx_uk(kind, c, rng):
    c = c or {}
    dt = float(c.get('dt', 0) or 0)
    x = _sfx(kind, c, rng)
    if x is None or not dt:
        return x
    return np.concatenate([np.zeros(int(dt * SR)), x])


def _sfx(kind, c, rng):
    v = float(c.get('v', 0) or 0)
    if kind == 'koto':
        return koto(float(c.get('p', 440)), rng, bool(c.get('long')))
    if kind == 'shami':
        return shami(float(c.get('p', 220)), rng)
    if kind == 'gliss':
        out = np.zeros(int(2.4 * SR))
        tt = t_(2.6)
        for i, f in enumerate(IN_SCALE):                                    # short-lived notes: the gliss must not mask
            mix_at(out, koto(f, rng) * np.exp(-tt * 2.2) * (0.55 + 0.45 * i / len(IN_SCALE)), i * 0.028, 0.5)   # the next beat
        return norm(out, 0.85)
    if kind == 'taiko':
        d = 1.9; tt = t_(d)
        f = 58 + 40 * np.exp(-tt * 9)                                           # membrane pitch drops after the hit
        ph = 2 * np.pi * np.cumsum(f) / SR
        x = np.sin(ph) * np.exp(-tt * 2.6) + 0.45 * np.sin(1.59 * ph + 1) * np.exp(-tt * 5) + 0.25 * np.sin(2.14 * ph + 2) * np.exp(-tt * 8)
        x += 0.5 * lp(rng.standard_normal(len(tt)), 1800) * np.exp(-tt * 55)    # the stick on the skin
        x *= np.minimum(1, tt / 0.003)
        return norm(room(x, rng, 1.2, 0.3), 0.98)
    if kind == 'click':                                                         # hyoshigi KAN on the turn
        x = clap(rng, (1650, 2700, 3900), 0.35, 30.0)
        return norm(room(x, rng, 0.9, 0.35), 0.9)
    if kind == 'hyoshigi':
        x = clap(rng, (1850 + 60 * v, 2920 + 80 * v, 4150), 0.2, 52.0)
        return norm(room(x, rng, 0.5, 0.2), 0.85)
    if kind == 'tsuke':
        out = np.zeros(int(0.5 * SR))
        for k, dd in enumerate([0.0, 0.026]):
            tt = t_(0.3)
            board = np.sin(2 * np.pi * 240 * tt) * np.exp(-tt * 34) + 0.5 * np.sin(2 * np.pi * 610 * tt) * np.exp(-tt * 50)
            mix_at(out, clap(rng, (2100, 3300, 4600), 0.3, 60.0) * 0.8 + board * 0.9, dd, 1.0 if k else 0.7)
        return norm(room(out, rng, 0.6, 0.25), 0.9)
    if kind == 'tok':
        return norm(wood(float(c.get('p', 480)), 0.25, rng), 0.85)
    if kind == 'carve':
        d = 0.12; tt = t_(d)
        rasp = bp(rng.standard_normal(len(tt)), 2200, 7000) * (0.6 + 0.4 * np.sin(2 * np.pi * 180 * tt)) * np.exp(-tt * 38)
        x = 0.55 * rasp * np.minimum(1, tt / 0.003)
        mix_at(x, wood(720 + 90 * ((v * 7) % 5), 0.1, rng, 2.6, 40, 0.7), 0.0, 1.0)
        return norm(x, 0.8)
    if kind == 'baren':
        d = max(0.15, float(c.get('d', 0.6))); tt = t_(d)
        n = bp(rng.standard_normal(len(tt)), 280, 3200)
        circ = 0.55 + 0.45 * np.abs(np.sin(2 * np.pi * (5.2 + 0.6 * (v % 3)) * tt + v))   # circular strokes
        env = np.minimum(1, tt / 0.05) * np.minimum(1, (d - tt) / 0.08)
        grain = 0.75 + 0.25 * (rng.random(len(tt)) < 0.3)
        return norm(n * circ * env * grain, 0.5)
    if kind == 'paper':
        d = 0.28; tt = t_(d)
        flap = lp(rng.standard_normal(len(tt)), 2600) * np.exp(-tt * 26) * np.minimum(1, tt / 0.004)
        rustle = bp(rng.standard_normal(len(tt)), 1500, 7000) * np.exp(-tt * 14) * (rng.random(len(tt)) < 0.18)
        return norm(flap + 0.4 * rustle + 0.5 * np.sin(2 * np.pi * 110 * tt) * np.exp(-tt * 30), 0.7)
    if kind == 'swing':
        d = 0.5; tt = t_(d)
        air = bp(rng.standard_normal(len(tt)), 300, 1800) * np.sin(np.pi * np.minimum(1, tt / 0.22)) ** 2 * (tt < 0.22)
        creak = np.sin(2 * np.pi * np.cumsum(520 + 160 * np.sin(2 * np.pi * 9 * tt)) / SR) * np.exp(-((tt - 0.25) / 0.06) ** 2) * 0.25
        x = 0.6 * norm(air, 1) + creak
        mix_at(x, wood(330, 0.25, rng), 0.17, 0.9)
        return norm(x, 0.75)
    if kind == 'rumble':
        d = max(0.2, float(c.get('d', 0.33))); tt = t_(d + 0.05)
        x = lp(rng.standard_normal(len(tt)), 260) * (tt / (d + 0.05)) ** 1.6
        x += 0.5 * bp(rng.standard_normal(len(tt)), 300, 1200) * (tt / (d + 0.05)) ** 2.5
        return norm(x, 0.7)
    if kind == 'wave':
        d = 2.2; tt = t_(d)
        crash = bp(rng.standard_normal(len(tt)), 140, 6500) * np.minimum(1, tt / 0.03) * np.exp(-tt * 3.6)
        hiss = hp(rng.standard_normal(len(tt)), 3500) * np.exp(-tt * 2.6) * 0.4
        thump = np.sin(2 * np.pi * (52 + 30 * np.exp(-tt * 8)) * tt) * np.exp(-tt * 4)
        return norm(crash + hiss + 0.7 * thump, 0.9)
    if kind == 'spray':
        d = 1.2; tt = t_(d)
        fizz = hp(rng.standard_normal(len(tt)), 4200) * (rng.random(len(tt)) < 0.35) * np.exp(-tt * 3.2)
        return norm(fizz * np.minimum(1, tt / 0.02), 0.5)
    if kind == 'whoosh':
        d = 0.42; tt = t_(d)
        x = bp(rng.standard_normal(len(tt)), 250, 2400) * np.sin(np.pi * tt / d) ** 2
        return norm(x, 0.5)
    if kind == 'stamp':
        d = 0.7; tt = t_(d)
        thud = np.sin(2 * np.pi * (70 + 30 * np.exp(-tt * 20)) * tt) * np.exp(-tt * 9)
        x = thud + 0.45 * wood(175, d, rng, 2.3, 30, 0.6) + 0.5 * lp(rng.standard_normal(len(tt)), 4500) * np.exp(-tt * 60)
        return norm(x * np.minimum(1, tt / 0.002), 0.95)
    if kind == 'rin':
        d = 3.6; tt = t_(d); f = 1180.0
        x = sum(a * np.sin(2 * np.pi * f * m * tt + i) * np.exp(-tt * (0.9 + 0.8 * i)) for i, (m, a) in enumerate([(1, 1), (1.004, 0.7), (2.71, 0.35), (5.12, 0.15)]))
        x += 0.25 * lp(rng.standard_normal(len(tt)), 5000) * np.exp(-tt * 300)
        x *= np.minimum(1, tt / 0.003) * np.minimum(1, (d - tt) / 0.5)
        return norm(x, 0.6)
    return None


SFX_GAIN_UK = {'koto': 0.36, 'shami': 0.34, 'gliss': 0.3, 'taiko': 1.0, 'click': 0.55, 'hyoshigi': 0.5, 'tsuke': 0.55,
               'tok': 0.55, 'carve': 0.4, 'baren': 0.26, 'paper': 0.55, 'swing': 0.34, 'rumble': 0.4, 'wave': 0.72,
               'spray': 0.24, 'whoosh': 0.24, 'stamp': 0.62, 'rin': 0.26}
EXEMPT_UK = {'taiko', 'click', 'wave', 'stamp'}
