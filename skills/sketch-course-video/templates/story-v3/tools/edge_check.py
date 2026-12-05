"""Check every audio cut of a story EDL: does the edge sit in a pause, or inside a word?

    python tools/edge_check.py <source audio|video> <edl.json|plan.json> [--pieces 0,3] [--map P2=path]
                               [--raw] [--dg] [--json]

Why (30.09, stories z1/z4 from a Zoom lesson): edges "snapped to the quietest point" by Deepgram word times chopped
words - «компью|тер», «бы|стро», «директо|ра» - because the quietest point inside the window was the closure of a
plosive (п/т/к) INSIDE the word, and Deepgram stretches the last word of a phrase into the pause and shifts its
neighbours. A trailing «И там…» and the tail of a participant's name («Антон» before «с правилами») were audible.
What caught them: a 10 ms envelope with the HF/LF ratio at the cut, and Deepgram run on EACH cut piece alone.

Input
  edl.json (template, public/clips/<id>/edl.json): pieces[].src / in / out, "text" or "note" = expected words.
  A piece whose "in" equals the previous "out" of the same src (play order: process pieces, then result) is
  continuous audio: that joint is not a cut and is skipped.
  plan JSON: pieces[] with rec_in / rec_out (rec_in_snap / rec_out_snap win when present; --raw ignores them)
  or in / out, "text" = expected words.
  The positional audio serves every src tag; --map TAG=path gives one tag its own file (several sources).

Output per edge (IN = piece start, OUT = piece end; the kept side is after IN and before OUT)
  strip   10 ms RMS as -dBFS from -300 to +300 ms, "|" at the cut (60 = -60 dBFS: silence; 20 = loud speech)
  hf/lf   energy 3.5-8 kHz over 100-1000 Hz, dB, 20 ms at the cut and a +-50 ms strip: > 0 is a sibilant or
          fricative («с», «ш»), a plosive closure is a 40-70 ms dip of both
  pause   length of the quiet run (25 dB under the speech peak) that holds the cut: 0 = no pause at all
  verdict OK or RISKY, reasons:
    inside-sound  level at the cut within 15 dB of the local speech peak (cut through a voiced sound)
    closure       the cut sits in a dip (pause-level, or 15 dB under the peak) shorter than 90 ms with speech
                  within 100 ms on both sides: a plosive closure inside a word (z1 «компью|тер»: 70 ms dip,
                  z4 «директо|ра»: 60 ms at -46 dB between a weak «к» and a loud «о»)
    sibilant      HF > LF by 6 dB within 30 ms of the cut, 15 dB over the noise floor (cut touches «с»/«ш»)
    fragment?     the kept side starts (IN) / ends (OUT) with a burst <= 350 ms touching the cut and cut off from
                  the piece by a >= 120 ms pause: the tail/head of a neighbouring word. Heuristic - confirm by --dg
  --dg    every checked piece cut to 16 kHz mono and sent to Deepgram nova-3 (ru, smart_format) on its own: prints
          the first and last 3 recognised words with times next to the expected ones. The external oracle - it
          hears the «И там…» the envelope cannot name, and a lost first consonant («Правилами» for «С правилами»).
          A word end marked ">" was stretched by Deepgram past the end of the piece (normal for the last word).
          Costs cents (only the pieces). Key: DEEPGRAM_API_KEY from ~/.claude/.credentials.master.env (never printed).
  --json  machine output (same data). Exit code is always 0: this is a diagnostic.
Fix a RISKY edge by moving it into the pause (look at the strip), then re-run; for a short «с» right before a
closure a fade-in of 8 ms instead of 12-30 keeps the consonant.
Calibration (30.09, z1 + z4 plans against the edges shipped after hand fixes): every known bad snap is RISKY
(«компью|тер», «Антон|с правилами», «бы|стро», «директо|ра», cut «Вот»), the z4 fixes read OK. A cut where the
speaker leaves no pause at all stays RISKY even when it shipped - decide by ear or by --dg. The two checks do not
replace each other: DG heard «компьютер» in the chopped piece, the envelope flagged it; the envelope cannot say
that «С» is gone, DG can. "fragment?" did not fire on z1/z4 (no such edge there) - unproven heuristic.
"""
import argparse
import io
import json
import os
import re
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

sys.stdout.reconfigure(encoding='utf-8')
SR = 32000                       # enough bandwidth for «с» (4-8 kHz)
HOP = SR // 100                  # 10 ms
WIN = 0.8                        # seconds read on each side of a cut
LOW = getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0)


