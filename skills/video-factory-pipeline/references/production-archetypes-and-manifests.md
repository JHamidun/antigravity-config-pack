# 12 Архетипов Видеопроизводства, Схемы Манифестов и Шлюзы Приёмки (Clean-Room Canon)

> **Статус документа**: 100% чистая собственная спецификация (`clean-room design`) для навыка `video-factory-pipeline` (маршруты A, B и C).
> **Канон моделей**: `claude-opus-5-5` (сценарий/раскадровка/QA) · `veo-3.1-generate-preview` / `veo-3.1-fast-generate-preview` & `Seedance 2.5` (видео) · `gemini-3.1-flash-image-preview` / `gpt-image-2.5-sunburst` (кейфреймы) · `eleven_multilingual_v2` / `eleven_v4` (голос).

---

## 1. Матрица 12 производственных архетипов (`Production Archetypes`)

Выбор архетипа на **Стадии 1 (`stage-1-brief.md`)** жёстко задаёт темп монтажа (`ASL` — Average Shot Length), плотность смен планов, кривую удержания, баланс «говорящая голова / UI / B-roll» и профиль сведения звука:

| # | Архетип (`archetype_id`) | Хронометраж | Средний шот (`ASL`) | Структура битов (драматургия) | Визуальное ядро | Маршрут фабрики |
|---|---|---|---|---|---|---|
| **1** | **`explainer`** (Объяснялка / Разбор) | `45–90s` | `4.0–6.0s` | Парадокс → Устройство (3 шага) → Живой пример → Вывод | Скетч-панели (`sketch-course-video`), изометрия, схемы + голос | `Route A` / `sketch-course-video` |
| **2** | **`microdrama`** (Микродрама / Серия) | `60–120s` | `3.5–5.5s` | Инцидент → Конфликт → Ложный выход → Кульминация → Клиффхэнгер | Постоянные паспорта актёров (`gpt-image-2.5-sunburst` → `Seedance 2.5` / `Veo 3.1`) | `Route C` (`story.py`) |
| **3** | **`documentary_short`** (Док-хроника) | `60–180s` | `4.5–7.0s` | Артефакт/Факт → Контекст эпохи → Развязка → Послевкусие | Архивная хроника (`archive_org_media.py`), Ken Burns, плёночный грейд | `Route A` / `Route C` |
| **4** | **`product_launch`** (Анонс продукта) | `18–25s` | `2.5–3.5s` | Хук (0–2.5с) → Reveal → 2 живых действия (`in use`) → Метрика → CTA | Реальный UI в движении (`video-shotcraft` / `/brag-slim`), постер в кадре 0 | `video-shotcraft` (`/brag-slim`) |
| **5** | **`case_study`** (Кейс «Было → Стало») | `35–60s` | `3.5–4.5s` | Боль в цифрах → Что внедрили → Как выглядит процесс → Итог в ₽/%/часах | Сплит-скрин «до/после», скринкасты, карточки метрик (`motion_graphics.py`) | `Route A` |
| **6** | **`news_digest`** (Новостной дайджест) | `30–60s` | `2.5–4.0s` | Главная молния → 3 факта подряд → Что это меняет для зрителя | Быстрые перебивки, скриншоты первоисточников с подсветкой строки | `Route A` / `Route B` |
| **7** | **`tutorial`** (Пошаговый практикум) | `60–240s` | `5.0–8.0s` | Конечный результат (0–3с) → Шаг 1 → Шаг 2 → Шаг 3 → Проверка | Скринкаст с авто-зумом к кликам (`screencast-agent`) + кружок спикера | `screencast-agent` / `Route A` |
| **8** | **`comparison`** (Честный бенчмарк A vs B) | `35–60s` | `3.0–4.5s` | Одинаковая задача → Провал/цена A → Победа/скорость B → Таблица-вердикт | Параллельный таймер, side-by-side рендеры, финальная матрица | `Route A` |
| **9** | **`myth_busting`** (Разрушение мифа) | `25–45s` | `2.5–3.8s` | Популярное заблуждение → Эксперимент/замер → Реальная причина → Правило | Резкий звуковой стоп на 3-й секунде, живой замер в терминале/таблице | `Route A` |
| **10** | **`founder_story`** (От первого лица) | `40–75s` | `4.0–6.0s` | Личная ставка/ошибка → Переломный момент → Инсайт → Открытый вопрос | Говорящая голова / аватар + AI B-roll поверх окнами (`talking-head-broll-reel.md`) | `Route A` / `video-editor` |
| **11** | **`event_teaser`** (Тизер эфира / потока) | `15–30s` | `2.0–3.0s` | Главный вопрос эфира → 3 темы-вспышки → Дата/время МСК → Кнопка/ссылка | Плотный бит-синк (`music_map.py`), крупная кириллическая типографика | `Route A` / `video-shotcraft` |
| **12** | **`ad_hook_body_cta`** (Performance-креатив) | `15–45s` | `2.5–4.0s` | Хук 0–3с → Сеттинг 3–7с → Боль/Решение/Proof → CTA + честный дедлайн | 5-блочный канон (`ai-creative-factory-ru`), смена плана каждые 3–5 с | `ai-creative-factory-ru` + `Route A` |

---

## 2. Схема сценарного манифеста (`Scene-Manifest JSON Contract`)

Независимо от выбранного архетипа, план сцен перед платной генерацией и монтажом приводится к строгому детерминированному контракту (расширение `production.json` для конвейера A и `edit.json` для конвейера C):

