#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Template 01: `exec-sketch-hatched` — Black-and-Yellow Hatched Sketch by Code.
Uses `scripts/sketch_hatch_kit.py` for procedural SVG hatching (`<pattern>`),
double-pass rapidograph borders (`rough_rect`), yellow marker sweeps (`#FFD447`),
sketched arrows (`rough_arrow`), and stamps (`sketch_stamp`).
Reference implementation: `./work/2026-11-03-claude-ban-webinar/build_doc07_sketch_v3.py`.
"""
import runpy
from pathlib import Path

REFERENCE_BUILDER = Path(r"./work\2026-11-03-claude-ban-webinar\build_doc07_sketch_v3.py")

if __name__ == "__main__":
    runpy.run_path(str(REFERENCE_BUILDER), run_name="__main__")
