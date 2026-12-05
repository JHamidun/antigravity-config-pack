---
name: "yandex-forms"
description: "Яндекс Формы программно: создать опрос, анкету или форму заявки через forms.yandex.net. Триггеры: «сделай яндекс форму», «создай опрос в яндексе». НЕ: Метрика/Диск/Директ→yandex; Google Forms→google-workspace"
---


# Yandex Forms — программное создание форм

Создаёт опросы в Яндекс Формах целиком из кода: блоки-заголовки, короткий/длинный текст,
один вариант (radio), несколько вариантов (checkbox), выпадающий список, шкалы 1–5,
обязательные поля. Публикует и отдаёт ссылку для заполнения.

## Когда использовать
- Нужно быстро собрать опрос/анкету (часто — входной опрос «ИИ-амбассадоры» под клиента).
- Нужно несколько форм одинакового формата под разные аудитории/компании.
- Нужна именно нативная Яндекс Форма (не Google Forms, не PDF, не Word).

## Эталонный формат «ИИ-амбассадоры» (7 блоков)
1. О себе (ФИО, email, должность, направление, роль)
2. Текущий уровень ИИ (частота, инструменты, самооценка-шкала, барьеры)
3. Рутина и задачи для ИИ (топ-задачи, часы рутины, «агент мечты», метрики)
4. Безопасность и границы ИИ (чувствительные данные, что НЕ доверять ИИ, важность фактчека)
5. Ожидания от программы (что получить, готовность в углублённый трек/амбассадорство)
6. Формат и время (часы, время суток, очно/онлайн/гибрид, самостоятельные задания)
7. Свободное (пожелания, опасения)

Под клиента меняются списки: `directions` (направления), `tools` (инструменты),
`tasks` (задачи), `metrics` (метрики). Текст блоков — постоянный.

---

## ПУТЬ 1 — Gateway через браузер (основной, работает)

Аутентификация — НЕ статический токен, а **сессия залогиненного браузера**
(cookies Яндекс 360) + CSRF-токен из `window.__DATA__.csrfToken`. Поэтому форма
строится через `chrome-devtools` MCP (`evaluate_script`) в Chrome, где выполнен вход
в аккаунт user@your-domain.invalid.

### Шаги
1. Убедись, что в управляемом chrome-devtools Chrome выполнен вход на forms.yandex.ru
   (аккаунт user@your-domain.invalid, Яндекс 360). Если нет — пользователь логинится вручную.
2. `navigate_page` → `https://forms.yandex.ru/admin/` (чтобы был свежий `window.__DATA__.csrfToken`).
3. Проверь сессию:
   ```js
   () => ({csrf: !!(window.__DATA__&&window.__DATA__.csrfToken), login: window.__DATA__.user&&window.__DATA__.user.login})
   ```
4. Запусти билдер из `scripts/yandex_form_builder.js` через `evaluate_script` — он целиком
   self-contained: создаёт форму, ставит имя, добавляет вопросы, публикует, возвращает
   `{surveyId, fill, ok, errs}`. Заполни массив `items` своим опросом (DSL ниже).
5. **Открой публичную ссылку и посмотри скриншотом** — API отвечает 200 и тогда, когда форма собрана не так.

### ГРАБЛЯ 20.09.2026: путь шлюза теперь с префиксом `/admin`

`POST /gateway/root/form/<метод>` отвечает `404 UNKNOWN_SERVICE_ACTION` на ЛЮБОЙ метод — выглядит как
«методы опять переименовали», хотя дело в пути. Рабочий путь: **`/admin/gateway/root/form/<метод>`**
(подсмотрено в `list_network_requests` на `/admin/<id>/notifications`: getHooks, getMacros, getQuestions,
getFallenIntegrations, getSurveyInfo — все с префиксом). Проверять путь ДО того, как решать, что метод мёртв.

