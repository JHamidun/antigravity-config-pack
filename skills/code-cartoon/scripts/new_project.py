"""Scaffold a new code-cartoon project from the skill templates.

    python ~/.gemini/config/skills/code-cartoon/scripts/new_project.py <dest dir | slug> [--ref ./video-jobs/cartoon-cc] [--no-ref]
                                                                [--style <slug>] [--templates-only]
    python ~/.gemini/config/skills/code-cartoon/scripts/new_project.py --list-styles
    python ~/.gemini/config/skills/code-cartoon/scripts/new_project.py --addons <existing project dir | its folder name> [--no-ref]

A bare slug (no path, e.g. "bulb-promo") becomes ./video-jobs/<YYYY-MM-DD>-<slug>. The destination must be empty or absent.
The environment variable CODE_CARTOON_JOBS_ROOT replaces ./video-jobs and CODE_CARTOON_REFERENCE replaces the reference
project ./video-jobs/cartoon-cc (defaults unchanged when they are not set).
Copies templates/ (engine, pencil, gloss when present, render, sound, timing, voice). A file named <name>_template.<ext>
is copied as <name>.<ext> — hero_template.js -> engine/hero.js, scenes_template.js -> pencil/scenes.js,
scenes3d_template.js -> gloss/scenes3d.js — and references to the template names inside .html files are rewritten.
Heavy assets are not stored in the skill: fonts/ and vendor/three/ are copied from the reference project (--ref), or, when
it is missing (--no-ref forces this), fetched: three@0.181.2 from cdn.jsdelivr.net (byte-identical to the reference r181),
JetBrains Mono from jsdelivr (GitHub v2.304), Manrope from Google Fonts, Segoe Print from C:/Windows/Fonts (on macOS and
Linux — Caveat from Google Fonts under the Segoe file names; CODE_CARTOON_NO_SYSTEM_FONTS=1 forces that path).

--templates-only copies only the source (templates/, the style kit, README): no fonts/, no vendor/three/, no reference
project, no network — for tests, CI and the server. A render still needs fonts/ and vendor/three/ (scaffold again without
the flag into a fresh folder, or copy them from the reference project).

--style <slug> lays a style kit over the copied templates: templates/styles/<slug>/ (its own page, engine, example scenes,
timing generator, sound recipe) is copied into the project and kit files win over template files of the same path; the
kit README becomes STYLE.md. Extra fonts the kit lists in kit.json come from C:/Windows/Fonts, elsewhere (or with
CODE_CARTOON_NO_SYSTEM_FONTS=1) from the Google Fonts family named there, saved under the same file name. The three.js
addons any page imports (`three/addons/...`, followed through their own imports) are fetched from the same three@0.181.2.
templates/styles/ itself is never copied into a project. --list-styles prints the kits.

--addons <project> does only that last step for a project that already exists: a page or module written after the scaffold
(postprocessing, TTFLoader, BufferGeometryUtils, ...) gets its missing addons in <project>/vendor/three/addons, taken from
the reference vendor/ or three@0.181.2 like at the scaffold; files already there are kept. A bare folder name that is not a
directory here is looked up in ./video-jobs. Nothing else in the project is touched; exit code 1 if an addon is missing.
"""
import argparse
import datetime as dt
import json
import os
import posixpath
import re
import shutil
import sys
import urllib.request
from pathlib import Path

if hasattr(sys.stdout, 'reconfigure'):               # Cyrillic in the messages must not crash a piped / legacy console
    sys.stdout.reconfigure(encoding='utf-8')

SKILL = Path(__file__).resolve().parent.parent
TEMPLATES = SKILL / 'templates'
STYLES = TEMPLATES / 'styles'                       # style kits: overlaid by --style, never copied as a folder
REF = Path(os.environ.get('CODE_CARTOON_REFERENCE') or './video-jobs/cartoon-cc')
JOBS = Path(os.environ.get('CODE_CARTOON_JOBS_ROOT') or './video-jobs')
THREE_VERSION = '0.181.2'
THREE_FILES = {'three.module.js': 'build/three.module.js', 'three.core.js': 'build/three.core.js',
               'addons/environments/RoomEnvironment.js': 'examples/jsm/environments/RoomEnvironment.js',
               'addons/geometries/RoundedBoxGeometry.js': 'examples/jsm/geometries/RoundedBoxGeometry.js'}
