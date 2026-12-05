#!/usr/bin/env python3
"""
Шаг 1 (новый): построение section_pages.csv из CSV-выгрузок Keyso UI.

ЗАМЕНЯЕТ старый 01_section_mapping.py, который ходил в Keyso API за sitepages.
Это было лишнее — URL ранжирования уже есть в каждом CSV из raw_keyso/
(колонка «Страница»). API больше не нужен → KEYSO_TOKEN не требуется.

Вход:
  $SECTION_OUT_DIR/raw_keyso/keyso_<domain>.csv  (10 файлов: клиент + конкуренты)
  $SECTION_OUT_DIR/project_profile.json          (берём section_url_patterns)

Выход:
  $SECTION_OUT_DIR/section_pages.csv   (domain, url, n_phrases)

Логика:
  1. Из каждого CSV вытаскиваем уникальные значения колонки «Страница»
  2. Фильтруем по url_keyword_filters из profile (латинские слаги раздела из profile)
  3. Считаем сколько раз каждый URL встречается (= по скольким запросам конкурент
     ранжируется на этой странице)
  4. Пишем плоский CSV — он дальше идёт в 18_canonicalize_urls.py
"""
import os, sys, csv, json, glob, re
from collections import Counter
from urllib.parse import urlparse

OUT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUBDIR = (os.environ.get("SECTION_OUT_DIR")
          or os.path.join(OUT_DIR, "outputs", "default"))

PROFILE = os.path.join(SUBDIR, "project_profile.json")
RAW_DIR = os.path.join(SUBDIR, "raw_keyso")
OUT_CSV = os.path.join(SUBDIR, "section_pages.csv")


def load_url_filters():
    if not os.path.exists(PROFILE):
        sys.exit(f"❌ Не найден {PROFILE}")
    with open(PROFILE, encoding="utf-8") as f:
        p = json.load(f)
    patterns = p.get("section_url_patterns", {})
    filters = patterns.get("url_keyword_filters", [])
    if not filters:
        sys.exit("❌ В profile нет section_url_patterns.url_keyword_filters — нечем фильтровать URL")
    # exclude-маски (опционально): выкинуть из карты /blog/, /news/ и т.п.
    # Решает «только коммерческая карта» БЕЗ предфильтра выгрузки в Keyso.
    excludes = patterns.get("url_exclude_filters", [])
    return [s.lower() for s in filters], [s.lower() for s in excludes]


def domain_from_filename(path):
    """Домен из имени файла: keyso_<domain>.csv | <domain>.organic.keys.<region>.csv
    | <domain>.csv (та же логика, что в 02_import_keyso_csv.py)."""
    name = os.path.basename(path)
    name = re.sub(r"\.csv$", "", name, flags=re.I)
    name = re.sub(r"\s*\(\d+\)$", "", name).strip()
    name = re.sub(r"^keyso[_-]", "", name, flags=re.I)
    name = name.split(".organic")[0].strip().lower()
    return name if re.match(r"^[a-z0-9а-яё-]+(\.[a-z0-9а-яё-]+)+$", name) else None


def main():
    if not os.path.isdir(RAW_DIR):
        sys.exit(f"❌ Нет папки {RAW_DIR}")

    filters, excludes = load_url_filters()
    print(f"URL-фильтры из profile: {filters}", file=sys.stderr)
    if excludes:
        print(f"URL-exclude из profile: {excludes}", file=sys.stderr)

    files = sorted(glob.glob(os.path.join(RAW_DIR, "*.csv")))
    if not files:
        sys.exit(f"❌ Нет CSV-файлов в {RAW_DIR}")
    print(f"Найдено CSV: {len(files)}", file=sys.stderr)

    all_rows = []
    for fp in files:
        domain = domain_from_filename(fp)
        if not domain:
            print(f"  SKIP {os.path.basename(fp)} (не распознан домен в имени)", file=sys.stderr)
            continue
        url_counter = Counter()
        with open(fp, encoding="utf-8-sig") as f:
            reader = csv.DictReader(f, delimiter=";")
            for row in reader:
                u = (row.get("Страница") or "").strip()
                if not u:
                    continue
                ul = u.lower()
                if not any(flt in ul for flt in filters):
                    continue
                if excludes and any(ex in ul for ex in excludes):
                    continue
                url_counter[u] += 1
        # топ-N по числу запросов — самые «жирные» страницы раздела
        for u, n in url_counter.most_common():
            all_rows.append({"domain": domain, "url": u, "n_phrases": n})
        print(f"  {domain}: {len(url_counter)} уникальных URL раздела", file=sys.stderr)

    with open(OUT_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["domain", "url", "n_phrases"])
        w.writeheader()
        w.writerows(all_rows)

    print(f"\n✓ {OUT_CSV}", file=sys.stderr)
    print(f"  Всего записей: {len(all_rows):,}", file=sys.stderr)
    print(f"  Доменов: {len(set(r['domain'] for r in all_rows))}", file=sys.stderr)


if __name__ == "__main__":
    main()
