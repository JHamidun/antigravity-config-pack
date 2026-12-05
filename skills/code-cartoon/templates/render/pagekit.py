"""Page helpers shared by render.py and still.py: the project root, how to open a page, an in-process static server.

Pencil pages open from file://. Pages that import ES modules (three.js: everything under gloss/, or any page with
type="module" / an importmap) cannot load from file:// — they are served over http from the project root by a
ThreadingHTTPServer started inside the calling process on a free port (no fixed port, nothing to keep running in the
background, no clash with another project's server) and get the GPU flags for WebGL in headless Chromium.
"""
import functools
import http.server
import re
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# D3D11 is the ANGLE backend of Windows; elsewhere Chromium gets the GL one
GPU_ARGS = ['--use-angle=d3d11' if sys.platform == 'win32' else '--use-angle=gl', '--enable-gpu', '--ignore-gpu-blocklist',
            '--enable-unsafe-swiftshader']
# explicit types: on Windows the registry can map .js to text/plain, and Chromium refuses such a module script
MIME = {'.js': 'text/javascript', '.mjs': 'text/javascript', '.json': 'application/json', '.wasm': 'application/wasm',
        '.html': 'text/html', '.css': 'text/css', '.ttf': 'font/ttf', '.otf': 'font/otf', '.woff': 'font/woff',
        '.woff2': 'font/woff2', '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.svg': 'image/svg+xml',
        '.glb': 'model/gltf-binary', '.gltf': 'model/gltf+json', '.hdr': 'application/octet-stream', '.wav': 'audio/wav'}


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map, **MIME}

    def log_message(self, *args):
        pass


def needs_http(page):
    p = Path(page).resolve()
    if 'gloss' in p.parts:
        return True
    try:
        html = p.read_text(encoding='utf-8', errors='ignore')
    except OSError:
        return False
    return bool(re.search(r'type\s*=\s*["\']?(module|importmap)', html))


def serve(root=ROOT):
    """Static server for root on 127.0.0.1:<free port>, in a daemon thread; dies with the process."""
    srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(_QuietHandler, directory=str(root)))
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def page_url(page, use_http=None, use_gpu=None):
    """-> (url, chromium args, server or None). use_http / use_gpu: None = decide from the page."""
    p = Path(page).resolve()
    if not p.exists():
        raise SystemExit(f'page not found: {p}')
    http_mode = needs_http(p) if use_http is None else use_http
    srv = None
    if http_mode:
        try:
            rel = p.relative_to(ROOT).as_posix()
        except ValueError:
            raise SystemExit(f'{p} is outside the project root {ROOT}: the http mode serves the project root only')
        srv = serve(ROOT)
        url = f'http://127.0.0.1:{srv.server_address[1]}/{rel}'
    else:
        url = p.as_uri()
    gpu = http_mode if use_gpu is None else use_gpu
    return url, (GPU_ARGS if gpu else []), srv


# which WebGL renderer the page really gets: «ANGLE (NVIDIA ..., D3D11)» = GPU, «SwiftShader» = software (several times slower)
GL_PROBE = """() => { const c = document.createElement('canvas'); const gl = c.getContext('webgl2') || c.getContext('webgl');
  if (!gl) return 'no WebGL'; const e = gl.getExtension('WEBGL_debug_renderer_info');
  return e ? gl.getParameter(e.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER); }"""


def is_fatal_console(msg_type, text, url=''):
    """Console errors that mean a broken page (missing font / script / scenes file / translation), not a harmless warning.
    'i18n...' = engine/i18n.js: a missing or unknown string key or an Arabic face that did not load (S() would otherwise
    fall back to Russian without a word)."""
    if msg_type != 'error':
        return False
    if 'favicon' in (url or '') or 'favicon' in text:
        return False
    # every error of engine/i18n.js starts with 'i18n' ('i18n: missing string ...', 'i18n.alias: unknown Arabic font ...')
    return text.lstrip().startswith('i18n') or any(
        s in text for s in ('font not loaded', 'scenes file not found', 'Failed to load resource', 'Uncaught'))


def _read_timing(c):
    import json
    txt = c.read_text(encoding='utf-8')
    data = json.loads(txt.split('=', 1)[1].rstrip().rstrip(';') if c.suffix == '.js' else txt)
    return data['duration'], bool(data.get('draft'))


def timing_info(page):
    """(duration, draft) as the page sees it: from the timing*.js the page loads (<script src=".../timing.js">). The
    timing.json written next to it (synth.py and critic.py read the json) must say the same duration, otherwise stop and
    name both files: a stale json used to give a wrong length without any error. Pages without a timing script: as
    before — timing/timing.json, then a timing.js next to the page, then pencil/timing.js."""
    p = Path(page).resolve()
    try:
        srcs = re.findall(r'<script[^>]*\bsrc\s*=\s*["\']([^"\']+)["\']', p.read_text(encoding='utf-8', errors='ignore'))
    except OSError:
        srcs = []
    for src in srcs:
        js = (p.parent / src).resolve()
        if not (js.name.startswith('timing') and js.suffix == '.js' and js.exists()):
            continue
        dur, draft = _read_timing(js)
        jn = js.with_suffix('.json')
        if not jn.exists():
            print(f'note: duration from {js}; there is no {jn.name} next to it, and sound/synth.py needs one '
                  '(timing/fake_timing.py and timing/build_timing.py write both)')
        elif abs(_read_timing(jn)[0] - dur) > 1e-3:
            raise SystemExit(f'timing files disagree: {js} says {dur} s (the page uses it), {jn} says '
                             f'{_read_timing(jn)[0]} s (synth.py, critic.py). Rerun timing/fake_timing.py or '
                             'timing/build_timing.py, or write both files with the same data')
        return dur, draft
    for c in [ROOT / 'timing' / 'timing.json', p.parent / 'timing.js', ROOT / 'pencil' / 'timing.js']:
        if c.exists():
            return _read_timing(c)
    return None, False
