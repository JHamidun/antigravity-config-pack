"""Sound of the style «Аниме» (code-cartoon style test, 05.10.2026): effect recipes and a J-pop synth bed, all synthesised.

Hooked into sound/synth.py (project copy): sfx(kind, c, S) is asked before the template's sfx_for(), music(timing,
anchor, S) replaces the template's plucked score. S = the synth module (its rng is re-seeded per cue by cue_sound, so
every repeat of a kind differs and an edit of one cue never changes the others).

Effects: pop (title letters, D-major pentatonic by c['n']), shine, twinkle, pling (window), pip (typing), riser (the
«tame» before the hit, length c['d']), key, click (the anchor), bam (impact: sub 58->31 Hz + saturated punch + crack +
boom), crash, flash, boing (the hero pops in), burst, surprise («!»), kirin (glasses glint), swish, drop (sweat drop),
wipe, shing (logo sting), chime.
Music: 185.8 bpm = 2 bars between the turn (4.417 s) and the poster (7.0 s); intro Bm7 - Gmaj7 - Asus4 with a 16th
arpeggio, a «kime» stop on the last beat before the hit, silence under the riser, then the chorus on the Royal Road
(王道進行) IV - V (G - A) with kick/snare/hats, 8th bass, supersaw stabs and a glockenspiel hook, the final I (D add9)
under the poster.
"""
import numpy as np

SR = 48000
BPM = 480 / (7.0 - 53 / 12)            # 185.8: two 4/4 bars from the turn (4.417 s) to the poster (7.0 s)
GAIN = {'pop': 0.6, 'shine': 0.5, 'twinkle': 0.55, 'pling': 0.5, 'pip': 0.75, 'riser': 0.42, 'key': 0.45, 'click': 0.35,
        'bam': 1.0, 'crash': 0.36, 'flash': 0.36, 'boing': 0.62, 'burst': 0.36, 'surprise': 0.46, 'kirin': 0.62,
        'swish': 0.34, 'drop': 0.62, 'wipe': 0.5, 'shing': 0.62, 'chime': 0.46, 'whoosh': 0.45}
EXEMPT = {'bam', 'crash', 'click'}      # no x1.8 boost (synth.py boosts the rest)
PENTA = [0, 2, 4, 7, 9]                 # D major pentatonic, semitones


def _t(d):
    return np.arange(int(d * SR)) / SR


def _norm(x, p=0.9):
    m = np.max(np.abs(x)) or 1.0
    return x / m * p


def _sweep(f0, f1, d, curve=1.0):
    t = _t(d)
    f = f0 * (f1 / f0) ** ((t / d) ** curve)
    return np.sin(2 * np.pi * np.cumsum(f) / SR), t


def _hz(semi, base=587.33):            # semitones above D5
    return base * 2 ** (semi / 12)


