"""Chip sound for the «Пиксель-арт» style: an NES-like sound chip written as code, then effects and a score on it.

Channels (as on the NES APU / PICO-8): two PULSE waves (duty 12.5 / 25 / 50 %), a 4-bit stepped TRIANGLE (32 steps per
period, 16 levels — the triangle of the 2A03 has no volume control: notes start and stop), and NOISE from a 15-bit LFSR
(long mode = hiss, short 93-step mode = metallic). Everything that changes during a note — volume, pitch sweeps,
arpeggios, vibrato — changes in 60 Hz frame steps, like a game's sound driver; volumes are 0..15. Waves are generated 4x
oversampled and decimated (resample_poly), so high notes do not alias into a fizz.

    sfx(kind, cue) -> mono float array (None = unknown kind)       used by sound/synth_pixel.py
    music(timing, anchor_t) -> (buf, form, start)                  same contract as music() of the template synth.py
"""
import numpy as np
from scipy.signal import resample_poly

SR = 48000
OS = 4                       # oversampling
RATE = SR * OS
FR = 60.0                    # sound-driver frame rate: envelopes, sweeps, arpeggios

NOTE = {n: i for i, n in enumerate(['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'])}


def hz(name):
    """'A4' -> 440.0, 'C#5' -> ..."""
    n, o = (name[:-1], int(name[-1]))
    return 440.0 * 2 ** ((NOTE[n] + 12 * (o + 1) - 69) / 12)


# ---------- LFSR noise tables (15-bit, taps 0/1 = long, 0/6 = short) ----------
def _lfsr(short):
    reg, out = 1, []
    for _ in range(32767 if not short else 93):
        b = (reg ^ (reg >> (6 if short else 1))) & 1
        reg = (reg >> 1) | (b << 14)
        out.append(1.0 if reg & 1 else -1.0)
    return np.array(out)


NOISE_LONG, NOISE_SHORT = _lfsr(False), _lfsr(True)
TRI = np.array([15 - i for i in range(16)] + list(range(16)), float) / 7.5 - 1.0    # 32 steps, 16 levels


def per_frame(fn, d):
    """Values of fn(frame) held for each 1/60 s frame -> array at RATE, length d seconds."""
    n = int(round(d * RATE))
    nf = int(np.ceil(d * FR)) + 1
    vals = np.array([fn(k) for k in range(nf)], float)
    idx = np.minimum((np.arange(n) * FR / RATE).astype(int), nf - 1)
    return vals[idx]


def _phase(freq):
    return np.cumsum(freq) / RATE


def dec(x):
    return hp(resample_poly(x, 1, OS))


def hp(x, fc=37.0):
    """1st-order high-pass (the NES output has a 37 Hz one): removes the DC of the pulse waves (a 12.5 % pulse is
    -0.75 on average), so they do not eat headroom or bias the loudness meter."""
    if len(x) < 2:
        return x
    from scipy.signal import lfilter
    a = 1.0 / (1.0 + 2 * np.pi * fc / SR)
    return lfilter([a, -a], [1.0, -a], x)


def pulse(freq_fn, vol_fn, d, duty=0.5):
    """freq_fn(frame) -> Hz, vol_fn(frame) -> 0..15, duty 0.125 / 0.25 / 0.5."""
    f = per_frame(freq_fn, d)
    ph = _phase(f) % 1.0
    w = np.where(ph < duty, 1.0, -1.0)
    return dec(w * per_frame(vol_fn, d) / 15.0)


def triangle(freq_fn, d, gate=1.0):
    """4-bit triangle; gate = share of the note that sounds (the 2A03 triangle cannot fade, it stops)."""
    f = per_frame(freq_fn, d)
    ph = _phase(f) % 1.0
    w = TRI[np.minimum((ph * 32).astype(int), 31)]
    n = len(w)
    w[int(n * gate):] = 0.0
    return dec(w)


def noise(rate_fn, vol_fn, d, short=False):
    """rate_fn(frame) = LFSR clock in Hz (higher = brighter), vol_fn(frame) 0..15."""
    seq = NOISE_SHORT if short else NOISE_LONG
    r = per_frame(rate_fn, d)
    pos = np.floor(np.cumsum(r) / RATE).astype(np.int64) % len(seq)
    return dec(seq[pos] * per_frame(vol_fn, d) / 15.0)


def decay(v0, frames, floor=0):
    """Volume envelope: v0 -> floor linearly over `frames` frames (stepped, integer volumes)."""
    return lambda k: max(floor, round(v0 - (v0 - floor) * min(1.0, k / max(1, frames))))


