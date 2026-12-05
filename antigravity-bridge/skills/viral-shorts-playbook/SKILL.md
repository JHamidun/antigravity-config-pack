---
name: "viral-shorts-playbook"
description: "Сценарный playbook удержания YouTube Shorts: формулы хуков первых 3 сек, петля loop, retention >100%, разбор досмотров. Триггеры: «придумай хук для shorts», «усиль удержание шортса»"
---


# Viral YouTube Shorts Playbook 2026

## Когда использовать

- **Сценарий и редактура текста/удержания ДО съёмки или рендера**: придумать хук на первые 3 секунды, выстроить loop-закольцовку, переписать сценарий под retention >100%, разобрать почему шортс не досматривают.
- Триггеры: «придумай хук для shorts», «усиль удержание шортса», «перепиши сценарий шортса под loop», «почему шортс не залетает».

Концентрированный playbook для **B2B AI/tech educator** Shorts на русском. Основан на research через Perplexity Max + Claude Opus (май 2026).

**Используй когда:** создаёшь новый shorts, переписываешь существующий, планируешь content batch или разбираешь виральный референс.

> **Декомпиляция вирального референса (`rea_decompile_bridge.py`)**: если на входе есть референсный ролик/шортс/рилс, перед написанием скрипта прогони его через инженерный декомпилятор:
> ```bash
> python "~/.gemini/config/skills/video-factory-pipeline/scripts/rea_decompile_bridge.py" <ref.mp4> -o <workdir>/rea_ref
> ```
> Скрипт покадрово определит способ производства каждого плана (10 классов: живая съёмка, AI-видео, аватар, 3D, Remotion-код, скринкаст, Ken Burns), замерит темп склеек, долю попадания в бит (`beat_sync_ratio`), выделит субтитры/плашки/SFX и соберёт `production_envelope.json` + `decompile_plan_ru.md` под наш стек.

## КРИТИЧЕСКИЙ ПРИНЦИП

> **Алгоритм 2026 наказывает «диктор»-формат.** Если первые 3 секунды не пройдут The 30% Rule (>30% свайпают) — охват умирает.

Главные ranking signals:
1. Swipe-away rate <30% в первые 3 сек
2. Loop / replay rate (>100% retention = viral trigger)
3. Average view duration + % viewed
4. Shares в private messaging > likes
5. Save-to-view ratio
6. First-frame engagement
7. Velocity-weighted retention в первые часы

## 1️⃣ HOOK FORMULAS — первые 3 секунды

Используй **повторяемые шаблоны**, не импровизацию:

| Формула | Пример (AI/tech RU) |
|---------|---------------------|
| **Curiosity Gap** | «Никто не говорит об этой фиче gpt-6-astra…» |
| **Mistake Callout** | «Вы используете Claude неправильно» |
| **Fast Result** | «Этот 5-секундный промпт удвоил мой вывод» |
| **Direct Question on-screen** | «Почему ваш RAG галлюцинирует на неделе 2?» |
| **Mid-Action Open** | «…и он просто удалил весь prod-код» (без контекста) |
| **Contradiction** | «Я отключил RAG — точность выросла на 40%» |
| **Visual Pattern Break** | кадр ломает Shorts-grammar (нестандартный aspect, инвертированные цвета) |

**Правило:** `visual interrupt + verbal promise` одновременно = мультипликативный эффект.

## 2️⃣ LOOP TECHNIQUE — концовка = начало

**Самый мощный signal 2026.** Реализация:

### Circular script
```
Open:  «OpenAI только что сделали то, чего все боялись…»
Mid:   [контент 15 сек]
Close: «…и именно поэтому OpenAI только что сделали то, чего все боялись»
       → бесшовный repeat
```

### Visual loop
- Финальный кадр = первому кадру (тот же crop, тот же фон)
- Зритель не замечает re-loop

### Audio match
- Звук на 0:00 = звук на конце по тону/громкости
- БЕЗ fade-out

