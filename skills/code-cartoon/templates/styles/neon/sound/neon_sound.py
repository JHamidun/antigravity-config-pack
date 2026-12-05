"""Neon-style sound kinds, the transformer hum bed and a synth-wave score; imported by sound/synth.py (project copy),
checked BEFORE the template recipes.

sfx_neon(kind, c, rng) -> numpy array (48 kHz mono) or None. c = the cue {t, k, g, p?, d?}; rng = the cue's own seeded
generator (synth.py gives every cue its own seed), so repeats of a kind differ.
Kinds: ign (ignition: relay click + buzz whose band rises over the sweep c.d + glass tink), flick_off / flick_on /
flick_dim (stutter: crackle, re-strike buzz, brown-out flutter), tink (prompt lamp), key (typing: switch click + tiny
neon tick, pitch by c.p), charge (capacitor whine before Enter), click (Enter: contactor clack, the music's anchor),
surge (zap down-chirp + crackle burst + sub boom), sparks (sizzle that thins out), whoosh (whip pan), pop (tube pops on:
glassy «pok» + buzz onset, pitch rises with c.p), arm (relay tick of the wave), settle (poster: hum swell + shimmer).
hum_bed(cues, total) -> transformer hum (100 Hz + harmonics, rectified buzz, gas fizz) whose level follows the «hum»
cues (g = level), ducked for a moment on every dropout.
neon_music(timing, anchor, bpm) -> (buffer, form, start): synth-wave, bar lines on the turn and on the poster.
"""
import numpy as np
from scipy.signal import butter, sosfilt, sosfilt_zi

SR = 48000


def t_(d):
    return np.arange(int(round(d * SR))) / SR


def norm(x, peak=1.0):
    m = np.max(np.abs(x)) or 1
    return x / m * peak


def bp(x, lo, hi, order=2):
    lo = max(10.0, lo); hi = min(SR / 2 - 100, hi)
    return sosfilt(butter(order, [lo, hi], btype='band', fs=SR, output='sos'), x)


def lp(x, hi, order=2):
    return sosfilt(butter(order, min(SR / 2 - 100, hi), btype='low', fs=SR, output='sos'), x)


def hp(x, lo, order=2):
    return sosfilt(butter(order, lo, btype='high', fs=SR, output='sos'), x)


def mix_at(buf, x, t, g=1.0):
    i = int(round(t * SR))
    if i >= len(buf) or i + len(x) <= 0:
        return
    j = min(len(buf), i + len(x))
    buf[max(0, i):j] += g * x[max(0, -i):j - i]


def env_ad(n, a, d_tau):
    t = np.arange(n) / SR
    return np.minimum(1, t / max(a, 1e-4)) * np.exp(-t / d_tau)


def buzz(d, f0=100.0, bright=3000.0, rng=None):
    """Rectified mains buzz: |sin| pulses at f0 (2 x 50 Hz), band-limited, with a little jitter."""
    t = t_(d)
    ph = 2 * np.pi * (f0 / 2) * t + 0.05 * np.sin(2 * np.pi * 7.3 * t)
    x = np.abs(np.sin(ph)) ** 3
    x = x - x.mean()
    return bp(x, 90, bright)


def crackle(d, rate, rng, lo=1200, hi=9000, decay=0.004):
    """Poisson impulses (electric crackle): rate = impulses per second (scalar or array over time)."""
    n = int(round(d * SR))
    r = np.full(n, rate) if np.isscalar(rate) else np.interp(np.arange(n), np.linspace(0, n, len(rate)), rate)
    hits = rng.random(n) < r / SR
    imp = hits * (0.4 + 0.6 * rng.random(n)) * np.sign(rng.random(n) - 0.5)
    k = np.exp(-np.arange(int(decay * SR * 6)) / (decay * SR))
    x = np.convolve(imp, k)[:n]
    return bp(x, lo, hi)


def click(f=2200, d=0.03, rng=None, body=0.0):
    t = t_(d)
    x = np.sin(2 * np.pi * f * t) * np.exp(-t * 170)
    if rng is not None:
        x += 0.5 * bp(rng.standard_normal(len(t)), 1800, 9000) * np.exp(-t * 320)
    if body:
        x += body * np.sin(2 * np.pi * 160 * t) * np.exp(-t * 55)
    return x


