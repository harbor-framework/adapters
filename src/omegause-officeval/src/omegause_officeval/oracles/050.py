#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic solver for OfficeVal Task 050: convert two rasterized PPT slides
in 111.pptx into native, fully editable DrawingML shapes and text boxes.

Template ambiguities documented:
- Source slides in 111.pptx contain centered 4:3 raster images on a 16:9 canvas
  (33.87 cm x 19.05 cm); exact vector sub-shape decompositions for small icons,
  Bezier control points for smooth curves, and RGB values within each semantic
  palette (blue/cyan/orange/green) are reconstructed cleanly as native shapes.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from lxml import etree
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Cm, Emu, Pt

WHT, BLK, TXT = (255, 255, 255), (35, 35, 35), (51, 51, 51)
GRY, MGRY, RED = (210, 214, 220), (145, 152, 162), (192, 50, 50)
DBL, BLU, LBL = (31, 78, 121), (46, 117, 182), (220, 234, 247)
CYN, DCYN = (20, 145, 160), (15, 124, 144)
ORG = (237, 125, 49)
DGR, GRN, LGR = (46, 107, 62), (84, 158, 57), (220, 242, 222)


def set_line(sh, rgb=None, lw=1.25, dash=None, head=False, tail=False):
    spPr = sh._element.spPr
    old = spPr.find(qn("a:ln"))
    if old is not None:
        spPr.remove(old)
    ln = etree.SubElement(spPr, qn("a:ln"), w=str(int(round(lw * 12700))))
    if rgb is None:
        etree.SubElement(ln, qn("a:noFill"))
        return
    sf = etree.SubElement(ln, qn("a:solidFill"))
    etree.SubElement(sf, qn("a:srgbClr"), val="%02X%02X%02X" % rgb)
    if dash and dash != "solid":
        etree.SubElement(ln, qn("a:prstDash"), val=dash)
    if head:
        etree.SubElement(ln, qn("a:headEnd"), type="triangle")
    if tail:
        etree.SubElement(ln, qn("a:tailEnd"), type="triangle")


def put_text(
    tf,
    s,
    sz,
    bold=False,
    italic=False,
    col=BLK,
    align=PP_ALIGN.CENTER,
    anchor=MSO_ANCHOR.MIDDLE,
    tpad=0.04,
):
    tf.clear()
    tf.word_wrap = True
    tf.auto_size = MSO_AUTO_SIZE.NONE
    tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = Cm(0.08)
    tf.margin_top, tf.margin_bottom = Cm(tpad), Cm(0.04)
    p = tf.paragraphs[0]
    p.alignment = align
    r = p.add_run()
    r.text = s
    r.font.name, r.font.size = "Arial", Pt(sz)
    r.font.bold, r.font.italic = bold, italic
    r.font.color.rgb = RGBColor(*col)


def box(sl, geom, l, t, w, h, fill=None, line=None, lw=1.0, dash=None, adj=None):
    sh = sl.shapes.add_shape(geom, Cm(l), Cm(t), Cm(w), Cm(h))
    if adj is not None and len(sh.adjustments) > 0:
        sh.adjustments[0] = adj
    if fill is None:
        sh.fill.background()
    else:
        sh.fill.solid()
        sh.fill.fore_color.rgb = RGBColor(*fill)
    set_line(sh, line, lw, dash)
    return sh


def txt(
    sl,
    s,
    cx,
    cy,
    w,
    h,
    sz,
    bold=False,
    italic=False,
    col=BLK,
    align=PP_ALIGN.CENTER,
    rot=0,
):
    sh = sl.shapes.add_textbox(Cm(cx - w / 2.0), Cm(cy - h / 2.0), Cm(w), Cm(h))
    sh.fill.background()
    set_line(sh, None)
    if rot:
        sh.rotation = rot
    put_text(sh.text_frame, s, sz, bold, italic, col, align)
    return sh


def conn(sl, x1, y1, x2, y2, col, lw=1.5, dash=None, head=False, tail=False):
    sh = sl.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Cm(x1), Cm(y1), Cm(x2), Cm(y2))
    set_line(sh, col, lw, dash, head, tail)
    return sh


