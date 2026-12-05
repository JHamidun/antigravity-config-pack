#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Template 08: `dark-cyber-ops` — Dark Terminal Runbook / DevOps & Security Playbook.
Palette: Obsidian (#0B0F17), Slate Panel (#111827), Phosphor Emerald (#059669), Signal Cyan (#0EA5E9), Amber (#F59E0B).
Ideal for SSH runbooks, incident response playbooks, deployment pipelines, and DAG failover diagrams.
"""

DARK_OPS_CSS = """
@page { size: A4 portrait; margin: 0; }
* { box-sizing: border-box; margin: 0; padding: 0; -webkit-print-color-adjust: exact !important; print-color-adjust: exact !important; }
body { font-family: 'Inter', system-ui, sans-serif; background: #0B0F17; color: #E2E8F0; }
.ops-page { width: 210mm; height: 297mm; padding: 11mm 12mm; background: #0B0F17; display: flex; flex-direction: column; justify-content: space-between; page-break-after: always; }
.ops-terminal { background: #06090F; border: 1.5px solid #1E293B; border-radius: 6px; padding: 10px 12px; font-family: 'JetBrains Mono', Consolas, monospace; font-size: 8.4pt; color: #059669; }
.ops-card { background: #111827; border: 1.5px solid #1E293B; border-left: 3.5px solid #0EA5E9; border-radius: 5px; padding: 9px 11px; }
"""