`addSubscription` (проверено 20.09.2026 на двух формах, обе вернули 200 и подписка `active: true`):
`{surveyId, groupId, integration:{type:"http", method:"post", url:"https://api.telegram.org/bot<TOKEN>/sendMessage",
headers:[{name:"Content-Type", value:"application/json", only_with_value:false}], body:"<JSON строкой>",
variables:[{id:<24 hex>, type:"form.questions_answers", filters:["json"], only_with_value:true, questions:{all:true}},
{id:<24 hex>, type:"form.answer_url"}], active:true}}`. `groupId` берётся из `getHooks` — у формы уже есть
«Группа действий» с выключенной почтовой подпиской, свою группу заводить не нужно.

### ГРАБЛЯ 14.09.2026: gateway сменил методы — ошибки молчат
- `getSurveyData` / `updateSurveyData` → `UNKNOWN_SERVICE_ACTION`; билдер проглатывал ответ, и форма публиковалась с заголовком «Новая форма». Рабочее: `getSurveyInfo {surveyId}` и `updateSurveyInfo {surveyId, surveyInfo:{name, texts:{title, subtitle, …}}}` — `texts.title/subtitle` это экран «Спасибо» после отправки.
- Секция `statement_…` больше не отображается текстом — это обычное поле с инпутом. Удаление вопроса: `deleteSurveyQuestion {surveyId, questionId}`.
- `createFormFromTemplate` чаще раза в ~10 секунд → 400 `value_error.too_often`; между формами ждать.
- Узнать актуальные имена методов: открыть `/admin/<id>/edit` и посмотреть `list_network_requests` (fetch) — там видны `…/gateway/root/form/<метод>`.

### Уведомление в Telegram о новом ответе (проверено 14.09.2026)
Сервер не нужен: интеграция формы сама вызывает Bot API.
- Вкладка «Интеграции» живёт по адресу `/admin/<id>/notifications`, а не `/integrations`. История — `/admin/notifications-history?survey=<id>`.
- Gateway: `getHooks {surveyId}` (группы и подписки), `addSubscription {surveyId, groupId, integration}`, `updateSubscription {surveyId, groupId, subscriptionId, integration}`, `getMacros` (типы переменных).
- Подписка: `{type:'http', method:'post', url:'https://api.telegram.org/bot<TOKEN>/sendMessage', headers:[{name:'Content-Type', value:'application/json', only_with_value:false}], body:'{"chat_id": <id>, "disable_web_page_preview": true, "text": "Заголовок\\n\\n{VAR}\\n\\nОтвет: {URL}"}', variables:[{id:VAR, type:'form.questions_answers', filters:['json'], only_with_value:true, questions:{all:true}}, {id:URL, type:'form.answer_url'}]}`. `id` переменной — любые 24 hex-символа.
- Грабли:
  - `questions` — объект `{all:true}`. Массив id отвечает «must be object», а ключ `arguments` сервер игнорирует («Поле должно быть заполнено»).
  - Без фильтра `json` многострочный ответ ломает тело: переносы и кавычки идут в JSON как есть. С фильтром `"так"`, `&`, `%` и перенос дошли целыми.
  - Форма шлёт запросы только по IPv6. У api.telegram.org IPv6-адрес есть; у своего приёмника его нужно проверить заранее.
  - В интерфейсе подпись «Заголовки» есть и в блоке «Почта»: селектор от неё попадает в поля адреса и тела. Привязываться к «Тело запроса».
  - Официальный REST на личных формах отвечает «Требуется организация». Gateway работает через сессию браузера.

### DSL вопросов (массив `items`)
```
['S','Текст блока-заголовка ИЛИ интро']                 // ⚠️ С 14.09.2026 НЕ display-only — становится полем «Короткий ответ» с пустым инпутом. Интро не делать; нужен — удалить потом deleteSurveyQuestion
['T','Вопрос', required?, 'подсказка?']                  // короткий текст
['P','Вопрос', required?, 'подсказка?']                  // абзац (длинный текст)
['R','Вопрос', ['опция1','опция2',...], required?]       // ОДИН вариант (radio)
['C','Вопрос', ['опция1','опция2',...], required?]       // НЕСКОЛЬКО вариантов (checkbox)
['SC','Вопрос','подпись-1','подпись-5', required?]       // шкала 1–5 (radio 1..5)
```
Для «Другое» просто добавь строку `'Другое'` в список опций.

