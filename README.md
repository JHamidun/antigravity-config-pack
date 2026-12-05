# Antigravity Full Pack v7.6 (337 адаптированных скиллов)

Переносимый полный конфиг для **Google Antigravity (AGY 2.0)** с 2-уровневой архитектурой скиллов (укладывается в жёсткий лимит 20 000 токенов контекста!), 3-ступенчатой Decision-системой маршрутизации, 5-слойной памятью + локальным SQLite-графом знаний, 6 защитными хуками, оркестратором роёв **UltraCode v6.9** и **MCP Code Mode**.

---

## Что внутри пакета

1. **337 адаптированных скиллов в 2-уровневой архитектуре:**
   - **Tier 1 (`skills/<name>/SKILL.md`, 69 хаб-скиллов):** ключевые инструменты всегда на виду в контексте агента (документы `docx/xlsx/pptx/pdf/slides`, дизайн и фронтенд, видеомонтаж `video-editor/video-montage/watch-video/code-cartoon/cinecode`, браузер `playwright-automation/dev-browser`, аудио `elevenlabs/deepgram`, `ultracode`, `graph-memory`, `security-audit`, `meeting-analyzer`, `promise-tracker`, `skill-creator`, `harness-creator` и др.).
   - **Tier 2 (`antigravity-bridge/skills/<name>/SKILL.md` + лёгкие `skills/<name>/GUIDE.md`, 268 on-demand скиллов):** маркетинг, SEO/GEO, CRO, аналитика, разработка, дизайн-системы, 3D/анимации, базы данных, OSINT, аудит — не тратят базовый бюджет токенов и подгружаются роутером ровно под задачу.
2. **3-ступенчатая Decision-система выбора скиллов:**
   - Stage 1: локальный быстрый ONNX-поиск (`skill_router_head.py :8215`).
   - Stage 2: опциональный локальный FRIDA-демон (`:8216`).
   - Stage 3: облачный System One (`gemini-decision-1` через `jev_client.py --route gemini` по `GOOGLE_API_KEY`) + фолбэк `jev-1.14`.
3. **5-слойная память и граф знаний (`unified_memory_engine.py`, `graph-memory`):**
   - Команды `remember` / `recall` / `graph`, Auto-Memory v5.4 и замещение устаревших заметок.
4. **6 защитных и обучающих хуков:**
   - `SessionStart`, `PreInvocation`, `readonly-guard-hook`, `media_read_guard`, `pre-tool-workflow`, `post-tool-telemetry`, `stop-learning-gate`.
5. **Оркестратор роёв UltraCode v6.9 и MCP Code Mode.**
6. **Готовый промпт-инструкция для агента (`SETUP_PROMPT_FOR_AGENT.txt`):** скопируй и вставь в новый чат Antigravity — агент сам установит пак, настроит профиль, перенесёт твои чаты/скиллы из Claude Code в SQLite-память и проверит здоровье системы.

---

## Быстрая установка

### Способ 1 — «Отдать агенту Antigravity» (самый простой)
Распакуй архив, открой файл **`SETUP_PROMPT_FOR_AGENT.txt`**, скопируй текст и вставь в новый чат Antigravity.

### Способ 2 — Вручную через терминал

**Windows (PowerShell 5.1+):**
```powershell
Set-ExecutionPolicy Bypass -Scope Process -Force
.\install.ps1
```

**macOS / Linux:**
```bash
chmod +x install.sh
./install.sh
```

*(Доступны флаги `-TargetHome <path>` / `--target-home <path>` и `-SkipPip` / `--skip-pip`.)*

---

## Первая настройка и проверка

1. Заполни своё имя, роль и часовой пояс в `~/.gemini/GEMINI.md` (замени `{{OWNER_NAME}}` / `{{OWNER_ROLE}}`).
2. При необходимости добавь `GOOGLE_API_KEY` (и другие нужные ключи) в `~/.gemini/.credentials.master.env`.
3. Прогони проверки здоровья:
```bash
python -B ~/.gemini/antigravity-bridge/bin/agy-bridge.py health
python -B ~/.gemini/antigravity-bridge/bin/rules_size_lint.py
python -B ~/.gemini/antigravity-bridge/bin/hooks_selfcheck.py
python -B ~/.gemini/antigravity-bridge/bin/agy-bridge.py route "разбери транскрипт встречи и выпиши задачи"
```

## Откат изменений
Перед установкой `install.ps1` / `install.sh` автоматически сохраняют резервную копию прежней папки `~/.gemini` в `~/.gemini/backups/pre-pack-<timestamp>/`.
