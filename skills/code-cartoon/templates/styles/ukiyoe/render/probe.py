"""Cost of one drawing inside the page (no JPEG, no Playwright transfer): renderAt(t) timed with performance.now(),
plus the share spent in the per-pixel composite (MK.stats.ms).

    python render/probe.py ukiyoe/index.html 0,2,3.5,4.4166666667,5,6,8
"""
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright

page, ts = Path(sys.argv[1]).resolve(), [float(x) for x in sys.argv[2].split(',')]
with sync_playwright() as pw:
    b = pw.chromium.launch()
    pg = b.new_page(viewport={'width': 1920, 'height': 1080})
    pg.goto(page.as_uri() + '?fmt=land')
    pg.wait_for_function('window.__ready === true || window.__failed === true', timeout=120000)
    for t in ts:
        r = pg.evaluate("t => { const a = performance.now(); renderAt(t); return [performance.now() - a, MK.stats.ms, MK.stats.px]; }", t)
        print(f't={t:7.3f}  renderAt {r[0]:6.0f} ms, composite {r[1]:6.0f} ms, block pixels {r[2] / 1e6:5.1f} M')
    b.close()
