# Multi-Shot AI Video Storyboard Canon (Shared Visual Theme & 40–80w Prompts)

> **Origin & License**: Adapted from `aicontentskills/ai-video-storyboard-skill` (`#433`) for Antigravity `video-generation`.
> **Canonical Providers**: **Veo 3.1** (`veo-3.1-generate-preview` / `veo-3.1-fast-generate-preview`) & **Runway Seedance 2.5** (`runway_client.py`).
> **Keyframes Ladder**: `gemini-3.1-flash-image-preview` (NB2 Flash default) · `gemini-3-pro-image-preview` (NB Pro complex detail) · `gpt-image-2.5-sunburst` (multi-ref character lock).
> **CLI Generator**: `python ~/.gemini/config/skills/video-generation/scripts/storyboard_generator.py --topic "<тема>" --duration 30 --provider veo-3.1 --out-dir ./video-jobs/<YYYY-MM-DD>-storyboard`

---

## 1. Главная проблема многошотового AI-видео и её решение

Генераторы AI-видео (**Veo 3.1**, **Runway Seedance 2.5**) создают клипы длиной `4–10 секунд`. Реальные ролики (TikTok 30 с, Reels 45 с, YouTube Shorts 60 с, продуктовый эксплорер 90 с) состоят из **6–18 отдельных шотов**.

Если писать промпты для каждого шота по отдельности, **6 красивых клипов выглядят как 6 чужих видео**: прыгает цветовая температура, меняется фокусное расстояние объектива, характер зерна, контраст и внешность героя.

**Решение — жёсткий блок `Shared Visual Theme`**, который фиксируется **до** написания первого шота и инжектируется в каждый промпт (40–80 слов) на протяжении всего ролика.

---

## 2. Шесть осей `Shared Visual Theme` (блокируются на весь ролик)

Перед генерацией шотов зафиксируй все 6 параметров:

| Ось (`Key`) | Что задаёт | Пример значения |
|---|---|---|
| `color_palette` | 3–5 точных цветов (hex + название) | `Deep Obsidian (#0B0F19), Warm Tungsten Gold (#F59E0B), Slate Cyan (#38BDF8), Ivory (#F8FAFC)` |
| `lighting_style` | Направление, жёсткость и температура света | `Motivated warm key light from 45 degrees with crisp cyan rim light and soft volumetric haze` |
| `lens_character` | Фокусное расстояние, глубина резкости, боке | `35mm anamorphic prime lens, shallow depth of field f/2.0, subtle oval bokeh` |
| `film_stock` | Текстура изображения, зерно, динамический диапазон | `35mm Kodak Vision3 500T film look, fine organic grain, rolled-off highlights` |
| `motion_language` | Дисциплина движения камеры (одна на сцену!) | `Smooth gimbal dolly push-ins and locked-off tripod compositions, zero erratic handheld shake` |
| `character_anchors` | Дословный визуальный паспорт героя (одежда, волосы, возраст, аксессуары) | `A 32-year-old male tech founder with short dark beard, matte black crewneck sweater, silver mechanical watch` |

---

## 3. Стандартная сетка шотов (`Cadence Table`)

Оптимальная длина одного AI-шота — **5 секунд** (или 4 / 6 / 8 с под нативные кванты Veo 3.1 и Seedance 2.5):

| Платформа / Формат | Хронометраж | Число шотов | Драматургическая дуга (`Pattern`) |
|---|---|---|---|
| **TikTok / Reels Hook** | `15s` | `3 shots` | `Hook (0-5s) → Core Action (5-10s) → Payoff + CTA (10-15s)` |
| **TikTok / Reels Standard** | `30s` | `6 shots` | `Pattern A`: Hook → Context → Build → Climax → Proof → CTA |
| **Performance Ad (Meta/VK)** | `30s` | `6 shots` | `Pattern B`: Problem → Agitation → Product Reveal → Benefit → Social Proof → CTA |
| **YouTube Short / Story** | `60s` | `12 shots` | `Pattern C`: Hook → Act 1 (Setup) → Act 2 (Conflict/Process) → Act 3 (Resolution) → CTA |
| **Product Explainer** | `90s` | `18 shots` | `Problem (1-3) → Architecture (4-8) → Live Demo (9-13) → Metrics (14-16) → CTA (17-18)` |

---

## 4. Правила промпта каждого шота (40–80 слов)

Каждый шот в `storyboard.json` и `storyboard.md` обязан содержать:

1. **Точный кинематографический план и движение камеры**:
   - Планы: `ECU (extreme close-up)`, `CU (close-up)`, `MS (medium shot)`, `WS (wide establishing shot)`, `OTS (over-the-shoulder)`, `POV`, ` overhead flat-lay`.
   - Камера: `slow dolly in`, `locked-off frame`, `smooth tracking left-to-right`, `subtle crane up`, `rack focus from foreground to subject`.
2. **Конкретика вместо абстракций**:
   - Запрещено писать *«человек работает за компьютером в красивом офисе»*.
   - Обязательно: `character_anchors` + конкретное физическое действие + фактура окружения.
3. **Вшитый `Shared Visual Theme` в каждый промпт**:
   - Палитра, свет, линза, плёнка и паспорт героя повторяются в каждом из 6–18 промптов, чтобы батч-генерация в `veo-3.1-generate-preview` или `Seedance 2.5` дала единый фильм.
4. **Технический хвост промпта**:
   - Каждый промпт заканчивается точным форматом и маркером: `"<aspect_ratio>, <duration>s, cinematic 1080p, synchronized audio"`.
5. **ЖЁСТКОЕ ПРАВИЛО КИРИЛЛИЦЫ (`Zero Cyrillic Inside AI Video Prompts`)**:
   - Никогда не проси `Veo 3.1` или `Seedance 2.5` рисовать русский текст на вывесках, экранах или плашках — модели корёжат кириллические глифы.
   - В сам видео-промпт добавляй `"clean text-free surfaces, no on-screen typography"`.
   - Весь кириллический текст (хук, цифры, субтитры, плашки CTA) выносится в отдельное поле `post_production_cyrillic_overlay` каждого шота для наложения через Remotion (`video-shotcraft`), `karaoke_captions.py` или `motion_graphics.py` на этапе сборки!

---

## 5. Быстрый запуск CLI (`storyboard_generator.py`)

```powershell
# Генерация 6-шотовой раскадровки (30 с, 9:16) под Veo 3.1 с кириллическими оверлеями отдельно от промптов:
python "~/.gemini/config/skills\video-generation\scripts\storyboard_generator.py" `
  --topic "Автономный ИИ-агент закрывает квартальный отчёт за 20 секунд" `
  --platform reels `
  --duration 30 `
  --pattern problem-solution-proof `
  --provider veo-3.1 `
  --vibe cinematic `
  --cyrillic-overlays "Отчёт за 4 часа?;Агент читает БД;Сверка без ошибок;Готовый PDF за 20 сек;Минус 90% рутины;Запусти в 1 клик" `
  --out-dir "./video-jobs\2026-11-02-storyboard-agent"
```