def place(buf, x, t, g=1.0):
    i = int(round(t * SR))
    if i >= len(buf) or i + len(x) <= 0:
        return
    j = min(len(buf), i + len(x))
    buf[max(0, i):j] += g * x[max(0, -i):j - i]


def add(*xs):
    out = np.zeros(max(len(x) for x in xs))
    for x in xs:
        out[:len(x)] += x
    return out


def seq_notes(notes, frames_each, duty, vol_fn_for, tail=0):
    """A pulse arpeggio/jingle: notes played one after another, frames_each frames per note."""
    d = (len(notes) * frames_each + tail) / FR
    def f(k):
        return hz(notes[min(len(notes) - 1, k // frames_each)])
    return pulse(f, vol_fn_for, d, duty)


# ---------- effects ----------
PENTA = ['A4', 'C5', 'D5', 'E5', 'G5', 'A5', 'C6', 'D6', 'E6', 'G6', 'A6', 'C7', 'D7', 'E7']


def sfx(kind, c=None):
    c = c or {}
    if kind == 'build':                                   # one blip per drawing while the logo blocks land
        n = int(c.get('n', 12)); out = np.zeros(int((n / 12 + 0.2) * SR))
        for k in range(n):
            b = pulse(lambda f, k=k: hz(PENTA[k % len(PENTA)]), decay(11, 3), 0.06, 0.125)
            place(out, b, k / 12, 0.8)
        return out
    if kind == 'shine':                                   # glint across the logo: fast rising arpeggio + echo
        x = seq_notes(['C6', 'E6', 'G6', 'C7', 'E7'], 2, 0.25, decay(12, 22, 0), tail=12)
        return add(x, np.concatenate([np.zeros(int(0.11 * SR)), 0.35 * x]))
    if kind == 'start':                                   # START pressed: the classic confirmation jingle
        notes = ['G5', 'C6', 'E6', 'G6', 'C7']
        x = seq_notes(notes, 2, 0.5, lambda k: 13 if k < 10 else max(0, 13 - (k - 10) * 2), tail=6)
        tri = triangle(lambda k: hz('C4'), 0.25, gate=0.8)
        return add(x, 0.6 * tri)
    if kind == 'whoosh':                                  # the logo flies off: rising noise
        return noise(lambda k: 1500 * 1.18 ** k, lambda k: [3, 6, 9, 10, 10, 9, 8, 6, 4, 3, 2, 1, 0][min(12, k)], 0.22)
    if kind == 'open':                                    # the box unrolls: pulse sweep up
        return pulse(lambda k: 300 * 1.25 ** min(k, 6), decay(12, 9), 0.16, 0.25)
    if kind == 'type':                                    # text blip at the cue's pitch
        p = float(c.get('p', 660))
        return pulse(lambda k: p, lambda k: [12, 9, 5, 0][min(3, k)], 0.065, 0.5)
    if kind == 'arrow':                                   # ▼ prompt appears: two tiny ticks
        return seq_notes(['A6', 'E7'], 2, 0.125, lambda k: [10, 9, 8, 6, 3, 0][min(5, k)], tail=2)
    if kind == 'enter':                                   # select: two quick notes
        return seq_notes(['B5', 'E6'], 3, 0.25, lambda k: 13 if k < 4 else max(0, 13 - (k - 4) * 2), tail=4)
    if kind == 'click':                                   # the turn anchor: a hard click
        return add(noise(lambda k: 12000, lambda k: [15, 8, 0][min(2, k)], 0.05, short=True),
                   pulse(lambda k: 1568, lambda k: [12, 6, 0][min(2, k)], 0.05, 0.125))
    if kind == 'boom':                                    # the strike: crack + fast noise burst + low rumble + bass drop
        # loud only for ~0.1 s (the onset sits on the picture), then a quiet rumble: the beam (+83 ms), the materialising
        # (+250 ms) and the landing (+417 ms) must be heard on their own
        crack = noise(lambda k: 7000, lambda k: [15, 12, 8, 4, 0][min(4, k)], 0.08, short=True)
        burst = noise(lambda k: max(600, 9000 * 0.7 ** k), lambda k: [15, 15, 11, 8, 5, 4, 0][min(6, k)], 0.12)
        rumble = noise(lambda k: 420, lambda k: max(0, 5 - k // 5), 0.5)
        kick = triangle(lambda k: max(38, 220 * 0.72 ** k), 0.11)
        return add(0.7 * crack, 0.95 * burst, 0.9 * rumble, 1.0 * kick)
    if kind == 'zap':                                     # teleport beam: falling pulse sweep
        return pulse(lambda k: max(180, 1700 * 0.8 ** k), lambda k: max(0, 15 - k), 0.16, 0.25)
    if kind == 'warp':                                    # materialise: one fast rising arpeggio (1 note per frame)
        notes = ['C5', 'E5', 'G5', 'C6', 'E6', 'G6', 'C7', 'E7']
        return seq_notes(notes, 1, 0.125, lambda k: 13 if k < 8 else max(0, 13 - (k - 8) * 4), tail=2)
    if kind == 'land':                                    # the hero lands: triangle thud + noise puff
        return add(triangle(lambda k: max(45, 160 * 0.75 ** k), 0.12), 0.5 * noise(lambda k: 3000, decay(10, 4), 0.07))
    if kind == 'swish':                                   # a wave: little bright up-chirp
        return pulse(lambda k: 990 * 1.15 ** min(k, 5), lambda k: [13, 13, 12, 10, 7, 4, 2, 0][min(7, k)], 0.13, 0.25)
    if kind == 'drop':                                    # a title letter lands: pitched «bling»
        p = float(c.get('p', 784))
        return pulse(lambda k: p if k < 2 else p * 2, lambda k: 13 if k < 2 else max(0, 13 - 3 * (k - 2)), 0.11, 0.5)
    if kind == 'tick':                                    # brand typing
        return pulse(lambda k: 2093, lambda k: [14, 12, 7, 0][min(3, k)], 0.06, 0.25)
    if kind == 'sparkle':                                 # shine across the poster title
        x = seq_notes(['E7', 'B6', 'G#6', 'E7', 'B6', 'E7', 'G#7'], 2, 0.125, lambda k: max(0, 10 - k // 3), tail=10)
        return add(x, np.concatenate([np.zeros(int(0.09 * SR)), 0.3 * x]))
    return None


# ---------- music: one score on the same chip, tempo from the film ----------
CHORD = {'Am': ['A', 'C', 'E'], 'F': ['F', 'A', 'C'], 'G': ['G', 'B', 'D'], 'C': ['C', 'E', 'G'], 'Em': ['E', 'G', 'B'],
         'Dm': ['D', 'F', 'A']}


def music(timing, anchor_t):
    """Bar = turn -> poster (one 4/4 bar, 92.9 bpm at this film): bar lines fall on the turn and on the poster.
    A (title, night): triangle bass in 8ths + a cold 12.5 % arpeggio of Am, cut dead when START is pressed (as games do);
    B (code): a ticking bass and hats, a snare roll into the turn; C (after the turn, warm): C major, 16th arps,
    lead melody on the 50 % pulse, triangle octaves, noise drums; D (poster): the final chord as a fast chip arpeggio
    ringing out, triangle root, crash."""
    total = timing['duration']
    sc = {s['name']: s for s in timing['scenes']}
    t_s2 = np.ceil(sc['s2_code']['start'] * 12 - 1e-6) / 12           # 2.417
    t_poster = np.ceil(sc['s4_poster']['start'] * 12 - 1e-6) / 12      # 7.000
    t_start = t_s2 - 4 / 12                                            # START pressed (2.083)
    bar = t_poster - anchor_t
    beat = bar / 4
    s16 = beat / 4
    start = anchor_t - np.ceil(anchor_t / bar) * bar                    # first bar line (may be < 0)
    buf_p1 = np.zeros(int((total + 4) * SR)); buf_p2 = np.zeros_like(buf_p1); buf_tr = np.zeros_like(buf_p1); buf_no = np.zeros_like(buf_p1)

    def at(bar_i, step):                                                # time of 16th `step` in bar `bar_i`
        return start + bar_i * bar + step * s16

    # --- A: title (bars whose time < START) ---
    nbars = int(np.ceil((total - start) / bar)) + 1
    for bi in range(nbars):
        for st in range(16):
            t = at(bi, st)
            if t < 0 or t >= t_start:
                continue
            if st % 2 == 0:                                             # bass 8ths: A2 A3 alternating, E2 in the second half
                root = 'A' if st < 8 else 'E'
                place(buf_tr, triangle(lambda k, n=f'{root}{2 + (st // 2) % 2}': hz(n), s16 * 2, gate=0.7), t, 1.0)
            arp = ['A4', 'C5', 'E5', 'A5'][st % 4]                      # cold arpeggio, quiet
            place(buf_p1, pulse(lambda k, n=arp: hz(n), decay(6, 8, 1), s16 * 0.95, 0.125), t, 1.0)
            if st in (0, 6, 8, 12) and t >= 0.2:                        # a sparse lead motif
                n = {0: 'E5', 6: 'D5', 8: 'C5', 12: 'B4'}[st]
                place(buf_p2, pulse(lambda k, n=n: hz(n) * (1 + 0.006 * np.sin(k * 0.9)), decay(7, 20, 1), s16 * 2.6, 0.5), t, 1.0)

    # --- B: code (s2 to the turn): ticking bass, hats, snare roll into the turn ---
    t = t_s2
    k8 = 0
    while t < anchor_t - 1e-6:
        place(buf_tr, triangle(lambda k: hz('A2'), beat / 2, gate=0.35), t, 0.8)
        place(buf_no, noise(lambda k: 14000, lambda k: [5, 2, 0][min(2, k)], 0.05), t + beat / 4, 1.0)
        t += beat / 2; k8 += 1
    # a quiet night hum under the code scene (pulse 12.5 %, A3 + E4 slowly alternating): no digital holes between ticks
    hum_d = anchor_t - t_s2
    place(buf_p2, pulse(lambda k: hz('A3') if (k // 20) % 2 == 0 else hz('E4'), lambda k: 3, hum_d, 0.125), t_s2, 1.0)
    roll0 = anchor_t - beat * 1.0
    n_roll = 8
    for i in range(n_roll):                                             # 16th snare roll, crescendo
        tt = roll0 + i * beat / 8
        place(buf_no, noise(lambda k: 5500, decay(4 + i, 5), 0.09), tt, 1.0)

    # --- C: after the turn, warm, one bar to the poster ---
    # beat 1 belongs to the strike (boom, beam, materialise, land: kick + bass only); arps, lead and hats enter on beat 2
    prog = ['C', 'C', 'F', 'G']                                         # chord per beat
    lead = {4: ('G5', 2), 6: ('C6', 2), 8: ('E6', 2), 10: ('G6', 2), 12: ('A6', 1), 13: ('G6', 1), 14: ('E6', 1), 15: ('D6', 1)}
    bi_turn = int(round((anchor_t - start) / bar))
    for st in range(16):
        t = at(bi_turn, st)
        ch = CHORD[prog[st // 4]]
        notes = [f'{ch[0]}5', f'{ch[1]}5', f'{ch[2]}5', f'{ch[0]}6']
        if st >= 4:
            place(buf_p1, pulse(lambda k, n=notes[st % 4]: hz(n), decay(7, 8, 1), s16 * 0.95, 0.25), t, 1.0)
        if st % 2 == 0:
            o = 2 + (st // 2) % 2
            place(buf_tr, triangle(lambda k, n=f'{ch[0]}{o}': hz(n), s16 * 2, gate=1.0), t, 1.0)       # legato: no hole at the landing
        if st in lead:
            n, ln = lead[st]
            place(buf_p2, pulse(lambda k, n=n: hz(n) * (1 + (0.008 * np.sin(k * 0.8) if k > 6 else 0)), decay(10, int(ln * s16 * FR * 1.5), 4), s16 * ln * 0.98, 0.5), t, 1.0)
        if st % 8 == 0 and st > 0:                                      # kick (beat 3; beat 1 is the boom's own kick)
            place(buf_tr, triangle(lambda k: max(45, 180 * 0.72 ** k), 0.11), t, 0.9)
            place(buf_no, noise(lambda k: 900, decay(10, 4), 0.06), t, 1.0)
        if st % 8 == 4:                                                 # snare
            place(buf_no, noise(lambda k: 6000, decay(12, 7), 0.13), t, 1.0)
        if st % 2 == 1 and st >= 4:                                     # hats
            place(buf_no, noise(lambda k: 15000, lambda k: [6, 3, 0][min(2, k)], 0.04), t, 1.0)

    # --- D: poster: final chord as a chip arpeggio (one note per frame) ringing out ---
    d_end = total - t_poster
    ch9 = ['C5', 'E5', 'G5', 'B5', 'D6']
    place(buf_p1, pulse(lambda k: hz(ch9[k % 5]), lambda k: max(0, 11 - k // 14), d_end, 0.25), t_poster, 1.0)
    place(buf_p2, pulse(lambda k: hz('C6') * (1 + 0.01 * np.sin(k * 0.7)), lambda k: max(0, 12 - k // 13), d_end, 0.5), t_poster, 1.0)
    place(buf_tr, triangle(lambda k: hz('C3'), 1.6, gate=1.0), t_poster, 1.0)
    place(buf_no, noise(lambda k: 4000, lambda k: max(0, 9 - k // 10), 1.6), t_poster, 1.0)

    mix = 0.20 * buf_p1 + 0.24 * buf_p2 + 0.42 * buf_tr + 0.16 * buf_no
    mix = mix[:int(total * SR)]
    form = [(0.0, 'A'), (float(t_s2), 'B'), (float(anchor_t), 'C'), (float(t_poster), 'D')]
    return mix, form, float(start)
