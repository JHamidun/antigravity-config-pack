"""«Мульт 1930-х» sound: cue recipes, a honky-tonk stride-piano score and the optical-track treatment; imported by
sound/synth.py (project copy) — its recipes are checked before the template ones, its music replaces the template's.

sfx_rh(kind, c) -> numpy array or None. Kinds: iris (soft whoosh), slide_down / whistle_up (slide whistle), pop (cork),
key (typewriter key, c['v'] varies it), ding (typewriter bell), zip (carriage return ratchet), click (THE TURN: cymbal crash
+ boom; also the music's anchor), rip (card torn), tok_lo / tok_hi (woodblock), plink (laurel back on the head: glock +
tick), tada (woodblock + choked cymbal).
music_rh(timing, anchor) -> (buffer, form, start): stride piano on the drawing grid of rh/scenes.js — quarter beats on
drawings 5 + 8k (90 bpm), 2/4 bars on 5 + 16k, so the turn (drawing 53) is a bar line; glissando pickup from 0 s,
LH oom-pah on eighths, syncopated RH; G7 tremolo stop-time before the turn, break after the crash, hits on the title
landings (drawings 69, 73, 77, 81) and the final C chord on drawing 85 under the static poster.
era(x) -> the mix through a 1930s optical track: band 80 Hz – 7 kHz, a touch of saturation, crackle, pops and hiss.
"""
import numpy as np

SR = 48000
_rng = np.random.default_rng(1930)
D = lambda n: n / 12.0                                   # time of drawing n (12 drawings/s)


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


def env_ar(n, a=0.004, r=0.03):
    t = np.arange(n) / SR; d = n / SR
    return np.minimum(1, t / max(a, 1e-4)) * np.clip((d - t) / max(r, 1e-4), 0, 1)


# ---------------------------------------------------------------- instruments
def slide(f0, f1, d, vib=6.0, breath=0.18):
    """slide whistle: an exponential glide, a little vibrato, breath noise around the tone"""
    t = t_(d)
    f = f0 * (f1 / f0) ** (t / d) * (1 + 0.012 * np.sin(2 * np.pi * vib * t))
    ph = 2 * np.pi * np.cumsum(f) / SR
    tone = np.sin(ph) + 0.22 * np.sin(2 * ph) + 0.06 * np.sin(3 * ph)
    br = bp(noise(d), 600, 5000) * breath
    return norm((tone + br) * env_ar(len(t), 0.02, 0.07), 0.8)


def woodblock(f=700, d=0.16, click_amt=0.5):
    t = t_(d)
    x = np.sin(2 * np.pi * f * t) * np.exp(-t * 38) + 0.45 * np.sin(2 * np.pi * f * 2.76 * t) * np.exp(-t * 70)
    x += 0.2 * np.sin(2 * np.pi * f * 5.4 * t) * np.exp(-t * 110)
    x += click_amt * bp(noise(d), 2000, 9000) * np.exp(-t * 600)
    return norm(x * np.minimum(1, t / 0.0006), 0.9)


def cymbal(d=1.6, bright=1.0, choke=None):
    """crash: noise through a bank of inharmonic resonances + a noise wash; decay ~d; choke = cut after that many s"""
    t = t_(d)
    wash = bp(noise(d), 2500, 11000 * bright) * np.exp(-t * (2.4 / d * 2.2))
    ring = sum(np.sin(2 * np.pi * f * t + p) * np.exp(-t * (3.0 + i * 0.4))
               for i, (f, p) in enumerate(zip([523, 1187, 1609, 2290, 3104, 3911, 4688, 5530], _rng.random(8) * 6.28)))
    x = 0.85 * wash + 0.12 * ring
    x *= np.minimum(1, t / 0.0015)
    if choke:
        x *= np.clip((choke + 0.04 - t) / 0.04, 0, 1)
    return norm(x, 0.85)


def boom(f=58, d=0.5):
    t = t_(d)
    return norm(np.sin(2 * np.pi * f * t * (1 - 0.25 * t / d)) * np.exp(-t * 7) + 0.3 * bp(noise(d), 40, 300) * np.exp(-t * 14), 0.9)


def bell(f, d=1.0, partials=((1, 1), (2.01, 0.5), (2.76, 0.32), (4.1, 0.14), (5.43, 0.08))):
    t = t_(d)
    return norm(sum(a * np.sin(2 * np.pi * f * m * t) * np.exp(-t * (2.6 + 2.2 * m)) for m, a in partials) * np.minimum(1, t / 0.002), 0.7)


# honky-tonk upright: inharmonic partials, two-stage decay, a hammer knock, two strings 6 cents apart (the beating)
NOTE = {n: i for i, n in enumerate(['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'])}


