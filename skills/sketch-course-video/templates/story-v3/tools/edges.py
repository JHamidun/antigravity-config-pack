"""Pause explorer: where can a cut go near time T?  (recording clock, seconds or h:mm:ss)

    python tools/edges.py <T> --audio <recording audio|video> [--words <words.json>] [--span 2.5] [--min 0.10]
    python tools/edges.py 3076.3 --audio audio.m4a --words transcript/P1.words.json

--audio / --words may also come from the environment: STORY_AUDIO, STORY_WORDS ({"words": [{start, end, punctuated_word, ...}]} — the
Deepgram nova-3 shape that tools/prep_from_recording.py reads).

Prints every pause (a run of >= --min seconds where the 10 ms RMS stays within 8 dB of the local noise floor) inside T +- span with
  * the pause start/end and its quietest level (dBFS),
  * the words that END just before it and START just after it (Deepgram times are NOT reliable around a pause: it stretches the last
    word of a phrase into the pause and sometimes overlaps the next phrase by 1-2 s — trust the audio, use the words only to read WHICH
    pause is the sentence boundary),
  * a 20 ms-step level strip (-dBFS, 60 = silence, 20 = loud speech) of the whole window, `|` every 0.5 s.
Cut IN at the END of a pause (just before the first word: pause_end - 0.03 s), cut OUT at the START of a pause (pause_start + 0.05 s, or
the middle when the pause is long). Then verify the piece ALONE: python tools/edge_check.py <audio> <edl> --dg
Why not an automatic snapper: on the 29.09 webinar a snap-by-word-times tool put edges inside words; the envelope + a human reading of the
sentence boundary + the Deepgram-per-piece oracle (edge_check --dg) did not.
"""
import argparse
import json
import os
import re
import subprocess
import sys

import numpy as np

SR = 16000
sys.stdout.reconfigure(encoding='utf-8')  # type: ignore[attr-defined]


def sec(x):
    t = 0.0
    for v in re.split(':', str(x)):
        t = t * 60 + float(v)
    return t


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('t')
    ap.add_argument('--audio', default=os.environ.get('STORY_AUDIO'))
    ap.add_argument('--words', default=os.environ.get('STORY_WORDS'))
    ap.add_argument('--span', type=float, default=2.5)
    ap.add_argument('--min', type=float, default=0.10)
    a = ap.parse_args()
    if not a.audio:
        sys.exit('give --audio <file> (or STORY_AUDIO)')
    T = sec(a.t)
    t0 = max(0.0, T - a.span - 1.0)
    dur = 2 * a.span + 2.0
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-ss', f'{t0:.3f}', '-t', f'{dur:.3f}', '-i', a.audio, '-ac', '1', '-ar', str(SR), '-f', 's16le', '-'],
                         capture_output=True, stdin=subprocess.DEVNULL).stdout
    x = np.frombuffer(raw, np.int16).astype(np.float32) / 32768
    hop = SR // 100
    n = len(x) // hop
    rms = np.array([20 * np.log10(np.sqrt((x[i * hop:(i + 1) * hop] ** 2).mean()) + 1e-9) for i in range(n)])
    floor = float(np.percentile(rms, 8))
    quiet = rms < floor + 8
    W = json.load(open(a.words, encoding='utf-8'))['words'] if a.words else []
    lo, hi = T - a.span, T + a.span
    print(f'window {lo:.2f}..{hi:.2f}  noise floor {floor:.0f} dBFS  threshold {floor + 8:.0f} dBFS')
    i = 0
    while i < n:
        if quiet[i]:
            j = i
            while j < n and quiet[j]:
                j += 1
            ps, pe = t0 + i * 0.01, t0 + j * 0.01
            if pe - ps >= a.min and pe >= lo and ps <= hi:
                before = [w['punctuated_word'] for w in W if ps - 1.2 <= w['end'] <= ps + 0.06][-3:]
                after = [w['punctuated_word'] for w in W if pe - 0.06 <= w['start'] <= pe + 1.2][:3]
                print(f"  pause {ps:8.2f} - {pe:8.2f} ({pe - ps:4.2f} s, min {rms[i:j].min():.0f} dB)   ...{' '.join(before)}  |  {' '.join(after)}...")
            i = j
        else:
            i += 1
    print('strip (-dBFS per 20 ms, | = 0.5 s grid, window start %.2f):' % lo)
    k0, k1 = int((lo - t0) / 0.02), int((hi - t0) / 0.02)
    line = ''
    for k in range(k0, k1):
        tt = t0 + k * 0.02
        if abs(tt / 0.5 - round(tt / 0.5)) < 0.02 / 0.5 / 2 + 1e-9:
            line += f'|{tt:.1f}|'
        v = -np.mean(rms[int(k * 2): int(k * 2) + 2])
        line += f'{int(min(99, max(0, v))):02d} '
        if (k - k0) % 25 == 24:
            print(line)
            line = ''
    if line:
        print(line)


if __name__ == '__main__':
    main()