## 3️⃣ ABRUPT ENDING — обрыв на середине слова

```
«…и главное — это полностью меняет архитек-» [HARD CUT]
```

- Резать на 2–3 фонеме незаконченного слова
- Последние 200–300 мс БЕЗ fade
- Финальный фрейм совпадает с первым → cliffhanger + loop вместе
- ❌ НЕ использовать «спасибо за просмотр» / outro карту

## 4️⃣ VISUAL STYLE 2026

- **Text overlay:** bold ≥60pt, контраст ≥7:1, верхняя 1/3 (safe zone от UI)
- **Smash cuts:** смена кадра каждые 1–2 сек
- **Motion:** каждый статичный кадр имеет micro-zoom Ken Burns 1.0→1.05 за 2 сек
- **«Не слишком чисто»:** film grain, лёгкая зернистость, несовершенные cuts (2026 ценит «несовершенный» look)
- **Trending sound в нишевом контексте:** звук тренда на AI-контент = signal алгоритма
- **First-frame engagement:** первый кадр = самый сильный визуал

## 5️⃣ RETENTION >100% структуры

| Структура | Механика | Пример |
|---|---|---|
| **Plateau (list)** | «3 способа / 5 фич» — каждый пункт self-contained | «3 возможности Claude 4.5, которые никто не заметил» |
| **Cliffhanger** | Tease → delay → reveal на последней секунде | «gpt-6-astra сделал ЭТО… но сначала вот что сломалось» |
| **Pattern Interrupt** | 2–4 точки разрыва после первого хука | Смена локации/голоса/темпа на 5с, 10с, 18с |
| **Mid-action open** | Начать с 30%-точки нарратива | «…и он просто удалил весь prod-код» |

**Target curve:** plateau с 70%+ end-to-end + spike >100% на сек 1 (от rewatches).

## 6️⃣ SOFT CTAs — не убивают retention

- ✅ **One ask, not four** — выбирай: либо save, либо comment
- ✅ **Save-focused** — «Сохрани — через неделю забудешь название» (saves > likes)
- ✅ **Tag-based** — «Отметь разраба, который всё ещё на GPT-3.5»
- ✅ **Front-load CTA** — «Перед тем как продолжить — сохрани»
- ✅ **External bridge share** — «Скинь другу в личку» (shares в мессенджеры весят больше)
- ✅ **Interactive** — «Напиши в комментах свою модель — проверю промпт»

**Правило:** CTA ≤5 секунд максимум.

## 7️⃣ TITLE PATTERNS 2026 (CTR 8–15%)

**Declarative statements > questions.** Длина <40 символов. Title эхом повторяет первую строку хука.

| Формула | CTR boost | Пример |
|---------|-----------|--------|
| **Number + outcome** | high | «5 фич Claude 4.5, которые никто не заметил» |
| **Curiosity Gap** | high | «Хак, который удвоил мои токены за неделю» |
| **Regret/Wish I Knew** | **+78%** | «7 вещей о gpt-6-astra, о которых жалею» |
| **Stack** (Number + Regret) | +15–25% | «7 ошибок RAG, которые я жалею, что сделал» |
| **Brackets контекст** | +CTR | «…(гайд 2026)» / «…(для разрабов)» |
| **Specific digits** | high | «$10k» > «много денег»; «+340%» > «сильно вырос» |

## 8️⃣ ОПТИМАЛЬНАЯ ДЛИНА

- **25–35 секунд с 85%+ retention бьёт 60 сек с 50%**
- Пропорция: 30s × 85% = 25.5 weight vs 60s × 50% = 30 weight (но retention сигнал важнее)
- Не растягивать 20-секундную идею в 45 сек

## 🚫 KILL LIST — что НЕ делать

