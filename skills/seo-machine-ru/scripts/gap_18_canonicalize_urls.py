#!/usr/bin/env python3
"""
Канонизация РЕАЛЬНЫХ URL раздела (из section_pages.csv) в интенты.

НИША-НЕЗАВИСИМЫЙ движок. Правила классификации НЕ зашиты в код —
читаются из $SECTION_OUT_DIR/niche_schema.json (строит Claude под проект,
см. references/TRACK_A_PAGES.md). Без схемы работает auto-режим:
группировка по slug (последний сегмент URL) — грубее, но честно.

Вход:
  section_pages.csv      (domain, url, n_phrases)  ← из 01_
  project_profile.json   (client.url)
  niche_schema.json      (опционально; правила канонизации под нишу проекта)
  client_pages.csv       (опционально; URL клиента, если по клиенту НЕТ
                          Keyso CSV — Claude строит из структуры сайта)

Выход:
  url_canonical_map.json (intents → pages_by_domain, client_has, ...)

Без выдумок — только то что реально есть у конкурентов / клиента.
"""
import os, sys, csv, json, re
from collections import defaultdict
from urllib.parse import urlparse

OUT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUBDIR = (os.environ.get("SECTION_OUT_DIR") or os.path.join(OUT_DIR, "outputs", "default"))
SRC = os.path.join(SUBDIR, "section_pages.csv")
PROFILE = os.path.join(SUBDIR, "project_profile.json")
SCHEMA = os.path.join(SUBDIR, "niche_schema.json")
CLIENT_PAGES = os.path.join(SUBDIR, "client_pages.csv")
TITLE_OVERRIDES = os.path.join(SUBDIR, "title_overrides.json")
OUT_JSON = os.path.join(SUBDIR, "url_canonical_map.json")

AUTO_TYPE, AUTO_FUNNEL = "?", "—"


def load_rules():
    """Правила из niche_schema.json: [{pattern, intent_id, category,
    page_title, type, funnel, expand}]. Первое совпадение выигрывает.

    expand: true — правило-«сетка» (гео, коды ошибок, модели): каждый URL
    становится ОТДЕЛЬНОЙ строкой-интентом по своему слагу, а не склеивается
    в один интент с простынёй URL."""
    if not os.path.exists(SCHEMA):
        print("⚠ Нет niche_schema.json — auto-режим (группировка по slug).\n"
              "  Для качественной карты Claude должен построить схему под нишу\n"
              "  проекта (references/TRACK_A_PAGES.md).", file=sys.stderr)
        return [], {}
    data = json.load(open(SCHEMA, encoding="utf-8"))
    rules = []
    for i, r in enumerate(data.get("rules", [])):
        missing = [k for k in ("pattern", "intent_id", "category", "page_title") if not r.get(k)]
        if missing:
            sys.exit(f"❌ niche_schema.json: правило #{i} без полей {missing}: {r}")
        try:
            rx = re.compile(r["pattern"], re.IGNORECASE)
        except re.error as e:
            sys.exit(f"❌ niche_schema.json: битый regex в правиле #{i} ({r['pattern']}): {e}")
        rules.append((rx, r["intent_id"], r["category"], r["page_title"],
                      r.get("type", AUTO_TYPE), r.get("funnel", AUTO_FUNNEL),
                      bool(r.get("expand", False)), i))
    print(f"niche_schema.json: ниша «{data.get('niche', '?')}», правил: {len(rules)}",
          file=sys.stderr)
    return rules, data


