"""Sound of «Бумажная диорама», written as code: paper effects + a music-box bed, on top of the template sound/synth.py
(its cue placement, per-cue seeds, limiter -> ebur128 -> linear loudnorm loop are reused; recipes, music and levels are
replaced here, so the template file stays untouched).

    python sound/paper_synth.py out/cues.cues.json timing/timing.json none sound/mix.wav [--music-only sound/music.wav]

Effects (cue kinds from gloss/paper.js): rustle, pop (a pop-up card snapping upright; c.p = pitch factor), slide (paper on
paper), yank (the night card pulled on its tab), fold (a crease), tap (a cut char landing on the sign), flap (paper flutter),
pins (brass split pins rattling), click (Enter: a key clack + the whole spread popping — the bar line of the music).
Music: a music box (cantilever-tine partials 1 / 2 / 5.4 / 8.9 / 13.4, pin pluck, small room) at 108.68 bpm — two bars to the
turn, so bar lines fall on 0, 2.208, 4.417 (the click), 6.625 (the poster chord) s. Before the turn a sparse A-minor
lullaby, after it a bright F -> C arpeggio with a soft bass, under the poster an arpeggiated C(add9) ringing out.
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import synth as S  # noqa: E402

SR = S.SR
TURN = 106 / 24
S.BPM = 240 / (TURN / 2)                 # 108.68: a bar = TURN / 2 = 2.2083 s
S.LOUDNESS_I, S.TRUE_PEAK = -15.0, -2.3  # AAC lifts sharp paper transients: aim lower so the MP4 stays <= -1.5 dBTP
S.MIX = {'voice': 1.0, 'sfx': 1.0, 'music': 0.36}   # a gentle bed: the paper is the lead
S.SFX_VARY = 0.04
KINDS = {'rustle': 0.5, 'pop': 0.55, 'slide': 0.45, 'yank': 0.62, 'fold': 0.5, 'tap': 0.42, 'flap': 0.5, 'pins': 0.4, 'click': 1.0}
S.SFX_GAIN.update(KINDS)
S.BOOST_EXEMPT = set(KINDS)              # levels set here directly (no template x1.8)


def t_(d):
    return np.arange(int(d * SR)) / SR


def nz(d):
    return S.rng.standard_normal(int(d * SR))


def env_ad(d, a, dec):
    t = t_(d)
    return np.minimum(1, t / max(a, 1e-4)) * np.exp(-t * dec)


def reson(f, d, dec, ph=0.0):
    t = t_(d)
    return np.sin(2 * np.pi * f * t + ph) * np.exp(-t * dec)


def crackle(d, rate, lo=1200, hi=8000, decay=None):
    """Paper crackle: Poisson impulses (random sign and size) through a band — the sound of fibres breaking."""
    n = int(d * SR)
    x = np.zeros(n)
    k = S.rng.random(n) < rate / SR
    x[k] = S.rng.standard_normal(k.sum()) * (0.4 + S.rng.random(k.sum()))
    x = S.bp(x, lo, hi)
    if decay:
        x *= np.exp(-t_(d)[:n] * decay)
    return x


def friction(d, lo, hi, grain=60, sweep=None):
    """Paper sliding on paper: band noise with a rough stick-slip amplitude; sweep = (f0, f1) moves the band."""
    x = nz(d)
    if sweep:
        out = np.zeros_like(x)
        seg = 1024
        for i in range(0, len(x), seg):
            k = i / len(x); c = sweep[0] + (sweep[1] - sweep[0]) * k
            out[i:i + seg] = S.bp(x[i:i + seg], c * 0.55, c * 1.8)
        x = out
    else:
        x = S.bp(x, lo, hi)
    t = t_(d)[:len(x)]
    g = S.lp(S.rng.random(len(x)) ** 3, grain) * 6
    return x * (0.5 + np.clip(g, 0, 1.5))


def sfx_paper(kind, c):
    p = float(c.get('p', 1.0)) if c else 1.0
    if kind == 'rustle':
        d = 0.75; t = t_(d)
        x = friction(d, 900, 6500, grain=30) * np.sin(np.pi * t / d) ** 1.5 + 0.5 * crackle(d, 90) * np.sin(np.pi * t / d)
        return S.norm(x, 0.6)
    if kind == 'pop':                     # a pop-up card snapping upright: crack + card body + a tiny flutter
        d = 0.32
        crack = S.bp(nz(0.012), 1800, 9000) * env_ad(0.012, 0.0005, 380)
        body = reson(260 * p, d, 26) * 0.9 + reson(520 * p * 1.07, d, 40) * 0.45 + reson(980 * p, d, 70) * 0.25
        body *= np.minimum(1, t_(d) / 0.002)
        flut = crackle(0.09, 260, 1500, 6000, decay=40) * 0.5
        return S.norm(S.add(crack * 1.4, body, flut), 0.9)
    if kind == 'tap':                     # a cut char landing on the card
        d = 0.16
        click = S.bp(nz(0.006), 1500, 7000) * env_ad(0.006, 0.0003, 600)
        body = reson(820 * p, d, 55) * 0.7 + reson(1640 * p * 1.03, d, 90) * 0.3 + reson(170, d, 40) * 0.35
        return S.norm(S.add(click * 1.2, body * np.minimum(1, t_(d) / 0.0015)), 0.85)
    if kind == 'slide':
        d = 0.42; t = t_(d)
        return S.norm(friction(d, 700, 5200, grain=45) * np.sin(np.pi * t / d) ** 1.2, 0.6)
    if kind == 'yank':                    # the night card pulled on its tab: a fast rising slide + a flap at the end
        d = 0.55; t = t_(d)
        x = friction(d, 0, 0, grain=70, sweep=(700, 3600)) * (np.minimum(1, t / 0.02) * np.exp(-np.maximum(0, t - 0.3) * 9))
        flap = crackle(0.12, 400, 900, 5000, decay=30)
        out = S.add(x, np.pad(flap * 0.8, (int(0.36 * SR), 0)))
        return S.norm(out, 0.75)
    if kind == 'fold':                    # a crease: crackle + a soft low thump of card meeting card
        d = 0.3
        cr = crackle(0.14, 700, 1000, 7500, decay=18)
        th = reson(95, d, 22) * 0.6 + S.lp(nz(d), 500) * env_ad(d, 0.002, 35) * 0.5
        return S.norm(S.add(cr, np.pad(th, (int(0.06 * SR), 0))), 0.75)
    if kind == 'flap':                    # paper flutter: soft bursts at ~22 Hz
        d = 0.2; t = t_(d)
        x = S.bp(nz(d), 500, 3800) * (0.5 + 0.5 * np.sin(2 * np.pi * 22 * t)) ** 2 * np.sin(np.pi * t / d)
        return S.norm(x, 0.5)
    if kind == 'pins':                    # brass split pins: three tiny metallic ticks
        out = np.zeros(int(0.2 * SR))
        for k, dt in enumerate([0.0, 0.028, 0.061]):
            f0 = 3150 + 420 * k
            tick = sum(reson(f0 * m, 0.06, 70 + 30 * m, ph=k) * a for m, a in [(1, 1), (1.47, 0.6), (1.93, 0.35)])
            S.mix_at(out, tick, dt, 0.8 - 0.2 * k)
        return S.norm(out, 0.7)
    if kind == 'click':                   # Enter: key clack + the spread popping (thump, air, a cluster of snaps)
        d = 0.9
        out = np.zeros(int(d * SR))
        S.mix_at(out, S.bp(nz(0.01), 2000, 9000) * env_ad(0.01, 0.0004, 500), 0, 1.0)            # clack
        S.mix_at(out, reson(1900, 0.05, 120) * 0.5, 0, 1.0)
        th = S.add(reson(62, 0.6, 9) * 0.9, reson(124, 0.5, 14) * 0.4)
        S.mix_at(out, th * np.minimum(1, t_(0.6) / 0.004), 0.004, 1.0)                            # the spread lands
        S.mix_at(out, S.bp(nz(0.4), 300, 3000) * env_ad(0.4, 0.01, 9), 0.0, 0.45)               # air of the big card
        for k, dt in enumerate([0.012, 0.035, 0.07, 0.11]):
            S.mix_at(out, S.bp(nz(0.01), 1500, 8000) * env_ad(0.01, 0.0005, 420), dt, 0.55 - 0.08 * k)
            S.mix_at(out, reson(300 + 90 * k, 0.15, 30), dt, 0.25)
        return S.norm(out, 0.95)
    return None


_template_sfx = S.sfx_for


def sfx_for(kind, c=None):
    x = sfx_paper(kind, c)
    return x if x is not None else _template_sfx(kind, c)


S.sfx_for = sfx_for


# ---------------------------------------------------------------- music box ----------------------------------------
NOTE = {n: i for i, n in enumerate(['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'])}


def hz(name):
    n, o = name[:-1], int(name[-1])
    return 440.0 * 2 ** ((NOTE[n] + 12 * (o + 1) - 69) / 12)


TINE = [(1.0, 1.0, 1.6), (2.0, 0.22, 3.4), (5.43, 0.16, 9.0), (8.93, 0.07, 15.0), (13.4, 0.03, 24.0)]


def mbox(f, d=2.6, vel=1.0, rng=None):
    """One music-box note: cantilever tine partials with their own decays, a pin pluck click, a slight detune beat."""
    t = t_(d)
    ph = (rng.random(len(TINE)) if rng is not None else np.zeros(len(TINE))) * 6.28
    x = sum(a * np.sin(2 * np.pi * f * m * t + p) * np.exp(-t * dec * (0.85 + 0.15 * f / 800)) for (m, a, dec), p in zip(TINE, ph))
    x += 0.12 * np.sin(2 * np.pi * f * 1.003 * t) * np.exp(-t * 2.0)
    x *= np.minimum(1, t / 0.0012)
    click = S.bp(np.random.default_rng(int(f)).standard_normal(int(0.008 * SR)), 2500, 9000) * np.exp(-t_(0.008) * 700)
    x[:len(click)] += 0.08 * click
    return x * vel


def soft_bass(f, d=1.6, vel=1.0):
    t = t_(d)
    x = np.sin(2 * np.pi * f * t) + 0.25 * np.sin(2 * np.pi * 2 * f * t) * np.exp(-t * 4)
    return x * np.minimum(1, t / 0.01) * np.exp(-t * 2.2) * vel


def room(x, wet=0.22, rt=0.9):
    """Small room: convolution with an exponentially decaying, low-passed noise tail (deterministic)."""
    n = int(rt * SR)
    ir = np.random.default_rng(11).standard_normal(n) * np.exp(-np.arange(n) / SR * 6.9 / rt)
    ir = S.lp(ir, 5200); ir /= np.sqrt(np.sum(ir ** 2))
    L = len(x) + n
    y = np.fft.irfft(np.fft.rfft(x, L) * np.fft.rfft(ir, L), L)[:len(x)]
    return x * (1 - wet) + y * wet * 1.4


def music(timing, anchor_t):
    total = timing['duration']
    bar = TURN / 2; beat = bar / 4; e8 = beat / 2
    buf = np.zeros(int((total + 4) * SR))
    rng = np.random.default_rng(5)

    def note(n, t, vel, d=2.6):
        S.mix_at(buf, mbox(hz(n), d, vel, rng), t, 1.0)
    # bar 1: the night lullaby (A minor), sparse 8ths with rests, quiet
    for n, k in [('E5', 0), ('A5', 1), ('C6', 2), ('B5', 3), ('A5', 4), ('E5', 6)]:
        note(n, k * e8, 0.30 + 0.05 * (k % 4 == 0))
    # bar 2: a question — D minor, then the E major dominant climbing into the turn
    for n, k in [('D5', 8), ('F5', 9), ('A5', 10), ('G#5', 11), ('E5', 12), ('G#5', 13), ('B5', 14), ('E6', 15)]:
        note(n, k * e8, 0.29 + 0.05 * (k % 2 == 0))
    for n, k, v in [('A3', 0, 0.22), ('F3', 4, 0.2), ('D3', 8, 0.22), ('E3', 12, 0.26)]:
        S.mix_at(buf, soft_bass(hz(n), 1.6, v), k * e8, 1.0)
    # bar 3 (the turn): the deceptive F major — bright 16th arpeggios, F then C, a soft bass on the beats
    s16 = beat / 4
    arp = ['F5', 'A5', 'C6', 'F6', 'A6', 'F6', 'C6', 'A5', 'C5', 'E5', 'G5', 'C6', 'E6', 'C6', 'G5', 'E5']
    for k, n in enumerate(arp):
        note(n, TURN + k * s16, 0.27 + 0.1 * (k % 4 == 0), 1.8)
    for k, n in enumerate(['F3', 'C4', 'C3', 'G3']):
        S.mix_at(buf, soft_bass(hz(n), 1.1, 0.34), TURN + k * beat, 1.0)
    # bar 4 (the poster): C(add9) arpeggiated upward on the bar line, ringing out; a small closing motif
    T0 = TURN + bar
    for k, n in enumerate(['C4', 'G4', 'C5', 'E5', 'G5', 'D6', 'E6', 'G6']):
        note(n, T0 + k * 0.07, 0.42 - 0.02 * k, 3.6)
    S.mix_at(buf, soft_bass(hz('C3'), 3.2, 0.42), T0, 1.0)
    for k, n in enumerate(['E6', 'D6', 'C6']):
        note(n, T0 + bar / 2 + k * beat, 0.2, 2.8)
    buf = room(buf, 0.24, 1.1)
    return buf[:int(total * SR)], [(0.0, 'A'), (bar, 'B'), (TURN, 'C'), (T0, 'E')], 0.0


S.music = music

if __name__ == '__main__':
    S.main()
