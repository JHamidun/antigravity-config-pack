---
name: "blender-3d"
description: "Blender 5.2 + MCP for Blender (ahujasid/blender-mcp, ~/3D/blender-mcp.exe + cadquery-mcp.exe): создание и редактирование 3D-сцен, моделей, материалов, камер, освещения, физики и рендер в PNG/MP4/GLB/FBX/STL через Python API (bpy) и MCP. Триггеры: «блендер», «blender», «mcp for blender», «3d сцена в блендере», «отрендери 3d модель», «cadquery»"
recommended_model: "claude-opus-5-5"
---


# Blender 5.2 + MCP for Blender & CadQuery (`blender-3d`)

Программная генерация 3D-сцен, процедурных моделей, PBR-материалов, анимации камеры и headless-рендер на GPU (Cycles / EEVEE Next в Blender 5.2) или через живой сокет `blender-mcp`.

## Инфраструктура
- **Blender 5.2**: `C:\Program Files\Blender Foundation\Blender 5.2\blender.exe`
- **MCP-серверы в `~/3D\.mcp.json`**:
  - `~/3D\venv\Scripts\blender-mcp.exe`
  - `~/3D\venv\Scripts\cadquery-mcp.exe`
- **Репо `ahujasid/blender-mcp`**: `~/tools\blender-mcp` (аддон `addon.py` для интерактивного управления открытым Blender по порту `9876`).

## Быстрый запуск через CLI-скрипт навыка

```powershell
# 1. Проверить статус Blender 5.2, GPU-устройств и MCP-серверов
python "~/.gemini/config/skills\blender-3d\scripts\blender_cli.py" status

# 2. Запустить headless-скрипт генерации 3D-сцены (.blend / .glb / .png рендер)
python "~/.gemini/config/skills\blender-3d\scripts\blender_cli.py" render-demo --out-dir "~/3D\renders\demo"

# 3. Выполнить произвольный bpy-скрипт в Blender 5.2 без GUI
python "~/.gemini/config/skills\blender-3d\scripts\blender_cli.py" run-script --script "~/3D\my_scene.py"
```

## Known Gotchas (Auto-Learned)

- **[2026-11-09] PowerShell parses semicolons inside double-quoted ssh python -c commands** → **Fix:** Write verification script to a .py file with sys.path.insert(0, '/app'), scp to remote /tmp, and run python /tmp/script.py
- **[2026-11-14] ~/3D\blender-mcp.exe and ~/3D\venv\Scripts\blender-mcp.exe are absent (Test-Path returns False)** → **Fix:** Read ~/3D\.mcp.json: active binaries are ~\.codex\integrations\local-3d\runtime\Scripts\blender-mcp.exe and cadquery-mcp.exe with BLENDER_PATH=C:\Program Files\Blender Foundation\Blender 5.2\blender.exe
