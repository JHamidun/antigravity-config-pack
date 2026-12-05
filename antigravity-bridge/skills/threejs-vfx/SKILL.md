---
name: "threejs-vfx"
description: "3D WebGL/WebGPU VFX-стек: Three.js r187 + GPU Pathtracer + Jolt Physics + pmndrs/postprocessing + Three.quarks + Tweakpane. Триггеры: «three.js сцена», «gpu pathtracer», «jolt physics», «частицы в three.js», «tweakpane»"
recommended_model: "claude-opus-5-5"
---


# Three.js VFX & Physics Stack (`threejs-vfx`)

Готовый предсобранный стек 3D-графики, трассировки лучей, столкновений твёрдых тел, систем частиц и пост-обработки в `./work\opus-media-stack`.

## Установленные пакеты в `./work\opus-media-stack\node_modules`
1. **`three@0.187.0`** — ядро 3D-сцены, PBR-материалы, камеры, GLTF/GLB загрузчики.
2. **`three-gpu-pathtracer@0.0.28`** (`WebGLPathTracer`) — фотореалистичный GPU path tracing с глобальным освещением, каустикой и мягкими отражениями прямо в браузере.
3. **`jolt-physics@1.1.1`** — высокопроизводительный WASM-движок физики столкновений, рэгдоллов, транспорта и разрушений (используется в Horizon Forbidden West / Death Stranding 2).
4. **`postprocessing@6.39.6`** (`pmndrs/postprocessing`) — `EffectComposer`, `SelectiveBloomEffect`, `DepthOfFieldEffect`, `ChromaticAberrationEffect`, `SMAAEffect`, `LUT3DEffect`.
5. **`three.quarks@0.17.1`** — визуальные спецэффекты и GPU-системы частиц (искры, огонь, дым, следы мечей, порталы, взрывы).
6. **`tweakpane@4.0.5`** — интерактивная панель параметров сцены в реальном времени (свет, физика, шейдеры, камера).
7. **`animejs@4.5.0`** + **`motion@14.9.1`** + **`lottie-web@5.13.0`** — таймлайн-анимация параметров камеры и UI-оверлеев.

## Быстрый генератор сцены

```powershell
# Сгенерировать готовую интерактивную 3D-сцену со всеми 6 модулями (Three + Pathtracer + Jolt + Postprocessing + Quarks + Tweakpane)
node "~/.gemini/config/skills\threejs-vfx\scripts\scaffold_three_vfx.mjs" --out "./video-jobs\three-vfx-demo"
```
