#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Template 09: `tufte-research-paper` — Edward Tufte / Distill.pub Academic Research Report.
Palette: Warm Ivory (#FFFFF8), Serif Ink (#111111), Rubric Carmine (#991B1B), Margin Note Stone (#57534E).
Layout: Asymmetric 2-column grid (64% main serif prose + 36% wide right margin column for numbered sidenotes,
mini-charts, and inline word-sized sparklines).
"""

TUFTE_CSS = """
@page { size: A4 portrait; margin: 0; }
* { box-sizing: border-box; margin: 0; padding: 0; -webkit-print-color-adjust: exact !important; print-color-adjust: exact !important; }
body { font-family: 'Georgia', 'Source Serif 4', serif; background: #FFFFF8; color: #111111; }
.tufte-page { width: 210mm; height: 297mm; padding: 14mm 14mm 12mm 14mm; background: #FFFFF8; display: flex; flex-direction: column; justify-content: space-between; page-break-after: always; }
.tufte-row { display: grid; grid-template-columns: 1.78fr 1fr; gap: 16px; align-items: start; margin-bottom: 10px; }
.tufte-main { font-size: 9.5pt; line-height: 1.48; border-right: 1px solid #E5E2D9; padding-right: 14px; }
.tufte-sidenote { font-family: 'Inter', sans-serif; font-size: 7.8pt; line-height: 1.35; color: #57534E; }
"""
