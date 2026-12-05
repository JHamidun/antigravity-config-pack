---
name: "slack-gif-creator"
description: "Анимированные GIF под лимиты Slack (emoji 64KB): валидаторы и анимационные примитивы. Триггеры: «гифка для slack», «slack emoji»"
---


# Slack GIF Creator

Тулкит для GIF под ограничения Slack: валидаторы лимитов + композируемые анимационные примитивы (`core/`, `templates/` внутри навыка). Зависимости, если не стоят: `pip install pillow imageio numpy`.

## Лимиты Slack

| | Message GIF | Emoji GIF |
|---|---|---|
| Размер файла | ~2MB | **64KB (жёстко)** |
| Размеры | 480x480 | 128x128 |
| FPS | 15-20 | 10-12 |
| Цветов | 128-256 | 32-48 |
| Длительность | 2-5s | 1-2s |

64KB для emoji — главная боль: 10-15 кадров максимум, 32-48 цветов, без градиентов (сплошные цвета жмутся лучше), простой дизайн, проверять размер после каждой итерации.

## Основной цикл

```python
from core.gif_builder import GIFBuilder
from core.validators import check_slack_size, validate_dimensions, validate_gif, is_slack_ready

builder = GIFBuilder(width=128, height=128, fps=10)
# ... builder.add_frame(frame) для каждого кадра ...
info = builder.save('emoji.gif', num_colors=48, optimize_for_emoji=True)
# info: size_kb, size_mb, frame_count, duration_seconds; save сам предупреждает о превышении

passes, info = check_slack_size('emoji.gif', is_emoji=True)
all_pass, results = validate_gif('emoji.gif', is_emoji=True)   # все проверки разом
```

GIFBuilder сам делает квантизацию цветов, удаление дублей кадров и агрессивную оптимизацию в emoji-режиме.

## Что есть в тулките

Сигнатуры и примеры всех вызовов → `references/api-catalog.md`. Исходники читаемы: `core/*.py`, `templates/*.py`.

**Примитивы** (`templates/`): shake, bounce, spin (+loading spinner), pulse (+heartbeat, attention), fade (+crossfade), zoom (+explosion), explode (burst/shatter/dissolve), wiggle (jello/wave), slide (+multi_slide со stagger), flip, morph (crossfade/scale/spin), move (linear/arc/circle/wave), kaleidoscope (+simple mirror).

**Хелперы** (`core/`): typography (`draw_text_with_outline` — на мелких GIF текст без обводки нечитаем), color_palettes (`get_palette('vibrant'|'pastel'|'dark'|'neon'|'professional')`), visual_effects (ParticleSystem, impact flash, shockwave rings), easing (`interpolate(start, end, t, easing=...)` — bounce_out, elastic_out, back_out…), frame_composer (градиентные фоны, emoji с тенью, фигуры).

Примитивы возвращают списки кадров — их можно резать, склеивать фазами и дорисовывать поверх; примеры композиции — в том же каталоге.

## Если GIF не влезает

**Message (>2MB):** меньше кадров (FPS/длительность) → 128→64 цветов → 480→320 px → включить удаление дублей.

**Emoji (>64KB) — агрессивно:** 10-12 кадров максимум → 32-40 цветов → убрать градиенты → упростить дизайн → `optimize_for_emoji=True`.

## Порядок работы

1. Понять замысел: что происходит, какое настроение.
2. Разбить анимацию на фазы (anticipation → action → reaction).
3. Собрать из примитивов, свободно комбинируя.
4. Провалидировать размер — для emoji после каждой итерации.
5. Не влезло — резать по стратегиям выше.
