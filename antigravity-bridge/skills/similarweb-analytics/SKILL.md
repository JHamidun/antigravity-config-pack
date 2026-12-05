---
name: "similarweb-analytics"
description: "Трафик чужого сайта по публичным данным SimilarWeb: посещаемость, источники. Триггеры: «сколько людей на сайте конкурента». НЕ свой сайт→yandex"
---


# SimilarWeb Analytics

Website traffic and engagement analysis using web search + public SimilarWeb data.

## Strategy

Manus uses internal SimilarWeb API. We adapt by:
1. **WebSearch** for SimilarWeb data on target domain
2. **WebFetch** to scrape public SimilarWeb pages
3. **Fallback**: alternative free tools (Semrush, Ahrefs free tier)

## Quick Start

⚠️ **`scripts/similarweb.py` НЕ отдаёт метрик — ни одной, ни при каком исходе.**
Проверено 2026-08-22: `analyze your-domain.invalid` → все ключи `metrics` и `traffic_sources`
равны `null`, `status: "blocked"` (SimilarWeb отвечает 202 на бота). И даже при HTTP 200
`analyze_domain` достаёт из страницы только `<title>` и ставит `status: "partial"` —
присваивания `total_visits`/`bounce_rate`/`global_rank` в файле нет нигде, кроме
инициализации нулями. `compare` и `report` — такие же скелеты с плейсхолдерами `"[%]"`.

Скрипт годится ровно для одного: узнать, пускает ли SimilarWeb прямо сейчас
(`blocked` / `partial` / `error`) и получить пустую форму отчёта под ручное заполнение.

**Цифры добываются шагами ниже** (WebSearch + WebFetch по публичной странице), а при
блокировке — из «Alternative Data Sources» в конце файла. Не выдавать `null` за «нет трафика».

```bash
# Проба доступности + пустой каркас отчёта
python ~/.gemini/config/skills/similarweb-analytics/scripts/similarweb.py analyze example.com
python ~/.gemini/config/skills/similarweb-analytics/scripts/similarweb.py compare example.com,competitor.com
```

## Core Metrics

| Metric | Description | Source |
|--------|-------------|--------|
| Total Visits | Monthly traffic estimate | SimilarWeb public page |
| Unique Visitors | Deduplicated visitor count | SimilarWeb / search |
| Bounce Rate | % single-page sessions | SimilarWeb public page |
| Pages per Visit | Average depth | SimilarWeb public page |
| Avg Visit Duration | Time on site | SimilarWeb public page |
| Global Rank | Worldwide ranking | SimilarWeb public page |
| Country Rank | Country-specific ranking | SimilarWeb public page |

## Traffic Sources

| Channel | Description |
|---------|-------------|
| Direct | Type-in traffic |
| Organic Search | SEO traffic |
| Paid Search | PPC advertising |
| Social | Social media referrals |
| Referral | Links from other sites |
| Display | Banner ads |
| Email | Email marketing |

## Analysis Workflow

### Step 1: Gather Data

```python
# Use WebSearch to find SimilarWeb data
search_query = f"similarweb {domain} traffic 2026"

# Use WebFetch on public SimilarWeb page
url = f"https://www.similarweb.com/website/{domain}/"
```

### Step 2: Parse Key Metrics

Extract from search results and web pages:
- Monthly visits (with trend)
- Bounce rate
- Pages per visit
- Visit duration
- Traffic sources breakdown
- Top countries

### Step 3: Competitive Analysis

Compare against competitors:
- Relative traffic share
- Source mix differences
- Geographic overlap
- Engagement comparison

### Step 4: Report

Create structured report with:
- Executive summary
- Traffic overview (trend chart data)
- Source breakdown
- Geographic distribution
- Competitive comparison
- Recommendations

## When to Use

**Trigger words:** "similarweb", "website traffic", "domain analysis", "how popular is", "traffic sources", "посещаемость", "трафик сайта", "аналитика сайта", "конкуренты"

## Limitations

- Public SimilarWeb data may be limited (requires paid plan for full API)
- Traffic estimates are approximations
- Data freshness: typically 1-2 months lag
- Small sites (<50K monthly visits) may have limited data

## Alternative Data Sources

If SimilarWeb data is unavailable:
- **Semrush** (free tier): domain overview, traffic analytics
- **Ahrefs** (free tier): backlink data, organic keywords
- **Google Trends**: relative search interest
- **BuiltWith**: technology stack analysis

## Known Gotchas (Auto-Learned)

- **[2026-11-07] Cloudflare browserMap записывает Reflectionbot и Headless Chrome скрапер-фермы в браузер Chrome, а стелс-парсеры с резидентских прокси раздувают Uniques/PageViews без выполнения JS** → **Fix:** Для точного разделения краулеров, стелс-скраперов и реальных людей на собственном домене сверять Cloudflare GraphQL httpRequests1dGroups с сырыми логами Origin Nginx (фильтр по выполнению JS/CSS/sw.js и отсечение облачных ASN через MaxMind GeoLite2-ASN)
