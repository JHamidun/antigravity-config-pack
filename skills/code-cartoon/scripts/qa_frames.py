"""Frame measurements for code-cartoon QA: stills from render/still.py or JPEG frames kept by render.py --keep.

    python qa_frames.py t 240,241,242,243                        exact times of video frames f/24 for still.py (10 decimals)
    python qa_frames.py cuts <timing.js|timing.json>              frame pairs around every scene cut: last before / first after
    python qa_frames.py mouth <timing.js|timing.json> [--n 4]     moments with the mouth wide open / shut while the voice runs
    python qa_frames.py diff A B [x0,y0,x1,y1] [--thr 30] [--png out.png]   changed pixels between two frames (box optional)
    python qa_frames.py ink A [--thr 40] [--rgb] [--lit N]        share of «ink»: pixels far from the frame's median colour
    python qa_frames.py cap A x0,y0,x1,y1 [--thr 60] [--rgb] [--fill #hex[,#hex] [--tol 40]] [--cc]
                                                                  height of the ink inside a box drawn around ONE capital letter
    python qa_frames.py fsheet out.jpg <cols> <tile_w> <dir.frames> f1,f2,...  contact sheet from kept frames, labels above tiles
    python qa_frames.py guides A out.png [--thr 30] [--rgb] [--min 0.01] [--big 0.9]
                                                                  copy of a frame with the safe lines drawn on it (red = 85 %
                                                                  line, no text below; yellow = 5 % box; cyan = 10 % box) and a
                                                                  REPORT of the elements that cross them (red boxes on the copy)
Boxes are output pixels of the frame: x0,y0 top-left, x1,y1 bottom-right.

ink / cap masks: by default the grey level differs from the median of the frame (box) by more than --thr. --rgb measures the
colour distance instead (a red letter on a teal wall has nearly the same grey: grey cap read 166 px where the letter is 191,
clay test). ink --lit N also prints the share of pixels with luma >= N — the drawing of a dark style (glowing glass, neon
on black) can sit closer than --thr to a dark median.
cap --fill takes only pixels within --tol (RGB distance) of the given face colour(s): the outline, the bevel and the drop
shadow of a cut-out or outlined letter are not the face (anime: 69 px with outline vs 49 px glyph; paper +17 px).
Glowing type: --fill of the core colour (#FFFFFF --tol 60) skips the halo. cap --cc reports the TALLEST CONNECTED element of
the mask instead of the span of all rows: guide lines, a neighbour's edge or a frame line in the box no longer stretch it.
cap prints where the measured ink is (frame rows / columns): check the box if they touch its edge (pitfall No 151).
guides: elements = blobs of local contrast (grey, or --rgb colour, differs from its 41 px neighbourhood mean by > --thr;
merged over 4 px gaps) of at least --min % of the frame; blobs spanning >= --big of the width or height (a horizon, the
floor line) are skipped — and with them anything touching them (a hero standing on the horizon): the copy shows the boxes,
look at it. A heuristic, not a text detector: it lists clouds and crumbs too; the human decides what is text.
"""
import json
import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

FPS = 24


def arg(name, default):
    return float(sys.argv[sys.argv.index(name) + 1]) if name in sys.argv else default


def sarg(name, default=None):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def gray(p, box=None):
    a = np.asarray(Image.open(p).convert('L'), dtype=np.int16)
    if box:
        x0, y0, x1, y1 = box
        a = a[y0:y1, x0:x1]
    return a


def rgb(p, box=None):
    a = np.asarray(Image.open(p).convert('RGB'), dtype=np.float32)
    if box:
        x0, y0, x1, y1 = box
        a = a[y0:y1, x0:x1]
    return a


def ink_mask(p, box=None, thr=None, use_rgb=False):
    """Pixels far from the median of the frame (or box): grey levels (default thr 40) or RGB distance (--rgb)."""
    if use_rgb:
        a = rgb(p, box)
        return np.linalg.norm(a - np.median(a.reshape(-1, 3), axis=0), axis=2) > thr
    a = gray(p, box)
    return np.abs(a - np.median(a)) > thr


def hexrgb(h):
    h = h.strip().lstrip('#')
    return np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)], dtype=np.float32)


def parse_box(s):
    return [int(v) for v in s.split(',')] if s and ',' in s and not s.startswith('-') else None


def timing(path):
    src = Path(path).read_text(encoding='utf-8')
    return json.loads(src.split('=', 1)[1].rstrip().rstrip(';') if src.lstrip().startswith('window') else src)


cmd = sys.argv[1] if len(sys.argv) > 1 else ''
if cmd == 't':
    print(','.join(f'{int(f) / FPS:.10f}' for f in sys.argv[2].split(',')))
elif cmd == 'cuts':
    tm = timing(sys.argv[2])
    fps = tm.get('fps', FPS)
    for prev, sc in zip(tm['scenes'], tm['scenes'][1:]):
        f = math.ceil(sc['start'] * fps - 1e-9)              # first frame of the new scene
        print(f"{prev['name']} -> {sc['name']}: frames {f - 1}/{f}  t={(f - 1) / fps:.10f},{f / fps:.10f}")
