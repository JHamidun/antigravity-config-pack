"""Privacy OCR for story screens: find private text on the screen video, then burn a pixelate+blur over it.

    python tools/ocr_privacy.py scan <video> --out hits.jsonl [--every 0.5] [--offset 0] [--until 0]
                                [--crop x,y,w,h] [--names names.txt] [--ignore REGEX] [--reuse-ocr]
    python tools/ocr_privacy.py burn <video> <hits.jsonl|boxes.json> <out.mp4> [--pad 12 | --pad l,t,r,b]
                                [--hold 0.55] [--pieces media.json|pieces.json] [--part process|result]
                                [--cats a,b] [--dry-run]

Why (story production 30.09, ./video-jobs/intensiv-p2-day1-clips): the story panel shows a 3560 px screen at
0.28-0.46 scale and the chat text of Claude Code is readable on pause - C:\\Users\\<name>\\... sits in almost every
frame. Three things went wrong there and are fixed here by construction:
  * an ffmpeg split/boxblur/overlay chain with 100-250 boxes hung for tens of minutes with an empty file ->
    burn works frame by frame in OpenCV (pixelate + Gaussian) and pipes raw frames to libx264;
  * a blur window of +-0.55 s around an OCR sample spilled into the neighbouring piece (another screen, maybe
    zoomed) -> the window is clamped to the output piece that holds the sample (media.json piece map);
  * the ffmpeg fps=2 sampler labelled its frames too early: re-measured on z5 frame by frame, the sample
    labelled 3.50 s showed a layout that appears at 3.70 s and the one labelled 4.00 s showed the next piece
    (starts 4.167 s) - 6+ frames, not the 1 frame (+1/30 s) patched in production -> scan selects frames by
    decode index and stamps a sample with its own index: t = frame / fps.
Measured 30.09 (your GPU laptop): scan ~1.5 s per 2160x1262 sample (a 44 s clip at 0.5 s: 155 s); burn of that
clip with 86 hits 22 s, with 300 boxes 31 s.

scan
  easyocr ru+en (GPU when torch sees CUDA) on the frames every --every s from --offset (a second pass with
  --offset 0.25 hits the frames between a 0.5 s scan) until --until (0 = end). --crop limits OCR to a region
  (boxes are still reported in full-video pixels). Writes one JSON line per hit:
      {"t": 4.0, "frame": 120, "cat": "userpath", "cats": ["userpath"], "match": "Users |alice",
       "text": "C: [Users |alice AppData", "box": [x1, y1, x2, y2], "conf": 0.72}
  and the raw OCR next to it (<out>.ocr.jsonl; --reuse-ocr re-classifies from it without OCR, e.g. after adding
  a name). Categories are deliberately NARROW (owner's decision 30.09: skill names, demo project names and UI
  lists are not private - no broad "client"/"messenger" categories here, add a name to --names instead):
      email      user@your-domain.invalid
      at-handle  @username (not e-mail, not an npm scope @org/pkg, not a file @README.md, not code decorators)
      userpath   C:\\Users\\<name>, /Users/<name>, /home/<name>, C--Users-<name> (OCR-tolerant: | [ ] for \\);
                 every <name> seen there is learned and caught alone too («alice |. claude |projects»); the box
                 is extended over the same-line items to the right (the rest of the path, "ext" = items added)
      secret     sk-..., gh*_..., github_pat_..., xox?-..., AIza..., Bearer ..., bot tokens, hex/base64 >= 32
      phone      RU (+7 / 8 ...) and BR (+55 ..., (81) 9xxxx-xxxx)
      host       IPv4 (not 127.x / 0.0.0.0), `ssh <host>`
      name       from --names (one per line, # comments), case-insensitive, Latin/Cyrillic look-alikes folded
                 (OCR mixes С/C, о/o ...), Cyrillic names of 4+ letters match their inflections by stem:
                 «Петров» catches «Петрова», «Анна» catches «Анны»
  --ignore REGEX drops OCR items whose text matches (case-insensitive), e.g. a tool description.

burn
  hits.jsonl from scan (window [t - hold, t + hold]) or boxes.json with explicit windows:
      [{"t0": 1.0, "t1": 3.5, "box": [x1, y1, x2, y2]}, ...] | [[t0, t1, x1, y1, x2, y2], ...] | {"t": .., "box": ..}
  Explicit t0/t1 windows are taken as given (not clamped); windows around a sample t are clamped to its piece.
  --pieces: the template's media.json (pieces[].story_in/story_out; --part picks process -> screen.mp4 or
  result -> result.mp4, whose clock starts at 0) or a JSON list [[start, end], ...] on the output clock.
  Boxes are padded (--pad px on every side, or l,t,r,b), near-identical boxes with touching windows in the same
  piece are merged, then every frame is decoded by ffmpeg (bgr24, the source's own YCbCr matrix both ways, so
  the untouched pixels do not shift colour), blurred in OpenCV and encoded libx264 crf 16 yuv420p +faststart
  with the source colour tags; audio stream copied if present. --dry-run prints every box window before/after
  clamping and exits. Target: 100-300 boxes on a 60 s 2160x1262 clip in a couple of minutes.
  Look at 2-3 frames of the result (one right at a piece edge) - a green run is not a check.
"""
import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

