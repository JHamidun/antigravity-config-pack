"""Print the sentences of a range of the words file with start/end and the pause to the next one (use it to pick sentence-boundary edges).

    python tools/whole_video/sent.py <words.json> <from> <to>          # from/to: seconds or h:mm:ss of the recording clock
    python tools/whole_video/sent.py transcript/P1.words.json 1:20:35 1:21:30

Deepgram times at sentence ends are optimistic: the last word is stretched into the pause and the next phrase may overlap it by 1-2 s (negative
pause in the printout). Read WHICH sentence is the boundary here, then place the real cut with tools/edges.py (audio) and confirm with edge_check --dg.
"""
import json
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding='utf-8')  # type: ignore[attr-defined]


def sec(x):
    t = 0.0
    for v in re.split(':', x):
        t = t * 60 + float(v)
    return t


def hms(t):
    t = max(0, t)
    return f'{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}'


W = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))['words']
a, b = sec(sys.argv[2]), sec(sys.argv[3])
ws = [w for w in W if a - .01 <= w['start'] <= b]
sent, cur = [], []
for w in ws:
    cur.append(w)
    if re.search(r'[.?!…]$', w.get('punctuated_word') or w['word']):
        sent.append(cur)
        cur = []
if cur:
    sent.append(cur)
for i, s in enumerate(sent):
    gap = (sent[i + 1][0]['start'] - s[-1]['end']) if i + 1 < len(sent) else 0
    print(f"{hms(s[0]['start'])} - {hms(s[-1]['end'])}  ({s[-1]['end'] - s[0]['start']:4.1f}s, pause {gap:3.1f}s)  {s[0].get('speaker')}: {' '.join(w.get('punctuated_word') or w['word'] for w in s)}")
