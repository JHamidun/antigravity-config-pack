"""Sound recipes of the blueprint style («Чертёж»), checked by sound/synth.py BEFORE the template recipes.

Everything is synthesised (numpy), nothing is sampled. The plotter is three layers from the page's cue sheet:
  scratch  — the technical pen on paper while it is down: a thin hiss with fibre catches, level per drawing from the
             share of time the pen is down (cue['amp']), brightness from the pen speed (cue['spd']);
  motor    — the servo/stepper whine while the plotter moves at all: pitch follows the speed per drawing;
  pendown  — the solenoid «tk» when the pen touches down after a travel; ruler — a dry plastic click on construction lines.
Events: whoosh (the stamp comes down), stamp (the thud of the turn: sub drop + rubber/wood knock + paper slap),
peel (the stamp lifts off), light (the exposure lamp pass), blink (the drawing opens its eyes), swish (arm), tick.
Music (music()): a minimal tick-tock bed, tempo from the beats: bar = poster - turn = 2.583 s (92.9 bpm), bar lines on
the stamp and on the poster; cool A-minor drone before the turn, F(add9) after, C(add9) under the poster.
"""
import numpy as np

SR = 48000
_rng = [np.random.default_rng(11)]


def set_rng(r):
    _rng[0] = r


def rng():
    return _rng[0]


def t_(d):
    return np.arange(int(round(d * SR))) / SR


def noise(d):
    return rng().standard_normal(int(round(d * SR)))


def bp(x, lo, hi):
    X = np.fft.rfft(x); f = np.fft.rfftfreq(len(x), 1 / SR)
    X[(f < lo) | (f > hi)] = 0
    return np.fft.irfft(X, len(x))


def norm(x, peak=1.0):
    m = np.max(np.abs(x)) or 1
    return x / m * peak


def env_from(values, d, smooth=0.012):
    """Per-drawing values (12 per second) -> a smooth envelope of length d s."""
    n = int(round(d * SR))
    if not values:
        return np.zeros(n)
    centers = (np.arange(len(values)) + 0.5) / 12 * SR
    e = np.interp(np.arange(n), centers, np.asarray(values, float), left=values[0], right=values[-1])
    w = max(1, int(smooth * SR))
    return np.convolve(e, np.ones(w) / w, mode='same')


