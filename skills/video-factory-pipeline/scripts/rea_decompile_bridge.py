#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
rea_decompile_bridge.py — Декомпилятор референс-роликов (на базе JuneYaooo/rea-video)
и маппер в производственный конверт нашего видео-конвейера (video-factory-pipeline / video-montage / ai-creative-factory-ru).

Что делает:
1. Прогоняет входной видеоролик через ядро `rea_video` (10 базовых классов кадра + 7 AI-правок +
   5 операторских измерений + 12 схем света + 4 вертикальных слоя + 3 аудио-стема + BPM/SFX-привязка
   + DP-группировка `edit_shot -> generation_unit` по правилам S01–S07).
2. Переводит китайско/англоязычную матрицу моделей `rea_video` (Jimeng/Doubao/Hailuo/OiiOii)
   в КАНОНИЧЕСКИЙ СТЕК владелец 2026:
   - `code_render` / `text_or_ui_dominant` -> Remotion v4.0.506 (`sketch-course-video`, `paper-collage-video`, `video-shotcraft`, `code-cartoon`)
   - `screen_capture` / `screen_ui` -> `screencast-agent` (60fps auto-zoom) / Playwright capture
   - `ai_video` (product_hero / complex_camera / recurring_character) -> `Veo 3.1` (`veo-3.1-generate-preview`) / `Runway Seedance 2.5` + старт-фреймы `gpt-image-2.5-sunburst` / `gemini-3.1-flash-image-preview` (NB2 Flash)
   - `avatar` / `talking_head_frontal` -> живая запись со спикером (`sketch-course-video` кружок/фуллскрин + `nvidia-broadcast` Eye Contact / Studio Voice) или `HeyGen Avatar V` / `Sync Lipsync 2 Pro` (`course-factory` маршрут D)
   - `cg_3d` -> `threejs-vfx` (Three.js r187 + GPU Pathtracer + Jolt) / `blender-3d` (Blender 5.2 MCP) / `manim`
   - `anim_2d` -> `code-cartoon` (11 стилей, цветной карандаш / анимация на двойках)
   - `stop_motion` -> `paper-collage-video` (Remotion 9:16 бумажная перекладка)
   - `still_motion` / `static_hold` -> локальный `ffmpeg` Ken Burns с измеренными `zoom_per_s` и `pan_px_per_s`
   - Аудио: `elevenlabs` (`eleven_v4` / `eleven_multilingual_v2`, `alignment_audio.py`), `whisperx` (word-level караоке), `ace-step` (your GPU) / `suno` v5.
3. Генерирует готовый `production.json` (конверт `video-montage` / `video-factory-pipeline` со стадиями 1–6)
   и русскоязычный инженерный отчёт `decompile_plan_ru.md`.

Использование:
  python rea_decompile_bridge.py <video.mp4> -o <out_dir> [--mode adapt|fidelity] [--vlm]
  python rea_decompile_bridge.py --from-breakdown <out_dir/breakdown.json> -o <out_dir>
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

REA_REPO = Path(r"./work\rea-video-inspect")

