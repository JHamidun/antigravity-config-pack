"""Claymation sound recipes and the music bed for the «Пластилин» style test (imported by sound/synth.py, checked BEFORE
the template recipes). Everything is synthesised here, nothing is sampled:
  plop (p = pitch Hz)  a soft wet «blup» that drops in pitch — every new roll of clay lands on a pentatonic note
  roll (d = seconds)   clay rolled / smeared on felt: low-passed friction noise with a rolling wobble
  press                a thumb presses the roll: a short squelch (band-pass sweep down) + a soft thump
  tap (p = factor)     a letter pressed into the clay card: muted thud + tiny click, squishy
  thock                the Enter key of clay: deeper, rounder press
  slap                 a slab slapped onto the wall: transient + body + wet tail
  fall                 a lump falling: short descending whistle
  splat                THE turn: crack + low body with pitch drop + wet splatter + sub boom
  sizzle               the splatted egg fries: hiss + crackle pops (the gag)
  wobble, stretch, boing, squish, flap, tick, pip (pizzicato at p Hz), pop (p = factor), swish, chord (final marimba chord)
Music: pizzicato + marimba, 92.9 bpm — bar lines exactly on the splat (4.417 s) and on the poster (7.0 s) (pitfall 138:
BPM = 240 / (poster - turn)); before the turn a quiet A minor (add9) pizzicato, after it a warm C - F - G marimba bar, from
the poster the final Cmaj9 rings out (the 'chord' cue)."""
import numpy as np

SR = 48000
H = {}            # helpers injected by synth.py: rng(), noise, bp, lp, norm, mix_at, t_, add, pluck, pop


def _t(d):
    return np.arange(int(d * SR)) / SR


def env_ad(d, a=0.003, k=20.0):
    t = _t(d)
    return np.minimum(1, t / max(a, 1e-4)) * np.exp(-t * k)


def chirp(f0, f1, d, curve=1.0):
    t = _t(d)
    f = f0 + (f1 - f0) * (t / d) ** curve
    return np.sin(2 * np.pi * np.cumsum(f) / SR)


def sweep_bp(x, f0, f1, q=0.6, seg=512):
    """time-varying band-pass (segment FFT), centre from f0 to f1 (log), width = centre * q"""
    bp = H['bp']
    out = np.zeros_like(x)
    for i in range(0, len(x), seg):
        k = i / max(1, len(x) - 1)
        fc = f0 * (f1 / f0) ** k
        out[i:i + seg] = bp(x[i:i + seg], fc * (1 - q / 2), fc * (1 + q / 2))
    return out


def marimba(f, d=1.6, vel=1.0):
    t = _t(d)
    x = (np.sin(2 * np.pi * f * t) * np.exp(-t * 3.2)
         + 0.32 * np.sin(2 * np.pi * f * 3.93 * t) * np.exp(-t * 11)
         + 0.10 * np.sin(2 * np.pi * f * 9.24 * t) * np.exp(-t * 24))
    return x * np.minimum(1, t / 0.0025) * vel


def pizz(f, d=0.7, bright=0.55):
    """plucked string: decaying partials + a short finger noise"""
    t = _t(d)
    x = sum((bright ** (k - 1)) / k * np.sin(2 * np.pi * f * k * t + 0.3 * k) * np.exp(-t * (5.5 + 3.2 * k)) for k in range(1, 7))
    x += 0.08 * H['bp'](H['noise'](d), 1500, 6000) * np.exp(-t * 90)
    return x * np.minimum(1, t / 0.002)


