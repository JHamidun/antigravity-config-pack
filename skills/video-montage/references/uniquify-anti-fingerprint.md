# Uniquify for Reposts (anti-fingerprint)

Чтобы перезалить смонтированный reel без флага «duplicate/previously shared», надо сломать
ТРИ слоя детекции сразу. Простые crop / brightness / re-encode / metadata-strip поодиночке
НЕ работают — визуальные CNN обучены быть к ним инвариантными.

| Слой | Что матчит | Что ломает |
|---|---|---|
| **Visual CNN embedding** | инвариантен к crop/brightness/re-encode | per-frame temporal grain, hue shift, лёгкий геометрический warp (barrel), vignette |
| **Audio fingerprint** | акустический отпечаток дорожки (Shazam-style), переживает re-encode | едва слышный noise bed под аудио + полный re-encode |
| **Perceptual hash + metadata** | хеш файла, метаданные контейнера, GOP/keyframe layout | `-map_metadata -1`, смена кодека/битрейта, смена GOP (`-g 18 -bf 3`) |

## Low-distortion вариант (для роликов с запечёнными карточками/сабами)

Без barrel distortion и vignette — они гнут прямые края карточек:

```bash
ffmpeg -y -i in.mp4 \
  -vf "crop=iw*0.93:ih*0.93,scale=1080:1920:flags=lanczos,\
hue=h=6,eq=brightness=0.008:contrast=1.015:saturation=1.03,\
noise=c0s=6:c0f=t+u" \
  -c:v libx264 -preset medium -crf 19 -pix_fmt yuv420p -g 18 -bf 3 \
  -c:a aac -b:a 192k -ac 2 -ar 48000 -map_metadata -1 -movflags +faststart \
  out.mp4
```

- **Temporal grain (`noise … c0f=t`)** — рабочая лошадь: уникальная пофреймовая текстура
  ломает CNN-эмбеддинг на каждом кадре, почти невидима.
- **Center crop 93%** — убирает краевые пиксели + меняет кадрирование без warp.
- **Никогда не flip/mirror** (разворачивает запечённый текст) и **никогда не менять
  скорость/питч аудио** (рассинхрон голоса; pitch-shift детектится ~97%).
- Всё ещё флагается → поднять grain `c0s=8` и `hue=h=9` ПРЕЖДЕ чем трогать геометрию.

## Audio-слой (не пропускать)

Uniquify только картинки оставляет отпечаток дорожки — этого одного хватает для флага.
Подмешать неслышимый noise bed и полностью пере-энкодить:

```bash
# ~ -45 dB розовый шум длиной клипа, под оригинальное аудио
ffmpeg -y -i in.mp4 \
  -filter_complex "anoisesrc=color=pink:amplitude=0.004[n];\
[0:a][n]amix=inputs=2:duration=first:weights='1 0.05'[a]" \
  -map 0:v -map "[a]" -c:v copy -c:a aac -b:a 192k -ar 48000 out.mp4
```

Pink noise на ~0.4% амплитуды ниже перцептивного пола, но меняет отпечаток; всё ещё
матчится → `amplitude=0.008`.

## Aggressive вариант (БЕЗ запечённой графики)

Для plain talking-head / B-roll без карточек можно добавить геометрию:

```bash
ffmpeg -y -i in.mp4 \
  -vf "lenscorrection=k1=0.04:k2=0.02,\
crop=iw*0.95:ih*0.95:(iw*0.03):(ih*0.028),scale=1080:1920:flags=lanczos,\
hue=h=4,eq=brightness=0.01:contrast=1.02:saturation=1.04,\
noise=c0s=4:c0f=t+u,vignette=PI/6" \
  -c:v libx264 -preset medium -crf 19 -pix_fmt yuv420p -g 18 -bf 3 \
  -c:a aac -b:a 192k -ac 2 -ar 48000 -map_metadata -1 -movflags +faststart \
  out.mp4
```

| Фильтр | Слой | Эффект |
|---|---|---|
| `lenscorrection k1/k2` | visual | мягкий barrel warp, CNN не разворачивает |
| `crop … (iw*0.03):(ih*0.028)` | visual+hash | off-center crop |
| `hue` + `eq` | visual | сдвиг цветового пространства |
| `noise c0s=4 c0f=t` | visual | пофреймовый grain |
| `vignette=PI/6` | visual | меняет глобальную сигнатуру яркости |
| `-g 18 -bf 3` | hash | другой GOP layout |
| `-map_metadata -1` | metadata | срез тегов контейнера |

⚠️ НЕ применять к роликам с карточками/саб-боксами: `lenscorrection` и `vignette` гнут
прямые края — видны кривые прямоугольники и тёмные углы. Для них — low-distortion выше.

## Связка с safe zones

Center-crop uniquify зумит ~×1.075 и съедает поля безопасных зон — контент ставить с
дополнительным отступом, потом перемерить на ФИНАЛЬНОМ (uniq'нутом) кадре, не на базовом.
