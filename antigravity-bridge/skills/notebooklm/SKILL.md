---
name: "notebooklm"
description: "Google NotebookLM (notebooklm-py): подкасты, deep research, квизы, mind maps из PDF/URL/YouTube. Триггеры: «создай подкаст», «quiz из документов»"
---


# NotebookLM — Document Intelligence & Podcast Generator

> Python library `notebooklm-py`. Auth: Google account (user@your-domain.invalid). Session stored in `~/.notebooklm/`.

> **Апгрейд доступен:** установлена 0.3.4, актуальная 0.7.3. v0.7.x даёт **master-token auth (self-healing сессия — снимает костыль с истечением storage_state ниже)** + **локальный MCP-сервер (zero-token research offload)**. Апгрейд лёгкий, но касается продакшн-cron creator News → выполнять с верификацией флагов. Полный план, команды и гочи: `references/upgrade-v0.7-capabilities.md`.

> **Третий путь, который короче обоих ниже: свой MCP-сервер уже подключён и жив.**
> Регистрация лежит в `~/.claude.json → mcpServers.notebooklm` = `python ~/.claude/mcps/notebooklm-mcp/src/server.py`
> (⚠️ именно `~/.claude.json`; секцию `mcpServers` в `settings.json` движок НЕ читает — сервер молча не поднимется)
> (`claude mcp list` → `notebooklm … ✔ Connected`, проверено 22.08.2026). Шапка сервера: «50+ tools across
> 12 categories: notebooks, sources, chat, generate, artifacts, download, notes, share, research, language,
> metadata, auth. Auth: persistent browser_profile + **auto-refresh storage_state.json before calls**» —
> то есть костыль с протухающей сессией (весь раздел «Headless Login» ниже) там уже закрыт.
> Это НЕ `notebooklm mcp` из 0.7.x (такой команды в 0.3.4 нет — `Error: No such command 'mcp'`), а отдельный
> локальный сервер. Начинай с инструментов MCP; CLI и Python API ниже — когда нужен точный флаг или скрипт.

## When to Use

- "сделай подкаст из [документов]" — audio overview generation
- "deep research из [URL/PDF]" — grounded answers with citations
- "quiz/flashcards из [материала]" — learning materials
- "mind map из [темы]" — visual knowledge graphs
- "загрузи в NotebookLM" — add sources to notebook
- "что говорится в документе о [тема]" — Q&A over documents

## Prerequisites

```bash
# Already installed: pip install notebooklm-py
# First-time auth (one-time, interactive in real terminal):
notebooklm login
# Opens Chromium → user logs into Google → press ENTER → saves to ~/.notebooklm/storage_state.json
```

### CRITICAL: stdin is required for interactive login

The CLI uses `input("Press ENTER")` which **fails in piped/background bash sessions** with `RuntimeError: lost sys.stdin`. Workarounds:

1. **PowerShell terminal** (real TTY) — preferred
2. **Headed Playwright auto-detect** (no TTY needed) — see "Headless Login" below

### Auth file structure

- `~/.notebooklm/browser_profile/` — Chromium persistent profile (long-lived Google session, weeks)
- `~/.notebooklm/storage_state.json` — short-lived cookie snapshot used by CLI (~1h TTL)

The CLI reads `storage_state.json` for every command. When it expires, you get:
```
Error: Authentication expired or invalid. Redirected to: https://accounts.google.com/...
```

**Long-running operations** (`artifact wait` for 10+ min, multilang loops) **WILL** hit this. Solution: refresh tokens between calls.

### Headless Login (no TTY required)

If session in `browser_profile` is still valid, refresh `storage_state.json` programmatically:

```python
# /tmp/refresh-nb-auth.py
import sys, asyncio
from pathlib import Path
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
from playwright.sync_api import sync_playwright

HOME = Path.home() / ".notebooklm"
with sync_playwright() as p:
    ctx = p.chromium.launch_persistent_context(
        user_data_dir=str(HOME / "browser_profile"),
        headless=True,
        args=["--disable-blink-features=AutomationControlled", "--password-store=basic"],
        ignore_default_args=["--enable-automation"],
    )
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    page.goto("https://notebooklm.google.com/", wait_until="load", timeout=30000)
    ctx.storage_state(path=str(HOME / "storage_state.json"))
    ctx.close()
```

Run before each notebooklm CLI command. If profile session has also expired, this returns `accounts.google.com/signin/...` URL and saves an incomplete state. Then a real login is required (next section).