def tink(f=3300, d=0.22, rng=None):
    t = t_(d)
    x = sum(a * np.sin(2 * np.pi * f * m * t + m) * np.exp(-t * (14 + 9 * m)) for m, a in ((1, 1), (1.53, 0.55), (2.41, 0.3), (3.7, 0.12)))
    return x * np.minimum(1, t / 0.0015)


# ---------------------------------------------------------------- effects
def sfx_neon(kind, c, rng):
    c = c or {}
    if kind == 'ign':
        d = float(c.get('d', 0.5))
        L = d + 0.35
        t = t_(L)
        out = np.zeros(len(t))
        mix_at(out, click(1500 + 400 * rng.random(), 0.035, rng, body=0.7), 0, 0.45)         # the relay (a tick, not a hit)
        # buzz whose band rises with the glow front, crackle on top, fades into the steady hum
        b = buzz(L, 100, 5200)
        frac = np.clip(t / d, 0, 1)
        lo_band = bp(b, 120, 900); hi_band = bp(b, 900, 5200)
        e = np.minimum(1, t / 0.03) * np.where(t < d, 0.55 + 0.45 * frac, np.exp(-(t - d) / 0.12))
        x = (lo_band * (1 - 0.6 * frac) + hi_band * (0.25 + 0.9 * frac)) * e
        x += 0.5 * crackle(L, np.interp(t, [0, d, L], [90, 260, 20]), rng) * e
        out += norm(x, 0.55)
        mix_at(out, tink(3600 + 700 * rng.random(), 0.25, rng), d - 0.01, 0.35)               # the tube is full
        th = t_(0.18)
        mix_at(out, np.sin(2 * np.pi * 70 * th) * np.exp(-th * 26), 0, 0.3)                    # transformer thump
        return out
    if kind == 'flick_off':
        x = norm(crackle(0.07, 900, rng, 900, 7000, 0.003), 1) * env_ad(int(round(0.07 * SR)), 0.001, 0.025)
        mix_at(x, click(2600 + 600 * rng.random(), 0.02, rng), 0, 0.6)      # sum of different lengths: mix_at pads
        return norm(x, 0.7)
    if kind == 'flick_on':
        d = 0.10
        x = buzz(d, 100, 4000) * env_ad(int(d * SR), 0.002, 0.045)
        x = norm(x, 0.8) + 0.5 * norm(crackle(d, 500, rng), 0.6) * env_ad(int(d * SR), 0.001, 0.02)
        y = np.zeros(int(d * SR)); mix_at(y, click(1900, 0.025, rng), 0, 0.6); return norm(x + y, 0.8)
    if kind == 'flick_dim':
        d = 0.12
        t = t_(d)
        x = buzz(d, 100, 2200) * (0.5 + 0.5 * np.sin(2 * np.pi * 38 * t) ** 2) * env_ad(len(t), 0.004, 0.05)
        return norm(x, 0.55)
    if kind == 'tink':
        return norm(tink(3150, 0.3, rng), 0.6)
    if kind == 'key':
        p = int(c.get('p', 0))
        f = 1900 + 120 * ((p * 5) % 7) + 160 * rng.random()
        out = np.zeros(int(0.12 * SR))
        mix_at(out, click(f, 0.03, rng, body=0.35), 0, 1.0)
        mix_at(out, click(f * 1.37, 0.018, rng), 0.022, 0.35)                                   # key return
        mix_at(out, norm(buzz(0.06, 100, 3500), 0.25) * env_ad(int(0.06 * SR), 0.002, 0.02), 0.004, 1.0)  # the letter lights
        return norm(out, 0.75)
    if kind == 'charge':                      # ends 10 ms before Enter: the silence in front of the hit is the punch
        d = float(c.get('d', 0.24))
        t = t_(d)
        f = 280 + 1500 * (t / d) ** 1.6
        x = np.sin(2 * np.pi * np.cumsum(f) / SR) * (0.25 + 0.75 * t / d) ** 1.5
        x += 0.35 * norm(buzz(d, 100, 6000), 1) * (t / d) ** 2
        x += 0.25 * crackle(d, np.interp(t, [0, d], [20, 400]), rng) * (t / d)
        return norm(x * np.minimum(1, (d - t) / 0.012), 0.55)
    if kind == 'click':                       # Enter: a contactor slams shut (the music's anchor)
        out = np.zeros(int(0.35 * SR))
        t = t_(0.2)
        mix_at(out, np.sin(2 * np.pi * 92 * t * (1 - 0.25 * t / 0.2)) * np.exp(-t * 18), 0, 0.9)
        mix_at(out, norm(bp(rng.standard_normal(int(0.06 * SR)), 900, 4500), 1) * env_ad(int(0.06 * SR), 0.0005, 0.012), 0, 0.8)
        mix_at(out, click(2300, 0.04, rng, body=0.8), 0.001, 0.8)
        return norm(out, 0.95)
    if kind == 'surge':
        L = 1.3
        t = t_(L)
        out = np.zeros(len(t))
        # zap: a bright down-chirp with ring modulation
        dz = 0.32; tz = t_(dz)
        fz = 220 + 2600 * np.exp(-tz * 11)
        z = np.sin(2 * np.pi * np.cumsum(fz) / SR) * np.sign(np.sin(2 * np.pi * np.cumsum(fz * 0.5) / SR))
        mix_at(out, norm(lp(z, 7000), 1) * np.exp(-tz * 9), 0, 0.55)
        # crackle burst and a white flash of noise
        mix_at(out, norm(crackle(0.6, np.interp(t_(0.6), [0, 0.1, 0.6], [4000, 700, 20]), rng, 700, 11000), 1) * np.exp(-t_(0.6) * 9), 0, 0.6)
        mix_at(out, norm(hp(rng.standard_normal(int(0.06 * SR)), 2500), 1) * env_ad(int(0.06 * SR), 0.0005, 0.018), 0, 0.3)
        # sub boom (kept under the crackle: a huge sub peak only feeds the limiter) + a mid thunk that carries the punch
        fb = 58 * np.exp(-t * 1.4) + 32
        boom = np.sin(2 * np.pi * np.cumsum(fb) / SR) * env_ad(len(t), 0.003, 0.30)
        out += 0.45 * boom
        th = t_(0.16)
        mix_at(out, np.sin(2 * np.pi * 130 * th * (1 - 0.3 * th / 0.16)) * env_ad(len(th), 0.001, 0.045), 0, 0.7)
        return norm(out, 0.98)
    if kind == 'sparks':
        L = 0.75
        t = t_(L)
        x = crackle(L, np.interp(t, [0, 0.08, 0.35, L], [1600, 700, 120, 5]), rng, 2500, 12000, 0.0016)
        s = bp(rng.standard_normal(len(t)), 5000, 11000) * np.exp(-t * 4) * 0.25
        return norm((x + s) * np.minimum(1, t / 0.004), 0.6)
    if kind == 'whoosh':
        L = 0.8
        t = t_(L)
        n = rng.standard_normal(len(t))
        # band follows the camera: fast kick, long landing
        k = t / L
        fc = 500 + 2800 * np.exp(-((k - 0.18) / 0.16) ** 2) + 300 * (1 - k)
        out = np.zeros(len(t)); blk = 960
        sos_state = None
        for i in range(0, len(t), blk):
            f0 = fc[i]
            sos = butter(2, [max(80, f0 * 0.55), min(SR / 2 - 200, f0 * 1.7)], btype='band', fs=SR, output='sos')
            if sos_state is None:
                sos_state = sosfilt_zi(sos) * 0
            y, sos_state = sosfilt(sos, n[i:i + blk], zi=sos_state)
            out[i:i + blk] = y
        e = (np.minimum(1, t / 0.035) * np.exp(-np.maximum(0, t - 0.12) / 0.22))
        return norm(out * e, 0.7)
    if kind == 'pop':
        p = int(c.get('p', 0))
        L = 0.3
        out = np.zeros(int(L * SR))
        tp_ = t_(0.07)
        f = (520 + 70 * p) * (1 + 0.9 * np.exp(-tp_ * 90))
        pok = np.sin(2 * np.pi * np.cumsum(f) / SR) * env_ad(len(tp_), 0.0008, 0.018)
        mix_at(out, pok, 0, 0.55)
        mix_at(out, norm(buzz(0.22, 100, 4800), 1) * env_ad(int(0.22 * SR), 0.004, 0.07), 0.01, 0.45)
        mix_at(out, tink(2600 + 260 * p, 0.2, rng), 0.004, 0.22)
        mix_at(out, click(1700, 0.02, rng), 0, 0.35)
        return norm(out, 0.85)
    if kind == 'arm':
        p = int(c.get('p', 1))
        out = np.zeros(int(0.09 * SR))
        mix_at(out, click(1300 + 260 * p, 0.025, rng, body=0.3), 0, 0.9)
        mix_at(out, norm(buzz(0.07, 100, 3000), 0.3) * env_ad(int(0.07 * SR), 0.002, 0.025), 0.004, 1.0)
        return norm(out, 0.6)
    if kind == 'settle':
        L = 2.6
        t = t_(L)
        sh = sum(np.sin(2 * np.pi * f * t + i) * np.exp(-t * (1.2 + 0.4 * i)) for i, f in enumerate((2093, 2637, 3136, 3951)))
        return norm(sh * np.minimum(1, t / 0.08), 0.35)
    return None


