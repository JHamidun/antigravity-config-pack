"""Contact sheets of a finished story (or any video) for the eyes: a frame every STEP seconds with the time stamped on it.

    python tools/contact_sheet.py <video.mp4> <out_prefix> [--step 0.5] [--cols 6] [--rows 4] [--scale 0.25]
    python tools/contact_sheet.py out/w1.mp4 out/verify/w1_sheet        # -> out/verify/w1_sheet_1.jpg, _2.jpg, ...

Defaults: 6 x 4 frames of 270x480 per sheet (12 s of a story per sheet at 0.5 s). Look at EVERY sheet (Read) — the hook drawing finishes before
the cut; the spotlight sits on what the voice names; captions never cross the face; no white line at the bottom; the end card is complete.
"""
import argparse
import io
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

sys.stdout.reconfigure(encoding='utf-8')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('video')
    ap.add_argument('prefix')
    ap.add_argument('--step', type=float, default=0.5)
    ap.add_argument('--cols', type=int, default=6)
    ap.add_argument('--rows', type=int, default=4)
    ap.add_argument('--scale', type=float, default=0.25)
    a = ap.parse_args()
    dur = float(subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', a.video], capture_output=True, text=True).stdout)
    n = int(dur / a.step)
    Path(a.prefix).parent.mkdir(parents=True, exist_ok=True)
    fnt = ImageFont.truetype('C:/Windows/Fonts/arialbd.ttf', 20)
    per = a.cols * a.rows
    tw, th = int(1080 * a.scale), int(1920 * a.scale)
    sheet, k = None, 0
    for i in range(n):
        t = i * a.step + 0.01
        png = subprocess.run(['ffmpeg', '-v', 'error', '-ss', f'{t:.3f}', '-i', a.video, '-frames:v', '1', '-vf', f'scale={tw}:{th}', '-f', 'image2pipe', '-vcodec', 'png', '-'],
                             capture_output=True, stdin=subprocess.DEVNULL).stdout
        if not png:
            continue
        im = Image.open(io.BytesIO(png)).convert('RGB')
        if i % per == 0:
            if sheet is not None:
                sheet.save(f'{a.prefix}_{k}.jpg', quality=85)
            k += 1
            sheet = Image.new('RGB', (a.cols * (tw + 4), a.rows * (th + 4)), (255, 0, 255))
        c, r = (i % per) % a.cols, (i % per) // a.cols
        d = ImageDraw.Draw(im)
        d.rectangle([0, 0, 64, 24], fill=(0, 0, 0))
        d.text((3, 1), f'{i * a.step:5.1f}', fill=(255, 255, 0), font=fnt)
        sheet.paste(im, (c * (tw + 4), r * (th + 4)))
    if sheet is not None:
        sheet.save(f'{a.prefix}_{k}.jpg', quality=85)
    print(f'{k} sheets, {n} frames, step {a.step} s ->', f'{a.prefix}_1.jpg ...')


if __name__ == '__main__':
    main()
