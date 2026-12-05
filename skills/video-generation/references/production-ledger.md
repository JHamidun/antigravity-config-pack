# Журнал производства (production ledger): многошотовый фильм, микродрама, рилс из генераций

`scripts/production.py` — офлайн-учёт. Он НЕ генерирует, не ходит в сеть, не читает ключи и не подставляет модель: проверяет контракт, считает бюджет, выдаёт точный план запросов (`compile`), принимает квитанции (`record`) и говорит, что делать дальше (`resume`). Кадры, голос и музыку по-прежнему делает хаб (`run.py`, `direct_video.py`, Runway/Veo/Higgsfield, ElevenLabs). Нужен, когда у проекта больше одного шота, повторяющиеся герои и голоса, платные попытки и риск «таймаут ≠ провал». Для одного клипа хватает `run.py`.

Формат `production.json` (schema_version 1) совместим между Codex и Claude. От этого файла зависят соседние навыки (`video-factory-pipeline/scripts/story.py` грузит `scripts/production.py`).

## Старт

```bash
S=~/.gemini/config/skills/video-generation
python -B $S/scripts/production.py init ./film/production.json --profile microdrama   # или reel; отказ, если файл уже есть
python -B $S/scripts/production.py validate ./film/production.json --mode draft
python -B $S/scripts/production.py validate ./film/production.json --mode ready       # перед любой платной попыткой
python -B $S/scripts/production.py compile ./film/production.json --job shot-01-video --out ./film/plan-01.json
python -B $S/scripts/production.py record ./film/production.json --plan ./film/plan-01.json --receipt ./film/receipt-01.json
python -B $S/scripts/production.py resume ./film/production.json
```

Проект и выходы лежат вне `~/.claude`: скрипт откажет писать в `~/.claude`, `~/.agents`, `~/.brain`, `_casebook` и через symlink/junction. `init` и `--out` не перезаписывают (каждый план — новое имя); production.json заменяет только `record`, под замком `.lock` (замок упавшего процесса снимают руками после сверки, автоматически никогда). Образцы: `examples/production.synthetic.json` (вымышленный полностью заполненный шот: `draft` проходит, `ready` нет — так задумано, это не доказательство возможностей провайдера) и `examples/receipt.template.json`. `validate` возвращает код 1 при ошибках, остальные команды при отказе код 2 и JSON-ошибку в stderr.

## Что лежит в контракте

- `cast[]`: appearance, wardrobe, acting, `voice_passport_id`, `approved`, `references[{path,sha256}]`. Референс личности (нейтральный свет, анфас, профиль) держать отдельно от кинематографического света, в одном листе не смешивать.
- `locations[]`: `map`, `axis` (ось диалога), `lighting`, `materials`, approved, references.
- `voices[]` — паспорт голоса: provider, model, voice_id, settings, `delivery_prompt` (ядро подачи), pronunciation, `consistency_evidence` (слышимое подтверждение), approved. Один voice_id сам по себе не доказывает ни тембр, ни одинаковую игру.
- `dialogue[]`: speaker_id, `voice_passport_id` (должен совпасть с паспортом говорящего), `text` дословно.
- `shots[]`: cast_ids, location_id, dialogue_ids; `durations{planned_s, generated_s, edit_in_s, edit_out_s}`; `continuity{before, after, changes[{key,from,to,phase between|within,reason}]}` с плоскими ключами вида `dagny.coat`; `prompt_sections` (12 ключей ниже).
- `jobs[]`: stage (image, video, voice, music, sfx, qa, edit), `route{capability_id, provider, model, mode, tool}`, `estimate{unit, max_amount}` на попытку, `max_attempts` 1..5, `retry_authorizations[{attempt, reason, evidence}]`.
- `capabilities[]`: наблюдённый провайдер/модель/режим/инструмент, stages, aspects, `durations_s` или min/max, `max_prompt_chars`, `billing{kind paid|included|local, unit}`, `verified_at`/`expires_at` (не дольше 24 ч), `proof{source, artifact{path,sha256}}`.
- `budget{approved, approval_evidence, limits{unit: сумма}}`: пулы раздельно (доллары и кредиты Runway не складывать). Платный запрос требует approved, доказательство одобрения и положительный потолок; «включено в подписку» требует доказательства реального режима.
- `receipts[]`, `cost_ledger[]` (считается сам), `edit_manifest`, `qa_receipts` (за редактором и приёмщиком).

Пример снимка возможностей (значения подставляет только наблюдение, не память):

```json
{"id": "runway-ui", "provider": "runway", "model": "<наблюдённая>", "mode": "unlimited_ui", "tool": "<наблюдённый>",
 "verified_at": "2026-10-14T08:00:00+00:00", "expires_at": "2026-10-15T07:00:00+00:00",
 "proof": {"source": "скриншот кабинета", "artifact": {"path": "proof/runway.png", "sha256": "<sha256>"}},
 "stages": ["video"], "aspects": ["9:16"], "durations_s": [5, 12], "max_prompt_chars": 3500,
 "billing": {"kind": "included", "unit": "runway_credit"}}
```

Доказательство — файл наблюдения (ответ профиля, вывод `direct_video.py models`, скриншот кабинета), секреты и токены из него вычистить. Для `included`/`local` потолок оценки обязан быть 0.

## 12 ключей prompt_sections (точные, с учётом регистра, на ready-гейте непустые строки)