def _penta(n, base=587.33):
    return _hz(PENTA[n % 5] + 12 * (n // 5), base)


def _bellp(f, d, parts=((1, 1), (2.76, 0.42), (5.40, 0.2), (8.93, 0.08)), dec=6.0):
    t = _t(d)
    x = sum(a * np.sin(2 * np.pi * f * m * t) * np.exp(-t * dec * (0.6 + 0.4 * m)) for m, a in parts)
    return x * np.minimum(1, t / 0.002)


def sfx(kind, c, S):
    """Recipe for one cue, or None (then the template's sfx_for decides). S.rng is seeded for this cue."""
    rng = S.rng
    if kind == 'pop':                                     # pyon: a bright blip falling onto its note + a tick
        f = _penta(int(c.get('n', 0)) + 2)
        t = _t(0.2)
        ph = 2 * np.pi * np.cumsum(f * (1 + 0.5 * np.exp(-t / 0.01))) / SR
        x = (np.sin(ph) + 0.28 * np.sin(2 * ph) + 0.12 * np.sin(3 * ph)) * np.exp(-t * 16) * np.minimum(1, t / 0.0015)
        tick = S.bp(rng.standard_normal(len(t)), 3500, 12000) * np.exp(-t * 900) * 0.35
        return _norm(x + tick, 0.85)
    if kind == 'shine':                                   # a glissando of thin partials upward + shimmer
        x = np.zeros(int(0.7 * SR))
        for k in range(9):
            f0 = 1800 + 260 * k + 120 * rng.random()
            s, t = _sweep(f0, f0 * 2.1, 0.45, 0.7)
            S.mix_at(x, s * np.sin(np.pi * t / 0.45) ** 2 * (1 + 0.35 * np.sin(2 * np.pi * 26 * t)), k * 0.025, 0.12)
        return _norm(x, 0.7)
    if kind == 'twinkle':
        x = np.zeros(int(0.9 * SR))
        for k, f in enumerate([2637, 3520, 3136, 4186]):
            S.mix_at(x, _bellp(f * (1 + 0.01 * rng.standard_normal()), 0.6, dec=8), k * 0.06, 0.5 - 0.08 * k)
        return _norm(x, 0.65)
    if kind == 'pling':                                   # the window pops up: two-note UI chime + a soft swish
        x = np.zeros(int(0.8 * SR))
        S.mix_at(x, _bellp(1318.5, 0.6, ((1, 1), (2, 0.3), (3, 0.12)), dec=7), 0.0, 0.7)
        S.mix_at(x, _bellp(1975.5, 0.7, ((1, 1), (2, 0.3), (3, 0.12)), dec=6), 0.07, 0.8)
        n = S.bp(rng.standard_normal(int(0.25 * SR)), 2500, 9000) * np.sin(np.pi * _t(0.25) / 0.25) ** 2 * 0.25
        S.mix_at(x, n, 0.0, 1.0)
        return _norm(x, 0.75)
    if kind == 'pip':                                     # typing: a soft square-ish blip on a scale note
        f = _penta(int(c.get('n', 0)) % 7 + 7, 1174.66) * 0.5
        t = _t(0.06)
        sq = np.tanh(3 * np.sin(2 * np.pi * f * t))
        return _norm(sq * np.exp(-t * 70) * np.minimum(1, t / 0.001), 0.7)
    if kind == 'riser':                                   # the «tame»: a rising band of noise + a rising tone, cut at the hit
        d = float(c.get('d', 0.67))
        n = rng.standard_normal(int(d * SR))
        out = np.zeros_like(n); seg = 1024
        for i in range(0, len(n), seg):
            k = i / len(n); fc = 500 + 5500 * k ** 1.6
            out[i:i + seg] = S.bp(n[i:i + seg], fc * 0.7, fc * 1.4)
        s, t = _sweep(180, 1400, d, 1.4)
        env = (t / d) ** 2.2
        x = (0.8 * out / (np.max(np.abs(out)) or 1) + 0.35 * s) * env
        x[-int(0.004 * SR):] *= np.linspace(1, 0, int(0.004 * SR))
        return _norm(x, 0.8)
    if kind == 'key':
        return S.click(1800, 0.04, body=0.9)
    if kind == 'click':
        out = np.zeros(int(0.12 * SR)); S.mix_at(out, S.click(2200, 0.04, body=0.6), 0, 1.0)
        return out
    if kind == 'bam':                                     # the impact: sub drop + saturated punch + crack + boom
        d = 1.1
        t = _t(d)
        sub = np.sin(2 * np.pi * np.cumsum(31 + 27 * np.exp(-t / 0.12)) / SR) * np.exp(-t * 4.6) * np.minimum(1, t / 0.012)
        punch = np.tanh(3.2 * np.sin(2 * np.pi * np.cumsum(48 + 130 * np.exp(-t / 0.028)) / SR) * np.exp(-t * 11))
        crack = S.bp(rng.standard_normal(len(t)), 900, 9000) * np.exp(-t * 55)
        boom = S.lp(rng.standard_normal(len(t)), 260) * np.exp(-t * 4.5)
        body = np.sin(2 * np.pi * 92 * t) * np.exp(-t * 9)
        x = 0.85 * sub + 0.9 * punch + 0.8 * crack / (np.max(np.abs(crack)) or 1) + 0.45 * boom / (np.max(np.abs(boom)) or 1) + 0.35 * body
        x *= np.minimum(1, t / 0.0008)
        return _norm(np.tanh(1.3 * x), 0.98)
    if kind == 'crash':
        d = 1.8
        t = _t(d)
        n = S.bp(rng.standard_normal(len(t)), 4200, 16000) * np.exp(-t * 2.6)
        met = sum(np.sin(2 * np.pi * f * t + rng.random() * 6) * np.exp(-t * (3 + i)) for i, f in enumerate([3150, 4730, 6310, 8420, 5560]))
        return _norm(n / (np.max(np.abs(n)) or 1) + 0.25 * met / 5, 0.8)
    if kind == 'flash':                                   # «shhk»: a short reversed swell
        n = S.bp(rng.standard_normal(int(0.16 * SR)), 1500, 11000)
        t = _t(0.16)
        return _norm(n * (t / 0.16) ** 2 * np.exp(-np.maximum(0, t - 0.14) * 200), 0.7)
    if kind == 'boing':                                   # the hero pops in: «boyon»
        t = _t(0.42)
        f = 210 + 520 * (1 - np.exp(-t / 0.05)) + 60 * np.sin(2 * np.pi * 17 * t) * np.exp(-t * 6)
        x = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 6.5) * np.minimum(1, t / 0.003)
        return _norm(x + 0.25 * np.sin(2 * 2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 9), 0.85)
    if kind == 'burst':
        x = np.zeros(int(0.8 * SR))
        for k in range(9):
            S.mix_at(x, _bellp(2200 + 2600 * rng.random(), 0.45, dec=9), k * 0.035 + 0.01 * rng.random(), 0.35 + 0.2 * rng.random())
        return _norm(x, 0.7)
    if kind == 'surprise':                                # anime «!»: a sharp FM ping
        t = _t(0.3)
        x = np.sin(2 * np.pi * 1760 * t + 2.2 * np.exp(-t * 18) * np.sin(2 * np.pi * 3520 * t)) * np.exp(-t * 11)
        return _norm(x * np.minimum(1, t / 0.001), 0.8)
    if kind == 'kirin':                                   # glasses glint: a bright metallic cluster with shimmer
        d = 1.1
        t = _t(d)
        x = sum(a * np.sin(2 * np.pi * f * t) * np.exp(-t * (3.2 + i * 0.8)) for i, (f, a) in enumerate([(3136, 1), (4186, 0.8), (5587, 0.55), (7040, 0.35), (9397, 0.2)]))
        x = x * (1 + 0.3 * np.sin(2 * np.pi * 31 * t)) * np.minimum(1, t / 0.0015)
        sh = S.bp(rng.standard_normal(len(t)), 6000, 16000) * np.exp(-t * 40) * 0.4
        return _norm(x / 2.9 + sh, 0.8)
    if kind == 'swish':
        return S.whoosh(0.24, 900, 3200) * 0.8
    if kind == 'drop':                                    # sweat drop: «pochan»
        t = _t(0.22)
        x = np.sin(2 * np.pi * np.cumsum(480 + 1100 * np.exp(-t / 0.018)) / SR) * np.exp(-t * 20) * np.minimum(1, t / 0.001)
        return _norm(x, 0.8)
    if kind == 'wipe':                                    # the light wipe: a bright whoosh up + a shimmer of bells
        x = np.zeros(int(0.9 * SR))
        S.mix_at(x, S.whoosh(0.55, 600, 7000), 0, 0.9)
        for k in range(6):
            S.mix_at(x, _bellp(2093 * 2 ** (PENTA[k % 5] / 12) * (1 + k // 5), 0.5, dec=9), 0.08 + k * 0.05, 0.25)
        return _norm(x, 0.75)
    if kind == 'shing':                                   # logo sting: a slash of noise + an inharmonic metal ring
        d = 1.5
        t = _t(d)
        ring = sum(a * np.sin(2 * np.pi * f * t + i) * np.exp(-t * (1.8 + 0.7 * i)) for i, (f, a) in enumerate([(2093, 1), (3322, 0.7), (4491, 0.5), (6107, 0.32), (7902, 0.18)]))
        slash = S.bp(rng.standard_normal(len(t)), 5000, 16000) * np.exp(-t * 60)
        return _norm(ring / 2.7 * np.minimum(1, t / 0.002) + 0.6 * slash / (np.max(np.abs(slash)) or 1), 0.85)
    if kind == 'chime':                                   # the poster: a celesta chord D-F#-A-E
        x = np.zeros(int(2.4 * SR))
        for k, f in enumerate([1174.7, 1480.0, 1760.0, 2637.0]):
            S.mix_at(x, _bellp(f, 2.2, ((1, 1), (2, 0.25), (3, 0.08)), dec=2.2), k * 0.045, 0.55)
        return _norm(x, 0.75)
    return None


# ------------------------------------------------------------------------------------------------ music
NOTE = {n: i for i, n in enumerate(['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'])}


def hz(name, octv):
    return 440.0 * 2 ** ((NOTE[name] + 12 * (octv + 1) - 69) / 12)


CHORDS = {
    'Bm7': [('B', 3), ('D', 4), ('F#', 4), ('A', 4)], 'Gmaj7': [('G', 3), ('B', 3), ('D', 4), ('F#', 4)],
    'Asus4': [('A', 3), ('D', 4), ('E', 4), ('A', 4)], 'G': [('G', 3), ('B', 3), ('D', 4), ('G', 4)],
    'A': [('A', 3), ('C#', 4), ('E', 4), ('A', 4)], 'Dadd9': [('D', 4), ('F#', 4), ('A', 4), ('E', 5)],
}
ROOT = {'Bm7': ('B', 1), 'Gmaj7': ('G', 1), 'Asus4': ('A', 1), 'G': ('G', 1), 'A': ('A', 1), 'Dadd9': ('D', 2)}


def _kick(rng):
    t = _t(0.34)
    x = np.sin(2 * np.pi * np.cumsum(48 + 105 * np.exp(-t / 0.032)) / SR) * np.exp(-t * 7.5)
    return np.tanh(1.6 * x) * np.minimum(1, t / 0.0006)


def _snare(S, rng):
    t = _t(0.24)
    tone = (np.sin(2 * np.pi * 186 * t) + 0.5 * np.sin(2 * np.pi * 332 * t)) * np.exp(-t * 28)
    n = S.bp(rng.standard_normal(len(t)), 1400, 9500) * np.exp(-t * 17)
    return _norm(0.55 * tone + n / (np.max(np.abs(n)) or 1), 0.9)


def _hat(S, rng, open_=False):
    d = 0.22 if open_ else 0.06
    t = _t(d)
    n = S.bp(rng.standard_normal(len(t)), 7000, 16000) * np.exp(-t * (14 if open_ else 75))
    return n / (np.max(np.abs(n)) or 1)


def _saw(f, t, ph):
    return 2 * ((f * t + ph) % 1.0) - 1


def _supersaw(S, rng, freqs, d, cut=4200, voices=5, det=0.011):
    t = _t(d)
    x = np.zeros(len(t))
    for f in freqs:
        for v in range(voices):
            x += _saw(f * (1 + det * (v - (voices - 1) / 2) / ((voices - 1) / 2)), t, rng.random())
    x = S.lp(x, cut)
    return x / (len(freqs) * voices)


def _glock(f, d):
    return _bellp(f, d, ((1, 1), (2.76, 0.32), (5.40, 0.14), (8.93, 0.05)), dec=5.0)


def music(timing, anchor_t, S):
    rng = np.random.default_rng(1205)
    total = timing['duration']
    beat = 60 / BPM; bar = 4 * beat; e8 = beat / 2; s16 = beat / 4
    poster = anchor_t + 2 * bar
    buf = np.zeros(int((total + 3) * SR))
    put = lambda x, t, g: S.mix_at(buf, x, t, g)

    # ---- intro: three bars before the turn, a pad swell from 0
    b0 = anchor_t - 3 * bar                                # 0.542 s
    intro = [('Bm7', b0), ('Gmaj7', b0 + bar), ('Asus4', b0 + 2 * bar)]
    sw = _supersaw(S, rng, [hz(n, o) for n, o in CHORDS['Bm7']], b0 + bar, cut=1800)
    sw *= np.minimum(1, _t(len(sw) / SR) / 0.5)
    put(sw * np.minimum(1, (len(sw) / SR - _t(len(sw) / SR)) / 0.25), 0.0, 0.22)
    kime = anchor_t - beat - 0.02                          # the stop hit on the last beat, then silence under the riser
    for name, t0 in intro:
        notes = [hz(n, o) for n, o in CHORDS[name]]
        if t0 > 0.01:
            pd = _supersaw(S, rng, notes, min(bar, kime - t0), cut=2200)
            env = np.minimum(1, _t(len(pd) / SR) / 0.08) * np.minimum(1, (len(pd) / SR - _t(len(pd) / SR)) / 0.05)
            put(pd * env, t0, 0.2)
        arp = [notes[0] * 2, notes[1] * 2, notes[2] * 2, notes[3] * 2, notes[2] * 2, notes[1] * 2, notes[3] * 2, notes[2] * 2]
        for k in range(16):                                # 16th arpeggio (pluck), brighter each bar
            tk = t0 + k * s16
            if tk >= kime:
                break
            put(S.pluck(arp[k % 8], 0.35, 0.55) * 0.7, tk, 0.16 if t0 < b0 + 0.5 * bar else 0.11)   # softer under the typing
        rn, ro = ROOT[name]
        for k in range(8):                                 # bass on 8ths from the second bar
            tk = t0 + k * e8
            if t0 > b0 + 0.5 * bar and tk < kime:
                put(S.lp(_saw(hz(rn, ro + (k % 2)), _t(0.2), 0), 900) * np.exp(-_t(0.2) * 9), tk, 0.16)
        for k in range(8):                                 # soft hats from the second bar
            tk = t0 + k * e8
            if t0 > b0 + 0.5 * bar and tk < kime:
                put(_hat(S, rng), tk, 0.05 if k % 2 == 0 else 0.08)
    for k in range(4):                                     # snare fill on beat 3 of the last intro bar (16ths, crescendo)
        put(_snare(S, rng), anchor_t - 2 * beat + k * s16, 0.1 + 0.06 * k)
    put(_kick(rng), kime, 0.5)                             # kime: everybody hits the beat, then the break
    put(_snare(S, rng), kime, 0.32)
    put(_supersaw(S, rng, [hz(n, o) for n, o in CHORDS['A']], 0.16, cut=3500) * np.exp(-_t(0.16) * 14), kime, 0.32)

    # ---- chorus: Royal Road IV - V, two bars from the turn
    melody = [  # (beat offset in 8ths, note, octave, length in 8ths)
        (0, 'D', 6, 1), (1, 'B', 5, 1), (2, 'A', 5, 1), (3, 'B', 5, 1), (4, 'D', 6, 1), (5, 'E', 6, 1), (6, 'D', 6, 1), (7, 'B', 5, 1),
        (8, 'C#', 6, 1), (9, 'A', 5, 1), (10, 'E', 5, 1), (11, 'A', 5, 1), (12, 'C#', 6, 1), (13, 'E', 6, 1), (14, 'F#', 6, 2)]
    for bi, name in enumerate(['G', 'A']):
        t0 = anchor_t + bi * bar
        notes = [hz(n, o) for n, o in CHORDS[name]]
        pd = _supersaw(S, rng, notes, bar, cut=3800)
        put(pd * np.minimum(1, _t(bar) / 0.02), t0, 0.16)
        for k in range(8):                                 # offbeat stabs
            if k % 2 == 1:
                st = _supersaw(S, rng, [f * 2 for f in notes[1:]], 0.12, cut=5200) * np.exp(-_t(0.12) * 16)
                put(st, t0 + k * e8, 0.2)
        rn, ro = ROOT[name]
        for k in range(8):
            put(S.lp(_saw(hz(rn, ro + (k % 2)), _t(0.17), 0), 1100) * np.exp(-_t(0.17) * 8), t0 + k * e8, 0.22)
        for k in range(4):
            if k in (0, 2):
                put(_kick(rng), t0 + k * beat, 0.62)
            else:
                put(_snare(S, rng), t0 + k * beat, 0.4)
        put(_kick(rng), t0 + 3.5 * beat, 0.42)
        for k in range(8):
            put(_hat(S, rng, open_=(k % 4 == 3)), t0 + k * e8, 0.07 if k % 2 == 0 else 0.1)
    for off, n, o, ln in melody:
        put(_glock(hz(n, o), 0.5 + 0.2 * ln), anchor_t + off * e8, 0.2)

    # ---- the poster: the final I (D add9) rings out, one soft kick, a slow glock arpeggio, a fade
    notes = [hz(n, o) for n, o in CHORDS['Dadd9']]
    fin = _supersaw(S, rng, notes + [hz('D', 3)], total - poster + 0.2, cut=3000)
    tf = _t(len(fin) / SR)
    put(fin * np.minimum(1, tf / 0.02) * np.exp(-tf * 0.55), poster, 0.24)
    put(S.lp(_saw(hz('D', 2), _t(2.6), 0), 700) * np.exp(-_t(2.6) * 1.4), poster, 0.24)
    put(_kick(rng), poster, 0.55)
    for k, (n, o) in enumerate([('D', 6), ('F#', 6), ('A', 6), ('E', 7)]):
        put(_glock(hz(n, o), 1.6), poster + 0.25 * k + 0.25, 0.12)
    out = buf[:int(total * SR)]
    fade = int(0.9 * SR)
    out[-fade:] *= np.linspace(1, 0, fade) ** 1.5
    form = [(0.0, 'intro Bm7-Gmaj7-Asus4'), (kime, 'kime + break'), (anchor_t, 'chorus G-A'), (poster, 'D add9')]
    return out, form, b0
