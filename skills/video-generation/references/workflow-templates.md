# Шаблоны рабочих потоков и таймлайны реальных проектов

Готовые последовательности под типовые задачи и хронометраж реально снятых роликов. Читай, когда нужен ориентир по срокам и порядку шагов.

## Reference timelines (real projects)

| Проект | Output | Iterations | Wall-clock | Cost |
|---|---|---|---|---|
| Terra book trailer | 4 living covers 9:16, 5s each | 39 Seedance + 27 keyframe versions | ~14h active | $0 (Unlimited) |
| Terra ch1 dynamic pilot | 2 раскадровки × (narrative ~10s + loop 5s) = 4 ролика 2:3 | 7 keyframe + edit-fix глифов + 9 Seedance (2 фикса: меч-левитация, glyph-pulse) | ~1 день | $0 (Unlimited) |
| Amber cinematic trailer | 12 scenes 21:9 | parallel-tabs 4 VSCode | ~6h active | $0 |
| TechPred announcement | 30s Avatar V + SubMagic | 1 pass + 1 trigger-fix | ~45 min | ~$2 |
| Limansky tribute (Хроники Восхождения) | 60s 21:9, 12 сцен + титр, 12 реальных лиц | GPT-Image-2 multi-ref + Seedance start-only (exploreMode) | ~1 день | $0 |
| владелец shortform (Avatar V) | 60s 9:16 1080p | 1 pass | ~3 min | ~$4 |
| **Reference 77s vertical** | **77s 9:16** | **3 parallel + 1 keyframe pass** | **~4 min** | **~$8 Veo Fast** |

Полные кейсы → `references/case-studies.md`.

## Workflow templates

### Template A — Book trailer (Terra-style, 4×5s 9:16)

```
1. Колоризация ЧБ обложек через gpt-image-2-2026-04-21 (4 главы → 4 цветных keyframe)
2. Nano Banana Pro batch: 4 keyframe variants per chapter (lock film vocab)
3. Seedance JWT API: 4 параллельных задачи, end_frame=first_frame LOCK на glyphs
4. Iterate per chapter: review → patch prompt из 7 mutation patterns → re-submit
5. Concat -c copy + xfade chain между главами
6. ElevenLabs владелец VO (1 длинный narration трек) + Lyria 2 BGM (2×30s + acrossfade)
7. Sidechain ducking → loudnorm I=-14
8. Tier 1 archive (CRF 18, 4K) + Tier 3 social (CRF 22, 1080p)
9. Upload в Yandex Disk (raw PUT, ASCII path), Outlook draft со ссылкой
```

### Template B — Cinematic narrative (Amber-style, 12 scenes 21:9)

```
1. Storyboard text 12 shots (one action, one camera per shot)
2. Lock character reference image (single crop из первого успешного generation)
3. Nano Banana Pro 21:9 native: keyframes для каждого shot'а с ref-image-chaining
   re-anchor к первому output каждые 3 шага против drift
4. Seedance параллельный batch (3-5 concurrent), Explore Mode throttles ~3
5. Storyboard pacing injection: quiet→acceleration→shock→climax→quiet
6. ElevenLabs Music 2×30s (handoff prompt, direct concat без crossfade)
7. xfade chain 12 clips, sidechain ducking, loudnorm
8. 3-tier compression
```

### Template C — Social shorts 9:16 (быстро, дёшево)

```
1. 1 keyframe (Nano Banana Pro 9:16)
2. Veo 3.1 Fast 5s ($0.50)
3. ElevenLabs владелец TTS (60s VO)
4. Lyria 2 1×30s BGM или royalty-free
5. amix volume scaling + loudnorm
6. Brand card overlay через PIL
7. Tier 3 (CRF 22, 1080p, faststart)
```

### Template D — Live-illustration B-roll (для статей / лонгридов)

```
1. Готовая иллюстрация → Ken Burns zoompan (ffmpeg, $0)
ИЛИ
2. Iллюстрация → Seedance i2v + end_frame=first_frame LOCK (мягкое оживление без морфинга)
3. Без аудио или 1 BGM track
4. Tier 3 social, embed в статью
```


## Turnkey battle-notes (2026-06, @your_handle)

> Перенесено из SKILL.md 2026-10-16 дословно (заработано боем на @your_handle). Читай: текст или числа в хуке, фолбэк Runway → Veo, выбор Veo ID, проверка виральности, пути для ffmpeg в Git Bash, цикл полировки.

- **Текст/числа в хуке → PIL-оверлей + Ken Burns, НЕ image-моделью и НЕ i2v.** Nano/Veo гарбят цифры; крупное «$48 000 000» компонуй PIL (arialbd) на затемнённый bg → `ken_burns` (без AI-морфа = текст чёткий). Виральный хук всегда = число/имя крупно в 1-ю секунду (топ-шортсы канала так и сделаны).
- **Runway → Veo фолбэк теперь на ДВА разных отказа, и путать их нельзя.** `429` — throttle (account-level, даже sequential), проходит сам, resubmit не нужен. `401` — мёртвая авторизация (истёкший JWT; отдельно возможен отказ по free-плану, но КАКОЙ код он отдаёт — не проверено, в записи 22.06.2026 стоит только «отказывал и в explore, и в stable»), и ожиданием не лечится: это ручной вход, а не «попробуй позже». Код различает их отдельно; фолбэк на Veo (свой `GOOGLE_API_KEY`) спасает в обоих случаях, но в 401 без человека Runway не вернётся.
- **Veo ID:** рабочий `veo-3.0-fast-generate-001` (stable). 3.1 ТОЛЬКО как `veo-3.1-*-preview` (НЕ `-001`) — и все три (`veo-3.1-generate-preview`, `veo-3.1-fast-generate-preview`, `veo-3.1-lite-generate-preview`) **в статусе Preview, не GA**: выпущены 15.10.2025 (full и fast) и 31.03.2026 (lite), дата снятия не объявлена. Preview означает, что ID может пропасть без предупреждения — держи `veo-3.0-fast-generate-001` как запасной. Veo `--duration` ∈ {4,6,8} (не 5). Veo 9:16 = 720×1280 (concat нормализует до 1080×1920).
- **brain_activity (virality) ≤16 секунд** — финал для проверки режь ≤15.5с.
- **Git Bash `$PWD` = POSIX `/c/...`** ffmpeg на Windows не откроет → в манифестах/путях всегда `C:/...` (или PowerShell).
- Цикл полировки: сделал → **контактка (ffmpeg tile) → смотреть глазами** → диагноз → фикс скрипта/скилла → пересобрать → virality-замер. Так v1 hook 27 → v2 hook 33.
