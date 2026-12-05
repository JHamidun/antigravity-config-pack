"""Print the layout boxes of the neon page (world units; view A camera x 0, view B camera x DX) as JSON."""
import json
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
    js = """() => { const L = NEON_SCENE.L; const bb = t => t.bb.map(v => Math.round(v));
      return { title: L.titleBox, titleBB: bb(L.title), code: L.codeBox, codeBB: bb(L.code), frame: L.frameBox,
               neon: L.neonBox, neonBB: bb(L.neon), sub: L.subBox, subBB: bb(L.sub),
               heroBB: [L.hero.T.body.bb, L.hero.T.legs.bb, L.hero.T.scroll.bb, L.hero.spats[2].bb].map(x => x.map(v => Math.round(v))) }; }"""
    print(json.dumps(pg.evaluate(js), indent=1))
    b.close()
if srv: srv.shutdown()