sys.stdout.reconfigure(encoding='utf-8')
LOW = getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0)
# yuv -> bgr -> yuv with default swscale rounding darkens every pixel by ~1.2 luma levels (measured on z5 screen.mp4);
# these flags bring the round trip to -0.1
SWS = 'accurate_rnd+full_chroma_int'

# ---------------------------------------------------------------- categories (narrow on purpose)
EMAIL = re.compile(r'[\w.+-]{2,}\s?@\s?[\w-]+(?:\.[\w-]+)*\.(?!(?:md|py|ts|tsx|js|jsx|json|txt|ya?ml|toml|sh|ps1|html?|css|png|'
                   r'jpe?g|mp4|log|lock)\b)[a-z]{2,}', re.I)     # "@README.md" is a file mention, not an address
AT_HANDLE = re.compile(r'(?<![\w.@])@([A-Za-z_]\w{3,})(?![\w/-]|\.\w)')
AT_CODE = {'property', 'media', 'import', 'keyframes', 'param', 'return', 'returns', 'type', 'override', 'staticmethod',
           'classmethod', 'dataclass', 'abstractmethod', 'cached_property', 'wraps', 'supports', 'layer', 'apply',
           'tailwind', 'theme', 'font', 'charset', 'container', 'pytest', 'fixture', 'click', 'app', 'router', 'mcp',
           'tool', 'types', 'latest', 'next', 'beta', 'canary', 'example', 'here', 'mention', 'everyone', 'channel'}
SEP = r'\s*[\\/|\[\]]\s*'                                   # OCR reads "\" as | [ ] or a space-padded slash
# "Users" needs a drive (C:), a slash before it, or - at the start of an OCR item - a path segment after the name:
# a UI tab strip "Users | Roles" must not teach the scanner a user called "Roles"
USERPATH = re.compile(r'(?:[A-Za-zА-Яа-я]\s*:\s*[\\/|\[\]]*\s*|[\\/]\s*)Users' + SEP + r'([^\W\d_][\w-]{1,})'
                      r'|^\W{0,3}Users' + SEP + r'([^\W\d_][\w-]{1,})(?=' + SEP + r'\w|\s+AppData)'
                      r'|[\\/]home[\\/]([^\W\d_][\w-]{1,})'
                      r'|\b[A-Za-z]--Users-([^\W\d_][\w]{1,})')
NOT_A_USER = {'public', 'default', 'all', 'shared', 'appdata', 'desktop', 'documents', 'downloads', 'library'}
SECRET = re.compile(r'sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|xox[abposr]-[A-Za-z0-9-]{10,}'
                    r'|AIza[\w-]{30,}|Bearer\s+[\w.~+/=-]{16,}|(?<!\d)\d{8,10}:[\w-]{30,}')
LONG_TOKEN = re.compile(r'[A-Za-z0-9+_=-]{32,}')
PHONE = re.compile(r'(?<![\d+])(?:\+7|8)[\s(-]*\d{3}[\s)-]*\d{3}[\s-]*\d{2}[\s-]*\d{2}(?!\d)'   # RU
                   r'|(?<![\d+])\+55[\s(-]*\d{2}[\s)-]*9?\d{4}[\s-]*\d{4}(?!\d)'               # BR international
                   r'|(?<!\d)\(\d{2}\)\s*9\d{4}-?\d{4}(?!\d)')                                  # BR local (81) 9xxxx-xxxx
