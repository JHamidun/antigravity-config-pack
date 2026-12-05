#!/usr/bin/env python3
"""
Отчёт по разделам конкурентов. НИША-НЕЗАВИСИМО: маппинг URL → раздел живёт
в $CTM_OUT_DIR/section_schema.json (строит Claude под ПРОЕКТ).

Вход:  pages.csv, queries.csv (из 01_import.py), section_schema.json
Выход: sections_compare.xlsx (Сводная · Топ-страницы · Полнота) + summary.md

section_schema.json:
  {"project": "...", "sections": [
      {"pattern": "vann|bath", "name": "Ванны"},          # regex по url (домен+путь, lower)
      {"pattern": "/blog/|/articles/|/news/", "name": "Блог"}
  ]}
Порядок важен — первое совпадение выигрывает. URL без совпадений →
раздел «~ авто · /<первый-сегмент>/» (список печатается — дописать правила).
"""
import os, sys, csv, json, re
from collections import defaultdict
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment

SUBDIR = os.environ.get("CTM_OUT_DIR") or sys.exit("❌ Нет $CTM_OUT_DIR")
TOP_PAGES_N = int(os.environ.get("CTM_TOP_PAGES", "10"))

BOLD = Font(bold=True)
HDR_FILL = PatternFill("solid", start_color="DDEBF7")
LEAD_FILL = PatternFill("solid", start_color="C6EFCE")
GAP_FILL = PatternFill("solid", start_color="FFC7CE")


def load_schema():
    p = os.path.join(SUBDIR, "section_schema.json")
    if not os.path.exists(p):
        print("⚠ Нет section_schema.json — все разделы будут «~ авто · …» "
              "(по первому сегменту URL)", file=sys.stderr)
        return []
    data = json.load(open(p, encoding="utf-8"))
    rules = []
    for i, r in enumerate(data.get("sections", [])):
        if not r.get("pattern") or not r.get("name"):
            sys.exit(f"❌ section_schema.json: правило #{i} без pattern/name: {r}")
        try:
            rules.append((re.compile(r["pattern"], re.IGNORECASE), r["name"]))
        except re.error as e:
            sys.exit(f"❌ битый regex #{i} ({r['pattern']}): {e}")
    print(f"section_schema.json: правил {len(rules)}", file=sys.stderr)
    return rules


def section_of(url, rules):
    for rx, name in rules:
        if rx.search(url):
            return name
    parts = url.split("/", 2)
    seg = parts[1] if len(parts) > 1 and parts[1] else "корень"
    return f"~ авто · /{seg}/"


def read_csv(name):
    with open(os.path.join(SUBDIR, name), encoding="utf-8") as f:
        return list(csv.DictReader(f))


def slug_of(url):
    segs = [s for s in url.rstrip("/").split("/")[1:] if s]
    return segs[-1] if segs else "корень"


