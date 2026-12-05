"""Step 1 of the whole-video route: cut the video into ~13-minute Gemini chunks (2 fps, 960x540 + a black strip with the RECORDING clock burned in).

    python tools/whole_video/make_chunks.py <job>/whole_video.json            # -> <job>/gemini/chunks/cNN.mp4
    python tools/whole_video/make_chunks.py <job>/whole_video.json --make-txt # also writes transcript_txt ('h:mm:ss S0: text') from words_json

Why burn the clock: the model cannot count minutes in a 2-hour file, but it reads digits. The strip shows REC h:mm:ss.mmm = source clock + offset_s,
so every moment the model names is already in the clock of the recording / the words file (it still drifts by tens of seconds: anchor by quotes,
tools/whole_video/anchor_moments.py). 2 fps and 960 px keep a 758 s chunk near 10 MB (the File API takes it in a few seconds and bills ~220k input tokens).
NVENC (h264_nvenc) at BELOW_NORMAL priority by default; 3 chunks encode in parallel. Optional keys of whole_video.json:
  "encoder": "libx264"      a machine without NVENC (software H.264, slower)
  "workers": 3              chunks encoded in parallel
  "font_file": "<.ttf>"     the font drawtext burns the clock with (default: C:/Windows/Fonts/consola.ttf on Windows, else fontconfig 'monospace')
A relative source_video is resolved against the job folder (the folder of whole_video.json). No API calls happen in this step.
Test (offline, ffmpeg part opt-in): SKETCH_MEDIA_TESTS=1 python -B scripts/tests/test_whole_video.py
"""
import json
import math
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.stdout.reconfigure(encoding='utf-8')  # type: ignore[attr-defined]
LOW = getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0)
DEFAULT_FONT = 'C:/Windows/Fonts/consola.ttf'


def hms(t):
    t = int(round(t))
    return f'{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}'


def font_option(cfg):
    """The drawtext font option. Inside a filter description a colon of the path is escaped with ONE backslash ('C\\:/Windows/...').
    The old two-backslash form made ffmpeg 8.0.1 stop with "No option name near '/Windows/Fonts/consola.ttf'"."""
    font = cfg.get('font_file') or (DEFAULT_FONT if os.name == 'nt' else None)
    if not font:
        return 'font=monospace:'
    return "fontfile='" + str(font).replace('\\', '/').replace(':', '\\:') + "':"


def video_filter(cfg, start, off):
    """2 fps, 960x540 + a 36 px black strip with `REC h:mm:ss.mmm`. The colons inside %{pts:hms:...} are escaped with one backslash."""
    return ("fps=2,scale=960:540,pad=960:576:0:36:black,drawtext=" + font_option(cfg) +
            f"text='REC %{{pts\\:hms\\:{start + off:.3f}}}':x=10:y=6:fontsize=24:fontcolor=white")


def encoder_args(encoder):
    return ['-preset', 'p4', '-cq', '30'] if encoder == 'h264_nvenc' else ['-preset', 'fast', '-crf', '26']


def make_txt(cfg, job):
    words = json.loads((job / cfg['words_json']).read_text(encoding='utf-8'))['words']
    lines, cur, t0, spk = [], [], None, None
    for w in words:
        if cur and (w.get('speaker') != spk or w['start'] - cur[-1]['end'] > 1.2 or len(cur) >= 24):
            lines.append(f'[{hms(t0)}] S{spk}: ' + ' '.join(x.get('punctuated_word') or x['word'] for x in cur))
            cur = []
        if not cur:
            t0, spk = w['start'], w.get('speaker', 0)
        cur.append(w)
    if cur:
        lines.append(f'[{hms(t0)}] S{spk}: ' + ' '.join(x.get('punctuated_word') or x['word'] for x in cur))
    out = job / cfg['transcript_txt']
    out.write_text('\n'.join(lines), encoding='utf-8')
    print('transcript_txt', out, len(lines), 'lines')


def main():
    cfg_path = Path(sys.argv[1]).resolve()
    cfg = json.loads(cfg_path.read_text(encoding='utf-8'))
    job = cfg_path.parent
    if '--make-txt' in sys.argv:
        make_txt(cfg, job)
    dur, chunk, off = float(cfg['duration_s']), float(cfg.get('chunk_s', 800)), float(cfg.get('offset_s', 0))
    n = max(1, math.ceil(dur / chunk))
    step = math.ceil(dur / n)
    out_dir = job / 'gemini/chunks'
    out_dir.mkdir(parents=True, exist_ok=True)
    source = Path(cfg['source_video'])
    if not source.is_absolute():
        source = job / source
    encoder = cfg.get('encoder', 'h264_nvenc')

    def one(i):
        s, e = i * step, min(dur, (i + 1) * step)
        out = out_dir / f'c{i:02d}.mp4'
        if out.exists() and out.stat().st_size > 100000:
            return
        subprocess.run(['ffmpeg', '-y', '-v', 'error', '-ss', f'{s}', '-t', f'{e - s}', '-i', str(source), '-vf', video_filter(cfg, s, off),
                        '-c:v', encoder, *encoder_args(encoder), '-g', '20', '-c:a', 'aac', '-ac', '1', '-b:a', '48k', str(out) + '.part.mp4'],
                       check=True, creationflags=LOW)
        Path(str(out) + '.part.mp4').replace(out)
        print('chunk', i, f'source {s}-{e}  rec {s + off:.1f}-{e + off:.1f}', out.stat().st_size // 1024, 'KB', flush=True)

    print('chunks', n, 'step', step, 'encoder', encoder, flush=True)
    with ThreadPoolExecutor(int(cfg.get('workers', 3))) as ex:
        list(ex.map(one, range(n)))
    print('ALL DONE')


if __name__ == '__main__':
    main()
