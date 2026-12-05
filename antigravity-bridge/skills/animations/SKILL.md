---
name: "animations"
description: "Моушн в коде: HTML-анимация как функция времени (Canvas 2D, React-таймлайн), MP4, жидкое стекло, 3D-лендинг, график Remotion. Триггеры: «анимация в HTML», «моушн кодом», «render(t)», «жидкое стекло», «интро», «60 fps». НЕ: мультик→code-cartoon; обычный лендинг→website-creation"
recommended_model: "claude-opus-5-5"
---


# Animations

Локальный справочник GSAP: `~/tools/gsap-skills/skills/` — `gsap-core`, `gsap-timeline`,
`gsap-scrolltrigger`, `gsap-react`, `gsap-performance`, `gsap-plugins`, `gsap-utils`, `gsap-frameworks`.
Читай нужный `SKILL.md` как справочный материал при работе с GSAP. Injection scan репозитория:
предупреждение о `examples/nuxt/package.json` → `postinstall: nuxt prepare`; примеры и hooks
не запускались и не устанавливались в навыки. Для видео с GSAP используй локальный `hyperframes`.

Моушн-графика, нарисованная кодом: любой кадр — функция времени `t`, поэтому ролик повторяется до пикселя (в одном браузере и на одной машине),
правится точечно и снимается в MP4 без видеомоделей. Два пути для видео, один эффект сверху и два отдельных режима.

| Путь | Когда | Файл |
|---|---|---|
| **Canvas 2D + DOM, функция `render(t)`** — основной для видео | ролик, инфографика, диаграммы, титры, частицы, 60 к/с | `templates/canvas-motion.html` |
| **React-таймлайн со скраббером** | интерактивный прототип, презентация, где нужен плеер | `templates/anim-engine.jsx` |
| **Жидкое стекло** (прозрачные панели с преломлением) | интерфейсы продукта, кнопки и плашки поверх видео | `templates/liquid-glass.js` |
| **Живой 3D-лендинг** (стеклянные фигуры, частицы названия, калькулятор) | сайт, который играет в браузере в реальном времени, это НЕ видео | `assets/aud-site3d/` |
| **График на Remotion** (пять столбцов, тесты данных; у нас ещё не запускался — см. `references/five-bars.md`) | отдельный режим со своим рендером Remotion, не `render(t)` | `assets/five-bars/` |

Контракт и проверки: `references/canvas-motion-contract.md`. Как просить моушн у модели, заготовки промптов:
`references/motion-prompts.md`. Жидкое стекло: `references/liquid-glass.md`. Живой лендинг: `references/aud-site3d.md`. График на Remotion: `references/five-bars.md`.

## Быстрый старт (ролик в MP4)

1. Скопируй `templates/canvas-motion.html`, поменяй `CFG` (тексты, цифры, цвета, тайминги, сцены).
2. Посмотри: открыть файл (играет по кругу), `?t=4.2` — стоп-кадр, `?selftest` — проверка детерминизма.
3. Сними: `node ~/.gemini/config/skills/video-export/scripts/render.mjs ролик.html --out ролик.mp4 --duration 12 --fps 60`.
   Вертикаль: добавь `--width 1080 --height 1920`, раскладка шаблона перестроится сама (в браузере `?w=1080&h=1920`).
4. Проверь покадрово: `python ~/.gemini/config/skills/video-export/scripts/check-frames.py ролик.html` (1 и 3 вкладки дают одинаковые
   кадры, кадр из видео совпадает со стоп-кадром того же момента).
5. «Плёночный» вид, если нужен: `video-editor/scripts/film_look.py`. Звук: после рендера через ffmpeg.

## React-таймлайн: `templates/anim-engine.jsx`

Сцена пишется в `scene.jsx` (функция `Scene`, пример `templates/anim-demo.jsx`), страницу собирает
`scripts/build-anim.mjs`: React, движок и скомпилированный JSX кладутся в один HTML, сеть и Babel в браузере не нужны.

```bash
node ~/.gemini/config/skills/animations/scripts/build-anim.mjs scene.jsx -o scene.html
node ~/.gemini/config/skills/video-export/scripts/render.mjs scene.html --duration 8 --fps 60 --out scene.mp4
```

