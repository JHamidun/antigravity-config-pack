# Фактчекинг non-fiction статей и книг через Perplexity Max

Сценарий из работы над книгой владелец: internal fact-check пайплайн выдал FACT-REPORT.md
с флагами FABRICATION / DRIFT / NOT_FOUND — перед удалением фактов проверяем через Perplexity.

## Пять типов ошибок, которые ловит Perplexity Max

| Тип | Пример из практики | Как ловится |
|-----|--------------------|-------------|
| **Фабрикация** | Bain «3x успешность с change management» — цифра не существует | Запрос «confirm Bain finding X» → «I could not verify» + список реальных цифр (12% vs 5%, ~2.4×) |
| **Source mix-up** | «BCG обзор 2026, 5%/60%» — реально это «Widening AI Value Gap» сентябрь 2025 | Запрос с цифрами → правильное название отчёта + URL |
| **Name correction** | David Bick → Alexander Bick; Татьяна → Оксана Хлыстова | Запрос про человека → реальное имя в источниках |
| **Factual error** | IBM PC «1985» → реально 1981 (запуск 12 августа 1981) | Запрос «when was IBM PC launched» → точная дата |
| **False fabrication flag** | Cambridge «Feedback of Flattery» — fact-checker пометил как fabrication, но исследование РЕАЛЬНОЕ | Запрос «does X study exist» → URL + полная цитата |

## Триаж FABRICATION-флагов

```bash
# Для каждой главы с BLOCK вердиктом:
# 1. Прочитать FACT-REPORT.md, выделить FABRICATION items
# 2. Параллельные pplx-max queries:
for claim in "$@"; do
  nohup python ~/.claude/skills/perplexity/pplx-max.py \
    "Verify: $claim. Provide URL if real, or confirm fabrication." \
    > "/tmp/pplx-$$-$RANDOM.log" 2>&1 &
done
wait
# 3. Фиксы: REAL → добавить в SOURCES.md, оставить текст;
#    FABRICATION → удалить/заменить верифицированной цифрой; NAME WRONG → исправить.
```

## Промпт-формулы

| Цель | Формула |
|------|---------|
| Существование | `"Does X study/report by Y exist? URL if yes, no if fabrication."` |
| Точные цифры | `"Confirm exact figures from X report: A%, B%. Provide URL."` |
| Имя автора | `"Who is the lead author of X publication? Full name and affiliation."` |
| Дата события | `"When exactly was X launched/published? Exact date with source."` |
| Real quote | `"Did Y publicly say Z? Provide direct quote and source link."` |

## Source-добавление в SOURCES.md после верификации

```markdown
- **«Точное название отчёта»** — Org, Date.
  https://exact-url
  **Что важно:** конкретная цитата/цифра из отчёта (по чему его вспоминать).
  **Какой тезис главы поддерживает:** одно-два предложения.
```

После этого fact-checker при следующем прогоне найдёт источник в SOURCES.md и снимет флаг.
