"""Rebuild the complaint process as editable PowerPoint shapes, text and symbols."""

import os
import sys
from lxml import etree
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.dml import MSO_LINE_DASH_STYLE
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Cm, Emu, Pt

FONT = "Microsoft YaHei"
C_DARK_BLUE, C_BLUE, C_TEAL, C_ORANGE = "1B4F8C", "1E88E5", "149B8E", "E67E22"
C_TEXT, C_WHITE = "262626", "FFFFFF"


def rgb(h):
    return RGBColor(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


ICONS = {
    "headset": "☎", "form": "▤", "tiers": "▂▄▆", "chat": "☏",
    "ucheck": "☑", "archive": "▤", "assign": "●", "search": "○",
    "plan": "▤", "gear": "○", "shield": "✓",
}


def symbol(shape, text, color, points):
    set_text(shape, [text], points, color, ins=(0, 0, 0, 0), wrap=False)
    run = shape.text_frame.paragraphs[0].runs[0]
    run.font.name = "Noto Sans CJK SC"
    run._r.get_or_add_rPr().find(qn("a:ea")).set("typeface", "Noto Sans CJK SC")


def outline_path(slide, color, x, y, width, height, points):
    builder = slide.shapes.build_freeform(*points[0], scale=(width / 100, height / 100))
    builder.add_line_segments(points[1:], close=True)
    outline = builder.convert_to_shape(x, y)
    outline.fill.background()
    style_line(outline, color, 1.2)


def add_symbol(slide, kind, color, x, y, width, height):
    if kind == "assign":
        outline_path(slide, color, x, y, width, height, (
            (19, 87), (20, 75), (25, 66), (36, 59), (50, 57),
            (64, 59), (75, 66), (80, 75), (81, 87),
        ))
    elif kind == "search":
        stroke = slide.shapes.add_connector(
            MSO_CONNECTOR.STRAIGHT, x + Emu(.62 * width), y + Emu(.62 * height),
            x + Emu(.90 * width), y + Emu(.89 * height),
        )
        style_line(stroke, color, 1.3)
    elif kind == "shield":
        outline_path(slide, color, x, y, width, height, (
            (50, 7), (64, 15), (85, 19), (83, 51), (75, 69),
            (62, 83), (50, 90), (38, 83), (25, 69), (17, 51), (15, 19), (36, 15),
        ))
    elif kind in {"gear", "archive"}:
        preset = MSO_SHAPE.GEAR_6 if kind == "gear" else MSO_SHAPE.FLOWCHART_DOCUMENT
        outline = slide.shapes.add_shape(preset, x + Emu(.1 * width), y + Emu(.08 * height),
                                         Emu(.8 * width), Emu(.84 * height))
        outline.fill.background()
        style_line(outline, color, 1.2)
    shape = slide.shapes.add_textbox(x, y, width, height)
    shape.name = f"{kind.capitalize()} icon"
    points = {"tiers": 8.5, "assign": 11, "gear": 8.5, "shield": 11, "archive": 11}.get(kind, 21)
    symbol(shape, ICONS[kind], color, points)
    if kind in {"assign", "search"}:
        shape.text_frame.vertical_anchor = MSO_ANCHOR.TOP
    return shape


def set_text(
    sh,
    lines,
    sz,
    col=C_TEXT,
    bold=False,
    algn=PP_ALIGN.CENTER,
    anchor=MSO_ANCHOR.MIDDLE,
    ins=(0.15, 0.15, 0.10, 0.10),
    wrap=True,
):
    tf = sh.text_frame
    tf.clear()
    tf.word_wrap = wrap
    tf.vertical_anchor = anchor
    tf.margin_left, tf.margin_right, tf.margin_top, tf.margin_bottom = (
        Cm(v) for v in ins
    )
    for i, item in enumerate(lines):
        txt, pcol, pbold = item if isinstance(item, tuple) else (item, col, bold)
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = algn
        r = p.add_run()
        r.text = txt
        r.font.size = Pt(sz)
        r.font.bold = pbold
        r.font.color.rgb = rgb(pcol)
        r.font.name = FONT
        la = r._r.get_or_add_rPr().find(qn("a:latin"))
        if la is not None:
            la.addnext(etree.Element(qn("a:ea"), typeface=FONT))


def style_line(sh, col, pt=2.0, arrow=False, dashed=False):
    sh.line.color.rgb = rgb(col)
    sh.line.width = Pt(pt)
    if dashed:
        sh.line.dash_style = MSO_LINE_DASH_STYLE.DASH
    if arrow:
        etree.SubElement(sh.line._get_or_add_ln(), qn("a:tailEnd"), type="triangle")


def build_flowchart(in_dir, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    source = os.path.join(in_dir, "客户投诉闭环处理流程 (2).png")
    if not os.path.isfile(source):
        raise FileNotFoundError(source)
    prs = Presentation()
    prs.slide_width, prs.slide_height = Emu(12192000), Emu(6858000)
    sld = prs.slides.add_slide(prs.slide_layouts[6])

    tb = sld.shapes.add_textbox(Cm(5.9333), Cm(0.65), Cm(22.0), Cm(2.05))
    set_text(tb, ["客户投诉闭环处理流程"], 48, C_DARK_BLUE, bold=True, wrap=False)

    style_line(
        sld.shapes.add_connector(
            MSO_CONNECTOR.STRAIGHT, Cm(9.4333), Cm(3.15), Cm(15.4333), Cm(3.15)
        ),
        C_BLUE,
        2.0,
    )
    style_line(
        sld.shapes.add_connector(
            MSO_CONNECTOR.STRAIGHT, Cm(18.4333), Cm(3.15), Cm(24.4333), Cm(3.15)
        ),
        C_TEAL,
        2.0,
    )
    for i, dc in enumerate((C_DARK_BLUE, C_BLUE, C_ORANGE, C_TEAL)):
        dot = sld.shapes.add_shape(
            MSO_SHAPE.OVAL, Cm(16.0333 + i * 0.60 - 0.14), Cm(3.01), Cm(0.28), Cm(0.28)
        )
        dot.fill.solid()
        dot.fill.fore_color.rgb = rgb(dc)
        dot.line.fill.background()

    up_cfg = [
        ("接收投诉", C_BLUE, "headset", False),
        ("信息登记", C_BLUE, "form", False),
        ("问题分级", C_BLUE, "tiers", False),
        ("是否重大\n问题？", C_TEAL, "qmark", True),
        ("客服处理", C_TEAL, "chat", False),
        ("客户确认", C_TEAL, "ucheck", False),
        ("结案归档", C_TEAL, "archive", False),
    ]
    up_boxes, x = [], 0.68
    for txt, col, ico, is_d in up_cfg:
        w, h = (4.60, 3.60) if is_d else (3.65, 2.55)
        t = 6.20 - h / 2.0
        sh = sld.shapes.add_shape(
            MSO_SHAPE.DIAMOND if is_d else MSO_SHAPE.ROUNDED_RECTANGLE,
            Cm(x),
            Cm(t),
            Cm(w),
            Cm(h),
        )
        sh.fill.solid()
        sh.fill.fore_color.rgb = rgb(C_WHITE)
        style_line(sh, col, 2.0)
        if is_d:
            bd = sld.shapes.add_shape(
                MSO_SHAPE.OVAL, Cm(x + w / 2.0 - 0.34), Cm(t + 0.50), Cm(0.68), Cm(0.68)
            )
            bd.fill.solid()
            bd.fill.fore_color.rgb = rgb("E8F8F5")
            bd.line.fill.background()
            symbol(bd, "？", col, 13)
            ring = sld.shapes.add_textbox(Cm(x + w / 2.0 - 0.42), Cm(t + 0.42), Cm(0.84), Cm(0.84))
            ring.name = "Question badge outline"
            symbol(ring, "○", col, 22)
            label = sld.shapes.add_textbox(
                Cm(x + w / 2 - 1.38), Cm(t + 1.18), Cm(2.76), Cm(1.27)
            )
            set_text(label, txt.split("\n"), 17, C_TEXT, ins=(0, 0, 0, 0), wrap=False)
        else:
            sh.adjustments[0] = 0.15
            add_symbol(
                sld,
                ico,
                col,
                Cm(x + w / 2.0 - 0.475),
                Cm(t + 0.33),
                Cm(0.95),
                Cm(0.95),
            )
            set_text(
                sh,
                [txt],
                17,
                C_TEXT,
                anchor=MSO_ANCHOR.TOP,
                ins=(0.15, 0.15, 1.50, 0.10),
            )
        up_boxes.append((x, t, w, h, col))
        x += w + 1.0011

    lo_cfg = [
        ("指派专员", "assign", False),
        ("原因分析", "search", False),
        ("制定整改\n方案", "plan", False),
        ("执行整改", "gear", False),
        ("质量复核", "shield", False),
        ("复核通过？", "check", True),
    ]
    lo_boxes, x = [], 7.9933
    for txt, ico, is_d in lo_cfg:
        w, h = (4.20, 3.50) if is_d else (3.00, 3.30)
        t = 12.10 - h / 2.0
        sh = sld.shapes.add_shape(
            MSO_SHAPE.DIAMOND if is_d else MSO_SHAPE.ROUNDED_RECTANGLE,
            Cm(x),
            Cm(t),
            Cm(w),
            Cm(h),
        )
        sh.fill.solid()
        sh.fill.fore_color.rgb = rgb(C_WHITE)
        style_line(sh, C_ORANGE, 2.0)
        if is_d:
            bd = sld.shapes.add_shape(
                MSO_SHAPE.OVAL, Cm(x + w / 2.0 - 0.34), Cm(t + 0.72), Cm(0.68), Cm(0.68)
            )
            bd.fill.solid()
            bd.fill.fore_color.rgb = rgb("FEF5E7")
            style_line(bd, C_ORANGE, 1.75)
            symbol(bd, "✓", C_ORANGE, 15)
            label = sld.shapes.add_textbox(
                Cm(x + w / 2 - 1.43), Cm(t + 1.39), Cm(2.86), Cm(0.76)
            )
            set_text(label, [txt], 17, C_TEXT, ins=(0, 0, 0, 0), wrap=False)
        else:
            sh.adjustments[0] = 0.15
            two = "\n" in txt
            add_symbol(
                sld,
                ico,
                C_ORANGE,
                Cm(x + w / 2.0 - 0.50),
                Cm(t + (0.38 if two else 0.65)),
                Cm(1.0),
                Cm(1.0),
            )
            set_text(
                sh,
                txt.split("\n"),
                17,
                C_TEXT,
                anchor=MSO_ANCHOR.TOP,
                ins=(0.15, 0.15, 1.58 if two else 1.93, 0.10),
            )
        lo_boxes.append((x, t, w, h, C_ORANGE))
        x += w + 0.72

    for row, pad, ym in ((up_boxes, 0.14, 6.20), (lo_boxes, 0.10, 12.10)):
        for i in range(len(row) - 1):
            a, b = row[i], row[i + 1]
            style_line(
                sld.shapes.add_connector(
                    MSO_CONNECTOR.STRAIGHT,
                    Cm(a[0] + a[2] + pad),
                    Cm(ym),
                    Cm(b[0] - pad),
                    Cm(ym),
                ),
                a[4],
                2.0,
                arrow=True,
            )

    style_line(
        sld.shapes.add_connector(
            MSO_CONNECTOR.STRAIGHT, Cm(16.9333), Cm(8.12), Cm(16.9333), Cm(10.33)
        ),
        C_TEAL,
        2.0,
        arrow=True,
    )
    cs = sld.shapes.add_connector(
        MSO_CONNECTOR.ELBOW, Cm(30.88), Cm(12.10), Cm(31.3617), Cm(7.60)
    )
    cs._element.spPr.find(qn("a:prstGeom")).set("prst", "bentConnector2")
    style_line(cs, C_ORANGE, 2.0, arrow=True)

    cd = sld.shapes.add_connector(MSO_CONNECTOR.ELBOW, Cm(0), Cm(0), Cm(1), Cm(1))
    cd.left, cd.top, cd.width, cd.height, cd.rotation = (
        Cm(24.5733),
        Cm(9.93),
        Cm(0.20),
        Cm(8.04),
        90.0,
    )
    xf = cd._element.spPr.find(qn("a:xfrm"))
    xf.attrib.pop("flipH", None)
    xf.attrib.pop("flipV", None)
    av = cd._element.spPr.find(qn("a:prstGeom")).find(qn("a:avLst"))
    etree.SubElement(av, qn("a:gd"), name="adj1", fmla="val 750000")
    style_line(cd, C_ORANGE, 2.0, arrow=True, dashed=True)

    for lx, ly, lw, mt, mc in (
        (18.90, 4.15, 1.10, "否", C_TEAL),
        (17.15, 8.70, 1.10, "是", C_TEAL),
        (30.05, 9.75, 1.10, "是", C_ORANGE),
        (28.95, 14.05, 1.10, "否", C_ORANGE),
        (23.60, 14.35, 1.80, "返工", C_ORANGE),
    ):
        set_text(
            sld.shapes.add_textbox(Cm(lx), Cm(ly), Cm(lw), Cm(0.90)),
            [mt],
            20,
            mc,
            bold=True,
            ins=(0, 0, 0, 0),
            wrap=False,
        )

    leg = sld.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE, Cm(0.68), Cm(14.10), Cm(6.20), Cm(4.30)
    )
    leg.adjustments[0] = 0.12
    leg.fill.solid()
    leg.fill.fore_color.rgb = rgb("F8FBFF")
    style_line(leg, C_BLUE, 1.75)
    lc = sld.shapes.add_shape(MSO_SHAPE.OVAL, Cm(1.05), Cm(15.35), Cm(1.80), Cm(1.80))
    lc.fill.solid()
    lc.fill.fore_color.rgb = rgb("E3F2FD")
    style_line(lc, C_BLUE, 1.5)
    symbol(lc, "▤", C_DARK_BLUE, 28)
    ltb = sld.shapes.add_textbox(Cm(3.05), Cm(14.35), Cm(3.55), Cm(3.80))
    set_text(
        ltb,
        [
            ("相关记录：", C_BLUE, True),
            ("• 沟通记录", C_TEXT, False),
            ("• 证据材料", C_TEXT, False),
            ("• 处理报告", C_TEXT, False),
        ],
        17,
        algn=PP_ALIGN.LEFT,
        ins=(0.10, 0.10, 0.10, 0.10),
    )

    for effect in sld._element.xpath(".//a:effectRef"):
        effect.set("idx", "0")
    prs.save(os.path.join(out_dir, "客户投诉闭环处理流程.pptx"))


if __name__ == "__main__":
    in_p = sys.argv[1] if len(sys.argv) > 1 else "/workspace/input"
    out_p = sys.argv[2] if len(sys.argv) > 2 else "/workspace/output"
    build_flowchart(in_p, out_p)