# Канонический маппинг 10 базовых классов rea-video -> наши маршруты, скиллы и модели (2026)
creator_STACK_MAP = {
    "live_action": {
        "route": "footage",
        "our_skill": "video-editor / sketch-course-video / nvidia-broadcast",
        "primary_engine": "live_camera + nvidia-broadcast (studio_voice, eye_contact)",
        "fallback_ai_engine": "veo-3.1-generate-preview / seedance-2.5 (i2v_first_frame от gpt-image-2.5-sunburst)",
        "rule_ru": "Живая съёмка по замеренной схеме света/крупности (12 сетапов rea-video); если пересъёмка невозможна — старт-фрейм через gpt-image-2.5-sunburst и оживление в Veo 3.1 / Seedance 2.5.",
    },
    "ai_video": {
        "route": "generated",
        "our_skill": "video-generation + image-generation",
        "primary_engine": "veo-3.1-generate-preview / runway-seedance-2.5",
        "keyframe_engine": "gpt-image-2.5-sunburst (финал/текст/референсы) | gemini-3.1-flash-image-preview (NB2 Flash черновики)",
        "rule_ru": "Сначала сгенерировать и утвердить опорные кадры (first/last frame), затем батчить смежные шоты одной сцены в единый generation_unit (правило S01, до 8–15 с). Весь текст/типографику вынести в кодовый слой Remotion (правило S04).",
    },
    "avatar": {
        "route": "avatar",
        "our_skill": "sketch-course-video / heygen / course-factory (route D)",
        "primary_engine": "живой спикер (Real-ESRGAN x4 + Studio Voice) | HeyGen Avatar V | Sync Lipsync 2 Pro",
        "rule_ru": "В уроках ExampleProduct — живое видео спикера (не фото!) в скетч-сторисах v3; для авто-шортсов и дубляжа — HeyGen Avatar V или Sync Lipsync 2 Pro поверх таймингов ElevenLabs.",
    },
    "cg_3d": {
        "route": "motion",
        "our_skill": "threejs-vfx / blender-3d / manim",
        "primary_engine": "threejs-vfx (Three.js r187 + Pathtracer + Jolt) | blender-3d (Blender 5.2 MCP)",
        "rule_ru": "Точная 3D-геометрия, вращение продукта и физика — кодом в threejs-vfx или Blender 5.2 MCP (либо рендер болванки из Blender как motion-reference для Seedance 2.5).",
    },
    "code_render": {
        "route": "motion",
        "our_skill": "video-shotcraft / sketch-course-video / remotion-best-practices / hyperframes",
        "primary_engine": "Remotion v4.0.506 / HTML+GSAP+Playwright",
        "rule_ru": "100% детерминированный рендер в Remotion v4.0.506 по извлечённым текстовым трекам, вёрстке и кривым анимации. Генеративные видео-модели НЕ использовать.",
    },
    "screen_capture": {
        "route": "footage",
        "our_skill": "screencast-agent / dev-browser",
        "primary_engine": "screencast-agent (60fps + auto-zoom к кликам) | Playwright video capture",
        "rule_ru": "Запись реального интерфейса через screencast-agent с автоматическим зумом к курсору/кликам или программная реконструкция UI в Remotion.",
    },
    "still_motion": {
        "route": "motion",
        "our_skill": "video-montage / video-editor",
        "primary_engine": "local_ffmpeg (zoompan с предварительным upscale) / Remotion",
        "rule_ru": "Статичный кадр (реальное фото или gpt-image-2.5-sunburst) + точное воспроизведение замеренных параметров Ken Burns (zoom_per_s, pan_px_per_s) локально через FFmpeg/Remotion ($0).",
    },
    "static_hold": {
        "route": "motion",
        "our_skill": "video-montage",
        "primary_engine": "local_ffmpeg / Remotion static card",
        "rule_ru": "Стоп-кадр / карточка без движения ($0).",
    },
    "anim_2d": {
        "route": "motion",
        "our_skill": "code-cartoon",
        "primary_engine": "code-cartoon (11 стилей, цветной карандаш по дефолту, анимация на двойках + ElevenLabs)",
        "rule_ru": "Программная 2D-мультипликация через code-cartoon с картой рта по огибающей громкости (mouth_map.py + voice_envelope.py).",
    },
    "stop_motion": {
        "route": "motion",
        "our_skill": "paper-collage-video",
        "primary_engine": "paper-collage-video (Remotion 9:16 нарезанная бумага, ~12 fps stepped motion)",
        "rule_ru": "Бумажный коллаж / перекладка на Remotion с разделением слоёв (фон, бумага с тенью, стикер героя, плёночное зерно поверх) и пословной синхронизацией alignment_audio.py.",
    },
}