```json
{
  "schema": "antigravity.video_factory.scene_manifest.v1",
  "project_slug": "2026-11-02-case-study-ExampleCompany",
  "archetype": "case_study",
  "route": "A",
  "format": {
    "aspect_ratio": "9:16",
    "width": 1080,
    "height": 1920,
    "fps": 30,
    "target_duration_sec": 40.0
  },
  "shared_visual_theme": {
    "color_palette": ["#0B0F19", "#FACC15", "#38BDF8", "#F8FAFC"],
    "lighting_style": "motivated warm key light at 45 deg with cyan rim",
    "lens_character": "35mm anamorphic prime f/2.0",
    "film_stock": "35mm Kodak Vision3 500T grain",
    "motion_language": "smooth gimbal dolly push-ins"
  },
  "audio_bus": {
    "voice_model": "eleven_v4",
    "voice_id": "YOUR_VOICE_ID",
    "tempo_multiplier": 1.06,
    "music_bpm": 120,
    "ducking_db": -5.0,
    "target_lufs": -14.0,
    "true_peak_dbfs_max": -1.0,
    "cut_boundary_afade_ms": 30
  },
  "scenes": [
    {
      "scene_id": "sc_01_hook",
      "role": "hook",
      "start_sec": 0.0,
      "end_sec": 3.0,
      "source_type": "ai_clip",
      "provider": "veo-3.1-fast-generate-preview",
      "keyframe_model": "gemini-3.1-flash-image-preview",
      "prompt_en": "Medium close-up, fast dolly push-in...",
      "cyrillic_overlay": {
        "text": "МИНУС 80% РУТИНЫ ЗА 14 ДНЕЙ",
        "safe_zone": "top_band",
        "min_settled_sec": 1.6
      },
      "transition_in": { "type": "cut", "duration_sec": 0.0 },
      "transition_out": { "type": "zoom-punch", "duration_sec": 0.2 }
    }
  ]
}
```

---

## 3. Обязательные правила переходов и стыков (`Cut-Transition Rules`)

1. **Запрет мёртвой зоны длительности перехода (`0.25s..0.60s` Ban)**:
   - Короткий акцентный переход (`zoom-punch`, `shake-cut`, `whip`, `rgb-slide` из `transitions_pro.py`) обязан длиться **`0.15–0.25 с`**.
   - Смена смысловой главы (`luma-wipe`, `dip-to-dark`, `film-burn`) обязана длиться **`0.60–1.00 с`**.
   - Переходы длиной `0.35–0.50 с` выглядят как технический брак темпа и отклоняются гейтом.
2. **Обязательный 30 мс аудио-фейд на каждом стыке**:
   - Каждый нарезанный сегмент речи получает `afade=t=in:st=0:d=0.03,afade=t=out:st={dur-0.03}:d=0.03` (или `acrossfade=d=0.03`), чтобы исключить щелчки ступеньки амплитуды (`DC/zero-crossing pop`).
3. **Субтитры и кириллица — последним слоем (`Subtitles Last`)**:
   - Оверлеи и B-roll применяются со сдвигом `setpts=PTS-STARTPTS+T/TB`, а рендер субтитров и кириллических плашек идёт **строго последним звеном** графа фильтров, чтобы ни один B-roll не перекрыл текст.
4. **Плотность склеек по энергии музыки**:
   - Склейки привязываются к сетке долей (`audio.cut_grid` из `music_map.py`); на музыкальном дропе склейка обязательна.

---

## 4. Бескомпромиссный шлюз приёмки (`Non-Averaging QA Gates`)

Приёмка на **Стадии 8 (`stage-8-qc.md`)** работает по правилу **`AND` (без усреднения оценок)**: провал хотя бы одного из 6 гейтов означает общий вердикт `FAIL` или `REVISE` с возвратом только бракованных шотов (`qa.revise_targets`):

| Гейт | Что проверяет | Инструмент / Команда | Критерий `PASS` |
|---|---|---|---|
| **G1. Контейнер и поток** | Кодек, CFR, отсутствие битых фреймов и чёрных дыр | `video-editor/scripts/delivery_qa/validate_render.py` | Exit `0`, ненулевой битрейт, точное совпадение `audio/video duration` (`Δ ≤ 50 мс`) |
| **G2. Громкость и пики** | Интегральная громкость речи/музыки и отсутствие клиппинга | `video-editor/scripts/delivery_qa/audio_loudness_report.py` | Integrated `LUFS ∈ [-16, -13]`, True Peak `≤ -1.0 dBTP`, музыка тише голоса минимум на `5 dB` |
| **G3. Артефакты склеек** | Отсутствие щелчков и визуальных вспышек на границах шотов | `video-editor/scripts/transcript_word_cut.py --extract-qa-frames` | Кадры `cut_qa/cut_*_before/after.jpg` без чёрных вспышек; `fade_ms >= 30` |
| **G4. Кириллица и тайминг чтения** | Отсутствие кракозябр внутри AI-кадров, вылетов за safe-zone и срыва титров | `video-editor/scripts/delivery_qa/check_subtitles.py` + осмотр PNG глазами | 0 кириллицы внутри сырого Veo/Seedance; каждая строка стоит `>= 0.3s × words` |
| **G5. Хук и темп архетипа** | Первые 3 секунды и соответствие `ASL` выбранному архетипу | Сверка `scene_manifest.json` | Хук `≤ 3.0 с`; ни один статичный кадр не висит дольше `7.0 с` без смены плана/зума |
| **G6. AV-синхронизация** | Компенсация AAC priming delay после Remotion | `sketch-course-video/templates/story-v3/tools/fix_av.py` | Сдвиг `42.7 мс` (2048 сэмплов) устранён |