def hz(name):
    n, o = name[:-1], int(name[-1])
    return 440.0 * 2 ** ((NOTE[n] + 12 * (o + 1) - 69) / 12)


_piano_cache = {}


def piano(f, d=1.4, vel=1.0):
    key = (round(f, 3), round(d, 3))
    if key not in _piano_cache:
        t = t_(d)
        B = 0.0004 * (f / 261.6) ** 0.6
        x = np.zeros(len(t))
        for cents in (-6, 6):
            fs = f * 2 ** (cents / 1200)
            for k in range(1, 14):
                fk = k * fs * np.sqrt(1 + B * k * k)
                if fk > 8000:
                    break
                a = (1 / k ** 1.2) * (0.78 ** (k - 1)) * (1.2 if k == 2 else 1)
                dec = 1.2 + 0.55 * k + f / 520
                x += a * np.sin(2 * np.pi * fk * t + k * 0.7 + cents) * (0.6 * np.exp(-t * dec * 2.2) + 0.4 * np.exp(-t * dec * 0.32))
        x += 0.18 * bp(np.random.default_rng(int(f)).standard_normal(len(t)), 900, 5000) * np.exp(-t * 260)   # hammer
        x *= np.minimum(1, t / 0.0015) * np.clip((d - t) / 0.08, 0, 1)
        _piano_cache[key] = x / (np.max(np.abs(x)) or 1)
    return _piano_cache[key] * vel


CHORD = {'C': ['E3', 'G3', 'C4'], 'C/hi': ['G3', 'C4', 'E4'], 'A7': ['C#4', 'E3', 'G3'], 'D7': ['F#3', 'A3', 'C4'],
         'G7': ['F3', 'G3', 'B3'], 'F': ['F3', 'A3', 'C4']}
BASS = {'C': ('C2', 'G2'), 'A7': ('A1', 'E2'), 'D7': ('D2', 'A2'), 'G7': ('G1', 'D2'), 'F': ('F2', 'C3')}


