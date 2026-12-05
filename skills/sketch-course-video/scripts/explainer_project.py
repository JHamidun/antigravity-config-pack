"""Explainer from a topic: storyboard of beats + timed narration + icon boxes -> project.json and a silent-paper base video.

No network and no model calls here. The inputs are made by the steps in references/explainer-from-prompt.md
(script written and approved, sheet art generated, voice synthesized and aligned, icon boxes detected).
This file only turns them into the executable contract that pipeline.py already understands: one full-bleed
panel per scene, one art per beat drawn inside that beat's spoken window, one caption per beat.

    python -B explainer_project.py plan  storyboard.json                 # timeline and warnings, writes nothing
    python -B explainer_project.py build storyboard.json --job <dir>     # project.json + input/base.mp4 in an empty job

storyboard.json (paths are relative to the storyboard file or absolute; times are seconds inside the scene's audio):
{"schema_version": 1, "id": "Rag60", "video": {"width": 1920, "height": 1080, "fps": 30},
 "fonts": {"heading": "fonts/heading.ttf", "hand": "fonts/hand.ttf"},
 "lead_seconds": 0.5, "gap_seconds": 0.0, "hold_seconds": 0.8, "tail_seconds": 1.2, "label_size": 36,
 "scenes": [{"id": "Scene01", "title": "Что такое RAG", "subtitle": "", "image": "art/s1.png", "theme": "paper",
   "accent": "yellow", "audio": "voice/s1.wav", "audio_seconds": 12.84,
   "beats": [{"label": "ВОПРОС", "narration": "Вопрос приходит в систему.", "start": 0.0, "end": 3.1,
              "box": [ymin, xmin, ymax, xmax], "pen": false}]}]}
`box` is [ymin, xmin, ymax, xmax] on a 0..1000 scale of the sheet; a beat with box null only speaks (no drawing).
"""
import argparse
import math
import re
import shutil
import sys
from pathlib import Path
from common import SKILL, read_json, write_json, writable, probe, run, encoder, frame_args

ID = re.compile(r'[A-Za-z][A-Za-z0-9-]*')
PAPER = '0xF8F3EC'
PAD = 0.015            # crop padding as a share of the sheet side, so a stroke is never clipped by a tight box
DRAW_SHARE = 0.85      # an art finishes drawing before its sentence ends; the rest is a hold
MIN_DRAW = 0.8
LABEL_GAP = 30         # px between an icon's box and its caption


def require(test, message):
    if not test:
        raise ValueError(message)


def words(text):
    return re.findall(r'[\w]+', text.lower().replace('ё', 'е'))


def label_spoken(label, narration):
    """Every word of the visible caption must be said by the narrator (prefix match, so declension passes)."""
    said = words(narration)
    for w in words(label):
        k = min(len(w), 5)
        if not any(s[:k] == w[:k] for s in said):
            return False
    return True


def crop_of(box, size, pad=PAD):
    """[ymin, xmin, ymax, xmax] on 0..1000 -> integer [x, y, w, h] in sheet pixels, padded and clamped."""
    ymin, xmin, ymax, xmax = box
    W, H = size
    x1 = max(0, math.floor((xmin / 1000 - pad) * W))
    y1 = max(0, math.floor((ymin / 1000 - pad) * H))
    x2 = min(W, math.ceil((xmax / 1000 + pad) * W))
    y2 = min(H, math.ceil((ymax / 1000 + pad) * H))
    return [x1, y1, x2 - x1, y2 - y1]


def timeline(seconds, fps, lead, gap, hold, tail):
    """Frame spans [start, end) of each scene and the total frame count; every boundary is an integer frame."""
    cursor = round(lead * fps)
    spans = []
    for s in seconds:
        end = cursor + math.ceil((s + hold) * fps)
        spans.append([cursor, end])
        cursor = end + round(gap * fps)
    total = spans[-1][1] + round(tail * fps) if spans else 0
    return spans, total


