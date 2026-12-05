# Local Voicebox & CUDA TTS Fallback Canon (`your GPU Laptop 10de:2717`)

> **Origin & License**: Adapted from `jamiepine/voicebox` (MIT License, `#52`, ⭐39.3k) and merged with our local GPU benchmarks (`references/local-voicebox-eval.md`).
> **Purpose**: `$0` offline draft voiceovers, multi-speaker dialogue pre-visualization, and exact word-timing rough cuts on our local **NVIDIA GeForce your GPU Laptop GPU (`10de:2717`, 16 GB VRAM)** before committing paid ElevenLabs credits (`eleven_multilingual_v2` / `eleven_v4`).

---

## 1. Архитектурная развилка: когда локальный CUDA TTS, а когда ElevenLabs

| Задача | Рекомендуемый движок | Стоимость | Почему |
|---|---|---|---|
| **Флагманская озвучка голосом владелец (финал в прод)** | **ElevenLabs** (`eleven_v4` / `eleven_multilingual_v2`, PVC `YOUR_VOICE_ID`) | Платно (кредиты) | Эталонный тембр PVC, живая интонация, проверенный конвейер `alignment_audio.py` + `stress_audit.py` |
| **Черновая раскадровка и проверка хронометража (`Pre-Viz` / `Animatic`)** | **Локальный CUDA TTS** (`Qwen3-TTS 1.7B` / `Chatterbox Multilingual`) | **$0 (офлайн)** | Позволяет собрать `project.json` в `sketch-course-video` или `video-shotcraft`, проверить длину фраз и синхрон анимации до траты кредитов |
| **Массовая озвучка черновиков, длинных статей, книг и 23-язычных тестов** | **Chatterbox Multilingual** / **Qwen3-TTS** / **Kokoro** | **$0 (офлайн)** | Работает локально без лимитов символов и без сетевых таймаутов |
| **Экспрессивные реплики второго плана (`[laugh]`, `[sigh]`, `[gasp]`) или дизайн голоса по текстовому описанию** | **Chatterbox Turbo** / **Qwen VoiceDesign** | **$0 (офлайн)** | Паралингвистические теги и генерация нового тембра без референсного аудио |

---

## 2. Матрица локальных движков (`Voicebox Stack`) на `your GPU Laptop (16 GB VRAM)`

| Движок | VRAM | Языки | Сильные стороны и применение в нашем стеке |
|---|---|---|---|
| **`Qwen3-TTS` (`0.6B` / `1.7B`)** | `2.5–5.5 GB` | `10` (вкл. RU/EN/AR/FR/PT) | Zero-shot клонирование по 5–10 с референса + текстовые инструкции подачи (*«speak faster, confident tone»*). Лучший выбор для мультиязычных превью |
| **`Qwen VoiceDesign` / `CustomVoice`** | `4.0–5.5 GB` | `10` | Создание нового персонажа по текстовому паспорту для `Route C` (`microdrama`) без поиска живого диктора |
| **`Chatterbox Multilingual`** | `3.5–4.5 GB` | `23` (RU, AR, FR, PT, EN и др.) | Самое широкое покрытие языков для рынков `RU / BR / MR / Global`, устойчивый zero-shot клон |
| **`Chatterbox Turbo`** | `2.8 GB` | EN + мульти | Сверхбыстрый синтез + нативная поддержка паралингвистических тегов `[laugh]`, `[sigh]`, `[gasp]` |
| **`Kokoro-82M`** | `< 1.0 GB` | EN/FR/PT/JA/ZH | Мгновенный (`>80× realtime`) легковесный синтез для технических алертов, чтения доков и EN-драфтов |

