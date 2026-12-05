---
name: "paper-collage-video"
description: "Бумажный коллаж-ролик 9:16 на Remotion: вырезки и фото движутся сами, субтитры по словам, плёнка, CTA. Триггеры: «бумажный анонс», «ролик из вырезок», «коллаж-приглашение». НЕ: промо UI→video-shotcraft; скетч→sketch-course-video; мультик→code-cartoon; AI-видео→video-generation"
recommended_model: "claude-opus-5-5"
---


# Paper Collage Video — бумажный коллаж-ролик кодом

## Когда использовать

- **Узкий визуальный формат 9:16 на Remotion**: короткий анонс, сторис-приглашение или промо-ролик из анимированных бумажных вырезок и фото с покадровыми субтитрами по словам озвучки и CTA.
- Триггеры: «бумажный анонс», «ролик из вырезок», «коллаж-приглашение», «бумажный коллаж 9:16».

Ролик 1080×1920, 25 fps, целиком React-сцены Remotion. Каждая вырезка (человек, робот, ноутбук, плашка) входит, проскакивает, тормозит
и уходит по своим ключам; «панорама одной картинки» здесь брак. Текст нативный, субтитры считаются по словам озвучки, сверху лежит
плёнка (зерно, царапины, пыль), звуки бумаги синтезируются. Навык = готовый проект-шаблон + скрипты проверки; рендерит Remotion, не он сам.

## Три готовые композиции

| ID | Что это | Берёт из `public/` |
| --- | --- | --- |
| `Oct16Dynamic` | приглашение, 8 битов: intro, date, tasks, tool, cases, questions, discussion, cta | `ai-ready/manifest.json`, `oct16-v2/timing.json`, `oct16-v2/{hero-chair,robot-runner}.png` |
| `ReadyCollageMotionV9` | образовательный ролик, 10 битов: hook … finale; «прототип» интерфейса нарисован кодом, одна вставка `phone-action.mp4` | `ai-ready-v4/timing.json`, `ai-ready-v9/*`, `film-wear-v6/`, `film-wear-v8/` |
| `ProjectCtaV10` | хвост: заголовок, оффер, URL, подсказка; 175…1500 кадров | `manifest.cta`, `ai-ready-v10/cta-timing.json` |

Каталоги и ID — контракт совместимости (история проектов 16 октября и V10), а не имена моделей. Имя, роль, дата, оффер, URL, логотип и шрифты —
только из `manifest.json`; в сцены ничего личного не вшито. Заголовки меняет `manifest.copy`, остальное — React-исходник. Тексты сцен — русский
пример: V9 — учебный сценарий «проверка готового продукта», не универсальный маркетинг; под свой оффер перепиши слова и действия, не клей логотип.

## Порядок работы

1. Прочитай материалы; спрашивай только недостающее: аудитория и результат, подтверждённые дата/оффер, формат, голос с согласием, CTA, референс, свои ассеты,
   право на платную генерацию. Цены, даты, отзывы не выдумывать.
2. Проект копируется из `assets/remotion-project` в `./video-jobs/<ГГГГ-ММ-ДД>-<slug>/` (скрипты откажутся писать в папку навыка и в `~/.claude`).
   Пакеты и браузер общие с sketch-course-video: `./video-jobs/_runtime/node_modules` (Remotion, React и TypeScript тех же версий, что в `package.json`) и
   `…/node_modules/.remotion/chrome-headless-shell/win64/chrome-headless-shell-win64/chrome-headless-shell.exe`. Ничего не скачивается.
3. Бит-лист до кода: текст на экране, фраза диктора, действие, роли ассетов, переход, звук, факт-источник, удержание CTA. Действие объясняет мысль:
   документы въезжают в калькулятор → считается; панорама иллюстрации независимого движения не даёт. [assets-and-motion.md](references/assets-and-motion.md).
4. Ассеты — отдельные прозрачные позы (skill `image-generation` или свои фото). Смотреть настоящий альфа-канал и кроп, править `trim`; окно кропа не пускает
   соседнюю ячейку атласа. Контур generated-prop берётся от ТЕКУЩЕЙ картинки (`clipPath` в `src/asset-config.json`), чужой контур не переносить.
   Текстуры только свои, лицензированные или процедурные: вырезанные из чужого ролика не брать. Шрифты и логотип с проверенной лицензией (в навыке их нет).
   Контракт входов и роли вырезок: [project-contract.md](references/project-contract.md).
5. Голос и звук: `elevenlabs` в рамках разрешённого. Исходное аудио, символьное выравнивание и пары «показать|сказать» держать вместе
   (`elevenlabs/scripts/alignment_audio.py prepare|finish|stitch`, есть после обновления того навыка). Один темп один раз: не складывать скорость провайдера с
   локальным ускорением, времена слов делить на тот же коэффициент ровно один раз, дыхание не резать. `manifest.audio.narration` = готовый микс.
   Приглашение: `scripts/mix_invitation.py` (35 синтезированных звуков, приглушение музыки под голос, ничего не нормализует и не клиппирует молча).
   Для русской озвучки ElevenLabs v4 обязателен двухконтурный audio QA до рендера: (1) `./video-jobs/story-talk/tools/stress_audit.py` + (2) прямое прослушивание компактного 48k mono MP3 (`22050 Hz`, `< 500 КБ` в `scratch/`) через `read_file` (см. `elevenlabs/references/v4-russian-stress-and-tempo.md`).