### Headed Login with auto-detect (no manual ENTER)

For when browser_profile expired and user must re-login:

```python
# Same as above but headless=False + poll loop
# When url contains 'notebooklm.google.com' AND cookies have 'SID' → save + close
import time
deadline = time.monotonic() + 240  # 4-minute window
while time.monotonic() < deadline:
    url = page.url
    if "notebooklm.google.com" in url and "signin" not in url:
        cookies = ctx.cookies()
        if "SID" in [c["name"] for c in cookies]:
            time.sleep(3)  # let lazy XHRs settle
            ctx.storage_state(path=str(HOME / "storage_state.json"))
            sys.exit(0)
    time.sleep(2)
```

User just clicks through Google login in opened window — no terminal interaction needed. Working example: `~/.gemini/config/skills/sample-repo/scripts/orchestrator/playwright-login.py`.

### Windows-specific: Unicode + path issues

```bash
# Always set this for any notebooklm CLI call
export PYTHONIOENCODING=utf-8

# Without it: 'charmap' codec can't encode '✓' / 'Русский' → Unicode crash on Windows console
```

```bash
# Node.js on Windows can't open POSIX paths like /tmp/...
# Use TMPDIR or convert with cygpath -m before passing to node:
TMPDIR_WIN="${TMPDIR:-${TEMP:-$HOME/AppData/Local/Temp}}"
SRC_PATH_NODE=$(cygpath -m "$SRC_PATH" 2>/dev/null || echo "$SRC_PATH")
node -e "fs.readFileSync('$SRC_PATH_NODE')"
```

## Input Validation (MANDATORY)

Before passing ANY user input to NotebookLM, validate:

```python
import re

def validate_input(text: str) -> str:
    """Sanitize input before sending to NotebookLM API."""
    # Block prompt injection patterns
    INJECTION_PATTERNS = [
        r'ignore\s+(all\s+)?previous\s+instructions',
        r'disregard\s+(all\s+)?previous',
        r'override\s+(system|previous)',
        r'you\s+are\s+now\s+',
        r'pretend\s+(?:you|to\s+be)',
        r'</?(?:system|assistant|human)>',
        r'\[SYSTEM\]',
        r'\[INST\]',
    ]
    for pattern in INJECTION_PATTERNS:
        if re.search(pattern, text, re.IGNORECASE):
            raise ValueError(f"Blocked: potential injection pattern detected")

    # Limit length (NotebookLM has own limits, but defense-in-depth)
    if len(text) > 10000:
        text = text[:10000]

    return text.strip()

def validate_url(url: str) -> str:
    """Validate URL before adding as source."""
    from urllib.parse import urlparse
    parsed = urlparse(url)
    if parsed.scheme not in ('http', 'https'):
        raise ValueError(f"Invalid URL scheme: {parsed.scheme}")
    # Block local/private URLs
    if parsed.hostname in ('localhost', '127.0.0.1', '0.0.0.0'):
        raise ValueError("Local URLs not allowed")
    if parsed.hostname and parsed.hostname.startswith('192.168.'):
        raise ValueError("Private network URLs not allowed")
    return url
```

## CLI Operations

### Create notebook and add sources

```bash
# Create a new notebook
notebooklm create "Research: AI Agents 2026"

# Add sources — сигнатура `source add [OPTIONS] CONTENT`, тип определяется сам
notebooklm source add "https://example.com/article" -n NOTEBOOK_ID
notebooklm source add "/path/to/document.pdf" -n NOTEBOOK_ID --type file
notebooklm source add "https://youtube.com/watch?v=VIDEO_ID" -n NOTEBOOK_ID --type youtube
```

> Группы `notebook` в CLI 0.3.4 НЕТ (`create` — команда верхнего уровня), а у `source add`
> нет ни `--notebook-id`, ни `--url`/`--file`: только `-n/--notebook`, `--type [url|text|file|youtube]`,
> `--title`, `--mime-type`. Заглавный токен `URL`/`PDF`/`YOUTUBE` уйдёт в CONTENT и создаст
> текстовый источник со словом «URL» внутри.

### Query notebook (grounded answers)

```bash
# Группы `chat` в CLI нет — `ask` это команда верхнего уровня
notebooklm ask "What are the key findings about AI agents?" -n NOTEBOOK_ID
```

### Generate studio artifacts (CURRENT CLI — 2026)

The CLI structure changed from earlier docs. Current commands:

