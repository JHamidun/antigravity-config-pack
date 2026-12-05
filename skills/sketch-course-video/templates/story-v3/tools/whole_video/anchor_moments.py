"""Step 3 of the whole-video route: merge all Gemini proposals, snap each to the words by its QUOTES, cluster duplicates, write a reading list.

    python tools/whole_video/anchor_moments.py <job>/whole_video.json
        -> <job>/gemini/candidates.json   (clusters with the anchored span, models that found it, mean score, the best proposal)
        -> <job>/gemini/CANDIDATES.md     (one block per cluster: hook, payoff, screen, risks)

Why quotes: model timecodes drift by tens of seconds even with the clock burned into the picture; words do not. For every proposal the hook quote is
fuzzy-matched against the words within +-100 s of the model's t_in and the payoff quote around t_out; the span between them is the anchored moment.
A proposal whose quotes are not found (ratio < 0.55) or whose span is outside 8-110 s stays unanchored and is flagged — read it before using it.
Clusters: proposals that overlap by more than 35 % of the shorter one are one moment. A moment found by BOTH models is the first thing to look at.
Next: contact sheet of one frame per candidate (look at the slides), read the text of the shortlisted ones with tools/whole_video/sent.py, pick 5-8 of
DIFFERENT kinds (number / myth / metaphor / steps / story / tool / call), then briefs per story.
"""
import difflib
import glob
import json
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding='utf-8')  # type: ignore[attr-defined]
CFG_PATH = Path(sys.argv[1]).resolve()
CFG = json.loads(CFG_PATH.read_text(encoding='utf-8'))
JOB = CFG_PATH.parent
G = JOB / 'gemini'
WORDS = json.loads((JOB / CFG['words_json']).read_text(encoding='utf-8'))['words']


def norm(s):
    return re.sub(r'[^a-zа-я0-9% ]+', ' ', s.lower().replace('ё', 'е')).split()


NW = [(norm(w.get('punctuated_word') or w['word']) or [''])[0] for w in WORDS]


def sec(t):
    p = [int(x) for x in re.findall(r'\d+', t)][:3]
    while len(p) < 3:
        p.insert(0, 0)
    return p[0] * 3600 + p[1] * 60 + p[2]


def best_match(quote, centre, span=100.0):
    q = [x for x in norm(quote) if x]
    if len(q) < 3:
        return None
    idx = [i for i, w in enumerate(WORDS) if centre - span <= w['start'] <= centre + span]
    best = (0.0, None, None)
    n = len(q)
    for i0 in idx:
        for L in (n - 1, n, n + 1, n + 2):
            if L < 3 or i0 + L > len(NW):
                continue
            r = difflib.SequenceMatcher(None, q, NW[i0:i0 + L]).ratio()
            if r > best[0]:
                best = (r, i0, i0 + L - 1)
    return best


def speaker_share(a, b, main=0):
    ws = [w for w in WORDS if a <= w['start'] <= b]
    return sum(1 for w in ws if w.get('speaker') == main) / len(ws) if ws else 0.0


def text_of(a, b):
    return ' '.join((w.get('punctuated_word') or w['word']) for w in WORDS if a - 0.01 <= w['start'] <= b)


def hms(t):
    t = int(round(t))
    return f'{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}'


cands = []
for f in sorted(glob.glob(str(G / 'raw' / '*_c*.json'))):
    d = json.loads(Path(f).read_text(encoding='utf-8'))
    mk = Path(f).name.split('_')[0]
    for m in d['result'].get('moments', []):
        try:
            ti, to = sec(m['t_in']), sec(m['t_out'])
        except Exception:
            continue
        h, p = best_match(m.get('hook_quote', ''), ti), best_match(m.get('payoff_quote', ''), to)
        a = WORDS[h[1]]['start'] if h and h[0] >= 0.55 and h[1] is not None else None
        b = WORDS[p[2]]['end'] if p and p[0] >= 0.55 and p[2] is not None else None
        ok = a is not None and b is not None and 8 <= b - a <= 110
        c = dict(model=mk, chunk=d['chunk'], gem_in=ti, gem_out=to, title=m.get('title'), type=m.get('type'), score=m.get('score'), energy=m.get('energy'),
                 hook=m.get('hook_quote'), payoff=m.get('payoff_quote'), slides=m.get('slides'), screen=m.get('what_on_screen'), sketch=m.get('sketch_ideas'),
                 why=m.get('why_cool'), risks=m.get('risks'), hook_ratio=round(h[0], 2) if h else 0, pay_ratio=round(p[0], 2) if p else 0, a=a, b=b, anchored=ok)
        if ok and a is not None and b is not None:
            c['dur'] = round(b - a, 1)
            c['spk0'] = round(speaker_share(a, b), 2)
            c['text'] = text_of(a, b)
        cands.append(c)

for c in cands:
    c['s'] = c['a'] if c['anchored'] else c['gem_in']
    c['e'] = c['b'] if c['anchored'] else c['gem_out']
cands.sort(key=lambda c: c['s'])
clusters = []
for c in cands:
    for cl in clusters:
        if min(cl['e'], c['e']) - max(cl['s'], c['s']) > 0.35 * min(cl['e'] - cl['s'], c['e'] - c['s']):
            cl['members'].append(c)
            cl['s'], cl['e'] = min(cl['s'], c['s']), max(cl['e'], c['e'])
            break
    else:
        clusters.append(dict(s=c['s'], e=c['e'], members=[c]))
out = []
for i, cl in enumerate(clusters):
    ms = cl['members']
    models = sorted({m['model'] for m in ms})
    sc = [m['score'] for m in ms if m['score']]
    best = max(ms, key=lambda m: (m['anchored'], m['score'] or 0))
    out.append(dict(id=f'M{i + 1:02d}', start=round(cl['s'], 2), end=round(cl['e'], 2), n_models=len(models), models=models,
                    avg_score=round(sum(sc) / len(sc), 1) if sc else 0, titles=[m['title'] for m in ms], best=best, members=ms))
out.sort(key=lambda x: (-x['n_models'], -x['avg_score'], x['start']))
(G / 'candidates.json').write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
lines = ['# Кандидаты в сторис (время записи)\n']
for x in sorted(out, key=lambda x: x['start']):
    b = x['best']
    lines.append(f"## {x['id']} [{hms(x['start'])}-{hms(x['end'])}] моделей {x['n_models']} ({'+'.join(x['models'])}), ср. оценка {x['avg_score']}, {b.get('dur', '?')} с, "
                 f"привязка {'ДА' if b['anchored'] else 'НЕТ'}")
    lines += [f"- **{b['title']}** · {b['type']} · {b['slides']}", f"- крючок: {b['hook']}", f"- развязка: {b['payoff']}", f"- экран: {b['screen']}"]
    if b.get('risks'):
        lines.append(f"- риски: {b['risks']}")
    lines.append(f"- другие названия: {' | '.join(sorted(set(x['titles'])))}\n")
(G / 'CANDIDATES.md').write_text('\n'.join(lines), encoding='utf-8')
print(len(cands), 'proposals ->', len(out), 'clusters; anchored', sum(1 for c in cands if c['anchored']), '; found by both models', sum(1 for x in out if x['n_models'] == 2))
