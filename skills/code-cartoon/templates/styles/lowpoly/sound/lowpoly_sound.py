"""Low-poly style sound recipes for sound/synth.py (checked BEFORE the template recipes) + the lo-fi music bed.

Effects are crystalline: every shard lock is a tiny glass-bar plink (inharmonic free-bar modes 1 / 2.756 / 5.404 / 8.933,
modes above 19 kHz dropped — no aliasing), the Enter is a key press + glass shatter + a warm sub, the shards fall into the
lake as water plips. Music: a soft lo-fi synth bed at 92.9 bpm — the bar is (poster - turn) = 2.583 s, so bar lines fall
exactly on the turn (4.417 s) and on the poster (7.0 s); intro pad from 0, boom-bap drums from the bar before the turn,
a one-beat drop on the shatter, Cmaj9 rings under the poster. Lo-fi = low-pass 2.9 kHz, wow 0.25 %, tape tanh, vinyl crackle.
"""
import numpy as np

SR = 48000
NOTE = {n: i for i, n in enumerate(['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'])}
PENTA_HI = [1047, 1175, 1319, 1568, 1760, 2093, 2349, 2637, 3136, 3520, 4186, 4699]


def hz(name, octv):
    return 440.0 * 2 ** ((NOTE[name] + 12 * (octv + 1) - 69) / 12)


def t_(d):
    return np.arange(int(d * SR)) / SR


def norm(x, peak=1.0):
    m = np.max(np.abs(x)) or 1.0
    return x / m * peak


def add(*xs):
    """Sum signals of different lengths (zero-padded): a plain + fails (pitfalls 69)."""
    out = np.zeros(max(len(x) for x in xs))
    for x in xs:
        out[:len(x)] += x
    return out


def place(buf, x, i0, g=1.0):
    i0 = int(i0)
    if i0 >= len(buf) or i0 + len(x) <= 0:
        return
    j = min(len(buf), i0 + len(x))
    buf[max(0, i0):j] += g * x[max(0, -i0):j - i0]


def bp(x, lo, hi):
    X = np.fft.rfft(x); f = np.fft.rfftfreq(len(x), 1 / SR)
    X[(f < lo) | (f > hi)] = 0
    return np.fft.irfft(X, len(x))


def crystal(f, d, tau, rng, bright=1.0, click=0.12):
    """A glass bar struck lightly: free-bar modes, higher modes die faster, 1.5 ms attack + a 2 ms tick."""
    t = t_(d)
    x = np.zeros(len(t))
    for m, a in ((1.0, 1.0), (2.756, 0.55 * bright), (5.404, 0.30 * bright), (8.933, 0.16 * bright)):
        if f * m > 19000:
            continue
        x += a * np.sin(2 * np.pi * f * m * (1 + 0.0015 * (rng.random() - 0.5)) * t + rng.random() * 6.283) * np.exp(-t / (tau / (0.55 + 0.45 * m)))
    x *= np.minimum(1, t / 0.0015)
    x += click * rng.standard_normal(len(t)) * np.exp(-t / 0.002)
    return norm(x)


def noise_sweep(d, f0, f1, rng, width=0.7, shape=None):
    """Band-passed noise whose centre moves f0 -> f1 (block-wise FFT band-pass, 1024-sample blocks with crossfade)."""
    n = int(d * SR)
    x = rng.standard_normal(n + 1024)
    out = np.zeros(n + 1024)
    win = np.hanning(2048)
    for i in range(0, n, 1024):
        k = i / max(1, n - 1)
        fc = f0 * (f1 / f0) ** k
        seg = x[i:i + 2048]
        if len(seg) < 2048:
            seg = np.pad(seg, (0, 2048 - len(seg)))
        y = bp(seg, fc * (1 - width / 2), fc * (1 + width / 2)) * win
        out[i:i + 2048] += y[:len(out[i:i + 2048])]
    out = out[:n]
    t = t_(d)[:n]
    env = shape(t) if shape else np.sin(np.pi * t / d) ** 2
    return norm(out * env)