IPV4 = re.compile(r'(?<![\d.])(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?![\d.])')
SSH = re.compile(r'(?<![\w-])ssh\s+(?:-[A-Za-z]+\s+(?:\S+\s+)?)*[A-Za-z0-9_.-]+(?:@[A-Za-z0-9_.-]+)?')
LOOK = {'а': 'a', 'в': 'b', 'е': 'e', 'к': 'k', 'м': 'm', 'н': 'h', 'о': 'o', 'р': 'p', 'с': 'c', 'т': 't', 'у': 'y',
        'х': 'x'}
LOOK.update({v: k for k, v in LOOK.items()})
CYR_END = 'аяоеёиыуюйь'


def fold_class(ch):
    """one name character -> a regex class that also accepts its Latin/Cyrillic look-alike"""
    lo = ch.lower()
    alt = LOOK.get(lo)
    return f'[{re.escape(lo)}{re.escape(alt)}]' if alt else re.escape(ch)


def name_regex(name):
    name = name.strip()
    stem, tail = name, ''
    if re.search(r'[А-Яа-яЁё]', name) and len(name) >= 4:
        stem = name[:-1] if name[-1].lower() in CYR_END else name
        tail = r'\w{0,3}'                                  # Петров -> Петрова/Петрову/Петровым, Анна -> Анны/Анной
    return r'(?<!\w)' + ''.join(fold_class(c) for c in stem) + tail + r'(?!\w)'


def load_names(path):
    if not path:
        return []
    out = []
    for line in Path(path).read_text(encoding='utf-8').splitlines():
        line = line.split('#', 1)[0].strip()
        if len(line) >= 2:
            out.append(line)
    return out


def secret_match(text):
    m = SECRET.search(text)
    if m:
        return m.group(0)
    for m in LONG_TOKEN.finditer(text):
        tok = m.group(0).strip('=-_')
        if len(tok) < 32:
            continue
        if re.fullmatch(r'[0-9a-fA-F]+', tok):
            return tok                                     # long hex: key, hash, token
        if (sum(c.isdigit() for c in tok) >= 3 and re.search(r'[a-z]', tok) and re.search(r'[A-Z]', tok)):
            return tok                                     # mixed base64-ish run (words and paths never have 3 digits + both cases)
    return None


def host_match(text):
    for m in IPV4.finditer(text):
        ip = m.group(0)
        if not (ip.startswith('127.') or ip == '0.0.0.0' or ip.startswith('255.')):
            return ip
    m = SSH.search(text)
    return m.group(0) if m else None


def at_match(text):
    for m in AT_HANDLE.finditer(text):
        if m.group(1).lower() not in AT_CODE:
            return m.group(0)
    return None


def learn_users(texts):
    users = set()
    for t in texts:
        for m in USERPATH.finditer(t):
            u = next(g for g in m.groups() if g)
            if len(u) >= 3 and u.lower() not in NOT_A_USER:
                users.add(u)
    return sorted(users)


def classifier(names, users):
    name_rx = [(n, re.compile(name_regex(n), re.I)) for n in names]
    user_rx = [re.compile(r'(?<!\w)' + ''.join(fold_class(c) for c in u) + r'\w{0,2}(?!\w)', re.I) for u in users]

    def userpath(t):
        m = USERPATH.search(t)
        if m:
            return m.group(0)
        for rx in user_rx:
            m = rx.search(t)
            if m:
                return m.group(0)
        return None

    def name(t):
        for n, rx in name_rx:
            m = rx.search(t)
            if m:
                return m.group(0)
        return None

    tests = [('secret', secret_match), ('email', lambda t: (EMAIL.search(t) or [None])[0]), ('userpath', userpath),
             ('phone', lambda t: (PHONE.search(t) or [None])[0]), ('host', host_match), ('at-handle', at_match),
             ('name', name)]

    def classify(text):
        found = [(c, m) for c, f in tests for m in [f(text)] if m]
        return found
    return classify


