# Reference Models & Infrastructure (v7.6)

This reference guide outlines the architecture, decision models, execution tiers, and infrastructure components of the Antigravity Business Assistant Pack.

---

## 1. Decision Models (System One)
Antigravity utilizes a 3-stage decision and routing pipeline to determine optimal execution strategies and skill invocation without manual intervention:
1. **Stage 1 (Local ONNX)**: Fast 384-dimensional semantic embedding lookup via `skill_router_head.py` (`:8215`) for immediate skill matching (~50ms).
2. **Stage 2 (Local FRIDA Daemon)**: Optional local decision daemon (`frida_decision_daemon.py` at `:8216`) for complex multi-parameter classification.
3. **Stage 3 (Cloud System One)**: Cloud-based decision model (`gemini-decision-1` via `jev_client.py --route gemini` using `GOOGLE_API_KEY`) with fallback to local TypeSafe rules (`jev-1.14`).

---

## 2. Text, Coding & Subagent Models
- **Anthropic Max Pool (`$0`)**: 
  - `claude-fable-5-2` (`-m claude-fable-5-2 -e max --own-codebase`) for core implementation and coding waves.
  - `claude-opus-5-5` (`-m opus -e max`) for deep architecture, planning, and executive reviews.
  - `claude-sonnet-5-5` and `claude-haiku-4-5-20251001` for fast auxiliary tasks.
- **OpenAI / Codex (`$0`)**:
  - `gpt-6.2-astra` (`-m gpt-6.2-astra -e max`) as primary assistant/code engine.
  - `gpt-6.2-sol` for fast fallback.
- **Gemini Fleet**:
  - `gemini-4-carbon`, `gemini-4-argon`, `gemini-4-neon`, `gemini-4-hydrogen` (1M/64K, `-e xhigh` Orchestrator), `gemini-3.1-pro-preview` (2M context), and `gemini-3.8-flash`.

---

## 3. Image, Audio & Video Models
- **Images**: 
  - `gemini-3.1-flash-image-preview` (NB2 Flash, default)
  - `gemini-3.1-flash-lite-image` (NB2 Lite)
  - `gemini-3-pro-image-preview` (NB Pro)
  - `gpt-image-2.5-sunburst` / `gpt-image-2.5-flare` (text rendering & transparent backgrounds).
- **Video & Audio**:
  - Veo 3.1 (`veo-3.1-{fast-,}generate-preview`) for AI video generation.
  - Runway Seedance 2.5 (`runway_client.py`).
  - ElevenLabs (`eleven_multilingual_v2` / `eleven_v4`) for voice synthesis.
  - Deepgram & WhisperX for transcription.

---

## 4. Portable Directory Layout
- Config Root: `~/.gemini/config/`
- Bridge & Tools: `~/.gemini/antigravity-bridge/`
- State & Databases: `~/.gemini/antigravity-bridge/state/` (or via `AGY_STATE_DIR` environment variable).
- Skills: `~/.gemini/config/skills/`
