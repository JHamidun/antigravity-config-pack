"""A small, license-free sound-effects kit synthesized in code (numpy): the same idea as the skillry.dev videos whose
"soundtrack is code too, synthesized from sine waves and noise". Deterministic (fixed seed) -> the same files every run.

    python tools/sfx_synth.py                        # -> public/common/sfx/*.wav (48 kHz, 16-bit, stereo)
    python tools/sfx_synth.py --out <dir> --only whoosh,pop

Sounds and where the story template uses them (story.json "sfxAuto" / "sfx"):
    whoosh  0.5 s  filtered-noise sweep with a left→right pan   — a zoom starts, a panel changes
    pop     0.14 s pitch-dropping sine blip                      — a step's spotlight lands, a callout appears
    tick    0.05 s short click                                   — counters, list items, typing beats
    ding    1.2 s  bell partials                                 — a result, a correct answer
    rise    1.0 s  noise + sine riser, ends at its peak          — into the end card (cue it 1 s before)
    hit     0.35 s low thud with a transient                     — a big number or title lands
    type    0.03 s keyboard click                                — a typed prompt
Peaks at −3 dBFS (whoosh/rise −6 dBFS); levels in the mix are set per cue ("volume"). Loudness of the final mix is
normalized later by fix_av.py, so the kit only has to be consistent with itself.
"""
import argparse
import wave
from pathlib import Path

import numpy as np

SR = 48000
ROOT = Path(__file__).resolve().parents[1]
rng = np.random.default_rng(20260930)


def t_axis(dur):
    return np.arange(int(SR * dur)) / SR


def env_ad(n, attack, decay_tau):
    """Linear attack (s), exponential decay with time constant decay_tau (s)."""
    t = np.arange(n) / SR
    a = np.clip(t / max(attack, 1e-4), 0, 1)
    return a * np.exp(-np.maximum(t - attack, 0) / decay_tau)


def onepole_lowpass(x, cutoff):
    """Time-varying one-pole low-pass; cutoff is an array (Hz) the same length as x."""
    y = np.empty_like(x)
    acc = 0.0
    a = 1 - np.exp(-2 * np.pi * np.asarray(cutoff) / SR)
    for i in range(len(x)):
        acc += a[i] * (x[i] - acc)
        y[i] = acc
    return y


def whoosh():
    n = int(SR * .5)
    t = np.arange(n) / SR
    noise = rng.standard_normal(n)
    shape = np.sin(np.pi * np.clip(t / .5, 0, 1)) ** 1.6            # swell and fade
    cutoff = 350 + 5200 * np.sin(np.pi * np.clip(t / .5, 0, 1)) ** 2  # opens then closes
    lp = onepole_lowpass(noise, cutoff)
    hp = lp - onepole_lowpass(lp, np.full(n, 180.0))                 # remove rumble
    mono = hp * shape
    pan = np.clip(t / .5, 0, 1)                                      # left → right
    return np.stack([mono * np.cos(pan * np.pi / 2), mono * np.sin(pan * np.pi / 2)], 1), -6


def pop():
    t = t_axis(.14)
    f = 300 + 600 * np.exp(-t / .018)
    phase = 2 * np.pi * np.cumsum(f) / SR
    body = np.sin(phase) * env_ad(len(t), .002, .035)
    click = rng.standard_normal(len(t)) * env_ad(len(t), .0005, .002) * .3
    return body + click, -3


def tick():
    t = t_axis(.05)
    blip = np.sin(2 * np.pi * 3000 * t) * env_ad(len(t), .0005, .006)
    noise = onepole_lowpass(rng.standard_normal(len(t)), np.full(len(t), 6000.0)) * env_ad(len(t), .0003, .003)
    return blip + .6 * noise, -3


def ding():
    t = t_axis(1.2)
    base = 880.0
    out = np.zeros_like(t)
    for ratio, amp, tau in ((1, 1, .55), (2.76, .5, .3), (5.4, .25, .16), (8.93, .12, .09)):
        out += amp * np.sin(2 * np.pi * base * ratio * t) * env_ad(len(t), .002, tau)
    return out, -3


def rise():
    n = int(SR * 1.0)
    t = np.arange(n) / SR
    grow = (t / 1.0) ** 2.2
    f = 200 + 1000 * (t / 1.0) ** 1.5
    tone = np.sin(2 * np.pi * np.cumsum(f) / SR) * .35
    noise = onepole_lowpass(rng.standard_normal(n), 300 + 7000 * (t / 1.0) ** 2) * .9
    mono = (tone + noise) * grow
    mono[-int(SR * .01):] *= np.linspace(1, 0, int(SR * .01))       # no click at the end
    return mono, -6


def hit():
    t = t_axis(.35)
    f = 55 + 90 * np.exp(-t / .03)
    body = np.sin(2 * np.pi * np.cumsum(f) / SR) * env_ad(len(t), .001, .11)
    trans = onepole_lowpass(rng.standard_normal(len(t)), np.full(len(t), 2500.0)) * env_ad(len(t), .0005, .012)
    return body + .5 * trans, -3


def type_():
    t = t_axis(.03)
    click = onepole_lowpass(rng.standard_normal(len(t)), np.full(len(t), 4500.0)) * env_ad(len(t), .0003, .004)
    thock = np.sin(2 * np.pi * 180 * t) * env_ad(len(t), .0005, .008) * .5
    return click + thock, -3


SOUNDS = {'whoosh': whoosh, 'pop': pop, 'tick': tick, 'ding': ding, 'rise': rise, 'hit': hit, 'type': type_}


def write(path, x, peak_db):
    if x.ndim == 1:
        x = np.stack([x, x], 1)
    fade = min(len(x), int(SR * .002))
    x[:fade] *= np.linspace(0, 1, fade)[:, None]
    x = x / (np.abs(x).max() + 1e-12) * 10 ** (peak_db / 20)
    pcm = (np.clip(x, -1, 1) * 32767).astype('<i2')
    with wave.open(str(path), 'wb') as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=str(ROOT / 'public/common/sfx'))
    ap.add_argument('--only', help='comma list of: ' + ','.join(SOUNDS))
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    names = a.only.split(',') if a.only else list(SOUNDS)
    for name in names:
        x, peak = SOUNDS[name]()
        write(out / f'{name}.wav', np.asarray(x, dtype=np.float64), peak)
        print(f'{name}.wav  {len(x) / SR:.2f} s  peak {peak} dBFS')


if __name__ == '__main__':
    main()
