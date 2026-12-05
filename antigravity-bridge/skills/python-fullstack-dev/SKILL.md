---
name: "python-fullstack-dev"
description: "Пишет и правит Python: дефолты FastAPI/Django, ruff+mypy, pytest, чеклист N+1 и гонок. Триггеры: «напиши на питоне», «поправь питон-код». НЕ Telegram-бот→telegram-bot-toolkit"
---


# Python Full-Stack Development

Дефолты стека, когда проект не диктует иное:

- Python 3.11+, `pyproject.toml`; окружение — `uv` (быстрее pip), иначе venv/poetry.
- Линт и типы: ruff + black (line-length 100), mypy strict.
- FastAPI — async-first: SQLAlchemy 2.0 (`Mapped`/`mapped_column`, `async_sessionmaker(expire_on_commit=False)`), Pydantic v2 (`from_attributes = True`; `orm_mode` — это v1, в v2 не работает).
- Тесты: pytest + pytest-asyncio, `httpx.AsyncClient`, in-memory `sqlite+aiosqlite`, подмена зависимости БД через `app.dependency_overrides`.

## Чеклист перед сдачей

Ошибки, которые компилируются и проходят happy-path, но стреляют под нагрузкой:

- **N+1**: `select_related`/`prefetch_related` (Django), `selectinload` (SQLAlchemy) — цикл по queryset с обращением к relation без них делает запрос на каждую строку.
- **Гонки на инкрементах**: `F('stock') - 1` или `select_for_update()` внутри `transaction.atomic()` — read-modify-write без блокировки теряет обновления при параллельных запросах.
- **Большие выборки**: `.iterator(chunk_size=…)` или пагинация; `list(queryset)` на миллионах строк съедает память.
- Индексы на полях фильтрации и сортировки; composite-индекс для частых пар.
- Docker: non-root user, `pip --no-cache-dir`.

После правок — quality gates из `rules/quality-gates.md` (type-check, build, tests).

## Смежные навыки

Telegram-боты → `telegram-bot-toolkit` · схема БД → `database-design` · RAG/эмбеддинги → `pgvector-rag` · деплой на your-server → `runbook`.