# ---------------------------------------------------------------- video helpers
def probe(video):
    r = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries',
                        'stream=width,height,r_frame_rate,nb_frames,color_space,color_primaries,color_transfer,color_range',
                        '-of', 'json', video], capture_output=True, text=True, check=True)
    s = json.loads(r.stdout)['streams'][0]
    num, den = (int(v) for v in s['r_frame_rate'].split('/'))
    a = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'a', '-show_entries', 'stream=index', '-of', 'csv=p=0',
                        video], capture_output=True, text=True).stdout.strip()
    return dict(w=int(s['width']), h=int(s['height']), rate=s['r_frame_rate'], fps=num / den,
                frames=int(s.get('nb_frames') or 0), space=s.get('color_space'), prim=s.get('color_primaries'),
                trc=s.get('color_transfer'), range=s.get('color_range') or 'tv', audio=bool(a))


def matrix_of(space):
    return {'bt709': 'bt709', 'bt2020nc': 'bt2020', 'bt2020c': 'bt2020', 'smpte240m': 'smpte240m',
            'fcc': 'fcc'}.get(space or '', 'bt601')           # bt470bg / smpte170m / untagged -> bt601


def decoder(video, info, first=0, step=1):
    """raw bgr24 frames first, first+step, ... by decode index n (select on n is exact; t = n / fps)"""
    rng = 'pc' if info['range'] in ('pc', 'jpeg') else 'tv'
    sel = f"select='gte(n\\,{first})*not(mod(n-{first}\\,{step}))'," if (first or step > 1) else ''
    vf = f"{sel}scale=in_color_matrix={matrix_of(info['space'])}:in_range={rng}:flags={SWS},format=bgr24"
    return subprocess.Popen(['ffmpeg', '-v', 'error', '-i', video, '-map', '0:v:0', '-an', '-vf', vf, '-fps_mode', 'passthrough',
                             '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-'], stdout=subprocess.PIPE, creationflags=LOW)


# ---------------------------------------------------------------- scan
def ocr_frames(video, every, offset, until, crop):
    import easyocr
    import torch
    info = probe(video)
    fps, W, H = info['fps'], info['w'], info['h']
    step = max(1, round(every * fps))
    first = round(offset * fps)
    last = round(until * fps) if until else 10 ** 9
    ox, oy, cw, ch = crop if crop else (0, 0, W, H)
    gpu = torch.cuda.is_available()
    reader = easyocr.Reader(['ru', 'en'], gpu=gpu, verbose=False)
    print(f'scan {video}: {W}x{H} @ {info["rate"]}, sample every {step} frames from frame {first}, easyocr gpu={gpu}', flush=True)
    dec = decoder(video, info, first, step)
    size = W * H * 3
    n, out = first, []
    try:
        while n <= last:
            buf = dec.stdout.read(size)
            if len(buf) < size:
                break
            fr = np.frombuffer(buf, np.uint8).reshape(H, W, 3)[oy:oy + ch, ox:ox + cw]
            # batch_size 32: 2.2x faster than 1 on a 2160x1262 chat frame (120 items: 1.5 s vs 3.2 s), 112/120 items
            # identical, the rest differ by one OCR character
            res = reader.readtext(np.ascontiguousarray(fr), paragraph=False, batch_size=32)
            items = []
            for poly, text, conf in res:
                xs, ys = [p[0] for p in poly], [p[1] for p in poly]
                items.append(dict(text=text, box=[int(min(xs)) + ox, int(min(ys)) + oy, int(max(xs) + .999) + ox,
                                                  int(max(ys) + .999) + oy], conf=round(float(conf), 2)))
            out.append(dict(t=round(n / fps, 4), frame=n, items=items))
            print(f'  frame {n:5d} t={n / fps:7.3f} items={len(items)}', flush=True)
            n += step
    finally:
        dec.stdout.close()
        dec.kill()
    return out


