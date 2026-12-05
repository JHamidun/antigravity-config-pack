---
name: "database-design"
description: "Схема БД, миграции, оптимизация запросов: PostgreSQL, MongoDB, Redis; нормализация, индексы. Триггеры: «дизайн базы», «оптимизируй запрос»"
---


# Database Design & Optimization

Проектирование схем, миграции, оптимизация запросов для SQL и NoSQL. Синтаксис SQL, нормализация и ORM — рабочие знания модели; ниже только дисциплина, которую легко срезать в спешке, и проектные справочники.

## Чеклист дисциплины

- **Индексы на каждый foreign key**; в композитном индексе самый селективный столбец первым — индекс `(a, b)` работает для `WHERE a` и `WHERE a AND b`, но не для одинокого `WHERE b`.
- **Публичные ID — UUID**, автоинкремент наружу не отдавать (перечислим базу по номерам).
- **Soft delete** (`deleted_at`) вместо физического удаления + partial index `WHERE deleted_at IS NULL`.
- **`created_at`/`updated_at` везде** (updated_at — триггером, не приложением).
- **Цены и суммы в строках заказа — снапшотом** (`unit_price` на момент заказа): нормализация без снапшота теряет историческую цену при апдейте продукта.
- **Production-миграция с NOT NULL — в три шага**: добавить nullable → backfill → alter NOT NULL. Одним шагом — лок таблицы и падение под нагрузкой.
- **Пагинация глубже пары тысяч строк — только cursor-based** (`WHERE (created_at, id) < (…, …)`): OFFSET сканирует и выбрасывает все пропускаемые строки.
- **N+1 ловить и чинить eager-загрузкой** (joinedload / prefetch_related / include); диагноз — EXPLAIN ANALYZE и pg_stat_statements.
- **MongoDB**: embed для 1-к-немногим и редко меняющегося; reference для 1-ко-многим и часто меняющегося.
- **Транзакции на multi-table update; кеш дорогих запросов в Redis — с явной инвалидацией при записи.**
- Backup: daily + WAL archiving; регулярный VACUUM.

## Framework-интеграция БД (boilerplate, /setup-db)

Готовые шаблоны подключения БД к фреймворкам — `references/framework-db-boilerplate.md`
(вынесено из команды /setup-db 2026-08-17): PostgreSQL (FastAPI+SQLAlchemy sync/async,
Django ORM, Express+TypeORM, Express+Prisma, NestJS+TypeORM, Go+GORM), MongoDB
(Mongoose, Motor), Redis-кэш, docker-compose для всех БД, .env.example, seed-скрипты,
миграции per-framework, best practices. Команда `/setup-db <db> <framework>` — тонкая
обёртка над этим референсом.

⚠️ **MySQL и SQLite в референсе покрыты НЕ полностью.** `/setup-db` принимает их
аргументом (и даже приводит примерами `/setup-db mysql django`, `/setup-db sqlite
fastapi`), но per-framework секций у них в референсе нет — есть только сервис в
`docker-compose.yml` и переменные в `.env.example`. Секции «Setup» написаны для
PostgreSQL, MongoDB и Redis. Для MySQL/SQLite бери ближайшую по фреймворку
PostgreSQL-секцию и меняй драйвер и DSN, а не ищи готовую.

## Аналитический SQL (запросы к данным)

Всё про **чтение данных** — `references/analytics-sql-playbook.md`: SQLite (FTS5 + BM25-ранжирование, оконные функции,
json_extract, ATTACH нескольких баз, PRAGMA для скорости, таблица отличий от Postgres и три
грабли — алиас ломает FTS5, `LIKE`/`lower()` не знают кириллицы, `SUM(CASE)` без ELSE даёт NULL),
аналитический диалект PostgreSQL, агрегации MongoDB с картой соответствий SQL→pipeline,
универсальные паттерны (CTE-шаги, когортное удержание, воронка, дедупликация, оконные функции)
и разбор упавшего запроса. SQLite-раздел включает проверенные паттерны FTS5 и графовых таблиц.

## ER-диаграммы из схемы (liam)

`@liam-hq/cli` — интерактивные ER-диаграммы (React Flow, HTML) из Prisma/PostgreSQL/drizzle-схем. Работает через `npx`, ставить ничего не нужно.

**Prisma (одиночный файл):**
```bash
npx -y @liam-hq/cli@latest erd build --input schema.prisma --format prisma --output-dir liam-erd
```

**Postgres по URL (любые live-БД):**
```bash
npx -y @liam-hq/cli@latest erd build --input "postgresql://user:pass@host:5432/db" --format postgres --output-dir liam-erd
```
Форматы: `prisma | postgres | drizzle | schemarb | tbls | liam`. Для Drizzle/Postgres — либо `--format drizzle` на schema-файлы, либо `pg_dump --schema-only > dump.sql` и `--format postgres`.

**Вывод:** `--output-dir` (дефолт `dist/`) — index.html + schema.json + assets. Открывать ТОЛЬКО через HTTP (file:// не работает):
```bash
npx http-server -c-1 liam-erd/
```

**Гочи (Windows / Prisma 7 multi-file):**
- Абсолютный Windows-путь с глобом (`C:/...*.prisma`) → `ERROR: fetch failed`. Запускай из директории схемы с относительным путём.
- Bundled Prisma 6.8.2 не понимает multi-file schema и generator `provider = "prisma-client"` (Prisma 7): конкатенируй файлы в один temp `merged.prisma`, замени generator на `prisma-client-js` и добавь `url = env("DATABASE_URL")` в datasource — затем build проходит.

**Когда полезно:** ревью схемы перед миграцией, онбординг в чужую БД, проверка связей после новых моделей, скриншот диаграммы в документацию/КП.