SFX_GAIN_NEON = {'ign': 0.46, 'flick_off': 0.40, 'flick_on': 0.40, 'flick_dim': 0.30, 'tink': 0.28, 'key': 0.42,
                 'charge': 0.20, 'click': 0.40, 'surge': 0.72, 'sparks': 0.24, 'whoosh': 0.28, 'pop': 0.50, 'arm': 0.24,
                 'settle': 0.20, 'hum': 0.0}
EXEMPT_NEON = {'click', 'surge'}               # played as is (the template boosts the rest x1.8)


# ---------------------------------------------------------------- the hum of the transformer
def hum_bed(cues, total):
    n = int(round(total * SR))
    t = np.arange(n) / SR
    # level steps from the «hum» cues, smoothed (0.12 s)
    lv = np.zeros(n)
    hs = sorted((c['t'], c.get('g', 1)) for c in cues if c['k'] == 'hum')
    for i, (t0, g) in enumerate(hs):
        t1 = hs[i + 1][0] if i + 1 < len(hs) else total
        lv[int(t0 * SR):int(t1 * SR)] = g
    w = int(0.12 * SR)
    lv = np.convolve(lv, np.ones(w) / w, mode='same')
    # dropouts: the hum dips with every flick_off / flick_dim, swells on the surge
    dip = np.ones(n)
    for c in cues:
        if c['k'] in ('flick_off', 'flick_dim'):
            i0 = int(c['t'] * SR); i1 = min(n, i0 + int(0.085 * SR))
            dip[i0:i1] = np.minimum(dip[i0:i1], 0.25 if c['k'] == 'flick_off' else 0.6)
        if c['k'] == 'surge':
            i0 = int(c['t'] * SR); seg = np.arange(min(n - i0, int(0.6 * SR))) / SR
            dip[i0:i0 + len(seg)] *= 1 + 1.4 * np.exp(-seg / 0.18)
    dip = np.convolve(dip, np.ones(240) / 240, mode='same')
    f = 100.0
    tone = sum(a * np.sin(2 * np.pi * f * k * t + 0.7 * k) for k, a in ((1, 1.0), (2, 0.55), (3, 0.32), (4, 0.18), (6, 0.08)))
    rect = np.abs(np.sin(2 * np.pi * 50 * t)) ** 4
    rect = bp(rect - rect.mean(), 250, 2600) * 0.9
    fizz = bp(np.random.default_rng(5).standard_normal(n), 4500, 9500) * (0.6 + 0.4 * np.abs(np.sin(2 * np.pi * 50 * t)))
    x = 0.5 * norm(tone, 1) + 0.35 * norm(rect, 1) + 0.06 * norm(fizz, 1)
    out = x * lv * dip
    fade = int(0.6 * SR)
    out[-fade:] *= np.linspace(1, 0, fade)
    return out