def music_rh(timing, anchor=None):
    total = timing['duration']
    buf = np.zeros(int((total + 4) * SR))

    def play(n, t, d=1.2, g=0.1):
        mix_at(buf, piano(hz(n), d), t, g)

    def lh(bar0, chords):
        """oom-pah on eighths through one 2/4 bar starting at drawing bar0; chords = per half bar"""
        for e in range(4):                                     # eighth e at drawing bar0 + 4e
            ch = chords[e // 2]
            t = D(bar0 + 4 * e)
            if e % 2 == 0:
                lo = BASS[ch][0 if e == 0 else 1]
                play(lo, t, 0.9, 0.16); play(lo[:-1] + str(int(lo[-1]) + 1), t, 0.9, 0.09)   # octave bass
            else:
                for n in CHORD[ch]:
                    play(n, t, 0.45, 0.075)

    def rh(bar0, notes, g=0.11):
        """syncopated right hand: (slot 0..7 in sixteenths, note, length in slots)"""
        for slot, n, ln in notes:
            for m in (n if isinstance(n, (list, tuple)) else [n]):
                play(m, D(bar0 + 2 * slot), 0.25 + 0.16 * ln, g)

    # pickup: a glissando up the white keys into the first bar line (drawing 5)
    gl = ['C4', 'D4', 'E4', 'F4', 'G4', 'A4', 'B4', 'C5', 'D5', 'E5', 'F5', 'G5', 'A5', 'B5']
    for i, n in enumerate(gl):
        play(n, 0.03 + i * (D(5) - 0.06) / len(gl), 0.35, 0.05 + 0.004 * i)
    # bar 1 (drawings 5-21): C
    lh(5, ['C', 'C'])
    rh(5, [(0, ['G4', 'C5', 'E5'], 2), (1, 'G5', 2), (3, 'E5', 1), (4, 'C6', 2), (6, 'G5', 1), (7, 'E5', 1)])
    # bar 2 (21-37): C -> A7
    lh(21, ['C', 'A7'])
    rh(21, [(0, 'D5', 1), (1, 'E5', 2), (3, 'G5', 1), (4, 'A5', 2), (6, 'G5', 1), (7, 'E5', 1)])
    # bar 3 (37-53): D7 -> G7, then the stop-time tremolo (drawing 49 on) into the crash
    lh(37, ['D7', 'G7'])
    rh(37, [(0, 'F#5', 1), (1, 'A5', 2), (3, 'C6', 1), (4, 'B5', 1), (5, 'D6', 1)])
    trem = ['G4', 'B4', 'D5', 'F5']
    n_tr = 16
    for i in range(n_tr):                                      # 32nds crescendo, drawings 49-52; a breath of silence before the crash
        t = D(49) + i * (D(52) - D(49)) / n_tr
        play(trem[i % 4], t, 0.12, 0.035 + 0.045 * i / n_tr)
        if i % 2 == 0:
            play('G2', t, 0.2, 0.035 + 0.045 * i / n_tr)
    # bar 4 (53-69): THE TURN — a big C chord, a break for the whistle and the woodblock, the stride comes back on beat 2
    for i, n in enumerate(['C2', 'C3', 'G3', 'C4', 'E4', 'G4', 'C5', 'E5', 'C6']):
        play(n, D(53) + 0.004 * i, 0.9, 0.085)
    for e in (2, 3):                                           # beat 2: oom-pah (drawings 61, 65)
        t = D(53 + 4 * e)
        if e == 2:
            play('G2', t, 0.9, 0.16); play('G3', t, 0.9, 0.09)
        else:
            for n in CHORD['C']:
                play(n, t, 0.45, 0.075)
    rh(53, [(4, 'E5', 1), (5, 'G5', 1), (6, 'C6', 1), (7, 'E6', 1)], 0.1)
    # bar 5 (69-85): F -> G7, accents on the landings 69 «Мульт», 73 «1930-х», 77 plaque, 81 final pose
    lh(69, ['F', 'G7'])
    rh(69, [(0, ['C5', 'F5', 'A5'], 2), (2, ['F5', 'A5', 'C6'], 2), (4, ['F5', 'G5', 'B5'], 2), (6, ['G5', 'B5', 'D6'], 2)], 0.1)
    # drawing 85: the final C chord, rolled from the bass, rings under the poster
    fin = ['C2', 'G2', 'C3', 'E4', 'G4', 'C5', 'E5', 'G5', 'C6']
    for i, n in enumerate(fin):
        play(n, D(85) + 0.012 * i, 2.9, 0.09)
    # the piano steps back while the typewriter talks (2.75-4.0 s) and climbs back with the tremolo into the turn
    tt = np.arange(len(buf)) / SR
    buf *= 1 - 0.45 * np.clip((tt - 2.6) / 0.15, 0, 1) * np.clip((4.3 - tt) / 0.3, 0, 1)
    out = buf[:int(total * SR)]
    form = [(0.0, 'pickup'), (D(5), 'A C'), (D(21), 'A C-A7'), (D(37), 'A D7-G7'), (D(49), 'tremolo'), (D(53), 'turn C'),
            (D(69), 'F-G7 hits'), (D(85), 'final C')]
    return out, form, D(5)


# ---------------------------------------------------------------- cue recipes
def var(c, k=0):
    v = (c or {}).get('v', 0) + 17 * k
    return (v * 0.6180339) % 1.0


def sfx_rh(kind, c=None):
    c = c or {}
    if kind == 'iris':
        d = 0.42; x = noise(d); out = np.zeros_like(x); seg = 1024
        for i in range(0, len(x), seg):
            fc = 300 + 1800 * i / len(x)
            out[i:i + seg] = bp(x[i:i + seg], fc * 0.6, fc * 1.6)
        return norm(out * np.sin(np.pi * t_(d)[:len(out)] / d) ** 2, 0.5)
    if kind == 'slide_down':
        return slide(1500, 380, 0.4)
    if kind == 'whistle_up':
        return slide(430, 1700, 0.2)                          # up while he stretches, gone before he lands
    if kind == 'pop':
        t = t_(0.1); f = 320 + 900 * (t / 0.1) ** 0.5
        x = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 34) * np.minimum(1, t / 0.002)
        x += 0.35 * bp(noise(0.1), 800, 6000) * np.exp(-t * 220)
        return norm(x, 0.85)
    if kind == 'key':                                         # typewriter: type bar on the platen + body + a little ring
        v = var(c); d = 0.12; t = t_(d)
        x = 0.7 * bp(noise(d), 2400 + 900 * v, 6500) * np.exp(-t * 420)
        x += 0.8 * np.sin(2 * np.pi * (215 + 50 * v) * t) * np.exp(-t * 60)
        x += 0.25 * np.sin(2 * np.pi * (1900 + 400 * v) * t) * np.exp(-t * 90)
        return norm(x * np.minimum(1, t / 0.0005), 0.9)
    if kind == 'ding':
        return bell(2349, 1.3, ((1, 1), (2.32, 0.4), (3.98, 0.2), (5.2, 0.1)))
    if kind == 'zip':                                         # carriage return: a quick ratchet, over before the crash
        d = 0.17; out = np.zeros(int(d * SR))
        ts = np.cumsum(np.linspace(0.016, 0.008, 10)); ts = (ts - ts[0]) / (ts[-1] - ts[0]) * 0.09
        for i, t0 in enumerate(ts):
            mix_at(out, woodblock(2400 + 40 * i, 0.03, 0.8), t0, 0.62 - 0.045 * i)   # the ratchet runs out: softer at the end
        sw = bp(noise(0.11), 900, 3500) * np.sin(np.pi * t_(0.11) / 0.11) ** 2 * 0.3
        mix_at(out, sw, 0, 1)
        return norm(out, 0.85)
    if kind == 'click':                                       # THE TURN: crash + boom
        out = np.zeros(int(1.8 * SR))
        mix_at(out, cymbal(0.9), 0, 0.8)
        mix_at(out, boom(58, 0.55), 0, 0.9)
        mix_at(out, bp(noise(0.06), 200, 3000) * np.exp(-t_(0.06) * 60), 0, 0.5)
        return norm(out, 0.95)
    if kind == 'rip':
        d = 0.24; t = t_(d); x = bp(noise(d), 700, 5200)
        rough = (np.abs(bp(noise(d), 20, 90)) * 3).clip(0, 1.5)
        return norm(x * rough * np.minimum(1, t / 0.01) * np.exp(-t * 7), 0.55)
    if kind == 'bonk':                                        # the hero lands: woodblock + a low thump
        t = t_(0.22); th = np.sin(2 * np.pi * 105 * t * (1 - 0.3 * t / 0.22)) * np.exp(-t * 26)
        out = np.zeros(len(t)); mix_at(out, woodblock(560, 0.16), 0, 0.8); mix_at(out, th, 0, 0.9)
        return norm(out, 0.95)
    if kind == 'tok_lo':
        return woodblock(640, 0.16)
    if kind == 'tok_hi':
        return woodblock(980, 0.14)
    if kind == 'plink':
        out = np.zeros(int(0.9 * SR)); mix_at(out, bell(1568, 0.8), 0, 0.8); mix_at(out, woodblock(1400, 0.06, 0.6), 0, 0.5)
        return norm(out, 0.8)
    if kind == 'tada':
        out = np.zeros(int(0.5 * SR)); mix_at(out, woodblock(820, 0.14), 0, 0.8); mix_at(out, cymbal(0.5, 0.9, choke=0.22), 0, 0.6)
        return norm(out, 0.9)
    return None


