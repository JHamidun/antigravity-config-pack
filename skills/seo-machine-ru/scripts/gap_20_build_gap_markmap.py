#!/usr/bin/env python3
"""
Шаг 4 этапа 1: Генерация markmap-mind map по GAP-анализу.

Источник истины: url_canonical_map.json (только реальные URL конкурентов).
НИКАКИХ ВЫДУМАННЫХ СТРАНИЦ.

Вход:  url_canonical_map.json
Выход: pages_gap.md (вставить в https://markmap.js.org/repl)

Правила markmap:
  - title: GAP <client> · <section>
  - colorFreezeLevel: 2 (категории — разные цвета)
  - initialExpandLevel: 2 (показываем категории по умолчанию)
  - Внутри категории: сначала ✓ (есть у клиента), потом ✗ по убыванию competitors_count
  - Страница с ≥3 конкурентами выделяется ==text== и ★
  - Категории с ≥30 страниц сворачиваются (markmap: fold)
"""
import os, sys, json
from collections import defaultdict
from urllib.parse import urlparse

OUT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUBDIR = (os.environ.get("SECTION_OUT_DIR") or os.path.join(OUT_DIR, "outputs", "default"))
SRC = os.path.join(SUBDIR, "url_canonical_map.json")
PROFILE = os.path.join(SUBDIR, "project_profile.json")
OUT = os.path.join(SUBDIR, "pages_gap.md")

FOLD_THRESHOLD = 30      # сворачиваем категорию если в ней ≥30 страниц
PRIORITY_THRESHOLD = 3   # ★ для страниц с ≥3 конкурентами


def main():
    data = json.load(open(SRC, encoding="utf-8"))
    profile = json.load(open(PROFILE, encoding="utf-8"))

    client_name = profile.get("client", {}).get("name", data["client_domain"])
    section = profile.get("client", {}).get("section", "раздел")

    # Группируем по категории
    by_cat = defaultdict(list)
    for intent_id, d in data["intents"].items():
        by_cat[d["category"]].append(d)

    total = len(data["intents"])
    have = sum(1 for d in data["intents"].values() if d["client_has"])
    gap = total - have
    priority = sum(1 for d in data["intents"].values()
                   if not d["client_has"] and d["competitors_count"] >= PRIORITY_THRESHOLD)

    # Собираем markmap
    lines = []
    lines.append("---")
    lines.append(f"title: GAP {client_name} · {section}")
    lines.append("markmap:")
    lines.append("  colorFreezeLevel: 2")
    lines.append("  maxWidth: 360")
    lines.append("  initialExpandLevel: 2")
    lines.append("---")
    lines.append("")
    lines.append(f"# GAP {client_name} · {section}")
    lines.append("")
    lines.append("## 📊 Сводка")
    lines.append("")
    lines.append(f"- **{total}** страниц у конкурентов")
    lines.append(f"- ✓ **{have}** есть у клиента ({have*100//total}%)")
    lines.append(f"- ✗ **{gap}** gap")
    lines.append(f"- ★ **{priority}** страниц у {PRIORITY_THRESHOLD}+ конкурентов — критичный приоритет")
    lines.append("")

    # Категории — отсортированы по имени (01., 02., ...)
    for category in sorted(by_cat.keys()):
        items = by_cat[category]
        cat_have = sum(1 for d in items if d["client_has"])
        cat_total = len(items)

        # Маркер emoji в имени категории по покрытию
        if cat_have == cat_total:
            cat_emoji = " ✅"
        elif cat_have == 0:
            cat_emoji = " ⚠️"
        else:
            cat_emoji = ""

        # Возможно фолд
        fold_marker = " <!-- markmap: fold -->" if cat_total >= FOLD_THRESHOLD else ""

        lines.append(f"## {category} · {cat_have}/{cat_total}{cat_emoji}{fold_marker}")
        lines.append("")

        # Сортировка: сначала ✓ (есть у клиента), потом ✗ по убыванию competitors_count
        items_sorted = sorted(items, key=lambda x: (
            -int(x["client_has"]),
            -x["competitors_count"],
            x["page_title"],
        ))

        for d in items_sorted:
            title = d["page_title"]
            n = d["competitors_count"]
            if d["client_has"]:
                mark = "✓"
            elif d.get("client_type_has"):
                mark = "~"
            else:
                mark = "✗"

            if d["client_has"]:
                # Зафиксируем у клиента — strong
                line_text = f"**{title}** · {n} конк."
            elif d.get("client_type_has"):
                line_text = f"{title} · {n} (тип есть — сверить)"
            elif n >= PRIORITY_THRESHOLD:
                # Высокий приоритет
                line_text = f"==**{title}**== · {n} ★"
            else:
                line_text = f"{title} · {n}"

            lines.append(f"- {mark} {line_text}")
        lines.append("")

    # Записываем
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

    print(f"=== Markmap собран ===", file=sys.stderr)
    print(f"  Категорий: {len(by_cat)}", file=sys.stderr)
    print(f"  Страниц всего: {total}", file=sys.stderr)
    print(f"  Есть у клиента: {have} ({have*100//total}%)", file=sys.stderr)
    print(f"  GAP: {gap}", file=sys.stderr)
    print(f"  Высокоприоритетных (≥{PRIORITY_THRESHOLD} конк.): {priority}", file=sys.stderr)
    print(f"\n  → {OUT}", file=sys.stderr)
    print(f"\n💡 Вставь содержимое {os.path.basename(OUT)} в https://markmap.js.org/repl",
          file=sys.stderr)


if __name__ == "__main__":
    main()
