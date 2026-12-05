#!/usr/bin/env python3
"""
ppt_native_shapes.py — Generate native editable PowerPoint (.pptx) smart shapes with working yellow adjustment handles (a:avLst / a:gd), native Office charts, and structured tables.
Provenance: origin: hugohe3/ppt-master (#326, MIT), integrated into Antigravity pptx skill.
"""

from __future__ import annotations
import argparse
import json
from pathlib import Path
from typing import Any, Dict, List

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.oxml import parse_xml
from pptx.oxml.ns import nsdecls
from pptx.util import Inches, Pt


SHAPE_MAP = {
    "rounded_rect": MSO_SHAPE.ROUNDED_RECTANGLE,
    "snip_diag_rect": MSO_SHAPE.SNIP_2_DIAG_RECTANGLE,
    "header_rect": MSO_SHAPE.ROUND_2_SAME_RECTANGLE,
    "pentagon": MSO_SHAPE.PENTAGON,
    "chevron": MSO_SHAPE.CHEVRON,
    "donut": MSO_SHAPE.DONUT,
    "block_arc": MSO_SHAPE.BLOCK_ARC,
    "callout": MSO_SHAPE.ROUNDED_RECTANGULAR_CALLOUT,
    "trapezoid": MSO_SHAPE.TRAPEZOID,
    "left_brace": MSO_SHAPE.LEFT_BRACE,
    "right_brace": MSO_SHAPE.RIGHT_BRACE,
}


def rgb(hex_str: str) -> RGBColor:
    h = hex_str.lstrip("#")
    return RGBColor(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def set_shape_adjustments(shape: Any, adjustments: Dict[str, int]) -> None:
    """Inject OpenXML <a:avLst><a:gd name="..." fmla="val ..."/></a:avLst> for yellow handles."""
    prst_list = shape._element.xpath(".//a:prstGeom")
    if not prst_list:
        return
    prst_geom = prst_list[0]
    av_lst = prst_geom.find("{http://schemas.openxmlformats.org/drawingml/2006/main}avLst")
    if av_lst is not None:
        prst_geom.remove(av_lst)
    gd_nodes = "".join(f'<a:gd name="{k}" fmla="val {int(v)}"/>' for k, v in adjustments.items())
    prst_geom.append(parse_xml(f"<a:avLst {nsdecls('a')}>{gd_nodes}</a:avLst>"))


def style_shape_text(shape: Any, text: str, font_size: int = 13, bold: bool = False, color_hex: str = "#0F172A", align: Any = PP_ALIGN.CENTER) -> None:
    tf = shape.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = text
    p.alignment = align
    p.font.name = "Arial"
    p.font.size = Pt(font_size)
    p.font.bold = bold
    p.font.color.rgb = rgb(color_hex)


def add_smart_shape(
    slide: Any,
    kind: str,
    left_in: float,
    top_in: float,
    width_in: float,
    height_in: float,
    text: str = "",
    fill_hex: str = "#F8FAFC",
    line_hex: str = "#CBD5E1",
    text_hex: str = "#0F172A",
    font_size: int = 13,
    bold: bool = False,
    adjustments: Dict[str, int] | None = None,
) -> Any:
    mso_type = SHAPE_MAP.get(kind, MSO_SHAPE.ROUNDED_RECTANGLE)
    sh = slide.shapes.add_shape(mso_type, Inches(left_in), Inches(top_in), Inches(width_in), Inches(height_in))
    sh.fill.solid()
    sh.fill.fore_color.rgb = rgb(fill_hex)
    sh.line.color.rgb = rgb(line_hex)
    sh.line.width = Pt(1.25)
    if adjustments:
        set_shape_adjustments(sh, adjustments)
    if text:
        style_shape_text(sh, text, font_size=font_size, bold=bold, color_hex=text_hex)
    return sh


def build_demo_presentation(out_path: Path) -> None:
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank_layout = prs.slide_layouts[6]

    # Slide 1: Native Smart Shapes + Process Chevrons + KPI Cards + Callout
    s1 = prs.slides.add_slide(blank_layout)
    add_smart_shape(
        s1, "rounded_rect", 0.5, 0.35, 2.4, 0.38,
        text="PPT-MASTER · NATIVE GEOMETRY", fill_hex="#FEF9C3", line_hex="#EAB308",
        text_hex="#713F12", font_size=10, bold=True, adjustments={"adj": 50000}
    )
    title_box = s1.shapes.add_textbox(Inches(0.5), Inches(0.8), Inches(12.3), Inches(0.7))
    style_shape_text(
        title_box,
        "Нативные смарт-фигуры PowerPoint с рабочими жёлтыми ручками (a:avLst / a:gd)",
        font_size=22, bold=True, color_hex="#0F172A", align=PP_ALIGN.LEFT
    )

    # 4-Step Process Pipeline using Pentagon + Chevrons with custom adj=20000
    steps = [
        ("pentagon", "01 · Сбор данных\npdf_oxide (0.8 мс)", "#0F172A", "#FFFFFF"),
        ("chevron", "02 · Классификация\nSystem One (d1-ultra)", "#1E293B", "#FFFFFF"),
        ("chevron", "03 · Генерация кода\nClaude Opus 5.5 Ultra", "#0284C7", "#FFFFFF"),
        ("chevron", "04 · Нативный PPTX\nЖёлтые ручки a:gd", "#EAB308", "#0F172A"),
    ]
    for idx, (stype, label, f_hex, t_hex) in enumerate(steps):
        add_smart_shape(
            s1, stype, 0.5 + idx * 3.08, 1.75, 2.95, 1.15,
            text=label, fill_hex=f_hex, line_hex=f_hex, text_hex=t_hex,
            font_size=13, bold=True, adjustments={"adj": 20000}
        )

    # 3 KPI Cards with soft corner radius (adj=7500) + Donut Ring + Callout
    kpis = [
        ("Карточка adj=7500\n100% редактируемый контур", "#F8FAFC", "#94A3B8"),
        ("Срезанный угол snip2DiagRect\nadj1=12000, adj2=0", "#F0F9FF", "#0284C7"),
        ("Кольцо Donut adj=20000\nНативная толщина дуги", "#FEFCE8", "#CA8A04"),
    ]
    add_smart_shape(
        s1, "rounded_rect", 0.5, 3.35, 3.8, 1.85,
        text=kpis[0][0], fill_hex=kpis[0][1], line_hex=kpis[0][2],
        font_size=13, bold=True, adjustments={"adj": 7500}
    )
    add_smart_shape(
        s1, "snip_diag_rect", 4.6, 3.35, 3.8, 1.85,
        text=kpis[1][0], fill_hex=kpis[1][1], line_hex=kpis[1][2],
        font_size=13, bold=True, adjustments={"adj1": 12000, "adj2": 0}
    )
    add_smart_shape(
        s1, "donut", 9.0, 3.35, 1.85, 1.85,
        text="78%", fill_hex="#0284C7", line_hex="#0369A1", text_hex="#0F172A",
        font_size=14, bold=True, adjustments={"adj": 20000}
    )
    add_smart_shape(
        s1, "callout", 11.0, 3.45, 1.8, 1.3,
        text="Хвостик выноски\nadj1 / adj2", fill_hex="#FEF08A", line_hex="#CA8A04",
        text_hex="#0F172A", font_size=11, bold=True,
        adjustments={"adj1": -35000, "adj2": 30000, "adj3": 10000}
    )

    # Native Editable Office Chart + Native Table on bottom band
    chart_data = CategoryChartData()
    chart_data.categories = ["Q1", "Q2", "Q3", "Q4"]
    chart_data.add_series("До ИИ (млн ₽)", (120, 118, 115, 112))
    chart_data.add_series("С ИИ (млн ₽)", (98, 84, 79, 72))
    s1.shapes.add_chart(
        XL_CHART_TYPE.COLUMN_CLUSTERED,
        Inches(0.5), Inches(5.35), Inches(6.0), Inches(1.85),
        chart_data,
    )

    table_shape = s1.shapes.add_table(3, 3, Inches(6.8), Inches(5.45), Inches(6.0), Inches(1.65))
    tbl = table_shape.table
    headers = ["Контур", "Тип фигуры", "Параметр ручки"]
    rows = [
        ["Процесс", "MSO_SHAPE.CHEVRON", "adj = 20000"],
        ["Карточка KPI", "MSO_SHAPE.ROUNDED_RECTANGLE", "adj = 7500"],
    ]
    for c, h_text in enumerate(headers):
        cell = tbl.cell(0, c)
        cell.text = h_text
    for r_idx, r_vals in enumerate(rows, 1):
        for c_idx, val in enumerate(r_vals):
            tbl.cell(r_idx, c_idx).text = val

    out_path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out_path))


