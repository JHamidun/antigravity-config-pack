"""Open a page like still.py does and print the FULL console (shader compile logs are multi-line; still.py prints line 1).
    python tools/console_dump.py gloss/vitrage.html [extra-query]"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'render'))
from playwright.sync_api import sync_playwright  # noqa: E402

from pagekit import page_url  # noqa: E402

page = Path(sys.argv[1]).resolve()
extra = sys.argv[2] if len(sys.argv) > 2 else ''
url, args, srv = page_url(page)
with sync_playwright() as pw:
    b = pw.chromium.launch(args=args)
    pg = b.new_page(viewport={'width': 1920, 'height': 1080})
    pg.on('console', lambda m: print(f'[{m.type}]', m.text[:6000]))
    pg.on('pageerror', lambda e: print('[pageerror]', e))
    pg.goto(url + '?fmt=land&' + extra)
    try:
        pg.wait_for_function('window.__ready === true || window.__failed === true', timeout=60000)
    except Exception as e:
        print('timeout', e)
    print('stats:', pg.evaluate('JSON.stringify(window.__stats || null)'))
    b.close()
if srv:
    srv.shutdown()