# --- Транслитерация слагов в читаемую кириллицу (для авто-названий) ---
# Порядок важен: сначала окончания-глаголы, потом длинные сочетания, потом буквы.
_TR_ENDINGS = [  # частые русские окончания, которые посимвольно не восстановишь
    ("yaetsya", "яется"), ("yaetsia", "яется"), ("yaetcia", "яется"),
    ("aetsya", "ается"), ("aetsia", "ается"), ("aetcia", "ается"),
    ("etsya", "ется"), ("etsia", "ется"), ("etcia", "ется"),
    ("itsya", "ится"), ("itsia", "ится"), ("itcia", "ится"),
    ("tsya", "тся"), ("tsia", "тся"), ("tcia", "тся"),
    ("ogo", "ого"), ("ego", "его"),
]
_TR_MULTI = [("shch", "щ"), ("sch", "щ"), ("zh", "ж"), ("kh", "х"),
             ("aln", "альн"), ("eln", "ельн"), ("iln", "ильн"),  # стиральный/отдельный/сильный
             ("ts", "ц"), ("ch", "ч"), ("sh", "ш"),
             ("yu", "ю"), ("ya", "я"), ("yo", "ё"), ("ye", "е"), ("ph", "ф"),
             ("iy", "ий"), ("yy", "ый"), ("yj", "ый"), ("ij", "ий"),
             ("oj", "ой"), ("oy", "ой"), ("oi", "ой"),
             ("ej", "ей"), ("ei", "ей"), ("ai", "ай")]
_TR_ONE = {"a": "а", "b": "б", "c": "ц", "d": "д", "e": "е", "f": "ф", "g": "г",
           "h": "х", "i": "и", "j": "й", "k": "к", "l": "л", "m": "м", "n": "н",
           "o": "о", "p": "п", "r": "р", "s": "с", "t": "т", "u": "у", "v": "в",
           "w": "в", "x": "кс", "y": "ы", "z": "з", "'": "ь", "`": "ь", "q": "к"}
# после «как …» конечное слово на согласный t — инфинитив: удлинить, достать
_INF_AFTER = {"kak", "как"}


def _tr_word(w):
    for a, b in _TR_ENDINGS:
        if w.endswith(a):
            w = w[: -len(a)] + b
            break
    for a, b in _TR_MULTI:
        w = w.replace(a, b)
    return "".join(_TR_ONE.get(ch, ch) for ch in w)


def translit_ru(slug):
    """латинский-slug → «Читаемое кириллицей». Слаги с цифрами/кодами
    (модели, коды ошибок) не переводим — оставляем как есть в верхнем регистре.
    Это ЧЕРНОВИК названия: кривые случаи Claude правит через title_overrides.json."""
    if not slug:
        return "(корень раздела)"
    s = slug.replace("-", " ").replace("_", " ").strip()
    if re.search(r"\d", s):          # код/модель — не коверкаем
        return s.upper()
    words = s.lower().split()
    out = []
    for i, w in enumerate(words):
        t = _tr_word(w)
        # «как удлинит …» → «как удлинить …»
        if i > 0 and words[i - 1] in _INF_AFTER and t.endswith("т"):
            t += "ь"
        out.append(t)
    res = " ".join(out).strip()
    return res.capitalize() if res else slug


def norm_slug(seg):
    s = seg.lower()
    s = re.sub(r"\.(html?|php|aspx?)$", "", s)
    s = s.replace("_", "-")
    return re.sub(r"-{2,}", "-", s).strip("-")


def slug_parts(url_path):
    path = url_path.split("?")[0].split("#")[0].rstrip("/")
    segs = [s for s in path.split("/") if s]
    last = norm_slug(segs[-1]) if segs else ""
    parent = norm_slug(segs[-2]) if len(segs) >= 2 else ""
    return last, parent


def prettify(slug):
    return slug.replace("-", " ").strip().capitalize() if slug else "(корень раздела)"


def classify_url(url_path, rules):
    """Правила niche_schema: 1) последний сегмент, 2) два последних, 3) весь URL.
    Первое совпадение выигрывает. Нет совпадения → None (уйдёт в auto-slug)."""
    path = url_path.rstrip("/")
    last_seg = "/" + path.rsplit("/", 1)[-1] if "/" in path else path
    last_two = "/" + "/".join(path.rsplit("/", 2)[-2:]) if path.count("/") >= 2 else path
    for target in (last_seg, last_two, url_path):
        for rx, intent_id, category, page_title, page_type, funnel, expand, ridx in rules:
            if rx.search(target):
                return (intent_id, category, page_title, page_type, funnel, expand, ridx)
    return None