FONTS = ['segoepr.ttf', 'segoeprb.ttf', 'JetBrainsMono-Regular.ttf', 'JetBrainsMono-Bold.ttf', 'Manrope-ExtraBold.ttf', 'Manrope-Bold.ttf']
UA = {'User-Agent': 'Mozilla/4.0 (code-cartoon scaffold)'}   # an old UA makes Google Fonts answer with TTF files
NO_SYSTEM_FONTS = bool(os.environ.get('CODE_CARTOON_NO_SYSTEM_FONTS'))  # test the macOS/Linux path on Windows


def fetch(url, timeout=60):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read()


def google_ttf(family, weight):
    css = fetch(f'https://fonts.googleapis.com/css?family={family}:{weight}&subset=cyrillic,latin').decode('utf-8')
    urls = re.findall(r'url\((https://[^)]+\.ttf)\)', css)
    if not urls:
        raise RuntimeError(f'Google Fonts returned no TTF url for {family} {weight}')
    return fetch(urls[0])


def font_fallback(name, dest):
    """One font file from the system or the network; returns a note or raises."""
    if name.startswith('segoepr'):
        src = Path('C:/Windows/Fonts') / name
        if src.exists() and not NO_SYSTEM_FONTS:
            shutil.copy2(src, dest)
            return f'{name}: copied from C:/Windows/Fonts'
        # Segoe Print exists only on Windows: elsewhere the hand font is Caveat (Google Fonts, OFL, has Cyrillic), saved
        # under the same file name so the pages need no change. Caveat is narrower: check caption widths on the sheet.
        data = google_ttf('Caveat', 700 if name == 'segoeprb.ttf' else 400)
        note = f'{name}: Segoe Print not found — Caveat from Google Fonts saved under this name'
    elif name.startswith('JetBrainsMono'):
        data = fetch(f'https://cdn.jsdelivr.net/gh/JetBrains/JetBrainsMono@v2.304/fonts/ttf/{name}')
        note = None
    else:
        data = google_ttf('Manrope', 800 if 'ExtraBold' in name else 700)
        note = None
    if data[:4] not in (b'\x00\x01\x00\x00', b'OTTO', b'true'):
        raise RuntimeError(f'{name}: downloaded data is not a font')
    dest.write_bytes(data)
    return (note or f'{name}: downloaded') + f' ({len(data) // 1024} KB)'


# ---------- style kits (templates/styles/<slug>/: kit.json + README.md + files in the project layout) ----------
KIT_META = {'kit.json', 'README.md'}                # kit metadata: not copied as project files (README -> STYLE.md)


def load_kits():
    kits = {}
    if STYLES.is_dir():
        for d in sorted(STYLES.iterdir()):
            if (d / 'kit.json').is_file():
                kits[d.name] = dict(json.loads((d / 'kit.json').read_text(encoding='utf-8')), slug=d.name, dir=d)
    return kits


def list_styles(kits):
    if not kits:
        print(f'no style kits in {STYLES}')
        return
    w = max(len(s) for s in kits)
    for s, k in kits.items():
        print(f"{s:<{w}}  {k.get('title', s)} — {k.get('about', '')}")
        print(f"{'':<{w}}  page {k['page']}; timing: python {k.get('timing', 'timing/fake_timing.py')}")


def kit_font(entry, dest):
    """One extra font of a kit: Windows system file, else the Google Fonts family (same file name); returns a note."""
    out = dest / entry['file']
    out.parent.mkdir(parents=True, exist_ok=True)
    sysname = entry.get('system')
    src = Path('C:/Windows/Fonts') / sysname if sysname else None
    if src is not None and src.exists() and not NO_SYSTEM_FONTS:
        shutil.copy2(src, out)
        return f"{entry['file']}: copied from C:/Windows/Fonts"
    fam, _, weight = entry['google'].partition(':')
    data = google_ttf(fam, weight or '400')
    if data[:4] not in (b'\x00\x01\x00\x00', b'OTTO', b'true'):
        raise RuntimeError(f"{entry['file']}: downloaded data is not a font")
    out.write_bytes(data)
    return (f"{entry['file']}: {sysname or 'system font'} not found — {fam.replace('+', ' ')} {weight} from Google Fonts "
            f"saved under this name ({len(data) // 1024} KB; letter widths differ: check the frames)")