def check_storyboard(sb):
    require(sb.get('schema_version') == 1, 'Unsupported storyboard schema_version')
    require(ID.fullmatch(sb.get('id', '')), 'Unsafe project id')
    v = sb['video']
    for k in ['width', 'height', 'fps']:
        require(type(v[k]) is int and v[k] > 0, f'video.{k} must be a positive integer')
    require(v['width'] % 2 == 0 and v['height'] % 2 == 0, 'H264 dimensions must be even')
    require(sb.get('scenes'), 'Storyboard has no scenes')
    ids = set()
    for s in sb['scenes']:
        require(ID.fullmatch(s.get('id', '')), f'Unsafe scene id: {s.get("id")}')
        require(s['id'] not in ids, f'Duplicate scene: {s["id"]}')
        ids.add(s['id'])
        require(isinstance(s.get('title'), str) and isinstance(s.get('subtitle', ''), str), f'{s["id"]}: title/subtitle must be strings')
        require(s.get('theme', 'paper') in ['paper', 'dark'], f'{s["id"]}: theme must be paper/dark')
        require(s.get('beats'), f'{s["id"]}: no beats')
        last = 0.0
        for i, b in enumerate(s['beats'], 1):
            where = f'{s["id"]} beat {i}'
            require(isinstance(b.get('narration'), str) and b['narration'].strip(), f'{where}: empty narration')
            require(0 <= b['start'] < b['end'], f'{where}: bad window')
            require(b['start'] >= last - 1e-6, f'{where}: windows must not overlap or go backwards')
            last = b['end']
            box = b.get('box')
            if box is not None:
                require(len(box) == 4 and all(isinstance(n, (int, float)) for n in box), f'{where}: box must be 4 numbers')
                ymin, xmin, ymax, xmax = box
                require(0 <= ymin < ymax <= 1000 and 0 <= xmin < xmax <= 1000, f'{where}: box outside 0..1000')
            if b.get('label'):
                require(box is not None, f'{where}: a caption needs a box to sit under')


def warnings_of(sb):
    out = []
    for s in sb['scenes']:
        for i, b in enumerate(s['beats'], 1):
            if b.get('label') and not label_spoken(b['label'], b['narration']):
                out.append(f'{s["id"]} beat {i}: caption "{b["label"]}" is not spoken in "{b["narration"]}" '
                           '(the viewer must hear the caption words while they appear)')
            if b.get('box') is not None and (b['end'] - b['start']) < MIN_DRAW / DRAW_SHARE:
                out.append(f'{s["id"]} beat {i}: window {b["end"] - b["start"]:.2f}s is short for a drawing (draw time is stretched to {MIN_DRAW}s)')
    return out


def uncovered_ink(path, crops, threshold=120):
    """Share of the sheet's ink that lies outside every crop (it will never be drawn) and its bounding box [x, y, w, h].
    Ink = pixels that differ from the sheet's border colour; arrows and connectors between icons are the usual victims."""
    import numpy as np
    from PIL import Image
    with Image.open(path) as im:
        rgb = np.asarray(im.convert('RGB')).astype(np.int16)
    border = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]])
    ink = np.abs(rgb - np.median(border, axis=0)).sum(axis=2) > threshold
    if not ink.any():
        return 0.0, None
    covered = np.zeros(ink.shape, bool)
    for x, y, w, h in crops:
        covered[y:y + h, x:x + w] = True
    miss = ink & ~covered
    if not miss.any():
        return 0.0, None
    ys, xs = np.nonzero(miss)
    return float(miss.sum() / ink.sum()), [int(xs.min()), int(ys.min()), int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1)]


def coverage_warnings(sb, base_dir, limit=0.015):
    """Warn for each sheet whose ink is not fully inside the beat boxes: that part is silently left undrawn."""
    out = []
    for s in sb['scenes']:
        from PIL import Image
        img = (base_dir / s['image']).resolve()
        with Image.open(img) as im:
            size = im.size
        crops = [crop_of(b['box'], size) for b in s['beats'] if b.get('box') is not None]
        share, box = uncovered_ink(img, crops)
        if share > limit:
            out.append(f'{s["id"]}: {share * 100:.1f}% of the ink lies outside every beat box (bounding box x,y,w,h = {box}); '
                       'connectors, arrows and words there will not be drawn: give them a beat box or widen the box of a neighbouring icon')
    return out


