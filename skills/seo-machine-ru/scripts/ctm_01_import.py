#!/usr/bin/env python3
"""
Импорт выгрузок в единый вид. НИША-НЕЗАВИСИМО.

Вход:  $CTM_OUT_DIR/raw/*.csv — любые имена, тип определяется по колонкам:
  - Keys.so «Запросы сайта» (;-sep, utf-8-sig): Запрос; Страница; Позиция;
    Точная частотность [+ Базовая] → engine=yandex
    Трафик запроса = частотность × CTR(позиция), позиции >30 отбрасываются.
  - Ahrefs Organic keywords (utf-16, tab): Keyword, Volume, Organic traffic,
    Current position, Current URL → engine=google
    Трафик запроса = Organic traffic (оценка Ahrefs), fallback Volume×CTR.
  - Ahrefs Top pages (utf-16, tab): URL, Traffic [, Keywords] → engine=google,
    трафик страницы напрямую, позиций нет (в распределение не попадает).

CTR: $CTM_OUT_DIR/ctr_table.json если есть, иначе scripts/ctr_default.json.
Частотность Яндекса: «Точная частотность», fallback «Базовая» (CTM_FREQ_COL
переопределяет имя колонки).

Выход:
  queries.csv  (domain, engine, url, query, volume, position, traffic)
  pages.csv    (domain, engine, url, traffic, queries_n, avg_position)
  + печать топ первых сегментов пути (сырьё для section_schema.json)
"""
import os, sys, csv, json, glob, re
from collections import defaultdict
from urllib.parse import urlparse, unquote

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SUBDIR = os.environ.get("CTM_OUT_DIR") or sys.exit("❌ Нет $CTM_OUT_DIR")
RAW = os.path.join(SUBDIR, "raw")
MAX_POS = int(os.environ.get("CTM_MAX_POS", "30"))


def load_ctr():
    for p in (os.path.join(SUBDIR, "ctr_table.json"),
              os.path.join(SCRIPT_DIR, "ctr_default.json")):
        if os.path.exists(p):
            d = json.load(open(p, encoding="utf-8"))
            ctr = {int(k): float(v) for k, v in d.items() if not k.startswith("_")}
            print(f"CTR: {os.path.basename(p)} ({len(ctr)} позиций)", file=sys.stderr)
            return ctr
    sys.exit("❌ Нет CTR-таблицы")


def read_rows(path):
    raw = open(path, "rb").read()
    enc = "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    text = raw.decode(enc, errors="replace")
    first = text.split("\n", 1)[0]
    delim = max([";", "\t", ","], key=first.count)
    return list(csv.DictReader(text.splitlines(), delimiter=delim))