def extend_path(hit, items):
    """a path goes on to the right in OCR items of its own ("Local | Temp | claude", "claude C-", "Users"): the
    Claude Code project slug C--Users-<name>-... sits there and is cut by the screen edge mid-name, so OCR never
    reads the name. Chain same-line items to the right while the gap is under ~2 line heights."""
    x1, y1, x2, y2 = hit['box']
    h = max(8, y2 - y1)
    line = sorted((it for it in items if it is not hit and abs((it['box'][1] + it['box'][3]) - (y1 + y2)) / 2 < h * .6
                   and it['box'][0] >= x2 - h), key=lambda it: it['box'][0])
    n = 0
    for it in line:
        if it['box'][0] - x2 > 2 * h:
            break
        x2, y1, y2 = max(x2, it['box'][2]), min(y1, it['box'][1]), max(y2, it['box'][3])
        n += 1
    return [x1, y1, x2, y2], n


def cmd_scan(a):
    out = Path(a.out)
    raw = out.with_suffix('.ocr.jsonl')
    crop = [int(v) for v in a.crop.split(',')] if a.crop else None
    t0 = time.time()
    if a.reuse_ocr and raw.exists():
        frames = [json.loads(line) for line in raw.read_text(encoding='utf-8').splitlines() if line.strip()]
        print(f'reusing OCR from {raw} ({len(frames)} frames)')
    else:
        frames = ocr_frames(a.video, a.every, a.offset, a.until, crop)
        raw.write_text(''.join(json.dumps(f, ensure_ascii=False) + '\n' for f in frames), encoding='utf-8')
    ignore = re.compile(a.ignore, re.I) if a.ignore else None
    texts = [it['text'] for f in frames for it in f['items']]
    users = learn_users(texts)
    names = load_names(a.names)
    classify = classifier(names, users)
    hits = []
    for f in frames:
        for it in f['items']:
            if ignore and ignore.search(it['text']):
                continue
            found = classify(it['text'])
            if found:
                cats = [c for c, _ in found]
                box, ext = extend_path(it, f['items']) if 'userpath' in cats else (it['box'], 0)
                hits.append(dict(t=f['t'], frame=f['frame'], cat=found[0][0], cats=cats, match=found[0][1],
                                 text=it['text'], box=box, conf=it['conf'], **({'ext': ext} if ext else {})))
    out.write_text(''.join(json.dumps(h, ensure_ascii=False) + '\n' for h in hits), encoding='utf-8')
    counts = {}
    for h in hits:
        counts[h['cat']] = counts.get(h['cat'], 0) + 1
    for h in hits:
        print(f"{h['t']:8.3f}s f{h['frame']:<5d} [{','.join(h['cats'])}] «{h['text']}» box={h['box']} conf={h['conf']}")
    print(json.dumps(dict(out=str(out), frames=len(frames), items=len(texts), hits=len(hits), by_cat=counts,
                          learned_users=users, names=len(names), sec=round(time.time() - t0, 1)), ensure_ascii=False))


# ---------------------------------------------------------------- burn
def load_pieces(path, part, fps):
    """piece spans as frame ranges [fa, fb) on the output clock"""
    if not path:
        return []
    d = json.loads(Path(path).read_text(encoding='utf-8'))
    if isinstance(d, dict):
        ps = d.get('pieces', [])
        if any('part' in p for p in ps):
            ps = [p for p in ps if p.get('part', 'process') == part]
        spans = [(float(p['story_in']), float(p['story_out'])) for p in ps]
        if part == 'result' and spans:
            off = spans[0][0]
            spans = [(x - off, y - off) for x, y in spans]
    else:
        spans = []
        for p in d:
            if isinstance(p, dict):
                spans.append((float(p.get('start', p.get('story_in'))), float(p.get('end', p.get('story_out')))))
            else:
                spans.append((float(p[0]), float(p[1])))
    return sorted((round(x * fps), round(y * fps)) for x, y in spans)   # pieces are whole frames: rounding is exact


def load_boxes(path, cats):
    txt = Path(path).read_text(encoding='utf-8')
    try:
        data = json.loads(txt)
        data = data if isinstance(data, list) else [data]
    except json.JSONDecodeError:
        data = [json.loads(line) for line in txt.splitlines() if line.strip()]
    out = []
    for d in data:
        if isinstance(d, list):
            d = dict(t0=d[0], t1=d[1], box=d[2:6])
        if cats and not (set(d.get('cats') or [d.get('cat')]) & cats):
            continue
        out.append(d)
    return out


