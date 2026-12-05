"""Sound measurements for code-cartoon QA (works on .wav and on the audio track of .mp4).

    python qa_audio.py win <media> <t0> <t1>           sample peak and RMS (dBFS) in a window
    python qa_audio.py hit <media> <t|cues.json> [--w 0.08]   does an effect at t stand out: RMS [t, t+w] vs [t-0.1, t-0.02]
    python qa_audio.py hit <stems dir> <t|cues.json> [--w 0.08] [--hp 300]
                                                       effect vs bed AT THE SAME TIME, from synth.py --stems <dir>: RMS of
                                                       fx.wav vs music.wav (+ voice.wav) in [t, t+w], full band and above
                                                       --hp Hz; with a cue sheet: every cue + the weakest ones
    python qa_audio.py onset <media> <t> [--s 0.12]    where the loudest sample near t is: offset in ms from t (sync check)
    python qa_audio.py onset <media> <t> --attack [--rise 6] [--s 0.12]
                                                       where the ATTACK starts: the first 5 ms slot from t-40 ms whose peak
                                                       jumps >= --rise dB over the 20 ms before it (long hits, swells)
    python qa_audio.py loud <media>                    integrated loudness (LUFS) and true peak (dBTP), ffmpeg ebur128
    python qa_audio.py vm <voice.wav> <music.wav> [--g 0.62]   voice over music while the voice speaks, dB (music x mix gain)

Why the extra modes: the window before the cue holds the previous hit when events are dense (pitfall No 141: a typewriter
12 strokes a second, a turn with four events in 0.42 s) — the number then says nothing; the stems compare the effect with
what masks it at the same moment. And the loudest sample of a long hit (a swell, a taiko, a hit through a limiter) comes
80-100 ms after its start, so plain onset reads +96 ms where the attack is in the first 10 ms.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

SR = 48000


def arg(name, default):
    return float(sys.argv[sys.argv.index(name) + 1]) if name in sys.argv else default


def decode(path, signed=False):
    # native channel count, no '-ac': ffmpeg's rematrix uses 0.707 both ways (stereo->mono +3 dB on identical L/R,
    # mono->stereo -3 dB), which fakes peaks and ratios
    ch = int(subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'a:0', '-show_entries', 'stream=channels',
                             '-of', 'csv=p=0', path], capture_output=True, text=True).stdout.strip().split(',')[0] or 1)
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', path, '-vn', '-ar', str(SR), '-f', 'f32le', '-'],
                         capture_output=True, stdin=subprocess.DEVNULL, check=True).stdout
    a = np.frombuffer(raw, np.float32).astype(np.float64).reshape(-1, ch)
    return a.mean(1) if signed else np.abs(a).max(1)   # signed (stems: filters need the waveform) or per-sample max |x|


def db(v):
    return 20 * np.log10(v + 1e-9)


def seg(y, a, b):
    return y[max(0, int(a * SR)):max(0, int(b * SR))]


def rms(s):
    return db(np.sqrt(np.mean(s ** 2))) if len(s) else -180.0


def highpass(x, f):
    X = np.fft.rfft(x); X[np.fft.rfftfreq(len(x), 1 / SR) < f] = 0
    return np.fft.irfft(X, len(x))


def times(spec):
    """A time, or every cue of a cue sheet: [(t, kind)]."""
    if spec.endswith('.json'):
        return [(float(c['t']), c.get('k', '?')) for c in json.load(open(spec, encoding='utf-8'))]
    return [(float(spec), '')]


if len(sys.argv) < 3:
    raise SystemExit(__doc__)
cmd, path = sys.argv[1], sys.argv[2]
if cmd == 'loud':
    r = subprocess.run(['ffmpeg', '-hide_banner', '-nostats', '-i', path, '-vn', '-af', 'ebur128=peak=true', '-f', 'null', '-'],
                       capture_output=True, text=True, encoding='utf-8', errors='replace').stderr
    tail = r[r.rfind('Summary:'):]
    li, tp = re.search(r'I:\s+(-?[\d.]+) LUFS', tail), re.search(r'Peak:\s+(-?[\d.]+) dBFS', tail)
    print(f'I {li.group(1) if li else "?"} LUFS, true peak {tp.group(1) if tp else "?"} dBTP')
    sys.exit(0)
if cmd == 'vm':
    v, m = decode(path), decode(sys.argv[3]) * arg('--g', 0.62)
    n, hop = min(len(v), len(m)), SR // 10
    rv = np.array([np.sqrt(np.mean(v[i:i + hop] ** 2)) for i in range(0, n - hop, hop)])
    rm = np.array([np.sqrt(np.mean(m[i:i + hop] ** 2)) for i in range(0, n - hop, hop)])
    act = rv > np.percentile(rv, 60)                          # 100 ms windows where the voice is loud
    print(f'voice over music while speaking: {db(np.mean(rv[act])) - db(np.mean(rm[act])):.1f} dB')
    sys.exit(0)
if cmd == 'hit' and Path(path).is_dir():                      # stems: effect vs bed at the same moment
    d, w, hp = Path(path), arg('--w', 0.08), arg('--hp', 300)
    if not (d / 'fx.wav').exists() or not (d / 'music.wav').exists():
        raise SystemExit(f'{d}: no fx.wav / music.wav — write them with sound/synth.py ... --stems {d}')
    fx = decode(str(d / 'fx.wav'), signed=True)
    bed = decode(str(d / 'music.wav'), signed=True)
    if (d / 'voice.wav').exists():
        vo = decode(str(d / 'voice.wav'), signed=True)
        n = min(len(bed), len(vo)); bed = bed[:n] + vo[:n]
    fxh, bedh = highpass(fx, hp), highpass(bed, hp)
    rows = []
    for t, k in times(sys.argv[3]):
        full, high = rms(seg(fx, t, t + w)) - rms(seg(bed, t, t + w)), rms(seg(fxh, t, t + w)) - rms(seg(bedh, t, t + w))
        rows.append((high, full, t, k))
        print(f'{t:7.3f} {k:12s} effect over bed: {full:+6.1f} dB full band, {high:+6.1f} dB above {hp:g} Hz')
    if len(rows) > 1:
        rows.sort()
        print(f'{sum(1 for r in rows if r[0] < 3)} of {len(rows)} cues under +3 dB above {hp:g} Hz; weakest: '
              + ', '.join(f'{k}@{t:.3f} {h:+.1f}' for h, _, t, k in rows[:5]))
    sys.exit(0)
y = decode(path)
if cmd == 'win':
    t = float(sys.argv[3])
    s = seg(y, t, float(sys.argv[4]))
    print(f'peak {db(s.max()):.1f} dBFS, rms {rms(s):.1f} dBFS')
elif cmd == 'hit':
    w = arg('--w', 0.08)
    rows = []
    for t, k in times(sys.argv[3]):
        ra, rb = rms(seg(y, t, t + w)), rms(seg(y, t - 0.1, t - 0.02))
        rows.append((ra - rb, t, k))
        print((f'{t:7.3f} {k:12s} ' if k else '') + f'rms at hit {ra:.1f} dB vs before {rb:.1f} dB -> {ra - rb:+.1f} dB')
    if len(rows) > 1:
        rows.sort()
        print(f'{sum(1 for r in rows if r[0] < 3)} of {len(rows)} cues under +3 dB (dense events: use the stems mode)')
elif cmd == 'onset':
    t, s = float(sys.argv[3]), arg('--s', 0.12)
    a = max(0.0, t - s)
    w = seg(y, a, t + s)
    peak = (a + np.argmax(w) / SR - t) * 1000
    if '--attack' not in sys.argv:
        print(f'loudest sample at {peak:+.0f} ms from {t:.3f} s')
    else:
        rise, slot = arg('--rise', 6), SR // 200                 # 5 ms slots
        lv = np.array([db(w[i:i + slot].max()) for i in range(0, len(w) - slot + 1, slot)])
        t0 = [a + i * slot / SR for i in range(len(lv))]
        hit = next(((i, lv[i] - lv[i - 4:i].max()) for i in range(4, len(lv)) if t0[i] >= t - 0.04 and lv[i] - lv[i - 4:i].max() >= rise), None)
        if hit is None:
            print(f'no attack >= +{rise:g} dB from {t - 0.04:.3f} to {t + s:.3f} s (masked, or no event); loudest sample at {peak:+.0f} ms')
        else:
            i, j = hit
            print(f'attack at {(t0[i] - t) * 1000:+.0f} ms from {t:.3f} s (5 ms slot jumps {j:+.1f} dB over the 20 ms before it, '
                  f'peak there {lv[i]:.1f} dBFS); loudest sample at {peak:+.0f} ms')
else:
    raise SystemExit(__doc__)