# ---------------------------------------------------------------- synth-wave score
NOTE = {n: i for i, n in enumerate(['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'])}


def hz(name, octv):
    return 440.0 * 2 ** ((NOTE[name] + 12 * (octv + 1) - 69) / 12)


def saw(f, d, detune=0.0, phase=0.0):
    """PolyBLEP saw (no aliasing hiss on high notes)."""
    n = int(round(d * SR))
    dt = f * (1 + detune) / SR
    ph = (phase + dt * np.arange(n)) % 1.0
    y = 2 * ph - 1
    m1 = ph < dt
    x = ph[m1] / dt
    y[m1] -= x + x - x * x - 1
    m2 = ph > 1 - dt
    x = (ph[m2] - 1) / dt
    y[m2] -= x * x + x + x + 1
    return y


def lp_sweep(x, f_of_t, order=2, blk=480):
    out = np.empty_like(x); zi = None
    for i in range(0, len(x), blk):
        fc = float(np.clip(f_of_t(i / SR), 40, SR / 2 - 500))
        sos = butter(order, fc, btype='low', fs=SR, output='sos')
        if zi is None:
            zi = sosfilt_zi(sos) * 0
        out[i:i + blk], zi = sosfilt(sos, x[i:i + blk], zi=zi)
    return out


def kick(d=0.42):
    t = t_(d)
    f = 46 + 95 * np.exp(-t * 28)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * env_ad(len(t), 0.001, 0.16) + 0.25 * np.sin(2 * np.pi * 1800 * t) * np.exp(-t * 300)