| ❌ Антипаттерн | Почему убивает |
|---|---|
| «Привет, друзья! Сегодня поговорим о…» | hide the lede = мгновенный swipe |
| Стретчить 20с идею в 45 сек | убивает % viewed |
| «Диктор»-формат без хука | не проходит 30% swipe-away rule |
| CTA >5 сек, 4 аска сразу | drop-off |
| Outro-карта / fade-out | обрывает loop, режет retention |
| Sensationalism без payoff | теряет долгосрочный trust |
| «FOLLOW FOR MORE!» hard-sell | аудитория сопротивляется |
| Trending sound без адаптации | алгоритм смотрит context |
| Слишком «чистый» продакшен | в 2026 работает «несовершенный» look |
| **Вопрос в title** для Shorts | declarative statements выше CTR |

## 🎯 ШАБЛОН СКРИПТА (60-секундный ролик)

```
[0–3 сек] HOOK
  Visual: pattern break (необычный кадр) + on-screen text
  Audio: declarative statement + verbal promise
  Пример: «Я отключил RAG — точность выросла на 40%»

[3–8 сек] CONTEXT TEASE (не раскрывать payoff)
  «За неделю до этого я тестировал [setup]…»

[8–13 сек] PATTERN INTERRUPT #1
  Смена темпа / локации / голоса
  «Вот что я попробовал: [reveal #1]»

[13–20 сек] CORE VALUE
  Конкретный прием / цифра / факт
  Smash cut, motion на статике

[20–25 сек] PATTERN INTERRUPT #2 + SOFT CTA
  «Сохрани — через неделю забудешь это имя» (5 сек max)

[25–28 сек] LOOP SETUP (готовим возврат к началу)
  «И именно поэтому…»

[28–30 сек] ABRUPT END
  «…я отключил RAG и точность выросла на сорок про-» [HARD CUT]
  Финальный фрейм = первый фрейм
```

## 🇷🇺 РЕФЕРЕНСЫ — Russian AI channels

- **@markus_youtube** — кинематографичная подача + раскадровка
- **@vitalycontentcreate (Виталий)** — публичный эксперимент 60 shorts
- **Денис Шарипов** — реализм + камера + пыль/свет в CapCut
- **Рилс Босс** — нарезчик длинных AI-туториалов

**Общий паттерн growth-каналов:** не диктор, а сюжет с персонажем/конфликтом/ставкой + нейроголос + быстрый монтаж в CapCut.

## 📊 PRO METRICS 2026 (бенчмарки из research v2)

| Метрика | Бенчмарк | Что значит |
|---------|----------|-----------|
| **Avg Shorts retention** | **73%** | Это норма 2026, ниже = под seed test ceiling |
| **Target retention** | **70%+** | Алгоритмический priority kicks in |
| **Видео <25s** | **68% всех просмотров Shorts** | Самая высокая retention зона |
| **Видео 25-60s оптимизированные** | **1.7-4.1M views avg** | Если есть сторителлинг |
| **Like rate AI/tech vert** | 1.2-2.1% | creator AI 0.65% = ниже бенчмарка |
| **Tech CPM** | $35-70 | Median views |
| **Sponsorship 500K+ subs** | $10-25K за 60-sec mid-roll | 2-5× больше AdSense |

## 🎯 Шаблон 30/60/90-day marathon

Из case studies (Saad Rashid 0→100K за 30 дней; 16-y/o 0→100K за 7 дней / 230M views):

