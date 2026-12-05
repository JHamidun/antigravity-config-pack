---
name: "elephant-goldfish"
description: "Проектирование ТЗ/спек по методу Google Elephant-Goldfish: Слон пишет спеку с контекстом, Золотая рыбка атакует без контекста. Триггеры: «сделай спеку», «проверь ТЗ золотой рыбкой», «egm»"
---


# Метод Google Elephant-Goldfish (`elephant-goldfish`)

Архитектурный паттерн разработки спецификаций и технических заданий (Design Docs / Specs) с разделением ролей на **Слона (`Elephant` — контекстный автор)** и **Золотую рыбку (`Goldfish` — эфемерный критик с нулевым контекстом)**.

Главная проблема при написании ТЗ в диалоге с LLM: автор и модель разделяют «скрытый контекст беседы» (неявные договорённости, историю отладки, допущения о структуре БД). В результате спека кажется полной автору, но воркер или субагент без истории чата строит не то. **Золотая рыбка** получает **ТОЛЬКО текст спеки** (и при необходимости read-only дерево файлов) с чистой памятью (`--no-session-persistence`, `stdin=DEVNULL`) и беспощадно вскрывает пропущенные инварианты, теневые ветки данных и двусмысленные контракты **до написания первой строчки кода**.

---

## 1. Трёхфазный цикл EGM (`Draft -> Goldfish Review -> Align`)

| Фаза | Роль | Контекст | Инструмент / Артефакт |
|---|---|---|---|
| **1. `egm-draft`** | **Слон (`Elephant`)** | Полный контекст: `recall`, история чата, граф памяти, `memory_brief.py`, кодбаза | Пишет черновик спеки по стандарту [egm-spec-standard.md](references/egm-spec-standard.md) |
| **2. `egm-review`** | **Золотая рыбка (`Goldfish`)** | **СТРОГО НУЛЕВОЙ** (без истории чата, без памяти, только файл спеки) | Запускает [run_goldfish_review.py](scripts/run_goldfish_review.py) с промптами из [goldfish-critic-prompts.md](references/goldfish-critic-prompts.md) через **Claude Opus 5.5 Ultra** (`@bridge opus`) или **GPT-6 Astra Ultra** (`@bridge astra`) |
| **3. `egm-align`** | **Слон (`Elephant`)** | Спека + отчёт Золотой рыбки | Закрывает все `BLOCKING` и `AMBIGUOUS` находки прямо в тексте спеки и перезапускает `run_goldfish_review.py` до вердикта `VERDICT: PASS` |

---

## 2. Быстрый старт (CLI)

```powershell
# 1. Прогон спеки через Золотую рыбку на Claude Opus 5.5 Ultra (дефолт)
python "~/.gemini/config/skills\elephant-goldfish\scripts\run_goldfish_review.py" `
  --spec "C:\path\to\SPEC.md" `
  --engine opus `
  --out "C:\path\to\SPEC.goldfish-review.md"

# 2. Двойной кросс-аудит (Opus 5.5 Ultra + GPT-6 Astra Ultra) с проверкой путей в репозитории
python "~/.gemini/config/skills\elephant-goldfish\scripts\run_goldfish_review.py" `
  --spec "C:\path\to\SPEC.md" `
  --engine both `
  --codebase-root "C:\path\to\repo" `
  --lens all `
  --strict `
  --out "C:\path\to\SPEC.goldfish-review.md"

# 3. Проверка сборки промпта без вызова модели (dry-run)
python "~/.gemini/config/skills\elephant-goldfish\scripts\run_goldfish_review.py" `
  --spec "C:\path\to\SPEC.md" `
  --dry-run
```

---

## 3. Обязательные разделы спеки Слона (`egm-spec-standard.md`)

Каждая спека перед отправкой Золотой рыбке обязана содержать 8 разделов из [egm-spec-standard.md](references/egm-spec-standard.md):
1. **Context & Problem Statement** — какую боль решаем и цена бездействия (без ссылок на «см. выше в чате»).
2. **Goals & Explicit Non-Goals** — измеряемые цели и жёсткие границы того, что **НЕ** делаем.
3. **Critical User Journeys (CUJs)** — сквозные сценарии в формате `Given / When / Then` + негативные сценарии.
4. **System Architecture & Data Contracts** — точные схемы JSON/SQL/TypeScript/Pydantic, коды ошибок и идемпотентность.
5. **Shadow Paths & Failure Modes** — таблица отказов (`Happy Path`, `Nil/Empty`, `Upstream Timeout/429/5xx`, `Concurrent Write`, `Rollback`).
6. **Exact File Manifest** — полный список создаваемых и изменяемых файлов с указанием функций/классов (никаких `TBD` или «где-то в `utils`»).
7. **Security & Trust Boundaries** — валидация входов, секреты из `.credentials.master.env`, LLM Output Trust Boundary.
8. **Verification Oracle** — конкретные команды сборки, тестов и внешних проверок, которые докажут готовность.

---

## 4. Критерии вердикта Золотой рыбки (`goldfish-critic-prompts.md`)

Золотая рыбка классифицирует каждую дыру в ТЗ по 4 категориям из [goldfish-critic-prompts.md](references/goldfish-critic-prompts.md):
- **`[BLOCKING]`** — воркер без истории чата гарантированно ошибётся или остановится (пропущен путь к файлу, не описана схема ответа, противоречие между разделами).
- **`[UNSTATED_ASSUMPTION]`** — спека опирается на невысказанное знание из головы автора («используем стандартный токен», «берём текущую таблицу»).
- **`[MISSING_FAILURE_MODE]`** — описан только Happy Path; не сказано, что делать при таймауте, пустом входе, дубле или падении внешнего API.
- **`[AMBIGUOUS_CONTRACT]`** — размытые формулировки («быстро», «удобно», «при необходимости», `TBD`, `etc.`).

Передача спеки в разработку (`invoke_subagent` / `agent-swarm`) разрешается **только после `VERDICT: PASS` (0 `BLOCKING`)**.

---

## 5. Связанные навыки

- Продуктовые PRD и приоритизация P0/P1/P2: [GUIDE.md](../feature-spec/GUIDE.md) (`feature-spec`)
- Мультимодельный рой и консилиум (Opus 5.5 + GPT-6 Astra + Gemini 3.1 Pro): [SKILL.md](../agent-swarm/SKILL.md) (`agent-swarm`)

## Known Gotchas (Auto-Learned)

- **[2026-11-05] Global Python 3.13 httpx clashes with Starlette TestClient (__init__ got unexpected keyword argument 'app') when running FastAPI E2E spec tests** → **Fix:** Always run FastAPI E2E tests via the project venv: ~/projects/app -m pytest