def overlay_kit(kit, dest):
    """Copy the kit files over the project (kit wins); returns (new files, replaced template files)."""
    new, replaced = [], []
    for src in sorted(kit['dir'].rglob('*')):
        if src.is_dir() or '__pycache__' in src.parts or src.suffix == '.pyc':
            continue
        rel = src.relative_to(kit['dir'])
        if rel.as_posix() in KIT_META:
            continue
        out = dest / rel
        (replaced if out.exists() else new).append(rel.as_posix())
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, out)
    if (kit['dir'] / 'README.md').is_file():
        shutil.copy2(kit['dir'] / 'README.md', dest / 'STYLE.md')
    return new, replaced


# three.js addons: every `three/addons/<path>` a page or module imports, plus the addons' own imports (relative paths such
# as '../shaders/CopyShader.js' resolved against the addon's folder), from the reference vendor/ or three@THREE_VERSION.
# Browser module specifiers carry the extension, so only *.js / *.mjs count: a commented-out "import glyf from
# './tables/glyf'" inside libs/opentype.module.js is not an import.
ADDON_RE = re.compile(r'''(?:\bfrom\s*|\bimport\s*\(\s*|\bimport\s+)['"]three/addons/([^'"]+\.m?js)['"]''')
REL_RE = re.compile(r'''(?:\bfrom\s*|\bimport\s*\(\s*|\bimport\s+)['"](\.\.?/[^'"]+\.m?js)['"]''')
SKIP_SCAN = {'vendor', 'out', 'st', 'node_modules', 'fonts'}


def page_addons(dest):
    """The addon paths the project's own pages and modules import directly (vendor/, out/, st/, ... are not scanned)."""
    want = set()
    for p in dest.rglob('*'):
        if p.is_file() and p.suffix in ('.js', '.mjs', '.html') and p.relative_to(dest).parts[0] not in SKIP_SCAN:
            want |= set(ADDON_RE.findall(p.read_text(encoding='utf-8', errors='ignore')))
    return want


def install_addons(dest, ref):
    want = page_addons(dest)
    adir = dest / 'vendor' / 'three' / 'addons'
    todo, seen, got, missing = sorted(want), set(), [], []
    while todo:
        rel = todo.pop()
        if rel in seen:
            continue
        seen.add(rel)
        out = adir / rel
        if not out.exists():
            src = ref / 'vendor' / 'three' / 'addons' / rel if ref is not None else None
            try:
                if src is not None and src.exists():
                    data = src.read_bytes()
                else:
                    data = fetch(f'https://cdn.jsdelivr.net/npm/three@{THREE_VERSION}/examples/jsm/{rel}')
                if data.lstrip()[:1] in (b'<', b'{') or not data.strip():
                    raise RuntimeError('unexpected content')
            except Exception as e:
                missing.append(f'MISSING vendor/three/addons/{rel}: {e}')
                continue
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(data)
            got.append(rel)
        txt = out.read_text(encoding='utf-8', errors='ignore')
        todo += [posixpath.normpath(posixpath.join(posixpath.dirname(rel), r)) for r in REL_RE.findall(txt)]
        todo += ADDON_RE.findall(txt)
    return got, missing