def snare(rng, d=0.3):
    t = t_(d)
    body = np.sin(2 * np.pi * 190 * t) * np.exp(-t * 28)
    nz = bp(rng.standard_normal(len(t)), 900, 7500)
    gate = np.where(t < 0.19, 1.0, np.exp(-(t - 0.19) / 0.012))     # 80s gated reverb: a flat tail, cut short
    tail = bp(rng.standard_normal(len(t)), 600, 6000) * 0.45 * gate * np.exp(-t * 3)
    return 0.6 * body + nz * np.exp(-t * 22) + tail


def hat(rng, d=0.05):
    t = t_(d)
    return hp(rng.standard_normal(len(t)), 7000) * np.exp(-t * 90)


CHORDS = {'Am9': [('A', 2), ('E', 3), ('B', 3), ('C', 4), ('E', 4)], 'Fmaj7': [('F', 2), ('C', 3), ('E', 3), ('A', 3), ('C', 4)],
          'G6': [('G', 2), ('D', 3), ('E', 3), ('B', 3), ('D', 4)], 'Cadd9': [('C', 3), ('G', 3), ('D', 4), ('E', 4), ('G', 4)]}


def reverb(x, rng, length=1.8, decay=0.55, mix=0.22):
    n = int(length * SR)
    t = np.arange(n) / SR
    ir = rng.standard_normal(n) * np.exp(-t / decay) * np.minimum(1, t / 0.01)
    ir = lp(ir, 6000)
    ir /= np.sqrt(np.sum(ir ** 2))
    from scipy.signal import fftconvolve
    wet = fftconvolve(x, ir)[:len(x)]
    return (1 - mix) * x + mix * wet * 1.4


