---
name: "hyperframes"
description: "Видео из HTML/CSS/GSAP через HyperFrames от HeyGen: моушн-графика, промо, титры, слайды, порт из Remotion. Триггеры: «hyperframes», «видео из html», «gsap в mp4». НЕ: Remotion-проекты→video-shotcraft/sketch-course-video; готовый футаж→video-editor; мультик кодом (карандаш, глянцевое 3D с героем)→code-cartoon"
recommended_model: "claude-opus-5-5"
---


# HyperFrames: видео из HTML (вендорский бандл HeyGen)

Композиция — обычный HTML: тайминг в атрибутах `data-*`, анимация на одном paused-таймлайне
GSAP в `window.__timelines` (или Lottie, Three.js, CSS, WAAPI через адаптеры), рендер — headless
Chrome покадрово через seek плюс FFmpeg в MP4, WebM с прозрачностью, MOV, GIF. Сборки нет.

Эта папка — корень плагина HyperFrames 0.8.98, тексты апстрима не правлены: `skills/<имя>/SKILL.md` —
21 исходный навык, `plugin.json` — пин версии. Своё здесь: этот файл, `ORIGIN.md`,
`LICENSE-heygen-hyperframes`, `local/`. Дополнительно установлены два проверенных
markdown-навыка из локального checkout; подробности ниже.

## Вход

1. Прочитай `skills/hyperframes/SKILL.md` — это роутер апстрима. Он найдёт `plugin.json` двумя
   уровнями выше и включит plugin mode: любой навык вида `/hyperframes-core` читается из
   `skills/hyperframes-core/SKILL.md` этой папки, ничего не скачивается.
2. Каждую команду `npx hyperframes …` или `node …/plugin-cli.mjs …` из текстов апстрима запускай так:
   `bash ~/.gemini/config/skills/hyperframes/local/hf <команда> [аргументы]`.
   Тот же пин 0.8.98, но рантайм и Chrome 152 лежат на D:, телеметрия выключена, кэши и TEMP на D:.
   Вспомогательные скрипты апстрима: `hf --script <абсолютный путь к .mjs> [аргументы]`.
3. Навык под задачу выбирает таблица роутера. Короткий моушн без голоса — `skills/motion-graphics`,
   слайды — `skills/slideshow`, порт Remotion — `skills/remotion-to-hyperframes`, титры на
   говорящую голову — `skills/embedded-captions`, оверлеи на интервью — `skills/talking-head-recut`.

## Правила этой машины (сильнее текста апстрима)

- Навыки не обновлять: ни `hyperframes skills …`, ни `npx skills add`, ни подсказку из CLAUDE.md и
  AGENTS.md, которые `init` кладёт в каждый проект. В standalone-режиме это тянет свежий main в
  `~/.claude/skills` и `~/.agents/skills` и раскладывает копии другим агентам. Новая версия —
  новый аудит через skill-manager и переустановка.
- Наружу — только после явного «ок» владельца: `publish` (хостинг hyperframes.dev), `cloud`,
  `lambda`, `cloudrun`, `auth login`, `feedback --file-issue`. `hf` их не пускает без
  `HF_ALLOW_OUTWARD=1`.
- Платные ключи: media-use генерирует голос, музыку и картинки через Gemini/Lyria, ElevenLabs и
  HeyGen, если ключ есть в окружении или в `.env` до пяти папок вверх (`GEMINI_API_KEY` в окружении
  есть). Без разрешения не запускать. Голос — навык `elevenlabs`, музыка — `ace-step` или `suno`,
  транскрипт — `deepgram`, затем `hf transcribe file.srt` (импорт готового транскрипта).
- Не запускать то, что само ставит гигабайты на C:: BGM через MusicGen (`pip install torch
  transformers` в системный Python), `uvx whisperx` в embedded-captions, `hf models install`,
  `hf tts`, `hf remove-background` (модели в `~/.cache/hyperframes`). Если без этого никак — сперва
  сказать владельцу.
- Блоки реестра (`hf add`, `hf catalog`) и удалённые шаблоны приходят из main апстрима в момент
  вызова: это непроверенный код, прочитать его до рендера.

## Холсты шириной 1080: чёрная полоса 8 px справа