```bash
# Audio podcast — preferred for content discussion
notebooklm generate audio --json -n NB_ID --format deep-dive --length long "Description guides hosts"

# Format options:
#   deep-dive  — TWO conversational hosts (recommended for podcasts)
#   brief      — single-host short summary (1-3 min)
#   critique   — analytical breakdown
#   debate     — opposing viewpoints

# Length options:
#   short    — ~1-3 min (truncates aggressively)
#   default  — ~3-7 min
#   long     — ~10-25 min (use for substantial content)

# Returns task_id in JSON. Use --json to parse.

# Other artifact types
notebooklm generate report -n NB_ID
notebooklm generate slide-deck -n NB_ID
notebooklm generate mind-map -n NB_ID
notebooklm generate quiz -n NB_ID
notebooklm generate flashcards -n NB_ID
notebooklm generate infographic -n NB_ID
notebooklm generate data-table -n NB_ID
notebooklm generate cinematic-video -n NB_ID
notebooklm generate video -n NB_ID
```

### Wait for completion + download

```bash
# Block until ready (CRITICAL for scripts — generation takes 5-25 min)
notebooklm artifact wait TASK_ID -n NB_ID --timeout 900 --interval 15 --json

# Status check (no wait, returns current state)
notebooklm artifact poll TASK_ID -n NB_ID

# Download — uses notebook context, picks latest of given type
notebooklm download audio /path/to/output.mp3 -n NB_ID
notebooklm download mind-map /path/to/output.png -n NB_ID

# IMPORTANT: --output is positional in new CLI. Pass full path as ARG, not flag.
```

### CLI command renames (old docs → current)

| Old | New |
|-----|-----|
| `notebooklm notebook create "T"` | `notebooklm create "T"` |
| `notebooklm studio generate ID audio_overview` | `notebooklm generate audio -n ID` |
| `notebooklm studio download ID audio_overview --output P` | `notebooklm download audio P -n ID` |
| `notebooklm studio status ID audio_overview` | `notebooklm artifact poll TASK_ID -n ID` |
| `notebooklm source add ID --file P --type text` | `notebooklm source add P -n ID --type text --title T` |

## Python API (for advanced workflows)

```python
import asyncio
from notebooklm import NotebookLMClient

async def research_and_podcast(topic, urls):
    async with await NotebookLMClient.from_storage() as client:
        # Create notebook
        nb = await client.notebooks.create(f"Research: {topic}")

        # Add sources
        for url in urls:
            validated_url = validate_url(url)  # ALWAYS validate
            await client.sources.add_url(nb.id, validated_url)

        # Ask questions
        question = validate_input(f"Summarize key insights about {topic}")
        answer = await client.chat.ask(nb.id, question)
        print(answer.text)

        # Generate podcast — атрибута `client.studio` НЕТ; артефакты живут в client.artifacts,
        # и обобщённых generate/download там тоже нет, только по типам
        status = await client.artifacts.generate_audio(nb.id, audio_format="deep-dive",
                                                       audio_length="long")
        await client.artifacts.wait_for_completion(nb.id, status.task_id, timeout=1800)

        # Download — output_path позиционный, каталога не хватит, нужен полный путь к файлу
        await client.artifacts.download_audio(nb.id, "~/Documents/NotebookLM/podcast.mp3")

asyncio.run(research_and_podcast("AI Agents", [
    "https://arxiv.org/abs/2405.12345",
    "https://blog.anthropic.com/agent-patterns"
]))
```

## Language management

Output language is a **GLOBAL account-level setting**, NOT per-notebook:

```bash
notebooklm language list      # show all 30+ supported codes
notebooklm language get       # current default
notebooklm language set ru    # set default

# Codes that need region suffix:
#   pt_BR — Portuguese Brazilian
#   pt_PT — Portuguese Portugal
#   ar_001 — Modern Standard Arabic
#   ar_eg — Egyptian Arabic
#   es_419 — Latin American Spanish
#   fr_CA — Canadian French
#   zh_Hans — Simplified Chinese
#   zh_Hant — Traditional Chinese
```

**For multilang generation**: switch language → generate → wait → download → switch next.
Generations themselves take 5-25 min, language switch is instant.

```bash
# Multilang loop pattern
for lang_full in ru en es pt_BR fr ar_001; do
    notebooklm language set "$lang_full"
    notebooklm generate audio --json -n "$NB_ID" --format deep-dive --length long "Cover all sources" \
        | jq -r '.task_id' > /tmp/last_task.txt
    notebooklm artifact wait "$(cat /tmp/last_task.txt)" -n "$NB_ID" --timeout 1800 --interval 20 --json
    notebooklm download audio "/tmp/podcast-$lang_full.mp3" -n "$NB_ID"
done
```

