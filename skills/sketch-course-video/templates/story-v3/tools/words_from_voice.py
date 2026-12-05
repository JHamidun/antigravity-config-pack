"""Caption words for a story from ITS OWN voice track (not sliced from the 1h41 Deepgram run) + a second opinion from Whisper.

    python tools/words_from_voice.py <id> [--whisper] [--apply]

Why: Deepgram stretches the last word of a phrase into the following pause and sometimes overlaps the next phrase by 1-2 s
(29.09 recording: «можно.» got an end 2 s late). Sliced out of the long run, those times land on the wrong frames, and numbers come
out mangled («в 2 компаниях из трех», «у 1 и дает деньги» = «у одних ИИ дает деньги», «ВШИ» = «ВШЭ», «20 трех» = «23»).
A clean 40-second mono voice file gives tight times, and Whisper large-v3 (local, no initial prompt) is the independent ear.

Reads  public/clips/<id>/voice.wav   (the story clock, 48 kHz, made by prep_from_recording.py)
Writes work/words/<id>.dg.json       Deepgram nova-3 words on the story clock  [{w, s, e, sp}]
       work/words/<id>.whisper.txt   Whisper large-v3 text per segment with times (--whisper)
       work/words/<id>.diff.txt      word-level diff Deepgram vs Whisper (normalised: lower case, no punctuation, ё=е)
With --apply: public/clips/<id>/words.json := the Deepgram-on-voice words after public/clips/<id>/words_fix.json
  {"dict": {"1-ая": "первая", "ВШИ": "ВШЭ"}, "at": [{"t": 12.34, "to": "всё,"}, {"t": 15.0, "to": ""}]}
  dict  = every token whose core (no punctuation) equals the key, case-insensitive;  at = one word by its start (+-80 ms), "" removes it;
  the previous words.json is kept as words.global.json (first run only).
The captions must say what is SAID: fix numbers and terms, never smooth the speaker's phrasing («Агент взял» for «Он взял» was rolled back on 30.09).
After --apply read the whole text once against the Whisper text and the story's note (the expected sentences).
"""
import argparse
import difflib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import requests
try:
    from dotenv import load_dotenv
except ImportError:                                  # keys may come straight from the environment
    load_dotenv = lambda *_a, **_k: None  # noqa: E731

PROJ = Path(__file__).resolve().parents[1]          # <job>/project
JOB = PROJ.parent                                    # <job> (project/, work/, series.json, job.json, transcript/)
OUT = JOB / 'work/words'
WHISPER = next(iter(sorted((Path.home() / '.cache/huggingface/hub/models--Systran--faster-whisper-large-v3/snapshots').glob('*'))), None)
sys.stdout.reconfigure(encoding='utf-8')
load_dotenv(Path.home() / '.claude/.credentials.master.env')


def norm(s):
    return re.sub(r'[^0-9a-zа-я ]+', ' ', s.lower().replace('ё', 'е')).split()


def deepgram(clip):
    wav = PROJ / 'public/clips' / clip / 'voice.wav'
    mp3 = OUT / f'{clip}.voice.mp3'
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', str(wav), '-ac', '1', '-ar', '16000', '-b:a', '64k', str(mp3)], check=True, stdin=subprocess.DEVNULL)
    r = requests.post('https://api.deepgram.com/v1/listen',
                      params={'model': 'nova-3', 'language': 'ru', 'smart_format': 'true', 'punctuate': 'true'},
                      headers={'Authorization': f"Token {os.environ['DEEPGRAM_API_KEY']}", 'Content-Type': 'audio/mpeg'}, data=mp3.read_bytes(), timeout=300)
    r.raise_for_status()
    ws = r.json()['results']['channels'][0]['alternatives'][0]['words']
    out = [{'w': w.get('punctuated_word') or w['word'], 's': round(w['start'], 3), 'e': round(w['end'], 3), 'sp': 'владелец'} for w in ws]
    # Deepgram stretches the last word of a phrase into the pause (here: the final word ended 2 s after the file did).
    # Clamp: a word cannot outlast the next word's start, nor 0.12 s + 0.07 s per letter (max 1 s), nor the voice track.
    dur = float(subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', str(wav)],
                               capture_output=True, text=True).stdout.strip())
    for i, w in enumerate(out):
        core = re.sub(r'[^0-9A-Za-zА-Яа-яЁё]', '', w['w'])
        lim = min(1.0, 0.12 + 0.07 * max(1, len(core)))
        e = min(w['e'], w['s'] + lim, dur)
        if i + 1 < len(out):
            e = min(e, max(w['s'] + 0.05, out[i + 1]['s']))
        w['e'] = round(max(e, w['s'] + 0.04), 3)
    return out