def audio_seconds(scene, base_dir):
    if scene.get('audio_seconds'):
        return float(scene['audio_seconds'])
    path = (base_dir / scene['audio']).resolve()
    require(path.is_file(), f'Missing audio: {path}')
    return float(probe(path)['format']['duration'])


def build_config(sb, base_dir, job):
    """Pure: returns (project.json dict, per-scene plan). Reads image sizes and audio length only."""
    check_storyboard(sb)
    from PIL import Image
    v = sb['video']
    W, H, fps = v['width'], v['height'], v['fps']
    secs = [audio_seconds(s, base_dir) for s in sb['scenes']]
    for s, d in zip(sb['scenes'], secs):
        last = max(b['end'] for b in s['beats'])
        require(last <= d + 0.05, f'{s["id"]}: a beat ends at {last:.2f}s, after the audio ({d:.2f}s)')
    spans, total = timeline(secs, fps, sb.get('lead_seconds', .5), sb.get('gap_seconds', 0.), sb.get('hold_seconds', .8),
                            sb.get('tail_seconds', 1.2))
    size_label = int(sb.get('label_size', 36))
    sources, scenes, plan = {}, [], []
    for s, d, (a, b) in zip(sb['scenes'], secs, spans):
        img = (base_dir / s['image']).resolve()
        require(img.is_file(), f'Missing sheet: {img}')
        with Image.open(img) as im:
            require(im.format == 'PNG', f'{s["id"]}: sheet must be an actual PNG')
            sw, sh = im.size
        require(abs((sw / sh) / (W / H) - 1) < .005, f'{s["id"]}: sheet {sw}x{sh} must have the video aspect {W}x{H}')
        k = W / sw
        sid = s['id']
        sources[sid] = {'path': str(img), 'theme': s.get('theme', 'paper'), 'accent': s.get('accent', 'yellow')}
        scene_len = (b - a) / fps
        arts, labels = [], []
        for i, beat in enumerate(s['beats'], 1):
            if beat.get('box') is None:
                continue
            crop = crop_of(beat['box'], (sw, sh))
            dest = [round(crop[0] * k, 2), round(crop[1] * k, 2), round(crop[2] * k, 2), round(crop[3] * k, 2)]
            start = round(beat['start'], 3)
            dur = max(MIN_DRAW, (beat['end'] - beat['start']) * DRAW_SHARE)
            dur = round(min(dur, scene_len - start - 0.05), 3)
            require(dur > 0.2, f'{sid} beat {i}: no time left to draw')
            arts.append({'name': f'beat{i:02d}', 'source': sid, 'crop': crop, 'dest': dest, 'start': start,
                         'duration': dur, 'pen': bool(beat.get('pen', False)), 'until': None, 'exclude': []})
            if beat.get('label'):
                cx = round(dest[0] + dest[2] / 2, 1)
                y = dest[1] + dest[3] + LABEL_GAP
                if y > H - 24:
                    y = max(24, dest[1] - 22)
                labels.append({'value': beat['label'], 'x': cx, 'y': round(y, 1), 'start': round(min(start + .1, scene_len - .1), 3),
                               'size': size_label, 'accent': False, 'until': None, 'heading': False})
        scene = {'id': sid, 'start': a, 'end': b, 'width': W, 'height': H, 'theme': s.get('theme', 'paper'),
                 'title': s['title'], 'subtitle': s.get('subtitle', ''), 'arts': arts, 'labels': labels,
                 'placements': [{'start': a, 'end': b, 'rect': [0, 0, W, H], 'radius': 0, 'shadow': False}]}
        if s.get('titleLayout'):
            scene['titleLayout'] = s['titleLayout']
        scenes.append(scene)
        plan.append({'scene': sid, 'start_s': round(a / fps, 2), 'end_s': round(b / fps, 2), 'audio_s': round(d, 2),
                     'arts': len(arts), 'labels': len(labels)})
    config = {'schema_version': 1, 'id': sb['id'], 'video': {'width': W, 'height': H, 'fps': fps, 'frames': total},
              'base_video': 'input/base.mp4', 'paths': {'work': 'work', 'output': 'output', 'runtime': sb.get('runtime', 'runtime')},
              'fonts': sb['fonts'], 'encoder': 'libx264', 'branding': {'logos': []}, 'protected_intervals': [],
              'sources': sources, 'scenes': scenes, 'subtitle_file': None}
    return config, plan, spans, secs


