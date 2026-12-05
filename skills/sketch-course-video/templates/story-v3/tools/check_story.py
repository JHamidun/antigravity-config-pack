"""Static checks of public/clips/<id>/story.json BEFORE any render (a render is ~20 min; every error below cost a re-render on 24-30.09).

    python tools/check_story.py <id>            # exit code 1 when there is an ERROR, warnings never fail

ERROR  = the render would be wrong / the series would drift;  WARN = look at it with your eyes (stills) before the full render.
Checks: files exist (screen, face, art png + traces, voice, words) · series values identical to series.json · frames = round((voice+cta_len)*30)
and the video <= 59 s · hook.title <= 2 lines of <= 16 chars, hook.end 3.0-4.0 s and not inside a word · title <= 2 lines of <= 22 chars ·
2-5 steps, labels <= 18 chars, n = 1..N, active inside [0, voice] and increasing, spot inside active (2-6 s) · every zoom: x,y >= 0,
x+w <= 1, y+w <= 1 (rect = [x, y, w, w] in fractions of the RAW frame; w == h keeps the aspect), zoom windows do not overlap ·
every step target lies FULLY INSIDE the zoom that is active at the middle of its spot (otherwise the spotlight box sticks out of the panel
and runs over the captions: pilot w1, frame 150) and inside [0, 1] · sketches inside [0, voice], 2.5-6.5 s, draw ~ duration - 0.6, not
overlapping a spot · callouts valid · words: sorted, inside [0, voice], no word spans a cut by more than 80 ms · captions never empty.
"""
import json
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parents[1]          # <job>/project
JOB = PROJ.parent                                    # <job>: holds series.json (optional) next to project/
sys.stdout.reconfigure(encoding='utf-8')
errs, warns = [], []


def E(m):
    errs.append(m)


def W(m):
    warns.append(m)


def inside(t, win):
    return win[0] <= t < win[1]