SFX_GAIN_RH = {'iris': 0.22, 'slide_down': 0.22, 'whistle_up': 0.32, 'pop': 0.5, 'key': 0.5, 'ding': 0.4, 'zip': 0.55,
               'click': 0.78, 'rip': 0.25, 'bonk': 0.75, 'tok_lo': 0.62, 'tok_hi': 0.5, 'plink': 0.3, 'tada': 0.45}
EXEMPT_RH = {'click'}


# ---------------------------------------------------------------- the optical track
def era(x, seed=33):
    """1930s optical soundtrack: band 80 Hz – 7 kHz (2nd order each side), soft saturation, surface crackle + pops + hiss.
    x: mono float array at SR. The crackle is seeded: the same mix every run."""
    from scipy.signal import butter, sosfilt
    sos = butter(2, [80, 7000], btype='bandpass', fs=SR, output='sos')
    y = sosfilt(sos, x)
    pk = np.max(np.abs(y)) or 1
    y = np.tanh(1.25 * y / pk) / np.tanh(1.25) * pk                 # gentle tape/optical saturation
    r = np.random.default_rng(seed)
    n = len(y)
    cr = np.zeros(n)
    for _ in range(int(n / SR * 22)):                                # crackle: ~22 ticks per second
        i = r.integers(0, n - 200); a = (r.pareto(2.4) + 0.2) * 0.0035 * (1 if r.random() < 0.5 else -1)
        L = r.integers(20, 90); cr[i:i + L] += a * np.exp(-np.arange(L) / (L / 4))
    for _ in range(int(n / SR * 1.2)):                               # a few bigger pops
        i = r.integers(0, n - 600); L = r.integers(150, 500)
        cr[i:i + L] += 0.018 * (r.random() + 0.5) * np.sin(np.linspace(0, np.pi, L)) * (1 if r.random() < 0.5 else -1)
    cr = sosfilt(butter(2, [300, 6500], btype='bandpass', fs=SR, output='sos'), cr)
    hiss = sosfilt(butter(2, [2500, 7000], btype='bandpass', fs=SR, output='sos'), r.standard_normal(n)) * 0.0022
    return y + (cr + hiss) * pk
