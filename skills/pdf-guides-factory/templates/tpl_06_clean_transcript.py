#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Template 06: `clean-transcript` — Two-Pass Navigable Transcript by Chapters.
Palette: Book Cream (#FAF8F5), Charcoal Text (#18181B), LMS Indigo Links (#1F267A), Terracotta Chapter Badges (#B8583C).
Features: Automatic STT terminology cleanup dictionary, 2-pass build via PyMuPDF (`fitz`) to resolve exact
page numbers for the clickable Table of Contents, and `↑ к оглавлению` navigation links in every chapter.
Reference implementation: `./work/2026-11-03-claude-ban-webinar/build_transcript_pdf.py`.
"""
import runpy
from pathlib import Path

REFERENCE_BUILDER = Path(r"./work\2026-11-03-claude-ban-webinar\build_transcript_pdf.py")

if __name__ == "__main__":
    runpy.run_path(str(REFERENCE_BUILDER), run_name="__main__")
