#!/usr/bin/env python3
"""
Единый XLSX-лист со списком всех страниц раздела на основе РЕАЛЬНЫХ URL конкурентов.
"""
import os, sys, json
from collections import defaultdict
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter

OUT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUBDIR = (os.environ.get("SECTION_OUT_DIR") or os.path.join(OUT_DIR, "outputs", "default"))
SRC = os.path.join(SUBDIR, "url_canonical_map.json")
OUT = os.path.join(SUBDIR, "pages_coverage.xlsx")


def main():
    data = json.load(open(SRC, encoding="utf-8"))
    intents = data["intents"]
    client_domain = data["client_domain"]

    # Все домены кроме клиента (для колонок)
    all_domains = set()
    for d in intents.values():
        all_domains.update(d["pages_by_domain"].keys())
    competitor_domains = sorted(d for d in all_domains if d != client_domain)

    # Группируем по category
    by_cat = defaultdict(list)
    for intent_id, d in intents.items():
        by_cat[d["category"]].append((intent_id, d))

    wb = Workbook()
    ws = wb.active
    ws.title = "Страницы (покрытие)"

    headers = ["#", "Категория", "Название страницы",
               "Клиент", "Конк.", f"URL у клиента ({client_domain})"]
    for d in competitor_domains:
        headers.append(d)
    ws.append(headers)
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="000000")
        cell.alignment = Alignment(horizontal="center", wrap_text=True, vertical="center")
    ws.row_dimensions[1].height = 35

    fill_cat = PatternFill("solid", fgColor="305496")
    fill_commerce = PatternFill("solid", fgColor="E2EFDA")
    fill_info = PatternFill("solid", fgColor="DEEBF7")
    fill_has = PatternFill("solid", fgColor="C6EFCE")
    fill_gap = PatternFill("solid", fgColor="FFC7CE")
    fill_type = PatternFill("solid", fgColor="FFEB9C")   # «~ тип есть»

    MAX_URLS_CELL = 3  # страховка от URL-простыней в ячейке

    def cell_urls(urls):
        if len(urls) <= MAX_URLS_CELL:
            return "\n".join(urls)
        return "\n".join(urls[:MAX_URLS_CELL]) + f"\n… ещё {len(urls) - MAX_URLS_CELL}"

    n = 0
    for category in sorted(by_cat.keys()):
        # Заголовок-категория
        ws.append([f"━━━ {category} ━━━"])
        for cell in ws[ws.max_row]:
            cell.fill = fill_cat
            cell.font = Font(bold=True, color="FFFFFF", size=12)
        ws.merge_cells(start_row=ws.max_row, start_column=1,
                       end_row=ws.max_row, end_column=len(headers))

        # Сортируем внутри категории: сначала где есть клиент, потом по числу конкурентов
        items = sorted(by_cat[category],
                       key=lambda x: (-int(x[1]["client_has"]),
                                       -x[1]["competitors_count"]))

        for intent_id, d in items:
            n += 1
            client_urls = d["pages_by_domain"].get(client_domain, [])
            if d["client_has"]:
                status = "✓"
            elif d.get("client_type_has"):
                status = "~ тип есть"
            else:
                status = "✗ gap"
            row = [
                n,
                d["category"],
                d["page_title"],
                status,
                d["competitors_count"],
                cell_urls(client_urls),
            ]
            for dom in competitor_domains:
                urls = d["pages_by_domain"].get(dom, [])
                row.append(cell_urls(urls))
            ws.append(row)

            # Цвета
            base_fill = fill_commerce if d["type"] == "commerce" else fill_info
            for col_i in range(1, len(headers) + 1):
                ws.cell(row=ws.max_row, column=col_i).fill = base_fill
                ws.cell(row=ws.max_row, column=col_i).alignment = Alignment(
                    wrap_text=True, vertical="top")

            # Подсветка ячейки клиента
            client_cell = ws.cell(row=ws.max_row, column=4)
            if d["client_has"]:
                client_cell.fill = fill_has
                client_cell.font = Font(bold=True, color="375623")
            elif d.get("client_type_has"):
                client_cell.fill = fill_type
                client_cell.font = Font(bold=True, color="9C6500")
            else:
                client_cell.fill = fill_gap
                client_cell.font = Font(bold=True, color="9C0006")

    widths = [5, 28, 55, 12, 8, 50]
    for d in competitor_domains:
        widths.append(45)
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w

    ws.freeze_panes = "D2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{ws.max_row}"

    # --- Лист «Сводка»: категории одним экраном (для отчёта/слайда) ---
    sw = wb.create_sheet("Сводка")
    sw.append(["Категория", "Страниц у конкурентов", "Есть у клиента (✓)",
               "~ тип есть", "GAP"])
    for cell in sw[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="000000")
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    tt = th = ty = tg = 0
    for category in sorted(by_cat.keys()):
        items = by_cat[category]
        t = len(items)
        h = sum(1 for _, d in items if d["client_has"])
        y = sum(1 for _, d in items if not d["client_has"] and d.get("client_type_has"))
        g = t - h - y
        sw.append([category, t, h, y, g])
        tt += t; th += h; ty += y; tg += g
        row = sw[sw.max_row]
        if h: row[2].fill = fill_has
        if y: row[3].fill = fill_type
        if g: row[4].fill = fill_gap
    sw.append(["ИТОГО", tt, th, ty, tg])
    for c in sw[sw.max_row]:
        c.font = Font(bold=True)
    for col, w in zip("ABCDE", [40, 22, 18, 12, 10]):
        sw.column_dimensions[col].width = w

    wb.save(OUT)

    # Сводка
    total = len(intents)
    have = sum(1 for d in intents.values() if d["client_has"])
    type_has = sum(1 for d in intents.values() if not d["client_has"]
                   and d.get("client_type_has"))
    gap = sum(1 for d in intents.values() if not d["client_has"]
              and d["competitors_count"] >= 1)
    only_one_competitor = sum(1 for d in intents.values() if not d["client_has"]
                              and d["competitors_count"] == 1)
    many_competitors = sum(1 for d in intents.values() if not d["client_has"]
                           and d["competitors_count"] >= 3)

    print(f"=== Итог ===", file=sys.stderr)
    print(f"  Всего страниц (интентов): {total}", file=sys.stderr)
    print(f"  Есть у клиента:            {have} ({have*100//total}%)", file=sys.stderr)
    print(f"  «~ тип есть» (сверить):    {type_has}", file=sys.stderr)
    print(f"  GAP (≥1 конкурент):       {gap}", file=sys.stderr)
    print(f"    из них только 1 конк.:  {only_one_competitor}", file=sys.stderr)
    print(f"    у 3+ конкурентов:       {many_competitors}  ← приоритет", file=sys.stderr)
    print(f"\n  → {OUT}  ({os.path.getsize(OUT)//1024} КБ)", file=sys.stderr)


if __name__ == "__main__":
    main()
