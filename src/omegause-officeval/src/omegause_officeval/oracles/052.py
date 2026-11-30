#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic reference solver for OfficeVal task 052.

Template/layout ambiguities:
- Only a raster textbook figure (模型图.png) is supplied without a .pptx template; we use a
  standard 16:9 widescreen slide (33.867 x 19.05 cm) and preserve the figure's aspect ratio
  (clamped to 1.33-1.44 around 1.36) centered with equal horizontal and vertical margins.
- The three concentric orbital rings around the central hub are built from 6 open cubic-Bezier
  half-ellipse arcs (middle ring dashed), masked cleanly behind the central capsule.
"""

import math
import os
import struct
import sys
from lxml import etree
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.dml import MSO_LINE_DASH_STYLE
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_AUTO_SIZE, PP_ALIGN
from pptx.util import Emu, Pt

A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
ORANGE, ORANGE_LN, CAP_FILL, DEEP_ORANGE = "ED7D31", "D96B20", "FCE4B8", "B85C00"
WHITE, DARK, BLACK = "FFFFFF", "333333", "111111"


def cm(val):
    return Emu(int(round(val * 360000)))


def source_ratio(in_dir):
    path = os.path.join(in_dir, "模型图.png")
    if os.path.isfile(path):
        try:
            from PIL import Image

            with Image.open(path) as im:
                rgb = im.convert("RGB")
                w, h = rgb.size
                box = rgb.point(lambda v: 0 if v > 245 else 255).convert("L").getbbox()
                if box and (box[2] - box[0]) > w * 0.4 and (box[3] - box[1]) > h * 0.4:
                    return (box[2] - box[0]) / float(box[3] - box[1])
                return w / float(h)
        except Exception:
            with open(path, "rb") as fh:
                hdr = fh.read(24)
            if len(hdr) == 24 and hdr[:8] == b"\x89PNG\r\n\x1a\n":
                w, h = struct.unpack(">II", hdr[16:24])
                if h > 0:
                    return w / float(h)
    return 1.36


def add_box(slide, kind, x, y, w, h, fill=None, line=None, lpt=1.5, adjs=()):
    sp = slide.shapes.add_shape(
        kind, cm(x), cm(y), max(Emu(1), cm(w)), max(Emu(1), cm(h))
    )
    for i, val in enumerate(adjs):
        if i < len(sp.adjustments):
            sp.adjustments[i] = val
    if fill:
        sp.fill.solid()
        sp.fill.fore_color.rgb = RGBColor.from_string(fill)
    else:
        sp.fill.background()
    if line:
        sp.line.color.rgb = RGBColor.from_string(line)
        sp.line.width = Pt(lpt)
    else:
        sp.line.fill.background()
    return sp


def add_txt(slide, x, y, w, h, text, pt, color, bold=False, align=PP_ALIGN.CENTER):
    tb = slide.shapes.add_textbox(cm(x), cm(y), cm(w), cm(h))
    tf = tb.text_frame
    tf.word_wrap = False
    tf.auto_size = MSO_AUTO_SIZE.NONE
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = Emu(0)
    p = tf.paragraphs[0]
    p.alignment = align
    r = p.add_run()
    r.text, r.font.size, r.font.bold = text, Pt(int(pt)), bold
    r.font.color.rgb = RGBColor.from_string(color)
    r.font.name = "Microsoft YaHei"
    return tb


def add_ln(slide, x1, y1, x2, y2, color, pt=1.25, dashed=False, arrows=False):
    ex = cm(x2) if cm(x2) != cm(x1) else cm(x1) + Emu(1)
    ey = cm(y2) if cm(y2) != cm(y1) else cm(y1) + Emu(1)
    cxn = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, cm(x1), cm(y1), ex, ey)
    cxn.line.color.rgb = RGBColor.from_string(color)
    cxn.line.width = Pt(pt)
    if dashed:
        cxn.line.dash_style = MSO_LINE_DASH_STYLE.DASH
    if arrows:
        ln = cxn._element.find(".//{%s}ln" % A_NS)
        etree.SubElement(ln, "{%s}headEnd" % A_NS, type="triangle", w="med", len="med")
        etree.SubElement(ln, "{%s}tailEnd" % A_NS, type="triangle", w="med", len="med")
    return cxn


def add_div(slide, cx, y, length, color, dot_d=0.24):
    add_ln(slide, cx - length / 2.0, y, cx + length / 2.0, y, color, pt=1.25)
    add_box(
        slide,
        MSO_SHAPE.OVAL,
        cx - dot_d / 2.0,
        y - dot_d / 2.0,
        dot_d,
        dot_d,
        fill=color,
        line=color,
        lpt=0.5,
    )


def add_open_path(slide, x, y, w, h, cmds, color=ORANGE, pt=1.5, dashed=False):
    sp = add_box(slide, MSO_SHAPE.RECTANGLE, x, y, w, h, fill=None, line=color, lpt=pt)
    if dashed:
        sp.line.dash_style = MSO_LINE_DASH_STYLE.DASH
    W, H = int(cm(w)), int(cm(h))
    sp_pr = sp._element.find("{%s}spPr" % P_NS)
    cust = etree.Element("{%s}custGeom" % A_NS)
    for tag in ("avLst", "gdLst", "ahLst", "cxnLst"):
        etree.SubElement(cust, "{%s}%s" % (A_NS, tag))
    etree.SubElement(cust, "{%s}rect" % A_NS, l="0", t="0", r=str(W), b=str(H))
    path = etree.SubElement(
        etree.SubElement(cust, "{%s}pathLst" % A_NS),
        "{%s}path" % A_NS,
        w=str(W),
        h=str(H),
        fill="none",
    )
    for op, pts in cmds:
        el = etree.SubElement(path, "{%s}%s" % (A_NS, op))
        for px, py in pts:
            etree.SubElement(
                el, "{%s}pt" % A_NS, x=str(int(cm(px))), y=str(int(cm(py)))
            )
    sp_pr.replace(sp_pr.find("{%s}prstGeom" % A_NS), cust)


def main():
    in_dir = sys.argv[1] if len(sys.argv) > 1 else "/workspace/input"
    out_dir = sys.argv[2] if len(sys.argv) > 2 else "/workspace/output"
    os.makedirs(out_dir, exist_ok=True)

    prs = Presentation()
    pw, ph = 33.8667, 19.05
    prs.slide_width, prs.slide_height = cm(pw), cm(ph)
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    cx, cy = pw / 2.0, 9.425
    bbox_w = 17.75 * max(1.33, min(1.44, source_ratio(in_dir)))
    x_left, x_right = cx - bbox_w / 2.0, cx + bbox_w / 2.0

    # 1. Three concentric elliptical rings (6 open Bezier half-arcs) + central capsule
    k = 0.55228475
    for idx, (rx, ry) in enumerate(((6.0, 1.55), (6.9, 1.90), (7.8, 2.25))):
        lc = [
            ("moveTo", [(rx, 0)]),
            ("cubicBezTo", [(rx * (1 - k), 0), (0, ry * (1 - k)), (0, ry)]),
            ("cubicBezTo", [(0, ry * (1 + k)), (rx * (1 - k), 2 * ry), (rx, 2 * ry)]),
        ]
        rc = [
            ("moveTo", [(0, 0)]),
            ("cubicBezTo", [(rx * k, 0), (rx, ry * (1 - k)), (rx, ry)]),
            ("cubicBezTo", [(rx, ry * (1 + k)), (rx * k, 2 * ry), (0, 2 * ry)]),
        ]
        add_open_path(
            slide, cx - rx, cy - ry, rx, 2 * ry, lc, pt=1.5, dashed=(idx == 1)
        )
        add_open_path(slide, cx, cy - ry, rx, 2 * ry, rc, pt=1.5, dashed=(idx == 1))

    add_box(
        slide,
        MSO_SHAPE.ROUNDED_RECTANGLE,
        cx - 5.0,
        8.10,
        10.0,
        2.65,
        fill=CAP_FILL,
        line=ORANGE,
        lpt=2.0,
        adjs=(0.5,),
    )
    add_txt(slide, cx - 3.0, 8.28, 6.0, 0.85, "实施枢纽", 20, DEEP_ORANGE, bold=True)
    add_div(slide, cx, 9.35, 8.0, ORANGE)
    add_txt(slide, cx - 4.4, 9.55, 8.8, 0.75, "课程内容·技术平台·活动组织", 14, DARK)

    # 2. Upper arrow, lower arrow, and two central downward connectors
    add_box(
        slide,
        MSO_SHAPE.UP_ARROW,
        cx - 4.2,
        0.65,
        8.4,
        5.70,
        fill=ORANGE,
        line=ORANGE_LN,
        lpt=1.25,
        adjs=(0.76, 0.24),
    )
    add_txt(slide, cx - 2.2, 1.45, 4.4, 0.80, "目标层", 20, WHITE, bold=True)
    add_div(slide, cx, 2.42, 4.8, WHITE)
    for i, item in enumerate(
        ("核心素养导向", "阅读兴趣培养", "信息获取与表达", "校园文化共建")
    ):
        y0 = 2.60 + i * 0.90
        add_txt(slide, cx - 2.8, y0, 5.6, 0.60, item, 14, WHITE)
        if i < 3:
            add_ln(
                slide,
                cx - 2.1,
                y0 + 0.75,
                cx + 2.1,
                y0 + 0.75,
                WHITE,
                pt=1.0,
                dashed=True,
            )

    add_box(
        slide,
        MSO_SHAPE.DOWN_ARROW,
        cx - 4.2,
        12.15,
        8.4,
        5.40,
        fill=ORANGE,
        line=ORANGE_LN,
        lpt=1.25,
        adjs=(0.76, 0.22),
    )
    add_txt(slide, cx - 2.2, 12.30, 4.4, 0.80, "成效层", 20, WHITE, bold=True)
    add_div(slide, cx, 13.21, 4.8, WHITE)
    for i, item in enumerate(
        ("阅读习惯形成", "思维能力提升", "协作交流增强", "自主学习深化")
    ):
        y0 = 13.32 + i * 0.81
        add_txt(slide, cx - 2.8, y0, 5.6, 0.60, item, 14, WHITE)
        if i < 3:
            add_ln(
                slide,
                cx - 2.1,
                y0 + 0.71,
                cx + 2.1,
                y0 + 0.71,
                WHITE,
                pt=1.0,
                dashed=True,
            )

    for ay in (6.50, 11.15):
        add_box(
            slide,
            MSO_SHAPE.DOWN_ARROW,
            cx - 0.7,
            ay,
            1.4,
            0.90,
            fill=ORANGE,
            line=ORANGE_LN,
            lpt=1.0,
        )

    # 3. Four quadrant cards, vector icons, bent leader lines with dots, and dashed double-arrows
    cw, ch = 5.40, 4.40
    dx_r, dy_r = 7.8 * math.cos(math.radians(50)), 2.25 * math.sin(math.radians(50))
    cards_spec = [
        (
            x_left,
            3.40,
            "资源整合",
            ("图书资源", "社区支持", "数字素材"),
            (x_left + cw, 6.80),
            (11.25, 6.80),
            (cx - dx_r, cy - dy_r),
        ),
        (
            x_right - cw,
            3.40,
            "教学支持",
            ("分层任务", "情境引导", "跨学科融合"),
            (x_right - cw, 6.80),
            (pw - 11.25, 6.80),
            (cx + dx_r, cy - dy_r),
        ),
        (
            x_left,
            11.05,
            "活动设计",
            ("晨读打卡", "主题书展", "读书分享"),
            (x_left + cw, 12.05),
            (11.25, 12.05),
            (cx - dx_r, cy + dy_r),
        ),
        (
            x_right - cw,
            11.05,
            "评价反馈",
            ("过程记录", "成果展示", "数据改进"),
            (x_right - cw, 12.05),
            (pw - 11.25, 12.05),
            (cx + dx_r, cy + dy_r),
        ),
    ]
    for idx, (kx, ky, title, items, p0, p1, p2) in enumerate(cards_spec):
        add_box(
            slide,
            MSO_SHAPE.ROUNDED_RECTANGLE,
            kx,
            ky,
            cw,
            ch,
            fill=WHITE,
            line=ORANGE,
            lpt=1.75,
            adjs=(0.08,),
        )
        add_txt(
            slide, kx + 1.76, ky + 0.26, cw - 1.95, 0.86, title, 16, ORANGE, bold=True
        )
        add_div(slide, kx + cw / 2.0, ky + 1.55, 4.6, ORANGE, dot_d=0.22)
        for j, it in enumerate(items):
            add_txt(
                slide,
                kx + 0.95,
                ky + 1.87 + j * 0.72,
                3.5,
                0.65,
                it,
                13,
                DARK,
                align=PP_ALIGN.CENTER,
            )
        icx, icy = kx + 1.09, ky + 0.83
        add_box(
            slide,
            MSO_SHAPE.OVAL,
            icx - 0.75,
            icy - 0.75,
            1.50,
            1.50,
            fill=ORANGE,
            line=ORANGE_LN,
            lpt=0.75,
        )
        if idx == 0:
            add_box(
                slide,
                MSO_SHAPE.RECTANGLE,
                icx - 0.39,
                icy - 0.28,
                0.36,
                0.50,
                fill=WHITE,
            )
            add_box(
                slide,
                MSO_SHAPE.RECTANGLE,
                icx + 0.03,
                icy - 0.28,
                0.36,
                0.50,
                fill=WHITE,
            )
            add_box(
                slide,
                MSO_SHAPE.RECTANGLE,
                icx - 0.42,
                icy + 0.26,
                0.84,
                0.08,
                fill=WHITE,
            )
        elif idx == 1:
            add_box(
                slide, MSO_SHAPE.DIAMOND, icx - 0.46, icy - 0.32, 0.92, 0.44, fill=WHITE
            )
            add_box(
                slide,
                MSO_SHAPE.ROUNDED_RECTANGLE,
                icx - 0.25,
                icy + 0.08,
                0.50,
                0.22,
                fill=WHITE,
            )
            add_box(
                slide,
                MSO_SHAPE.RECTANGLE,
                icx + 0.38,
                icy - 0.10,
                0.07,
                0.36,
                fill=WHITE,
            )
        elif idx == 2:
            add_box(
                slide,
                MSO_SHAPE.ROUNDED_RECTANGLE,
                icx - 0.38,
                icy - 0.30,
                0.76,
                0.66,
                fill=None,
                line=WHITE,
                lpt=1.5,
            )
            add_box(
                slide,
                MSO_SHAPE.RECTANGLE,
                icx - 0.38,
                icy - 0.30,
                0.76,
                0.18,
                fill=WHITE,
            )
            add_box(
                slide,
                MSO_SHAPE.RECTANGLE,
                icx - 0.22,
                icy - 0.40,
                0.09,
                0.16,
                fill=WHITE,
            )
            add_box(
                slide,
                MSO_SHAPE.RECTANGLE,
                icx + 0.13,
                icy - 0.40,
                0.09,
                0.16,
                fill=WHITE,
            )
        else:
            for bx, bh in ((-0.32, 0.30), (-0.08, 0.46), (0.16, 0.62)):
                add_box(
                    slide,
                    MSO_SHAPE.RECTANGLE,
                    icx + bx,
                    icy + 0.28 - bh,
                    0.16,
                    bh,
                    fill=WHITE,
                )
            add_box(
                slide,
                MSO_SHAPE.RECTANGLE,
                icx - 0.40,
                icy + 0.30,
                0.80,
                0.08,
                fill=WHITE,
            )
        xs, ys = (p0[0], p1[0], p2[0]), (p0[1], p1[1], p2[1])
        xmin, ymin = min(xs), min(ys)
        cmds = [
            ("moveTo", [(p0[0] - xmin, p0[1] - ymin)]),
            ("lnTo", [(p1[0] - xmin, p1[1] - ymin)]),
            ("lnTo", [(p2[0] - xmin, p2[1] - ymin)]),
        ]
        add_open_path(slide, xmin, ymin, max(xs) - xmin, max(ys) - ymin, cmds, pt=1.25)
        add_box(
            slide,
            MSO_SHAPE.OVAL,
            p2[0] - 0.13,
            p2[1] - 0.13,
            0.26,
            0.26,
            fill=ORANGE,
            line=ORANGE_LN,
            lpt=0.5,
        )

    for hy in (4.60, 13.90):
        add_ln(
            slide,
            x_left + cw + 0.22,
            hy,
            13.50,
            hy,
            ORANGE,
            pt=1.25,
            dashed=True,
            arrows=True,
        )
        add_ln(
            slide,
            pw - 13.50,
            hy,
            x_right - cw - 0.22,
            hy,
            ORANGE,
            pt=1.25,
            dashed=True,
            arrows=True,
        )
    for vx in (x_left + cw / 2.0, x_right - cw / 2.0):
        add_ln(slide, vx, 8.05, vx, 10.80, ORANGE, pt=1.25, dashed=True, arrows=True)

    add_txt(
        slide,
        cx - 6.5,
        17.68,
        13.0,
        0.72,
        "图3-2 数字化校园阅读项目实施的三维协同模型",
        14,
        BLACK,
    )
    prs.save(os.path.join(out_dir, "数字化校园阅读项目实施的三维协同模型.pptx"))


if __name__ == "__main__":
    main()
