#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Template 03: `telemetry-dossier` — Cyber-Telemetry, Security & Models Dossier.
Palette: Instrument Grid (#ECEFF5), LMS Indigo (#1F267A), LMS Terracotta (#B3563D),
Traffic-Light Semantic Lamps (Emerald #15803D, Amber #D97706, Crimson #DC2626).
Components: Trust Score radial gauge, diverging penalty/bonus bars, packet route X-ray (Browser VPN vs TUN),
4-instrument check cards, multi-platform pricing & limit staircases.
Reference implementation: `./work/2026-11-03-claude-ban-webinar/build_doc04_v3.py` & `doc04_v3_theme.py`.
"""
import runpy
from pathlib import Path

REFERENCE_BUILDER = Path(r"./work\2026-11-03-claude-ban-webinar\build_doc04_v3.py")

if __name__ == "__main__":
    runpy.run_path(str(REFERENCE_BUILDER), run_name="__main__")