6. Сначала проба на синтетике, потом боевые ассеты (команды ниже). Стопкадры по каждому биту смотреть глазами (Read), не по коду выхода.
7. Финал: нативный `remotion render` или `render_project.mjs --mode full`. Утверждённый фильм + CTA-хвост → `scripts/assemble_cta.py` (границу кадров назвать явно).
   Файл проверить (`video-editor/scripts/media.py`, когда установлен; для таймкодов skill `watch-video`) и посмотреть и послушать ВЕСЬ ролик.
   Проба и выборочные кадры одобрением не считаются. Публикация и загрузка отдельный шаг и только по «ок» владельца.

## Команды

```bash
J=./video-jobs/<ГГГГ-ММ-ДД>-<slug>
export PAPER_COLLAGE_MODULES=./video-jobs/_runtime/node_modules
export PAPER_COLLAGE_CHROME="$PAPER_COLLAGE_MODULES/.remotion/chrome-headless-shell/win64/chrome-headless-shell-win64/chrome-headless-shell.exe"
mkdir -p $J && cp -r ~/.gemini/config/skills/paper-collage-video/assets/remotion-project $J/project
python -B ~/.gemini/config/skills/paper-collage-video/scripts/make_fixture.py --project $J/project      # только проба: грубая синтетика; public/ обязан быть пустым, боевое не трогает
node ~/.gemini/config/skills/paper-collage-video/scripts/typecheck.mjs --project $J/project            # tsc strict, 0 ошибок
node ~/.gemini/config/skills/paper-collage-video/scripts/test_motion.mjs --project $J/project          # чистые функции движения: PASS
node ~/.gemini/config/skills/paper-collage-video/scripts/render_project.mjs --project $J/project --output-root $J/out --mode stills   # или proof, или full; ещё --composition/--frame/--scale
python -B ~/.gemini/config/skills/paper-collage-video/scripts/mix_invitation.py --voice … --music … --timing $J/project/public/oct16-v2/timing.json --output-root $J/mix
python -B ~/.gemini/config/skills/paper-collage-video/scripts/assemble_cta.py --body … --cta … --mix … --body-frames N --cta-frames M --output $J/final.mp4
```

`stills` один кадр на бит (кадры берутся из timing, так что биты любой длины) плюс вход/покой/удержание CTA. `proof` добавляет первые 50 кадров каждой композиции
в 1/3 размера: проверка пути рендера, не просмотр фильма. `full` рендерит композиции целиком в полный размер (`--scale` уменьшает). Рендер идёт 3–10 минут, бандл заново каждый раз.
Тесты навыка: `python -B -X utf8 -m unittest discover -s ~/.gemini/config/skills/paper-collage-video/scripts/tests -v`; медленные включаются `PAPER_COLLAGE_MODULES` и `PAPER_COLLAGE_RENDER=1`.

## Грабли

- 25 fps зашит в кадровые константы сцен: другой fps = пересчёт кадров, одного `Composition fps` мало.
- Видеовставка живёт в `Sequence`, время вставки локальное с нуля (глобальная 39-я секунда не ищет 39-ю секунду десятисекундного исходника), звук выключен.
- Граница «утверждённое тело | CTA» выбирается явно (исторически 1791 + 220 кадров), не по умолчанию и не по имени файла. Длина тела и CTA берётся из метаданных файлов.
- Нарисованный URL не кликабелен: ссылка идёт под видео, геометрию платформенных кнопок сверять отдельно. Текст держать над плёнкой и вне зон субтитров платформы.
- Плёнка: короткие меняющиеся пятна и волокна, не статичные обои; составные патчи не класть вместе с их же частями (дедупликация встроена).
- Фикстура синтетическая: без шрифтов (Arial), без настоящих вырезок. Не запускать на боевом проекте: `make_fixture.py` откажется, если `public/` не пуст.
- Платная генерация (картинки, голос, музыка, видео) и любая отправка наружу только с явным разрешением владельца.

## Файлы

`assets/remotion-project/` шаблон (`src/` 17 файлов, `package.json` с точными версиями) · `scripts/` render_project.mjs, typecheck.mjs, test_motion.mjs, make_fixture.py,
mix_invitation.py, assemble_cta.py, tests/ · `references/` project-contract.md, assets-and-motion.md, python-optional-requirements.txt · `evals/`.
Происхождение: девять файлов движения и плёнки байт-в-байт совпадают с исходниками владельца, три сцены отличаются только параметризацией (подробности в `references/project-contract.md`).
