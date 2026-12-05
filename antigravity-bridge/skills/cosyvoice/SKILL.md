---
name: "cosyvoice"
description: "CosyVoice 2 / 3 (FunAudioLLM/CosyVoice на ~/tools/CosyVoice, your GPU): локальная мультиязычная озвучка (TTS) и zero-shot клонирование голоса по 3–10 секундам референса, управление эмоцией/темпом через текстовые инструкции (instruct TTS) и кросс-языковой синтез ($0, локально). Триггеры: «cosyvoice», «козивойс», «клонируй голос локально», «локальный tts на разных языках»"
recommended_model: "claude-opus-5-5"
---


# CosyVoice (`cosyvoice` на `~/tools\CosyVoice`) — Локальная озвучка и Zero-Shot клон голоса

Локальная альтернатива облачному TTS для пакетной мультиязычной озвучки, zero-shot клонирования голоса спикера по короткому WAV-образцу и эмоционального контроля (`instruct`).

> **Важно**: для фирменного голоса владелец в продакшене по умолчанию используется навык `elevenlabs` (`ELEVENLABS_VOICE_ID_RU`). Используй `cosyvoice`, когда нужен локальный zero-shot клон ($0), массовая черновая озвучка или тонкий эмоциональный instruct-контроль на your GPU.

## Инфраструктура
- Репозиторий: `~/tools\CosyVoice` (`cosyvoice/cli/cosyvoice.py`, `webui.py`, `runtime/`)
- Веса моделей: `~/models\CosyVoice` (`Fun-CosyVoice3-0.5B`, `CosyVoice2-0.5B`)

## Быстрый запуск через скрипт навыка

```powershell
# Проверить статус установки ~/tools\CosyVoice и доступных чекпоинтов на ~/models\CosyVoice
python "~/.gemini/config/skills\cosyvoice\scripts\cosyvoice_cli.py" status
```