| Ключ | Содержание |
|---|---|
| `scene_context` | что происходит, зачем этот бит, кто в кадре |
| `first_frame` | что видно сразу: субъекты и мизансцена |
| `format_mode` | один непрерывный дубль или явная мультикадровая структура |
| `optics` | объектив/поле зрения, дистанция, глубина резкости |
| `camera` | мотивированное положение и движение, ось диалога сохранить |
| `action_timing` | действия по секундам внутри `planned_s` |
| `physics` | вес, контакты, движение предметов, поведение материалов |
| `sound` | атмосфера, фоли, тишина; не замена диалога |
| `music_policy` | «без музыки» явно или одобренная инструкция |
| `style` | выбранный киноязык и палитра, единые на всю сцену |
| `quality` | наблюдаемые ограничения качества, не обещания |
| `constraints` | положительные замки непрерывности и личности |

Блоки LIGHTING, AUDIO, CHARACTER ACTING в `prompt_sections` не класть: они собираются из паспортов, `sound` и `music_policy` лишь дополняют. Если ключей не хватает, ready-проверка называет их поимённо.

## Правила исполнения

- `compile` не исполнение. Смотреть и `requests`, и `blocked`: компиляция может завершиться кодом 0 без единого запроса (все задания ждут сверки). В запросе есть `request_sha256` и `idempotency_key` (на каждую попытку свой): сохранить в манифесте. Идемпотентность провайдера использовать, только если он её поддерживает; иначе сверять наблюдённый task ID до любого повтора.
- Никогда: укорачивать 12-секундный запрос до 5 с, обрезать промпт (превышение `max_prompt_chars` — ошибка, правится явно или шот делится), подменять модель или режим, приравнивать Unlimited UI к оплачиваемому API-пулу.
- Статусы квитанции: `submitted`/`unknown` — сверка по истории аккаунта, НЕ перегенерация; `failed` — следующая ограниченная попытка только с записью в `retry_authorizations` (причина и доказательство); `succeeded` — артефакт сохранён, но `quality_status=unreviewed_output_not_release`; `cancelled` — стоп (`project.cancelled=true` останавливает новые запросы, оплаченное дописывается).
- Таймаут отправки без ID: `submitted|unknown` + `remote_identity_unknown=true` + реальное `submission_evidence`; ID не выдумывать. Неизвестная стоимость пишется как null, не как ноль. Оценка — приращение у провайдера, не подписка, налоги или труд.
- Генерационная часть замораживается после первой квитанции (меняются только нарезка и QA); изменённый шот — новое задание и новый shot ID.

## Режимы маршрута (`route.mode`) у нас

- `native_tool` — инструмент, который сессия вызывает сама (встроенный или MCP: `mcp__runway-official__*`, `mcp__heygen__*`, `mcp__google-studio__*`);
- `native_api` — наш скрипт со своим ключом (`direct_video.py`, `veo_runner.py`, `runway_client.py`, `nano_banana_keyframes.py`);
- `unlimited_ui` — браузер по подписке, допустим только при наблюдённом `billing.kind=included`; перед кликом `runway-ui-submission.md`;
- `local` — ffmpeg и локальные модели.

Гейт `ready` для стадии `image`: сначала `native_tool`; другой маршрут требует `provider_exception_reason` одной строкой (например «нужны 16 референсов, gpt-image-2.5 через скрипт»). В тексте ошибки скрипт называет это «native image_gen first» (термин Codex), по смыслу это «инструмент сессии первым».

## Опции в заданиях

- Нативная картинка без ID провайдера: `native-image-receipts.md`.
- Аудиция голоса (одна попытка, до 15 с, только вымышленные герои): `voice-auditions.md`.
- Компактный промпт: `job.prompt_profile="lean-v1"` + `job.reference_bindings[]` со слотами `Image N`/`Audio N`/`Video N` и ролями appearance, spatial, first_frame, last_frame, audio, motion. Каждый активный референс обязан быть привязан; first_frame и last_frame сверяются с `continuity.before/after` через файл ревью `state_evidence{path,sha256}` (`approved:true`, `reviewer`, `role`, `reference_sha256`, `observed_state`). Метаданные в текст промпта не попадают, машинная часть лежит в `source_contract` запроса. Без этих полей запрос байт-в-байт прежний (golden-тест `tests/data/legacy-request-v1.json`).
- Запуск браузерной генерации Runway: `runway-ui-submission.md`.

## Выпуск — отдельный гейт

Журнал хэширует артефакты, но не декодирует видео и не удостоверяет правду провайдера. Выпуск — просмотр и прослушивание финального MP4 вместе со звуком (личность, игра, непрерывность пространства, точные слова, произношение, липсинк, повторный вдох и комнатный тон, титры, микс): `video-editor/scripts/media.py` для декода и листа, `video-montage/scripts/review_gate.py` для приёмки по SHA; кейсы и уроки — `video-montage/references/cinema-editing.md`. Успех у провайдера публикацию не разрешает.

## Тесты

`python -B -m unittest discover -s ~/.claude/skills/video-generation/tests -v` — офлайн, синтетика, ничего не генерирует, ключи не нужны. Проверки с настоящими провайдерами (12 с против UI и ffprobe; длинный промпт без усечения; сверка по task ID после таймаута; один актёр во всех репликах; нетронутая картинка при ADR) гонять только под явным бюджетом.