elif cmd == 'mouth':
    tm = timing(sys.argv[2])
    m, fps, n = tm['mouth'], tm.get('fps', FPS), int(arg('--n', 4))
    speech = [(w['s'], w['e']) for w in tm['words']]
    inside = [f for f in range(len(m)) if any(s <= f / fps <= e for s, e in speech)]
    top = sorted(inside, key=lambda f: -m[f])
    picked = []
    for f in top:                                             # spread the picks at least 2 s apart
        if all(abs(f - g) > 2 * fps for g in picked):
            picked.append(f)
        if len(picked) == n:
            break
    shut = [f for f in inside if m[f] < 0.05][::max(1, len([f for f in inside if m[f] < 0.05]) // n)][:n]
    print('open :', ','.join(f'{f / fps:.10f}' for f in sorted(picked)), '| mouth', [round(m[f], 2) for f in sorted(picked)])
    print('shut :', ','.join(f'{f / fps:.10f}' for f in shut), '| mouth', [round(m[f], 2) for f in shut])
    print(f'mouth frames {len(m)}, expected ceil(duration*fps) = {math.ceil(tm["duration"] * fps)}')
elif cmd == 'diff':
    box = parse_box(sys.argv[4]) if len(sys.argv) > 4 else None
    a, b = gray(sys.argv[2], box), gray(sys.argv[3], box)
    d = np.abs(a - b) > arg('--thr', 30)
    ys, xs = np.nonzero(d)
    bb = (int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())) if len(xs) else None
    print(f'changed px {int(d.sum())} of {d.size} ({d.mean() * 100:.3f} %), bbox {bb}')
    if '--png' in sys.argv:                                   # what changed: frame B dimmed, changed pixels red
        vis = np.stack([b // 3] * 3, -1).astype(np.uint8)
        vis[d] = (255, 40, 40)
        Image.fromarray(vis).save(sys.argv[sys.argv.index('--png') + 1])
elif cmd == 'ink':
    use_rgb = '--rgb' in sys.argv
    m = ink_mask(sys.argv[2], thr=arg('--thr', 70 if use_rgb else 40), use_rgb=use_rgb)
    print(f'ink share {m.mean() * 100:.2f} %' + (' (RGB distance)' if use_rgb else ''))
    if '--lit' in sys.argv:                                   # dark styles: the drawing glows above a dark median
        lit = arg('--lit', 128)
        print(f'lit share {(gray(sys.argv[2]) >= lit).mean() * 100:.2f} % (luma >= {lit:g})')
elif cmd == 'cap':
    box = parse_box(sys.argv[3])
    if not box:
        raise SystemExit('cap needs a box x0,y0,x1,y1 around ONE capital letter\n' + __doc__)
    use_rgb, fill = '--rgb' in sys.argv, sarg('--fill')
    if fill:                                                  # the face colour(s) only: outline, bevel, shadow are other colours
        a = rgb(sys.argv[2], box)
        m = np.zeros(a.shape[:2], bool)
        for h in fill.split(','):
            m |= np.linalg.norm(a - hexrgb(h), axis=2) <= arg('--tol', 40)
        how = f'fill {fill} ±{arg("--tol", 40):g}'
    else:
        thr = arg('--thr', 70 if use_rgb else 60)
        m = ink_mask(sys.argv[2], box, thr, use_rgb)
        how = f'{"RGB distance" if use_rgb else "grey"} > {thr:g} from the box median'
    if '--cc' in sys.argv:                                    # the tallest 8-connected element of the mask
        from scipy import ndimage
        lab, n = ndimage.label(m, structure=np.ones((3, 3), bool))
        best = None
        for k, sl in enumerate(ndimage.find_objects(lab), 1):
            if sl is None or (lab[sl] == k).sum() < 2:
                continue
            h = sl[0].stop - sl[0].start
            if best is None or h > best[0]:
                best = (h, sl)
        if best is None:
            print(f'ink height 0 px ({how}; no element)')
        else:
            h, (sy, sx) = best
            print(f'ink height {h} px — tallest connected element of {n} (rows {box[1] + sy.start}..{box[1] + sy.stop - 1}, '
                  f'cols {box[0] + sx.start}..{box[0] + sx.stop - 1}; {how})')
    else:
        rows = np.nonzero(m.sum(1) >= 2)[0]                   # rows with 2+ ink pixels: single specks ignored
        cols = np.nonzero(m.sum(0) >= 1)[0]
        if not len(rows):
            print(f'ink height 0 px ({how})')
        else:
            edge = rows.min() == 0 or rows.max() == m.shape[0] - 1
            print(f'ink height {int(rows.max() - rows.min() + 1)} px (rows {box[1] + rows.min()}..{box[1] + rows.max()}, cols '
                  f'{box[0] + cols.min()}..{box[0] + cols.max()}; {how})' + ('  WARNING: ink touches the top/bottom of the box' if edge else ''))
elif cmd == 'fsheet':
    out, cols, tw, d = sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), Path(sys.argv[5])
    fr = [int(f) for f in sys.argv[6].split(',')]
    ims = [Image.open(d / f'f{f:05d}.jpg').convert('RGB') for f in fr]
    th = round(tw * ims[0].height / ims[0].width)
    rows = (len(ims) + cols - 1) // cols
    sh = Image.new('RGB', (cols * tw + (cols + 1) * 8, rows * (th + 26) + 8), '#444')
    dr = ImageDraw.Draw(sh)
    for i, (f, im) in enumerate(zip(fr, ims)):
        x, y = 8 + (i % cols) * (tw + 8), 8 + (i // cols) * (th + 26)
        sh.paste(im.resize((tw, th)), (x, y + 18))
        dr.text((x, y + 2), f'f{f}  {f / FPS:.3f} s', fill='#fff')   # label in the strip ABOVE the tile, never on the frame
    sh.save(out, quality=88)
    print(out, sh.size)
elif cmd == 'guides':
    im = Image.open(sys.argv[2]).convert('RGB')
    w, h = im.size
    # elements: blobs of LOCAL contrast (difference from a 41 px box mean: strokes, edges and small shapes stand out,
    # gradients, vignettes and paper tone do not), merged over small gaps (letters -> words); frame-spanning blobs skipped
    from scipy import ndimage
    use_rgb = '--rgb' in sys.argv
    if use_rgb:
        a = rgb(sys.argv[2])
        m = np.linalg.norm(a - np.stack([ndimage.uniform_filter(a[..., c], 41) for c in range(3)], -1), axis=2) > arg('--thr', 40)
    else:
        a = gray(sys.argv[2]).astype(np.float32)
        m = np.abs(a - ndimage.uniform_filter(a, 41)) > arg('--thr', 30)
    lab, _ = ndimage.label(ndimage.binary_dilation(m, iterations=2), structure=np.ones((3, 3), bool))
    min_px, big = arg('--min', 0.01) / 100 * w * h, arg('--big', 0.9)
    boxes = {k: (int(w * k), int(h * k), int(w * (1 - k)), int(h * (1 - k))) for k in (0.05, 0.10)}
    line85 = int(h * 0.85)
    found, skipped = [], 0
    for k, sl in enumerate(ndimage.find_objects(lab), 1):
        if sl is None:
            continue
        own = m[sl] & (lab[sl] == k)                          # the element's own ink (not the dilation)
        area = int(own.sum())
        if area < min_px:
            continue
        ys, xs = np.nonzero(own)
        x0, x1, y0, y1 = sl[1].start + xs.min(), sl[1].start + xs.max(), sl[0].start + ys.min(), sl[0].start + ys.max()
        if (x1 - x0 + 1) >= big * w or (y1 - y0 + 1) >= big * h:
            skipped += 1
            continue
        out = {}
        for kk, (bx0, by0, bx1, by1) in boxes.items():
            over = {s: v for s, v in (('left', bx0 - x0), ('top', by0 - y0), ('right', x1 - bx1), ('bottom', y1 - by1)) if v > 0}
            if over:
                out[kk] = over
        found.append(((int(x0), int(y0), int(x1), int(y1)), area, out, y1 > line85))
    dr = ImageDraw.Draw(im)
    for k, col in ((0.05, (255, 210, 0)), (0.10, (0, 200, 255))):
        dr.rectangle(list(boxes[k]), outline=col, width=3)
    dr.line([(0, line85), (w, line85)], fill=(255, 40, 40), width=4)
    bad10 = [f for f in found if 0.10 in f[2]]
    for (x0, y0, x1, y1), _, _, _ in bad10:
        dr.rectangle([x0 - 3, y0 - 3, x1 + 3, y1 + 3], outline=(255, 0, 80), width=2)
    im.save(sys.argv[3])
    print(sys.argv[3], f'85 % line at y = {line85} px')
    print(f'{len(found)} element(s) of >= {min_px:.0f} px ({skipped} spanning >= {big:.0%} of the frame skipped); '
          f'outside the 10 % box: {len(bad10)}, outside the 5 % box: {sum(1 for f in found if 0.05 in f[2])}, '
          f'reaching below the 85 % line: {sum(1 for f in found if f[3])}')
    for (x0, y0, x1, y1), area, out, low in sorted(found, key=lambda f: (0.05 not in f[2], 0.10 not in f[2], f[0][1])):
        if not out and not low:
            continue
        sides = '; '.join(f'{int(k * 100)} % box: ' + ', '.join(f'{s} {v} px' for s, v in o.items()) for k, o in sorted(out.items()))
        print(f'  x {x0}-{x1}, y {y0}-{y1} ({area} px): ' + (sides or 'inside the boxes') + ('; below the 85 % line' if low else ''))
else:
    raise SystemExit(__doc__)