| Период | Частота | Тактика |
|--------|---------|---------|
| **Day 0-30** | 1 short/день | Один формат, A/B 3 хука в каждом |
| **Day 31-60** | 2/день | Ввод series («#1 of 10»), pinned comment с CTA |
| **Day 61-90** | 3/день + 1 long/нед | Long как sponsorship inventory, Crayo/Opus repurpose |

## 🛠 LEAN PRODUCTION STACK 2026

Минимальный стек для **8 Shorts/неделю при 4-5 часах работы**:

1. **Script:** Claude Opus 5.5 / Perplexity (research + hook gen)
2. **Voice:** ElevenLabs (clone своего голоса) или Speaksay (бюджет)
3. **B-roll:** Kling AI / LTX Studio / Midjourney (AI-generated)
4. **Edit master:** Descript (text-based) или Premiere
5. **Avatar (optional):** HeyGen (social) / Synthesia (enterprise)
6. **Repurpose long → Shorts:** **Opus Clip** или **Crayo** (auto-hook + captions + 9:16)
7. **Captions/effects:** CapCut с auto-captions + keyword highlight

## 🎬 CAPCUT TECHNIQUES SPECIFICS 2026

Конкретные пресеты:
- **Flip / Shift / Flow** — 2026-style transitions, привязка к битам
- **Smooth Reverse + Shake Effects** (VisuSpark «Memory Edit») — для tech-reveal
- **Zoom Punch-in** (0-1s на хуке)
- **Whip-pan** (transition между проблемой и решением)
- **Speed Ramp 2x→0.5x** на reveal моменте
- **Auto-captions с keyword highlight** (жёлтый/зелёный)
- **Beat-synced cuts** — обязательно
- **9:16 safe zones** — текст в верхней 1/3

## 📺 FORMAT MATRIX (talking head vs avatar vs faceless)

| Формат | Retention | Best use | Risk |
|--------|-----------|----------|------|
| **Talking head (real)** | Highest trust/CTR | Opinion, authority, B2B sales | Low |
| **Faceless (stock+AI voice)** | Высокий scale, 3-4/день реально | Tutorials, listicles, news | Low (с ориг. монтажом) |
| **AI avatar (HeyGen/Synth)** | Хорош для story-style + scale | Enterprise explainers | Medium (нужна оригинальность) |

**Алгоритм 2026 принимает AI-аватары** при условии:
- Свой скрипт (не template)
- Voice cloning своего голоса
- Уникальный b-roll (НЕ stock copy-paste)
- Original storytelling

## 💬 COMMENT ENGINEERING

- **Pinned comment = второй CTA** + ссылка на community/newsletter → +3-4× CTR в описание
- **Reply tactic:** отвечать в первые 60 мин на 5-10 комментов развёрнуто (2-3 предложения) — алгоритм читает как satisfaction signal
- **Controversy hook в pinned**: мягкий disagree-тейк («большинство делает X, но данные показывают Y»)

## 📊 SERIES STRATEGY

«#5 of 10» серии повышают session watch time. Примеры из faceless AI кейсов:
- «10 AI-tools за 10 дней»
- «7 дней с Claude Code»
- «RAG с нуля: часть 3 из 7»
- «Мульти-агент система за 10 видео»
- «Enterprise RAG чеклист, #4 из 8»

Работает как micro-funnel внутри YouTube.

## 💰 МОНЕТИЗАЦИЯ B2B AI каналов (бенчмарки 2026)

| Сегмент | Цифра | Контекст |
|---------|-------|----------|
| Tech CPM | $35-70 | На median views |
| Sponsorship 500K-1M subs | $10-25K | 60-sec mid-roll |
| Sponsorships vs AdSense | 2-5× | Главный driver для AI/tech |
| B2B newsletter CPM | $40-150 | Dev/B2B audience |
| 100K newsletter | $200-600K/год | Higher revenue/sub чем YT |

**Правило перехода:**
- <10K подписчиков → focus email capture + community (не AdSense)
- 50K+ → sponsorships становятся primary
- >20% engaged audience → запускать курс/SaaS

## 🔬 ЭМПИРИЧЕСКИЙ КАНОН 105 ВИРУСНЫХ AI-РОЛИКОВ (CV + Аудио + Внутренняя Суть, 100k–36M просмотров)

Полный покадровый (Computer Vision) и звуковой разбор всех 105 эталонных роликов (`EN`, `RU`, `ES`, `PT-BR`, `ZH`) с разбором как хука (0–3 с), так и внутреннего смысла (3 с → финал): **`references/105-viral-hooks-canon.md`** (исходники и контакт-листы: `./video-jobs\2026-10-25-viral-ai-reel\`).

### 7 Форматов Визуального Хука (0–3 с), которые реально пробивают 1M+ просмотров:
1. **In-Hand Physical Device + Green-Screen PiP (`36.1M` и `30.5M` просмотров)**: рука в кадре держит реальный смартфон или ноутбук с работающим результатом, спикер — в нижнем углу без фона (`w4_01_ti_itsangelicageo_36120k.mp4`, `w4_02_ti_chrispathway_30473k.mp4`).
2. **Macro Angled Monitor Recording (`2.8M` просмотров)**: съёмка физического монитора камерой под углом 30–45° с естественным муаром матрицы (доказывает подлинность кода/терминала без слов, `tt_filatov_28M.mp4`, `pt_br_edielcosta_2811k.mp4`).
3. **Top/Bottom Split-Screen (60% процесс сверху / 40% спикер снизу)**: стандарт для демонстрации агентного кодинга, CV-рамок и браузерных пайплайнов (`tt_abramov_136k.mp4`, `tt_en_opus55_roblox_1_25M.mp4`).
4. **Deadpan Satire Over Massive `n8n` Node Graph (`2.6M` просмотров)**: 40+ узлов реального графа автоматизации на фоне + абсолютно серьёзный рассказ об абсурдной/бытовой задаче (`w4_12_ig_brodyautomates_2633k.mp4`).
5. **Pain-of-Vibe-Coding Meme / UI Screenshot (`8.7% Share Rate`)**: 7–12-секундный ролик с 1 узнаваемой болью разработчика (Claude спорит сам с собой или ломает прод) поверх культурного мема (`tt_ru_maxgrade_286k_25kshares.mp4`, `tt_en_opus_4_5M.mp4`).
6. **Zero-Intro Action Payoff (`76k репостов`)**: с `0.0s` без приветствий идёт кульминация сгенерированного мода/игры/симуляции (`tt_en_systemface_2_5M_76kshares.mp4`).
7. **Rapid Free-Quota Relay (`784k` просмотров)**: карусель из 5 бесплатных нейросетей за 35 секунд с называнием точного дневного лимита каждой (`tt2_dmitriystrukov1_784k.mp4`).

### 5 Законов Внутреннего Смысла и Удержания (3–45 с):
1. **Закон «Уродливая V1 → Референс → Чистая V2»**: в туториалах по вайб-кодингу зритель не верит в «идеально с первого промпта». Всегда показывай кривую V1 на `08–12s`, вставку скриншота-референса на `15s` и преображение в V2 на `22s`.
2. **Закон «Математики Салфетки» (`1 000 × $10 = $10 000/мес`)**: любой технический билд обязан закрываться простым расчётом ценности или экономии подписки (`$300/мес SaaS → $20 за свой софт на Claude`).
3. **Закон Инверсии `SKILL.md` против Промптов**: самый сохраняемый смысловой тейк 2026 года — *«Хватит писать промпты каждое утро, упакуй навык один раз в `SKILL.md`»*.
4. **Закон Мета-Твиста на 80% хронометража**: после демонстрации кейса разворот на самого себя: *«И да, сам этот ролик (субтитры, плашки, монтаж) собрал мой ИИ-агент»*.
5. **Анти-Пустышка**: сильный визуальный хук без конкретной механики/команды внутри (`Суть ≤ 7/10`) собирает просмотры, но даёт 0 закладок и 0 конверсии в подписку.

## 📁 Связанные файлы

- `references/105-viral-hooks-canon.md` — **полный каталог и мультимодальный разбор всех 105 вирусных роликов (CV + Аудио + Внутренняя Суть)**
- `templates/script-template.md` — готовый шаблон скрипта
- `templates/hook-bank-ai-tech.md` — банк 60+ хуков для AI/tech
- `references/research-v1.md` — первый research (общий playbook)
- `references/professional-research-v2.md` — углублённый research (case studies + RU + CapCut + monetization)