- `<Stage duration={...}>` — корень: автоскейл, скраббер, play/pause. Под рендерером (и с `?export=1`) скраббера нет, окно 1:1, сам не играет.
- `<Sprite start end>` — отрезок времени. Ребёнок-функция вызывается внутри провайдера: `useSprite()` даёт 0..1 внутри спрайта.
- `useTime()` — позиция таймлайна в секундах. `window.__setTime(t)` ставит время снаружи (так снимает `video-export`).
- `Easing` — `linear`, `easeIn`, `easeOut`, `easeInOut`, `easeInCubic/OutCubic/InOutCubic`, `expo` (это expoIn), `expoOut`,
  `expoInOut`, `back` (это backIn), `backOut`, `backInOut`, `elastic`, `bounce`/`bounceOut`, `css`, `bezier(x1,y1,x2,y2)`.
- `interpolate(t, [from, to], easing)` зажимает время и значение в 0..1; **`tween`** зажимает только время, а результат
  кривой отдаёт как есть: для `backOut`, `elastic`, `bounce` (они выходят за 1 и возвращаются).
- `entryFade`, `entryRise`, `exitFade` — готовые входы и выходы.

```jsx
<Stage duration={8} width={1920} height={1080}>
  <Sprite start={0} end={3}>
    {() => {
      const p = useSprite();
      const y = tween(p, [40, 0], Easing.backOut);
      return <h1 style={{ transform: `translateY(${y}px)`, opacity: interpolate(p, [0, 1], Easing.easeOut) }}>Hello</h1>;
    }}
  </Sprite>
</Stage>
```

## Живой 3D-лендинг и график на Remotion

- `assets/aud-site3d/`: лендинг из `content.json` одним `index.html` (стеклянные фигуры three.js, название из частиц, калькулятор, форма-заглушка).
  `python ~/.gemini/config/skills/animations/assets/aud-site3d/build.py --content content.json --out <папка>` (без `--no-check` ещё прогон в браузере на 1920 и 390 px).
  Слова, порванные переносом в заголовках, `check.py` не ловит: следом `python …/aud-site3d/engine/check_words.py <папка>`.
  Цикл реального времени без `render(t)`: покадрово в MP4 его не снять. Поля, зашитые тексты, пересборка движка, лицензии: `references/aud-site3d.md`.
- `assets/five-bars/`: проект Remotion (копируй в свою папку, `npm ci`), данные отдельно от вида, тесты в `tests/`. `npm run build` не даёт видео,
  MP4 даёт `npx remotion render FiveBars out.mp4`. Подробно: `references/five-bars.md`.

## Принципы

- **Всё происходит в долях секунды.** Не в кадрах: 24/30/60 к/с — забота рендерера.
- **Перекрытия — благо.** Последние 0,3 с одного отрезка пересекаются с первыми 0,3 с следующего.
- **Кривая не декорация.** Входы `expoOut`/`outCubic`/`backOut`, выходы `easeIn`, одновременное `inOutCubic`, камеры `linear`.
- **Не анимируй всё.** Один-два главных объекта движутся, остальное стоит. Что-то осмысленное меняется примерно каждые 0,5 с.
- **Кадр — чистая функция `t`.** Без `Date`, `Math.random`, таймеров, CSS-анимаций; случайность из `rng(seed)`.
- **Предпросмотр не перебивает рендерер.** Своё `requestAnimationFrame` отключается, как только время поставили снаружи.

## Экспорт в видео

`video-export` (не `export-png`: тот снимает отдельные картинки). Страница должна отдавать `window.__setTime(t)` или `window.render(t)`:
React-движок это делает сам, Canvas-шаблон тоже. Чистые CSS-keyframes снять нельзя: рендерер предупредит.

## Что НЕ делать

- Не имитируй keyframes через JS-таймауты.
- Не тащи GSAP / Framer Motion / Popmotion, если хватает встроенного движка (для GSAP-титров есть `hyperframes`).
- Не подключай React и Babel с CDN: сборщик кладёт React в страницу сам (копии лежат в `vendor/`), так страница живёт без сети.
- Не синхронизируй со звуком через `setTimeout`: источник правды `audio.currentTime` или карта долей `video-editor/scripts/music_map.py`.
- Не копируй чужой интерфейс или бренд один в один (`content-policy`).

## Known Gotchas (Auto-Learned)

- **[2026-11-05] При потоковом декодировании rawvideo rgb24 из yuv420p видео через FFmpeg фильтр crop=w:h:x:y с нечётной высотой h (например th=99) FFmpeg молча усекает выходную высоту до чётной (98), из-за чего чтение буфера размера w*h*3 в Python сдвигает каждый кадр по вертикали на 1 строку** → **Fix:** Всегда задавать чётные значения ширины и высоты (tw, th кратные 2, например 208x88 вместо 208x99) в фильтре crop перед выводом rawvideo из yuv420p источника
