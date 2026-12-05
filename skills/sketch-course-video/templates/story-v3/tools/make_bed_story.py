"""Turn a short rhythmic track into a long seamless music bed by looping it at a beat- and spectrum-matched splice.

    python make_bed_story.py <src.mp3> <out.wav> [--seconds 140] [--xfade 0.40] [--min-loop 9] [--max-loop 26]

Why: the owner's liked sound is the 30.8 s end-card track of the older stories (story-v3/public/common/music.mp3, the same
audio that ends channel post 1057). The stories are 45-60 s, the demo is 116 s, so the track has to be extended without a
audible jump.
Method: librosa beat tracking -> a constant-tempo beat grid (least-squares fit of the beat times) -> candidate splices
(e -> s) where e-s is a whole number of 2-bar groups (8 beats) -> the pair whose log-mel windows BEFORE and AFTER the splice
look most alike wins -> equal-power overlap-add crossfade (default 0.40 s) at every junction.
Writes <out.wav> (48 kHz stereo float->pcm16) and <out>.json (loop points, tempo, cost, checks).
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

import librosa
import numpy as np

SR = 48000


def decode(path, sr, ch):
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(path), '-vn', '-ac', str(ch), '-ar', str(sr), '-f', 'f32le', '-'],
                         capture_output=True, check=True, stdin=subprocess.DEVNULL).stdout
    x = np.frombuffer(raw, np.float32)
    return x.reshape(-1, ch) if ch > 1 else x


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('src'); ap.add_argument('out')
    ap.add_argument('--seconds', type=float, default=140.0)
    ap.add_argument('--xfade', type=float, default=0.40)
    ap.add_argument('--min-loop', type=float, default=9.0)
    ap.add_argument('--max-loop', type=float, default=26.0)
    a = ap.parse_args()

    st = decode(a.src, SR, 2)                      # (N, 2) at 48 k
    T = len(st) / SR
    asr = 22050
    y = decode(a.src, asr, 1)

    tempo, beats = librosa.beat.beat_track(y=y, sr=asr, units='time', start_bpm=96, tightness=120, trim=False)
    beats = np.asarray(beats, float)
    idx = np.arange(len(beats))
    P, t0 = np.polyfit(idx, beats, 1)              # constant-tempo grid: t_k = t0 + k*P
    grid = t0 + P * np.arange(-8, int((T - t0) / P) + 8)
    grid = grid[(grid >= 0) & (grid <= T)]
    print(f'{T:.2f} s, tracker tempo {float(np.atleast_1d(tempo)[0]):.1f} BPM, grid period {P:.4f} s ({60 / P:.2f} BPM), '
          f'{len(beats)} beats tracked, grid points {len(grid)}')

    hop = 512
    mel = librosa.power_to_db(librosa.feature.melspectrogram(y=y, sr=asr, n_fft=2048, hop_length=hop, n_mels=48), ref=np.max)
    fps = asr / hop

    def window(t, w_beats, forward):
        n = int(round(w_beats * P * fps))
        c = int(round(t * fps))
        lo, hi = (c, c + n) if forward else (c - n, c)
        if lo < 0 or hi > mel.shape[1]:
            return None
        return mel[:, lo:hi]

    h = a.xfade / 2
    best = None
    for i, s in enumerate(grid):
        if s - h < 0.05 or s < 2 * P:
            continue
        for j in range(i + 8, len(grid), 8):       # whole 2-bar groups
            e = grid[j]
            loop = e - s
            if loop < a.min_loop or loop > a.max_loop or e + h > T - 0.05:
                continue
            cost = 0.0
            ok = True
            for fwd in (False, True):
                we, ws = window(e, 4, fwd), window(s, 4, fwd)
                if we is None or ws is None:
                    ok = False
                    break
                cost += float(np.mean(np.abs(we - ws)))
            if ok and (best is None or cost < best[0]):
                best = (cost, float(s), float(e), j - i)
    if best is None:
        sys.exit('no loop candidate found: widen --min-loop/--max-loop')
    cost, s, e, nb = best
    print(f'splice: jump {e:.3f}s -> {s:.3f}s (loop {e - s:.3f} s = {nb} beats), mel cost {cost:.2f} dB')

    # context: median cost of random candidates, so the number means something
    xf = int(round(a.xfade * SR))
    hs = xf // 2
    si, ei = int(round(s * SR)), int(round(e * SR))
    head = st[: ei + hs]                           # 0 .. e+h
    body = st[si - hs: ei + hs]                    # s-h .. e+h  (the repeated unit)
    target = int(a.seconds * SR)

    fo = np.cos(np.linspace(0, np.pi / 2, xf, dtype=np.float32))[:, None]
    fi = np.sin(np.linspace(0, np.pi / 2, xf, dtype=np.float32))[:, None]

    def join(acc, nxt):
        # acc ends with xf samples that overlap the first xf samples of nxt
        mid = acc[-xf:] * fo + nxt[:xf] * fi
        return np.concatenate([acc[:-xf], mid, nxt[xf:]])

    out = head
    n_loops = 0
    while len(out) < target + SR * 3:
        nxt = body
        if len(out) + len(body) - xf > target + SR * 3:   # last piece: only what is needed
            need = target + SR * 3 - len(out) + xf
            nxt = body[: max(need, xf + 1)]
        out = join(out, nxt)
        n_loops += 1
    out = out[:target]
    fade = int(2.5 * SR)
    out[-fade:] *= np.linspace(1, 0, fade, dtype=np.float32)[:, None]

    # seam check: highest short-term jump of the 5 ms RMS envelope across each junction vs its neighbourhood
    mono = out.mean(1)
    env = np.sqrt(np.convolve(mono ** 2, np.ones(240) / 240, 'same'))
    seams = []
    pos = len(head) - hs
    seams.append(pos)
    plen = len(body) - xf
    while pos + plen < len(out) - SR:
        pos += plen
        seams.append(pos)
    checks = []
    for p in seams[:6]:
        before = float(np.median(env[p - SR // 2: p - SR // 10]))
        after = float(np.median(env[p + SR // 10: p + SR // 2]))
        mid = float(env[p - hs: p + hs].min())
        checks.append({'t': round(p / SR, 2), 'level_before_db': round(20 * np.log10(before + 1e-9), 1),
                       'level_after_db': round(20 * np.log10(after + 1e-9), 1),
                       'dip_db': round(20 * np.log10(mid / min(before, after) + 1e-9), 1)})
    for c in checks:
        print('  seam', c)

    outp = Path(a.out)
    pcm = (np.clip(out, -1, 1) * 32767).astype('<i2')
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 's16le', '-ar', str(SR), '-ac', '2', '-i', '-', str(outp)],
                   input=pcm.tobytes(), check=True)
    meta = {'src': str(a.src), 'seconds': round(len(out) / SR, 2), 'tempo_bpm': round(60 / P, 2), 'grid_period_s': round(P, 4),
            'jump_from_s': round(e, 3), 'jump_to_s': round(s, 3), 'loop_beats': nb, 'mel_cost_db': round(cost, 2),
            'xfade_s': a.xfade, 'loops': n_loops, 'seam_checks': checks}
    outp.with_suffix('.json').write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding='utf-8')
    print('wrote', outp, f'{len(out) / SR:.1f}s')


if __name__ == '__main__':
    main()
