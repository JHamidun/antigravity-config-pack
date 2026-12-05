"""Offline PPTX inspection and optional PowerPoint video embedding; no provider calls.

  inspect  structural report of a deck (standard library only): ordered notes, native chart
           parts, media parts with SHA-256 (whole deck and per slide), linked (NOT embedded)
           media, named shows by slide index. A structural check, not a visual or playback one.
  plan     validate a media manifest (paths, SHA-256, placement, semantic slide IDs, shows)
           and print it resolved.
  embed    Windows PowerPoint + pywin32: add verified video files to a NEW copy of the deck and
           register named shows. The source deck is opened read-only; an existing output is refused.

Nothing here uploads, installs, calls a provider or reads credentials.
Origin: Codex pack (13.10.2026), reviewed and hardened for this machine (recipe: references/native-hybrid.md):
streamed hashing, XML size cap and DTD refusal, per-slide media readback, linked-media report,
PowerPoint is quit only when this run started it.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import posixpath
import re
import sys
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

NS = {'p': 'http://schemas.openxmlformats.org/presentationml/2006/main',
      'a': 'http://schemas.openxmlformats.org/drawingml/2006/main',
      'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'}
RID = '{' + NS['r'] + '}id'

# What embed accepts (PowerPoint plays these everywhere) and what inspect reports.
PLAYABLE_SUFFIXES = ('.mp4', '.m4v', '.mov', '.mp3', '.wav', '.m4a')
ANY_MEDIA_SUFFIXES = PLAYABLE_SUFFIXES + ('.wmv', '.avi', '.mpg', '.mpeg', '.webm', '.mkv',
                                          '.wma', '.aif', '.aiff', '.mid', '.midi', '.ogg', '.oga', '.flac')
MEDIA_REL_KINDS = ('video', 'audio', 'media')   # slide relationship types that point at a media file
MAX_XML_BYTES = 64 * 1024 * 1024                # an Office XML part this large is not a slide deck
CHUNK = 1024 * 1024


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(CHUNK), b''):
            h.update(block)
    return h.hexdigest()


def zip_sha(z, name):
    """SHA-256 of one package member, streamed (a deck can hold hundreds of MB of video)."""
    h = hashlib.sha256()
    with z.open(name) as f:
        for block in iter(lambda: f.read(CHUNK), b''):
            h.update(block)
    return h.hexdigest()


def read_xml(z, name):
    """Parse one package XML part. Capped in size; Office parts never carry a DTD, so one is refused."""
    try:
        info = z.getinfo(name)
    except KeyError:
        raise ValueError('Missing package part: ' + str(name)) from None
    if info.file_size > MAX_XML_BYTES:
        raise ValueError('XML part too large: ' + name)
    data = z.read(name)
    if data.find(b'<!DOCTYPE') >= 0 or data.find(b'<!ENTITY') >= 0:
        raise ValueError('DTD or entity declarations are not allowed: ' + name)
    return ET.fromstring(data)


def relationships(z, part):
    directory, basename = posixpath.split(part)
    filename = posixpath.join(directory, '_rels', basename + '.rels')
    if filename not in z.namelist():
        return {}
    return {x.attrib['Id']: x.attrib for x in read_xml(z, filename)}


def target(part, rel):
    if rel.get('TargetMode') == 'External':
        return None
    return posixpath.normpath(posixpath.join(posixpath.dirname(part), rel['Target'])).lstrip('/')


def inspect(path):
    path = Path(path).resolve()
    with ZipFile(path) as z:
        broken = z.testzip()
        if broken:
            raise ValueError('Corrupt ZIP member: ' + broken)
        names = set(z.namelist())
        presentation = 'ppt/presentation.xml'
        xml = read_xml(z, presentation)
        rels = relationships(z, presentation)
        hashes = {}

        def media_hash(name):
            if name not in hashes:
                hashes[name] = zip_sha(z, name)
            return hashes[name]

        slides = []
        for row in xml.findall('p:sldIdLst/p:sldId', NS):
            part = target(presentation, rels[row.attrib[RID]])
            sxml = read_xml(z, part)
            srels = relationships(z, part)
            notes, embedded, linked = [], [], []
            for rel in srels.values():
                kind = rel['Type'].rsplit('/', 1)[-1]
                if kind == 'notesSlide':
                    nxml = read_xml(z, target(part, rel))
                    for shape in nxml.findall('.//p:sp', NS):
                        ph = shape.find('p:nvSpPr/p:nvPr/p:ph', NS)
                        if ph is not None and ph.get('type') == 'body':
                            notes.extend(''.join(p.itertext()) for p in shape.findall('p:txBody/a:p', NS))
                elif kind in MEDIA_REL_KINDS:
                    where = target(part, rel)
                    if where is None:                      # TargetMode=External: a link, not a film inside the file
                        if rel['Target'] not in linked:
                            linked.append(rel['Target'])
                    elif where in names and where not in embedded:
                        embedded.append(where)
            slides.append({'index': len(slides) + 1, 'slide_id': int(row.attrib['id']),
                           'part': part, 'notes': notes,
                           'visible_text': [e.text or '' for e in sxml.findall('.//a:t', NS)],
                           'media': [{'part': n, 'sha256': media_hash(n)} for n in embedded],
                           'linked_media': linked})
        media = [{'part': n, 'bytes': z.getinfo(n).file_size, 'sha256': media_hash(n)}
                 for n in z.namelist() if n.startswith('ppt/media/') and Path(n).suffix.lower() in ANY_MEDIA_SUFFIXES]
        index_of = {s['part']: s['index'] for s in slides}
        shows = []
        for show in xml.findall('p:custShowLst/p:custShow', NS):
            parts = [target(presentation, rels[s.attrib[RID]]) for s in show.findall('p:sldLst/p:sld', NS)]
            if any(p not in index_of for p in parts):
                raise ValueError('Named show references a slide that is not in the deck: ' + str(show.get('name')))
            shows.append({'name': show.get('name'), 'slides': [index_of[p] for p in parts]})
        return {'file': str(path), 'bytes': path.stat().st_size, 'sha256': sha(path),
                'slide_count': len(slides), 'slides': slides, 'media': media, 'shows': shows,
                'native_chart_parts': [n for n in z.namelist() if re.fullmatch(r'ppt/(?:[^/]+/)*charts/chart[^/]*\.xml', n)]}


def load_plan(manifest):
    manifest = Path(manifest).resolve()
    data = json.loads(manifest.read_text(encoding='utf-8'))

    def resolve(s):
        p = Path(s)
        return (manifest.parent / p).resolve() if not p.is_absolute() else p.resolve()

    try:
        return _validate_plan(data, resolve)
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError('Invalid manifest, missing or malformed field: ' + repr(exc)) from None


def _validate_plan(data, resolve):
    data['input'] = resolve(data['input'])
    data['output'] = resolve(data['output'])
    if not data['input'].is_file() or data['input'].suffix.lower() != '.pptx':
        raise ValueError('Input must be an existing PPTX')
    if data['output'].exists() or data['output'].suffix.lower() != '.pptx':
        raise ValueError('Output must be a new PPTX path')
    if data['output'] == data['input']:
        raise ValueError('Source overwrite refused')
    count = inspect(data['input'])['slide_count']
    mapping = data['slide_ids']
    if not mapping or any(type(n) is not int or not 1 <= n <= count for n in mapping.values()):
        raise ValueError('Invalid semantic slide mapping')
    media_ids = set()
    for m in data.get('media', []):
        if m['id'] in media_ids or m['slide_id'] not in mapping:
            raise ValueError('Duplicate media ID or unknown slide')
        media_ids.add(m['id'])
        m['path'] = resolve(m['path'])
        if m['path'].suffix.lower() not in PLAYABLE_SUFFIXES:
            raise ValueError('Unsupported media type (use ' + ', '.join(PLAYABLE_SUFFIXES) + '): ' + m['id'])
        if not m['path'].is_file() or not re.fullmatch('[a-f0-9]{64}', m['sha256']) or sha(m['path']) != m['sha256']:
            raise ValueError('Media missing or SHA256 mismatch: ' + m['id'])
        if any(isinstance(m.get(k), bool) or not isinstance(m.get(k), (int, float)) for k in ('left', 'top', 'width', 'height')):
            raise ValueError('Placement must use numeric point units')
        poster = m.get('poster_ms', 0)
        if isinstance(poster, bool) or not isinstance(poster, (int, float)):
            raise ValueError('poster_ms must be a number of milliseconds')
        if min(m['left'], m['top']) < 0 or min(m['width'], m['height']) <= 0 or poster < 0:
            raise ValueError('Invalid placement/poster timestamp')
    names = set()
    for s in data.get('shows', []):
        if not s['name'].strip() or s['name'] in names or not s['slide_ids'] or any(x not in mapping for x in s['slide_ids']):
            raise ValueError('Invalid or duplicate named show')
        names.add(s['name'])
    return data


def embed(manifest):
    data = load_plan(manifest)
    if os.name != 'nt':
        raise RuntimeError('Embedding requires Windows PowerPoint and pywin32; inspect is cross-platform')
    import pythoncom
    import win32com.client
    original = sha(data['input'])
    pythoncom.CoInitialize()
    app = None
    pres = None
    started_here = False
    try:
        app = win32com.client.DispatchEx('PowerPoint.Application')
        # PowerPoint is a single-instance server: if the owner already has decks open, leave the app running.
        started_here = app.Presentations.Count == 0
        pres = app.Presentations.Open(str(data['input']), True, False, False)   # ReadOnly, untitled=False, no window
        width, height = float(pres.PageSetup.SlideWidth), float(pres.PageSetup.SlideHeight)
        for m in data.get('media', []):
            if m['left'] + m['width'] > width or m['top'] + m['height'] > height:
                raise ValueError('Media outside slide: ' + m['id'])
            shape = pres.Slides(data['slide_ids'][m['slide_id']]).Shapes.AddMediaObject2(
                str(m['path']), 0, -1, m['left'], m['top'], m['width'], m['height'])   # not linked, saved inside the file
            shape.Name = 'embedded-' + m['id']
            shape.AlternativeText = m.get('alt', 'Click to play')
            shape.AnimationSettings.PlaySettings.PlayOnEntry = 0                       # plays on click, not on entry
            shape.MediaFormat.SetDisplayPicture(m.get('poster_ms', 0))
        for s in data.get('shows', []):
            ids = [pres.Slides(data['slide_ids'][i]).SlideID for i in s['slide_ids']]
            named = pres.SlideShowSettings.NamedSlideShows.Add(s['name'],
                win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_I4, ids))
            if [i for i in named.SlideIDs if i] != ids or named.Count != len(ids):
                raise RuntimeError('Named show readback differs')
        data['output'].parent.mkdir(parents=True, exist_ok=True)
        pres.SaveAs(str(data['output']), 24)                                           # ppSaveAsOpenXMLPresentation
    finally:
        try:
            if pres is not None:
                pres.Close()
        finally:
            if app is not None and started_here:
                app.Quit()
            pres = app = None
            pythoncom.CoUninitialize()
    if sha(data['input']) != original:
        raise RuntimeError('Source changed during embedding')
    report = inspect(data['output'])
    per_slide = {s['index']: {m['sha256'] for m in s['media']} for s in report['slides']}
    for m in data.get('media', []):
        if m['sha256'] not in per_slide.get(data['slide_ids'][m['slide_id']], set()):
            raise RuntimeError('Embedded media readback differs on the target slide: ' + m['id'])
    expected_shows = {s['name']: [data['slide_ids'][i] for i in s['slide_ids']] for s in data.get('shows', [])}
    actual_shows = {s['name']: s['slides'] for s in report['shows']}
    if any(actual_shows.get(n) != indices for n, indices in expected_shows.items()):
        raise RuntimeError('Saved named shows differ')
    return report


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):          # Cyrillic notes must survive a cp1251/cp1252 console or pipe
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True)
    helps = {'inspect': 'structural report of a .pptx (offline, no PowerPoint needed)',
             'plan': 'validate a media manifest (see templates/media.json) and print it resolved',
             'embed': 'embed verified video into a NEW .pptx via Windows PowerPoint, add named shows'}
    for name in ('inspect', 'plan', 'embed'):
        p = sub.add_parser(name, help=helps[name], description=helps[name])
        p.add_argument('path', type=Path, help='the .pptx (inspect) or the media manifest .json (plan, embed)')
        p.add_argument('--out', type=Path, help='write the JSON report here instead of stdout (must not exist)')
    args = parser.parse_args(argv)
    if args.out and args.out.exists():
        parser.error('Report output already exists')
    try:
        report = inspect(args.path) if args.command == 'inspect' else embed(args.path) if args.command == 'embed' else load_plan(args.path)
    except (ValueError, RuntimeError, BadZipFile, OSError, KeyError) as exc:
        print('error: ' + str(exc), file=sys.stderr)
        return 1
    content = json.dumps(report, ensure_ascii=False, indent=2, default=str)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(content, encoding='utf-8')
    else:
        print(content)
    return 0


if __name__ == '__main__':
    sys.exit(main())
