"""Sounds of the «Витраж» style (stained glass), checked BEFORE the template recipes in sound/synth.py:
glass clinks and tinks (free-bar modes), a scratching stylus for the grisaille letters, the Enter knock, the sun burst
(an ascending shimmer of glass bells + an airy swell), a warm low swell, the poster chime; and the music: a church organ
with a formant «choir» pad — cold A minor before the turn, the sun opens it into C major, the poster rings on Cmaj9.
Everything is synthesised here (numpy); every random choice comes from the rng that synth.py seeds per cue."""
import numpy as np

SR = 48000


def t_(d):
    return np.arange(int(d * SR)) / SR


def norm(x, peak=1.0):
    m = np.max(np.abs(x)) or 1
    return x / m * peak


def bp(x, lo, hi):
    X = np.fft.rfft(x); f = np.fft.rfftfreq(len(x), 1 / SR)
    X[(f < lo) | (f > hi)] = 0
    return np.fft.irfft(X, len(x))


def add(*xs):
    """Sum signals of different lengths (zero-padded): a plain + fails with a broadcast error (pitfalls 69)."""
    out = np.zeros(max(len(x) for x in xs))
    for x in xs:
        out[:len(x)] += x
    return out


def mix_at(buf, x, t, g):
    i = int(round(t * SR))
    if i >= len(buf) or i + len(x) <= 0:
        return
    j = min(len(buf), i + len(x))
    buf[max(0, i):j] += g * x[max(0, -i):j - i]


# ---------------- glass ----------------
BAR = ((1.0, 1.0, 9.0), (2.756, 0.55, 15.0), (5.404, 0.30, 24.0), (8.933, 0.16, 36.0))   # free-free bar: ratio, amp, decay/s


def glass_bar(f, d=0.9, bright=1.0, decay=1.0, rng=None):
    """A struck glass rod / pane: inharmonic modes, each its own decay, a tiny detune beat, 1.5 ms attack."""
    t = t_(d); x = np.zeros_like(t)
    for r, a, k in BAR:
        det = 1 + (rng.random() - 0.5) * 0.004 if rng is not None else 1
        x += a * bright ** (r > 1) * np.sin(2 * np.pi * f * r * det * t + (rng.random() * 6.28 if rng is not None else 0)) * np.exp(-t * k * decay)
    return x * np.minimum(1, t / 0.0015)


def tick_noise(d, lo, hi, rate, rng):
    n = rng.standard_normal(int(d * SR))
    return bp(n, lo, hi) * np.exp(-t_(d) * rate)