def whisper(clip):
    from faster_whisper import WhisperModel
    m = WhisperModel(str(WHISPER), device='cuda', compute_type='float16')
    segs, _ = m.transcribe(str(PROJ / 'public/clips' / clip / 'voice.wav'), language='ru', word_timestamps=True, beam_size=5, vad_filter=False,
                           condition_on_previous_text=False)
    rows, words = [], []
    for s in segs:
        rows.append(f'[{s.start:6.2f}-{s.end:6.2f}] {s.text.strip()}')
        words += [(w.word.strip(), w.start, w.end) for w in (s.words or [])]
    return rows, words


def apply_fix(words, fix):
    d = {k.lower(): v for k, v in (fix.get('dict') or {}).items()}
    out = []
    for w in words:
        core = w['w'].strip('.,!?…:;«»"()')
        t = w['w']
        if core.lower() in d:
            t = t.replace(core, d[core.lower()])
        for a in fix.get('at') or []:
            if abs(float(a['t']) - w['s']) < 0.08:
                t = a['to']
        if t:
            out.append({**w, 'w': t})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('clip')
    ap.add_argument('--whisper', action='store_true')
    ap.add_argument('--apply', action='store_true')
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    cdir = PROJ / 'public/clips' / a.clip
    dg = deepgram(a.clip)
    (OUT / f'{a.clip}.dg.json').write_text(json.dumps(dg, ensure_ascii=False, indent=0), encoding='utf-8')
    print(f'Deepgram on the voice track: {len(dg)} words, last end {dg[-1]["e"]:.2f} s')
    print('TEXT:', ' '.join(w['w'] for w in dg))
    if a.whisper:
        rows, ww = whisper(a.clip)
        (OUT / f'{a.clip}.whisper.txt').write_text('\n'.join(rows), encoding='utf-8')
        print('WHISPER:\n' + '\n'.join(rows))
        A = norm(' '.join(w['w'] for w in dg))
        B = norm(' '.join(w for w, _, _ in ww))
        sm = difflib.SequenceMatcher(None, A, B, autojunk=False)
        lines = []
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag != 'equal':
                lines.append(f'{tag:8s} DG: {" ".join(A[i1:i2]) or "-"}   |   WHISPER: {" ".join(B[j1:j2]) or "-"}')
        (OUT / f'{a.clip}.diff.txt').write_text('\n'.join(lines), encoding='utf-8')
        print(f'DIFF DG vs Whisper ({len(lines)} places; numbers as digits vs words are expected):\n' + '\n'.join(lines))
    if a.apply:
        g = cdir / 'words.global.json'
        if not g.exists() and (cdir / 'words.json').exists():
            g.write_bytes((cdir / 'words.json').read_bytes())
        fixf = cdir / 'words_fix.json'
        fix = json.loads(fixf.read_text(encoding='utf-8')) if fixf.exists() else {}
        words = apply_fix(dg, fix)
        (cdir / 'words.json').write_text(json.dumps(words, ensure_ascii=False), encoding='utf-8', newline='\n')
        print(f'words.json written: {len(words)} words (fix file: {"yes" if fix else "none"})')


if __name__ == '__main__':
    main()
