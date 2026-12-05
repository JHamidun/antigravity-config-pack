"""Tube statistics of the neon page: length, sections, clips, auto-detected crossings (blackout windows)."""
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pagekit import page_url
url, args, srv = page_url('neon/index.html')
with sync_playwright() as pw:
    b = pw.chromium.launch(args=args)
    pg = b.new_page(viewport={'width': 1920, 'height': 1080})
    pg.goto(url + '?fmt=land')
    pg.wait_for_function('window.__ready === true || window.__failed === true', timeout=60000)
    rows = pg.evaluate("""() => NEON_SCENE.L.all.map(t => [t.id, Math.round(t.L), t.r, t.sections.length, t.sections.filter(s => s.kind === 'black').length, t.clips.length, t.black.length])""")
    for r in rows:
        print('%-16s L %5d  r %.1f  sections %3d (black %2d)  clips %2d  crossings %2d' % tuple(r))
    print('tubes', len(rows), 'total length', sum(r[1] for r in rows), 'clips', sum(r[5] for r in rows), 'crossings', sum(r[6] for r in rows))
    b.close()
if srv: srv.shutdown()