# ---------------------------------------------------------------- effects
def sfx(kind, c):
    rng, noise, bp, lp, norm, mix_at = H['rng'](), H['noise'], H['bp'], H['lp'], H['norm'], H['mix_at']
    p = float(c.get('p') or 0)
    if kind == 'plop':
        f = p or 660.0
        d = 0.16
        x = chirp(f * 1.7, f * 0.62, d, 0.45) * env_ad(d, 0.002, 26)
        x += 0.5 * chirp(f * 0.5, f * 0.3, d) * env_ad(d, 0.002, 34)
        x += 0.25 * bp(noise(d), 600, 3000) * env_ad(d, 0.001, 90)
        return norm(x, 0.8)
    if kind == 'roll':
        d = max(0.12, float(c.get('d') or 0.25)) + 0.06
        t = _t(d)
        x = lp(noise(d), 1100) + 0.3 * bp(noise(d), 1100, 2600)
        wob = 0.55 + 0.45 * np.sin(2 * np.pi * (7.5 + 2 * rng.random()) * t + rng.random() * 6) ** 2
        e = np.minimum(1, t / 0.03) * np.minimum(1, (d - t) / 0.06)
        return norm(x * wob * e, 0.4)
    if kind == 'press':
        d = 0.16
        x = sweep_bp(noise(d), 2200, 450, 0.7) * env_ad(d, 0.006, 18)
        x += 0.6 * chirp(150, 90, d) * env_ad(d, 0.003, 30)
        return norm(x, 0.6)
    if kind == 'tap':
        d = 0.11
        f = 210 * (p or 1.0)
        x = chirp(f * 1.3, f, d) * env_ad(d, 0.0015, 42) + 0.35 * bp(noise(d), 1200, 4500) * env_ad(d, 0.0008, 160)
        x += 0.25 * sweep_bp(noise(d), 1600, 500, 0.6) * env_ad(d, 0.004, 30)
        return norm(x, 0.75)
    if kind == 'thock':
        d = 0.22
        x = chirp(190, 120, d) * env_ad(d, 0.002, 22) + 0.5 * bp(noise(d), 900, 4000) * env_ad(d, 0.001, 110)
        x += 0.4 * sweep_bp(noise(d), 1800, 400, 0.6) * env_ad(d, 0.005, 16)
        return norm(x, 0.85)
    if kind == 'slap':
        d = 0.3
        x = bp(noise(d), 1500, 7500) * env_ad(d, 0.0005, 120)
        x += 0.8 * chirp(140, 85, d) * env_ad(d, 0.002, 20)
        x += 0.45 * sweep_bp(noise(d), 2400, 600, 0.8) * env_ad(d, 0.008, 14)
        return norm(x, 0.85)
    if kind == 'fall':
        d = 0.2
        x = chirp(1500, 520, d, 0.8) * np.sin(np.pi * _t(d) / d) ** 1.5
        x = x * (1 + 0.08 * np.sin(2 * np.pi * 24 * _t(d)))
        return norm(x, 0.35)
    if kind == 'splat':
        d = 0.75
        t = _t(d)
        crack = bp(noise(d), 1200, 8000) * env_ad(d, 0.0004, 140)
        body = chirp(130, 52, d, 0.5) * env_ad(d, 0.002, 9)
        wet = sweep_bp(noise(d), 3000, 380, 0.9) * env_ad(d, 0.004, 7) * (0.6 + 0.4 * np.sin(2 * np.pi * 31 * t) ** 2)
        sub = np.sin(2 * np.pi * 44 * t) * env_ad(d, 0.01, 5.5)
        drops = np.zeros(int(d * SR))
        for k in range(9):                                   # little blobs landing after the main hit
            tt = 0.07 + rng.random() * 0.33
            mix_at(drops, chirp(900 + 900 * rng.random(), 300, 0.05) * env_ad(0.05, 0.001, 60), tt, 0.18 + 0.12 * rng.random())
        x = 0.9 * crack + 1.0 * body + 0.75 * wet + 0.8 * sub + drops
        return norm(np.tanh(1.6 * x / np.max(np.abs(x))), 1.0)
    if kind == 'sizzle':
        d = 1.15
        t = _t(d)
        hiss = bp(noise(d), 3200, 11000) * (0.4 + 0.6 * np.abs(H['lp'](noise(d), 40)) / 1.5)
        pops = np.zeros(int(d * SR))
        for k in range(70):
            tt = rng.random() * (d - 0.02)
            mix_at(pops, bp(noise(0.004), 2500, 9000) * np.hanning(int(0.004 * SR)), tt, 0.3 + 0.7 * rng.random())
        e = np.minimum(1, t / 0.02) * np.exp(-t * 2.6)
        return norm((0.55 * hiss + pops) * e, 0.5)
    if kind == 'wobble':
        d = 0.45
        t = _t(d)
        f = 120 * (1 + 0.28 * np.sin(2 * np.pi * 11 * t) * np.exp(-t * 5))
        return norm(np.sin(2 * np.pi * np.cumsum(f) / SR) * env_ad(d, 0.005, 6), 0.6)
    if kind == 'stretch':
        d = 0.36
        t = _t(d)
        f = 170 + 260 * (t / d) ** 1.4
        ph = 2 * np.pi * np.cumsum(f) / SR
        x = np.sin(ph) + 0.35 * np.sin(2 * ph) + 0.2 * np.sin(3 * ph)
        x *= (0.7 + 0.3 * np.sin(2 * np.pi * 38 * t)) * np.sin(np.pi * t / d)
        return norm(x, 0.45)
    if kind == 'boing':
        d = 0.6
        t = _t(d)
        f = 310 * (1 + 0.42 * np.sin(2 * np.pi * 17 * t) * np.exp(-t * 6.5))
        x = np.sin(2 * np.pi * np.cumsum(f) / SR) * env_ad(d, 0.002, 5.2)
        x += 0.3 * bp(noise(d), 2000, 6000) * env_ad(d, 0.0005, 150)
        return norm(x, 0.7)
    if kind == 'squish':
        d = 0.22
        x = sweep_bp(noise(d), 2600, 520, 0.8) * env_ad(d, 0.01, 12)
        return norm(x, 0.55)
    if kind == 'flap':
        d = 0.3
        x = np.zeros(int(d * SR))
        for k, tt in enumerate((0.0, 0.09)):
            mix_at(x, bp(noise(0.12), 700, 4200) * env_ad(0.12, 0.004, 28), tt, 1.0 - 0.35 * k)
        return norm(x, 0.45)
    if kind == 'tick':
        d = 0.05
        return norm(np.sin(2 * np.pi * (2400 + 900 * rng.random()) * _t(d)) * env_ad(d, 0.0005, 120) + 0.3 * bp(noise(d), 2000, 8000) * env_ad(d, 0.0003, 200), 0.4)
    if kind == 'pip':
        return norm(pizz(p or 880, 0.55, 0.6), 0.7)
    if kind == 'pop':
        k = p or 1.0
        d = 0.1
        return norm(chirp(300 * k, 950 * k, d, 0.6) * env_ad(d, 0.003, 30), 0.7)
    if kind == 'swish':
        d = 0.4
        x = sweep_bp(noise(d), 500, 2600, 0.9) * np.sin(np.pi * _t(d) / d) ** 2
        return norm(x, 0.45)
    if kind == 'chord':                                      # the poster: Cmaj9 rolled on marimba + pizz, rings out
        d = 3.0
        out = np.zeros(int(d * SR))
        notes = [130.81, 196.0, 246.94, 329.63, 392.0, 587.33]      # C3 G3 B3 E4 G4 D5
        for k, f in enumerate(notes):
            mix_at(out, marimba(f, d - 0.03 * k, 0.9 - 0.06 * k), 0.028 * k, 0.5)
        mix_at(out, pizz(65.41, 2.0, 0.4), 0, 0.6)
        mix_at(out, marimba(1046.5, 2.0, 0.5), 0.18, 0.25)
        return norm(out, 0.9)
    if kind == 'click':                                      # bar-line anchor only (the cue has g = 0)
        return np.zeros(int(0.05 * SR))
    return None


