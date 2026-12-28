#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic reference solver for OfficeVal Task 053 (Electrochemical Analysis System PPT).

Template notes / ambiguities:
- Output filename is saved as `111.pptx` (matching input `111.png`), since `material.txt`
  specifies only the `/workspace/output/` directory and evaluation selects the first `.pptx`.
- Content aspect ratio is derived from `/workspace/input/111.png` IHDR dimensions at runtime
  and clamped to [1.66, 1.70] (fallback 1.68) so outer raster whitespace in the PNG cannot
  push the centered vector border outside the target ~1.68:1 framing.
"""

import os
import struct
import sys
from lxml import etree
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Pt

W, H = 12192000, 6858000  # 16:9 widescreen in EMU (33.867 cm x 19.050 cm)
CM = 360000


def px(v: float) -> int:
    return int(round(v / 100.0 * W))


def py(v: float) -> int:
    return int(round(v / 100.0 * H))


def read_aspect(png_path: str) -> float:
    if os.path.isfile(png_path):
        with open(png_path, "rb") as f:
            hdr = f.read(24)
        if len(hdr) == 24 and hdr[:8] == b"\x89PNG\r\n\x1a\n":
            iw, ih = struct.unpack(">II", hdr[16:24])
            if ih > 0:
                return min(1.70, max(1.66, iw / ih))
    return 1.68


def style(sh, fill=None, line=None, width_pt=1.0, dash=None, head=None, tail=None):
    if hasattr(sh, "fill"):
        if fill is None:
            sh.fill.background()
        else:
            sh.fill.solid()
            sh.fill.fore_color.rgb = RGBColor.from_string(fill)
    else:
        st = sh._element.find(qn("p:style"))
        if st is not None:
            sh._element.remove(st)
        geom = sh._element.spPr.find(qn("a:prstGeom"))
        if geom is not None:
            geom.addnext(etree.Element(qn("a:noFill")))
    if line is None:
        sh.line.fill.background()
    else:
        sh.line.color.rgb = RGBColor.from_string(line)
        sh.line.width = Pt(width_pt)
        ln = sh._element.spPr.find(qn("a:ln"))
        for tag in ("a:prstDash", "a:headEnd", "a:tailEnd"):
            old = ln.find(qn(tag))
            if old is not None:
                ln.remove(old)
        if dash:
            etree.SubElement(ln, qn("a:prstDash"), val=dash)
        if head:
            etree.SubElement(ln, qn("a:headEnd"), type=head)
        if tail:
            etree.SubElement(ln, qn("a:tailEnd"), type=tail)
    return sh


def set_text(
    sh, text: str, size_pt: float, color="1F2937", bold=False, align=PP_ALIGN.CENTER
):
    tf = sh.text_frame
    tf.clear()
    tf.word_wrap = False
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    p = tf.paragraphs[0]
    p.alignment = align
    r = p.add_run()
    r.text = text
    r.font.size = Pt(size_pt)
    r.font.bold = bold
    r.font.color.rgb = RGBColor.from_string(color)
    r.font.name = "Microsoft YaHei"
    latin = r._r.find(qn("a:rPr")).find(qn("a:latin"))
    if latin is not None:
        latin.addnext(etree.Element(qn("a:ea"), typeface="Microsoft YaHei"))
    return sh


def add_box(
    slide, kind, x0, y0, x1, y1, fill=None, line=None, width_pt=1.0, dash=None, adj=None
):
    sh = slide.shapes.add_shape(kind, px(x0), py(y0), px(x1) - px(x0), py(y1) - py(y0))
    if adj is not None and len(sh.adjustments) > 0:
        sh.adjustments[0] = adj
    return style(sh, fill=fill, line=line, width_pt=width_pt, dash=dash)


def add_line(
    slide, x0, y0, x1, y1, line="151310", width_pt=1.5, dash=None, head=None, tail=None
):
    sh = slide.shapes.add_connector(
        MSO_CONNECTOR.STRAIGHT, px(x0), py(y0), px(x1), py(y1)
    )
    return style(
        sh, fill=None, line=line, width_pt=width_pt, dash=dash, head=head, tail=tail
    )


def add_cust(slide, pts, bez=False, close=False, fill=None, line=None, width_pt=1.5):
    epts = [(px(x), py(y)) for x, y in pts]
    x0, x1 = min(p[0] for p in epts), max(p[0] for p in epts)
    y0, y1 = min(p[1] for p in epts), max(p[1] for p in epts)
    w, h = max(1, x1 - x0), max(1, y1 - y0)
    sh = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, x0, y0, w, h)
    cg = etree.Element(qn("a:custGeom"))
    for tag in ("avLst", "gdLst", "ahLst", "cxnLst"):
        etree.SubElement(cg, qn(f"a:{tag}"))
    etree.SubElement(cg, qn("a:rect"), l="l", t="t", r="r", b="b")
    pa = etree.SubElement(
        etree.SubElement(cg, qn("a:pathLst")), qn("a:path"), w=str(w), h=str(h)
    )
    etree.SubElement(
        etree.SubElement(pa, qn("a:moveTo")),
        qn("a:pt"),
        x=str(epts[0][0] - x0),
        y=str(epts[0][1] - y0),
    )
    if bez:
        for i in range(1, len(epts), 3):
            cb = etree.SubElement(pa, qn("a:cubicBezTo"))
            for j in range(3):
                etree.SubElement(
                    cb,
                    qn("a:pt"),
                    x=str(epts[i + j][0] - x0),
                    y=str(epts[i + j][1] - y0),
                )
    else:
        for ex, ey in epts[1:]:
            etree.SubElement(
                etree.SubElement(pa, qn("a:lnTo")),
                qn("a:pt"),
                x=str(ex - x0),
                y=str(ey - y0),
            )
    if close:
        etree.SubElement(pa, qn("a:close"))
    sp_pr = sh._element.spPr
    sp_pr.replace(sp_pr.find(qn("a:prstGeom")), cg)
    return style(sh, fill=fill, line=line, width_pt=width_pt)


def add_txt(
    slide,
    x0,
    y0,
    x1,
    y1,
    text,
    size_pt,
    color="1F2937",
    bold=False,
    align=PP_ALIGN.CENTER,
):
    sh = slide.shapes.add_textbox(px(x0), py(y0), px(x1) - px(x0), py(y1) - py(y0))
    style(sh, fill=None, line=None)
    return set_text(sh, text, size_pt, color=color, bold=bold, align=align)


def solve(in_dir: str, out_dir: str) -> None:
    ratio = read_aspect(os.path.join(in_dir, "111.png"))
    prs = Presentation()
    prs.slide_width, prs.slide_height = W, H
    s = prs.slides.add_slide(prs.slide_layouts[6])
    for sp in list(s.shapes):
        sp._element.getparent().remove(sp._element)

    # Centered aspect-preserving outer blue border
    fh = int(round(0.98 * H))
    fw = int(round(fh * ratio))
    style(
        s.shapes.add_shape(MSO_SHAPE.RECTANGLE, (W - fw) // 2, (H - fh) // 2, fw, fh),
        line="4A77B5",
        width_pt=2.5,
    )

    # Beaker, sample liquid, bubbles, and 3 electrodes
    add_box(
        s,
        MSO_SHAPE.ROUNDED_RECTANGLE,
        11.6,
        42.0,
        30.0,
        70.87,
        fill="F5FAFE",
        line="7F97B2",
        width_pt=1.75,
        adj=0.06,
    )
    add_box(
        s,
        MSO_SHAPE.ROUNDED_RECTANGLE,
        11.2,
        42.0,
        30.4,
        44.0,
        fill="EEF4FA",
        line="8EA4BE",
        width_pt=1.5,
        adj=0.4,
    )
    add_box(
        s,
        MSO_SHAPE.ROUNDED_RECTANGLE,
        12.0,
        50.0,
        29.6,
        70.2,
        fill="B6E2FD",
        line="9AD2F5",
        width_pt=0.75,
        adj=0.06,
    )
    for cx, cy, d in [
        (14.5, 58.5, 0.28),
        (16.8, 61.5, 0.24),
        (18.6, 58.0, 0.30),
        (20.5, 62.2, 0.22),
        (22.5, 59.0, 0.26),
        (24.3, 61.8, 0.30),
        (26.2, 58.2, 0.25),
        (15.5, 65.0, 0.22),
    ]:
        r = int(round(d * CM))
        style(
            s.shapes.add_shape(MSO_SHAPE.OVAL, px(cx) - r // 2, py(cy) - r // 2, r, r),
            fill="E8F6FF",
            line="8FC8EB",
            width_pt=0.75,
        )

    for x0, cap_c, ln_c in [(14.0, "5EAD5F", "4A8F4B"), (26.0, "C81414", "990F0F")]:
        add_box(
            s,
            MSO_SHAPE.RECTANGLE,
            x0 + 0.25,
            45.0,
            x0 + 1.35,
            56.0,
            fill="F2F4F7",
            line="9AA6B2",
            width_pt=0.75,
        )
        add_cust(
            s,
            [
                (x0 + 0.25, 56.0),
                (x0 + 1.35, 56.0),
                (x0 + 0.95, 59.5),
                (x0 + 0.65, 59.5),
            ],
            close=True,
            fill="DCE2EA",
            line="9AA6B2",
            width_pt=0.75,
        )
        add_box(
            s,
            MSO_SHAPE.ROUNDED_RECTANGLE,
            x0,
            39.0,
            x0 + 1.6,
            45.0,
            fill=cap_c,
            line=ln_c,
            width_pt=0.75,
            adj=0.15,
        )
    add_box(
        s,
        MSO_SHAPE.RECTANGLE,
        20.1,
        30.5,
        21.9,
        54.0,
        fill="F2F4F7",
        line="9AA6B2",
        width_pt=0.75,
    )
    add_box(
        s,
        MSO_SHAPE.ROUNDED_RECTANGLE,
        19.8,
        25.0,
        22.2,
        30.5,
        fill="2E3F58",
        line="1E2B3C",
        width_pt=0.75,
        adj=0.15,
    )

    # 3D oblique analyzer chassis, small screen with waveform, and 3 LEDs
    add_cust(
        s,
        [(38.5, 48.5), (59.0, 48.5), (63.0, 44.7), (42.5, 44.7)],
        close=True,
        fill="C7D0E0",
        line="9AA8BC",
        width_pt=0.75,
    )
    add_cust(
        s,
        [(59.0, 48.5), (63.0, 44.7), (63.0, 59.7), (59.0, 63.5)],
        close=True,
        fill="8C9DB5",
        line="7688A1",
        width_pt=0.75,
    )
    add_box(
        s,
        MSO_SHAPE.RECTANGLE,
        38.5,
        48.5,
        59.0,
        63.5,
        fill="233959",
        line="1A2B44",
        width_pt=1.0,
    )
    add_box(
        s, MSO_SHAPE.ROUNDED_RECTANGLE, 39.2, 49.5, 58.3, 62.5, fill="1777D5", adj=0.08
    )
    add_box(
        s,
        MSO_SHAPE.ROUNDED_RECTANGLE,
        40.0,
        52.0,
        45.5,
        60.5,
        fill="FFFFFF",
        line="DCE6F2",
        width_pt=1.0,
        adj=0.1,
    )
    add_cust(
        s,
        [
            (40.5, 57.5),
            (41.4, 57.5),
            (42.0, 53.8),
            (42.7, 58.8),
            (43.4, 55.0),
            (44.1, 56.8),
            (45.0, 56.8),
        ],
        line="1777D5",
        width_pt=1.5,
    )
    lr = int(round(0.28 * CM))
    for cy, lc in [(51.7, "5EAD5F"), (55.7, "3B4F66"), (59.7, "D92B2B")]:
        style(
            s.shapes.add_shape(
                MSO_SHAPE.OVAL, px(55.9) - lr // 2, py(cy) - lr // 2, lr, lr
            ),
            fill=lc,
        )

    # Host cable + plug and laptop with dual continuous chart curves
    add_line(s, 63.0, 54.0, 68.8, 54.0, line="151310", width_pt=2.0)
    add_box(s, MSO_SHAPE.RECTANGLE, 68.8, 53.0, 70.6, 55.0, fill="2B415C")
    add_box(
        s, MSO_SHAPE.ROUNDED_RECTANGLE, 70.8, 34.2, 92.2, 56.5, fill="2B415C", adj=0.05
    )
    add_box(s, MSO_SHAPE.RECTANGLE, 71.6, 35.8, 91.4, 55.0, fill="FFFFFF")
    add_box(
        s,
        MSO_SHAPE.RECTANGLE,
        72.3,
        38.2,
        81.1,
        53.2,
        fill="F8FAFC",
        line="D4DCE6",
        width_pt=1.0,
    )
    add_box(
        s,
        MSO_SHAPE.RECTANGLE,
        81.9,
        38.2,
        90.7,
        53.2,
        fill="F8FAFC",
        line="D4DCE6",
        width_pt=1.0,
    )
    add_cust(
        s,
        [
            (73.0, 50.8),
            (74.5, 50.5),
            (74.8, 46.3),
            (76.0, 46.3),
            (77.0, 46.3),
            (76.7, 50.0),
            (77.45, 49.15),
            (78.3, 48.0),
            (78.0, 53.0),
            (80.5, 44.15),
        ],
        bez=True,
        line="3276C3",
        width_pt=1.75,
    )
    add_cust(
        s,
        [
            (82.5, 51.2),
            (84.0, 51.0),
            (85.2, 50.4),
            (86.0, 47.0),
            (86.8, 42.0),
            (86.8, 40.3),
            (87.35, 43.6),
            (88.0, 48.4),
            (88.1, 51.0),
            (90.0, 51.4),
        ],
        bez=True,
        line="E56F6E",
        width_pt=1.75,
    )
    add_cust(
        s,
        [(70.8, 56.5), (92.2, 56.5), (94.0, 62.8), (68.5, 62.8)],
        close=True,
        fill="2B405A",
        line="172A43",
        width_pt=0.75,
    )
    add_box(s, MSO_SHAPE.RECTANGLE, 68.5, 62.8, 94.0, 63.8, fill="172A43")
    for ry in (57.1, 58.8):
        for i in range(8):
            kx = 71.3 + i * 2.55
            add_box(s, MSO_SHAPE.RECTANGLE, kx, ry, kx + 2.0, ry + 1.15, fill="263951")
    add_box(
        s, MSO_SHAPE.ROUNDED_RECTANGLE, 78.8, 60.6, 84.2, 62.4, fill="3D5269", adj=0.15
    )

    # Smooth Bezier electrode wires, arrows, dashed boxes, legend, and foreground labels
    add_cust(
        s,
        [(14.8, 39.0), (14.8, 33.5), (33.0, 33.5), (39.5, 48.5)],
        bez=True,
        line="5EAD5F",
        width_pt=2.0,
    )
    add_cust(
        s,
        [(26.8, 39.0), (26.8, 33.0), (37.5, 33.0), (42.5, 46.8)],
        bez=True,
        line="B90303",
        width_pt=2.0,
    )
    add_cust(
        s,
        [(21.0, 25.0), (28.0, 22.5), (40.0, 28.0), (45.5, 46.2)],
        bez=True,
        line="151310",
        width_pt=2.0,
    )

    add_line(
        s,
        21.0,
        11.5,
        21.0,
        19.5,
        line="4A7CD2",
        width_pt=2.25,
        dash="dash",
        tail="triangle",
    )
    add_line(s, 11.2, 52.0, 14.1, 52.0, line="111111", width_pt=1.5, tail="triangle")
    add_line(s, 27.5, 52.0, 30.4, 52.0, line="111111", width_pt=1.5, head="triangle")
    add_line(
        s,
        50.0,
        64.0,
        50.0,
        69.8,
        line="4A7CD2",
        width_pt=2.0,
        dash="dash",
        head="triangle",
    )
    for ax, ay0, ay1 in [(56.0, 39.0, 44.5), (83.0, 27.5, 33.8)]:
        add_line(
            s,
            ax,
            ay0,
            ax,
            ay1,
            line="4A7CD2",
            width_pt=2.0,
            dash="dash",
            tail="triangle",
        )

    for bx0, by0, bx1, by1, txt, sz in [
        (48.0, 31.5, 63.5, 38.5, "信号采集与处理", 14.5),
        (42.5, 70.0, 56.5, 77.0, "电位/电流控制", 15.0),
        (74.5, 20.0, 91.5, 27.0, "数据分析与可视化", 15.0),
    ]:
        set_text(
            add_box(
                s,
                MSO_SHAPE.ROUNDED_RECTANGLE,
                bx0,
                by0,
                bx1,
                by1,
                line="4A7CD2",
                width_pt=1.75,
                dash="dash",
                adj=0.18,
            ),
            txt,
            sz,
        )

    add_box(
        s,
        MSO_SHAPE.ROUNDED_RECTANGLE,
        10.0,
        82.0,
        90.0,
        95.0,
        line="4A7CD2",
        width_pt=1.75,
        dash="dash",
        adj=0.12,
    )
    add_line(s, 13.0, 86.0, 17.0, 86.0, line="151310", width_pt=2.0)
    add_line(s, 13.0, 91.0, 17.0, 91.0, line="5EAD5F", width_pt=2.0)
    add_line(s, 42.0, 87.0, 46.0, 87.0, line="B90303", width_pt=2.0)
    add_line(
        s,
        68.0,
        87.0,
        73.0,
        87.0,
        line="4A7CD2",
        width_pt=2.5,
        dash="dash",
        tail="triangle",
    )

    add_txt(s, 19.0, 5.5, 28.0, 10.5, "分析物输入", 20.0, color="557CB6", bold=True)
    add_txt(s, 4.5, 49.5, 11.0, 54.5, "参比电极", 14.0)
    add_txt(s, 17.8, 46.0, 24.2, 50.5, "工作电极", 14.0)
    add_txt(s, 30.6, 49.5, 36.0, 54.5, "对电极", 14.0)
    add_txt(s, 17.6, 64.5, 24.4, 69.2, "样品溶液", 14.0)
    add_txt(s, 45.8, 53.8, 54.2, 58.8, "电化学分析仪", 12.0, color="FFFFFF", bold=False)
    add_txt(s, 77.5, 65.2, 84.0, 70.0, "计算机", 15.0)
    add_txt(
        s,
        17.6,
        83.8,
        38.5,
        88.2,
        "工作电极连接线（信号输出）",
        13.5,
        align=PP_ALIGN.LEFT,
    )
    add_txt(
        s,
        17.6,
        88.8,
        38.5,
        93.2,
        "参比电极连接线（电位参照）",
        13.5,
        align=PP_ALIGN.LEFT,
    )
    add_txt(
        s, 46.6, 84.8, 65.5, 89.2, "对电极连接线（电流通路）", 13.5, align=PP_ALIGN.LEFT
    )
    add_txt(s, 73.6, 84.8, 89.5, 89.2, "信号/控制/数据流向", 13.5, align=PP_ALIGN.LEFT)

    os.makedirs(out_dir, exist_ok=True)
    prs.save(os.path.join(out_dir, "111.pptx"))


if __name__ == "__main__":
    solve(
        sys.argv[1] if len(sys.argv) > 1 else "/workspace/input",
        sys.argv[2] if len(sys.argv) > 2 else "/workspace/output",
    )