def sfx_vitrage(kind, c, rng):
    p = float(c.get('p') or 0)
    if kind == 'tink':                                   # one pane lights up: a small glass tink at the cue's pitch
        f = p or 1568.0
        return norm(add(glass_bar(f, 0.7, 0.8, 1.4, rng), 0.25 * tick_noise(0.02, 3000, 12000, 250, rng)), 0.7)
    if kind == 'clink':                                  # a letter is complete: two pieces touch — brighter, longer ring
        f = p or 1046.5
        x = add(glass_bar(f, 1.3, 1.0, 0.75, rng), 0.6 * glass_bar(f * 1.498, 1.1, 0.9, 0.9, rng), 0.35 * tick_noise(0.03, 2500, 14000, 180, rng))
        return norm(x, 0.85)
    if kind == 'glide':                                  # the banderole unrolls: a soft glassy shimmer swell
        d = 0.75; t = t_(d)
        env = np.sin(np.pi * np.minimum(1, t / d)) ** 2
        x = bp(rng.standard_normal(len(t)), 4000, 11000) * 0.35 * env
        for k, f in enumerate([2093, 2637, 3136, 3951]):
            x += 0.25 * np.sin(2 * np.pi * f * t + k) * env * (0.6 + 0.4 * np.sin(2 * np.pi * (6 + k) * t))
        return norm(x, 0.5)
    if kind == 'scratch':                                # the stylus scratches a letter out of the paint
        d = 0.11; t = t_(d)
        n = rng.standard_normal(len(t))
        slip = (np.sin(2 * np.pi * (380 + 160 * rng.random()) * t) > 0.2).astype(float) * 0.7 + 0.3
        x = bp(n, 2500, 9500) * slip * np.minimum(1, t / 0.004) * np.exp(-t * 26)
        x += 0.5 * np.sin(2 * np.pi * (p or 2000) * t) * np.exp(-t * 90)          # the tiny tick of glass
        return norm(x, 0.6)
    if kind == 'scrape':                                 # the brand band scratched open in one stroke
        d = 0.6; t = t_(d)
        n = rng.standard_normal(len(t))
        slip = 0.35 + 0.65 * (np.sin(2 * np.pi * (300 + 120 * np.sin(2 * np.pi * 3 * t)) * t) > 0.1)
        env = np.minimum(1, t / 0.03) * np.minimum(1, (d - t) / 0.12)
        return norm(bp(n, 2200, 9000) * slip * env, 0.5)
    if kind == 'click':                                  # Enter: a knock on the glass (anchor of the music's bar line)
        d = 0.35; t = t_(d)
        x = np.sin(2 * np.pi * 820 * t) * np.exp(-t * 55) + 0.7 * np.sin(2 * np.pi * 1310 * t) * np.exp(-t * 70)
        x += 0.8 * tick_noise(d, 1500, 9000, 160, rng) + 0.5 * np.sin(2 * np.pi * 180 * t) * np.exp(-t * 30)
        return norm(x * np.minimum(1, t / 0.0008), 0.95)
    if kind == 'sunburst':                               # the sun comes out: ascending shimmer of glass bells + air
        d = 3.2; out = np.zeros(int(d * SR))
        notes = [1046.5, 1318.5, 1568.0, 2093.0, 2637.0, 3136.0, 4186.0, 2637.0, 3136.0, 4186.0, 5274.0]
        for k, f in enumerate(notes):
            mix_at(out, glass_bar(f, 2.4, 0.9, 0.5, rng), 0.012 + k * 0.042, 0.55 * (0.75 + 0.25 * rng.random()))
        t = t_(1.8)
        air = bp(rng.standard_normal(len(t)), 3000, 14000) * np.exp(-t * 2.2) * np.minimum(1, t / 0.02)
        mix_at(out, air * 0.9, 0, 1)
        return norm(out, 0.9)
    if kind == 'boom':                                   # weight under the turn: warm low swell, felt more than heard
        d = 2.2; t = t_(d)
        x = np.sin(2 * np.pi * 55 * t) + 0.6 * np.sin(2 * np.pi * 110 * t) + 0.25 * np.sin(2 * np.pi * 164.8 * t)
        return norm(x * np.minimum(1, t / 0.04) * np.exp(-t * 1.6), 0.9)
    if kind == 'swish':                                  # the arm swaps pane sets: a little airy swish + a glass ping
        d = 0.22; t = t_(d)
        x = bp(rng.standard_normal(len(t)), 1500, 7000) * np.sin(np.pi * t / d) ** 2 * 0.6
        x += 0.5 * glass_bar(p or 1318.5, d, 0.6, 2.5, rng)[:len(t)]
        return norm(x, 0.45)
    if kind == 'chime':                                  # the poster: a bell chord that rings to the end
        d = 3.6; out = np.zeros(int(d * SR))
        for k, f in enumerate([1046.5, 1318.5, 1568.0, 2093.0]):
            mix_at(out, glass_bar(f, d, 0.8, 0.28, rng), k * 0.03, 0.5)
        return norm(out, 0.8)
    return None


# ---------------- music: organ + formant choir ----------------
NOTE = {n: i for i, n in enumerate(['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'])}


def hz(name, octv):
    return 440.0 * 2 ** ((NOTE[name] + 12 * (octv + 1) - 69) / 12)


CHORDS = {
    'Am9': [('A', 2), ('E', 3), ('A', 3), ('C', 4), ('E', 4), ('B', 4)],
    'Fmaj7': [('F', 2), ('C', 3), ('F', 3), ('A', 3), ('E', 4), ('C', 5)],
    'C': [('C', 2), ('G', 2), ('C', 3), ('E', 3), ('G', 3), ('C', 4), ('E', 4), ('G', 4)],
    'G6': [('G', 2), ('D', 3), ('G', 3), ('B', 3), ('E', 4), ('D', 5)],
    'Cmaj9': [('C', 2), ('G', 2), ('C', 3), ('E', 3), ('B', 3), ('D', 4), ('G', 4), ('E', 5)],
}


def organ(freqs, d, bright=1.0, att=0.12, rel=0.5):
    """Drawbar organ: 16' 8' 4' 2 2/3' 2' (+ mixture when bright), two copies detuned by +-2.5 cents (chorus)."""
    t = t_(d)
    bars = [(0.5, 0.45), (1, 1.0), (2, 0.55), (3, 0.28 * bright), (4, 0.30 * bright), (6, 0.12 * bright), (8, 0.08 * bright)]
    x = np.zeros_like(t)
    for f in freqs:
        for m, a in bars:
            for det in (0.9986, 1.0014):
                x += a * np.sin(2 * np.pi * f * m * det * t + m * 1.3)
    env = np.minimum(1, t / att) * np.minimum(1, np.maximum(0, d - t) / rel)
    return x * env / (len(freqs) * 2.6)