def norm_domain(url):
    host = urlparse(url if "://" in url else "https://" + url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def norm_url(url):
    u = urlparse(url if "://" in url else "https://" + url)
    path = unquote(u.path) or "/"
    if not path.endswith("/"):
        path += "/"
    return norm_domain(url) + path.lower()


def fnum(v):
    v = re.sub(r"[^\d.\-]", "", str(v or ""))
    try:
        return float(v)
    except ValueError:
        return 0.0


def detect(cols):
    s = set(c.strip() for c in cols if c)
    if "Запрос" in s and "Страница" in s:
        return "keyso"
    if "Keyword" in s and "Current URL" in s:
        return "ahrefs_keys"
    if "URL" in s and "Traffic" in s:
        return "ahrefs_pages"
    return None


def main():
    ctr = load_ctr()
    files = sorted(glob.glob(os.path.join(RAW, "*.csv")))
    if not files:
        sys.exit(f"❌ Нет CSV в {RAW}")

    queries, page_only = [], []   # page_only: (domain, url, traffic, n_kw)
    freq_pref = os.environ.get("CTM_FREQ_COL", "Точная частотность")

    for path in files:
        rows = read_rows(path)
        if not rows:
            print(f"⚠ пустой: {os.path.basename(path)}", file=sys.stderr); continue
        kind = detect(rows[0].keys())
        if not kind:
            print(f"⚠ неизвестный формат, пропуск: {os.path.basename(path)}\n"
                  f"  колонки: {list(rows[0].keys())[:8]}", file=sys.stderr)
            continue
        n = 0
        for r in rows:
            r = {(k or "").strip(): (v or "").strip().strip('"') for k, v in r.items()}
            if kind == "keyso":
                url = r.get("Страница", "")
                pos = int(fnum(r.get("Позиция")))
                if not url or pos < 1 or pos > MAX_POS:
                    continue
                vol = fnum(r.get(freq_pref)) or fnum(r.get("Базовая частотность"))
                queries.append((norm_domain(url), "yandex", norm_url(url),
                                r.get("Запрос", ""), vol, pos, vol * ctr.get(pos, 0)))
            elif kind == "ahrefs_keys":
                url = r.get("Current URL", "")
                pos = int(fnum(r.get("Current position")))
                if not url or pos < 1 or pos > MAX_POS:
                    continue
                vol = fnum(r.get("Volume"))
                traf = fnum(r.get("Organic traffic")) or vol * ctr.get(pos, 0)
                queries.append((norm_domain(url), "google", norm_url(url),
                                r.get("Keyword", ""), vol, pos, traf))
            else:  # ahrefs_pages
                url = r.get("URL", "")
                if not url:
                    continue
                page_only.append((norm_domain(url), norm_url(url),
                                  fnum(r.get("Traffic")), int(fnum(r.get("Keywords")))))
            n += 1
        print(f"  {os.path.basename(path)}: {kind}, строк принято: {n}", file=sys.stderr)

    with open(os.path.join(SUBDIR, "queries.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["domain", "engine", "url", "query", "volume", "position", "traffic"])
        w.writerows(queries)

    # pages: агрегация запросов + страницы из top-pages
    agg = defaultdict(lambda: [0.0, 0, 0.0])  # (dom,eng,url) → [traffic, n, pos_sum]
    for dom, eng, url, _q, _v, pos, traf in queries:
        a = agg[(dom, eng, url)]
        a[0] += traf; a[1] += 1; a[2] += pos
    for dom, url, traf, n_kw in page_only:
        key = (dom, "google", url)
        if key in agg:                      # organic-keywords уже покрыл страницу
            agg[key][0] = max(agg[key][0], traf)
        else:
            agg[key] = [traf, n_kw, 0.0]
    with open(os.path.join(SUBDIR, "pages.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["domain", "engine", "url", "traffic", "queries_n", "avg_position"])
        for (dom, eng, url), (traf, n, pos_sum) in sorted(agg.items()):
            avg = round(pos_sum / n, 1) if pos_sum and n else ""
            w.writerow([dom, eng, url, round(traf, 1), n, avg])

    doms = sorted({k[0] for k in agg})
    print(f"\n✓ queries.csv: {len(queries)} строк · pages.csv: {len(agg)} страниц"
          f"\n  Домены ({len(doms)}): {', '.join(doms)}", file=sys.stderr)

    # сырьё для схемы: первые сегменты пути по всем доменам
    seg = defaultdict(lambda: [0, 0.0, set()])
    for (dom, eng, url), (traf, n, _p) in agg.items():
        parts = url.split("/", 2)
        s = "/" + (parts[1] if len(parts) > 1 and parts[1] else "") + "/"
        a = seg[s]; a[0] += 1; a[1] += traf; a[2].add(dom)
    print("\nТоп-40 первых сегментов URL (страниц · трафик · доменов) — сырьё "
          "для section_schema.json:", file=sys.stderr)
    for s, (n, traf, ds) in sorted(seg.items(), key=lambda x: -x[1][1])[:40]:
        print(f"  {s:<40} {n:>5} · {int(traf):>8} · {len(ds)}", file=sys.stderr)


if __name__ == "__main__":
    main()
