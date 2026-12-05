---
name: "article-pipeline"
description: "Гонит статью владелец по стадиям: рисёрч → драфт → фактчек → голос → корректура → редактура → обложка → docx. Триггеры «прогони статью по конвейеру», «статью со всеми стадиями», «статья с фактчеком и корректурой». Одиночный пост под площадку БЕЗ конвейера→habr-post/vc-post/rbc-post/linkedin-post-creator. НЕ один пост в канал → tg-post; НЕ глава книги → book-post"
---


# Article Pipeline — конвейер статей владелец

Восемь стадий, каждая берёт файл от предыдущей и отдаёт следующей. Раньше это были
восемь агентов реестра; теперь стадии живут здесь, а гонит их один агент
`article-pipeline` (или сама сессия, если статья короткая).

## Карта конвейера

```
topic + platform + working_dir
        │
  1 researcher    →  RESEARCH.md            (+ QUESTIONS_FOR_OWNER.md — блокирует)
        │
  2 writer        →  DRAFT.md               (+ IMAGE-PROMPTS.md для habr)
        │
  3 fact-checker  →  FACT-REPORT.md         PASS / PASS-WITH-CAVEATS / BLOCK
        │                                    BLOCK → назад на 2
  4 voice-keeper  →  DRAFT-voiced.md, VOICE-NOTES.md
        │
  5 proofreader   →  DRAFT-proof.md, PROOF-LOG.md
        │
  6 editor        →  FINAL.md, EDIT-NOTES.md
        │
 6b security      →  SECURITY-SCAN.md       BLOCK → назад на 2
        │
  7 illustrator   →  cover.<ext>, ILLUSTRATION.md
        │
  8 publisher     →  <slug>.docx, <slug>.cover.<ext>, <slug>.meta.md
```

| # | Стадия | Вход | Выход | Промпт |
|---|--------|------|-------|--------|
| 1 | researcher | topic, platform | `RESEARCH.md` | `references/stage-1-researcher.md` |
| 2 | writer | `RESEARCH.md` | `DRAFT.md` | `references/stage-2-writer.md` |
| 3 | fact-checker | `DRAFT.md`, `RESEARCH.md` | `FACT-REPORT.md` | `references/stage-3-fact-checker.md` |
| 4 | voice-keeper | `DRAFT.md`, `FACT-REPORT.md` | `DRAFT-voiced.md`, `VOICE-NOTES.md` | `references/stage-4-voice-keeper.md` |
| 5 | proofreader | `DRAFT-voiced.md` | `DRAFT-proof.md`, `PROOF-LOG.md` | `references/stage-5-proofreader.md` |
| 6 | editor | `DRAFT-proof.md` + все notes | `FINAL.md`, `EDIT-NOTES.md` | `references/stage-6-editor.md` |
| 6b | security audit | `FINAL.md` | `SECURITY-SCAN.md` | `references/stage-6b-security-audit.md` |
| 7 | illustrator | `FINAL.md` | `cover.<ext>`, `ILLUSTRATION.md` | `references/stage-7-illustrator.md` |
| 8 | publisher | `FINAL.md` + cover | `.docx` + `.cover` + `.meta.md` | `references/stage-8-publisher.md` |

## Как запускать

Каждая стадия — отдельный `general-purpose` субагент на `fable`. Промпт стадии
берётся **целиком** из соответствующего `references/stage-*.md` и дополняется
конкретикой запуска:

```
Task(subagent_type="general-purpose", model="fable", prompt=f"""
{содержимое references/stage-2-writer.md}

---
## Запуск
- working_dir: {working_dir}
- platform: {platform}
- topic: {topic}
""")
```

Стадия 6b выполняется оркестратором инлайн (одна команда Bash), субагент не нужен.

Стадии идут **строго последовательно**. Параллелить нельзя: у стадий общий файл, и
параллельный прогон уже приводил к потере правок (см. Race condition ниже).

## Рабочая директория

Дефолт: `~/Obsidian/Knowledge-Base/articles-YYYY-MM/work/<slug>/`

