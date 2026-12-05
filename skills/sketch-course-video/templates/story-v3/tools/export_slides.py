"""Export clean slides of a deck at 3840x2160 (PowerPoint COM, read-only, no window) + optionally a still "video source" per slide.

    python tools/export_slides.py <deck.pptx> <out_dir> --all [--png-only]
    python tools/export_slides.py <deck.pptx> <out_dir> 26 52 13           # slide numbers (1-based)

Writes <out_dir>/png/NN.png (3840x2160, NN = slide number, zero-padded to 3) and, unless --png-only, <out_dir>/NN.mp4 (30 fps, 120 s,
yuv420p, crf 12). The story EDL uses the mp4 as a screen source:  "screen": {"src": "SL26", "in": 0, "crop": [0, 0, 3840, 2160]}  with the
source registered in job.json (sources: [{"id": "SL26", "tag": "SL26", "path": "<out_dir>/NN.mp4"}]).
Why slides and not the recording: in a Zoom recording the right ~15 % of the share is covered by the participants' strip (names, faces);
the deck's own picture has none of that, so privacy of the screen part is solved by construction. Windows + PowerPoint + pywin32 only.
The slide order of the deck may differ from what the speaker really showed (skipped slides, live demos): check the frame of the recording.
"""
import argparse
import subprocess
import sys
from pathlib import Path

import win32com.client

sys.stdout.reconfigure(encoding='utf-8')  # type: ignore[attr-defined]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('pptx')
    ap.add_argument('out')
    ap.add_argument('nums', nargs='*', type=int)
    ap.add_argument('--all', action='store_true')
    ap.add_argument('--png-only', action='store_true')
    a = ap.parse_args()
    out = Path(a.out)
    (out / 'png').mkdir(parents=True, exist_ok=True)
    app = win32com.client.DispatchEx('PowerPoint.Application')
    try:
        pres = app.Presentations.Open(str(Path(a.pptx).resolve()), True, False, False)       # ReadOnly, Untitled, WithWindow
        nums = list(range(1, pres.Slides.Count + 1)) if a.all else a.nums
        for n in nums:
            p = out / 'png' / f'{n:03d}.png'
            if not p.exists():
                pres.Slides(n).Export(str(p), 'PNG', 3840, 2160)
                print('exported', p.name, flush=True)
        pres.Close()
    finally:
        try:
            app.Quit()
        except Exception:
            pass
    if a.png_only:
        return
    for n in nums:
        png, mp4 = out / 'png' / f'{n:03d}.png', out / f'{n:03d}.mp4'
        if not mp4.exists():
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-loop', '1', '-framerate', '30', '-i', str(png), '-t', '120', '-vf', 'scale=3840:2160:flags=lanczos,format=yuv420p',
                            '-c:v', 'libx264', '-crf', '12', '-preset', 'veryfast', '-tune', 'stillimage', '-g', '30', '-movflags', '+faststart', str(mp4)], check=True, stdin=subprocess.DEVNULL)
            print('video', mp4.name, mp4.stat().st_size // 1024, 'KB', flush=True)


if __name__ == '__main__':
    main()