На этой машине Chrome теряет правые 8 px у холста шириной 1080 (9:16, 1:1, 4:5 — любая ширина
≡ 8 по модулю 16). Ландшафт 1920×1080 чистый. Обходы:

- 9:16 (проверено пикселем): `hf render --resolution portrait-4k -o out4k.mp4`, затем
  `ffmpeg -i out4k.mp4 -vf scale=1080:1920:flags=lanczos -c:v libx264 -crf 16 -pix_fmt yuv420p out.mp4`.
- 1:1: тот же приём с `--resolution square-4k` и `scale=1080:1080` (отдельно не замерялся).
- 4:5 и прочее без 4K-пресета: композиция шириной 1088 (дизайн в центральных 1080; ширина 1088
  проверена — без полосы), затем `ffmpeg -vf crop=1080:ih:4:0`.

Правый край каждого рендера проверять глазами или пикселем.

## Шпаргалка

```bash
HF="bash $HOME/.claude/skills/hyperframes/local/hf"
$HF init my-video --example blank --resolution portrait --non-interactive
$HF lint && $HF check            # оба обязательны до рендера
$HF preview --background         # студия; --status, --stop
$HF render -o out.mp4 --workers 4 -q looks   # draft | looks | delivery; --format webm|mov|gif
$HF render --variables '{"title":"…"}'       # или --batch rows.json для серии
$HF snapshot | inspect | timeline --json | doctor
```

## HyperFrames или наш Remotion

- HyperFrames: чистый HTML без React и сборки, сильный линтер и `check` (контраст, вылеты, движение),
  готовые рецепты (21 навык, 50+ блоков, frame.md-пресеты), WebM/MOV с альфой, пакетный рендер с
  переменными, Apache-2.0.
- Remotion (наш стек): в 2 раза быстрее на этой машине (A/B на одной сцене 9:16: 28–35 с против
  14–16 с), нет полосы на 1080, и на нём уже стоят сторис с караоке, скетч-уроки и промо.
- Брать HyperFrames для коротких моушн-вставок, титров, плашек, графиков, слайдов-видео и серий по
  шаблону; длинные монтажи и всё, что уже собрано на Remotion, оставлять на Remotion.

Полный разбор (аудит, замеры, сравнение, ловушки): `./video-jobs/_motion-plugin/harvest/hyperframes.md`.

## Реверс видео, выбор стиля и локальная проверка ($0)

- [reverse-any-video](skills/reverse-any-video/SKILL.md): разбор оригинала по кадрам и восстановление
  редактируемого проекта; детали совпадения — [match.md](skills/reverse-any-video/references/match.md).
- [style-sampling](skills/style-sampling/SKILL.md): новый выпуск по шаблону визуального стиля;
  порядок работы — [remix.md](skills/style-sampling/references/remix.md).
- Эти два навыка используют upstream Pro-команды; их наличие не подтверждает поддержку в нашем
  пине 0.8.98. Правила этой машины выше сохраняются: команды идут через `local/hf`, телеметрия
  выключена, удалённые/платные действия требуют соответствующего разрешения владельца.
- Для сравнения двух готовых локальных видео без Pro, входа в аккаунт и сетевых вызовов:

```powershell
python "~/.gemini/config/skills/rea-video/scripts/reverse_video_ssim.py" --reference "ref.mp4" --candidate "cand.mp4" --out-dir "./video-jobs/ssim-check" --threshold 0.92 --fps 15
```

`ffmpeg`/`ffprobe` приводят оба видео к размеру оригинала и общей частоте выборки.
Результат: `ssim_report.json` с SSIM, PSNR, посекундной шкалой и подсказкой следующей итерации,
логи метрик и `worst_frames_diff.jpg` (оригинал | кандидат | разность пикселей, шесть худших кадров).
Исправь отмеченные моменты, перерендери и повтори сравнение. Звук проверяется отдельно.
Selftest: та же команда с единственным флагом `--selftest`.

Аудит дополнений: источник `~/.gemini/antigravity-bridge/state/external-repos/hyperframes-head/skills/`;
скопированы только семь markdown-файлов. В `style-sampling/references/remix.md` скрытый
HTML-комментарий заменён видимой заметкой; повторный injection scan установленных копий чистый.