# 7 правил сегментации и батчинга из rea-video (S01–S07)
SEGMENTATION_RULES_RU = [
    ("S01-merge-multishot", "Смежные или перебитые UI/скриншотами кадры одного персонажа и одной сцены (Bhattacharyya distance < 0.5) сливаются в ОДИН generation_unit (4–15 с), а UI-вставки кладутся поверх на монтаже."),
    ("S02-split-duration", "Кадр длиннее лимита модели (8–15 с) режется в точке покоя движения; следующий сегмент стартует с последнего кадра предыдущего (i2v_first_frame)."),
    ("S03-split-transition", "Переходы через перекрытие (whip-pan, смена одежды, вспышка) режутся ровно по кадру перекрытия и управляются парой first_last_frame."),
    ("S04-vertical-layers", "ЗАПРЕЩЕНО просить видео-модель (Veo/Seedance) рисовать кириллицу, плашки, субтитры и UI — всё текстовое отделяется в верхний кодовый слой (Remotion / ASS / PNG-overlay)."),
    ("S05-end-state", "В промпте каждого generation_unit явно фиксируется не только процесс движения, но и точное КОНЕЧНОЕ состояние кадра для стыковки со следующим."),
    ("S06-hardcut-guard", "Внутри одного мультишот-юнита не держать более 8–10 с непрерывных жёстких склеек."),
    ("S07-long-video", "Длинные ролики (>45 с) делятся на смысловые акты с проверкой паспортов персонажа/продукта на стыках."),
]


def run_rea_decompose(video_path: Path, out_dir: Path, use_vlm: bool = False, lang: str = "en") -> Path:
    """Запускает rea_video decompose из локального клона ./work\\rea-video-inspect."""
    out_dir.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{REA_REPO}{os.pathsep}{existing_pp}" if existing_pp else str(REA_REPO)
    cmd = [sys.executable, "-m", "rea_video", "decompose", str(video_path), "-o", str(out_dir), "--lang", lang]
    if use_vlm:
        cmd.append("--vlm")
    print(f"[rea_decompile_bridge] Running: {' '.join(cmd)}")
    subprocess.run(cmd, env=env, check=True)
    return out_dir / "breakdown.json"


def select_overall_route(shot_counts: dict[str, float], total_dur: float) -> str:
    """Выбирает главный маршрут конверта Stage 1 (brief/route) по долям длительности 10 классов."""
    if total_dur <= 0:
        return "generated"
    shares = {k: v / total_dur for k, v in shot_counts.items()}
    active_families = set()
    for k, sh in shares.items():
        if sh >= 0.15:
            active_families.add(creator_STACK_MAP.get(k, {}).get("route", "generated"))
    if len(active_families) >= 2:
        return "hybrid"
    if shares.get("code_render", 0) + shares.get("still_motion", 0) + shares.get("static_hold", 0) + shares.get("anim_2d", 0) + shares.get("stop_motion", 0) >= 0.6:
        return "motion"
    if shares.get("avatar", 0) >= 0.5:
        return "avatar"
    if shares.get("live_action", 0) + shares.get("screen_capture", 0) >= 0.6:
        return "footage"
    return "generated"


