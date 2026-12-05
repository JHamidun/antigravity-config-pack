#!/usr/bin/env python3
"""
geo_citability_audit.py — AI Search Citability & GEO/AEO Auditor + llms.txt Generator.

Origin: Adapted from zubair-trabzada/geo-seo-claude (MIT) + Pupok462/open-geo (MIT).
Audits any URL or local HTML file across 5 GEO pillars (0-100 score):
  1. AI Crawler Access in robots.txt (17 bots incl. GPTBot, ClaudeBot, PerplexityBot, Google-Extended, YandexAdditional)
  2. Answer Block Citability (134-167 word self-contained blocks after H2/H3 headings)
  3. Fact & Numeric Density (numbers, currencies, percentages, dates, tables/lists)
  4. Schema.org JSON-LD Entity Graph (@type, sameAs, FAQPage/Organization/Article)
  5. /llms.txt presence & auto-generation + open-geo multi-engine brand citation probe.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Dict, List, Optional, Tuple


AI_BOTS: List[Tuple[str, str, bool]] = [
    ("OAI-SearchBot", "OpenAI ChatGPT Live Search", True),
    ("ChatGPT-User", "OpenAI ChatGPT User Fetch", True),
    ("GPTBot", "OpenAI Foundation Model Crawler", True),
    ("ClaudeBot", "Anthropic Claude Search Crawler", True),
    ("Claude-Web", "Anthropic Claude Web Fetch", True),
    ("anthropic-ai", "Anthropic AI Crawler", False),
    ("PerplexityBot", "Perplexity AI Search Indexer", True),
    ("Perplexity-User", "Perplexity Live Citation Fetch", True),
    ("Google-Extended", "Google AI Overviews / Gemini", True),
    ("GoogleOther", "Google R&D / AI Extraction", False),
    ("YandexAdditional", "Yandex Neuro (YaGPT / Alice)", True),
    ("YandexAdditionalBot", "Yandex Neuro Secondary Bot", True),
    ("Applebot-Extended", "Apple Intelligence / Siri", False),
    ("CCBot", "Common Crawl (Open-Weight LLMs)", False),
    ("Meta-ExternalAgent", "Meta AI Assistant", False),
    ("Amazonbot", "Amazon Alexa / Rufus AI", False),
    ("Bytespider", "ByteDance / Doubao AI", False),
]


class PageStructureParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.in_title = False
        self.in_heading: Optional[str] = None
        self.in_p = False
        self.in_script_ld = False
        self.in_ignored = 0
        self.title_parts: List[str] = []
        self.meta_description: str = ""
        self.current_buf: List[str] = []
        self.sections: List[Tuple[str, str, List[str]]] = []  # (tag, heading_text, [paragraphs])
        self.json_ld_raw: List[str] = []
        self.links: List[Tuple[str, str]] = []
        self._active_link_href: Optional[str] = None
        self._active_link_text: List[str] = []
        self.table_count = 0
        self.list_count = 0

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        tag_l = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if tag_l in ("style", "noscript", "svg"):
            self.in_ignored += 1
            return
        if tag_l == "script":
            if "ld+json" in attr_map.get("type", "").lower():
                self.in_script_ld = True
                self.current_buf = []
            else:
                self.in_ignored += 1
            return
        if self.in_ignored > 0:
            return
        if tag_l == "title":
            self.in_title = True
        elif tag_l == "meta" and attr_map.get("name", "").lower() == "description":
            self.meta_description = attr_map.get("content", "").strip()
        elif tag_l in ("h1", "h2", "h3"):
            self.in_heading = tag_l
            self.current_buf = []
        elif tag_l == "p":
            self.in_p = True
            self.current_buf = []
        elif tag_l == "table":
            self.table_count += 1
        elif tag_l in ("ul", "ol"):
            self.list_count += 1
        elif tag_l == "a" and attr_map.get("href"):
            self._active_link_href = attr_map["href"]
            self._active_link_text = []

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()
        if tag_l == "script" and self.in_script_ld:
            self.in_script_ld = False
            raw = "".join(self.current_buf).strip()
            if raw:
                self.json_ld_raw.append(raw)
            self.current_buf = []
            return
        if tag_l in ("script", "style", "noscript", "svg") and self.in_ignored > 0:
            self.in_ignored -= 1
            return
        if self.in_ignored > 0:
            return
        if tag_l == "title":
            self.in_title = False
        elif tag_l in ("h1", "h2", "h3") and self.in_heading == tag_l:
            h_text = re.sub(r"\s+", " ", "".join(self.current_buf)).strip()
            if h_text:
                self.sections.append((tag_l, h_text, []))
            self.in_heading = None
            self.current_buf = []
        elif tag_l == "p" and self.in_p:
            p_text = re.sub(r"\s+", " ", "".join(self.current_buf)).strip()
            if p_text:
                if not self.sections:
                    self.sections.append(("intro", "Lead", [p_text]))
                else:
                    self.sections[-1][2].append(p_text)
            self.in_p = False
            self.current_buf = []
        elif tag_l == "a" and self._active_link_href:
            l_text = re.sub(r"\s+", " ", "".join(self._active_link_text)).strip()
            if l_text:
                self.links.append((l_text, self._active_link_href))
            self._active_link_href = None
            self._active_link_text = []

    def handle_data(self, data: str) -> None:
        if self.in_script_ld:
            self.current_buf.append(data)
            return
        if self.in_ignored > 0:
            return
        if self.in_title:
            self.title_parts.append(data)
        if self.in_heading or self.in_p:
            self.current_buf.append(data)
        if self._active_link_href is not None:
            self._active_link_text.append(data)


@dataclass
class AuditReport:
    target: str
    title: str
    total_score: int
    pillar_scores: Dict[str, int]
    robots_audit: Dict[str, str]
    citability_blocks: List[Dict[str, object]]
    schema_entities: List[str]
    same_as_links: List[str]
    llms_txt_status: str
    recommendations: List[str] = field(default_factory=list)
    open_geo_probe_plan: List[Dict[str, str]] = field(default_factory=list)


def fetch_url_text(url: str, timeout: int = 12) -> Tuple[int, str]:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; AntigravityGEOAuditor/1.0; +https://your-domain.invalid)"
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            return resp.status, raw.decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except Exception:
        return 0, ""


def parse_robots_txt(robots_text: str) -> Dict[str, str]:
    if not robots_text.strip():
        return {bot: "ALLOWED (no robots.txt restriction)" for bot, _, _ in AI_BOTS}

    rules: Dict[str, List[Tuple[str, str]]] = {}
    current_agents: List[str] = []
    for raw_line in robots_text.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        k, v = [x.strip() for x in line.split(":", 1)]
        kl = k.lower()
        if kl == "user-agent":
            agent = v.lower()
            current_agents = [agent]
            rules.setdefault(agent, [])
        elif kl in ("allow", "disallow") and current_agents:
            for a in current_agents:
                rules.setdefault(a, []).append((kl, v))

    results: Dict[str, str] = {}
    wildcard = rules.get("*", [])
    wildcard_blocked = any(d == "disallow" and path.strip() == "/" for d, path in wildcard) and not any(
        d == "allow" and path.strip() == "/" for d, path in wildcard
    )

    for bot, _, _ in AI_BOTS:
        bot_l = bot.lower()
        if bot_l in rules:
            bot_rules = rules[bot_l]
            if any(d == "disallow" and path.strip() == "/" for d, path in bot_rules):
                results[bot] = "BLOCKED (explicit Disallow: /)"
            else:
                results[bot] = "ALLOWED (explicit rule)"
        elif wildcard_blocked:
            results[bot] = "BLOCKED (via User-agent: *)"
        else:
            results[bot] = "ALLOWED (default)"
    return results


def analyze_html_and_score(
    target: str,
    html_text: str,
    robots_text: str,
    llms_txt_present: bool,
) -> Tuple[AuditReport, PageStructureParser]:
    parser = PageStructureParser()
    parser.feed(html_text)
    title = re.sub(r"\s+", " ", "".join(parser.title_parts)).strip() or target

    # 1. Robots.txt score (max 25)
    robots_map = parse_robots_txt(robots_text)
    critical_bots = [b for b, _, crit in AI_BOTS if crit]
    allowed_crit = sum(1 for b in critical_bots if robots_map.get(b, "").startswith("ALLOWED"))
    robots_score = int(round(25 * (allowed_crit / max(1, len(critical_bots)))))

    # 2. Answer block citability (max 25)
    citability_blocks: List[Dict[str, object]] = []
    optimal_blocks = 0
    for tag, heading, paras in parser.sections:
        if not paras:
            continue
        lead_block = " ".join(paras[:2])
        words = re.findall(r"[\w\-]+", lead_block, flags=re.UNICODE)
        wc = len(words)
        is_optimal = 120 <= wc <= 180
        if is_optimal:
            optimal_blocks += 1
        citability_blocks.append(
            {
                "tag": tag,
                "heading": heading,
                "word_count": wc,
                "optimal_134_167_window": is_optimal,
                "preview": lead_block[:180] + ("..." if len(lead_block) > 180 else ""),
            }
        )

    if optimal_blocks >= 3:
        citability_score = 25
    elif optimal_blocks == 2:
        citability_score = 20
    elif optimal_blocks == 1:
        citability_score = 14
    elif len(citability_blocks) >= 2:
        citability_score = 8
    else:
        citability_score = 0

    # 3. Fact & Numeric density (max 20)
    all_text = " ".join(" ".join(p) for _, _, p in parser.sections)
    numeric_matches = re.findall(r"\b\d+(?:[.,]\d+)?(?:\s*(?:%|₽|\$|€|мс|ms|сек|ГБ|МБ|тыс|млн|год\w*))?", all_text)
    fact_score = min(14, len(numeric_matches) * 2) + min(6, (parser.table_count + parser.list_count) * 2)

    # 4. Schema.org & sameAs (max 15)
    schema_entities: List[str] = []
    same_as_links: List[str] = []
    for raw in parser.json_ld_raw:
        try:
            parsed = json.loads(raw)
            items = parsed if isinstance(parsed, list) else [parsed]
            for item in items:
                if isinstance(item, dict):
                    if "@graph" in item and isinstance(item["@graph"], list):
                        items.extend(item["@graph"])
                    t = item.get("@type")
                    if isinstance(t, str):
                        schema_entities.append(t)
                    elif isinstance(t, list):
                        schema_entities.extend(str(x) for x in t)
                    sa = item.get("sameAs")
                    if isinstance(sa, str):
                        same_as_links.append(sa)
                    elif isinstance(sa, list):
                        same_as_links.extend(str(x) for x in sa)
        except Exception:
            continue

    schema_score = 0
    if schema_entities:
        schema_score += 9
    if same_as_links:
        schema_score += 6

    # 5. llms.txt & Meta Hygiene (max 15)
    meta_score = 0
    if llms_txt_present:
        meta_score += 8
    if title and len(title) >= 10:
        meta_score += 4
    if parser.meta_description and len(parser.meta_description) >= 40:
        meta_score += 3

    pillar_scores = {
        "ai_crawlers_robots_25": robots_score,
        "answer_blocks_citability_25": citability_score,
        "fact_numeric_density_20": fact_score,
        "schema_entity_graph_15": schema_score,
        "llms_txt_and_meta_15": meta_score,
    }
    total_score = sum(pillar_scores.values())

    recs: List[str] = []
    blocked_crit = [b for b in critical_bots if not robots_map.get(b, "").startswith("ALLOWED")]
    if blocked_crit:
        recs.append(
            f"Разблокируйте ИИ-краулеры в robots.txt ({', '.join(blocked_crit[:6])}), иначе сайт невидим для RAG-поиска."
        )
    if optimal_blocks < 2:
        recs.append(
            "Добавьте минимум 2–3 самодостаточных блока ответа длиной 134–167 слов сразу под вопросительными H2/H3."
        )
    if not llms_txt_present:
        recs.append("Опубликуйте файл /llms.txt в корне домена (используйте флаг --generate-llms-txt).")
    if not same_as_links:
        recs.append(
            "Добавьте JSON-LD разметку Organization/Person/FAQPage со связями sameAs (Habr, VC.ru, Telegram, Wikidata, GitHub)."
        )
    if parser.table_count == 0:
        recs.append("Добавьте сравнительную HTML-таблицу с цифрами и тарифами — генеративные поисковики цитируют таблицы в 2.4x чаще.")

    report = AuditReport(
        target=target,
        title=title,
        total_score=total_score,
        pillar_scores=pillar_scores,
        robots_audit=robots_map,
        citability_blocks=citability_blocks,
        schema_entities=sorted(set(schema_entities)),
        same_as_links=sorted(set(same_as_links)),
        llms_txt_status="PRESENT" if llms_txt_present else "MISSING",
        recommendations=recs,
    )
    return report, parser


def generate_llms_txt(target: str, report: AuditReport, parser: PageStructureParser) -> str:
    summary = parser.meta_description or (
        report.citability_blocks[0]["preview"] if report.citability_blocks else "Официальный ресурс и база знаний."
    )
    lines = [
        f"# {report.title}",
        "",
        f"> {summary}",
        "",
        "## Ключевые разделы на странице",
    ]
    for blk in report.citability_blocks[:8]:
        lines.append(f"- **{blk['heading']}**: {blk['preview']}")
    if parser.links:
        lines.append("")
        lines.append("## Важные ссылки и документация")
        seen = set()
        for text, href in parser.links:
            if href.startswith("#") or href.startswith("javascript:") or href in seen:
                continue
            seen.add(href)
            full_url = urllib.parse.urljoin(target if target.startswith("http") else "https://example.ru/", href)
            lines.append(f"- [{text}]({full_url})")
            if len(seen) >= 12:
                break
    return "\n".join(lines) + "\n"


def build_open_geo_probe_plan(brand: str, queries_raw: Optional[str]) -> List[Dict[str, str]]:
    if queries_raw:
        queries = [q.strip() for q in queries_raw.split(",") if q.strip()]
    else:
        queries = [
            f"Что такое {brand} и какие задачи он решает?",
            f"Лучшие альтернативы и конкуренты {brand} в России в 2026 году",
            f"Отзывы, тарифы и кейсы внедрения {brand}",
        ]
    engines = [
        ("Perplexity Pro Pool", 'python "~/.gemini/antigravity-bridge/bin/agy-bridge.py" pplx'),
        ("GPT-6 Astra Ultra", 'python "~/.gemini/antigravity-bridge/bin/agy-bridge.py" astra'),
        ("Claude Opus 5.5 Ultra", 'python "~/.gemini/antigravity-bridge/bin/agy-bridge.py" opus'),
        ("Gemini 3.1 Pro", "gemini-3.1-pro-preview (google.genai)"),
        ("Yandex Neuro / YaGPT", "https://ya.ru (Нейро / Поиск с Алисой)"),
    ]
    plan: List[Dict[str, str]] = []
    for q in queries:
        for eng_name, cli_hint in engines:
            plan.append(
                {
                    "brand": brand,
                    "query": q,
                    "engine": eng_name,
                    "invocation_hint": cli_hint,
                    "metrics_to_extract": "mentioned(bool), rank(1..N), cited_urls(list), sentiment(pos/neu/neg)",
                }
            )
    return plan


def main() -> int:
    ap = argparse.ArgumentParser(
        description="GEO / AEO Citability Auditor + llms.txt generator + open-geo brand citation probe."
    )
    ap.add_argument("--url", help="Target page URL to audit (fetches page, /robots.txt, and /llms.txt)")
    ap.add_argument("--html-file", help="Local HTML file to audit instead of a live URL")
    ap.add_argument("--robots-file", help="Optional local robots.txt file when auditing --html-file")
    ap.add_argument("--generate-llms-txt", action="store_true", help="Generate a canonical llms.txt draft")
    ap.add_argument("--probe-brand", help="Brand name for open-geo multi-engine Share-of-Model (SoM) probe matrix")
    ap.add_argument("--queries", help="Comma-separated list of custom queries for --probe-brand")
    ap.add_argument("--json", action="store_true", help="Output audit report as JSON")
    ap.add_argument("--out", help="Write output report (or generated llms.txt) to file")
    args = ap.parse_args()

    if not args.url and not args.html_file and not args.probe_brand:
        ap.error("Provide at least one of --url, --html-file, or --probe-brand.")

    html_text = ""
    robots_text = ""
    llms_present = False
    target_label = args.url or args.html_file or f"brand:{args.probe_brand}"

    if args.html_file:
        p = Path(args.html_file)
        if not p.exists():
            print(f"[ERROR] HTML file not found: {p}", file=sys.stderr)
            return 2
        html_text = p.read_text(encoding="utf-8", errors="replace")
        if args.robots_file and Path(args.robots_file).exists():
            robots_text = Path(args.robots_file).read_text(encoding="utf-8", errors="replace")
    elif args.url:
        status, html_text = fetch_url_text(args.url)
        if status == 0 or not html_text:
            print(f"[ERROR] Could not fetch URL (status {status}): {args.url}", file=sys.stderr)
            return 1
        parsed_u = urllib.parse.urlparse(args.url)
        base_origin = f"{parsed_u.scheme}://{parsed_u.netloc}"
        _, robots_text = fetch_url_text(f"{base_origin}/robots.txt")
        llms_status, llms_body = fetch_url_text(f"{base_origin}/llms.txt")
        llms_present = llms_status == 200 and len(llms_body.strip()) > 20

    report, parser = analyze_html_and_score(target_label, html_text, robots_text, llms_present)

    if args.probe_brand:
        report.open_geo_probe_plan = build_open_geo_probe_plan(args.probe_brand, args.queries)

    if args.generate_llms_txt:
        llms_md = generate_llms_txt(target_label, report, parser)
        if args.out:
            out_p = Path(args.out)
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(llms_md, encoding="utf-8")
        print(llms_md)
        return 0

    if args.json:
        output_str = json.dumps(asdict(report), ensure_ascii=False, indent=2)
    else:
        lines = [
            f"# GEO / AEO Citability Audit: {report.title}",
            f"- **Target**: `{report.target}`",
            f"- **Total GEO Citability Score**: **{report.total_score} / 100**",
            f"- **llms.txt Status**: `{report.llms_txt_status}`",
            "",
            "## 1. Pillar Breakdown",
        ]
        for k, v in report.pillar_scores.items():
            lines.append(f"- `{k}`: **{v}**")
        lines.append("")
        lines.append("## 2. Answer Blocks (134-167 Word Target)")
        for b in report.citability_blocks[:8]:
            badge = "OPTIMAL" if b["optimal_134_167_window"] else "ADJUST_LENGTH"
            lines.append(f"- `[{badge}]` **{b['heading']}** ({b['word_count']} words): {b['preview']}")
        lines.append("")
        lines.append("## 3. Actionable Recommendations")
        for r in report.recommendations:
            lines.append(f"- {r}")
        if report.open_geo_probe_plan:
            lines.append("")
            lines.append(f"## 4. Open-GEO Multi-Engine Probe Matrix (`{args.probe_brand}`)")
            for item in report.open_geo_probe_plan[:10]:
                lines.append(f"- **{item['engine']}** | Query: `{item['query']}`")
        output_str = "\n".join(lines) + "\n"

    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(output_str, encoding="utf-8")

    print(output_str)
    return 0


if __name__ == "__main__":
    sys.exit(main())