def main():
    rules = load_schema()
    pages = read_csv("pages.csv")
    queries = read_csv("queries.csv")

    # (section, domain) → метрики
    S = defaultdict(lambda: {"urls": set(), "g": 0.0, "y": 0.0,
                             "buckets": [0, 0, 0, 0], "pages": {}})
    dom_total = defaultdict(float)
    for r in pages:
        url, dom = r["url"], r["domain"]
        sec = section_of(url, rules)
        traf = float(r["traffic"] or 0)
        d = S[(sec, dom)]
        d["urls"].add(url)
        d[("g" if r["engine"] == "google" else "y")] += traf
        p = d["pages"].setdefault(url, {"g": 0.0, "y": 0.0, "n": 0, "pos": []})
        p[("g" if r["engine"] == "google" else "y")] += traf
        p["n"] += int(r["queries_n"] or 0)
        if r["avg_position"]:
            p["pos"].append(float(r["avg_position"]))
        dom_total[dom] += traf
    for r in queries:
        sec = section_of(r["url"], rules)
        pos = int(float(r["position"]))
        b = 0 if pos == 1 else 1 if pos <= 3 else 2 if pos <= 10 else 3
        S[(sec, dom := r["domain"])]["buckets"][b] += 1

    sections = defaultdict(list)   # sec → [(dom, метрики)]
    for (sec, dom), d in S.items():
        sections[sec].append((dom, d))
    sec_order = sorted(sections, key=lambda s: -sum(x["g"] + x["y"] for _, x in sections[s]))
    auto = [s for s in sec_order if s.startswith("~ авто")]
    if auto:
        print(f"\n⚠ Разделы «~ авто» ({len(auto)}) — допиши правила в "
              f"section_schema.json и перезапусти:", file=sys.stderr)
        for s in auto[:30]:
            print(f"   {s}", file=sys.stderr)

    wb = Workbook()

    # ── Лист 1: Сводная ──
    ws = wb.active; ws.title = "Сводная"
    hdr = ["Раздел", "Конкурент", "Страниц", "Google", "Яндекс", "Всего",
           "Доля домена", "Ср./стр.", "ТОП1", "ТОП2-3", "ТОП4-10", "ТОП11-30", "Лидер"]
    ws.append(hdr)
    leaders = {}
    for sec in sec_order:
        rows = sorted(sections[sec], key=lambda x: -(x[1]["g"] + x[1]["y"]))
        leaders[sec] = rows[0][0]
        for dom, d in rows:
            tot = d["g"] + d["y"]
            n = len(d["urls"])
            ws.append([sec, dom, n, round(d["g"]), round(d["y"]), round(tot),
                       f"{tot / dom_total[dom] * 100:.0f}%" if dom_total[dom] else "",
                       round(tot / n) if n else 0, *d["buckets"],
                       "🏆" if dom == rows[0][0] else ""])
            if dom == rows[0][0]:
                for c in ws[ws.max_row]:
                    c.fill = LEAD_FILL

    # ── Лист 2: Топ-страницы ──
    ws2 = wb.create_sheet("Топ-страницы")
    ws2.append(["Раздел", "Конкурент", "URL", "Google", "Яндекс", "Запросов", "Ср. позиция"])
    for sec in sec_order:
        for dom, d in sorted(sections[sec], key=lambda x: -(x[1]["g"] + x[1]["y"])):
            top = sorted(d["pages"].items(), key=lambda kv: -(kv[1]["g"] + kv[1]["y"]))
            for url, p in top[:TOP_PAGES_N]:
                avg = round(sum(p["pos"]) / len(p["pos"]), 1) if p["pos"] else ""
                ws2.append([sec, dom, url, round(p["g"]), round(p["y"]), p["n"], avg])

    # ── Лист 3: Полнота (слаги внутри раздела × конкуренты) ──
    ws3 = wb.create_sheet("Полнота")
    all_doms = sorted(dom_total)
    ws3.append(["Раздел", "Подстраница (slug)", *all_doms, "Есть у"])
    for sec in sec_order:
        if sec.startswith("~ авто"):
            continue
        slug_doms = defaultdict(set)
        for dom, d in sections[sec]:
            for url in d["urls"]:
                slug_doms[slug_of(url)].add(dom)
        rows = [(sl, ds) for sl, ds in slug_doms.items() if len(ds) >= 2]
        for sl, ds in sorted(rows, key=lambda x: -len(x[1]))[:40]:
            cells = ["✔" if dm in ds else "✖" for dm in all_doms]
            ws3.append([sec, sl, *cells, len(ds)])
            for j, v in enumerate(cells, start=3):
                if v == "✖":
                    ws3.cell(ws3.max_row, j).fill = GAP_FILL

    for w in (ws, ws2, ws3):
        for c in w[1]:
            c.font = BOLD; c.fill = HDR_FILL; c.alignment = Alignment(horizontal="center")
        w.freeze_panes = "A2"
        for col in w.columns:
            width = max(len(str(c.value or "")) for c in col[:200]) + 2
            w.column_dimensions[col[0].column_letter].width = min(width, 55)
    out_x = os.path.join(SUBDIR, "sections_compare.xlsx")
    wb.save(out_x)

    # ── summary.md ──
    lines = ["# Разделы конкурентов — сводка\n"]
    lines.append("## Специализация доменов (топ-3 раздела по доле трафика)\n")
    for dom in all_doms:
        parts = sorted(((s, d["g"] + d["y"]) for s in sec_order
                        for dm, d in sections[s] if dm == dom), key=lambda x: -x[1])[:3]
        tops = " · ".join(f"{s} {t / dom_total[dom] * 100:.0f}%" for s, t in parts if dom_total[dom])
        lines.append(f"- **{dom}** ({round(dom_total[dom])}): {tops}")
    lines.append("\n---\n")
    for sec in sec_order:
        if sec.startswith("~ авто"):
            continue
        rows = sorted(sections[sec], key=lambda x: -(x[1]["g"] + x[1]["y"]))
        lines.append(f"## {sec}\n")
        lines.append("| Конкурент | Страниц | Google | Яндекс | ТОП1-3 | ТОП4-10 |")
        lines.append("|---|---|---|---|---|---|")
        for dom, d in rows:
            b = d["buckets"]
            lead = " 🏆" if dom == rows[0][0] else ""
            lines.append(f"| {dom}{lead} | {len(d['urls'])} | {round(d['g'])} | "
                         f"{round(d['y'])} | {b[0] + b[1]} | {b[2]} |")
        dom, d = rows[0]
        n = len(d["urls"]); tot = d["g"] + d["y"]
        lines.append(f"\n**Референс: {dom}** — {n} стр., ≈{round(tot)} трафика "
                     f"(ср. {round(tot / n) if n else 0}/стр.), "
                     f"ТОП1-3: {d['buckets'][0] + d['buckets'][1]} запросов\n")
    out_md = os.path.join(SUBDIR, "summary.md")
    open(out_md, "w", encoding="utf-8").write("\n".join(lines))

    print(f"\n✓ {out_x}\n✓ {out_md}", file=sys.stderr)


if __name__ == "__main__":
    main()
