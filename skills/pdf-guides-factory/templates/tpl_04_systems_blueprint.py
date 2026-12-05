#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Template 04: `systems-blueprint` — Precision Engineering Blueprint on Millimeter Grid (GOST / ISO).
Palette: Millimeter Paper (#F2F6FC), Grid Lines (#CFE0F5), Blueprint Cobalt (#1D4F91), Signal Orange (#E4570F).
Features: Exact TTF glyph width measurement via `fontTools` (`doc05_v3_kit.py`), orthogonal routing arrows,
dimension callouts, 5-layer memory architecture diagrams, and GOST title stamps.
Reference implementation: `./work/2026-11-03-claude-ban-webinar/build_doc05_v3.py` & `doc05_v3_kit.py`.
"""
import runpy
from pathlib import Path

REFERENCE_BUILDER = Path(r"./work\2026-11-03-claude-ban-webinar\build_doc05_v3.py")

if __name__ == "__main__":
    runpy.run_path(str(REFERENCE_BUILDER), run_name="__main__")
