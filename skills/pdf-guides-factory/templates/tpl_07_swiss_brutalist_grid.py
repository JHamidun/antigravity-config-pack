#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Template 07: `swiss-brutalist-grid` — Swiss International Typographic Grid (Josef Müller-Brockmann).
Palette: Pure White (#FFFFFF), Heavy Black Rules (#000000, 3pt & 1.5pt), Swiss Red (#FF2A00), Neutral Module (#F4F4F5).
Ideal for high-density engineering cheat-sheets, CLI/Git/Docker tables, and normative matrices.
"""

SWISS_CSS = """
@page { size: A4 portrait; margin: 0; }
* { box-sizing: border-box; margin: 0; padding: 0; -webkit-print-color-adjust: exact !important; print-color-adjust: exact !important; }
body { font-family: 'Inter', 'Helvetica Neue', Arial, sans-serif; background: #FFFFFF; color: #000000; }
.swiss-page { width: 210mm; height: 297mm; padding: 12mm; border-top: 6px solid #000000; display: flex; flex-direction: column; justify-content: space-between; page-break-after: always; }
.swiss-header { display: grid; grid-template-columns: 95px 1fr 160px; border-bottom: 3px solid #000000; padding-bottom: 8px; margin-bottom: 10px; align-items: end; }
.swiss-index { font-size: 40pt; font-weight: 900; line-height: 0.82; letter-spacing: -0.05em; color: #FF2A00; }
.swiss-grid { display: grid; grid-template-columns: repeat(3, 1fr); border: 2px solid #000000; }
.swiss-cell { padding: 8px 10px; border-right: 1.5px solid #000000; border-bottom: 1.5px solid #000000; }
.swiss-cell:nth-child(3n) { border-right: none; }
"""