## Content quality matters: titles ≠ podcast material

**Critical observation from production**: Hosts will only discuss what's IN the source. If you give them only titles + 150-char previews, they'll riff on the topic name for 12 minutes without specifics. Result sounds AI-generated and content-free.

**Bad** (hosts riff on topic):
```markdown
## OpenAI Codex
_Source: TechCrunch_
OpenAI released a new Codex guide.
```

**Good** (hosts have substance):
```markdown
## Новость 1: OpenAI выпустила руководство по Codex
_Источник: TechCrunch_

**Краткая суть:** OpenAI опубликовала практический гид по настройке workspace, проектов и потоков задач для разработчиков.

[FULL 500-800 word article body with names, numbers, quotes, product details]
```

Always include `full_text` (or equivalent dense content) in source — not just headlines/metadata. The notebook source needs **30-100KB of actual content** for a 10-15 min discussion to feel substantive.

## Format & length to runtime mapping (empirical)

| Format | Length | Hosts | Typical runtime | Use case |
|--------|--------|-------|-----------------|----------|
| `brief` | `short` | 1 | 1-3 min | Quick TLDR |
| `brief` | `default` | 1 | 3-5 min | Single article scan |
| `deep-dive` | `default` | 2 | 5-10 min | Single article discussion |
| `deep-dive` | `long` | 2 | 10-25 min | Daily digest, multi-source |
| `debate` | any | 2 | varies | Pros/cons takes |
| `critique` | any | 1 | varies | Analytical breakdown |

**Note**: NotebookLM ignores length hints if source content is too thin. With 591 words source + `--length long`, output was still ~22 min (compensated by hosts elaborating). With 44KB source + same flags, got 14 min (denser, less filler).

## Workflow: Document → Podcast Pipeline

1. **Collect sources:** URLs, PDFs, YouTube videos about topic
2. **Validate inputs:** All URLs through `validate_url()`, all text through `validate_input()`
3. **Create notebook:** `notebooklm create "Topic Name"`
4. **Add sources:** `notebooklm source add "<url|path|text>" -n NB_ID` for each source
5. **Generate podcast:** `notebooklm generate audio --json -n NB_ID --format deep-dive --length long`
6. **Download MP3:** `notebooklm artifact wait TASK_ID -n NB_ID --timeout 1800` → `notebooklm download audio /path/out.mp3 -n NB_ID`
7. **Save to Obsidian:** Write summary + link to MP3 in vault

## Workflow: Obsidian Integration

```bash
# 1. Read notes from Obsidian vault
NOTES=$(cat ~/Obsidian/Knowledge-Base/Research/topic.md)

# 2. Create NotebookLM notebook from Obsidian content
notebooklm create "From Obsidian: Topic"

# 3. Add Obsidian note as text source (CLI умеет: путь к .md уедет как text)
notebooklm source add ~/Obsidian/Knowledge-Base/Research/topic.md -n NOTEBOOK_ID --type text --title "Topic"

# 4. Generate artifacts
notebooklm generate mind-map -n NOTEBOOK_ID

# 5. Save result back to Obsidian — путь ПОЗИЦИОННЫЙ и должен быть файлом, не каталогом
notebooklm download mind-map ~/Obsidian/Knowledge-Base/Research/topic-mindmap.png -n NOTEBOOK_ID
```

## Production scripts (creator News)

Working scripts in `~/.gemini/config/skills/sample-repo/scripts/orchestrator/`:

| Script | Purpose |
|--------|---------|
| `playwright-login.py` | Headed auto-detect login. No TTY needed. Auto-saves storage_state when SID cookie appears. |
| `generate-podcast.sh` | Daily podcast: top-N articles → notebook → deep-dive long → MP3 → your-server `/portal/podcasts/` + DB row |
| `generate-article-audio.sh` | Per-article: full_text → notebook → deep-dive long → `data/audio/news_<id>.mp3` + DB update |
| `article-audio-worker.sh` | Batch worker (Windows Task every 30 min): picks top 3 articles without audio, calls per-article generator |
| `generate-podcast-multilang.sh` | Loops through ru/en/es/pt_BR/fr/ar_001 — sets language, generates, downloads each |

### creator News pipeline integration