def neon_music(timing, anchor, bpm):
    """Synth-wave bed. Bar lines on the turn (anchor) and on the poster: bpm = 240 / (poster - anchor).
    A: cold pad Am9, filtered (0..anchor-bar); B: + 16th arpeggio and a low drone (the bar before the turn);
    C: after the turn — kick, gated snare, 8th bass, pad opens, Fmaj7 -> G6; D: poster — Cadd9 rings, drums stop."""
    total = timing['duration']
    rng = np.random.default_rng(23)
    beat = 60.0 / bpm; bar = 4 * beat
    start = max(0.0, anchor - bar)            # the bar before the turn: the arpeggio enters here
    poster = anchor + bar
    n = int(round((total + 2) * SR))
    pad = np.zeros(n); arp = np.zeros(n); bass = np.zeros(n); drums = np.zeros(n); lead = np.zeros(n)

    def chord_at(t):
        if t < anchor:
            return 'Am9'
        if t < anchor + bar / 2:
            return 'Fmaj7'
        if t < poster:
            return 'G6'
        return 'Cadd9'

    # pad: per chord segment, 3 detuned saws per note, low-passed (opens after the turn)
    segs = [(0.0, anchor, 'Am9'), (anchor, anchor + bar / 2, 'Fmaj7'), (anchor + bar / 2, poster, 'G6'), (poster, total + 1.5, 'Cadd9')]
    for (a, b, ch) in segs:
        d = b - a + 0.6
        x = np.zeros(int(round(d * SR)))
        for (nm, o) in CHORDS[ch]:
            f = hz(nm, o)
            for dt in (-0.006, 0.0, 0.0061):
                x += saw(f, d, dt, rng.random()) / 3
        x /= len(CHORDS[ch])
        e = np.minimum(1, np.arange(len(x)) / (0.25 * SR)) * np.minimum(1, (len(x) - np.arange(len(x))) / (0.5 * SR))
        mix_at(pad, x * e, a, 1.0)
    cut = lambda t: 650 if t < start else (650 + 500 * (t - start) / max(0.1, anchor - start) if t < anchor else (2600 if t < poster else 2600 * np.exp(-(t - poster) / 2.2) + 900))
    pad = lp_sweep(pad, cut)
    # arpeggio: 16ths through the chord, plucked saw, dotted-8th echo
    step = beat / 4
    t = start if start > 0 else 0.0
    k = 0
    while t < poster - 1e-6:
        ch = CHORDS[chord_at(t + 1e-4)]
        notes = [hz(nm, o + 1) for nm, o in ch[1:]]
        f = notes[[0, 1, 2, 3, 2, 1, 3, 1][k % 8]]
        d = 0.22
        x = saw(f, d, 0.0, 0.0) * env_ad(int(d * SR), 0.003, 0.07)
        mix_at(arp, x, t, 0.55 if t < anchor else 0.75)
        t += step; k += 1
    arp_cut = lambda t: 1300 if t < anchor else 3400
    arp = lp_sweep(arp, arp_cut)
    echo = np.zeros_like(arp); dly = int(0.75 * beat * SR)
    echo[dly:] += 0.42 * arp[:-dly]; echo[2 * dly:] += 0.18 * arp[:-2 * dly]
    arp = arp + echo
    # drone A1 under the cold part, fades into the turn
    td = t_(anchor + 0.3)
    drone = (saw(hz('A', 1), anchor + 0.3, 0.0) + saw(hz('A', 1), anchor + 0.3, 0.004)) * 0.5
    drone *= np.minimum(1, td / 1.2) * np.where(td < anchor, 1.0, np.exp(-(td - anchor) / 0.08))
    mix_at(bass, lp(drone, 380) * 0.8, 0, 1.0)
    # after the turn: kick on beats, gated snare on 2 and 4, hats on 8ths, bass 8ths with the kick ducking it
    for b in range(4):
        tb = anchor + b * beat
        mix_at(drums, kick(), tb, 1.0)
        if b % 2 == 1:
            mix_at(drums, snare(rng), tb, 0.55)
        for h in range(2):
            mix_at(drums, hat(rng), tb + h * beat / 2, 0.16 if h else 0.1)
    for b in range(8):
        tb = anchor + b * beat / 2
        ch = CHORDS[chord_at(tb + 1e-4)]
        f = hz(ch[0][0], 1) * (2 if b % 2 else 1)
        sw = saw(f, beat / 2 * 0.9, 0.0) + 0.5 * saw(f * 1.003, beat / 2 * 0.9, 0.0)
        x = lp(sw, 700) * env_ad(len(sw), 0.004, 0.18)        # one length for both (round vs int differ by a sample)
        mix_at(bass, x, tb, 0.55)
    # poster: one soft kick + a long lead note over Cadd9
    mix_at(drums, kick(0.6), poster, 0.7)
    tl = t_(total - poster + 0.4)
    ld = (saw(hz('G', 4), len(tl) / SR, 0.0) + saw(hz('G', 4), len(tl) / SR, 0.005)) * 0.5
    ld = lp(ld, 2200) * np.minimum(1, tl / 0.15) * (0.8 + 0.2 * np.sin(2 * np.pi * 5.2 * tl) * np.minimum(1, tl / 0.8)) * np.exp(-tl / 3.5)
    mix_at(lead, ld, poster, 0.3)
    mus = 0.30 * pad + 0.17 * arp + 0.26 * bass + 0.30 * drums + lead
    # the cold part is the quiet part, but not a hole: +2.5 dB before the turn keeps the dynamic range inside what
    # a -15 LUFS mix with a -2 dBTP ceiling can hold without brick-walling the second half
    tt = np.arange(len(mus)) / SR
    mus *= np.where(tt < anchor - 0.02, 1.33, 1.0)
    mus = reverb(mus, rng)
    return mus[:int(round(total * SR))], [(0.0, 'A'), (max(0.0, start), 'B'), (anchor, 'C'), (poster, 'D')], max(0.0, start)