def curve(sl, l, t, w, h, bez, col, lw=1.75, dash="solid", tail=False):
    sh = sl.shapes.add_shape(MSO_SHAPE.RECTANGLE, Cm(l), Cm(t), Cm(w), Cm(h))
    sh.fill.background()
    cg = etree.Element(qn("a:custGeom"))
    for tag in ("avLst", "gdLst", "ahLst", "cxnLst"):
        etree.SubElement(cg, qn("a:" + tag))
    etree.SubElement(cg, qn("a:rect"), l="l", t="t", r="r", b="b")
    pa = etree.SubElement(
        etree.SubElement(cg, qn("a:pathLst")), qn("a:path"), w="1000", h="1000"
    )
    etree.SubElement(
        etree.SubElement(pa, qn("a:moveTo")),
        qn("a:pt"),
        x=str(bez[0][0]),
        y=str(bez[0][1]),
    )
    for c1, c2, pt in bez[1:]:
        cb = etree.SubElement(pa, qn("a:cubicBezTo"))
        for px, py in (c1, c2, pt):
            etree.SubElement(cb, qn("a:pt"), x=str(px), y=str(py))
    spPr = sh._element.spPr
    spPr.replace(spPr.find(qn("a:prstGeom")), cg)
    set_line(sh, col, lw, dash, tail=tail)


def clear_slide(sl):
    spTree = sl.shapes._spTree
    for sh in list(sl.shapes):
        el = sh._element
        for rid in el.xpath('.//@*[local-name()="embed" or local-name()="link"]'):
            if rid in sl.part.rels:
                sl.part.drop_rel(rid)
        spTree.remove(el)