def iou(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua > 0 else 0


def plan_windows(boxes, pieces, fps, hold, pad, W, H, total):
    """-> list of dict(f0, f1, box, piece, src) with f1 exclusive; plus a per-box log for --dry-run"""
    hf = round(hold * fps)
    log, wins = [], []
    for i, d in enumerate(boxes):
        l, t, r, b = pad
        x1, y1, x2, y2 = d['box']
        box = [max(0, int(x1) - l), max(0, int(y1) - t), min(W, int(x2) + r), min(H, int(y2) + b)]
        if 't' in d and 't0' not in d:
            h = round(float(d['t']) * fps)
            f0, f1 = h - hf, h + hf + 1
            k = next((j for j, (pa, pb) in enumerate(pieces) if pa <= h < pb), None)
            c0, c1 = (max(f0, pieces[k][0]), min(f1, pieces[k][1])) if k is not None else (f0, f1)
        else:
            f0, f1 = round(float(d['t0']) * fps), max(round(float(d['t0']) * fps) + 1, round(float(d['t1']) * fps))
            k, c0, c1 = None, f0, f1
        c0, c1 = max(0, c0), min(total or c1, c1)
        log.append(dict(i=i, cat=d.get('cat', 'box'), text=d.get('text', ''), t=d.get('t'), win=(f0, f1), clamped=(c0, c1),
                        piece=k, box=box))
        if c1 > c0 and box[2] - box[0] > 4 and box[3] - box[1] > 4:
            wins.append(dict(f0=c0, f1=c1, box=box, piece=k))
    # merge near-identical boxes whose windows touch, never across pieces
    wins.sort(key=lambda w: (w['piece'] is None, w['piece'] or 0, w['f0']))
    merged = []
    for w in wins:
        for m in reversed(merged[-40:]):
            if m['piece'] == w['piece'] and w['f0'] <= m['f1'] and iou(m['box'], w['box']) >= .6:
                m['f1'] = max(m['f1'], w['f1'])
                m['box'] = [min(m['box'][0], w['box'][0]), min(m['box'][1], w['box'][1]),
                            max(m['box'][2], w['box'][2]), max(m['box'][3], w['box'][3])]
                break
        else:
            merged.append(dict(w))
    return merged, log


def blur_roi(fr, box):
    import cv2
    x1, y1, x2, y2 = box
    roi = fr[y1:y2, x1:x2]
    w, h = x2 - x1, y2 - y1
    k = max(15, (min(w, h) // 2) | 1)
    small = cv2.resize(roi, (max(1, w // 8), max(1, h // 8)), interpolation=cv2.INTER_AREA)   # pixelate hard, then soften:
    roi = cv2.resize(small, (w, h), interpolation=cv2.INTER_LINEAR)                           # unreadable at any box size
    fr[y1:y2, x1:x2] = cv2.GaussianBlur(roi, (k, k), 0)


def cmd_burn(a):
    info = probe(a.video)
    fps, W, H = info['fps'], info['w'], info['h']
    pad = [int(v) for v in str(a.pad).split(',')]
    pad = pad * 4 if len(pad) == 1 else pad
    if len(pad) != 4:
        raise SystemExit('--pad takes one value or l,t,r,b')
    cats = set(a.cats.split(',')) if a.cats else None
    boxes = load_boxes(a.boxes, cats)
    pieces = load_pieces(a.pieces, a.part, fps)
    wins, log = plan_windows(boxes, pieces, fps, a.hold, pad, W, H, info['frames'])
    clamped = sum(1 for e in log if e['win'] != e['clamped'])
    if a.dry_run:
        print(f'pieces (frames): {pieces}')
        for e in log:
            f = lambda fr: f'{fr[0] / fps:7.3f}-{fr[1] / fps:7.3f}'
            mark = '  CLAMPED' if e['win'] != e['clamped'] else ''
            t = f"{e['t']:7.3f}" if e['t'] is not None else '   box '
            print(f"#{e['i']:<4d} {e['cat']:<9s} t={t} piece={e['piece']} win {f(e['win'])} -> {f(e['clamped'])}{mark}  "
                  f"box={e['box']} «{e['text'][:50]}»")
        print(json.dumps(dict(boxes=len(boxes), clamped=clamped, windows_after_merge=len(wins)), ensure_ascii=False))
        return
    active = {}
    for j, w in enumerate(wins):
        for n in range(w['f0'], w['f1']):
            active.setdefault(n, []).append(j)
    rng = 'pc' if info['range'] in ('pc', 'jpeg') else 'tv'
    mat = matrix_of(info['space'])
    # ffmpeg 8 takes colour tags from the frames, not from -color_* options (those came out "unknown"): setparams
    tags = [f'{k}={info[v]}' for k, v in (('colorspace', 'space'), ('color_primaries', 'prim'), ('color_trc', 'trc'))
            if info[v] and info[v] != 'unknown']
    tags = ',setparams=' + ':'.join(tags + [f"range={'pc' if rng == 'pc' else 'tv'}"])
    t0 = time.time()
    dec = decoder(a.video, info)
    enc = subprocess.Popen(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-s', f'{W}x{H}', '-r', info['rate'],
                            '-i', '-', '-i', a.video, '-map', '0:v:0', '-map', '1:a?', '-vf',
                            f'scale=out_color_matrix={mat}:out_range={rng}:flags={SWS},format=yuv420p{tags}', '-c:v', 'libx264', '-crf', '16',
                            '-preset', 'medium', '-pix_fmt', 'yuv420p', '-c:a', 'copy', '-movflags', '+faststart', a.out],
                           stdin=subprocess.PIPE, creationflags=LOW)
    size, n, touched = W * H * 3, 0, 0
    try:
        while True:
            buf = dec.stdout.read(size)
            if len(buf) < size:
                break
            js = active.get(n)
            if js:
                fr = np.frombuffer(buf, np.uint8).reshape(H, W, 3).copy()
                for j in js:
                    blur_roi(fr, wins[j]['box'])
                buf = fr.tobytes()
                touched += 1
            enc.stdin.write(buf)
            n += 1
    finally:
        dec.stdout.close()
        dec.wait()
        enc.stdin.close()
        enc.wait()
    if enc.returncode or dec.returncode:
        raise SystemExit(f'ffmpeg failed: decoder {dec.returncode}, encoder {enc.returncode}')
    print(json.dumps(dict(out=a.out, frames=n, frames_blurred=touched, boxes=len(boxes), clamped=clamped,
                          windows_after_merge=len(wins), audio_copied=info['audio'], sec=round(time.time() - t0, 1)),
                     ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    sub = ap.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('scan', help='OCR the video, write privacy hits (jsonl)')
    s.add_argument('video')
    s.add_argument('--out', required=True)
    s.add_argument('--every', type=float, default=0.5, help='seconds between samples (rounded to whole frames)')
    s.add_argument('--offset', type=float, default=0.0, help='first sample time; 0.25 hits the frames between a 0.5 s pass')
    s.add_argument('--until', type=float, default=0.0, help='stop after this time (0 = end)')
    s.add_argument('--crop', help='x,y,w,h in video pixels: OCR only this region')
    s.add_argument('--names', help='file with one private name per line (participants, clients)')
    s.add_argument('--ignore', help='regex: drop OCR items whose text matches')
    s.add_argument('--reuse-ocr', action='store_true', help='re-classify from <out>.ocr.jsonl without running OCR')
    b = sub.add_parser('burn', help='burn pixelate+blur boxes into the video frame by frame')
    b.add_argument('video')
    b.add_argument('boxes', help='hits.jsonl from scan or boxes.json with explicit windows')
    b.add_argument('out')
    b.add_argument('--pad', default='12', help='px on every side, or l,t,r,b')
    b.add_argument('--hold', type=float, default=0.55, help='blur window around a sample: t +- hold (bridges one missed sample)')
    b.add_argument('--pieces', help='media.json (piece map) or [[start, end], ...] on the output clock: windows never cross a piece edge')
    b.add_argument('--part', default='process', choices=['process', 'result'], help='which media.json pieces the video holds')
    b.add_argument('--cats', help='only these categories, e.g. userpath,email,name')
    b.add_argument('--dry-run', action='store_true', help='print every window before/after clamping, burn nothing')
    a = ap.parse_args()
    (cmd_scan if a.cmd == 'scan' else cmd_burn)(a)


if __name__ == '__main__':
    main()
