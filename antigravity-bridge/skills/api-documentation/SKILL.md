---
name: "api-documentation"
description: "Документация API из кода: OpenAPI/Swagger, Postman, REST/GraphQL/gRPC. Триггеры: «задокументируй API». НЕ: кодбаза→openwiki; чужие репо→deepwiki"
---


# API Documentation Generator

Генерация API-документации из кода. Deliverables под запрос: OpenAPI-спека, Postman-коллекция, Markdown-reference, SDK-примеры.

## Порядок работы

1. **Найди источник правды.** FastAPI/NestJS/Spring уже отдают OpenAPI сами (FastAPI — `/openapi.json`, Swagger UI на `/docs`, ReDoc на `/redoc`) — не пиши спеку руками, если фреймворк её генерирует; вместо этого дополни код метаданными (описания, `response_model`, tags, examples), и спека обновится сама. Руками спеку пишут только для API без auto-gen (Flask, Express без декораторов, чужой сервис).
2. **OpenAPI — первичный формат.** Из него выводятся остальные: Postman-коллекция, Markdown, интерактивные доки. Не поддерживай два источника правды параллельно.
3. **Postman из OpenAPI** — не руками:
   ```bash
   npx openapi-to-postman -s openapi.yaml -o postman-collection.json -p
   ```
   В коллекцию добавь: переменные `base_url`/`auth_token`, auth на уровне коллекции, test-скрипт логина, который сохраняет токен в environment (`pm.environment.set('auth_token', ...)`) — иначе коллекция бесполезна для живого прогона.
4. **Интерактивные доки** без бэкенда — одна HTML-страница с ReDoc: `<redoc spec-url='/openapi.json'>` + `https://cdn.jsdelivr.net/npm/redoc@latest/bundles/redoc.standalone.js`.

## Чеклист полноты Markdown-reference

Документация без этих разделов считается неполной — по каждому эндпоинту читатель должен суметь сделать запрос, не заглядывая в код:

- Base URL и аутентификация (как получить токен — рабочий curl, не абстракция).
- Для каждого эндпоинта: таблица параметров (тип, required, default, ограничения), пример запроса curl, пример успешного ответа JSON, **и error-ответы с телами** — 400/401/409 с реальным форматом `details`, не просто список кодов.
- Единый формат ошибок (`error`/`message`/`details`) — описан один раз, эндпоинты на него ссылаются.
- Rate limits с заголовками `X-RateLimit-*` и телом ответа при превышении, если API их имеет.
- Webhooks: подписка + формат payload, если есть.
- SDK-сниппеты для языков клиентов (обычно TS + Python).
- Changelog с semver.

## Качество

- Каждый пример — проверенный: прогони curl/запрос перед включением в доки, не публикуй ожидаемое как проверенное.
- Валидация спеки перед сдачей: `npx @apidevtools/swagger-cli validate openapi.yaml` (или swagger-editor).
- Спека и код не должны расходиться: если API auto-gen — доки правятся в коде; если ручная спека — добавь в отчёт, где она лежит и что её надо обновлять вместе с эндпоинтами.
