"""Render a sequence of times in ONE page (order kept, repeats allowed) and dump PNGs with their index; optional
per-layer dumps (?dump=1 makes the page expose its 2D layers). Used to localize determinism failures.

    python render/probe.py <page.html> <out_prefix> <t1,t2,...> [extra-query] [--layers]
"""
import base64
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pagekit import page_url  # noqa: E402

pos = [a for a in sys.argv[1:] if not a.startswith('--')]
page, out, ts = pos[0], pos[1], [float(x) for x in pos[2].split(',')]
extra = pos[3] if len(pos) > 3 else ''
layers = '--layers' in sys.argv
Path(out).parent.mkdir(parents=True, exist_ok=True)
url, args, srv = page_url(page)
JS = "t => { renderAt(t); return document.getElementById('cv').toDataURL('image/png'); }"
LJS = "() => [window.__layers.G.toDataURL('image/png'), window.__layers.E.toDataURL('image/png'), window.__layers.S.toDataURL('image/png')]"
with sync_playwright() as pw:
    b = pw.chromium.launch(args=args)
    pg = b.new_page(viewport={'width': 1920, 'height': 1080})
    pg.goto(url + '?fmt=land&' + extra)
    pg.wait_for_function('window.__ready === true || window.__failed === true', timeout=60000)
    for i, t in enumerate(ts):
        d = pg.evaluate(JS, t)
        Path(f'{out}_{i:02d}_{t:06.3f}.png').write_bytes(base64.b64decode(d.split(',', 1)[1]))
        if layers:
            for name, u in zip('GES', pg.evaluate(LJS)):
                Path(f'{out}_{i:02d}_{name}.png').write_bytes(base64.b64decode(u.split(',', 1)[1]))
    b.close()
if srv:
    srv.shutdown()
print('ok', len(ts))