def build_slide1(s1):
    conn(s1, 5.08, 17.85, 5.08, 1.05, BLK, 1.75, tail=True)
    txt(s1, "System Conditions", 4.40, 9.14, 6.0, 0.9, 15, bold=True, col=BLK, rot=270)
    conn(s1, 5.08, 17.85, 28.58, 17.85, BLK, 1.75, tail=True)
    txt(s1, "Time (T)", 17.27, 18.44, 4.0, 0.8, 15, bold=True, col=BLK)

    box(
        s1,
        MSO_SHAPE.ROUNDED_RECTANGLE,
        6.64,
        0.45,
        21.60,
        3.90,
        fill=LBL,
        line=(143, 170, 220),
        adj=0.08,
    )
    txt(s1, "Macro Environment", 17.44, 0.90, 7.5, 0.72, 16, bold=True, col=DBL)
    macro_labels = [
        "Technological advances",
        "Policy & reforms",
        "Funding landscape",
        "Demographic shifts",
        "Global health priorities",
        "Socioeconomic trends",
    ]
    for k, lb in enumerate(macro_labels):
        txt(s1, lb, 8.53 + k * 3.556, 1.78, 3.35, 0.85, 9, bold=True, col=DBL)
    waves = (
        (
            "solid",
            [
                (0, 220),
                ((125, 70), (200, 90), (285, 250)),
                ((385, 510), (395, 825), (475, 850)),
                ((585, 865), (660, 435), (735, 270)),
                ((815, 145), (915, 255), (1000, 89)),
            ],
        ),
        (
            "dash",
            [
                (0, 570),
                ((110, 330), (150, 350), (255, 635)),
                ((340, 860), (380, 290), (460, 155)),
                ((555, -10), (625, 230), (720, 485)),
                ((828, 730), (918, 550), (1000, 515)),
            ],
        ),
        (
            "dashDot",
            [
                (0, 825),
                ((130, 800), (196, 720), (268, 650)),
                ((375, 600), (430, 640), (510, 525)),
                ((617, 392), (655, 60), (740, 160)),
                ((820, 239), (895, 877), (1000, 900)),
            ],
        ),
        (
            "sysDot",
            [
                (0, 886),
                ((80, 826), (167, 805), (255, 615)),
                ((335, 426), (426, 833), (521, 772)),
                ((684, 602), (706, 258), (779, 210)),
                ((864, 168), (923, 740), (1000, 637)),
            ],
        ),
    )
    for dash, wave in waves:
        curve(s1, 7.14, 2.43, 20.60, 1.72, wave, DBL, 1.3, dash, tail=True)
    for cx in (12.53, 22.35):
        box(s1, MSO_SHAPE.DOWN_ARROW, cx - 0.40, 4.40, 0.80, 1.05, fill=BLU)

    box(s1, MSO_SHAPE.OVAL, 9.84, 4.65, 15.20, 5.15, fill=LGR, line=(112, 173, 71))
    txt(
        s1,
        "Local Health Innovation Context",
        17.44,
        5.48,
        9.5,
        0.72,
        15,
        bold=True,
        col=DGR,
    )
    for cx, lb in zip(
        (13.38, 17.44, 21.51),
        ("clinical infrastructure", "data resources", "regulatory support"),
    ):
        box(
            s1,
            MSO_SHAPE.OVAL,
            cx - 1.475,
            6.00,
            2.95,
            1.25,
            fill=(242, 251, 243),
            line=(112, 173, 71),
        )
        txt(s1, lb, cx, 6.625, 2.80, 1.10, 9, col=BLK)
    for cx, lb in zip(
        (13.72, 17.44, 21.17), ("talent base", "public trust", "research networks")
    ):
        box(
            s1,
            MSO_SHAPE.OVAL,
            cx - 1.45,
            7.65,
            2.90,
            1.25,
            fill=(242, 251, 243),
            line=(112, 173, 71),
        )
        txt(s1, lb, cx, 8.275, 2.75, 1.10, 9, col=BLK)
    for cx in (12.53, 22.35):
        box(s1, MSO_SHAPE.DOWN_ARROW, cx - 0.40, 9.35, 0.80, 1.05, fill=GRN)

    box(
        s1,
        MSO_SHAPE.ROUNDED_RECTANGLE,
        9.04,
        10.45,
        16.80,
        7.00,
        fill=(248, 250, 252),
        line=DBL,
        adj=0.04,
    )
    hb = box(
        s1, MSO_SHAPE.ROUNDED_RECTANGLE, 9.04, 10.45, 16.80, 0.85, fill=DBL, adj=0.15
    )
    put_text(hb.text_frame, "Innovation Dynamics Arena", 12, bold=True, col=WHT)

    box(
        s1,
        MSO_SHAPE.ROUNDED_RECTANGLE,
        9.72,
        11.65,
        4.00,
        1.65,
        fill=WHT,
        line=BLU,
        lw=1.25,
        dash="dash",
        adj=0.08,
    )
    txt(s1, "Service demand", 12.22, 12.475, 2.75, 1.20, 11, bold=True, col=DBL)
    for bx, bh in ((10.00, 0.32), (10.23, 0.50), (10.46, 0.68)):
        box(s1, MSO_SHAPE.RECTANGLE, bx, 12.80 - bh, 0.16, bh, fill=BLU)
    box(s1, MSO_SHAPE.RECTANGLE, 9.95, 12.80, 0.72, 0.05, fill=DBL)

    box(
        s1,
        MSO_SHAPE.ROUNDED_RECTANGLE,
        9.72,
        14.85,
        4.00,
        1.65,
        fill=WHT,
        line=BLU,
        lw=1.25,
        dash="dash",
        adj=0.08,
    )
    txt(s1, "Equity needs", 12.22, 15.675, 2.75, 1.20, 11, bold=True, col=DBL)
    for px in (10.06, 10.34, 10.62):
        box(s1, MSO_SHAPE.OVAL, px - 0.10, 15.32, 0.20, 0.20, fill=BLU)
        box(
            s1,
            MSO_SHAPE.ROUNDED_RECTANGLE,
            px - 0.12,
            15.55,
            0.24,
            0.35,
            fill=BLU,
            adj=0.3,
        )
    conn(s1, 11.72, 13.35, 11.72, 14.80, BLU, 1.5, head=True, tail=True)
    conn(s1, 14.39, 11.55, 14.39, 17.10, MGRY, 1.25, dash="dash")

    for cx, cy, lb in (
        (16.60, 12.19, "Hospitals"),
        (22.69, 12.19, "Start-ups"),
        (16.60, 15.81, "Government"),
        (22.69, 15.81, "Citizens"),
    ):
        el = box(
            s1,
            MSO_SHAPE.OVAL,
            cx - 1.60,
            cy - 0.825,
            3.20,
            1.65,
            fill=WHT,
            line=BLU,
            lw=1.25,
        )
        put_text(el.text_frame, lb, 11, col=BLK, anchor=MSO_ANCHOR.TOP, tpad=0.18)

    # Four native pictograms retain the visual meaning and the source's blue ink.
    for left, top, wide, tall in (
        (16.33, 12.49, 0.17, 0.30),
        (16.50, 12.29, 0.22, 0.50),
        (16.72, 12.49, 0.17, 0.30),
    ):
        box(s1, MSO_SHAPE.RECTANGLE, left, top, wide, tall, fill=WHT, line=DBL, lw=0.85)
    box(s1, MSO_SHAPE.RECTANGLE, 16.575, 12.34, 0.07, 0.15, fill=DBL)
    box(s1, MSO_SHAPE.RECTANGLE, 16.535, 12.38, 0.15, 0.07, fill=DBL)
    for left in (16.38, 16.57, 16.77):
        for top in (12.56, 12.66):
            box(s1, MSO_SHAPE.RECTANGLE, left, top, 0.055, 0.055, fill=DBL)

    nose = box(
        s1,
        MSO_SHAPE.ISOSCELES_TRIANGLE,
        22.66,
        12.29,
        0.24,
        0.20,
        fill=WHT,
        line=DBL,
        lw=0.9,
    )
    nose.rotation = 43
    body = box(
        s1,
        MSO_SHAPE.ROUNDED_RECTANGLE,
        22.54,
        12.42,
        0.23,
        0.32,
        fill=WHT,
        line=DBL,
        lw=0.9,
        adj=0.2,
    )
    body.rotation = 43
    box(s1, MSO_SHAPE.OVAL, 22.66, 12.48, 0.09, 0.09, fill=DBL)
    for left, top in ((22.40, 12.57), (22.58, 12.75)):
        fin = box(s1, MSO_SHAPE.ISOSCELES_TRIANGLE, left, top, 0.12, 0.15, fill=DBL)
        fin.rotation = 43

    box(
        s1,
        MSO_SHAPE.ISOSCELES_TRIANGLE,
        16.32,
        15.90,
        0.56,
        0.18,
        fill=WHT,
        line=DBL,
        lw=0.8,
    )
    for bx in (16.38, 16.56, 16.74):
        box(s1, MSO_SHAPE.RECTANGLE, bx, 16.08, 0.08, 0.24, fill=DBL)
    box(s1, MSO_SHAPE.RECTANGLE, 16.31, 16.32, 0.58, 0.08, fill=DBL)

    for px, cy, size in (
        (22.47, 16.04, 0.135),
        (22.68, 15.92, 0.18),
        (22.89, 16.04, 0.135),
    ):
        box(s1, MSO_SHAPE.OVAL, px - size / 2, cy, size, size, fill=DBL)
        box(
            s1,
            MSO_SHAPE.ROUNDED_RECTANGLE,
            px - size * 0.66,
            cy + size + 0.01,
            size * 1.32,
            size * 1.28,
            fill=DBL,
            adj=0.3,
        )

    conn(s1, 18.30, 12.19, 20.99, 12.19, DBL, 1.5, head=True, tail=True)
    conn(s1, 18.30, 15.81, 20.99, 15.81, DBL, 1.5, head=True, tail=True)
    conn(s1, 16.60, 13.10, 16.60, 14.90, DBL, 1.5, head=True, tail=True)
    conn(s1, 22.69, 13.10, 22.69, 14.90, DBL, 1.5, head=True, tail=True)

    txt(
        s1,
        "alignment, negotiation, and shared experimentation",
        19.645,
        14.00,
        3.80,
        1.15,
        10.5,
        italic=True,
        col=TXT,
    )
    for x1, y1, x2, y2 in (
        (18.55, 13.45, 17.75, 12.85),
        (20.74, 13.45, 21.54, 12.85),
        (18.55, 14.55, 17.75, 15.15),
        (20.74, 14.55, 21.54, 15.15),
    ):
        arrow = conn(s1, x1, y1, x2, y2, BLU, 1.25, dash="sysDot", tail=True)
        arrow._element.spPr.find(qn("a:prstGeom")).set("prst", "straightConnector1")

    txt(
        s1,
        "Digital health initiatives (T1)",
        6.55,
        14.00,
        2.60,
        1.50,
        11,
        bold=True,
        col=DCYN,
    )
    box(s1, MSO_SHAPE.RIGHT_ARROW, 7.90, 13.775, 1.05, 0.45, fill=DCYN)
    box(s1, MSO_SHAPE.RIGHT_ARROW, 25.95, 13.775, 1.05, 0.45, fill=DCYN)
    txt(
        s1,
        "Digital health outcomes (T2)",
        28.50,
        14.00,
        2.80,
        1.50,
        11,
        bold=True,
        col=DCYN,
    )