def scratch(c):
    d = float(c.get('d', 0.1)); n = int(round(d * SR))
    if n < 32:
        return None
    amp = env_from(c.get('amp', [1.0]), d)
    spd = env_from([min(1.4, max(0.35, s / 3200)) for s in c.get('spd', [2600])], d)
    hiss = bp(noise(d), 2200, 7800)
    grain = np.abs(bp(noise(d), 30, 160)); grain = 0.55 + 0.45 * grain / (grain.max() or 1)
    catches = np.zeros(n)
    k = rng().poisson(55 * d)
    for i in rng().integers(0, n, size=k):
        L = int(0.004 * SR); seg = rng().standard_normal(L) * np.exp(-np.arange(L) / (0.0012 * SR))
        catches[i:i + L] += seg[:max(0, min(L, n - i))] * 0.9
    lowbody = bp(noise(d), 500, 1800) * 0.35
    x = (hiss * (0.7 + 0.3 * spd) + bp(catches, 1500, 9000) + lowbody) * grain * amp
    fade = min(n // 4, int(0.012 * SR))
    if fade:
        x[:fade] *= np.linspace(0, 1, fade); x[-fade:] *= np.linspace(1, 0, fade)
    return norm(x, 0.5) * float(np.clip(np.mean(amp) * 1.4, 0.35, 1.0))


def motor(c):
    d = float(c.get('d', 0.1)); n = int(round(d * SR))
    if n < 64:
        return None
    sp = np.asarray(c.get('spd', [1000]), float)
    f = env_from(list(380 + 0.11 * np.clip(sp, 0, 9000)), d, smooth=0.03)
    lvl = env_from(list(np.clip(sp / 2600, 0, 1.6) ** 0.6), d, smooth=0.03)
    ph = 2 * np.pi * np.cumsum(f) / SR
    tone = np.sin(ph) + 0.45 * np.sin(2 * ph + 0.3) + 0.25 * np.sin(3 * ph + 1.1) + 0.12 * np.sin(5 * ph)
    steps = np.sign(np.sin(ph * 0.25)) * 0.08                    # stepper «ripple»
    hum = 0.35 * np.sin(2 * np.pi * 96 * t_(d)[:n])
    x = (tone * 0.5 + steps + hum + 0.15 * bp(noise(d), 300, 2500)) * lvl
    fade = min(n // 3, int(0.03 * SR))
    x[:fade] *= np.linspace(0, 1, fade); x[-fade:] *= np.linspace(1, 0, fade)
    return norm(x, 0.35)


def click(f, d=0.02, decay=260, body=0.0, fb=180):
    t = t_(d)
    x = np.sin(2 * np.pi * f * t) * np.exp(-t * decay) + 0.6 * bp(noise(d), 2000, 9500) * np.exp(-t * decay * 1.7)
    if body:
        x = x + body * np.sin(2 * np.pi * fb * t) * np.exp(-t * 70)
    return norm(x, 0.9)


def stamp():
    d = 0.9; t = t_(d)
    f = 58 - 16 * np.minimum(1, t / 0.25)
    sub = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 7.5)
    knock = (np.sin(2 * np.pi * 178 * t) + 0.6 * np.sin(2 * np.pi * 322 * t + 0.4) + 0.3 * np.sin(2 * np.pi * 547 * t)) * np.exp(-t * 32)
    slap = bp(noise(d), 60, 2600) * np.exp(-t * 48)
    rattle = (np.sin(2 * np.pi * 1130 * t) + 0.5 * np.sin(2 * np.pi * 2310 * t)) * np.exp(-t * 26) * 0.12
    x = 1.0 * sub + 0.55 * knock + 0.75 * slap + rattle
    x = np.tanh(1.6 * x / np.max(np.abs(x)))                     # soft clip: weight without a sharp peak
    x[:int(0.002 * SR)] *= np.linspace(0, 1, int(0.002 * SR))
    return norm(x, 0.95)


def whoosh(d=0.34, f0=180, f1=950):
    x = noise(d); out = np.zeros_like(x); seg = 1024
    for i in range(0, len(x), seg):
        k = i / len(x); fc = f0 + (f1 - f0) * k
        out[i:i + seg] = bp(x[i:i + seg], fc * 0.5, fc * 1.6)
    t = t_(d)[:len(out)]
    return norm(out * (t / d) ** 1.6 * np.minimum(1, (d - t) / 0.03), 0.6)


def peel():
    d = 0.09; t = t_(d)
    ss = (np.sin(2 * np.pi * 38 * t) > 0.2).astype(float)          # stick-slip
    x = bp(noise(d), 900, 4200) * (0.4 + 0.6 * ss) * np.exp(-t * 40)
    return norm(x, 0.6)


def light(c):
    d = float(c.get('d', 0.58)) + 0.25; t = t_(d); n = len(t)
    buzz = 0.5 * np.sin(2 * np.pi * 100 * t) + 0.25 * np.sin(2 * np.pi * 200 * t) + 0.12 * np.sign(np.sin(2 * np.pi * 100 * t))
    sw = noise(d); out = np.zeros(n); seg = 1024
    for i in range(0, n, seg):
        k = i / n; fc = 600 + 4400 * k
        out[i:i + seg] = bp(sw[i:i + seg], fc * 0.6, fc * 1.5)
    shimmer = np.sin(2 * np.pi * np.cumsum(880 + 880 * (t / d)) / SR) * 0.18
    e = np.minimum(1, t / 0.05) * np.minimum(1, (d - t) / 0.25)
    return norm((0.35 * buzz + out + shimmer) * e, 0.6)


def pop(f0=300, f1=950, d=0.1):
    t = t_(d); f = f0 + (f1 - f0) * (t / d) ** 0.6
    return norm(np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 28) * np.minimum(1, t / 0.004), 0.8)


def bell(f, d=1.0, partials=((1, 1), (2.01, 0.45), (3.02, 0.2), (4.1, 0.1))):
    t = t_(d)
    return norm(sum(a * np.sin(2 * np.pi * f * m * t) * np.exp(-t * (3 + 2 * m)) for m, a in partials) * np.minimum(1, t / 0.003), 0.7)


def swish():
    d = 0.2; x = noise(d); t = t_(d)[:len(x)]
    return norm(bp(x, 700, 2200) * np.sin(np.pi * t / d) ** 2, 0.5)