def convert_breakdown_to_our_pipeline(breakdown_path: Path, out_dir: Path, mode: str = "adapt") -> tuple[Path, Path]:
    """Превращает breakdown.json от rea-video в наш конверт production.json и отчёт decompile_plan_ru.md."""
    data = json.loads(breakdown_path.read_text(encoding="utf-8"))
    video_info = data.get("video") or {}
    shots = data.get("shots") or []
    audio = data.get("audio") or {}
    packaging = data.get("packaging") or {}
    prod = data.get("production") or {}

    dur_by_label: dict[str, float] = {}
    our_shots = []
    for s in shots:
        idx = s.get("index", len(our_shots) + 1)
        dur = float(s.get("duration") or (float(s.get("end", 0)) - float(s.get("start", 0))))
        base = s.get("base") or {}
        label = base.get("label", "ai_video")
        conf = base.get("confidence", base.get("prob", 0.0))
        dur_by_label[label] = dur_by_label.get(label, 0.0) + dur
        stack = creator_STACK_MAP.get(label, creator_STACK_MAP["ai_video"])

        aspects = s.get("aspects") or {}
        framing = ((aspects.get("framing") or {}).get("result") or {}).get("shot_size")
        cam_move = ((aspects.get("camera") or {}).get("result") or {}).get("movement")
        light_setup = ((aspects.get("lighting") or {}).get("result") or {}).get("setup_name")
        grade_style = ((aspects.get("grade") or {}).get("result") or {}).get("style")

        feats = s.get("features") or {}
        kb_params = None
        if label == "still_motion":
            kb_params = {
                "zoom_per_s": round(float(feats.get("zoom_per_s", 0.0)), 4),
                "pan_px_per_s": round(float(feats.get("pan_px_per_s", 0.0)), 2),
                "pan_dir_deg": round(float(feats.get("pan_dir_deg", 0.0)), 1),
            }

        our_shots.append({
            "index": idx,
            "start": round(float(s.get("start", 0.0)), 3),
            "end": round(float(s.get("end", 0.0)), 3),
            "duration": round(dur, 3),
            "rea_label": label,
            "rea_confidence": round(float(conf or 0.0), 3),
            "ai_edits": base.get("ai_edits") or [],
            "temporal_family": (base.get("facts") or {}).get("temporal_family"),
            "our_route": stack["route"],
            "our_skill": stack["our_skill"],
            "our_engine": stack["primary_engine"],
            "cinematography": {
                "shot_size": framing,
                "camera_motion": cam_move,
                "lighting_setup": light_setup,
                "color_grade": grade_style,
            },
            "ken_burns": kb_params,
            "evidence": base.get("evidence") or [],
            "prompt": ((s.get("plan") or {}).get("capsule") or {}).get("prompt") or "",
            "status": "planned",
        })

    total_dur = float(video_info.get("duration") or sum(x["duration"] for x in our_shots) or 1.0)
    overall_route = select_overall_route(dur_by_label, total_dur)

    envelope = {
        "schema_version": "creator-rea-bridge.v1",
        "mode": mode,
        "source_video": video_info,
        "brief": {
            "goal": "watch",
            "platform": "reels",
            "seconds": round(total_dur, 2),
            "constraints": [
                "Кириллицу и UI-плашки рендерить ТОЛЬКО в кодовом слое (Remotion / ASS / PNG-overlay), не в видео-модели (S04-vertical-layers).",
                "Реакции и CTA сверять с каноном канала @your_handle.",
            ],
        },
        "route": {
            "primary": overall_route,
            "duration_by_rea_class_s": {k: round(v, 2) for k, v in sorted(dur_by_label.items(), key=lambda kv: -kv[1])},
            "share_by_rea_class_pct": {k: round(v / total_dur * 100, 1) for k, v in sorted(dur_by_label.items(), key=lambda kv: -kv[1])},
            "segmentation_rules": dict(SEGMENTATION_RULES_RU),
        },
        "audio_plan": {
            "bpm": (audio.get("music") or {}).get("bpm") or audio.get("bpm"),
            "beat_synced_cuts": (audio.get("editing") or {}).get("beat_sync_ratio"),
            "voice_source_detected": ((audio.get("provenance") or {}).get("voice") or {}).get("source"),
            "music_source_detected": ((audio.get("provenance") or {}).get("music") or {}).get("source"),
            "our_voice_engine": "elevenlabs (eleven_v4 / eleven_multilingual_v2 + alignment_audio.py)",
            "our_music_engine": "ace-step (your GPU local) | suno v5 | library BGM",
            "our_captions_engine": "whisperx (word-level) -> Remotion @remotion/captions / gen_subs.py ASS",
        },
        "packaging_layers": {
            "subtitle_count": len((packaging.get("subtitles") or {}).get("items") or []),
            "styled_text_count": len(packaging.get("text") or []),
            "stickers_or_pip_count": len(packaging.get("stickers") or []),
        },
        "generation_units_rea": prod.get("generation_units") or [],
        "shooting_setups_rea": prod.get("shooting_setups") or [],
        "shots": our_shots,
    }

    prod_json_path = out_dir / "production_envelope.json"
    prod_json_path.write_text(json.dumps(envelope, ensure_ascii=False, indent=2), encoding="utf-8")

    # Строим читаемый инженерный план на русском
    lines = [
        f"# Декомпиляция референса и план сборки (`{video_info.get('path') or breakdown_path.parent.name}`)",
        "",
        f"- **Хронометраж**: `{total_dur:.1f} с` · **Кадров (edit_shots)**: `{len(our_shots)}` · **Главный маршрут конверта**: **`{overall_route}`** (`mode={mode}`)",
        f"- **Распределение по 10 классам `rea-video`**: " + ", ".join(
            f"`{k}`: {v:.1f}с ({v / total_dur * 100:.0f}%)" for k, v in sorted(dur_by_label.items(), key=lambda kv: -kv[1])
        ),
        f"- **Звук**: BPM `{(envelope['audio_plan']['bpm'] or '—')}` · Источник голоса: `{envelope['audio_plan']['voice_source_detected'] or 'auto'}` · Источник музыки: `{envelope['audio_plan']['music_source_detected'] or 'auto'}`",
        f"- **Вертикальные слои упаковки (`S04`)**: субтитров `{envelope['packaging_layers']['subtitle_count']}`, титров/плашек `{envelope['packaging_layers']['styled_text_count']}`, стикеров/PiP `{envelope['packaging_layers']['stickers_or_pip_count']}`",
        "",
        "## 1. Чем делаем каждый тип кадра в стеке владелец (2026)",
        "",
        "| Класс `rea-video` | Доля | Наш маршрут | Наш навык (`@skills`) | Движок / Модель |",
        "|---|---:|---|---|---|",
    ]
    for k, v in sorted(dur_by_label.items(), key=lambda kv: -kv[1]):
        st = creator_STACK_MAP.get(k, creator_STACK_MAP["ai_video"])
        lines.append(f"| `{k}` | {v:.1f}с ({v/total_dur*100:.0f}%) | `{st['route']}` | `{st['our_skill']}` | {st['primary_engine']} |")

    lines += [
        "",
        "## 2. Покадровый план (`edit_shots` → инструменты)",
        "",
        "| # | Таймкод | Длит. | Класс (`conf`) | Семейство движения | Крупность / Камера / Свет | Наш инструмент |",
        "|---:|---|---:|---|---|---|---|",
    ]
    for s in our_shots:
        c = s["cinematography"]
        cam_str = " · ".join(str(x) for x in (c.get("shot_size"), c.get("camera_motion"), c.get("lighting_setup"), c.get("color_grade")) if x) or "—"
        if s["ken_burns"]:
            cam_str += f" (zoom {s['ken_burns']['zoom_per_s']*100:+.1f}%/s, pan {s['ken_burns']['pan_px_per_s']:.0f}px/s)"
        lines.append(
            f"| {s['index']} | `{s['start']:.1f}–{s['end']:.1f}s` | {s['duration']:.1f}s | `{s['rea_label']}` ({s['rea_confidence']:.2f}) | `{s['temporal_family'] or '—'}` | {cam_str} | `{s['our_skill']}` → {s['our_engine']} |"
        )

    lines += [
        "",
        "## 3. Правила батчинга `edit_shot → generation_unit` (`S01`–`S07`)",
        "",
    ]
    for rid, rdesc in SEGMENTATION_RULES_RU:
        lines.append(f"- **`{rid}`**: {rdesc}")

    md_path = out_dir / "decompile_plan_ru.md"
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return prod_json_path, md_path


def main() -> None:
    ap = argparse.ArgumentParser(description="Декомпилятор референс-видео (rea-video) -> наш производственный конверт.")
    ap.add_argument("video", nargs="?", help="Путь к видеофайлу (.mp4/.mov)")
    ap.add_argument("--from-breakdown", help="Готовый breakdown.json (пропустить прогон rea-video)")
    ap.add_argument("-o", "--out-dir", required=True, help="Папка для сохранения артефактов")
    ap.add_argument("--mode", choices=["adapt", "fidelity"], default="adapt", help="adapt (по умолчанию) или fidelity")
    ap.add_argument("--vlm", action="store_true", help="Включить VLM-проход в rea-video")
    args = ap.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.from_breakdown:
        bd_path = Path(args.from_breakdown)
    elif args.video:
        bd_path = run_rea_decompose(Path(args.video), out_dir, use_vlm=args.vlm)
    else:
        ap.error("Укажи путь к видео или --from-breakdown <breakdown.json>")
        return

    prod_json, md_plan = convert_breakdown_to_our_pipeline(bd_path, out_dir, mode=args.mode)
    print(f"[OK] Конверт сохранён: {prod_json}")
    print(f"[OK] Русский план сборки: {md_plan}")


if __name__ == "__main__":
    main()