def addons_only(arg, ref):
    """--addons: fetch the three.js addons the pages of an EXISTING project import; returns the exit code."""
    proj = Path(arg)
    if not proj.is_dir() and re.fullmatch(r'[\w.-]+', arg) and (JOBS / arg).is_dir():
        proj = JOBS / arg
    proj = proj.resolve()
    if not proj.is_dir():
        raise SystemExit(f'--addons: no project folder {proj}')
    tdir = proj / 'vendor' / 'three'
    want = page_addons(proj)
    got, missing = install_addons(proj, ref)
    print(f'project: {proj}')
    print(f'pages import {len(want)} addon(s) directly' + (': ' + ', '.join(sorted(want)) if want else ''))
    if got:
        print(f'fetched ({len(got)}, with the files they import): ' + ', '.join(sorted(got)))
    elif not missing:
        print('nothing to fetch: every addon the pages import is already in vendor/three/addons')
    for m in missing:
        print(' ', m)
    if want and not all((tdir / r).exists() for r in ('three.module.js', 'three.core.js')):
        print('WARNING: vendor/three/three.module.js or three.core.js is missing — the importmap "three" will not load; '
              'copy vendor/three from a fresh scaffold of the same skill (three@%s)' % THREE_VERSION)
    return 1 if missing else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('dest', nargs='?')
    ap.add_argument('--ref', default=str(REF), help='reference project with fonts/ and vendor/three/')
    ap.add_argument('--no-ref', action='store_true', help='ignore the reference project: fetch fonts and three.js')
    ap.add_argument('--style', help='lay the style kit templates/styles/<slug>/ over the templates (see --list-styles)')
    ap.add_argument('--list-styles', action='store_true', help='list the style kits and exit')
    ap.add_argument('--templates-only', action='store_true',
                    help='source only: no fonts/, no vendor/three/, no reference project, no network')
    ap.add_argument('--addons', metavar='PROJECT',
                    help='existing project: fetch the three.js addons its pages import into vendor/three/addons and exit')
    a = ap.parse_args()

    kits = load_kits()
    if a.list_styles:
        list_styles(kits)
        return
    if a.addons:
        if a.dest or a.style:
            ap.error('--addons works on an existing project: no destination and no --style with it')
        ref = None if a.no_ref else Path(a.ref)
        if ref is not None and not ref.is_dir():
            ref = None
        return addons_only(a.addons, ref)
    if not a.dest:
        ap.error('the destination (dir or slug) is required')
    kit = None
    if a.style:
        kit = kits.get(a.style)
        if kit is None:
            raise SystemExit(f"no style kit '{a.style}' in {STYLES}; available: {', '.join(kits) or 'none'}")

    dest = Path(a.dest)
    if re.fullmatch(r'[\w.-]+', a.dest):
        dest = JOBS / f'{dt.date.today():%Y-%m-%d}-{a.dest}'
    dest = dest.resolve()
    if dest.exists() and any(dest.iterdir()):
        raise SystemExit(f'refusing: {dest} is not empty')
    if not TEMPLATES.is_dir():
        raise SystemExit(f'no templates at {TEMPLATES}')
    ref = None if (a.no_ref or a.templates_only) else Path(a.ref)
    if ref is not None and not ref.is_dir():
        print(f'reference project {ref} not found: fonts and three.js will be fetched')
        ref = None

    # 1) templates (the _template marker is dropped from file names); the style kits folder is not a template
    renamed, copied = {}, []
    for src in sorted(TEMPLATES.rglob('*')):
        if src.is_dir() or '__pycache__' in src.parts or src.suffix == '.pyc':
            continue
        rel = src.relative_to(TEMPLATES)
        if rel.parts[0] == STYLES.name:
            continue
        new_name = re.sub(r'_template(?=\.[^.]+$)', '', rel.name)
        if new_name != rel.name:
            renamed[rel.name] = new_name
        out = dest / rel.parent / new_name
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, out)
        copied.append(out.relative_to(dest).as_posix())
    # 1b) the style kit over the templates: kit files win
    kit_new, kit_replaced = overlay_kit(kit, dest) if kit else ([], [])
    for html in dest.rglob('*.html'):
        txt = html.read_text(encoding='utf-8')
        new = txt
        for old, nn in renamed.items():
            new = new.replace(old, nn)
        if new != txt:
            html.write_text(new, encoding='utf-8')
    (dest / 'out').mkdir(exist_ok=True)

    notes = []
    if a.templates_only:
        notes.append('--templates-only: fonts/ and vendor/three/ are NOT set up (no network, no reference project); a render needs them')
    else:
        # 2) fonts
        fdir = dest / 'fonts'
        fdir.mkdir(exist_ok=True)
        if ref is not None and (ref / 'fonts').is_dir():
            for f in sorted((ref / 'fonts').glob('*.tt[fc]')):
                shutil.copy2(f, fdir / f.name)
            notes.append(f'fonts: copied from {ref / "fonts"}')
        for name in FONTS:
            if not (fdir / name).exists():
                try:
                    notes.append(font_fallback(name, fdir / name))
                except Exception as e:                       # the page will report 'font not loaded'; render.py refuses to render
                    notes.append(f'MISSING {name}: {e}')
        for entry in (kit or {}).get('fonts', []):           # extra fonts of the style kit
            if not (dest / entry['file']).exists():
                try:
                    notes.append(kit_font(entry, dest))
                except Exception as e:
                    notes.append(f"MISSING {entry['file']}: {e}")

        # 3) three.js (only the files the gloss page imports)
        tdir = dest / 'vendor' / 'three'
        if ref is not None and all((ref / 'vendor' / 'three' / r).exists() for r in THREE_FILES):
            for r in THREE_FILES:
                (tdir / r).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ref / 'vendor' / 'three' / r, tdir / r)
            notes.append(f'three.js: copied from {ref / "vendor" / "three"}')
        else:
            for r, path in THREE_FILES.items():
                (tdir / r).parent.mkdir(parents=True, exist_ok=True)
                try:
                    data = fetch(f'https://cdn.jsdelivr.net/npm/three@{THREE_VERSION}/{path}')
                    if data.lstrip()[:2] not in (b'/*', b'im'):
                        raise RuntimeError('unexpected content')
                    (tdir / r).write_bytes(data)
                except Exception as e:
                    notes.append(f'MISSING vendor/three/{r}: {e}')
            notes.append(f'three.js: three@{THREE_VERSION} from cdn.jsdelivr.net')
        # 3b) addons beyond the base set that the pages import (a style kit's postprocessing, loaders, ...)
        got, missing = install_addons(dest, ref)
        if got:
            notes.append(f'three.js addons ({len(got)}): ' + ', '.join(sorted(got)))
        notes += missing

    # 4) README with the next steps
    gloss = (dest / 'gloss' / 'index.html').exists()
    (dest / 'README.md').write_text(readme(dest, gloss, kit), encoding='utf-8')
    if a.templates_only:
        with (dest / 'README.md').open('a', encoding='utf-8') as fh:
            fh.write('\n> Развёрнуто с `--templates-only`: папок `fonts/` и `vendor/three/` нет. Для рендера скопируйте их из эталона '
                     '(`./video-jobs/cartoon-cc`) или разверните проект без флага.\n')

    print(f'project: {dest}')
    print(f'{len(copied)} template files' + (f'; renamed: ' + ', '.join(f'{o} -> {n}' for o, n in renamed.items()) if renamed else ''))
    if kit:
        print(f"style kit '{kit['slug']}' ({kit.get('title', '')}): {len(kit_new)} files added"
              + (f"; replaced template files: {', '.join(kit_replaced)}" if kit_replaced else '') + '; STYLE.md')
    for n in notes:
        print(' ', n)
    if any(n.startswith('MISSING') for n in notes):
        print('WARNING: some assets are missing (see above): the pages will report «font not loaded» / fail to load three.js')
    if kit:
        ts = ','.join(f'{t:g}' for t in kit.get('stills', [0.5, 4.5, 8]))
        print(f"page to render: {kit['page']}  (style notes: STYLE.md)")
        print(f"next: cd \"{dest}\" && python {kit.get('timing', 'timing/fake_timing.py')} && "
              f"python render/still.py {kit['page']} st/k {ts} {kit.get('fmt', 'land')} --det")
        print('      then the cue sheet, sound and render with this page (STYLE.md, README.md)')
        return
    print('next: cd "%s" && python timing/fake_timing.py && python render/still.py pencil/index.html st/p 0.5,2.5,5 land' % dest)
    print('      (full list of steps: README.md)')