def recipe(kind, c):
    """-> signal or None (not a kind of this style)."""
    if kind == 'scratch': return scratch(c)
    if kind == 'motor': return motor(c)
    if kind == 'pendown': return click(1250, 0.03, 300, body=0.5, fb=150) * 0.8
    if kind == 'ruler': return click(3300, 0.025, 380, body=0.35, fb=720)
    if kind == 'whoosh': return whoosh()
    if kind == 'stamp': return stamp()
    if kind == 'peel': return peel()
    if kind == 'light': return light(c)
    if kind == 'blink':
        x = pop(); y = bell(2637, 0.5) * 0.35; out = np.zeros(max(len(x), len(y))); out[:len(x)] += x; out[:len(y)] += y
        return out
    if kind == 'swish': return swish()
    if kind == 'tick': return click(2600, 0.02, 420) * 0.7
    return None


# gains per kind (before the template's x1.8 boost for kinds outside BOOST_EXEMPT)
GAIN = {'scratch': 0.30, 'motor': 0.10, 'pendown': 0.16, 'ruler': 0.22, 'whoosh': 0.28, 'stamp': 0.95, 'peel': 0.22,
        'light': 0.30, 'blink': 0.30, 'swish': 0.16, 'tick': 0.12}
EXEMPT = {'stamp', 'motor', 'scratch'}


# ---------- music: tick-tock bed, bar lines on the stamp and the poster ----------
def _hz(name, octave):
    names = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']
    return 440.0 * 2 ** ((names.index(name) + 12 * (octave + 1) - 69) / 12)


def _pad(freqs, d, attack=0.5, release=0.8):
    t = t_(d)
    x = sum(np.sin(2 * np.pi * f * t) + 0.25 * np.sin(2 * np.pi * f * 2.003 * t + 0.7) + 0.12 * np.sin(2 * np.pi * f * 0.998 * t) for f in freqs)
    trem = 1 + 0.06 * np.sin(2 * np.pi * 0.7 * t)
    return x * trem * np.minimum(1, t / attack) * np.minimum(1, np.maximum(0, d - t) / release) / len(freqs)


def _woodblock(f, d=0.06):
    t = t_(d)
    return (np.sin(2 * np.pi * f * t) + 0.4 * np.sin(2 * np.pi * f * 2.71 * t)) * np.exp(-t * 85) * np.minimum(1, t / 0.0015)


def music(timing, anchor_t, mix_at):
    total = timing['duration']
    poster = total - timing.get('tail', 3.0)
    bar = poster - anchor_t                     # 2.583 s: the bar is the distance stamp -> poster
    beat = bar / 4
    buf = np.zeros(int((total + 3) * SR))
    # tick-tock on every beat (tick on the beat, tock on the off-beat), from the first beat >= 0.25 s
    k0 = int(np.ceil((0.25 - anchor_t) / beat))
    t = anchor_t + k0 * beat
    i = 0
    while t < total - 0.6:
        on_beat = round((t - anchor_t) / beat) % 2 == 0
        g = (0.050 if t < anchor_t else 0.062) * (1.0 if on_beat else 0.75)
        if t > poster + 1.5:
            g *= max(0.0, 1 - (t - poster - 1.5) / 1.2)
        mix_at(buf, _woodblock(1900 if on_beat else 1260), t, g)
        t += beat; i += 1
    # before the turn: a cool open drone (A2 E3 B3), very soft
    mix_at(buf, _pad([_hz('A', 2), _hz('E', 3), _hz('B', 3)], anchor_t + 0.4, attack=0.8, release=0.5), 0.0, 0.10)
    # after the stamp: warm F(add9), a soft low thump on each bar
    mix_at(buf, _pad([_hz('F', 2), _hz('C', 3), _hz('G', 3), _hz('A', 3)], bar + 0.5, attack=0.15, release=0.6), anchor_t, 0.12)
    for b in range(2):
        tb = anchor_t + b * bar
        th = t_(0.25)
        mix_at(buf, np.sin(2 * np.pi * (70 - 25 * th / 0.25) * th) * np.exp(-th * 14), tb, 0.10)
    # the poster: C(add9) rings out with a bell
    mix_at(buf, _pad([_hz('C', 3), _hz('G', 3), _hz('D', 4), _hz('E', 4)], total - poster + 0.2, attack=0.08, release=2.2), poster, 0.13)
    mix_at(buf, bell(_hz('C', 6), 2.4), poster, 0.07)
    mix_at(buf, bell(_hz('G', 5), 2.0), poster + 0.08, 0.045)
    form = [(0.0, 'A-drone'), (anchor_t, 'F-add9'), (poster, 'C-add9')]
    return buf[:int(total * SR)], form, anchor_t