def build_slide2(s2):
    conn(s2, 5.42, 17.60, 5.42, 2.20, BLK, 1.75, tail=True)
    txt(s2, "Industry Maturity", 5.42, 1.35, 4.2, 0.8, 13, bold=True, col=BLK)
    txt(s2, "High", 4.40, 2.85, 1.6, 0.7, 13, col=BLU)
    txt(s2, "Low", 4.40, 16.95, 1.6, 0.7, 13, col=BLU)
    conn(s2, 5.42, 17.60, 29.62, 17.60, BLK, 1.75, tail=True)
    txt(s2, "Time", 17.44, 18.30, 3.0, 0.8, 15, bold=True, col=BLK)

    rise = [(0, 1000), ((350, 680), (650, 320), (1000, 0))]
    curve(s2, 6.20, 3.15, 7.50, 1.05, rise, BLU, 2.25)
    curve(s2, 13.70, 2.10, 7.50, 1.05, rise, CYN, 2.25)
    curve(s2, 21.20, 1.05, 7.50, 1.05, rise, ORG, 2.25, tail=True)
    for rx, ry, rc in ((9.95, 3.675, BLU), (17.45, 2.625, CYN), (24.95, 1.575, ORG)):
        box(
            s2,
            MSO_SHAPE.OVAL,
            rx - 0.29,
            ry - 0.29,
            0.58,
            0.58,
            fill=WHT,
            line=rc,
            lw=2.5,
        )

    for vx, bc in ((13.55, BLU), (21.15, CYN)):
        conn(s2, vx, 4.55, vx, 16.95, MGRY, 1.25, dash="dash")
        box(s2, MSO_SHAPE.OVAL, vx - 0.45, 10.20, 0.90, 0.90, fill=bc)
        box(s2, MSO_SHAPE.CHEVRON, vx - 0.22, 10.48, 0.20, 0.34, fill=WHT)
        box(s2, MSO_SHAPE.CHEVRON, vx + 0.02, 10.48, 0.20, 0.34, fill=WHT)

    cols = [
        (
            "Pilot Exploration Stage",
            "(1998–2008)",
            BLU,
            DBL,
            (240, 245, 250),
            (220, 234, 247),
            [
                ("1999", "Municipal clean transit study launched"),
                ("2002", "First battery-bus field trials"),
                ("2005", "Depot charging demonstration corridor"),
                ("2007", "Local procurement guideline for low-emission fleets"),
            ],
            "technology testing, limited routes, institutional learning",
        ),
        (
            "Expansion & Standardization Stage",
            "(2009–2018)",
            CYN,
            CYN,
            (237, 248, 249),
            (216, 241, 244),
            [
                ("2009", "Fleet subsidy mechanism introduced"),
                ("2011", "Standard charging interface adopted"),
                ("2013", "Public-private depot investment model"),
                ("2016", "Route electrification targets released"),
                ("2018", "Operations monitoring platform connected citywide"),
            ],
            "policy support, scale-up, infrastructure coordination",
        ),
        (
            "Integrated Optimization Stage",
            "(2019–Present)",
            ORG,
            ORG,
            (253, 243, 236),
            (251, 229, 214),
            [
                ("2019", "Battery lifecycle management rules"),
                ("2021", "Renewable-powered charging pilots"),
                ("2023", "Data-driven dispatch optimization"),
                ("2024", "Resilience plan for winter operations"),
                ("2025", "Smart maintenance and second-life storage programs"),
            ],
            "market maturity, efficiency optimization, system integration",
        ),
    ]
    for k, (st, yr_rng, bar_c, hd_c, pnl_c, plt_c, rows, desc) in enumerate(cols):
        cl, bl = 6.25 + k * 7.70, 6.80 + k * 7.70
        cx = cl + 3.40
        box(s2, MSO_SHAPE.ROUNDED_RECTANGLE, bl, 4.35, 6.10, 1.55, fill=bar_c, adj=0.5)
        rg = box(
            s2,
            MSO_SHAPE.OVAL,
            bl - 0.35,
            4.35,
            1.55,
            1.55,
            fill=WHT,
            line=bar_c,
            lw=2.25,
        )
        put_text(rg.text_frame, f"0{k + 1}", 19, bold=True, col=hd_c)
        txt(
            s2,
            st,
            bl + 3.65,
            4.78,
            4.80,
            0.72,
            9.5,
            bold=True,
            col=WHT,
            align=PP_ALIGN.LEFT,
        )
        txt(
            s2,
            yr_rng,
            bl + 3.65,
            5.47,
            4.80,
            0.70,
            11,
            bold=True,
            col=WHT,
            align=PP_ALIGN.LEFT,
        )

        box(
            s2,
            MSO_SHAPE.ROUNDED_RECTANGLE,
            cl,
            6.10,
            6.80,
            10.90,
            fill=WHT,
            line=GRY,
            lw=1.0,
            adj=0.04,
        )
        txt(
            s2,
            "Representative milestones",
            cx,
            6.625,
            5.80,
            0.65,
            11,
            bold=True,
            col=hd_c,
        )
        conn(s2, cx - 2.90, 7.05, cx + 2.90, 7.05, bar_c, 1.25)

        for idx, (yr, it) in enumerate(rows):
            ry = (7.90 + idx * 1.30) if len(rows) == 4 else (7.75 + idx * 1.13)
            box(s2, MSO_SHAPE.OVAL, cl + 0.35, ry - 0.15, 0.30, 0.30, fill=bar_c)
            txt(
                s2,
                yr,
                cl + 1.295,
                ry,
                1.15,
                0.65,
                11,
                bold=True,
                col=hd_c,
                align=PP_ALIGN.LEFT,
            )
            txt(s2, it, cl + 4.225, ry, 4.65, 0.95, 9.5, col=TXT, align=PP_ALIGN.LEFT)

        pl = cl + 0.25
        box(
            s2,
            MSO_SHAPE.ROUNDED_RECTANGLE,
            pl,
            13.45,
            6.30,
            3.20,
            fill=pnl_c,
            line=plt_c,
            lw=0.75,
            adj=0.08,
        )
        pcx = pl + 1.30
        box(
            s2,
            MSO_SHAPE.OVAL,
            pcx - 1.05,
            14.00,
            2.10,
            2.10,
            fill=plt_c,
            line=bar_c,
            lw=1.0,
        )
        if k == 0:
            box(
                s2,
                MSO_SHAPE.ROUNDED_RECTANGLE,
                pcx - 0.50,
                14.55,
                0.85,
                1.05,
                fill=WHT,
                line=BLU,
                lw=1.0,
                adj=0.1,
            )
            box(
                s2,
                MSO_SHAPE.ROUNDED_RECTANGLE,
                pcx - 0.28,
                14.46,
                0.42,
                0.18,
                fill=BLU,
                adj=0.2,
            )
            box(s2, MSO_SHAPE.DONUT, pcx + 0.08, 15.12, 0.48, 0.48, fill=DBL)
        elif k == 1:
            box(
                s2,
                MSO_SHAPE.ROUNDED_RECTANGLE,
                pcx - 0.44,
                14.52,
                0.72,
                1.05,
                fill=WHT,
                line=CYN,
                lw=1.0,
                adj=0.1,
            )
            box(s2, MSO_SHAPE.RECTANGLE, pcx - 0.31, 14.65, 0.46, 0.34, fill=plt_c)
            box(s2, MSO_SHAPE.RECTANGLE, pcx - 0.54, 15.55, 0.92, 0.14, fill=CYN)
            box(
                s2,
                MSO_SHAPE.ROUNDED_RECTANGLE,
                pcx + 0.32,
                14.83,
                0.20,
                0.38,
                fill=DCYN,
                adj=0.2,
            )
        else:
            box(
                s2,
                MSO_SHAPE.ROUNDED_RECTANGLE,
                pcx - 0.55,
                14.52,
                1.10,
                0.80,
                fill=WHT,
                line=ORG,
                lw=1.0,
                adj=0.08,
            )
            box(s2, MSO_SHAPE.RECTANGLE, pcx - 0.11, 15.32, 0.22, 0.20, fill=ORG)
            box(s2, MSO_SHAPE.RECTANGLE, pcx - 0.31, 15.51, 0.62, 0.10, fill=ORG)
            for bi, bh in enumerate((0.22, 0.36, 0.50)):
                box(
                    s2,
                    MSO_SHAPE.RECTANGLE,
                    pcx - 0.31 + bi * 0.24,
                    15.20 - bh,
                    0.14,
                    bh,
                    fill=ORG,
                )

        txt(
            s2,
            "Stage profile",
            pl + 4.325,
            13.975,
            3.75,
            0.65,
            11.5,
            bold=True,
            col=hd_c,
            align=PP_ALIGN.LEFT,
        )
        txt(s2, desc, pl + 4.325, 15.37, 3.75, 2.10, 9.5, col=TXT, align=PP_ALIGN.LEFT)