# ---------------------------------------------------------------- music
def music(timing, anchor_t):
    """pizzicato + marimba bed; returns (buffer, form, start)"""
    rng, noise, bp, mix_at = H['rng'](), H['noise'], H['bp'], H['mix_at']
    total = timing['duration']
    post = next(s['start'] for s in timing['scenes'] if s['name'] == 's4_poster')
    bar = post - anchor_t                      # 2.583 s -> 92.9 bpm, bar lines on the turn and on the poster
    beat, e8 = bar / 4, bar / 8
    buf = np.zeros(int((total + 4) * SR))
    t0 = anchor_t - 2 * bar                    # -0.75 s: the bed starts with a pickup inside its first bar
    # section A (before the turn): A minor (add9), quiet pizzicato 8ths, cool and small
    A = [220.0, 329.63, 493.88, 523.25, 493.88, 329.63, 440.0, 329.63]          # A3 E4 B4 C5 B4 E4 A4 E4
    A2 = [174.61, 261.63, 392.0, 440.0, 392.0, 261.63, 349.23, 261.63]          # F3 C4 G4 A4 ... (second bar: Fmaj7)
    for b in range(2):
        notes = A if b == 0 else A2
        for k in range(8):
            t = t0 + b * bar + k * e8
            if t < 0.2:
                continue
            mix_at(buf, pizz(notes[k], 0.6, 0.5), t, 0.10 if k % 2 else 0.13)
        bass = 110.0 if b == 0 else 87.31
        for k in (0, 4):
            t = t0 + b * bar + k * e8
            if t >= 0.2:
                mix_at(buf, pizz(bass, 1.1, 0.35), t, 0.16)
    # section B (turn -> poster): warm marimba, C - F/C - G, brighter 8ths + soft shaker
    B = [(261.63, 329.63, 392.0, 523.25), (261.63, 349.23, 440.0, 523.25), (246.94, 293.66, 392.0, 493.88), (293.66, 392.0, 493.88, 587.33)]
    for k in range(8):
        t = anchor_t + k * e8
        ch = B[k // 2]
        mix_at(buf, marimba(ch[k % 4] * (2 if k % 4 == 3 else 1), 1.0, 0.8), t + 0.0, 0.16)
        if k % 2 == 0:
            mix_at(buf, pizz(ch[0] / 2, 0.9, 0.4), t, 0.15)
        sh = bp(noise(0.05), 5000, 11000) * np.exp(-np.arange(int(0.05 * SR)) / SR * 70)
        mix_at(buf, sh, t, 0.03 if k % 2 else 0.05)
    # a little pizzicato «run» up into the poster chord (on the last beat of the bar)
    for k, f in enumerate([392.0, 440.0, 493.88, 587.33]):
        mix_at(buf, pizz(f, 0.4, 0.6), anchor_t + 3 * beat + k * beat / 4, 0.09)
    form = [(0.0, 'A'), (anchor_t, 'B'), (post, 'C')]
    return buf[:int(total * SR)], form, max(0.0, t0)
