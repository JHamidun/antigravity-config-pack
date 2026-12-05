"""Cost of one frame of the neon page by stage (one page, GPU flags): full renderAt with new 2D layers, renderAt with the
layers cached (GL passes only), toDataURL JPEG 0.95. gl.finish() makes the GPU time visible to the clock.

    python render/bench.py [n]
"""
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pagekit import page_url  # noqa: E402

n = int(sys.argv[1]) if len(sys.argv) > 1 else 24
url, args, srv = page_url('neon/index.html')
JS = """(n) => {
  const cv = document.getElementById('cv'); const gl = cv.getContext('webgl2');
  const ts = []; for (let i = 0; i < n; i++) ts.push((30 + i * 3) / 12);           // distinct drawings 2.5 s .. 8.4 s
  const res = { full: [], cached: [], jpeg: [] };
  for (const t of ts) {
    let a = performance.now(); renderAt(t); gl.finish(); res.full.push(performance.now() - a);
    a = performance.now(); renderAt(t); gl.finish(); res.cached.push(performance.now() - a);
    a = performance.now(); cv.toDataURL('image/jpeg', 0.95); res.jpeg.push(performance.now() - a);
  }
  const med = v => v.slice().sort((x, y) => x - y)[v.length >> 1];
  return { full: med(res.full), cached: med(res.cached), jpeg: med(res.jpeg), max_full: Math.max(...res.full) };
}"""
with sync_playwright() as pw:
    b = pw.chromium.launch(args=args)
    pg = b.new_page(viewport={'width': 1920, 'height': 1080})
    pg.goto(url + '?fmt=land')
    pg.wait_for_function('window.__ready === true || window.__failed === true', timeout=60000)
    r = pg.evaluate(JS, n)
    print(f"median over {n} drawings: renderAt with new layers {r['full']:.1f} ms (max {r['max_full']:.0f}), "
          f"GL passes only (layers cached) {r['cached']:.1f} ms, toDataURL JPEG {r['jpeg']:.1f} ms")
    b.close()
if srv:
    srv.shutdown()
