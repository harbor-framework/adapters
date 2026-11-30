#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Template/diagram ambiguities:
# - Exact hex shades, corner rounding, and sub-millimeter icon proportions in Image 2.png admit minor visual
#   latitude; standard 16:9 widescreen (33.867 x 19.05 cm) with native DrawingML shapes, dashed borders,
#   freeform curves, baseline subscripts, straight connectors, and grouped vector icons is used throughout.

import math
import os
import sys
from lxml import etree
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Pt

A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"


def emu(cm):
    return int(round(cm * 360000.0))


def generate_flowchart(in_dir="/workspace/input", out_arg="/workspace/output"):
    _ = os.path.isfile(os.path.join(in_dir, "Image 2.png"))
    out_path = (
        out_arg
        if out_arg.lower().endswith(".pptx")
        else os.path.join(out_arg, "flowchart.pptx")
    )
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)

    prs = Presentation()
    prs.slide_width, prs.slide_height = 12192000, 6858000
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    for sp in list(slide.shapes):
        sp._element.getparent().remove(sp._element)

    def set_ln(s, col, lw=1.25, dash=None, arrow=False):
        if not col:
            s.line.fill.background()
            return s
        s.line.color.rgb = RGBColor.from_string(col.lstrip("#"))
        s.line.width = Pt(lw)
        ln = s._element.find(f"{{{P_NS}}}spPr").find(f"{{{A_NS}}}ln")
        if dash:
            etree.SubElement(ln, f"{{{A_NS}}}prstDash", val=dash)
        if arrow:
            etree.SubElement(
                ln, f"{{{A_NS}}}tailEnd", type="triangle", w="med", len="med"
            )
        return s

    def box(x, y, w, h, fill=None, ln=None, lw=1.25, dash=None, rr=True):
        s = slide.shapes.add_shape(
            MSO_SHAPE.ROUNDED_RECTANGLE if rr else MSO_SHAPE.RECTANGLE,
            emu(x),
            emu(y),
            emu(w),
            emu(h),
        )
        if rr and s.adjustments:
            s.adjustments[0] = 0.08
        if fill:
            s.fill.solid()
            s.fill.fore_color.rgb = RGBColor.from_string(fill.lstrip("#"))
        else:
            s.fill.background()
        return set_ln(s, ln, lw, dash)

    def oval(x, y, d, fill="#FDE6CF", ln="#C8641E", lw=1.0):
        s = slide.shapes.add_shape(MSO_SHAPE.OVAL, emu(x), emu(y), emu(d), emu(d))
        s.fill.solid()
        s.fill.fore_color.rgb = RGBColor.from_string(fill.lstrip("#"))
        return set_ln(s, ln, lw)

    def line(x1, y1, x2, y2, col="#1A1A1A", lw=1.5, dash=None, arrow=False):
        s = slide.shapes.add_connector(
            MSO_CONNECTOR.STRAIGHT, emu(x1), emu(y1), emu(x2), emu(y2)
        )
        return set_ln(s, col, lw, dash, arrow)

    def elbow(pts, col="#1A1A1A", lw=1.5, dash=None):
        for k in range(len(pts) - 1):
            line(
                *pts[k],
                *pts[k + 1],
                col=col,
                lw=lw,
                dash=dash,
                arrow=(k == len(pts) - 2),
            )

    def poly(pts, col=None, fill=None, lw=1.5, close=False):
        fb = slide.shapes.build_freeform(emu(pts[0][0]), emu(pts[0][1]))
        fb.add_line_segments([(emu(x), emu(y)) for x, y in pts[1:]], close=close)
        s = fb.convert_to_shape()
        if fill:
            s.fill.solid()
            s.fill.fore_color.rgb = RGBColor.from_string(fill.lstrip("#"))
        else:
            s.fill.background()
        return set_ln(s, col, lw)

    def txt(x, y, w, h, spec, sz=12, col="#222222", bold=False, align=PP_ALIGN.CENTER):
        tb = slide.shapes.add_textbox(emu(x), emu(y), emu(w), emu(h))
        tf = tb.text_frame
        tf.word_wrap, tf.vertical_anchor = False, MSO_ANCHOR.MIDDLE
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
        if isinstance(spec, str):
            for idx, ln_s in enumerate(spec.split("\n")):
                p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
                p.alignment = align
                r = p.add_run()
                r.text, r.font.size, r.font.bold, r.font.name = (
                    ln_s,
                    Pt(sz),
                    bold,
                    "Calibri",
                )
                r.font.color.rgb = RGBColor.from_string(col.lstrip("#"))
        else:
            p = tf.paragraphs[0]
            p.alignment = align
            for t_s, b_v, i_v, sub_v, c_v in spec:
                r = p.add_run()
                r.text, r.font.size, r.font.bold, r.font.italic, r.font.name = (
                    t_s,
                    Pt(sz),
                    b_v,
                    i_v,
                    "Calibri",
                )
                r.font.color.rgb = RGBColor.from_string((c_v or col).lstrip("#"))
                if sub_v:
                    r._r.get_or_add_rPr().set("baseline", "-25000")
        return tb

    def grp(items):
        g = slide.shapes.add_group_shape()
        x1, y1 = min(s.left for s in items), min(s.top for s in items)
        w, h = (
            max(max(s.left + s.width for s in items) - x1, 1),
            max(max(s.top + s.height for s in items) - y1, 1),
        )
        gsp = g._element.find(f"{{{P_NS}}}grpSpPr")
        xf = gsp.find(f"{{{A_NS}}}xfrm")
        if xf is None:
            xf = etree.SubElement(gsp, f"{{{A_NS}}}xfrm")
        xf.clear()
        for tag, a, b, vx, vy in (
            ("off", "x", "y", x1, y1),
            ("ext", "cx", "cy", w, h),
            ("chOff", "x", "y", x1, y1),
            ("chExt", "cx", "cy", w, h),
        ):
            etree.SubElement(xf, f"{{{A_NS}}}{tag}", **{a: str(vx), b: str(vy)})
        for s in items:
            g._element.append(s._element)

    # Input: Multivariate Time Series
    box(1.4, 4.5, 5.0, 6.0, fill="#EAF8F7", ln="#1FA69D", lw=1.5)
    txt(
        1.6, 4.7, 4.6, 1.4, "Multivariate\nTime Series", sz=14, col="#127378", bold=True
    )
    chart = [
        line(
            1.85 + k * 0.62,
            6.7,
            1.85 + k * 0.62,
            10.0,
            col="#BFBFBF",
            lw=0.75,
            dash="dot",
        )
        for k in range(7)
    ]
    source_curves = (
        (
            "#2575D0",
            (
                211,
                207,
                198,
                197,
                196,
                201,
                200,
                207,
                209,
                208,
                207,
                203,
                205,
                204,
                199,
                198,
                198,
                201,
                197,
                198,
                204,
                202,
                200,
                194,
                190,
            ),
        ),
        (
            "#F07C24",
            (
                216,
                210,
                213,
                221,
                224,
                225,
                229,
                226,
                223,
                218,
                216,
                219,
                218,
                222,
                218,
                220,
                218,
                214,
                215,
                212,
                214,
                210,
                214,
                218,
                221,
            ),
        ),
        (
            "#8E63C7",
            (
                238,
                230,
                227,
                230,
                235,
                241,
                244,
                246,
                244,
                241,
                242,
                237,
                234,
                235,
                234,
                231,
                236,
                236,
                243,
                239,
                235,
                233,
                238,
                237,
                237,
            ),
        ),
        (
            "#5BB347",
            (
                261,
                258,
                253,
                258,
                261,
                258,
                261,
                265,
                266,
                262,
                260,
                263,
                266,
                267,
                263,
                266,
                264,
                259,
                254,
                258,
                263,
                265,
                263,
                264,
                265,
            ),
        ),
    )
    for color, samples in source_curves:
        path = [
            (2.0 + 3.40 * index / (len(samples) - 1), 6.66 + (y - 185) * 3.34 / 90)
            for index, y in enumerate(samples)
        ]
        chart.append(poly(path, col=color, lw=1.25))
    grp(chart)

    # 1. Sequence Encoder & 2. Pattern Encoder
    box(7.2, 1.4, 5.8, 4.6, fill="#F2FBF9", ln="#1FA69D", lw=1.5, dash="dash")
    txt(7.3, 0.55, 5.6, 0.75, "1. Sequence Encoder", sz=14, col="#14857E", bold=True)
    for y_gru in (1.9, 4.05):
        box(7.7, y_gru, 4.8, 1.7, fill="#D2F0EC", ln="#1FA69D", lw=1.25)
        txt(
            7.7,
            y_gru + 0.15,
            4.8,
            1.4,
            "Gated Recurrent\nUnit",
            sz=13,
            col="#0E5A56",
            bold=True,
        )

    box(7.4, 7.6, 5.4, 5.1, fill="#F6F2FC", ln="#916EC6", lw=1.5, dash="dash")
    txt(7.5, 7.75, 5.2, 0.7, "2. Pattern Encoder", sz=14, col="#7B52B8", bold=True)
    p_cols = ("#E3D7F7", "#C8B1EE", "#A884E0", "#8F65D1", "#D6C4F3")
    grp(
        [
            box(
                8.55 + c * 0.62,
                8.85 + r * 0.64,
                0.62,
                0.64,
                fill=p_cols[(r * 2 + c) % 5],
                ln="#7B52B8",
                lw=0.75,
                rr=False,
            )
            for r in range(3)
            for c in range(5)
        ]
    )
    txt(8.3, 11.05, 3.6, 1.25, "Temporal\nEmbedding", sz=13, col="#5E3A96", bold=True)

    # 3. Fusion & Representation Learning
    box(14.1, 1.4, 13.6, 7.4, fill="#FFF7EE", ln="#FD8B3E", lw=1.5, dash="dash")
    txt(
        16.0,
        0.5,
        10.0,
        0.8,
        "3. Fusion & Representation Learning",
        sz=16,
        col="#E06A10",
        bold=True,
    )
    for k, lbl in enumerate(
        (
            "Concatenate",
            "Self-Attention\nBlock",
            "Feed-Forward\nNetwork",
            "Layer\nNormalization",
        )
    ):
        qx = 14.325 + k * 3.4
        box(qx, 2.85, 2.75, 4.95, fill="#FDE6CF", ln="#F58B39", lw=1.25)
        txt(qx - 0.1, 2.95, 2.95, 1.05, lbl, sz=11.5, col="#333333", bold=True)
    ic1 = [
        s
        for gx in (14.90, 15.82)
        for s in (
            [
                box(
                    gx, 4.50, 0.34, 2.45, fill="#FCEADB", ln="#A85518", lw=1.0, rr=False
                ),
                box(
                    gx + 0.34,
                    4.50,
                    0.34,
                    2.45,
                    fill="#FCEADB",
                    ln="#A85518",
                    lw=1.0,
                    rr=False,
                ),
            ]
            + [
                line(gx, dy, gx + 0.68, dy, col="#A85518", lw=1.0)
                for dy in (4.95, 5.40, 5.85, 6.35)
            ]
        )
    ]
    grp(ic1)
    ax_xs = (18.46, 19.10, 19.74)
    grp(
        [box(18.20, 6.50, 1.80, 0.30, fill="#F9CCA4", ln="#C8641E", lw=1.0)]
        + [oval(cx - 0.16, y0, 0.32) for y0 in (4.95, 5.85) for cx in ax_xs]
        + [
            line(c1, 5.27, c2, 5.85, col="#C8641E", lw=0.85)
            for c1 in ax_xs
            for c2 in ax_xs
        ]
        + [line(cx, 6.17, cx, 6.50, col="#C8641E", lw=0.85) for cx in ax_xs]
    )
    ny_ys = (5.13, 5.85, 6.57)
    grp(
        [oval(x0, cy - 0.18, 0.36) for x0 in (21.65, 22.99) for cy in ny_ys]
        + [
            line(22.01, y1, 22.99, y2, col="#C8641E", lw=0.85)
            for y1 in ny_ys
            for y2 in ny_ys
        ]
    )
    grp(
        [
            line(25.10, 5.15, 25.10, 6.70, col="#A85518", lw=1.0),
            line(25.10, 6.70, 26.70, 6.70, col="#A85518", lw=1.25, arrow=True),
            poly(
                [
                    (
                        25.15 + 1.50 * k / 24,
                        6.55 - 1.35 * math.exp(-(((k / 24 - 0.5) / 0.22) ** 2)),
                    )
                    for k in range(25)
                ],
                col="#D96B1B",
                lw=1.75,
            ),
        ]
    )

    # 4. Anomaly Scoring & 5. Decision
    box(28.9, 2.3, 4.7, 7.6, fill="#F3FAF0", ln="#77BC50", lw=1.5, dash="dash")
    txt(28.4, 1.25, 5.4, 0.8, "4. Anomaly Scoring", sz=15.5, col="#559E35", bold=True)
    box(29.35, 2.85, 3.8, 2.8, fill="#DCF2D4", ln="#6CB447", lw=1.25)
    txt(29.35, 3.00, 3.8, 1.20, "Reconstruction\nModule", sz=12, bold=True)
    for k in range(4):
        box(
            30.125 + k * 0.60,
            4.85,
            0.45,
            0.50,
            fill="#CEEBC2",
            ln="#559E35",
            lw=1.0,
            rr=False,
        )
    box(29.35, 6.45, 3.8, 2.8, fill="#DCF2D4", ln="#6CB447", lw=1.25)
    txt(29.35, 6.60, 3.8, 0.65, "Anomaly Score", sz=12, bold=True)
    g_fn = lambda xv: 8.93 - 1.18 * math.exp(-(((xv - 31.15) / 0.52) ** 2))
    poly(
        [(31.60, 8.95)]
        + [(31.60 + 0.75 * k / 10, g_fn(31.60 + 0.75 * k / 10)) for k in range(11)]
        + [(32.35, 8.95)],
        fill="#F8B4B4",
        close=True,
    )
    line(30.10, 8.95, 32.40, 8.95, col="#555555", lw=1.0)
    line(31.60, 7.75, 31.60, 8.95, col="#D9534F", lw=1.0, dash="dash")
    poly(
        [(30.15 + 2.20 * k / 28, g_fn(30.15 + 2.20 * k / 28)) for k in range(29)],
        col="#3B7D23",
        lw=1.5,
    )

    box(28.9, 11.3, 4.7, 4.75, fill="#FDF2F6", ln="#DA688E", lw=1.5, dash="dash")
    txt(29.5, 11.55, 3.5, 0.7, "5. Decision", sz=15.5, col="#C94A78", bold=True)
    box(29.40, 12.65, 3.70, 1.35, fill="#FFFBFD", ln="#DA688E", lw=1.25)
    txt(29.40, 12.95, 3.70, 0.75, "Thresholding", sz=12, bold=True)
    line(31.25, 14.00, 31.25, 14.45, col="#C94A78", lw=1.25, arrow=True)
    box(29.40, 14.45, 3.70, 0.95, fill="#FFFBFD", ln="#DA688E", lw=1.25)
    txt(29.40, 14.55, 3.70, 0.75, "Normal / Anomaly", sz=11.5, bold=True)

    # 6. Training Objective & Legend
    box(14.7, 10.9, 8.6, 4.75, fill="#EFF6FD", ln="#1F72D0", lw=1.5, dash="dash")
    txt(15.4, 11.08, 7.2, 0.7, "6. Training Objective", sz=15, col="#1A66BD", bold=True)
    box(15.15, 12.05, 3.55, 1.95, fill="#FFFFFF", ln="#1F72D0", lw=1.25)
    txt(15.15, 12.18, 3.55, 0.55, "Reconstruction Loss", sz=10.5, bold=True)
    txt(
        16.10,
        12.90,
        1.65,
        0.75,
        [("L", False, True, False, "#1A5FB4"), ("rec", False, True, True, "#1A5FB4")],
        sz=14,
    )
    txt(18.70, 12.75, 0.60, 0.70, "+", sz=14, bold=True)
    box(19.30, 12.05, 3.55, 1.95, fill="#FFFFFF", ln="#1F72D0", lw=1.25)
    txt(19.30, 12.18, 3.55, 0.55, "Regularization Loss", sz=10.5, bold=True)
    txt(
        20.25,
        12.90,
        1.65,
        0.75,
        [("L", False, True, False, "#1A5FB4"), ("reg", False, True, True, "#1A5FB4")],
        sz=14,
    )
    line(15.20, 14.48, 22.80, 14.48, col="#666666", lw=1.0)
    txt(
        15.50,
        14.68,
        7.00,
        0.80,
        [
            ("Total Loss: ", True, False, False, "#222222"),
            ("L", False, True, False, "#1A5FB4"),
            (" = ", False, False, False, "#222222"),
            ("L", False, True, False, "#1A5FB4"),
            ("rec", False, True, True, "#1A5FB4"),
            (" + λ", False, True, False, "#222222"),
            ("L", False, True, False, "#1A5FB4"),
            ("reg", False, True, True, "#1A5FB4"),
        ],
        sz=13.5,
    )

    box(8.20, 17.15, 19.00, 1.45, fill="#FFFFFF", ln="#999999", lw=1.25, dash="dash")
    txt(8.60, 17.45, 2.10, 0.85, "Legend:", sz=12.5, bold=True)
    line(11.00, 17.875, 12.20, 17.875, col="#1A1A1A", lw=1.5, arrow=True)
    txt(12.40, 17.50, 2.40, 0.75, "Data Flow", sz=10.5)
    line(15.10, 17.875, 16.30, 17.875, col="#7B52B8", lw=1.5, dash="dash", arrow=True)
    txt(16.50, 17.50, 3.10, 0.75, "Auxiliary Flow", sz=10.5)
    box(20.10, 17.625, 1.05, 0.50, fill="#D2F0EC", ln="#1FA69D", lw=1.0)
    txt(21.40, 17.50, 3.60, 0.75, "Vector / Feature", sz=10.5)

    # Flow & Auxiliary Connectors
    elbow([(6.40, 6.20), (6.80, 6.20), (6.80, 3.70), (7.20, 3.70)])
    elbow([(6.40, 8.80), (6.95, 8.80), (6.95, 10.15), (7.40, 10.15)])
    elbow([(13.00, 3.70), (13.65, 3.70), (13.65, 4.80), (14.10, 4.80)])
    for k in range(3):
        line(17.075 + k * 3.4, 5.325, 17.725 + k * 3.4, 5.325, arrow=True)
    line(27.70, 5.325, 28.90, 5.325, arrow=True)
    line(31.25, 5.65, 31.25, 6.45, arrow=True)
    line(31.25, 9.90, 31.25, 11.30, arrow=True)
    elbow(
        [(12.80, 8.60), (13.45, 8.60), (13.45, 6.80), (14.10, 6.80)],
        col="#8E63C7",
        dash="dash",
    )
    elbow([(14.70, 14.10), (10.10, 14.10), (10.10, 12.70)], col="#1F72D0", dash="dash")
    elbow([(20.90, 8.80), (20.90, 9.85), (19.00, 9.85), (19.00, 10.90)])

    for effect in slide._element.findall(f".//{{{A_NS}}}effectRef"):
        effect.set("idx", "0")
    prs.save(out_path)


if __name__ == "__main__":
    generate_flowchart(
        sys.argv[1] if len(sys.argv) > 1 else "/workspace/input",
        sys.argv[2] if len(sys.argv) > 2 else "/workspace/output",
    )