# ------------------------------------------------------------------------------------------------ effects
def sfx(kind, c, rng):
    """Recipe per cue kind, or None (then the template recipe is tried). c = the cue {t, k, g, ...}."""
    t0 = float(c.get('t', 0))
    if kind == 'plink':                                   # a letter completes: one clear crystal note
        f = float(c.get('p', 2093))
        return norm(add(crystal(f, 1.1, 0.30, rng, 0.9), 0.35 * crystal(f / 2, 0.9, 0.22, rng, 0.5, 0.0)))
    if kind == 'glitter':                                 # every shard lock: a micro plink at its own frame
        ts = sorted(float(x) for x in c.get('ts', []))
        if not ts:
            return None
        step = max(1, len(ts) // 90)                      # <= ~90 audible events, the rest is the same texture
        ts = ts[::step]
        lo, hi = float(c.get('lo', 2000)), float(c.get('hi', 5000))
        pool = [f for f in PENTA_HI + [5274, 6272] if lo <= f <= hi] or PENTA_HI
        buf = np.zeros(int((ts[-1] - t0 + 0.4) * SR))
        for i, tt in enumerate(ts):
            if c.get('rise'):
                f = pool[min(len(pool) - 1, int(i / len(ts) * len(pool)))]
            else:
                f = pool[int(rng.random() * len(pool))]
            place(buf, crystal(f, 0.2, 0.045 + 0.03 * rng.random(), rng, 0.8, 0.05), (tt - t0) * SR, 0.18 + 0.2 * rng.random())
        return buf
    if kind == 'swirl':                                   # the glitter cloud: airy shimmer
        d = 2.3; t = t_(d)
        air = noise_sweep(d, 5200, 7600, rng, 0.9, lambda tt: np.minimum(1, tt / 0.25) * np.clip((d - tt) / 0.9, 0, 1))
        sh = sum(np.sin(2 * np.pi * f * t + rng.random() * 6) * (0.5 + 0.5 * np.sin(2 * np.pi * (3.1 + i) * t + i)) for i, f in enumerate([2093, 2637, 3136, 3951]))
        sh *= np.minimum(1, t / 0.3) * np.clip((d - t) / 1.0, 0, 1)
        return norm(0.55 * air + 0.12 * norm(sh))
    if kind == 'whoosh_down':                             # the title pours down into the panel
        return noise_sweep(0.62, 3600, 480, rng, 0.8)
    if kind == 'settle':                                  # the panel locks: two notes + a soft wooden tock
        buf = np.zeros(int(1.0 * SR))
        place(buf, crystal(1568, 0.8, 0.24, rng), 0, 0.6)
        place(buf, crystal(2093, 0.8, 0.22, rng), 0.03 * SR, 0.5)
        tt = t_(0.12); place(buf, np.sin(2 * np.pi * 180 * tt) * np.exp(-tt / 0.025), 0, 0.5)
        return norm(buf)
    if kind == 'key':                                     # a soft key with a tiny glassy ping
        tt = t_(0.18)
        x = 0.8 * rng.standard_normal(len(tt)) * np.exp(-tt / 0.004)
        x = bp(x, 1500, 9000) + 0.6 * np.sin(2 * np.pi * 210 * tt) * np.exp(-tt / 0.012)
        x = norm(x) + 0.28 * crystal(2349 * (1 + 0.04 * (rng.random() - 0.5)), 0.18, 0.035, rng, 0.6, 0.0)
        return norm(x)
    if kind == 'shatter':                                 # Enter: the panel cracks and bursts into glass
        d = 1.0; buf = np.zeros(int(d * SR))
        crack = rng.standard_normal(int(0.012 * SR)) * np.exp(-t_(0.012) / 0.003)
        place(buf, norm(crack), 0, 1.0)
        spray = noise_sweep(0.55, 7500, 4200, rng, 1.0, lambda tt: np.exp(-tt / 0.13) * np.minimum(1, tt / 0.003))
        place(buf, spray, 0.002 * SR, 0.55)
        n = 46
        for i in range(n):
            dt = -0.11 * np.log(1 - rng.random() * 0.985)     # fragments: dense at first, thinning out
            f = 1900 + 5200 * rng.random()
            place(buf, crystal(f, 0.25, 0.02 + 0.05 * rng.random(), rng, 1.0, 0.08), (0.004 + dt) * SR, 0.22 + 0.3 * rng.random() * np.exp(-dt / 0.2))
        return norm(np.tanh(1.6 * norm(buf)))
    if kind == 'boom':                                    # warm sub under the shatter
        d = 0.7; tt = t_(d)
        f = 38 + 34 * np.exp(-tt / 0.08)
        x = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-tt / 0.26) * np.minimum(1, tt / 0.004)
        low = bp(rng.standard_normal(len(tt)), 30, 220) * np.exp(-tt / 0.1)
        return norm(x + 0.25 * norm(low))
    if kind == 'suck':                                    # the shards are pulled back in: rising air
        return noise_sweep(0.46, 420, 3200, rng, 0.8, lambda tt: (tt / 0.46) ** 1.6 * np.clip((0.46 - tt) / 0.04, 0, 1))
    if kind == 'lock':                                    # the hero is whole: crystal C-E-G-C
        buf = np.zeros(int(1.8 * SR))
        for i, f in enumerate([1047, 1319, 1568, 2093]):
            place(buf, crystal(f, 1.6, 0.42, rng, 0.8), i * 0.016 * SR, 0.5)
        tt = t_(0.15); place(buf, np.sin(2 * np.pi * 150 * tt) * np.exp(-tt / 0.03), 0, 0.45)
        return norm(buf)
    if kind == 'drips':                                   # leftover shards fall into the lake: water plips
        ts = sorted(float(x) for x in c.get('ts', []))
        if not ts:
            return None
        step = max(1, len(ts) // 40)
        ts = ts[::step]
        buf = np.zeros(int((ts[-1] - t0 + 0.3) * SR))
        for tt in ts:
            d = 0.07; u = t_(d)
            f = (520 + 500 * rng.random()) * (1 + 1.6 * u / d)        # a bubble resonance sweeps up
            x = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-u / 0.02) * np.minimum(1, u / 0.002)
            place(buf, x, (tt - t0) * SR, 0.25 + 0.35 * rng.random())
        return buf
    if kind == 'swish':                                   # the spatula waves
        return noise_sweep(0.3, 900, 2600, rng, 0.9)
    if kind == 'chime':                                   # the poster: Cmaj7 in glass, rings out
        buf = np.zeros(int(2.8 * SR))
        for i, f in enumerate([1047, 1319, 1568, 1976, 2637]):
            place(buf, crystal(f, 2.6, 0.75, rng, 0.7), i * 0.035 * SR, 0.42)
        tt = t_(2.6); place(buf, np.sin(2 * np.pi * 523.25 * tt) * np.exp(-tt / 1.0) * np.minimum(1, tt / 0.01), 0, 0.35)
        return norm(buf)
    return None


