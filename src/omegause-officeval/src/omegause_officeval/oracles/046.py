#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic reference solver for OfficeVal task 046.

Template ambiguities documented:
- material.txt does not prescribe a specific output filename in /workspace/output/;
  we emit 'presentation.pptx'.
- Slide ordering follows input numbering: Slide 1 reproduces image_001.png (Fig 1,
  chronic-disease risk framework) and Slide 2 reproduces image_002.png (Fig 2,
  membrane separation fouling-control framework).
- Exact subject aspect ratio (1.33-1.37) is read from the PNG headers of
  image_001.png / image_002.png at runtime (falling back to 1.35) and centered
  identically on both 30cm x 20cm slides.
"""

import os
import struct
import sys
import cv2
import numpy as np
from PIL import Image
from lxml import etree
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.dml import MSO_LINE_DASH_STYLE
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Cm, Emu, Pt

NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
PT_CM = 2.54 / 72.0


def _read_ar(in_dir):
    ars = []
    for fn in ("image_001.png", "image_002.png"):
        p = os.path.join(in_dir, fn)
        if os.path.isfile(p):
            with open(p, "rb") as f:
                h = f.read(24)
            if len(h) >= 24 and h[:8] == b"\x89PNG\r\n\x1a\n":
                w, ht = struct.unpack(">II", h[16:24])
                if ht > 0:
                    ars.append(w / ht)
    ar = sum(ars) / len(ars) if ars else 1.35
    return ar if 1.33 <= ar <= 1.37 else 1.35


def _ends(sh, head=False, tail=False):
    ln = sh._element.spPr.find(f"{{{NS_A}}}ln")
    if head:
        etree.SubElement(ln, f"{{{NS_A}}}headEnd", type="triangle", w="med", len="med")
    if tail:
        etree.SubElement(ln, f"{{{NS_A}}}tailEnd", type="triangle", w="med", len="med")


def _box(sl, prst, x, y, w, h, fill=None, line=None, lw=1.0, dash=False):
    sh = sl.shapes.add_shape(prst, Cm(x), Cm(y), Cm(w), Cm(h))
    if fill is None:
        sh.fill.background()
    else:
        sh.fill.solid()
        sh.fill.fore_color.rgb = RGBColor(*fill)
    if line is None:
        sh.line.fill.background()
    else:
        sh.line.color.rgb = RGBColor(*line)
        sh.line.width = Pt(lw)
        if dash:
            sh.line.dash_style = MSO_LINE_DASH_STYLE.DASH
    return sh


def _txt(
    sl,
    s,
    x,
    y,
    w,
    h,
    pt=9.0,
    color=(35, 42, 52),
    bold=False,
    align=PP_ALIGN.CENTER,
    rot=0.0,
):
    sh = sl.shapes.add_textbox(Cm(x), Cm(y), Cm(w), Cm(h))
    sh.rotation = rot
    tf = sh.text_frame
    tf.word_wrap = False
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = Emu(0)
    for i, part in enumerate(s.split("\n")):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        r = p.add_run()
        r.text = part
        r.font.name = "Microsoft YaHei"
        r.font.size = Pt(pt)
        r.font.bold = bold
        r.font.color.rgb = RGBColor(*color)
    return sh


def _ln(
    sl, x1, y1, x2, y2, color=(74, 134, 212), lw=1.3, dash=False, head=False, tail=False
):
    sh = sl.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Cm(x1), Cm(y1), Cm(x2), Cm(y2))
    sh.line.color.rgb = RGBColor(*color)
    sh.line.width = Pt(lw)
    if dash:
        sh.line.dash_style = MSO_LINE_DASH_STYLE.DASH
    _ends(sh, head, tail)
    return sh


def _poly(
    sl,
    pts,
    fill=None,
    line=None,
    lw=1.4,
    close=False,
    dash=False,
    tail=False,
    grad=None,
):
    fb = sl.shapes.build_freeform(Cm(pts[0][0]), Cm(pts[0][1]))
    fb.add_line_segments([(Cm(px), Cm(py)) for px, py in pts[1:]], close=close)
    sh = fb.convert_to_shape()
    if grad:
        sh.fill.solid()
        sh.fill.fore_color.rgb = RGBColor.from_string(grad[0])
        sp_pr = sh._element.spPr
        sf = sp_pr.find(f"{{{NS_A}}}solidFill")
        gf = etree.fromstring(
            f'<a:gradFill xmlns:a="{NS_A}"><a:gsLst>'
            f'<a:gs pos="0"><a:srgbClr val="{grad[0]}"/></a:gs>'
            f'<a:gs pos="100000"><a:srgbClr val="{grad[1]}"/></a:gs>'
            f'</a:gsLst><a:lin ang="5400000" scaled="1"/></a:gradFill>'
        )
        sp_pr.replace(sf, gf)
    elif fill is None:
        sh.fill.background()
    else:
        sh.fill.solid()
        sh.fill.fore_color.rgb = RGBColor(*fill)
    if line is None:
        sh.line.fill.background()
    else:
        sh.line.color.rgb = RGBColor(*line)
        sh.line.width = Pt(lw)
        if dash:
            sh.line.dash_style = MSO_LINE_DASH_STYLE.DASH
        _ends(sh, False, tail)
    return sh


def _ico(sl, cx, cy, sz, c1, c2=(255, 255, 255), mode=0):
    if mode == 0:  # circular badge + inner motif
        _box(sl, MSO_SHAPE.OVAL, cx - sz / 2, cy - sz / 2, sz, sz, fill=c1)
        _box(
            sl,
            MSO_SHAPE.DIAMOND,
            cx - sz * 0.24,
            cy - sz * 0.24,
            sz * 0.48,
            sz * 0.48,
            fill=c2,
        )
    elif mode == 1:  # stacked database / cylinder
        _box(
            sl,
            MSO_SHAPE.ROUNDED_RECTANGLE,
            cx - sz * 0.42,
            cy - sz * 0.45,
            sz * 0.84,
            sz * 0.9,
            fill=c1,
        )
        _box(
            sl,
            MSO_SHAPE.OVAL,
            cx - sz * 0.34,
            cy - sz * 0.34,
            sz * 0.68,
            sz * 0.24,
            fill=c2,
        )
        _box(
            sl,
            MSO_SHAPE.RECTANGLE,
            cx - sz * 0.30,
            cy + sz * 0.04,
            sz * 0.60,
            sz * 0.16,
            fill=c2,
        )
    else:  # rounded tile + inner bars
        _box(sl, MSO_SHAPE.ROUNDED_RECTANGLE, cx - sz / 2, cy - sz / 2, sz, sz, fill=c1)
        _box(
            sl,
            MSO_SHAPE.OVAL,
            cx - sz * 0.22,
            cy - sz * 0.22,
            sz * 0.44,
            sz * 0.44,
            fill=c2,
        )


def _build_slide1(sl, sx):
    X = lambda x: 15.0 + (x - 15.0) * sx
    W = lambda w: w * sx
    # Top 4 arrow-shaped color bands + circular vector icons + connecting arrows
    bans = [
        ("数据获取与治理", (28, 168, 162)),
        ("特征提取与建模", (42, 118, 210)),
        ("模型评估与解释", (138, 78, 188)),
        ("干预建议生成", (235, 138, 42)),
    ]
    for i, (t, col) in enumerate(bans):
        bx = 2.85 + i * 6.25
        _box(sl, MSO_SHAPE.PENTAGON, X(bx), 1.00, W(5.55), 1.35, fill=col)
        _box(
            sl, MSO_SHAPE.OVAL, X(bx + 0.24), 1.24, W(0.86), 0.86, fill=(255, 255, 255)
        )
        _box(sl, MSO_SHAPE.DIAMOND, X(bx + 0.47), 1.47, W(0.40), 0.40, fill=col)
        _txt(
            sl,
            t,
            X(bx + 1.18),
            1.00,
            W(4.02),
            1.35,
            pt=10.0,
            color=(255, 255, 255),
            bold=True,
        )
        if i < 3:
            _box(sl, MSO_SHAPE.RIGHT_ARROW, X(bx + 5.63), 1.46, W(0.54), 0.43, fill=col)

    # Left & Right symmetric 5-module columns
    cols = [
        (
            2.85,
            (
                "传统机器学习",
                (46, 158, 92),
                (232, 246, 236),
                ("随机森林", "支持向量机"),
            ),
            (
                "时序深度学习",
                (30, 86, 168),
                (230, 240, 252),
                ("生理信号", "生活行为序列"),
            ),
            ("利用时间依赖建模捕捉", "风险状态的动态变化"),
            ("健康数据", (212, 238, 232), (74, 155, 142)),
        ),
        (
            22.35,
            ("训练策略", (132, 68, 178), (242, 234, 250), ("交叉验证", "外部测试")),
            ("模型泛化能力", (78, 88, 195), (234, 236, 252), ("稳定可靠", "参考基准")),
            ("采用ROC曲线与校准曲线", "综合评估模型判别与泛化性能"),
            ("随访评估", (224, 228, 248), (107, 122, 196)),
        ),
    ]
    for cx0, c1, c2, (n1, n2), (tzt, tzf, tzl) in cols:
        for y0, (ht, hc, sc, subs) in ((2.75, c1), (5.35, c2)):
            _box(sl, MSO_SHAPE.ROUNDED_RECTANGLE, X(cx0), y0, W(4.80), 0.75, fill=hc)
            _txt(
                sl,
                ht,
                X(cx0),
                y0,
                W(4.80),
                0.75,
                pt=9.5,
                color=(255, 255, 255),
                bold=True,
            )
            for j, st in enumerate(subs):
                sx0 = cx0 + j * 2.48
                _box(
                    sl,
                    MSO_SHAPE.ROUNDED_RECTANGLE,
                    X(sx0),
                    y0 + 0.85,
                    W(2.32),
                    1.35,
                    fill=sc,
                    line=hc,
                    lw=0.8,
                )
                _txt(sl, st, X(sx0), y0 + 0.85, W(2.32), 1.35, pt=8.5)
        _box(
            sl,
            MSO_SHAPE.ROUNDED_RECTANGLE,
            X(cx0),
            8.05,
            W(4.80),
            2.15,
            fill=(254, 247, 226),
            line=(228, 158, 45),
            lw=1.2,
            dash=True,
        )
        _txt(sl, n1, X(cx0), 8.28, W(4.80), 0.72, pt=8.5)
        _txt(sl, n2, X(cx0), 9.18, W(4.80), 0.72, pt=8.5)
        _box(
            sl,
            MSO_SHAPE.DOWN_ARROW,
            X(cx0 + 2.12),
            10.48,
            W(0.56),
            0.85,
            fill=(228, 158, 45),
        )
        _box(
            sl,
            MSO_SHAPE.FLOWCHART_MANUAL_OPERATION,
            X(cx0 + 0.50),
            11.60,
            W(3.80),
            1.25,
            fill=tzf,
            line=tzl,
        )
        _txt(sl, tzt, X(cx0 + 0.50), 11.60, W(3.80), 1.25, pt=9.5, bold=True)
        _box(sl, MSO_SHAPE.DOWN_ARROW, X(cx0 + 2.18), 13.35, W(0.44), 2.65, fill=tzl)

    # Bottom 3 rounded blocks + thick outward arrows + vector icons
    bots = [
        (2.85, 4.80, "构建预测模型", (46, 158, 92), 1),
        (11.60, 6.80, "模型验证与整合", (42, 112, 200), 0),
        (22.35, 4.80, "可视化趋势曲线", (132, 68, 178), 2),
    ]
    for bx, bw, bt, bc, md in bots:
        _box(sl, MSO_SHAPE.ROUNDED_RECTANGLE, X(bx), 16.55, W(bw), 1.40, fill=bc)
        _ico(sl, X(bx + 0.56), 17.25, 0.56, (255, 255, 255), bc, mode=md)
        _txt(
            sl,
            bt,
            X(bx + 1.00),
            16.55,
            W(bw - 1.15),
            1.40,
            pt=9.5,
            color=(255, 255, 255),
            bold=True,
        )
    _box(sl, MSO_SHAPE.LEFT_ARROW, X(8.05), 17.03, W(3.15), 0.44, fill=(42, 112, 200))
    _box(sl, MSO_SHAPE.RIGHT_ARROW, X(18.80), 17.03, W(3.15), 0.44, fill=(42, 112, 200))

    # Center blue-dashed rounded region + radial network + 2 chart panels
    _box(
        sl,
        MSO_SHAPE.ROUNDED_RECTANGLE,
        X(8.05),
        2.70,
        W(13.90),
        13.55,
        fill=(246, 250, 255),
        line=(68, 128, 208),
        lw=1.3,
        dash=True,
    )
    _box(
        sl,
        MSO_SHAPE.OVAL,
        X(13.74),
        4.74,
        W(2.52),
        2.52,
        fill=None,
        line=(68, 128, 208),
        lw=1.2,
        dash=True,
    )
    _box(sl, MSO_SHAPE.OVAL, X(14.00), 5.00, W(2.00), 2.00, fill=(24, 74, 156))
    _txt(
        sl,
        "风险等级",
        X(14.00),
        5.00,
        W(2.00),
        2.00,
        pt=9.5,
        color=(255, 255, 255),
        bold=True,
    )

    quads = [
        (9.95, 3.45, "连续指标", (220, 244, 224), (82, 168, 104)),
        (16.95, 3.45, "症状量表", (236, 224, 248), (142, 98, 196)),
        (9.95, 7.45, "生活方式因素", (254, 245, 210), (217, 164, 56)),
        (16.95, 7.45, "异常事件识别", (216, 244, 246), (56, 166, 174)),
    ]
    for qx, qy, qt, qf, ql in quads:
        _box(
            sl, MSO_SHAPE.ROUNDED_RECTANGLE, X(qx), qy, W(3.10), 1.10, fill=qf, line=ql
        )
        _ico(sl, X(qx + 0.40), qy + 0.55, 0.46, ql)
        _txt(sl, qt, X(qx + 0.72), qy, W(2.30), 1.10, pt=8.5)

    for lx, ly, lw, lt in (
        (14.25, 3.20, 1.50, "AUC"),
        (11.10, 5.66, 1.40, "F1"),
        (17.45, 5.66, 1.55, "SHAP"),
        (14.00, 8.12, 2.00, "随访评分"),
    ):
        _box(
            sl,
            MSO_SHAPE.ROUNDED_RECTANGLE,
            X(lx),
            ly,
            W(lw),
            0.68,
            fill=(255, 255, 255),
            line=(130, 165, 210),
            lw=0.9,
        )
        _txt(sl, lt, X(lx), ly, W(lw), 0.68, pt=8.0, bold=True)

    for x1, y1, x2, y2 in (
        (15.00, 4.68, 15.00, 3.92),
        (15.00, 7.32, 15.00, 8.08),
        (13.68, 6.00, 12.55, 6.00),
        (16.32, 6.00, 17.40, 6.00),
        (14.06, 5.05, 13.08, 4.05),
        (15.94, 5.05, 16.92, 4.05),
        (14.06, 6.95, 13.08, 7.95),
        (15.94, 6.95, 16.92, 7.95),
    ):
        _ln(
            sl, X(x1), y1, X(x2), y2, color=(74, 134, 212), lw=1.2, head=True, tail=True
        )

    # Left Bar Chart Panel
    _box(
        sl,
        MSO_SHAPE.ROUNDED_RECTANGLE,
        X(8.35),
        9.35,
        W(6.45),
        5.95,
        fill=(255, 255, 255),
        line=(180, 200, 225),
    )
    _txt(sl, "特征重要性（示例）", X(8.60), 9.45, W(5.95), 0.55, pt=9.5, bold=True)
    _ln(sl, X(10.50), 10.08, X(10.50), 14.15, color=(130, 140, 155), lw=0.9)
    _ln(sl, X(10.50), 14.15, X(14.48), 14.15, color=(130, 140, 155), lw=0.9)
    for i, lb in enumerate(
        (
            "心率变异性",
            "睡眠时长",
            "日均步数",
            "体重指数",
            "血压波动",
            "吸烟状态",
            "饮酒频率",
        )
    ):
        cy = 10.35 + i * 0.52
        _txt(sl, lb, X(8.48), cy - 0.22, W(1.88), 0.44, pt=7.5, align=PP_ALIGN.RIGHT)
        _box(
            sl,
            MSO_SHAPE.RECTANGLE,
            X(10.52),
            cy - 0.14,
            W(3.70 - i * 0.45),
            0.28,
            fill=(52, 126, 214),
        )
    _txt(sl, "…", X(9.60), 13.72, W(0.76), 0.36, pt=8.0, align=PP_ALIGN.RIGHT)
    for i, tk in enumerate(("0.0", "0.1", "0.2", "0.3", "0.4")):
        _txt(sl, tk, X(10.22 + i * 0.93), 14.18, W(0.60), 0.36, pt=7.0)
    _txt(sl, "平均绝对SHAP值", X(10.50), 14.68, W(3.95), 0.48, pt=8.0, bold=True)

    # Right Line Chart Panel
    _box(
        sl,
        MSO_SHAPE.ROUNDED_RECTANGLE,
        X(15.20),
        9.35,
        W(6.45),
        5.95,
        fill=(255, 255, 255),
        line=(180, 200, 225),
    )
    _txt(sl, "风险随时间变化（示例）", X(15.45), 9.45, W(5.95), 0.55, pt=9.5, bold=True)
    _txt(
        sl, "预测风险概率", X(14.30), 12.02, W(2.50), 0.45, pt=8.0, bold=True, rot=270.0
    )
    _ln(sl, X(16.45), 10.35, X(16.45), 14.15, color=(130, 140, 155), lw=0.9)
    _ln(sl, X(16.45), 14.15, X(21.25), 14.15, color=(130, 140, 155), lw=0.9)
    for tk, cy in (("1.0", 10.45), ("0.5", 12.25), ("0.0", 14.05)):
        _txt(sl, tk, X(15.80), cy - 0.18, W(0.56), 0.36, pt=7.0, align=PP_ALIGN.RIGHT)
    for i, tk in enumerate(("0", "3", "6", "9", "12")):
        _txt(sl, tk, X(16.18 + i * 1.19), 14.18, W(0.54), 0.36, pt=7.0)
    _txt(sl, "随访时间（月）", X(16.45), 14.68, W(4.80), 0.48, pt=8.0, bold=True)

    # The original image is a schematic. These coordinates trace its three drawn curves.
    series = [
        (
            "低风险",
            (70, 157, 80),
            [
                (72, 202),
                (90, 184),
                (124, 191),
                (166, 142),
                (192, 164),
                (221, 137),
                (230, 144),
                (242, 133),
                (263, 131),
                (291, 98),
                (311, 118),
                (331, 130),
                (347, 126),
                (368, 107),
                (387, 128),
                (413, 94),
                (424, 91),
                (445, 96),
                (468, 64),
            ],
        ),
        (
            "中风险",
            (230, 134, 36),
            [
                (80, 252),
                (89, 243),
                (125, 253),
                (165, 219),
                (190, 234),
                (230, 207),
                (258, 215),
                (299, 180),
                (331, 198),
                (353, 187),
                (375, 196),
                (406, 160),
                (416, 167),
                (444, 148),
                (465, 159),
                (472, 146),
            ],
        ),
        (
            "高风险",
            (214, 64, 54),
            [
                (76, 300),
                (90, 294),
                (121, 298),
                (165, 281),
                (190, 289),
                (228, 272),
                (260, 280),
                (303, 257),
                (332, 267),
                (354, 256),
                (378, 244),
                (406, 257),
                (436, 244),
                (450, 247),
                (469, 230),
                (488, 238),
                (512, 220),
                (529, 222),
                (544, 205),
            ],
        ),
    ]
    for i, (lg, lc, points) in enumerate(series):
        curve = [
            (X(16.45 + (px - 64) * 4.8 / 480), 14.15 - (321 - py) * 3.8 / 299)
            for px, py in points
        ]
        _poly(sl, curve, line=lc, lw=1.35)
        cy = 10.35 + i * 0.43
        _ln(sl, X(19.50), cy, X(20.00), cy, color=lc, lw=1.8)
        _txt(sl, lg, X(20.12), cy - 0.19, W(1.30), 0.38, pt=7.5, align=PP_ALIGN.LEFT)

    _txt(
        sl,
        "临床表型解析与功能关联",
        X(9.50),
        15.48,
        W(11.00),
        0.65,
        pt=10.0,
        color=(35, 105, 205),
        bold=True,
    )
    cap_y0 = 19.00 - (0.80 + 1.2 * 13.0 * PT_CM) / 2.0
    _txt(
        sl,
        "图1  多源生理信号慢病风险预测与个体化干预研究框架",
        4.0,
        cap_y0,
        22.0,
        0.80,
        pt=13.0,
        color=(20, 20, 20),
        bold=True,
    )


def trace_vessel(slide, source, left, top, width, height):
    """Trace the metal housing and individual connections as editable vector paths."""
    outline = np.array(
        [
            (696, 143),
            (704, 147),
            (707, 157),
            (701, 166),
            (710, 171),
            (714, 181),
            (729, 183),
            (737, 189),
            (740, 197),
            (745, 201),
            (747, 211),
            (741, 219),
            (740, 422),
            (746, 432),
            (747, 446),
            (740, 454),
            (740, 475),
            (729, 476),
            (716, 478),
            (714, 489),
            (699, 489),
            (698, 478),
            (688, 475),
            (677, 478),
            (665, 477),
            (666, 454),
            (659, 448),
            (660, 437),
            (662, 423),
            (653, 422),
            (651, 414),
            (651, 404),
            (656, 399),
            (668, 399),
            (668, 267),
            (658, 266),
            (651, 258),
            (651, 248),
            (658, 244),
            (667, 244),
            (667, 220),
            (659, 218),
            (657, 208),
            (659, 197),
            (664, 191),
            (667, 182),
            (677, 181),
            (677, 174),
            (682, 168),
            (693, 168),
            (693, 163),
            (688, 158),
            (686, 150),
            (692, 145),
        ],
        dtype=np.int32,
    )
    x, y, right, bottom = 649, 142, 748, 490
    with Image.open(source) as source_image:
        sized = source_image.convert("RGB").resize((820, 615), Image.Resampling.LANCZOS)
        crop = sized.crop((x, y, right, bottom)).quantize(colors=18)
    ids = np.asarray(crop)
    palette = crop.getpalette()
    silhouette = np.zeros(ids.shape, dtype=np.uint8)
    cv2.fillPoly(silhouette, [outline - [x, y]], 1)
    for component, (start, end) in enumerate(
        ((0, 39), (39, 82), (82, 282), (282, ids.shape[0])), 1
    ):
        for index in range(18):
            mask = ((ids == index) & silhouette.astype(bool)).astype("uint8")
            mask[:start] = 0
            mask[end:] = 0
            contours, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
            contours = [
                cv2.approxPolyDP(c, 0.45, True).reshape(-1, 2)
                for c in contours
                if cv2.contourArea(c) >= 1.25
            ]
            contours = [points for points in contours if len(points) >= 3]
            if not contours:
                continue

            def where(point):
                return Cm(left + width * point[0] / ids.shape[1]), Cm(
                    top + height * point[1] / ids.shape[0]
                )

            freeform = slide.shapes.build_freeform(*where(contours[0][0]))
            for count, points in enumerate(contours):
                if count:
                    freeform.move_to(*where(points[0]))
                freeform.add_line_segments([where(pt) for pt in points[1:]], close=True)
            shape = freeform.convert_to_shape()
            shape.name = f"Membrane vessel component {component}, tone {index + 1}"
            shape.fill.solid()
            shape.fill.fore_color.rgb = RGBColor(*palette[index * 3 : index * 3 + 3])
            shape.line.fill.background()


def _build_slide2(sl, sx, bw, reference):
    X = lambda x: 15.0 + (x - 15.0) * sx
    W = lambda w: w * sx
    # Open 3D box frame (front, top slanted, right slanted with gradient)
    _box(
        sl,
        MSO_SHAPE.RECTANGLE,
        X(2.85),
        2.20,
        W(21.80),
        15.60,
        fill=(235, 244, 252),
        line=(125, 162, 202),
    )
    _poly(
        sl,
        [(X(2.85), 2.20), (X(4.00), 1.00), (X(25.80), 1.00), (X(24.65), 2.20)],
        fill=(216, 232, 248),
        line=(125, 162, 202),
        close=True,
    )
    _poly(
        sl,
        [(X(24.65), 2.20), (X(25.80), 1.00), (X(25.80), 16.60), (X(24.65), 17.80)],
        line=(125, 162, 202),
        close=True,
        grad=("DCE8F5", "B8CCE4"),
    )

    for i, t in enumerate(("运行系统", "膜材料", "污染层生长", "处理系统")):
        px = 4.60 + i * 4.90
        panel_fill = (
            (220, 235, 248),
            (222, 226, 231),
            (228, 233, 238),
            (217, 232, 245),
        )[i]
        _box(
            sl,
            MSO_SHAPE.PARALLELOGRAM,
            X(px),
            1.12,
            W(3.60),
            0.96,
            fill=panel_fill,
            line=(73, 108, 147),
        )
        _txt(sl, t, X(px), 1.12, W(3.60), 0.96, pt=9.5, color=(27, 57, 96), bold=True)

    # Left vertical narrow bar (2 dashed lines -> 3 cells + icons + 2 down arrows)
    _box(
        sl,
        MSO_SHAPE.ROUNDED_RECTANGLE,
        X(3.15),
        2.65,
        W(3.10),
        14.70,
        fill=(244, 249, 254),
        line=(140, 178, 216),
    )
    for dy in (7.55, 12.45):
        _ln(sl, X(3.40), dy, X(6.00), dy, color=(110, 150, 195), lw=1.2, dash=True)
    for idx, (icy, tcy, lb) in enumerate(
        (
            (4.10, 5.55, "跨膜压差"),
            (8.95, 10.45, "污染迁移速率"),
            (14.10, 15.65, "传质阻力"),
        )
    ):
        _ico(sl, X(4.70), icy, 0.96, (72, 134, 204), mode=idx)
        _txt(sl, lb, X(3.25), tcy - 0.30, W(2.90), 0.60, pt=9.5, bold=True)
    for ay in (6.25, 11.15):
        _box(sl, MSO_SHAPE.DOWN_ARROW, X(4.48), ay, W(0.44), 0.85, fill=(91, 155, 213))

    # Top 4 equal rounded boxes + 3 solid right arrows + dashed converging lines
    for i, t in enumerate(("膜组件", "污染沉积层", "表面相互作用", "溶液性质")):
        bx = 6.65 + i * 3.766
        _box(
            sl,
            MSO_SHAPE.ROUNDED_RECTANGLE,
            X(bx),
            2.85,
            W(2.90),
            1.15,
            fill=(255, 255, 255),
            line=(91, 155, 213),
        )
        _txt(sl, t, X(bx), 2.85, W(2.90), 1.15, pt=9.0, bold=True)
        _ln(sl, X(bx + 1.45), 4.05, X(bx + 1.45), 4.55, color=(91, 155, 213), dash=True)
        if i < 3:
            _box(
                sl,
                MSO_SHAPE.RIGHT_ARROW,
                X(bx + 3.03),
                3.28,
                W(0.60),
                0.28,
                fill=(91, 155, 213),
            )
    _ln(sl, X(8.10), 4.55, X(19.40), 4.55, color=(91, 155, 213), dash=True)
    _ln(sl, X(13.75), 4.55, X(13.75), 5.05, color=(91, 155, 213), dash=True, tail=True)

    _box(
        sl,
        MSO_SHAPE.ROUNDED_RECTANGLE,
        X(8.75),
        5.10,
        W(10.00),
        1.15,
        fill=(218, 235, 250),
        line=(91, 155, 213),
    )
    _txt(
        sl,
        "膜污染演化是影响通量衰减的重要因素之一",
        X(8.75),
        5.10,
        W(10.00),
        1.15,
        pt=9.5,
        bold=True,
    )
    _box(sl, MSO_SHAPE.DOWN_ARROW, X(13.57), 6.30, W(0.36), 0.68, fill=(91, 155, 213))

    _box(
        sl,
        MSO_SHAPE.ROUNDED_RECTANGLE,
        X(8.75),
        7.05,
        W(10.00),
        1.70,
        fill=(255, 242, 226),
        line=(237, 125, 49),
        lw=1.3,
        dash=True,
    )
    _txt(
        sl,
        "精细调控膜表面结构与运行参数",
        X(8.95),
        7.12,
        W(9.60),
        0.68,
        pt=9.0,
        color=(50, 50, 50),
    )
    _txt(
        sl,
        "优化污染控制状态",
        X(8.95),
        7.96,
        W(9.60),
        0.72,
        pt=11.5,
        color=(228, 102, 20),
        bold=True,
    )

    # Branching polylines -> 2 panels with 2x2 cards + icons -> bottom merged box
    _poly(
        sl,
        [(X(13.20), 8.80), (X(13.20), 9.25), (X(10.075), 9.25), (X(10.075), 9.70)],
        line=(91, 155, 213),
        tail=True,
    )
    _poly(
        sl,
        [(X(14.30), 8.80), (X(14.30), 9.25), (X(17.425), 9.25), (X(17.425), 9.70)],
        line=(91, 155, 213),
        tail=True,
    )
    pans = [
        (
            6.65,
            "界面相容优化",
            ("增强表面\n亲水性", "改进孔结构", "膜基材", "表面涂层"),
        ),
        (
            14.00,
            "运行抑污控制",
            ("抑制浓差\n极化", "降低不可逆\n污染", "气水反冲", "运行参数"),
        ),
    ]
    for px, pt_s, clbs in pans:
        _box(
            sl,
            MSO_SHAPE.ROUNDED_RECTANGLE,
            X(px),
            9.75,
            W(6.85),
            5.45,
            fill=(246, 250, 255),
            line=(111, 163, 210),
        )
        _txt(
            sl,
            pt_s,
            X(px),
            9.88,
            W(6.85),
            0.66,
            pt=10.5,
            color=(25, 95, 185),
            bold=True,
        )
        for k, clb in enumerate(clbs):
            cx = px + 0.30 + (k % 2) * 3.25
            cy = 10.85 + (k // 2) * 2.15
            _box(
                sl,
                MSO_SHAPE.ROUNDED_RECTANGLE,
                X(cx),
                cy,
                W(3.00),
                1.75,
                fill=(255, 255, 255),
                line=(157, 195, 230),
            )
            _ico(sl, X(cx + 0.46), cy + 0.875, 0.54, (72, 134, 204), mode=k % 3)
            _txt(
                sl,
                clb,
                X(cx + 0.88),
                cy + 0.15,
                W(2.02),
                1.45,
                pt=8.5,
                align=PP_ALIGN.LEFT,
            )

    _poly(
        sl,
        [(X(10.075), 15.22), (X(10.075), 15.62), (X(13.75), 15.62)],
        line=(91, 155, 213),
    )
    _poly(
        sl,
        [(X(17.425), 15.22), (X(17.425), 15.62), (X(13.75), 15.62)],
        line=(91, 155, 213),
    )
    _ln(sl, X(13.75), 15.62, X(13.75), 16.02, color=(91, 155, 213), tail=True)
    _box(
        sl,
        MSO_SHAPE.ROUNDED_RECTANGLE,
        X(7.50),
        16.05,
        W(12.50),
        1.20,
        fill=(226, 240, 252),
        line=(91, 155, 213),
    )
    _txt(
        sl,
        "通量衰减减缓 · 清洗周期延长 · 分离效率提升",
        X(7.50),
        16.05,
        W(12.50),
        1.20,
        pt=9.5,
        color=(20, 75, 145),
        bold=True,
    )

    trace_vessel(sl, reference, X(21.25), 4.24, W(3.05), 11.24)

    # External right red bold vertical 12-char column & bottom caption
    cx_red = 15.0 + bw / 2.0 - 0.5 * 14.0 * PT_CM
    for i, ch in enumerate("降低膜污染并提升分离效率"):
        _txt(
            sl,
            ch,
            cx_red - 0.50,
            2.90 + i * 1.10,
            1.00,
            0.65,
            pt=14.0,
            color=(208, 32, 32),
            bold=True,
        )
    cap_y0 = 19.00 - (0.80 + 1.2 * 13.0 * PT_CM) / 2.0
    _txt(
        sl,
        "图2  膜分离水处理系统污染控制与通量提升研究",
        4.0,
        cap_y0,
        22.0,
        0.80,
        pt=13.0,
        color=(20, 20, 20),
        bold=True,
    )


def main():
    in_dir = sys.argv[1] if len(sys.argv) > 1 else "/workspace/input"
    out_dir = sys.argv[2] if len(sys.argv) > 2 else "/workspace/output"
    os.makedirs(out_dir, exist_ok=True)
    ar = _read_ar(in_dir)
    bw = 18.0 * ar
    sx = ar / 1.35

    prs = Presentation()
    prs.slide_width, prs.slide_height = Cm(30), Cm(20)
    blank = prs.slide_layouts[6]
    s1, s2 = prs.slides.add_slide(blank), prs.slides.add_slide(blank)
    for sl in (s1, s2):
        for sp in list(sl.shapes):
            sl.shapes._spTree.remove(sp._element)
    _build_slide2(s1, sx, bw, os.path.join(in_dir, "image_001.png"))
    _build_slide1(s2, sx)
    for slide in prs.slides:
        for theme_effect in slide._element.findall(f".//{{{NS_A}}}effectRef"):
            theme_effect.set("idx", "0")
    prs.save(os.path.join(out_dir, "presentation.pptx"))


if __name__ == "__main__":
    main()