### ГРАБЛЯ: «Другое» НЕ открывает поле для ввода
У Яндекс.Форм **нет** нативного инлайн-«Другое» с текстовым полем (в отличие от Google
Forms) — ни в конструкторе (кнопка «Добавить вариант "Другое"» отсутствует), ни в
gateway/официальной схеме (у опции только `{id,text,key,hidden}`, флага own-answer нет;
`modify_choices` — это сортировка natural/sort/shuffle, НЕ «свой ответ»). Опция `'Другое'`
остаётся обычным невводимым пунктом.
**Паттерн-обходка (проверено):** сразу ПОСЛЕ вопроса с «Другое» добавляй отдельное
необязательное короткое поле `['T','Если отметили «Другое» — впишите свой вариант', false]`.
Если нужен более чистый UX (поле появляется только при выборе «Другое») — это делается через
«Условия показа» вопроса, но их gateway-структура пока не реверсилась.

### КЛЮЧЕВАЯ ГРАБЛЯ (reverse-engineered)
- Тип вопроса задаётся полем `view`:
  - один вариант → `view:'radio',  widget:'radio'`
  - **несколько вариантов → `view:'checks', widget:'checkbox'`**  ← НЕ `'checkbox'`!
    Если послать `view:'checkbox'`, сервер молча коэрсит вопрос в `radio`.
  - выпадающий список → `view:'select'` (см. references)
- Секция-заголовок = обычный `type:'text', view:'textinput'`, но с ключом-префиксом
  `statement_…` (не `answer_short_text_…`). Именно префикс ключа делает его display-only.
- Короткий текст: ключ `answer_short_text_…`; абзац: `type:'text',view:'textarea'`, ключ
  `answer_long_text_…`; выбор: ключ `answer_choices_…`; опция: `{id, text, key}` где `key`
  — просто число-строка (без префикса).
- `id` — целые, `key` опций — 16-значные числовые строки. Генерируй уникально.

Полный список методов и схемы — в `references/gateway_api.md`.

---

## ПУТЬ 2 — Официальный REST API (если будет org id + scope)

База: `https://api.forms.yandex.net/v1` (57 методов, OpenApi сохранён в
`~/projects/your-workspace/yandex_forms_ref/openapi_official.json`).
Нужно: OAuth-токен со scope `forms:write` + заголовок `X-Org-Id` (Яндекс 360) или
`X-Cloud-Org-Id` (Cloud). Текущий `YANDEX_OAUTH_TOKEN` отдаёт `/v1/users/me/`
(user@your-domain.invalid, cloud_uid YOUR_CLOUD_UID), но без `forms:write`+orgId
создание форм возвращает 401/403. Когда токен будет — см. `references/official_api.md`.

---

## Файлы
- `scripts/yandex_form_builder.js` — self-contained билдер для evaluate_script (Путь 1).
- `references/gateway_api.md` — полный реверс внутреннего gateway (методы + схемы вопросов).
- `references/official_api.md` — требования и эндпоинты официального API (Путь 2).
- `references/spec_examples.md` — готовые spec'и под клиентов (ClientCompany, ClientB, и т.п.).

## Доступ / креды
В `~/.claude/.credentials.master.env` (секция `# === YANDEX FORMS ===`):
- `YANDEX_OAUTH_TOKEN` — OAuth Яндекса (есть; для офиц. API нужен доп. scope forms:write).
- Метод Путь 1 описан там же: gateway-endpoint + auth через cookie-сессию браузера
  + `window.__DATA__.csrfToken`. Статического ключа для Путь 1 НЕТ — это by design.
