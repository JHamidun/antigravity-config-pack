"""Technical gate of a FINAL story mp4 (after fix_av + mix_bed). Prints measurements and PASS/FAIL per check; exit code 1 on FAIL.

    python tools/final_check.py <id> [--video out/<id>.mp4]

Checks: 1080x1920, 30 fps, h264 + aac 48 kHz, duration = story.json frames / 30 (+-0.1 s) and <= 59 s · integrated loudness -16 +-1.5 LUFS and
true peak <= -1.0 dBTP · no black frame run > 0.2 s outside the end card, no freeze > 2.5 s of a fully static picture (a static slide with
a moving face is not a freeze) · A/V sync: envelope cross-correlation of the final audio against public/clips/<id>/voice.wav (the voice the
story was built on): lag must be within +-40 ms (fix_av: 0 ms; Remotion alone: ~+43 ms late) · the silence at the end: the last 1 s before
the end is allowed to be music only.
These checks do not prove lip-sync, pronunciation or taste: look at the contact sheets and listen to the Deepgram/Whisper text of the final audio.
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

PROJ = Path(__file__).resolve().parents[1]          # <job>/project
sys.stdout.reconfigure(encoding='utf-8')
bad = []


def check(name, ok, detail):
    print(('PASS ' if ok else 'FAIL ') + name + ': ' + detail)
    if not ok:
        bad.append(name)


def probe(v):
    j = json.loads(subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'stream=codec_name,codec_type,width,height,r_frame_rate,sample_rate,channels,duration', '-show_entries', 'format=duration', '-of', 'json', v],
                                  capture_output=True, text=True).stdout)
    return j


def pcm(path, sr=8000):
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(path), '-vn', '-ac', '1', '-ar', str(sr), '-f', 'f32le', '-'], capture_output=True, stdin=subprocess.DEVNULL).stdout
    return np.frombuffer(raw, np.float32)


def env(x, sr, hop_ms=5):
    h = int(sr * hop_ms / 1000)
    n = len(x) // h
    e = np.sqrt((x[:n * h].reshape(n, h) ** 2).mean(1))
    return np.log10(e + 1e-5)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('clip')
    ap.add_argument('--video')
    a = ap.parse_args()
    v = a.video or str(PROJ / f'out/{a.clip}.mp4')
    st = json.loads((PROJ / f'public/clips/{a.clip}/story.json').read_text(encoding='utf-8'))
    j = probe(v)
    vs = next(s for s in j['streams'] if s['codec_type'] == 'video')
    au = next(s for s in j['streams'] if s['codec_type'] == 'audio')
    dur = float(j['format']['duration'])
    check('format', (vs['width'], vs['height']) == (1080, 1920) and vs['r_frame_rate'] == '30/1' and vs['codec_name'] == 'h264' and au['codec_name'] == 'aac' and au['sample_rate'] == '48000',
          f"{vs['width']}x{vs['height']} {vs['r_frame_rate']} {vs['codec_name']} + {au['codec_name']} {au['sample_rate']} Hz x{au['channels']}")
    exp = st['frames'] / 30
    check('duration', abs(dur - exp) <= 0.1 and dur <= 59.0, f'{dur:.2f} s (story.json: {exp:.2f} s; limit 59 s)')
    r = subprocess.run(['ffmpeg', '-nostats', '-i', v, '-af', 'ebur128=peak=true', '-f', 'null', '-'], capture_output=True, text=True, stdin=subprocess.DEVNULL).stderr
    I = re.findall(r'I:\s+(-?\d+\.\d+) LUFS', r)
    P = re.findall(r'Peak:\s+(-?\d+\.\d+) dBFS', r)
    if I:
        li, tp = float(I[-1]), float(P[-1]) if P else 0.0
        check('loudness', abs(li + 16) <= 1.5 and tp <= -1.0, f'{li:.1f} LUFS, true peak {tp:.1f} dBTP')
    else:
        check('loudness', False, 'could not measure')
    bl = subprocess.run(['ffmpeg', '-nostats', '-i', v, '-vf', 'blackdetect=d=0.2:pic_th=0.97:pix_th=0.06', '-an', '-f', 'null', '-'], capture_output=True, text=True, stdin=subprocess.DEVNULL).stderr
    runs = [(float(x), float(y)) for x, y in re.findall(r'black_start:(\d+\.?\d*) black_end:(\d+\.?\d*)', bl)]
    cta0 = st['cta']['start']
    runs = [r_ for r_ in runs if r_[0] < cta0 - 0.2]
    check('black frames', not runs, 'none before the end card' if not runs else f'black runs: {runs}')
    fz = subprocess.run(['ffmpeg', '-nostats', '-i', v, '-vf', 'freezedetect=n=-70dB:d=2.5', '-an', '-f', 'null', '-'], capture_output=True, text=True, stdin=subprocess.DEVNULL).stderr
    fr = re.findall(r'freeze_start: (\d+\.?\d*)', fz)
    check('freeze', not fr, 'no frozen picture > 2.5 s' if not fr else f'frozen from {fr} s (a static slide + the face should still move: is the face video playing?)')
    # A/V sync vs voice.wav
    ref = pcm(PROJ / f'public/clips/{a.clip}/voice.wav')
    fin = pcm(v)
    sr = 8000
    ea, eb = env(ref, sr), env(fin, sr)
    n = min(len(ea), len(eb), int(st['cta']['start'] * 200))
    ea, eb = ea[:n] - ea[:n].mean(), eb[:n] - eb[:n].mean()
    best, lag = -2, 0
    for k in range(-40, 41):                       # +-200 ms in 5 ms steps
        x = ea[max(0, -k): n - max(0, k)]
        y = eb[max(0, k): n - max(0, -k)]
        c = float((x * y).mean() / (x.std() * y.std() + 1e-9))
        if c > best:
            best, lag = c, k
    check('A/V sync', abs(lag * 5) <= 40 and best > 0.6, f'final audio vs voice.wav: lag {lag * 5:+d} ms (corr {best:.2f}); positive = final is LATE')
    print('RESULT:', 'FAIL ' + ', '.join(bad) if bad else 'PASS')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
