#!/usr/bin/env python3
"""
storyboard_generator.py — Multi-Shot AI Video Storyboard & Visual Consistency Generator
Origin: Adapted from aicontentskills/ai-video-storyboard-skill (#433) for Antigravity video-generation.

Solves the "6 AI clips look like 6 different videos" problem by locking a global
`Shared Visual Theme` (color_palette, lighting_style, lens_character, film_stock,
motion_language, character_anchors) across 6-18 shots and generating ready-to-run
40-80 word English prompts per shot for Veo 3.1 (`veo-3.1-generate-preview`) and
Runway Seedance 2.5, with Cyrillic text strictly separated into post-production
overlay metadata.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

VIBE_THEMES: Dict[str, Dict[str, Any]] = {
    "cinematic": {
        "color_palette": ["#0B0F19 (Deep Obsidian)", "#F59E0B (Warm Tungsten Amber)", "#38BDF8 (Anamorphic Cyan)", "#F8FAFC (Crisp Ivory)"],
        "lighting_style": "motivated warm tungsten key light at 45 degrees with cool cyan rim light and subtle atmospheric haze",
        "lens_character": "35mm anamorphic prime lens, shallow depth of field f/2.0, subtle oval bokeh",
        "film_stock": "35mm Kodak Vision3 500T film stock, fine organic grain, smooth highlight roll-off",
        "motion_language": "deliberate gimbal dolly push-ins and locked-off tripod frames, zero handheld jitter",
    },
    "cozy": {
        "color_palette": ["#2C1E18 (Espresso Wood)", "#D97706 (Honey Amber)", "#FDE68A (Morning Sun)", "#FAF5EE (Warm Linen)"],
        "lighting_style": "golden hour natural window sunlight casting soft warm shadows across natural textures",
        "lens_character": "50mm prime lens at f/1.8, creamy foreground and background separation",
        "film_stock": "16mm Kodak Portra 400 look, warm skin tones, gentle halation",
        "motion_language": "slow fluid slider tracking movements and intimate close-up holds",
    },
    "cyber-neon": {
        "color_palette": ["#070913 (Midnight Void)", "#06B6D4 (Electric Cyan)", "#EC4899 (Magenta Pulse)", "#E2E8F0 (Chrome White)"],
        "lighting_style": "high-contrast neon practical reflections with crisp specular highlights on dark matte surfaces",
        "lens_character": "28mm wide cinema prime, deep contrast, subtle lens flare",
        "film_stock": "clean large-format digital cinema sensor, razor-sharp micro-contrast",
        "motion_language": "precision motion-control camera sweeps and dynamic parallax push-ins",
    },
    "editorial": {
        "color_palette": ["#111827 (Charcoal Ink)", "#FACC15 (Signal Yellow)", "#9CA3AF (Architectural Grey)", "#FFFFFF (Studio White)"],
        "lighting_style": "diffused overhead softbox studio lighting with clean architectural shadow geometry",
        "lens_character": "40mm rectilinear prime lens at f/2.8, tack-sharp edge-to-edge clarity",
        "film_stock": "clean medium-format digital editorial grade, neutral whites, rich blacks",
        "motion_language": "locked-off symmetrical compositions and measured linear dolly moves",
    },
    "documentary": {
        "color_palette": ["#1E293B (Slate Navy)", "#D97706 (Sodium Streetlight)", "#64748B (Concrete Grey)", "#F1F5F9 (Daylight White)"],
        "lighting_style": "available practical room lighting mixed with overcast daylight through glass",
        "lens_character": "35mm documentary prime at f/2.4, natural perspective, responsive rack focus",
        "film_stock": "organic 35mm documentary stock with realistic texture and natural color rendition",
        "motion_language": "subtle observational shoulder-rig breathing and motivated pan-with-subject movement",
    },
}

PLATFORM_DEFAULTS: Dict[str, Tuple[str, int]] = {
    "tiktok": ("9:16", 30),
    "reels": ("9:16", 30),
    "shorts": ("9:16", 60),
    "ad": ("9:16", 30),
    "explainer": ("16:9", 90),
    "landscape": ("16:9", 30),
}

PATTERNS: Dict[str, List[Tuple[str, str, str, str]]] = {
    "hook-build-payoff": [
        ("Hook", "Extreme close-up (ECU), eye-level", "fast dolly push-in", "stops the scroll with an immediate visual tension point"),
        ("Setting", "Wide establishing shot (WS), slight low angle", "slow tracking left-to-right", "establishes the environment and scale of the situation"),
        ("Build 1", "Medium shot (MS), three-quarter profile", "subtle gimbal push-in", "shows the protagonist initiating the core workflow"),
        ("Build 2", "Over-the-shoulder (OTS) detail shot", "rack focus from hand to subject", "highlights the tactile turning point of the action"),
        ("Payoff", "Medium close-up (MCU), hero angle", "slow crane up with subtle orbit", "reveals the completed transformation and tangible result"),
        ("CTA", "Clean symmetrical medium-wide frame (MWS)", "locked-off tripod hold", "leaves clean negative space for the final post-production callout"),
    ],
    "problem-solution-proof": [
        ("Problem Hook", "Close-up (CU), tense framing", "slow push-in", "captures the exact friction and bottleneck before the solution"),
        ("Agitation", "Medium wide shot (MWS), overhead angle", "slow pull-back reveal", "shows the clutter and time wasted by the legacy manual process"),
        ("Solution Reveal", "Hero medium shot (MS), eye-level", "smooth dolly in", "introduces the clean modern workflow taking over seamlessly"),
        ("How It Works", "Extreme close-up (ECU) macro detail", "precision lateral slider move", "demonstrates effortless execution in real time"),
        ("Social Proof / Result", "Medium close-up (MCU), confident posture", "subtle orbital pan", "shows calm mastery and verified outcome"),
        ("CTA Lockup", "Wide architectural composition (WS)", "locked-off stillness", "provides a high-contrast settled canvas for the final overlay"),
    ],
    "atmosphere-climax": [
        ("Atmosphere 1", "Wide cinematic establishing shot (WS)", "slow creeping dolly forward", "immerses the viewer in the world and texture"),
        ("Character Intro", "Medium shot (MS), silhouette to key light", "smooth lateral tracking", "introduces the main character anchor in motion"),
        ("Rising Action", "Close-up (CU) on hands and instrument", "rack focus to eyes", "builds anticipation through deliberate physical detail"),
        ("Turning Point", "Low-angle medium shot (MS)", "dynamic push-in", "captures the decisive moment of energy shift"),
        ("Emotional Climax", "Extreme close-up (ECU), rim-lit profile", "slow-motion subtle drift", "delivers maximum visual impact at peak lighting"),
        ("Resolution / Outro", "High-angle wide frame (WS)", "gentle crane up", "resolves the sequence with clean compositional balance"),
    ],
}

PROVIDER_MODELS: Dict[str, Dict[str, str]] = {
    "veo-3.1": {
        "model_id": "veo-3.1-generate-preview",
        "fast_model_id": "veo-3.1-fast-generate-preview",
        "keyframe_model_id": "gemini-3.1-flash-image-preview",
        "keyframing_rule": "Veo interpolates motion between distinct start and end keyframes (use different first/end frames).",
    },
    "seedance-2.5": {
        "model_id": "seedance_2_5 (via runway_client.py)",
        "fast_model_id": "seedance_2_5",
        "keyframe_model_id": "gpt-image-2.5-sunburst",
        "keyframing_rule": "Lock character identity via multi-reference keyframes; keep Cyrillic strictly in post-production overlay.",
    },
}


def ensure_word_budget(prompt: str, min_words: int = 40, max_words: int = 80) -> Tuple[str, int]:
    words = prompt.split()
    if len(words) < min_words:
        filler = (
            "Rendered with natural physical motion, realistic surface micro-textures, "
            "coherent shadow direction, and clean text-free surfaces with zero garbled signage."
        ).split()
        while len(words) < min_words and filler:
            words.append(filler.pop(0))
    if len(words) > max_words:
        # Preserve the technical suffix at the end
        suffix = words[-8:]
        words = words[: max_words - 8] + suffix
    final_prompt = " ".join(words)
    return final_prompt, len(words)


def build_storyboard(
    topic: str,
    platform: str,
    duration_sec: int,
    shot_duration_sec: int,
    pattern_key: str,
    provider_key: str,
    vibe_key: str,
    character_anchor: str,
    cyrillic_overlays: List[str],
) -> Dict[str, Any]:
    aspect, default_dur = PLATFORM_DEFAULTS[platform]
    eff_duration = duration_sec if duration_sec > 0 else default_dur
    num_shots = max(3, min(18, int(round(eff_duration / shot_duration_sec))))
    theme = VIBE_THEMES[vibe_key]
    provider_info = PROVIDER_MODELS[provider_key]
    pattern_steps = PATTERNS[pattern_key]

    visual_theme = {
        "vibe": vibe_key,
        "color_palette": theme["color_palette"],
        "lighting_style": theme["lighting_style"],
        "lens_character": theme["lens_character"],
        "film_stock": theme["film_stock"],
        "motion_language": theme["motion_language"],
        "character_anchors": character_anchor,
        "cyrillic_policy": "STRICT: Zero Cyrillic inside AI video prompts. All Russian text is isolated in post_production_cyrillic_overlay.",
    }

    palette_short = ", ".join(c.split("(")[0].strip() for c in theme["color_palette"][:3])
    shots: List[Dict[str, Any]] = []

    for i in range(num_shots):
        step_role, comp, cam_move, narrative_action = pattern_steps[i % len(pattern_steps)]
        start_s = i * shot_duration_sec
        end_s = (i + 1) * shot_duration_sec
        overlay_text = (
            cyrillic_overlays[i]
            if i < len(cyrillic_overlays)
            else f"Шот {i + 1}: {step_role}"
        )

        raw_prompt = (
            f"{comp}, {cam_move}. {character_anchor} in a scene about {topic}, "
            f"where the subject {narrative_action}. "
            f"Color palette anchored in {palette_short}, illuminated by {theme['lighting_style']}. "
            f"Captured on {theme['lens_character']} with {theme['film_stock']} and {theme['motion_language']}. "
            f"Clean text-free environment with no on-screen typography, {aspect} aspect ratio, "
            f"{shot_duration_sec}s duration, cinematic 1080p, synchronized audio."
        )
        tuned_prompt, word_count = ensure_word_budget(raw_prompt, min_words=40, max_words=80)

        shots.append({
            "shot_number": i + 1,
            "window_sec": f"{start_s:02d}-{end_s:02d}s",
            "start_sec": start_s,
            "end_sec": end_s,
            "duration_sec": shot_duration_sec,
            "purpose": step_role,
            "composition": comp,
            "camera_move": cam_move,
            "lighting": theme["lighting_style"],
            "subject": character_anchor,
            "action": f"{topic} — {narrative_action}",
            "prompt": tuned_prompt,
            "prompt_word_count": word_count,
            "provider_model": provider_info["model_id"],
            "keyframe_model": provider_info["keyframe_model_id"],
            "audio_direction": f"Synchronized ambient foley + beat-locked music transition at {start_s}s",
            "post_production_cyrillic_overlay": {
                "text_ru": overlay_text,
                "render_engine": "Remotion (video-shotcraft) or video-editor/scripts/karaoke_captions.py",
                "safe_zone": "center-top or lower-third band",
            },
        })

    return {
        "schema": "antigravity.multi_shot_storyboard.v1",
        "origin": "aicontentskills/ai-video-storyboard-skill (#433)",
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "topic": topic,
        "platform": platform,
        "aspect_ratio": aspect,
        "duration_sec": num_shots * shot_duration_sec,
        "shot_count": num_shots,
        "shot_duration_sec": shot_duration_sec,
        "narrative_pattern": pattern_key,
        "provider": provider_info,
        "shared_visual_theme": visual_theme,
        "shots": shots,
        "post_production_checklist": [
            f"Generate {num_shots} keyframes using {provider_info['keyframe_model_id']} with locked character_anchors.",
            f"Generate {num_shots} video clips via {provider_info['model_id']}.",
            "Apply Cyrillic text overlays strictly in post-production (never inside Veo/Seedance prompts).",
            "Stitch with 30ms audio fades and run video-editor/scripts/delivery_qa/validate_render.py.",
        ],
    }


def render_storyboard_markdown(sb: Dict[str, Any]) -> str:
    vt = sb["shared_visual_theme"]
    lines = [
        f"# Multi-Shot AI Video Storyboard — {sb['topic']}",
        "",
        f"- **Platform**: `{sb['platform']}` (`{sb['aspect_ratio']}`, `{sb['duration_sec']}s`, `{sb['shot_count']} shots × {sb['shot_duration_sec']}s`)",
        f"- **Narrative Pattern**: `{sb['narrative_pattern']}`",
        f"- **Target Provider**: `{sb['provider']['model_id']}` (Keyframes: `{sb['provider']['keyframe_model_id']}`)",
        "",
        "## 1. Shared Visual Theme (Locked Across All Shots)",
        f"- **Color Palette**: `{', '.join(vt['color_palette'])}`",
        f"- **Lighting Style**: {vt['lighting_style']}",
        f"- **Lens Character**: {vt['lens_character']}",
        f"- **Film Stock**: {vt['film_stock']}",
        f"- **Motion Language**: {vt['motion_language']}",
        f"- **Character Anchor**: {vt['character_anchors']}",
        f"- **Cyrillic Policy**: {vt['cyrillic_policy']}",
        "",
        "## 2. Coordinated Shot List (40–80 Word Prompts)",
        "",
    ]
    for s in sb["shots"]:
        lines.extend([
            f"### Shot {s['shot_number']} ({s['window_sec']}) — {s['purpose']}",
            f"- **Composition**: {s['composition']} | **Camera Move**: {s['camera_move']}",
            f"- **Post-Production Cyrillic Overlay (RU)**: `{s['post_production_cyrillic_overlay']['text_ru']}`",
            f"- **Prompt (`{s['prompt_word_count']} words`)**:",
            f"  > {s['prompt']}",
            f"- **Audio Direction**: {s['audio_direction']}",
            "",
        ])

    lines.append("## 3. Post-Production Checklist")
    for item in sb["post_production_checklist"]:
        lines.append(f"- [ ] {item}")
    lines.append("")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate a visually consistent multi-shot AI video storyboard (6-18 shots) for Veo 3.1 & Runway Seedance 2.5."
    )
    parser.add_argument("--topic", required=True, help="Core subject or story of the video")
    parser.add_argument(
        "--platform",
        choices=sorted(PLATFORM_DEFAULTS.keys()),
        default="reels",
        help="Target platform preset (default: reels)",
    )
    parser.add_argument("--duration", type=int, default=30, help="Target total duration in seconds (15..90, default: 30)")
    parser.add_argument("--shot-duration", type=int, default=5, choices=[4, 5, 6, 8], help="Per-shot duration in seconds (default: 5)")
    parser.add_argument(
        "--pattern",
        choices=sorted(PATTERNS.keys()),
        default="hook-build-payoff",
        help="Narrative arc structure (default: hook-build-payoff)",
    )
    parser.add_argument(
        "--provider",
        choices=sorted(PROVIDER_MODELS.keys()),
        default="veo-3.1",
        help="Canonical AI video provider (veo-3.1 or seedance-2.5)",
    )
    parser.add_argument(
        "--vibe",
        choices=sorted(VIBE_THEMES.keys()),
        default="cinematic",
        help="Shared visual theme preset (default: cinematic)",
    )
    parser.add_argument(
        "--character-anchor",
        type=str,
        default="A charismatic 32-year-old tech founder in a matte black crewneck sweater with subtle rim lighting",
        help="Exact visual description of the recurring protagonist/subject across shots",
    )
    parser.add_argument(
        "--cyrillic-overlays",
        type=str,
        default="",
        help="Semicolon-separated Russian text overlays for post-production (kept out of AI video prompts)",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path("./video-jobs/storyboard-output"),
        help="Output directory for storyboard.json and storyboard.md",
    )
    parser.add_argument("--json", action="store_true", help="Print storyboard JSON to stdout")
    args = parser.parse_args(argv)

    overlays = [x.strip() for x in args.cyrillic_overlays.split(";") if x.strip()] if args.cyrillic_overlays else []

    sb = build_storyboard(
        topic=args.topic,
        platform=args.platform,
        duration_sec=args.duration,
        shot_duration_sec=args.shot_duration,
        pattern_key=args.pattern,
        provider_key=args.provider,
        vibe_key=args.vibe,
        character_anchor=args.character_anchor,
        cyrillic_overlays=overlays,
    )

    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "storyboard.json"
    md_path = out_dir / "storyboard.md"

    json_path.write_text(json.dumps(sb, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    md_path.write_text(render_storyboard_markdown(sb), encoding="utf-8")

    if args.json:
        print(json.dumps(sb, indent=2, ensure_ascii=False))
    else:
        print(
            f"[storyboard_generator] Built {sb['shot_count']}-shot storyboard "
            f"({sb['duration_sec']}s, provider={args.provider}, vibe={args.vibe}) -> {json_path}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