> **Дисковый инвариант (`CRITICAL`)**: все веса локальных TTS-моделей (`HF_HOME`, `TORCH_HOME`, кэши Voicebox) и выходные `.wav` файлы хранить **строго на диске `D:\`** (`~/models\tts\` и `./video-jobs\_tts_drafts\`). Никогда не скачивать многогигабайтные чекпоинты в `~\.cache\`!

---

## 3. Обязательный канон инициализации PyTorch на `your GPU Laptop (10de:2717)`

На архитектуре Ada Lovelace (`your GPU Laptop`, PCI ID `10de:2717`) драйвер по умолчанию урезает пропускную способность FP16 Tensor Cores при накоплении в FP32. Любой локальный Python-скрипт синтеза (`Qwen3-TTS`, `Chatterbox`, `Kokoro`, `WhisperX`) **обязан** включать `TF32` и `allow_fp16_accumulation` перед загрузкой модели:

```python
import os
from pathlib import Path
import torch

# 1. Жёсткая привязка кэшей весов к диску D: (защита диска C: от переполнения)
os.environ.setdefault("HF_HOME", r"~/models\hf-cache")
os.environ.setdefault("TORCH_HOME", r"~/models\torch-cache")

# 2. Канон инициализации your GPU Laptop (10de:2717) — полная скорость Tensor Cores:
torch.backends.cuda.matmul.allow_tf32 = True
torch.backends.cudnn.allow_tf32 = True
if hasattr(torch.backends.cuda.matmul, "allow_fp16_accumulation"):
    torch.backends.cuda.matmul.allow_fp16_accumulation = True


def verify_cuda_tts_env() -> dict:
    assert torch.cuda.is_available(), "CUDA GPU is required for local Voicebox TTS fallback"
    dev_name = torch.cuda.get_device_name(0)
    vram_gb = round(torch.cuda.get_device_properties(0).total_memory / (1024 ** 3), 2)
    return {
        "device": dev_name,
        "vram_gb": vram_gb,
        "tf32_matmul": torch.backends.cuda.matmul.allow_tf32,
        "fp16_accum": getattr(torch.backends.cuda.matmul, "allow_fp16_accumulation", False),
        "hf_home": os.environ["HF_HOME"],
    }
```

---

## 4. Двухпроходный пайплайн: `$0 Local Draft → Paid ElevenLabs Final`

Чтобы не жечь платные кредиты ElevenLabs на итерациях сценария и раскадровки:

1. **Проход 1 — Черновой синтез (`$0 Local CUDA Draft`)**:
   - Прогони `prepared-01/spoken.txt` (после `alignment_audio.py prepare`) через локальный `Chatterbox Multilingual` или `Qwen3-TTS` на `your GPU` в `./video-jobs\<job>\draft-local\native.wav`.
   - Сними пословные тайминги локальным `faster-whisper` (`large-v3`, `--device cuda --compute-type int8_float16`) и собери черновой рендер видео (`sketch-course-video` / `video-shotcraft`).
   - Проверь глазами: помещаются ли реплики в биты, не перекрывают ли титры важные детали, верна ли длина пауз.
2. **Проход 2 — Финальный чистовой синтез (`ElevenLabs Production`)**:
   - Когда текст и тайминг утверждены, запусти штатный защищённый конвейер `elevenlabs/scripts/provider.py preflight` → `provider.py tts --paid-generation-authorized` с голосом `YOUR_VOICE_ID` (`eleven_v4` или `eleven_multilingual_v2`) и `alignment_audio.py finish --tempo 1.06`.

---

## 5. Правила безопасности (`Security & Isolation`)

- **Никаких внешних MCP-туннелей**: если используется локальный HTTP/REST сервер Voicebox, биндить его **строго на `127.0.0.1`** (никогда не `0.0.0.0`) и не подключать непроверенный `.mcp.json` из апстрима в глобальный конфиг агента.
- **Запрет тихого фолбэка в проде**: если владелец явно заказал финальную озвучку своим голосом в ElevenLabs, а API вернул ошибку — сообщить об ошибке, а не подменять финальный файл локальным синтезом молча.
