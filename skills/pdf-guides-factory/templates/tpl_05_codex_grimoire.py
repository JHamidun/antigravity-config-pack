#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Template 05: `codex-grimoire` — Illuminated Collector's Grimoire / Prompt Book.
Palette: Aged Parchment (#F4EAD5), Iron-Gall Sepia (#2B1D12), Rubric Carmine (#8B1E1E), Antique Gold (#B8860B).
Components: Double ornamental frames, illuminated drop-caps, copyable prompt scrolls,
hand-sketched cartography diagrams (`grimoire_rough_canvas.py`), and engraved vector astrolabe colophon seal.
Reference implementation: `./work/2026-11-03-claude-ban-webinar/build_grimoire_masterpiece.py`.
"""
import runpy
from pathlib import Path

REFERENCE_BUILDER = Path(r"./work\2026-11-03-claude-ban-webinar\build_grimoire_masterpiece.py")

if __name__ == "__main__":
    runpy.run_path(str(REFERENCE_BUILDER), run_name="__main__")