def style_section(kit):
    """README block for a project made with --style (the base README text follows unchanged)."""
    page, timing = kit['page'], kit.get('timing', 'timing/fake_timing.py')
    ts = ','.join(f'{t:g}' for t in kit.get('stills', [0.5, 4.5, 8]))
    stem = kit['slug']
    cmds = kit.get('commands') or [
        f'python {timing}',
        f"python render/still.py {page} st/k {ts} {kit.get('fmt', 'land')} --det",
        f'python render/render.py {page} out/cues.mp4 --to 0.1 --workers 1',
        'python sound/synth.py out/cues.cues.json timing/timing.json none sound/mix.wav',
        f'python render/render.py {page} out/{stem}_land_v1.mp4 --workers 3 --audio sound/mix.wav --last-frame']
    body = '\n'.join('    ' + c for c in cmds)
    return f"""
## Стиль: {kit.get('title', stem)} (`--style {stem}`)

Страница стиля — `{page}`. Что лежит в наборе, команды, крутилки и грабли стиля — `STYLE.md`. Пример набора идёт на
тайминге теста стиля (`{timing}`: 10 с без голоса, сцены по секундам); шаблонные страницы `pencil/index.html` и
`gloss/index.html` остались как в навыке.

{body}
"""


def readme(dest, gloss, kit=None):
    g = ''
    if gloss:
        g = """
Глянцевое 3D: `gloss/index.html` (ES-модули three.js). render.py и still.py сами поднимают для него http-сервер внутри
процесса на свободном порту и включают GPU-флаги — отдельный `python -m http.server` не нужен:

    python render/still.py gloss/index.html st/g 0.5,2.5,5 land
    python render/render.py gloss/index.html out/gloss_land_v1.mp4 --audio sound/mix.wav --last-frame
"""
    return f"""# {dest.name} — мультик кодом

Проект развёрнут из навыка `code-cartoon` (`~/.gemini/config/skills/code-cartoon/`): порядок работы, ДНК стиля, грабли — там.
Здесь — рабочая копия шаблона: две сцены-образца (`pencil/scenes.js`) и типовой герой (`engine/hero.js`).
{style_section(kit) if kit else ''}
```
voice/script.txt            текст озвучки (показ на экране; пары {{показ|произношение}}, цифры только в парах)
timing/timing_config.json   сцены (имя, первое слово), паузы после слов, слово поворота, lead/tail
timing/fake_timing.py       ЧЕРНОВОЙ тайминг без голоса (draft: true)
timing/build_timing.py      настоящий тайминг из voice/words.json + voice/voice.wav -> voice_final.wav
engine/                     core.js (время, случайность с зерном, камера), pencil.js (карандаш), hero.js (герой),
                            hero_egg.js (маскот канала: подключить вместо hero.js в index.html)
pencil/index.html           страница; ?fmt=land|port  ?scenes=<файл>  ?pal=notebook|chalk
pencil/scenes.js            сцены: SCENES = {{имя из timing_config: функция}}; CUES — лист звуков
pencil/test_doodles.js      лист героя и всех заготовок lib.js: ?scenes=test_doodles.js
render/                     still.py (кадры PNG, --det), sheet.py (контактный лист), render.py (MP4), critic.py (Gemini, платно)
sound/synth.py              звук кодом по листу CUES + музыка по тактам, -15 LUFS, пик -1,5 dBTP
fonts/, vendor/three/       шрифты и three.js (скопированы из эталона или скачаны)
```

## Шаги

1. Текст: `voice/script.txt`; сцены и паузы: `timing/timing_config.json`. Владелец утверждает текст ДО озвучки.
2. Черновой тайминг (без голоса, без затрат): `python timing/fake_timing.py`
3. Кадры и лист — смотреть глазами до показа человеку:

       python render/still.py pencil/index.html st/p 0.5,2.5,5,8,12 land --det
       python render/still.py pencil/index.html st/pp 0.5,2.5,5,8,12 port
       python render/sheet.py st/sheet.png 5 0.25 st/p_*.png

4. Голос (после «ок» на текст; навык `elevenlabs`): `python voice/voice.py voice --dry-run`, потом
   `python voice/voice.py voice --takes 3` (голос — `--voice-key ИМЯ_ПЕРЕМЕННОЙ`, по умолчанию `ELEVENLABS_VOICE_ID`),
   затем `python timing/build_timing.py` — сцены берут время из слов, ничего не переписывается.
5. Лист звуков без полного рендера: `python render/render.py pencil/index.html out/cues.mp4 --to 0.1 --workers 1`
6. Звук: `python sound/synth.py out/cues.cues.json timing/timing.json timing/voice_final.wav sound/mix.wav`
   (без голоса: `none` вместо voice_final.wav).
7. Рендер: `python render/render.py pencil/index.html out/pencil_land_v1.mp4 --audio sound/mix.wav --last-frame`
   и `--fmt port` для 9:16. В конце render.py печатает ffprobe: размер, fps, длину, звук.
8. Внешний критик (платный вызов Gemini, утверждения про звук проверять замером):
   `python render/critic.py out/pencil_land_v1.mp4 out/critic_v1.md`
9. Превью — только владельцу; наружу — только после явного «публикуй».
{g}"""


if __name__ == '__main__':
    sys.exit(main())
