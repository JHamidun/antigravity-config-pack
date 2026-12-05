#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Template 02: `executive-briefing` — Editorial Magazine Atlas (HBR / Stripe Press + ExampleProduct LMS).
Palette: Warm Cream (#FAF7F2), Graphite (#171A21), LMS Terracotta (#B8583C), LMS Deep Indigo (#1F267A), Slate (#5860AB).
Typography: Source Serif 4 + Inter + JetBrains Mono.
Components: 2-column paradigm comparison, A-D Scenario Decision Router, 5-act visual timeline, chapter cards with pull-quotes.
Reference implementation: `./work/2026-11-03-claude-ban-webinar/build_doc02_v3.py`.
"""
import runpy
from pathlib import Path

REFERENCE_BUILDER = Path(r"./work\2026-11-03-claude-ban-webinar\build_doc02_v3.py")

if __name__ == "__main__":
    runpy.run_path(str(REFERENCE_BUILDER), run_name="__main__")