# ------------------------------------------------------------------------------------------------ lo-fi music bed
CHORD = {
    'Fmaj9': [('F', 3), ('A', 3), ('C', 4), ('E', 4), ('G', 4)],
    'Em7': [('E', 3), ('G', 3), ('B', 3), ('D', 4)],
    'Dm9': [('D', 3), ('F', 3), ('A', 3), ('C', 4), ('E', 4)],
    'G13': [('G', 3), ('B', 3), ('F', 4), ('A', 4), ('E', 5)],
    'Cmaj9': [('C', 3), ('E', 3), ('G', 3), ('B', 3), ('D', 4)],
}
ROOT = {'Fmaj9': ('F', 2), 'Em7': ('E', 2), 'Dm9': ('D', 2), 'G13': ('G', 2), 'Cmaj9': ('C', 2)}


def lowpass(x, fc, order=2):
    from scipy.signal import butter, lfilter
    b, a = butter(order, fc / (SR / 2))
    return lfilter(b, a, x)


def pad_tone(freqs, d, rng):
    """Detuned saw stack, low-passed: a warm synth pad."""
    t = t_(d)
    x = np.zeros(len(t))
    for f in freqs:
        for det in (-0.006, 0.0, 0.0065):
            ph = rng.random()
            x += 2 * ((f * (1 + det) * t + ph) % 1.0) - 1
    x /= max(1, len(freqs) * 3)
    return lowpass(x, 1300)


def rhodes(f, d, rng):
    t = t_(d)
    x = (np.sin(2 * np.pi * f * t) + 0.32 * np.sin(2 * np.pi * 2 * f * t + 0.5) + 0.08 * np.sin(2 * np.pi * 3 * f * t)) * np.exp(-t / 0.9)
    x *= (1 + 0.08 * np.sin(2 * np.pi * 4.2 * t)) * np.minimum(1, t / 0.004)
    return x


def kick(rng):
    t = t_(0.32); f = 42 + 70 * np.exp(-t / 0.035)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.13) * np.minimum(1, t / 0.002) + 0.06 * rng.standard_normal(len(t)) * np.exp(-t / 0.004)


def snare(rng):
    t = t_(0.25)
    n = bp(rng.standard_normal(len(t)), 1300, 6500) * np.exp(-t / 0.065)
    return 0.8 * norm(n) + 0.45 * np.sin(2 * np.pi * 185 * t) * np.exp(-t / 0.05)


def hat(rng, open_=False):
    t = t_(0.12 if open_ else 0.05)
    return norm(bp(rng.standard_normal(len(t)), 6500, 12000)) * np.exp(-t / (0.05 if open_ else 0.012))


