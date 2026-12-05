---
name: "video-export"
description: "Покадровый рендер ГОТОВОЙ HTML-анимации в MP4/GIF/WebM с альфой (Playwright + ffmpeg), со сверкой кадров. Страница отдаёт window.__setTime(t) или window.render(t). Триггеры: «выгрузи как видео», «html в mp4», «render(t) в видео». НЕ собрать ролик с нуля→video-shotcraft"
---


# Video export

Алгоритм: открыть страницу с анимацией, поставить время `t = 0, 1/fps, 2/fps, …`, снять каждый кадр,
передать в ffmpeg. Кадры не ложатся на диск: идут в кодировщик через stdin.

> **Граница с `video-shotcraft` — «сделай из HTML видео» ловят оба, а работа разная.**
> Этот скилл **экспортирует уже готовый результат**: анимация существует, здесь её только снимают
> покадрово. Он ничего не придумывает и требует от страницы хук времени. `video-shotcraft` берётся,
> когда ролика ещё НЕТ: он сам делает раскадровку, подбирает кадры из библиотеки рецептов, ставит звук
> под бит и собирает Remotion-проект с собственным рендерером (`npx remotion render`).
> Признак в формулировке: **«вот html/анимация, выгрузи в mp4» → сюда; «сделай ролик про продукт / из
> лендинга» → `video-shotcraft`.**

## Контракт страницы

Рендерер ищет функцию по очереди: `window.__setTime(t)`, `window.renderAt(t)`, `window.render(t)`. `t` в секундах,
функция рисует ровно кадр на этот момент и может вернуть Promise. Дополнительно:

| Хук | Зачем |
|---|---|
| `window.__delayRender(label)` → id, `window.__continueRender(id)` | держать кадр, пока грузится шрифт или картинка (шрифты и `<img>` рендерер держит сам) |
| `window.__isReady()` | собственная готовность сцены (по умолчанию «всегда готово») |

Нет ни одного хука: рендер громко предупредит (все кадры были бы одинаковыми). Чистые CSS-keyframes снять нельзя,
их надо перевести на функцию времени. Подробно, что нельзя в кадре и как проверять: `animations/references/canvas-motion-contract.md`.
Готовые источники хука: `animations/templates/canvas-motion.html` (Canvas), React-сцена через
`animations/scripts/build-anim.mjs` (в одну автономную страницу, без сети), сцены `video-shotcraft` через `build-scene.mjs`.

## Рендер: `scripts/render.mjs`

```bash
node ~/.gemini/config/skills/video-export/scripts/render.mjs scene.html --out out.mp4 --duration 8 --fps 30
node …/render.mjs scene.html --duration 12 --fps 60 --concurrency 3          # плавный интерфейсный моушн
node …/render.mjs scene.html --width 1080 --height 1920 --scale 2            # вертикаль, ретина
node …/render.mjs scene.html --transparent --out out.webm                    # VP9 с альфой
node …/render.mjs scene.html --audio voice.mp3 --audio music.mp3             # звук в один проход
```

| Флаг | По умолчанию | Смысл |
|---|---|---|
| `--duration` | 5 | секунды |
| `--fps` | 30 | 60 для интерфейсного движения, 24–30 для «кино» |
| `--width/--height/--scale` | 1920/1080/1 | размер кадра и плотность пикселей |
| `--concurrency` | 4 (не больше ядер) | число вкладок; на загруженной машине ставь 2–3 |
| `--crf`, `--preset` | 18, medium | качество x264 |
| `--ready-timeout` | 30000 | сколько ждать метки `delayRender`, мс |

Скорость: 1920×1080, 60 к/с, три вкладки, шаблон Canvas ≈ 13 к/с (12 с ролика = 720 кадров ≈ минута) на загруженной машине.
Если Chrome ответил «Unable to capture screenshot» (вкладки делят фокус), кадр снимается заново до пяти раз: он чистая функция времени.

## Сверка: кадры в видео — те ли моменты

Видео из HTML может выглядеть правдоподобно, а кадры в нём брать из неверных моментов: чужой `requestAnimationFrame`
страницы, накопление состояния между кадрами, фоновые вкладки. Поэтому после первого рендера любой новой страницы:

```bash
python ~/.gemini/config/skills/video-export/scripts/check-frames.py scene.html --duration 3.6 --fps 60 --concurrency 3
```

Скрипт рендерит в 1 и в N вкладок, сравнивает кадры между собой (должны совпасть бит в бит) и с независимыми стоп-кадрами
`scripts/still.mjs` тех же моментов (40–50 дБ нормально для H.264; ниже 30 дБ значит «не тот момент»). Код выхода 0 только
при успехе. `node scripts/still.mjs scene.html out_dir 0 1.5 4.2` отдельно даёт стоп-кадры для просмотра глазами.

## Сборка готовых сцен: `scripts/build-scene.mjs`

Сцены библиотеки `video-shotcraft` написаны под чужой фреймворк. `build-scene.mjs <сцена.tsx> -o build/` собирает из
неё страницу на нашем слое `motion-runtime.mjs` (девять нужных функций), дальше обычный `render.mjs build/index.html`.

## Подсказки

- **MP4 для качества и размера**, GIF для мессенджеров: `--out x.gif` не поддерживается `render.mjs`; сделай MP4 и
  `ffmpeg -i x.mp4 -vf "fps=24,scale=800:-1,split[a][b];[a]palettegen[p];[b][p]paletteuse" x.gif`.
- **Прозрачный фон:** только WebM (VP9, `--transparent`); MP4 и обычный GIF альфу теряют молча.
- **Звук:** либо `--audio` в рендере, либо после: `ffmpeg -i video.mp4 -i audio.mp3 -shortest -c:v copy -c:a aac out.mp4`.
- **«Плёночный» вид** (зерно, halation, bloom): последним видеошагом `video-editor/scripts/film_look.py`; для рендера из
  кода это даёт живость, поверх экранных записей не нужно.
- **Жидкое стекло, прозрачные панели с преломлением:** `animations/templates/liquid-glass.js`, рисуется внутри `render(t)`.
- **Свой Chromium:** `CREATIVE_CHROMIUM_EXECUTABLE=<путь к chrome.exe>` перед командой (читают `render.mjs` и `still.mjs`, а через них и `check-frames.py`).
  Без переменной берётся браузер Playwright; нет ни его, ни указанного пути: запуск падает с явной ошибкой (`npx playwright install chromium` или укажи свой).
  Замер на `canvas-motion.html` при занятом процессоре (~90%): браузер Playwright даёт на 3 вкладках те же кадры, что на 1 (4 прогона из 4, побитово); полный Chrome по пути из переменной на 3 вкладках сбивается (2 прогона из 7 с устаревшими кадрами, ~18 дБ), на 1 вкладке держится на ~59 дБ без провалов. Со своим Chrome ставь `--concurrency 1` и гони `check-frames.py`.

## Legacy reference

Прежняя расширенная версия скилла (дерево @2026-04-30) сохранена целиком в `references/legacy-video-export.md`:
запись видео средствами Playwright, покадровый снимок через `page.screenshot`, GIF-палитра, размеры под площадки.