def load_client_pages(client_domain, url_filters, url_excludes):
    """client_pages.csv — URL клиента из структуры сайта (когда нет Keyso CSV).
    Формат свободный: берём из каждой строки первое поле, похожее на URL/путь.
    Фильтруем теми же url_keyword_filters / url_exclude_filters, что и конкурентов."""
    if not os.path.exists(CLIENT_PAGES):
        return []
    rows, dropped = [], 0
    with open(CLIENT_PAGES, encoding="utf-8-sig") as f:
        sample = f.read(4096); f.seek(0)
        delim = ";" if sample.count(";") > sample.count(",") else ","
        for raw in csv.reader(f, delimiter=delim):
            cell = next((c.strip() for c in raw
                         if c.strip().startswith(("http://", "https://", "/"))), "")
            if not cell:
                continue
            path = urlparse(cell).path if cell.startswith("http") else cell
            if not path or path == "/":
                continue
            pl = path.lower()
            if url_filters and not any(flt in pl for flt in url_filters):
                dropped += 1
                continue
            if url_excludes and any(ex in pl for ex in url_excludes):
                dropped += 1
                continue
            rows.append({"domain": client_domain, "url": path, "n_phrases": 0})
    print(f"client_pages.csv: {len(rows)} URL клиента (отфильтровано вне раздела: {dropped})",
          file=sys.stderr)
    return rows