```
RESEARCH.md, QUESTIONS_FOR_AUTHOR.md
DRAFT.md, IMAGE-PROMPTS.md
FACT-REPORT.md
EDIT-NOTES.md          (voice-keeper в habr-режиме)
PROOF-NOTES.md         (proofreader в habr-режиме)
EDITOR-NOTES.md        (editor в habr-режиме)
SECURITY-SCAN.md
ILLUSTRATION.md
FINAL.md
cover.jpg, cover.png, cover-1200.jpg
<slug>-FINAL.docx
```

Каждая стадия оставляет свой `<stage>-NOTES.md` с changelog (что изменено и почему) —
чтобы можно было откатить или повторить отдельную стадию.

**Имена файлов заметок расходятся между режимами.** В базовом режиме voice-keeper пишет
`VOICE-NOTES.md`, proofreader — `PROOF-LOG.md`, editor — `EDIT-NOTES.md`. В habr-режиме
voice-keeper пишет `EDIT-NOTES.md`, proofreader — `PROOF-NOTES.md`, editor — `EDITOR-NOTES.md`.
Выбери один набор на статью и держи его до конца.

## Правило остановки

Любой **BLOCK** (фактчек или security) → остановиться, сообщить владельцу список
блокеров, **не обходить**. Вопросы рисёрчера тоже блокируют: писать драфт, пока
`QUESTIONS_FOR_AUTHOR.md` не разобран, нельзя.

## Race condition

Один `FINAL.md` = один пишущий агент одновременно. Параллелизм — только на разных файлах.
Прецедент (RAG-v2): voice-rewrite и code-snippets гнали параллельно, voice-проход
перетёр правки со сниппетами. Не повторять.

## Площадки

| platform | стиль-гайд | что меняется |
|----------|-----------|--------------|
| habr | `skills/habr-post/SKILL.md` | инженерный кейс, TL;DR, реальный код, расширенный RESEARCH.md, свои имена notes-файлов, шаблоны в `skills/habr-post/templates/` |
| vc | `skills/vc-post/SKILL.md` | рубрика «Личный опыт», тёплый B2C-голос, строгая типографика |
| rbc | `skills/rbc-post/SKILL.md` | только источники уровня 1, сдержанный тон, без CTA, каждый URL перепроверяется WebFetch |
| linkedin | `skills/linkedin-post-creator/SKILL.md` | ≤ 3000 знаков, hook первой строкой, обложка 1200×1200 / 1200×627, `.docx` необязателен |

Общая ДНК голоса для всех — `skills/tg-post/SKILL.md`, чистка от ИИ-клише — `skills/de-ai-ify`.

## Готовые скрипты (habr-post/templates/)

```bash
python ~/.gemini/config/skills/habr-post/templates/build_docx.py \
  --workdir ./article-myslug --md FINAL.md --cover cover.jpg --slug myslug-FINAL

python ~/.gemini/config/skills/habr-post/templates/gen_cover.py \
  --workdir ./article-myslug --theme "personal AI workspace" \
  --visual-core "laptop with knowledge graph, lavalier mic on desk" --negative-extra ""

python ~/.gemini/config/skills/habr-post/templates/security_scan.py FINAL.md   # 0 = clean, 1 = leaks
```

Плюс `series.json` (реестр серий и canonical URL), `cta_templates.md`, `habr_footer.md`
(генерация хабов и тегов).

## Производные конвейеры

- **корп-клиент-лонгриды** — `skills/corporate-longread-pipeline/SKILL.md`: 10 стадий, свои источники
  Tier 1+2+3, договорная типографика, обязательный блок про данные в облачном ИИ.
- **Книжный проект** — не этот конвейер: `skills/book-polish-pipeline`,
  фактчек главами через агент `book-fact-checker` (там внутренние данные = UNKNOWN, не FAIL).

## Границы

Это конвейер **статьи** — длинного текста под площадку, с рисёрчем и фактчеком.
Не для: одиночного поста в TG-канал (→ `tg-post`), главы книги (→ `book-post`,
`book-project-skill`), коммента под чужим постом (→ `comment-replies`),
рассылки (→ `content-engine`).
