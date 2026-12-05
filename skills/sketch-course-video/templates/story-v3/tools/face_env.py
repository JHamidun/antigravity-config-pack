"""Voice envelope per story frame for the speaking ring around a portrait face (story.json `faceEnv`).

    python tools/face_env.py <clip>             # public/clips/<clip>/voice.wav -> story.json "faceEnv" (backup story.json.bak)
    python tools/face_env.py <clip> --dry-run   # stats only, story.json untouched

Two uses: (1) it ducks the story's music bed under the voice (story.json "music"), with or without a portrait;
(2) the speaking ring of a portrait face (story.json "portrait") — a LAST RESORT for recordings with no face video at all:
the owner wants his live face from the recording even from a small Zoom tile (upscale it with Real-ESRGAN x4plus).
The envelope comes from the story's own voice.wav: RMS per video frame in dB, normalized between the 15th and 97th percentile
of the speech frames and clipped to 0..1 — pauses rest near 0, stressed syllables reach 1 at any recording level.
Length = story "frames" (zeros after the voice ends: the ring rests under the end card).

Re-run after every re-cut of voice.wav, and after regenerating story.json (a _make_story.py script drops the field);
or import `envelope()` into that script.
"""
import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SR = 48000


def envelope(wav: Path, frames: int, fps: int = 30) -> list:
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(wav), '-ac', '1', '-ar', str(SR), '-f', 's16le', '-'],
                         capture_output=True, check=True, stdin=subprocess.DEVNULL).stdout
    x = np.frombuffer(raw, np.int16).astype(np.float32) / 32768
    hop = SR / fps
    db = np.full(frames, -90.0)
    for k in range(frames):
        a, b = int(round(k * hop)), int(round((k + 1) * hop))
        seg = x[a:b]
        if len(seg):
            db[k] = 20 * np.log10(np.sqrt(float((seg ** 2).mean())) + 1e-9)
    speech = db[db > -60]
    if len(speech) < fps:              # less than a second of speech: nothing to normalize against
        return [0.0] * frames
    lo, hi = np.percentile(speech, 15), np.percentile(speech, 97)
    env = np.clip((db - lo) / max(hi - lo, 1e-6), 0, 1)
    return [round(float(v), 3) for v in env]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('clip')
    ap.add_argument('--dry-run', action='store_true')
    a = ap.parse_args()
    d = ROOT / 'public/clips' / a.clip
    story, wav = d / 'story.json', d / 'voice.wav'
    for p in (story, wav):
        if not p.exists():
            sys.exit(f'missing {p}')
    s = json.loads(story.read_text(encoding='utf-8'))
    env = envelope(wav, int(s['frames']), int(s.get('fps', 30)))
    arr = np.array(env)
    print(f'{a.clip}: {len(env)} frames, speaking (>0.2) {float((arr > .2).mean()):.0%}, mean {float(arr.mean()):.2f}')
    if not s.get('portrait'):
        print('note: story.json has no "portrait" — the envelope is used only with a portrait face')
    if a.dry_run:
        return
    shutil.copy2(story, story.with_suffix('.json.bak'))
    s['faceEnv'] = env
    story.write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'wrote faceEnv -> {story}')


if __name__ == '__main__':
    main()