def read(path, t0, dur, sr=SR):
    pre = max(0.0, -t0)
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-ss', f'{max(0.0, t0):.4f}', '-t', f'{dur - pre:.4f}', '-i', path, '-vn',
                          '-ac', '1', '-ar', str(sr), '-f', 's16le', '-'], capture_output=True, stdin=subprocess.DEVNULL,
                         creationflags=LOW).stdout
    x = np.frombuffer(raw, np.int16).astype(np.float32) / 32768
    return np.concatenate([np.zeros(int(round(pre * sr)), np.float32), x])


def frames_db(x):
    n = len(x) // HOP
    f = x[:n * HOP].reshape(n, HOP)
    return 20 * np.log10(np.sqrt((f ** 2).mean(axis=1)) + 1e-9)


def band_ratio(seg):
    if len(seg) < 64:
        return 0.0
    spec = np.abs(np.fft.rfft(seg * np.hanning(len(seg)))) ** 2
    fr = np.fft.rfftfreq(len(seg), 1 / SR)
    hf = spec[(fr >= 3500) & (fr <= 8000)].sum()
    lf = spec[(fr >= 100) & (fr <= 1000)].sum()
    return float(10 * np.log10((hf + 1e-12) / (lf + 1e-12)))


def analyse(path, t, side):
    """side +1 = IN (kept after the cut), -1 = OUT (kept before the cut)"""
    x = read(path, t - WIN, 2 * WIN)
    c = int(round(WIN * 100))                              # cut = boundary between frame c-1 and frame c
    db = frames_db(x)
    s = int(round(WIN * SR))
    cut_db = float(20 * np.log10(np.sqrt((x[s - SR // 100:s + SR // 100] ** 2).mean()) + 1e-9))   # +-10 ms
    near = db[max(0, c - 30):c + 30]
    speech = float(np.percentile(near, 95))
    floor = float(np.percentile(db, 10))
    q = max(floor + 6, speech - 25)                        # "quiet" (a pause) for this window
    d = speech - 15                                        # "dip": a closure need not reach the pause level
    hf_cut = band_ratio(x[s - SR // 50:s + SR // 50])      # 40 ms centred on the cut
    hf_strip = [round(band_ratio(x[s + k * HOP - HOP: s + k * HOP + HOP])) for k in range(-5, 6)]   # 20 ms each
    reasons, frag = [], None
    pause_ms, dip_ms = run_ms(db, c, q), run_ms(db, c, d)
    if speech - floor < 15:
        verdict = 'OK'                                     # no speech within 300 ms: a pause
    else:
        # 15, not 12: on z1 the cut through the tail of «Антон» (known bad, 30.09) sat 12.3 dB under the speech peak
        if cut_db > speech - 15:
            reasons.append('inside-sound')
        for run in (pause_ms, dip_ms):                     # deep (pause-level) or shallow (15 dB) dip
            if run and run[0] < 90:
                lo, hi = run[1], run[2]
                left, right = db[max(0, lo - 10):lo], db[hi:hi + 10]
                if len(left) and len(right) and left.max() >= speech - 12 and right.max() >= speech - 12:
                    reasons.append('closure')
                    break
        # a sibilant/fricative within 30 ms of the cut, well above the noise floor: the cut touches a consonant
        # (z1: «То есть, | с одной» - the «с» ended 5 ms before the snapped IN)
        for k in range(-3, 4):
            a0 = s + k * HOP - HOP
            seg = x[max(0, a0):a0 + 2 * HOP]
            lvl = float(20 * np.log10(np.sqrt((seg ** 2).mean()) + 1e-9))
            if band_ratio(seg) > 6 and lvl > floor + 15:
                reasons.append('sibilant')
                break
        frag = fragment(db, c, side, speech, q)
        if frag:
            reasons.append('fragment?')
        verdict = 'RISKY' if reasons else 'OK'
    return dict(t=round(t, 3), side='IN' if side > 0 else 'OUT', verdict=verdict, reasons=reasons, cut_db=round(cut_db, 1),
                speech_db=round(speech, 1), floor_db=round(floor, 1), pause_ms=pause_ms[0] if pause_ms else 0,
                dip_ms=dip_ms[0] if dip_ms else 0, hf_lf_db=round(hf_cut, 1), hf_strip=hf_strip,
                strip=[int(round(-v)) for v in db[c - 30:c + 30]], fragment=frag)


def run_ms(db, c, thr):
    """run of frames below thr that touches the cut (frame c-1 or c) -> (ms, lo, hi) or None"""
    lo, hi = c, c
    while lo > 0 and db[lo - 1] < thr:
        lo -= 1
    while hi < len(db) and db[hi] < thr:
        hi += 1
    return ((hi - lo) * 10, lo, hi) if hi > lo else None


def fragment(db, c, side, speech, q):
    """burst touching the cut on the kept side, then a real pause, then speech -> (burst_ms, gap_ms)"""
    seq = db[c:c + 70] if side > 0 else db[:c][::-1][:70]
    voiced = seq >= speech - 15
    idx = np.flatnonzero(voiced[:3])                       # the burst must touch the cut (within 20 ms)
    if not len(idx):
        return None
    i = int(idx[0])
    j = i
    while j < len(seq) and (voiced[j] or (j + 1 < len(seq) and voiced[j + 1] and seq[j] >= q)):
        j += 1                                             # a 10 ms wobble above "quiet" stays inside the burst
    k = j
    while k < len(seq) and seq[k] < q:
        k += 1
    burst, gap = j - i, k - j
    if 0 < burst <= 35 and gap >= 12 and k < len(seq) and voiced[k]:
        return [burst * 10, gap * 10]
    return None


def strip_text(e):
    s = e['strip']
    return ' '.join(('|' if i == 30 else '') + str(v) for i, v in enumerate(s))


# ---------------------------------------------------------------- pieces
def load_pieces(path, raw):
    d = json.loads(Path(path).read_text(encoding='utf-8'))
    ps = d['pieces'] if isinstance(d, dict) else d
    out = []
    for i, p in enumerate(ps):
        if 'rec_in' in p:
            a = p['rec_in'] if raw else p.get('rec_in_snap', p['rec_in'])
            b = p['rec_out'] if raw else p.get('rec_out_snap', p['rec_out'])
        else:
            a, b = p['in'], p['out']
        src = p.get('src', '')
        out.append(dict(i=p.get('i', i), src=src if isinstance(src, str) else '', a=float(a), b=float(b),
                        part=p.get('part', 'process'), text=p.get('text') or p.get('note') or ''))
    play = sorted(out, key=lambda p: p['part'] == 'result')             # the template's play order
    for k, p in enumerate(play):
        prev = play[k - 1] if k else None
        nxt = play[k + 1] if k + 1 < len(play) else None
        p['cont_in'] = bool(prev) and prev['src'] == p['src'] and abs(prev['b'] - p['a']) < .02
        p['cont_out'] = bool(nxt) and nxt['src'] == p['src'] and abs(nxt['a'] - p['b']) < .02
    return out


# ---------------------------------------------------------------- Deepgram oracle
def dg_key():
    try:
        from dotenv import load_dotenv
        load_dotenv(Path.home() / '.claude/.credentials.master.env')
    except ImportError:
        pass
    return os.getenv('DEEPGRAM_API_KEY')


def dg_piece(path, a, b, key):
    import requests
    x = read(path, a, b - a, 16000)
    bio = io.BytesIO()
    with wave.open(bio, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())
    r = requests.post('https://api.deepgram.com/v1/listen',
                      params={'model': 'nova-3', 'language': 'ru', 'smart_format': 'true', 'punctuate': 'true'},
                      headers={'Authorization': 'Token ' + key, 'Content-Type': 'audio/wav'}, data=bio.getvalue(), timeout=120)
    r.raise_for_status()
    alt = r.json()['results']['channels'][0]['alternatives'][0]
    dur = len(x) / 16000
    # nova-3 stretches the last word past the end of the file (z1: «компьютер» 4.32-6.56 s in a 4.58 s piece):
    # clip to the piece, keep the flag
    return [dict(w=w.get('punctuated_word', w['word']), s=round(w['start'], 2), e=round(min(w['end'], dur), 2),
                 stretched=w['end'] > dur + .05) for w in alt.get('words', [])]


norm = lambda t: re.sub(r'[^\w]+', '', t.lower().replace('ё', 'е'))


def compare(words, text):
    exp = text.split()
    got = [norm(w['w']) for w in words]
    head = bool(exp) and bool(got) and norm(exp[0]) in got[:2]
    tail = bool(exp) and bool(got) and norm(exp[-1]) in got[-2:]
    return head, tail


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('audio', help='source audio (or video) on the EDL clock')
    ap.add_argument('edl', help='edl.json (in/out) or a plan JSON (rec_in/rec_out, snaps)')
    ap.add_argument('--pieces', help='only these piece indexes, e.g. 0,3')
    ap.add_argument('--map', action='append', default=[], help='TAG=path: audio for one src tag (repeat)')
    ap.add_argument('--raw', action='store_true', help='plan JSON: use rec_in/rec_out, ignore the *_snap edges')
    ap.add_argument('--dg', action='store_true', help='Deepgram each piece alone: first/last words vs the expected text')
    ap.add_argument('--json', action='store_true', help='machine output')
    a = ap.parse_args()
    amap = dict(m.split('=', 1) for m in a.map)
    pieces = load_pieces(a.edl, a.raw)
    tags = {p['src'] for p in pieces}
    if len(tags) > 1 and not tags <= set(amap):
        print(f'warning: EDL has sources {sorted(tags)}; unmapped ones are read from {a.audio}', file=sys.stderr)
    want = {int(v) for v in a.pieces.split(',')} if a.pieces else None
    key = dg_key() if a.dg else None
    if a.dg and not key:
        print('warning: DEEPGRAM_API_KEY not found - --dg skipped', file=sys.stderr)
    report = []
    for k, p in enumerate(pieces):
        if want is not None and k not in want:
            continue
        src = amap.get(p['src'], a.audio)
        edges = []
        for side, t, cont in ((1, p['a'], p['cont_in']), (-1, p['b'], p['cont_out'])):
            edges.append(dict(t=round(t, 3), side='IN' if side > 0 else 'OUT', verdict='CONT', reasons=['continuous audio'])
                         if cont else analyse(src, t, side))
        item = dict(piece=k, i=p['i'], src=p['src'], in_=p['a'], out=p['b'], text=p['text'], edges=edges)
        if key:
            try:
                ws = dg_piece(src, p['a'], p['b'], key)
                head, tail = compare(ws, p['text'])
                item['dg'] = dict(first=ws[:3], last=ws[-3:], words=len(ws), head_match=head, tail_match=tail)
            except Exception as ex:                          # network / quota: report, keep checking the envelope
                item['dg'] = dict(error=f'{type(ex).__name__}: {str(ex)[:200]}')
        report.append(item)
        if a.json:
            continue
        txt = p['text']
        print(f"-- piece {k} [{p['src']}] {p['a']:.3f} -> {p['b']:.3f} ({p['b'] - p['a']:.2f} s)  «{txt[:45]}{' … ' + txt[-35:] if len(txt) > 80 else txt[45:80]}»")
        for e in edges:
            if e['verdict'] == 'CONT':
                print(f"   {e['side']:<3} {e['t']:.3f}  CONT (continuous audio, not a cut)")
                continue
            keep = 'kept →' if e['side'] == 'IN' else '← kept'
            why = f"  [{', '.join(e['reasons'])}]" if e['reasons'] else ''
            frag = f" burst {e['fragment'][0]} ms + gap {e['fragment'][1]} ms" if e.get('fragment') else ''
            print(f"   {e['side']:<3} {e['t']:.3f}  {e['verdict']:<5}{why}  cut {e['cut_db']} dB, speech {e['speech_db']}, "
                  f"floor {e['floor_db']}, pause {e['pause_ms']} ms, dip {e['dip_ms']} ms, hf/lf {e['hf_lf_db']:+.0f} dB{frag}  ({keep})")
            print(f"       {strip_text(e)}")
            print(f"       hf/lf -50..+50 ms: {' '.join(f'{v:+d}' for v in e['hf_strip'])}")
        if 'dg' in item:
            d = item['dg']
            if 'error' in d:
                print(f"   DG error: {d['error']}")
            else:
                fw = ' '.join(f"{w['w']}@{w['s']:.2f}" for w in d['first'])
                lw = ' '.join(f"{w['w']}@{w['s']:.2f}-{w['e']:.2f}{'>' if w['stretched'] else ''}" for w in d['last'])
                exp = txt.split()
                print(f"   DG first: {fw:<44} expected: {' '.join(exp[:3])}{'' if d['head_match'] else '   <- CHECK'}")
                print(f"   DG last : {lw:<44} expected: {' '.join(exp[-3:])}{'' if d['tail_match'] else '   <- CHECK'}")
    if a.json:
        print(json.dumps(report, ensure_ascii=False, indent=1))
    else:
        edges = [e for r in report for e in r['edges'] if e['verdict'] != 'CONT']
        risky = [f"p{r['piece']} {e['side']}" for r in report for e in r['edges'] if e['verdict'] == 'RISKY']
        print(f"== {len(edges)} cuts checked, {len(risky)} RISKY{': ' + ', '.join(risky) if risky else ''}")


if __name__ == '__main__':
    main()