FORMANTS_A = ((780, 1.0, 110), (1150, 0.55, 130), (2850, 0.22, 220), (3500, 0.12, 260))


def choir(freqs, d, att=0.5, rel=0.8, rng=None, voices=3):
    """«Aah» pad: harmonic voices shaped by vowel formants, vibrato 5.2 Hz, voices detuned a few cents."""
    t = t_(d); x = np.zeros_like(t)
    for f in freqs:
        for v in range(voices):
            det = 1 + (v - (voices - 1) / 2) * 0.0035
            ph = (rng.random() if rng is not None else 0.3) * 6.28
            vib = 1 + 0.0045 * np.sin(2 * np.pi * (5.2 + 0.3 * v) * t + ph)
            inst = np.cumsum(2 * np.pi * f * det * vib) / SR
            for k in range(1, 28):
                fk = f * k
                if fk > 7000:
                    break
                w = sum(a * np.exp(-((fk - F) / bw) ** 2) for F, a, bw in FORMANTS_A) + 0.02
                x += w / k ** 0.6 * np.sin(k * inst + k * ph)
    env = np.minimum(1, t / att) * np.minimum(1, np.maximum(0, d - t) / rel)
    return x * env / (len(freqs) * voices * 1.5)


def music_vitrage(timing, anchor_t, rng):
    """Bar lines on the turn (anchor) and on the poster; chords Am9 -> Fmaj7 | C -> G6 | Cmaj9 (rings to the end)."""
    total = timing['duration']
    post = next((s['start'] for s in timing['scenes'] if s['name'].startswith('s4')), anchor_t + 2.6)
    n = int(total * SR); buf = np.zeros(n + SR * 4)
    bar = post - anchor_t                                   # one bar between the turn and the poster
    b1 = anchor_t - bar                                     # the bar line before the turn (may be < 0 — then from 0)
    # before the turn: dark and quiet, organ low + choir creeping in
    sec = [(0.0, max(0.0, b1), 'Am9', 0.55), (max(0.0, b1), anchor_t, 'Fmaj7', 0.70)]
    for a, b, ch, g in sec:
        if b - a < 0.05:
            continue
        f = [hz(nm, o) for nm, o in CHORDS[ch]]
        mix_at(buf, organ(f[:4], b - a + 0.5, bright=0.35, att=0.6 if a == 0 else 0.25, rel=0.45), a, 0.42 * g)
        mix_at(buf, choir(f[2:5], b - a + 0.6, att=0.9, rel=0.5, rng=rng), a, 0.55 * g)
    # the turn: full organ, bright choir an octave up; half-way through the bar a G6 lift
    half = anchor_t + bar / 2
    for a, b, ch, g in [(anchor_t, half, 'C', 1.0), (half, post, 'G6', 0.95)]:
        f = [hz(nm, o) for nm, o in CHORDS[ch]]
        mix_at(buf, organ(f, b - a + 0.45, bright=1.0, att=0.05, rel=0.4), a, 0.50 * g)
        mix_at(buf, choir([x * 2 for x in f[3:7]], b - a + 0.6, att=0.18, rel=0.5, rng=rng), a, 0.62 * g)
    # glass «carillon» on the beats after the turn: notes of the chord, soft
    beat = bar / 4
    mel = [hz('E', 5), hz('G', 5), hz('C', 6), hz('G', 5), hz('D', 6), hz('B', 5), hz('G', 5), hz('D', 6)]
    for k in range(8):
        tk = anchor_t + k * beat / 2
        if tk >= post - 0.02:
            break
        mix_at(buf, glass_bar(mel[k], 1.2, 0.7, 0.8, rng), tk, 0.10)
    # the poster: Cmaj9 swells and rings out; a slow organ swell, choir sustain
    f = [hz(nm, o) for nm, o in CHORDS['Cmaj9']]
    d = total - post + 1.0
    mix_at(buf, organ(f, d, bright=0.8, att=0.08, rel=1.4), post, 0.46)
    mix_at(buf, choir([x * 2 for x in f[3:7]], d, att=0.25, rel=1.6, rng=rng), post, 0.6)
    return buf[:n], bar