def main():
    profile = json.load(open(PROFILE, encoding="utf-8"))
    client_domain = urlparse(profile["client"]["url"]).netloc
    sp = profile.get("section_url_patterns", {})
    url_filters = [s.lower() for s in sp.get("url_keyword_filters", [])]
    url_excludes = [s.lower() for s in sp.get("url_exclude_filters", [])]
    rules, schema = load_rules()

    # Ручная вычитка названий: {slug: "Правильное русское название"}.
    # Строит Claude после первого прогона по чек-принту кривых названий.
    overrides = {}
    if os.path.exists(TITLE_OVERRIDES):
        overrides = json.load(open(TITLE_OVERRIDES, encoding="utf-8"))
        print(f"title_overrides.json: {len(overrides)} названий-переопределений",
              file=sys.stderr)

    print(f"Читаю {SRC}...", file=sys.stderr)
    rows = list(csv.DictReader(open(SRC, encoding="utf-8")))
    print(f"  страниц: {len(rows):,}", file=sys.stderr)

    # Клиент без Keyso CSV → страницы из структуры сайта (client_pages.csv)
    seen = {(r["domain"], r["url"]) for r in rows}
    for r in load_client_pages(client_domain, url_filters, url_excludes):
        if (r["domain"], r["url"]) not in seen:
            rows.append(r); seen.add((r["domain"], r["url"]))

    if not any(r["domain"] == client_domain for r in rows):
        print(f"⚠ Ни одного URL клиента ({client_domain}) — вся карта будет gap.\n"
              f"  Если по клиенту нет Keyso CSV, построй client_pages.csv из структуры сайта.",
              file=sys.stderr)

    # Классификация: правила схемы → иначе auto-slug
    by_intent = defaultdict(lambda: {
        "category": "", "page_title": "", "type": "", "funnel": "",
        "pages_by_domain": {},
    })
    n_rule, n_auto = 0, 0
    auto_slugs = defaultdict(set)
    rule_hits = defaultdict(int)          # intent_id правила → сколько URL съел
    for r in rows:
        url, domain = r["url"], r["domain"]
        hit = classify_url(url, rules) if rules else None
        if hit:
            intent_id, category, page_title, page_type, funnel, expand, ridx = hit
            rule_hits[(ridx, intent_id)] += 1
            if expand:
                # правило-«сетка»: каждый URL — своя строка по слагу
                last, _parent = slug_parts(url)
                intent_id = f"{intent_id}:{last or 'root'}"
                page_title = overrides.get(last) or f"{page_title}: {translit_ru(last)}"
            n_rule += 1
        else:
            last, parent = slug_parts(url)
            intent_id = f"auto:{last or 'root'}"
            category = f"~ auto · {translit_ru(parent)}" if parent else "~ auto"
            page_title = overrides.get(last) or translit_ru(last)
            page_type, funnel = AUTO_TYPE, AUTO_FUNNEL
            n_auto += 1
            auto_slugs[last or "root"].add(domain)
        full_url = url if url.startswith("http") else f"https://{domain}{url}"
        d = by_intent[intent_id]
        d["category"], d["page_title"] = category, page_title
        d["type"], d["funnel"] = page_type, funnel
        d["pages_by_domain"].setdefault(domain, []).append(full_url)

    # Маркируем клиента
    for intent_id, data in by_intent.items():
        data["client_has"] = client_domain in data["pages_by_domain"]
        data["competitors_count"] = sum(1 for d in data["pages_by_domain"]
                                        if d != client_domain)

    # «Тип есть»: у клиента есть ≥1 страница в той же категории (слаги могли
    # не совпасть один-в-один — это не полный gap, а «проверить руками»)
    cats_with_client = {d["category"] for d in by_intent.values() if d["client_has"]}
    for data in by_intent.values():
        data["client_type_has"] = data["category"] in cats_with_client

    print(f"\n=== Итог классификации ===", file=sys.stderr)
    print(f"  По правилам схемы:  {n_rule:,}", file=sys.stderr)
    print(f"  Auto (по slug):     {n_auto:,}", file=sys.stderr)
    print(f"  Уникальных интентов: {len(by_intent):,}", file=sys.stderr)

    # Контроль: сколько URL съело каждое правило (ловим правила-«пылесосы»)
    if rule_hits:
        print(f"\n  Попадания по правилам:", file=sys.stderr)
        for (ridx, iid), cnt in sorted(rule_hits.items(), key=lambda kv: -kv[1]):
            flag = "  ⚠ ПРОВЕРЬ: не съело ли чужие страницы (коды/модели/гео)?" \
                if cnt > max(50, len(rows) // 5) else ""
            print(f"    #{ridx:<3} {iid:<24} {cnt:>6} URL{flag}", file=sys.stderr)

    # ВЫЧИТКА РУССКОГО: авто-названия — черновик транслитерации.
    # Claude обязан просмотреть список и кривые внести в title_overrides.json
    # ({slug: "Правильное название"}), затем перезапустить Track A.
    draft = [(iid, d["page_title"]) for iid, d in by_intent.items()
             if (iid.startswith("auto:") or ":" in iid)
             and not re.search(r"\d", d["page_title"])]
    if draft:
        print(f"\n  Черновые русские названия (вычитать, кривые → title_overrides.json):",
              file=sys.stderr)
        for iid, t in sorted(draft, key=lambda x: -len(x[1]))[:30]:
            slug = iid.split(":", 1)[1] if ":" in iid else iid
            print(f"    {slug:<52} → {t}", file=sys.stderr)
    if n_auto and rules:
        print(f"\n  ⚠ auto-slug интенты (добавь правила в niche_schema.json):", file=sys.stderr)
        for slug, doms in sorted(auto_slugs.items(), key=lambda kv: -len(kv[1]))[:40]:
            print(f"    {slug:<48} ({len(doms)} доменов)", file=sys.stderr)

    output = {
        "niche": (schema.get("niche") or profile.get("client", {}).get("section")
                  or profile.get("niche", "")),
        "client_domain": client_domain,
        "total_urls": len(rows),
        "classified": n_rule,
        "unclassified": n_auto,
        "intents": dict(by_intent),
    }
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    print(f"\n  → {OUT_JSON}", file=sys.stderr)


if __name__ == "__main__":
    main()