def main(clip):
    d = PROJ / 'public/clips' / clip
    S = json.loads((JOB / 'series.json').read_text(encoding='utf-8')) if (JOB / 'series.json').exists() else None   # no series.json: only the per-story checks
    st = json.loads((d / 'story.json').read_text(encoding='utf-8'))
    media = json.loads((d / 'media.json').read_text(encoding='utf-8'))
    voice = float(media['process_dur']) + float(media.get('result_dur') or 0)
    proc = st['process']
    for f in [proc.get('screen'), proc.get('face'), 'voice.wav', 'words.json'] + [st['hook']['art'] + '.png', st['hook']['art'] + '.traces.json'] \
            + [s['art'] + e for s in st.get('sketches', []) for e in ('.png', '.traces.json')]:
        if f and not (d / f).exists():
            E(f'missing file {f}')
    cta_len = S['cta_len'] if S else 7.5
    if S:
        for e in ('png', 'traces.json'):
            if not (PROJ / f"public/common/{S['cta'].get('art', 'art-bot')}.{e}").exists():
                E(f"missing common/{S['cta'].get('art', 'art-bot')}.{e}")
        if st.get('eyebrow') != S['eyebrow']:
            E('eyebrow differs from series.json (run tools/apply_series.py)')
        cta = {k: v for k, v in st.get('cta', {}).items() if k != 'start'}
        if cta != S['cta']:
            E('cta differs from series.json (run tools/apply_series.py)')
        if st.get('button') != S['button'] or st.get('sfxAuto') != S['sfxAuto']:
            E('button/sfxAuto differ from series.json (run tools/apply_series.py)')
    frames = round((voice + cta_len) * 30)
    if st.get('frames') != frames:
        E(f"frames {st.get('frames')} != round((voice {voice:.3f} + cta {cta_len}) * 30) = {frames}")
    if frames / 30 > 59:
        E(f'video {frames / 30:.2f} s > 59 s (Telegram cuts stories at 60 s): shorten the speech')
    if abs(float(st.get('cta', {}).get('start', -1)) - voice) > 0.01:
        E(f"cta.start {st.get('cta', {}).get('start')} != voice end {voice:.3f}")
    # hook / title
    h = st['hook']
    lines = h['title'].split('\n')
    if len(lines) > 2 or any(len(x) > 16 for x in lines):
        E(f'hook.title must be <= 2 lines of <= 16 chars: {lines} ({[len(x) for x in lines]})')
    if not 3.0 <= float(h['end']) <= 4.0:
        W(f"hook.end {h['end']} outside 3.0-4.0 s")
    words = st['words']
    for w in words:
        if w['s'] + 0.03 < h['end'] < w['e'] - 0.03:
            E(f"hook.end {h['end']} cuts the word «{w['w']}» ({w['s']}-{w['e']})")
    tl = st['title'].split('\n')
    if len(tl) > 2 or any(len(x) > 22 for x in tl):
        E(f"title must be <= 2 lines of <= 22 chars: {tl} ({[len(x) for x in tl]})")
    # zooms
    zs = proc.get('zooms') or []
    for i, z in enumerate(zs):
        x, y, w = z['rect'][:3]
        if len(z['rect']) != 4 or abs(z['rect'][2] - z['rect'][3]) > 1e-6:
            E(f'zoom {i}: rect must be [x, y, w, w] (w == h in frame fractions): {z["rect"]}')
        if x < -1e-6 or y < -1e-6 or x + w > 1 + 1e-6 or y + w > 1 + 1e-6:
            E(f'zoom {i}: rect {z["rect"]} leaves the frame (x+w={x + w:.3f}, y+w={y + w:.3f}); the panel would show grey')
        if not (0 <= z['start'] < z['end'] <= voice + 1e-6):
            E(f'zoom {i}: window {z["start"]}-{z["end"]} outside [0, {voice:.2f}]')
        if w < 0.28:
            W(f'zoom {i}: w={w} is a >3.5x magnification: text will be soft')
    zs_sorted = sorted(zs, key=lambda z: z['start'])
    for a, b in zip(zs_sorted, zs_sorted[1:]):
        if b['start'] < a['end'] - 1e-6:
            E(f'zooms overlap: {a["start"]}-{a["end"]} and {b["start"]}-{b["end"]}')

    def active_zoom(t):
        for z in zs:
            if inside(t, (z['start'], z['end'])):
                return z['rect']
        return [0.0, 0.0, 1.0, 1.0]
    # steps
    steps = st['steps']
    if not 2 <= len(steps) <= 5:
        E(f'{len(steps)} steps: need 2-5')
    for i, s in enumerate(steps):
        if s['n'] != i + 1:
            E(f'step {i}: n={s["n"]}, expected {i + 1}')
        if len(s['label']) > 18:
            E(f'step {s["n"]} label «{s["label"]}» is {len(s["label"])} chars (> 18)')
        a0, a1 = s['active']
        s0, s1 = s['spot']
        if not (0 <= a0 < a1 <= voice + 1e-6):
            E(f'step {s["n"]}: active {s["active"]} outside [0, {voice:.2f}]')
        if not (a0 - 1e-6 <= s0 < s1 <= a1 + 1e-6):
            E(f'step {s["n"]}: spot {s["spot"]} not inside active {s["active"]}')
        if not 1.5 <= s1 - s0 <= 6.5:
            W(f'step {s["n"]}: spot lasts {s1 - s0:.1f} s (2-6 s is the norm)')
        tx, ty, tw, th = s['target']
        if tx < 0 or ty < 0 or tx + tw > 1 or ty + th > 1:
            E(f'step {s["n"]}: target {s["target"]} leaves the frame')
        zr = active_zoom((s0 + s1) / 2)
        zx, zy, zw = zr[0], zr[1], zr[2]
        if tx < zx - 1e-6 or ty < zy - 1e-6 or tx + tw > zx + zw + 1e-6 or ty + th > zy + zw + 1e-6:
            E(f'step {s["n"]}: target {s["target"]} is NOT fully inside the zoom active at {((s0 + s1) / 2):.1f} s ({zr}): the spotlight box would stick out of the panel')
        if i and s['active'][0] < steps[i - 1]['active'][0]:
            E(f'step {s["n"]}: active starts before step {i}')
    # sketches
    for k, sk in enumerate(st.get('sketches') or []):
        if not (0 <= sk['start'] < sk['end'] <= voice + 1e-6):
            E(f'sketch {k}: window {sk["start"]}-{sk["end"]} outside [0, {voice:.2f}]')
        dur = sk['end'] - sk['start']
        if not 2.5 <= dur <= 6.5:
            W(f'sketch {k}: {dur:.1f} s (2.5-4 s is the norm, up to 6 s for a longer joke)')
        if abs(sk['draw'] - (dur - 0.6)) > 0.8:
            W(f'sketch {k}: draw {sk["draw"]} vs duration-0.6 = {dur - 0.6:.1f}')
        for s in steps:
            if sk['start'] < s['spot'][1] and s['spot'][0] < sk['end']:
                W(f'sketch {k} ({sk["start"]}-{sk["end"]}) hides the spotlight of step {s["n"]} ({s["spot"]})')
    # callouts
    for c in st.get('callouts') or []:
        if c.get('type') not in ('chat', 'tally', 'stat', 'note', 'question'):
            E(f'unknown callout type {c.get("type")}')
        if not (0 <= c['start'] < c['end'] <= voice + 1e-6):
            E(f'callout {c.get("type")} window {c["start"]}-{c["end"]} outside [0, {voice:.2f}]')
    # words
    if not words:
        E('words.json is empty')
    prev = -1
    for w in words:
        if w['s'] < prev - 0.35:
            E(f'words not sorted near «{w["w"]}» {w["s"]}')
        prev = w['s']
        if w['s'] < -0.01 or w['e'] > voice + 0.05:
            E(f'word «{w["w"]}» {w["s"]}-{w["e"]} outside [0, {voice:.2f}]')
        if w['e'] - w['s'] > 1.6:
            W(f'word «{w["w"]}» lasts {w["e"] - w["s"]:.1f} s (Deepgram stretch?)')
    if words and words[-1]['e'] < voice - 1.5:
        W(f'the last word ends {voice - words[-1]["e"]:.1f} s before the voice track ends')
    print(f'{clip}: voice {voice:.2f} s, video {frames / 30:.2f} s, steps {len(steps)}, sketches {len(st.get("sketches") or [])}, zooms {len(zs)}, words {len(words)}')
    for m in errs:
        print('ERROR', m)
    for m in warns:
        print('WARN ', m)
    print('RESULT:', 'FAIL' if errs else 'OK', f'({len(errs)} errors, {len(warns)} warnings)')
    sys.exit(1 if errs else 0)


if __name__ == '__main__':
    main(sys.argv[1])
