"""Copy the series-level values (series.json) into public/clips/<id>/story.json and set `frames`.

    python tools/apply_series.py <id>

Sets: eyebrow, cta (+ cta.start = process.dur + result dur), button, sfxAuto, fps, dir, frames = round((voice + cta_len) * 30).
Run it after EVERY edit of story.json that touches timing, and before every render. Per-story fields (hook, title, process, steps,
sketches, callouts, words, cuts, faceEnv ...) are never touched.
"""
import json
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parents[1]          # <job>/project
JOB = PROJ.parent                                    # <job>/series.json = the values shared by every story of the series
S = json.loads((JOB / 'series.json').read_text(encoding='utf-8'))
sys.stdout.reconfigure(encoding='utf-8')


def main(clip):
    d = PROJ / 'public/clips' / clip
    st = json.loads((d / 'story.json').read_text(encoding='utf-8'))
    media = json.loads((d / 'media.json').read_text(encoding='utf-8'))
    voice = float(media['process_dur']) + float(media.get('result_dur') or 0)
    st['dir'] = f'clips/{clip}/'
    st['fps'] = 30
    st['eyebrow'] = S['eyebrow']
    st['button'] = S['button']
    st['sfxAuto'] = S['sfxAuto']
    st['cta'] = {**S['cta'], 'start': round(voice, 3)}
    st['frames'] = round((voice + S['cta_len']) * 30)
    (d / 'story.json').write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding='utf-8', newline='\n')
    print(f'{clip}: voice {voice:.3f} s, cta {S["cta_len"]} s, frames {st["frames"]} = {st["frames"] / 30:.2f} s'
          f'{"  !!! > 59 s (Telegram cuts stories at 60 s)" if st["frames"] / 30 > 59 else ""}')


if __name__ == '__main__':
    main(sys.argv[1])