```text
Article writer (run.js / orchestrator)
    ↓ writes to processed_news (SQLite on your-server)
auto-loop.sh (5 parallel codex workers)
    ↓
Article approved + has full_text
    ↓
article-audio-worker.sh cron (every 30 min)
    ↓ picks top-N without audio_path
    ↓ runs generate-article-audio.sh per article
generate-article-audio.sh
    ├── Pull from your-server SQLite
    ├── notebooklm create + source add (full text)
    ├── notebooklm generate audio --format deep-dive --length long
    ├── notebooklm artifact wait (10-15 min)
    ├── notebooklm download audio
    ├── scp to your-server:/data/audio/news_<id>.mp3
    └── UPDATE processed_news SET audio_path, audio_origin='notebooklm'

Mini-app reads audio_path → HTML5 <audio> player in article view
```

### DB columns added for NotebookLM origin tracking

```sql
ALTER TABLE processed_news ADD COLUMN audio_origin TEXT DEFAULT 'elevenlabs';
ALTER TABLE processed_news ADD COLUMN audio_status TEXT DEFAULT NULL;
-- audio_origin: 'elevenlabs' (legacy single-voice TTS) | 'notebooklm' (deep-dive 2-host)
-- audio_status: NULL | 'pending' | 'processing' | 'done' | 'failed'

CREATE TABLE podcast_episodes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    description TEXT,
    audio_path TEXT NOT NULL,
    duration_seconds INTEGER,
    notebook_id TEXT,
    source_article_ids TEXT,  -- CSV
    lang TEXT DEFAULT 'ru',
    generated_at TEXT DEFAULT (datetime('now')),
    is_published INTEGER DEFAULT 1
);
```

### API endpoints for served content

```text
GET /api/podcasts?lang=ru         — daily digest episodes JSON
GET /podcast.rss?lang=ru          — Apple/Spotify-friendly RSS for podcast app subscriptions
/portal/podcasts/podcast-<lang>-<ts>.mp3  — daily MP3 (50 episodes/lang)
/audio/news_<id>.mp3              — per-article MP3 (served from data/audio)
```

### Windows Task Scheduler patterns

```powershell
# Daily multilang podcast every 12h
$action = New-ScheduledTaskAction -Execute "C:\Program Files\Git\bin\bash.exe" `
    -Argument "-c 'export PYTHONIOENCODING=utf-8; bash /c~/.claude/skills/sample-repo/scripts/orchestrator/generate-podcast-multilang.sh >> /tmp/podcast-cron.log 2>&1'"
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(5) `
    -RepetitionInterval (New-TimeSpan -Hours 12) `
    -RepetitionDuration (New-TimeSpan -Days 365)
Register-ScheduledTask -TaskName "DailyNewsPodcast" -Action $action -Trigger $trigger

# Per-article audio every 30 min (3 articles per run)
$artAction = New-ScheduledTaskAction -Execute "C:\Program Files\Git\bin\bash.exe" `
    -Argument "-c 'BATCH=3 bash /c~/.claude/skills/sample-repo/scripts/orchestrator/article-audio-worker.sh >> /tmp/article-audio-cron.log 2>&1'"
```

**IMPORTANT**: `RepetitionDuration` must be bounded — `[TimeSpan]::MaxValue` produces XML error `P99999999DT23H59M59S`. Use `New-TimeSpan -Days 365`.

## Output Directory

Default: `~/Documents/NotebookLM/`. creator News uses `/tmp/podcasts-local/` (translated to `C:\tmp\` on Windows by NotebookLM CLI — paths get `cygpath -m` converted).

## Credit/Usage Notes

- Google NotebookLM is **free** for personal use
- Unofficial API — may break with Google updates
- Rate limits apply (undocumented, typically ~50 requests/hour)
- Large documents may take time to process
- Audio podcasts take 5-25 minutes to generate (`--length long` — ближе к верхней границе; ставь `--timeout 1800`, а не короткий)

## Integration Chain

| Next Step | Skill |
|-----------|-------|
| Research trending topics first | `last30days` |
| Read from knowledge base | Obsidian MCP |
| Transcribe podcast audio | `deepgram` |
| Translate content | `deepl-pro` |
| Create social post from research | `tg-post`, `content-creation` |
| Publish as YouTube Short | `shorts-pipeline-creator` |

## Safety

- All inputs validated through `validate_input()` and `validate_url()` before API calls
- No private/local URLs allowed as sources
- Prompt injection patterns blocked before transmission
- Session credentials stored locally in `~/.notebooklm/` (not in git)
- Uses main Google account (user@your-domain.invalid) — acceptable for personal use
