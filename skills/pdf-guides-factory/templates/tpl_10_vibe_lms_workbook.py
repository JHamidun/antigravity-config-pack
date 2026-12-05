#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Template 10: `vibe-lms-workbook` — ExampleProduct LMS Student Workbook & Practicum.
Palette (exact match to `~/projects/creator-academy/apps/web/app/globals.css`):
- `--color-h-primary`: `#2563EB`
- `--color-h-deep`: `#0F172A`
- `--color-h-accent-light`: `#C7D2E9`
- `--color-terracotta`: `#CC7357`
- `--color-terracotta-deep`: `#A0543E`
- `--color-h-cream`: `#FAF8F5`
Components: Lesson Header Banner, "Разбор эталона" (Worked Example), "Твой ход" (Practice Task), and Self-Check Rubric.
"""

LMS_WORKBOOK_CSS = """
@page { size: A4 portrait; margin: 0; }
* { box-sizing: border-box; margin: 0; padding: 0; -webkit-print-color-adjust: exact !important; print-color-adjust: exact !important; }
body { font-family: 'Inter', system-ui, sans-serif; background: #FAF8F5; color: #0F172A; }
.lms-page { width: 210mm; height: 297mm; padding: 11mm 12mm; background: #FAF8F5; display: flex; flex-direction: column; justify-content: space-between; page-break-after: always; }
.lms-banner { background: #0F172A; color: #FFFFFF; border-bottom: 4px solid #CC7357; border-radius: 6px; padding: 12px 14px; }
.lms-example { background: #FFFFFF; border: 1.5px solid #C7D2E9; border-left: 4.5px solid #2563EB; border-radius: 6px; padding: 9px 11px; }
.lms-practice { background: #FFFFFF; border: 1.5px solid #E5C5B8; border-left: 4.5px solid #CC7357; border-radius: 6px; padding: 9px 11px; }
"""