def music(timing, anchor):
    total = float(timing['duration'])
    post = next((s['start'] for s in timing['scenes'] if s['name'].startswith('s4')), anchor + 2.583)
    bar = post - anchor
    beat = bar / 4
    b0 = anchor - bar                                   # the bar before the turn: drums start here
    rng = np.random.default_rng(11)
    n = int((total + 3) * SR)
    keys, padb, bass, drums = np.zeros(n), np.zeros(n), np.zeros(n), np.zeros(n)
    plan = [(0.0, b0, 'Fmaj9'), (b0, anchor, 'Em7'), (anchor, anchor + bar / 2, 'Dm9'), (anchor + bar / 2, post, 'G13'), (post, total, 'Cmaj9')]
    for a, b, ch in plan:
        freqs = [hz(nm, o) for nm, o in CHORD[ch]]
        d = (b - a) + 0.6
        p = pad_tone(freqs, d, rng)
        tt = t_(d)
        env = np.minimum(1, tt / (1.2 if a == 0 else 0.25)) * np.clip((d - tt) / 0.6, 0, 1)
        if ch == 'Cmaj9':
            env = np.minimum(1, tt / 0.08) * np.exp(-tt / 2.6)
        place(padb, p * env, a * SR, 0.5)
    # keys: a soft Rhodes chord at 0 (intro), then stabs on beat 1 and the "and" of 3; poster chord at post
    def stab(at, ch, g):
        for nm, o in CHORD[ch][1:4]:
            place(keys, rhodes(hz(nm, o + 1), 1.4, rng), at * SR + rng.random() * 0.008 * SR, g)
    stab(0.0, 'Fmaj9', 0.22)
    stab(0.0 + 2 * beat, 'Fmaj9', 0.14)
    for a, b, ch in plan[1:4]:
        k = a
        while k < b - 1e-6:
            stab(k, ch, 0.2); stab(k + 2.5 * beat, ch, 0.14) if k + 2.5 * beat < b else None
            k += bar
    stab(post, 'Cmaj9', 0.24)
    # bass: roots on 1 and 3 from b0, out on the drop, back on beat 2 after the turn
    for a, b, ch in plan[1:4]:
        nm, o = ROOT[ch]
        k = a
        while k < b - 1e-6:
            for off in (0.0, 2 * beat):
                at = k + off
                if anchor <= at < anchor + 0.9 * beat or at >= b:
                    continue
                tt = t_(beat * 1.6)
                place(bass, np.sin(2 * np.pi * hz(nm, o) * tt) * np.exp(-tt / 0.5) * np.minimum(1, tt / 0.01), at * SR, 0.55)
            k += bar
    nm, o = ROOT['Cmaj9']; tt = t_(2.8)
    place(bass, np.sin(2 * np.pi * hz(nm, o) * tt) * np.exp(-tt / 1.4) * np.minimum(1, tt / 0.01), post * SR, 0.5)
    # drums: boom-bap from b0; drop for one beat on the shatter; a last soft kick on the poster
    k = b0
    swing = 0.035 * beat
    while k < post - 1e-6:
        for bi in range(4):
            at = k + bi * beat
            if anchor <= at < anchor + beat:
                continue
            if bi in (0, 2) or (bi == 2 and k >= anchor):
                place(drums, kick(rng), at * SR, 0.75 if bi == 0 else 0.6)
            if bi in (1, 3):
                place(drums, snare(rng), at * SR, 0.42)
            for h in (0, 1):
                ht = at + h * beat / 2 + (swing if h else 0)
                if anchor <= ht < anchor + beat:
                    continue
                place(drums, hat(rng, open_=(bi == 3 and h == 1)), ht * SR, 0.12 if h else 0.18)
        if k >= anchor:
            place(drums, kick(rng), (k + 2.5 * beat) * SR, 0.45)      # the "and" of 3 after the turn: more bounce
        k += bar
    place(drums, kick(rng), post * SR, 0.55)
    # vinyl crackle
    crack = np.zeros(n)
    m = int(total * 9)
    for _ in range(m):
        i = int(rng.random() * (n - 200))
        crack[i:i + 60] += (rng.random() - 0.5) * np.exp(-np.arange(60) / 8.0)
    hiss = lowpass(rng.standard_normal(n), 4500) * 0.012
    # lo-fi: wow on the tonal parts, low-pass, tape saturation
    tone = keys + padb + bass
    tt = np.arange(n) / SR
    warp = tt + 0.0025 / (2 * np.pi * 0.55) * np.sin(2 * np.pi * 0.55 * tt)
    tone = np.interp(warp * SR, np.arange(n), tone)
    mix = lowpass(tone, 2900) + lowpass(drums, 7000) * 0.9 + 0.35 * crack + hiss
    mix = np.tanh(1.4 * mix) / 1.4
    mix[:int(0.05 * SR)] *= np.linspace(0, 1, int(0.05 * SR))
    form = [(0.0, 'intro Fmaj9'), (b0, 'groove Em7'), (anchor, 'drop -> Dm9 G13'), (post, 'Cmaj9 rings')]
    return mix[:int(total * SR)], form, b0


BPM = None  # filled by synth.py from the timing (60 / beat)
