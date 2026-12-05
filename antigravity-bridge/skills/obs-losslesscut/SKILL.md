---
name: "obs-losslesscut"
description: "OBS Studio (obs64.exe + obsws-python WebSocket API) и LosslessCut v3.70.2 (~/tools/LosslessCut/LosslessCut.exe + генератор проектных файлов .llc и мгновенная нарезка видео по ключевым кадрам без перекодирования и потери качества). Триггеры: «obs studio», «управляй obs», «начни запись экрана obs», «losslesscut», «быстрый монтаж без потери качества», «нарежь без перекодирования»"
recommended_model: "claude-opus-5-5"
---


# OBS Studio + LosslessCut (`obs-losslesscut`) — Запись экрана и мгновенный монтаж без перекодирования

Связка для захвата видео/экрана через OBS Studio (с программным управлением сценами и записью по WebSocket `obsws-python`) и сверхбыстрой нарезки многогигабайтных исходников без потери качества через LosslessCut (`.llc` EDL / `-c copy`).

## Инфраструктура
- **OBS Studio**: `C:\Program Files\obs-studio\bin\64bit\obs64.exe` + Python-клиент `obsws-python` (порт `4455`).
- **LosslessCut v3.70.2**: `~/tools\LosslessCut\LosslessCut.exe`

## Скрипты навыка

```powershell
# 1. Проверить статус OBS Studio и LosslessCut
python "~/.gemini/config/skills\obs-losslesscut\scripts\obs_control.py" status

# 2. Сгенерировать проект .llc для LosslessCut ИЛИ мгновенно вырезать сегменты без перекодирования (-c copy)
python "~/.gemini/config/skills\obs-losslesscut\scripts\losslesscut_edl.py" "./video-jobs\raw.mp4" --segments "00:00:05-00:00:25,00:01:10-00:01:45" --export-lossless
```
