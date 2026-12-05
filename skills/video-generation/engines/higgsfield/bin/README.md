# `bin/` — Higgsfield CLI binary (NOT in git)

`hf.exe` (Higgsfield CLI, Go/Cobra, ~8.7 MB) is **git-ignored** and not redistributed here
(it's Higgsfield's binary). Install it yourself so the engine's `router.py` / `ENGINE.md` режим (B) work.

## Install

**Option 1 — official npm package (recommended):**
```bash
npm i -g @higgsfield/cli          # installs `hf`
# then copy/symlink the resolved binary here as bin/hf.exe:
#   Windows: where hf   →  copy that .exe to engines/higgsfield/bin/hf.exe
#   *nix:    ln -s "$(which hf)" engines/higgsfield/bin/hf
```

**Option 2 — drop the binary directly:** place the Higgsfield CLI executable at
`engines/higgsfield/bin/hf.exe` (Windows) or `engines/higgsfield/bin/hf` (*nix).

## Auth (once)
```bash
./hf.exe auth login          # Clerk device-flow → approve in browser
./hf.exe account status      # verify plan + credits
```
⚠️ **Бинарь читает только свой `~/.config/higgsfield/credentials.json`, положенный `auth login`.**
`HIGGSFIELD_ACCESS_TOKEN` из `~/.claude/.credentials.master.env` бинарём НЕ используется: `router.py`
подкладывает его в окружение подпроцесса (`_run_hf`), проверка `if not token` проходит, hf.exe
запускается и отвечает `Error: Not authenticated` — отказ выглядит как проблема модели, а не логина.
Состояние на 22.08.2026: не залогинен, `credentials.json` отсутствует (есть только `.lock`).
Сначала `auth login`, и только потом любые HF-эксклюзивы.

## Note
`router.py` resolves the binary relative to itself (`../bin/hf.exe`) and only needs it for
**HF-exclusives** (Soul / Marketing Studio / Virality / Cinema Studio / reframe / draw_to_video).
Everything else routes to your own direct APIs (Veo/Runway/OpenAI/Replicate) — no hf.exe required.
If the binary is missing, `router.py` raises a clear error pointing here.
