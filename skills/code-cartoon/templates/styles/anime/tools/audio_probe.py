"""Audio checks that the template's qa_audio.py does not do (style test «Аниме»).

    python tools/audio_probe.py env <media> <t> [--span 0.2]        5 ms peak envelope around t (dBFS) and the onset:
                                                                    first 5 ms slot within 3 dB of the window maximum
    python tools/audio_probe.py snr <fx.wav> <music.wav> <cues.json> [--hp 300]
                                                                    effect over bed per cue: RMS of the effect stem vs the
                                                                    music stem in [t, t+80 ms], full band and above --hp Hz
The stems are written by sound/synth.py --stems (pre-loudnorm, same scale, music after the sidechain duck).
"""
import json
import subprocess
import sys

import numpy as np

SR = 48000


def decode(path):
    ch = int(subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'a:0', '-show_entries', 'stream=channels', '-of', 'csv=p=0', path],
                            capture_output=True, text=True).stdout.strip().split(',')[0] or 1)
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', path, '-vn', '-ar', str(SR), '-f', 'f32le', '-'], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32).astype(np.float64).reshape(-1, ch).mean(1)


def db(v):
    return 20 * np.log10(v + 1e-12)


def hp(x, f):
    X = np.fft.rfft(x); fr = np.fft.rfftfreq(len(x), 1 / SR); X[fr < f] = 0
    return np.fft.irfft(X, len(x))


arg = lambda n, d: float(sys.argv[sys.argv.index(n) + 1]) if n in sys.argv else d
cmd = sys.argv[1] if len(sys.argv) > 1 else ''
if cmd == 'env':
    y, t, span = decode(sys.argv[2]), float(sys.argv[3]), arg('--span', 0.2)
    a, b = int((t - 0.05) * SR), int((t + span) * SR)
    seg = np.abs(y[max(0, a):b])
    slots = [seg[i:i + 240].max() for i in range(0, len(seg) - 240, 240)]
    mx = max(slots)
    on = next(i for i, v in enumerate(slots) if v >= mx / 1.4125)
    print(f't = {t:.3f}: max {db(mx):.1f} dBFS at {(slots.index(mx) * 240 + a) / SR - t:+.3f} s; onset (first slot >= max-3 dB) at {(on * 240 + a) / SR - t:+.3f} s')
    print('  ' + ' '.join(f'{db(v):.0f}' for v in slots[:min(len(slots), 50)]))
elif cmd == 'snr':
    fx, mu = decode(sys.argv[2]), decode(sys.argv[3])
    cues = json.load(open(sys.argv[4], encoding='utf-8'))
    f = arg('--hp', 300)
    fxh, muh = hp(fx, f), hp(mu, f)
    rms = lambda z, t: np.sqrt(np.mean(z[int(t * SR):int((t + 0.08) * SR)] ** 2) + 1e-18)
    worst = []
    for c in cues:
        t = c['t']
        full, high = db(rms(fx, t)) - db(rms(mu, t)), db(rms(fxh, t)) - db(rms(muh, t))
        worst.append((high, c['k'], t, full))
        print(f"{t:6.3f} {c['k']:9s} effect over bed: full band {full:+6.1f} dB, above {f:.0f} Hz {high:+6.1f} dB")
    worst.sort()
    print('lowest above-hp:', ', '.join(f'{k}@{t:.2f} {h:+.1f}' for h, k, t, _ in worst[:5]))
else:
    raise SystemExit(__doc__)