def build_from_spec(spec: Dict[str, Any], out_path: Path) -> None:
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank_layout = prs.slide_layouts[6]

    for slide_spec in spec.get("slides", [{"title": spec.get("title", "Slide 1"), "shapes": spec.get("shapes", [])}]):
        slide = prs.slides.add_slide(blank_layout)
        if slide_spec.get("title"):
            tb = slide.shapes.add_textbox(Inches(0.5), Inches(0.4), Inches(12.3), Inches(0.65))
            style_shape_text(tb, slide_spec["title"], font_size=22, bold=True, align=PP_ALIGN.LEFT)
        for sh in slide_spec.get("shapes", []):
            add_smart_shape(
                slide,
                kind=sh.get("kind", "rounded_rect"),
                left_in=float(sh.get("left", 1.0)),
                top_in=float(sh.get("top", 1.5)),
                width_in=float(sh.get("width", 3.0)),
                height_in=float(sh.get("height", 1.2)),
                text=sh.get("text", ""),
                fill_hex=sh.get("fill", "#F8FAFC"),
                line_hex=sh.get("line", "#CBD5E1"),
                text_hex=sh.get("text_color", "#0F172A"),
                font_size=int(sh.get("font_size", 13)),
                bold=bool(sh.get("bold", False)),
                adjustments=sh.get("adjustments"),
            )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out_path))


def main() -> int:
    parser = argparse.ArgumentParser(description="Build native editable PowerPoint shapes with yellow adjustment handles.")
    parser.add_argument("--demo", action="store_true", help="Generate demo PPTX with chevrons, smart cards, donut, callout, native chart, and table.")
    parser.add_argument("--spec", help="JSON specification file or inline JSON.")
    parser.add_argument("--out", required=True, help="Output .pptx file path.")
    args = parser.parse_args()

    out_path = Path(args.out)
    if args.spec:
        sp = Path(args.spec)
        spec = json.loads(sp.read_text(encoding="utf-8")) if sp.exists() else json.loads(args.spec)
        build_from_spec(spec, out_path)
    else:
        build_demo_presentation(out_path)

    print(f"OK: wrote native editable PPTX to {out_path} ({out_path.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
