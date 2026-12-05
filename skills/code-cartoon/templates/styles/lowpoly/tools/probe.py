"""Print page stats: shard counts, timings, renderAt cost (ms) on a few frames."""
import sys, json, time
sys.path.insert(0, 'render')
from playwright.sync_api import sync_playwright
from pagekit import page_url
url, args, srv = page_url('gloss/lowpoly.html')
with sync_playwright() as pw:
    b = pw.chromium.launch(args=args); pg = b.new_page(viewport={'width': 1920, 'height': 1080})
    t0 = time.time(); pg.goto(url + '?fmt=land'); pg.wait_for_function('window.__ready === true || window.__failed === true', timeout=120000)
    print('load s', round(time.time() - t0, 2), 'failed', pg.evaluate('window.__failed || false'))
    print(json.dumps(pg.evaluate('window.__shards')))
    parts = pg.evaluate("(() => { const m = {}; return m; })()")
    for t in [0, 1.0, 2.2, 3.5, 4.5, 5.0, 6.0, 8.0]:
        ms = pg.evaluate("t => { const a = performance.now(); renderAt(t); const gl = document.getElementById('cv').getContext('webgl2'); gl && gl.finish && gl.finish(); return performance.now() - a; }", t)
        print(f't={t}: renderAt {ms:.1f} ms')
    b.close()
srv and srv.shutdown()