def base_command(sb, base_dir, spans, total, out):
    """ffmpeg arguments for the base: paper-coloured BT709-limited video and the scenes' audio at their exact frames."""
    v = sb['video']
    fps = v['fps']
    cmd = ['ffmpeg', '-hide_banner', '-y']
    parts, labels = [], []
    for i, s in enumerate(sb['scenes']):
        cmd += ['-i', str((base_dir / s['audio']).resolve())]
        a, b = spans[i]
        prev = spans[i - 1][1] if i else 0
        lead = (a - prev) / fps                         # silence before this scene
        parts.append(f'[{i}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,'
                     f'adelay={round(lead * 1000)}|{round(lead * 1000)},apad=whole_dur={(b - prev) / fps:.6f}[a{i}]')
        labels.append(f'[a{i}]')
    tail = (total - spans[-1][1]) / fps
    parts.append(''.join(labels) + f'concat=n={len(labels)}:v=0:a=1[ac]')
    parts.append(f'[ac]apad=pad_dur={tail:.6f},atrim=0:{total / fps:.6f}[aout]')
    cmd += ['-f', 'lavfi', '-i', f'color=c={PAPER}:s={v["width"]}x{v["height"]}:r={fps}']
    # the lavfi colour source is RGB: convert once, explicitly, to BT709 limited (the pipeline refuses anything else)
    cmd += ['-filter_complex', ';'.join(parts), '-map', f'{len(sb["scenes"])}:v', '-map', '[aout]',
            '-vf', 'scale=out_color_matrix=bt709:out_range=limited,format=yuv420p',
            '-frames:v', str(total), *encoder('libx264'), *frame_args(), '-c:a', 'aac', '-b:a', '192k', str(out)]
    return cmd


def cmd_plan(a):
    path = Path(a.storyboard).resolve()
    sb = read_json(path)
    config, plan, spans, secs = build_config(sb, path.parent, None)
    for row in plan:
        print(row)
    print({'frames': config['video']['frames'], 'seconds': round(config['video']['frames'] / config['video']['fps'], 2)})
    for w in warnings_of(sb) + coverage_warnings(sb, path.parent):
        print('WARNING:', w)


def cmd_build(a):
    path = Path(a.storyboard).resolve()
    job = writable(a.job)
    require(job.is_dir(), 'Run project.py init on an empty directory first, then pass it as --job')
    sb = read_json(path)
    config, plan, spans, secs = build_config(sb, path.parent, job)
    for k in ['heading', 'hand']:
        f = (path.parent / config['fonts'][k]).resolve()
        require(f.is_file(), f'Missing {k} font: {f}')
        config['fonts'][k] = str(f)
    total = config['video']['frames']
    if not a.no_base:
        require(shutil.which('ffmpeg'), 'ffmpeg is missing')
        (job / 'input').mkdir(exist_ok=True)
        run(base_command(sb, path.parent, spans, total, job / 'input' / 'base.mp4'), job / 'work' / 'base.log', job, timeout=600)
    write_json(job / 'project.json', config)
    for row in plan:
        print(row)
    for w in warnings_of(sb) + coverage_warnings(sb, path.parent):
        print('WARNING:', w)
    print(job / 'project.json')


def main():
    p = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = p.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('plan'); s.add_argument('storyboard')
    s = sub.add_parser('build'); s.add_argument('storyboard'); s.add_argument('--job', required=True)
    s.add_argument('--no-base', action='store_true', help='write project.json only (the base video is made elsewhere)')
    a = p.parse_args()
    {'plan': cmd_plan, 'build': cmd_build}[a.cmd](a)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError) as e:
        print(f'ERROR: {e}', file=sys.stderr)
        sys.exit(2)