def refresh_thumbnail(pptx_path):
    if not (shutil.which("soffice") and shutil.which("pdftoppm")):
        return
    try:
        with zipfile.ZipFile(pptx_path, "r") as zf:
            if "docProps/thumbnail.jpeg" not in zf.namelist():
                return
        with tempfile.TemporaryDirectory() as td:
            subprocess.run(
                [
                    "soffice",
                    "--headless",
                    "--convert-to",
                    "pdf",
                    "--outdir",
                    td,
                    pptx_path,
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=45,
            )
            pdfs = [f for f in os.listdir(td) if f.endswith(".pdf")]
            if not pdfs:
                return
            out_prefix = os.path.join(td, "thumb")
            subprocess.run(
                [
                    "pdftoppm",
                    "-jpeg",
                    "-r",
                    "72",
                    "-f",
                    "1",
                    "-l",
                    "1",
                    "-singlefile",
                    os.path.join(td, pdfs[0]),
                    out_prefix,
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=30,
            )
            jpg_path = out_prefix + ".jpg"
            if not os.path.isfile(jpg_path):
                return
            with open(jpg_path, "rb") as jf:
                thumb_bytes = jf.read()
            tmp_zip = os.path.join(td, "rebuilt.pptx")
            with (
                zipfile.ZipFile(pptx_path, "r") as zin,
                zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED) as zout,
            ):
                for item in zin.infolist():
                    data = (
                        thumb_bytes
                        if item.filename == "docProps/thumbnail.jpeg"
                        else zin.read(item.filename)
                    )
                    zout.writestr(item.filename, data)
            shutil.move(tmp_zip, pptx_path)
    except Exception:
        pass


def main():
    in_arg = sys.argv[1] if len(sys.argv) > 1 else "/workspace/input"
    out_arg = sys.argv[2] if len(sys.argv) > 2 else "/workspace/output"
    if os.path.isdir(in_arg):
        cand = os.path.join(in_arg, "111.pptx")
        if not os.path.isfile(cand):
            files = sorted(
                f
                for f in os.listdir(in_arg)
                if f.lower().endswith(".pptx") and not f.startswith("~$")
            )
            cand = os.path.join(in_arg, files[0])
        in_file = cand
    else:
        in_file = in_arg

    if out_arg.lower().endswith(".pptx"):
        out_file = out_arg
        os.makedirs(os.path.dirname(os.path.abspath(out_file)), exist_ok=True)
    else:
        os.makedirs(out_arg, exist_ok=True)
        out_file = os.path.join(out_arg, os.path.basename(in_file))

    prs = Presentation(in_file)
    prs.slide_width, prs.slide_height = Emu(12192000), Emu(6858000)
    nsz = prs._element.find(qn("p:notesSz"))
    if nsz is not None:
        nsz.set("cx", "6858000")
        nsz.set("cy", "9144000")

    while len(prs.slides) < 2:
        prs.slides.add_slide(prs.slide_layouts[min(6, len(prs.slide_layouts) - 1)])

    clear_slide(prs.slides[0])
    clear_slide(prs.slides[1])
    build_slide1(prs.slides[0])
    build_slide2(prs.slides[1])
    prs.save(out_file)
    refresh_thumbnail(out_file)


if __name__ == "__main__":
    main()
