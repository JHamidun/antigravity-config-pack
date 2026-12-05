"""Live face for a story: the speaker's own Zoom tile from the 4K recording, upscaled x4 with Real-ESRGAN x4plus,
written over public/clips/<id>/face.mp4 (440x440, 30 fps, exact frame count of the plain face.mp4 that prep made).

    python tools/face_esr.py <id> [--no-esr] [--win 170]

Why this exists: the owner rejected a studio photo in the circle on 30.09 («видео же есть уже в записи»). In this recording
(29.09 webinar; set stories.face_tile / face_win in job.json for another recording) the tile is 560x315 in 4K, the face box is ~74x101 px; a 170 px window around the head is shown at 220 px in the
story, so the stretch is mild and x4plus makes it clean. Face-restoration models are NOT used (they can change identity).

Steps (all cached by SOURCE frame, so overlapping stories share work):
  1. media.json pieces -> for every piece the recording time of each story frame (30 fps story, 25 fps CFR source,
     source frame index = round(t * 25));
  2. YuNet on the tile every 0.5 s of the story's pieces -> median face-box centre -> one fixed window per story
     (x0 = cx - win/2, y0 = cy - 0.53 * win; no drifting crop, the head stays put like the approved z-stories);
  3. crop that window from the 4K source frames (ffmpeg), ESRGAN x4plus on the new frames only (max 2 ESRGAN processes at once:
     work/.esr_slot1|2 with the owner PID), cache: work/face_cache/<x0>_<y0>_<win>/f_<idx>.png (ESRGAN output, 4x);
  4. 440x440 Lanczos, in story-frame order -> face.mp4 (libx264 crf 16, yuv420p). The plain version is kept as face.plain.mp4.
The same for result pieces (result_face.mp4) when the story has a result part.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

PROJ = Path(__file__).resolve().parents[1]          # <job>/project
JOB = PROJ.parent
WORK = JOB / 'work'
CFG = json.loads((JOB / 'job.json').read_text(encoding='utf-8'))
REC = next(x['path'] for x in CFG['sources'] if x.get('tag', x.get('id')) == 'P1')      # the recording with the speaker's Zoom tile
ESR = os.environ.get('REALESRGAN_EXE', '~/tools/realesrgan/realesrgan-ncnn-vulkan.exe')
YUNET = os.environ.get('YUNET_ONNX') or next((x for x in ('./video-jobs/intensiv-p2-day1-clips/check/yunet.onnx', str(JOB / 'check/yunet.onnx'))
                                                if Path(x).exists()), str(JOB / 'check/yunet.onnx'))       # face_detection_yunet_2023mar.onnx (OpenCV zoo); set YUNET_ONNX to relocate
TILE = tuple(CFG.get('stories', {}).get('face_tile') or (3280, 0, 560, 320))        # the speaker's tile in the Zoom strip, 4K px: x, y, w, h
FPS, SFPS, OUT = 30, 25, 440
LOW = getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0)
sys.stdout.reconfigure(encoding='utf-8')


def run(args, **kw):
    return subprocess.run([str(a) for a in args], check=True, stdin=subprocess.DEVNULL, creationflags=LOW, **kw)


def pieces_of(media, part):
    return [p for p in media['pieces'] if p.get('part', 'process') == part]


def centre(media, part):
    """median YuNet face-box centre (tile coords) over the pieces of `part`, one sample per 0.5 s."""
    det = cv2.FaceDetectorYN.create(YUNET, '', (TILE[2], TILE[3]), 0.6, 0.3, 5000)
    xs, ys = [], []
    for p in pieces_of(media, part):
        a, d = float(p['in']), float(p['story_out']) - float(p['story_in'])
        raw = subprocess.run(['ffmpeg', '-v', 'error', '-ss', f'{a:.3f}', '-t', f'{d:.3f}', '-i', REC, '-vf',
                              f'fps=2,crop={TILE[2]}:{TILE[3]}:{TILE[0]}:{TILE[1]}', '-f', 'image2pipe', '-vcodec', 'png', '-'],
                             capture_output=True, stdin=subprocess.DEVNULL, creationflags=LOW).stdout
        i = 0
        while i < len(raw):                                  # split the png stream
            j = raw.find(b'\x89PNG', i + 8)
            chunk = raw[i: j if j > 0 else len(raw)]
            i = j if j > 0 else len(raw)
            im = cv2.imdecode(np.frombuffer(chunk, np.uint8), cv2.IMREAD_COLOR)
            if im is None:
                continue
            det.setInputSize((im.shape[1], im.shape[0]))
            _, f = det.detect(im)
            if f is not None:
                x, y, w, h = sorted(f, key=lambda r: -r[-1])[0][:4]
                xs.append(x + w / 2)
                ys.append(y + h / 2)
    if len(xs) < 3:
        raise SystemExit('YuNet found his face in fewer than 3 samples: check the piece times / the tile geometry')
    return float(np.median(xs)), float(np.median(ys)), len(xs)


class Slot:
    """at most two ESRGAN processes at once (the GPU is shared with the renders and the other builders)."""
    def __enter__(self):
        while True:
            for s in (1, 2):
                p = WORK / f'.esr_slot{s}'
                try:
                    p.mkdir()
                    (p / 'pid').write_text(str(os.getpid()))
                    self.p = p
                    return self
                except FileExistsError:
                    try:
                        import psutil
                        pid = int((p / 'pid').read_text())
                        if not psutil.pid_exists(pid):
                            shutil.rmtree(p, ignore_errors=True)
                    except Exception:
                        pass
            time.sleep(5)

    def __exit__(self, *a):
        shutil.rmtree(self.p, ignore_errors=True)


def esr_batch(files_in, cache):
    """run ESRGAN on a list of crop PNGs not yet in the cache (batches of 120, retried)."""
    todo = [f for f in files_in if not (cache / f.name).exists()]
    for k in range(0, len(todo), 120):
        batch = todo[k:k + 120]
        tmp_in, tmp_out = cache / '_in', cache / '_out'
        for d in (tmp_in, tmp_out):
            shutil.rmtree(d, ignore_errors=True)
            d.mkdir(parents=True)
        for f in batch:
            shutil.copy2(f, tmp_in / f.name)
        for attempt in range(3):
            with Slot():
                subprocess.run([ESR, '-i', str(tmp_in), '-o', str(tmp_out), '-n', 'realesrgan-x4plus', '-s', '4', '-g', '0'],
                               stdin=subprocess.DEVNULL, capture_output=True, creationflags=LOW)
            done = list(tmp_out.glob('*.png'))
            if len(done) == len(batch):
                break
            print(f'  esr retry {attempt + 1}: {len(done)}/{len(batch)}', flush=True)
        for f in tmp_out.glob('*.png'):
            f.replace(cache / f.name)
        shutil.rmtree(tmp_in, ignore_errors=True)
        shutil.rmtree(tmp_out, ignore_errors=True)
        print(f'  esr {min(k + 120, len(todo))}/{len(todo)}', flush=True)
    missing = [f.name for f in files_in if not (cache / f.name).exists()]
    if missing:
        raise SystemExit(f'ESRGAN left {len(missing)} frames undone, first: {missing[:3]}')


def build(clip, media, part, win, no_esr):
    plist = pieces_of(media, part)
    if not plist:
        return
    name = 'face.mp4' if part == 'process' else 'result_face.mp4'
    cdir = PROJ / 'public/clips' / clip
    cx, cy, n = centre(media, part)
    x0 = int(round((TILE[0] + cx - win / 2) / 4)) * 4
    y0 = int(round((TILE[1] + cy - 0.53 * win) / 2)) * 2
    print(f'{clip}/{part}: face centre tile ({cx:.0f},{cy:.0f}) from {n} samples -> window x0={x0} y0={y0} size {win}', flush=True)
    cache = WORK / 'face_cache' / f'{x0}_{y0}_{win}'
    crops = WORK / 'face_crops' / f'{x0}_{y0}_{win}'
    cache.mkdir(parents=True, exist_ok=True)
    crops.mkdir(parents=True, exist_ok=True)
    # story frame -> source frame index
    fmap = []
    need = set()
    for p in plist:
        f0 = round(float(p['story_in']) * FPS)
        f1 = round(float(p['story_out']) * FPS)
        for k in range(f0, f1):
            idx = int(round((float(p['in']) + (k - f0) / FPS) * SFPS))
            fmap.append(idx)
            need.add(idx)
    # crop the 4K frames: one ffmpeg per run of consecutive indices
    idxs = sorted(need)
    runs, s = [], idxs[0]
    for a, b in zip(idxs, idxs[1:] + [None]):
        if b is None or b != a + 1:
            runs.append((s, a))
            s = b
    for a, b in runs:
        if all((crops / f'f_{i:06d}.png').exists() for i in range(a, b + 1)):
            continue
        t0, cnt = a / SFPS, b - a + 1
        tmp = crops / f'_r{a}'
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir()
        run(['ffmpeg', '-v', 'error', '-y', '-ss', f'{max(0.0, t0 - 0.02):.3f}', '-i', REC, '-frames:v', cnt + 2, '-fps_mode', 'passthrough',
             '-vf', f'crop={win}:{win}:{x0}:{y0}', str(tmp / 'o_%05d.png')])
        got = sorted(tmp.glob('o_*.png'))
        # accurate seek lands on the first frame with pts >= t0 - 0.02 -> that is frame index a (pts = idx / 25)
        for j, f in enumerate(got[:cnt]):
            f.replace(crops / f'f_{a + j:06d}.png')
        shutil.rmtree(tmp, ignore_errors=True)
    files = [crops / f'f_{i:06d}.png' for i in idxs]
    if not no_esr:
        esr_batch(files, cache)
    # encode
    out = cdir / name
    if out.exists() and not (cdir / (name.replace('.mp4', '.plain.mp4'))).exists():
        shutil.copy2(out, cdir / (name.replace('.mp4', '.plain.mp4')))
    n_expected = len(fmap)
    enc = subprocess.Popen(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{OUT}x{OUT}', '-r', str(FPS), '-i', '-',
                            '-an', '-c:v', 'libx264', '-crf', '16', '-preset', 'medium', '-pix_fmt', 'yuv420p', '-movflags', '+faststart',
                            str(cdir / ('_' + name))], stdin=subprocess.PIPE, creationflags=LOW)
    last = {}
    for idx in fmap:
        if idx not in last:
            src = (crops if no_esr else cache) / f'f_{idx:06d}.png'
            last = {idx: Image.open(src).convert('RGB').resize((OUT, OUT), Image.LANCZOS).tobytes()}
        enc.stdin.write(last[idx])
    enc.stdin.close()
    if enc.wait() != 0:
        raise SystemExit('ffmpeg encode failed')
    (cdir / ('_' + name)).replace(out)
    probe = subprocess.run(['ffprobe', '-v', 'error', '-count_frames', '-select_streams', 'v:0', '-show_entries', 'stream=nb_read_frames,width,height',
                            '-of', 'csv=p=0', str(out)], capture_output=True, text=True).stdout.strip()
    print(f'{clip}/{name}: {probe} (expected {n_expected} frames, {OUT}x{OUT})', flush=True)
    meta = {'window_4k': [x0, y0, win, win], 'face_centre_tile': [cx, cy], 'esr': not no_esr, 'frames': n_expected}
    (cdir / (name + '.json')).write_text(json.dumps(meta), encoding='utf-8')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('clip')
    ap.add_argument('--win', type=int, default=int(CFG.get('stories', {}).get('face_win', 170)))
    ap.add_argument('--no-esr', action='store_true')
    a = ap.parse_args()
    media = json.loads((PROJ / 'public/clips' / a.clip / 'media.json').read_text(encoding='utf-8'))
    build(a.clip, media, 'process', a.win, a.no_esr)
    build(a.clip, media, 'result', a.win, a.no_esr)


if __name__ == '__main__':
    main()
