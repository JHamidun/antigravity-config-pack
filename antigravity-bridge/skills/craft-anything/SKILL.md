---
name: "craft-anything"
description: "Craft Anything v0.3.0 (315 tools): реверс и создание клонов десктопных/веб-приложений, игр и бинарников (Electron, Tauri, Rust/TS). Триггеры: «craft anything», «склонируй программу», «реверс бинарника». Веб→site-deconstruct"
recommended_model: "claude-opus-5-5"
---


# Craft Anything (`craft-anything` v0.3.0 — 315 Deep Reverse & Rebuild Tools)

Полный стек автоматического изучения оригинала (бинарник, установщик, веб-приложение, игра, пакет уровня Adobe) и сборки чистой open-source замены на выбранном движке/языке с итеративной проверкой паритета.

## Установленная инфраструктура (на `D:\` и в PATH)
- **CLI & Мост MCP (315 инструментов в `deep_mode = true`)**:
  - `~\.local\bin\craft-anything-cli.exe` (портативный релиз `~/tools\craft-anything\craft-anything-0.3.0-windows-x64-portable\craft-anything-cli.exe`)
  - Десктопный GUI (Electron): `~\.local\bin\craft-anything.exe`
  - Исходники репо: `./work\craft-anything`
  - Рабочая папка проектов: `./work\craft-projects`
- **Настроенные AI-бэкенды (`craft-anything-cli config get`)**:
  - `Claude Code` (`~\.local\bin\claude.exe`, `model = opus`, назначен `builder` по умолчанию, $0 по пулу подписок Max 20x)
  - `Codex` (`~\.local\bin\codex.exe`, `gpt-6-astra`)

## Быстрый старт через CLI-обёртку навыка

```powershell
# 1. Проверить статус, 315 инструментов и подключённые бэкенды (Opus 5.5 + Codex)
python "~/.gemini/config/skills\craft-anything\scripts\craft_cli.py" status

# 2. Триаж цели (бинарник .exe/.dll, папка установленной программы, URL или репо)
python "~/.gemini/config/skills\craft-anything\scripts\craft_cli.py" triage --target "D:\path\to\app.exe"

# 3. Поиск по 315 встроенным инструментам реверса/сборки (ghidra, radare2, pe, strings, ui, ast, shader, audio, parity...)
python "~/.gemini/config/skills\craft-anything\scripts\craft_cli.py" tools --search "ui"

# 4. Запустить полный цикл клонирования / создания open-source замены через Opus 5.5
python "~/.gemini/config/skills\craft-anything\scripts\craft_cli.py" craft --name "mini-lightroom" --target "D:\path\to\target" --stack "tauri-react-rust"
```

## Прямые команды `craft-anything-cli.exe`
- `craft-anything-cli.exe status` — сводка конфигурации и активного `builder` (`Claude Code` / `opus`).
- `craft-anything-cli.exe tools` — список всех 315 инструментов (`deep_mode = true`).
- `craft-anything-cli.exe triage <path>` — автоматический разбор архитектуры бинарника/приложения (UI-фреймворк, форматы файлов, зависимости, API, шейдеры).
- `craft-anything-cli.exe mcp` — запуск Craft Anything как MCP-сервера для прямой подачи всех 315 инструментов внутрь сессии `claude.exe` (Opus 5.5 Ultra).

## Связка с `site-deconstruct`
- Если цель — **живой веб-сайт / лендинг / WebGL-сцена по URL**: используй `site-deconstruct` (`extract_design_tokens.py`, `sweep.py`, `parity.py`, `imgdiff.py`) совместно с `craft-anything` для генерации бэкенда и бизнес-логики.
- Если цель — **десктопный софт, игра, закрытое приложение или сложный редактор**: начинай с `craft_cli.py triage` → декомпозиция модулей → сборка роем `opus-subagent`.
