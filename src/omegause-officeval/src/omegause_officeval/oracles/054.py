"""Rebuild the wastewater treatment diagram with editable shapes, text and vector icons."""

import os
import struct
import sys
from PIL import Image
from lxml import etree
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.dml import MSO_LINE_DASH_STYLE
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.oxml.ns import qn
from pptx.util import Emu, Pt

EMU_CM = 360000
cm = lambda v: int(round(v * EMU_CM))


def add_run(p, text, sz, color, bold=False):
    r = p.add_run()
    r.text = text
    r.font.size, r.font.bold, r.font.name = Pt(sz), bold, "宋体"
    r.font.color.rgb = RGBColor.from_string(color)
    rPr = r._r.get_or_add_rPr()
    rPr.set("lang", "zh-CN")
    ea = etree.Element(qn("a:ea"), typeface="宋体")
    la = rPr.find(qn("a:latin"))
    la.addnext(ea) if la is not None else rPr.append(ea)


def style_sp(sp, fill_hex=None, line_hex=None, adj=None):
    style = sp._element.find(qn("p:style"))
    if style is not None:
        effect = style.find(qn("a:effectRef"))
        if effect is not None:
            effect.set("idx", "0")
    if fill_hex:
        sp.fill.solid()
        sp.fill.fore_color.rgb = RGBColor.from_string(fill_hex)
    else:
        sp.fill.background()
    if line_hex:
        sp.line.color.rgb = RGBColor.from_string(line_hex)
        sp.line.width = Emu(9525)
    else:
        sp.line.fill.background()
    if adj is not None and len(sp.adjustments) > 0:
        sp.adjustments[0] = adj


def set_body(sp, ins=(0.05, 0.04, 0.05, 0.04), vert=None, wrap="square", anchor=MSO_ANCHOR.MIDDLE):
    tf = sp.text_frame
    tf.clear()
    tf.vertical_anchor = anchor
    tf.margin_left, tf.margin_top, tf.margin_right, tf.margin_bottom = (cm(v) for v in ins)
    bp = sp._element.txBody.find(qn("a:bodyPr"))
    bp.set("wrap", wrap)
    if vert:
        bp.set("vert", vert)
    return tf


def add_line(g, x1, y1, x2, y2, color, dash=False, head=False, tail=False):
    c = g.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, cm(x1), cm(y1), cm(x2), cm(y2))
    c.line.color.rgb = RGBColor.from_string(color)
    c.line.width = Emu(9525)
    if dash:
        c.line.dash_style = MSO_LINE_DASH_STYLE.DASH
    ln = c._element.spPr.find(qn("a:ln"))
    if head:
        ln.append(etree.Element(qn("a:headEnd"), type="triangle", w="med", len="med"))
    if tail:
        ln.append(etree.Element(qn("a:tailEnd"), type="triangle", w="sm", len="sm"))


def add_icon(group, x, y, height, original, crop, color):
    # Trace ink from the source icon into a single editable PowerPoint freeform.
    left, top, right, bottom = crop
    icon = original.crop((left, top, right, bottom))
    scale = cm(height) / icon.height
    path = group.shapes.build_freeform(scale=scale)
    for row in range(icon.height):
        start = None
        for col in range(icon.width + 1):
            ink = False
            if col < icon.width:
                red, green, blue = icon.getpixel((col, row))
                ink = red < 155 and max(green, blue) - red > 20
            if ink and start is None:
                start = col
            if not ink and start is not None:
                path.move_to(start, row)
                path.add_line_segments([(col, row), (col, row+1), (start, row+1)], close=True)
                start = None
    icon_shape = path.convert_to_shape(cm(x), cm(y))
    style_sp(icon_shape, color, None)


def build_pptx(in_dir, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    fig_h, fig_w = 7.0, 12.6
    png = os.path.join(in_dir, "路径图.png")
    if os.path.isfile(png):
        with open(png, "rb") as f:
            hdr = f.read(24)
        if len(hdr) == 24 and hdr[:8] == b"\x89PNG\r\n\x1a\n":
            iw, ih = struct.unpack(">II", hdr[16:24])
            if ih > 0:
                fig_w = min(13.4, max(11.8, 7.0 * iw / ih))

    with Image.open(png) as source_image:
        original_icons = source_image.convert("RGB").resize((1150,647),Image.Resampling.LANCZOS)

    sw, sh = 25.4, 14.288
    x0, y0 = (sw - fig_w) / 2.0, (sh - fig_h) / 2.0
    prs = Presentation()
    prs.slide_width, prs.slide_height = cm(sw), cm(sh)
    tpart = prs.slide_masters[0].part.part_related_by(RT.THEME)
    tel = etree.fromstring(tpart.blob)
    for ea in tel.findall(".//" + qn("a:ea")):
        ea.set("typeface", "宋体")
    tpart._blob = etree.tostring(tel, xml_declaration=True, encoding="UTF-8", standalone=True)

    slide = prs.slides.add_slide(prs.slide_layouts[6])
    grp = slide.shapes.add_group_shape()

    outer = grp.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, cm(x0), cm(y0), cm(fig_w), cm(fig_h))
    style_sp(outer, "FFFFFF", "008782", 0.025)

    band = grp.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, cm(x0), cm(y0), cm(fig_w), cm(0.80))
    style_sp(band, "008782", None, 0.18)
    gf = etree.fromstring(
        f'<a:gradFill xmlns:a="{qn("a:ln").split("}")[0][1:]}" flip="none" rotWithShape="1">'
        '<a:gsLst><a:gs pos="0"><a:srgbClr val="008782"/></a:gs>'
        '<a:gs pos="100000"><a:srgbClr val="00526A"/></a:gs></a:gsLst>'
        '<a:lin ang="0" scaled="1"/></a:gradFill>'
    )
    band._element.spPr.replace(band._element.spPr.find(qn("a:solidFill")), gf)
    btf = set_body(band, (0.10, 0.04, 0.10, 0.04), wrap="none")
    btf.paragraphs[0].alignment = PP_ALIGN.CENTER
    add_run(btf.paragraphs[0], "工业园中水回用处理流程与水质保障路径", 12.5, "FFFFFF", True)

    inner = grp.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, cm(x0 + 0.18), cm(y0 + 0.96), cm(fig_w - 0.36), cm(5.78))
    style_sp(inner, "FFFFFF", "008782", 0.028)

    for left in (31,253,473,689,905):
        stripe = grp.shapes.add_shape(MSO_SHAPE.RECTANGLE, cm(x0 + fig_w*left/1150), cm(y0 + 1.04), cm(fig_w*104/1150), cm(4.82))
        style_sp(stripe, "F5F9FA", None)

    labels = [
        "厂区综合废水收集", "粗格栅与调节井", "pH均衡池", "混凝沉淀池", "多介质过滤器",
        "活性炭吸附塔", "超滤膜组件", "消毒接触池", "回用清水池", "冷却补水系统",
    ]
    gap = 0.34
    bw_emu, gap_emu = cm((fig_w - 0.80 - 9 * gap) / 10.0), cm(gap)
    bx0_emu = cm(x0) + (cm(fig_w) - (10 * bw_emu + 9 * gap_emu)) // 2
    by_emu, bh_emu = cm(y0 + 1.62), cm(2.46)
    b_coords = []
    for i, lab in enumerate(labels):
        lx = bx0_emu + i * (bw_emu + gap_emu)
        b = grp.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, lx, by_emu, bw_emu, bh_emu)
        style_sp(b, "FFFFFF", "008782", 0.12)
        glyph_margin = (bw_emu / EMU_CM - 0.28) / 2
        tf = set_body(b, (glyph_margin, 0.40, glyph_margin, 0.00), vert="wordArtVertRtl")
        tf.paragraphs[0].alignment = PP_ALIGN.CENTER
        add_run(tf.paragraphs[0], lab, 6.1, "102A43", True)
        seq = grp.shapes.add_shape(MSO_SHAPE.OVAL, lx + (bw_emu - cm(0.27))//2, by_emu + cm(0.095), cm(0.27), cm(0.27))
        style_sp(seq, "008782", None)
        stf = set_body(seq, (0, 0, 0, 0), wrap="none")
        stf.paragraphs[0].alignment = PP_ALIGN.CENTER
        add_run(stf.paragraphs[0], str(i + 1), 6.0, "FFFFFF", True)
        b_coords.append((lx / EMU_CM, (lx + bw_emu) / EMU_CM, (lx + bw_emu / 2.0) / EMU_CM))

    mid_y, bot_y = y0 + 2.82, y0 + 4.08
    for i in range(9):
        add_line(grp, b_coords[i][1] + 0.03, mid_y, b_coords[i + 1][0] - 0.03, mid_y, "1D4E89", tail=True)

    # Positions measured in the supplied figure, on a 1150 by 647 reference grid.
    px = lambda value: x0 + fig_w * value / 1150
    py = lambda value: y0 + fig_h * value / 647
    tag_defs = [
        (2, 248, 415, 100, 36, "酸碱调节", (255,423,275,445)),
        (3, 362, 415, 132, 36, "PAC/PAM投加", (370,423,391,445)),
        (6, 611, 415, 140, 36, "核心净化单元", (618,423,637,445)),
        (7, 777, 415, 140, 36, "次氯酸钠投加", (783,422,805,445)),
        (8, 910, 475, 205, 52, "绿化与冲洗回用", (929,485,961,517)),
    ]
    line_end = py(508)
    return_x = b_coords[1][2]
    add_line(grp, px(956), bot_y, px(956), py(475), "123D6B", tail=True)
    add_line(grp, return_x, line_end, px(956), line_end, "123D6B")
    add_line(grp, return_x, bot_y, return_x, line_end, "123D6B", head=True)
    for idx, x, y, w, h, txt, crop in tag_defs:
        if idx != 8:
            cx = b_coords[idx][2]
            add_line(grp, cx, bot_y, cx, py(y), "0D8A83", dash=True)
        tag = grp.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, cm(px(x)), cm(py(y)), cm(fig_w*w/1150), cm(fig_h*h/647))
        style_sp(tag, "ECF7F0", "08775F", 0.18)
        tf = set_body(tag,(0.32 if idx != 8 else 0.61,0,0,0),wrap="none")
        tf.paragraphs[0].alignment = PP_ALIGN.LEFT
        add_run(tf.paragraphs[0], txt, 4.45 if idx == 3 else (5.0 if idx != 8 else 5.6), "193A2C", idx==8)
        add_icon(grp,px(crop[0]),py(crop[1]),fig_h*(crop[3]-crop[1])/647,original_icons,crop,"116547")
    back = grp.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE,cm(px(459)),cm(py(493)),cm(fig_w*94/1150),cm(fig_h*30/647))
    style_sp(back,"123D6B",None,0.20)
    tf = set_body(back,(0,0,0,0),wrap="none")
    tf.paragraphs[0].alignment = PP_ALIGN.CENTER
    add_run(tf.paragraphs[0],"异常回流",5.5,"FFFFFF",True)

    bar_x, bar_y, bar_w, bar_h = x0 + 0.40, y0 + 5.90, fig_w - 0.80, 0.78
    bar = grp.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, cm(bar_x), cm(bar_y), cm(bar_w), cm(bar_h))
    style_sp(bar, "E8F2FC", "6C9BD2", 0.12)
    col_w = bar_w / 4.0
    specs = [
        ("全过程在线监测", "pH/浊度/余氯/电导率", "donut", "008782"),
        ("水质达标保障", "满足回用水质标准", "pentagon", "1D4E89"),
        ("设备定期维护", "保障系统稳定运行", "gear6", "008782"),
        ("数据记录追溯", "管理可视化、可追溯", "foldedCorner", "1D4E89"),
    ]
    for i, (bt, bs, ic_p, ic_c) in enumerate(specs):
        cx0 = bar_x + i * col_w
        if i > 0:
            add_line(grp, cx0, bar_y + 0.16, cx0, bar_y + bar_h - 0.16, "6C9BD2", dash=True)
        crop = [(61,556,99,600),(358,554,395,601),(607,556,649,598),(869,555,905,601)][i]
        add_icon(grp, cx0 + 0.16, bar_y + 0.14, 0.44, original_icons, crop, "006279")
        tb = grp.shapes.add_textbox(cm(cx0 + 0.60), cm(bar_y + 0.06), cm(col_w - 0.66), cm(bar_h - 0.12))
        style_sp(tb, None, None)
        tf = set_body(tb, (0.02, 0.02, 0.02, 0.02), wrap="none")
        tf.paragraphs[0].alignment = PP_ALIGN.LEFT
        add_run(tf.paragraphs[0], bt, 6.1, "102A43", True)
        p2 = tf.add_paragraph()
        p2.alignment = PP_ALIGN.LEFT
        add_run(p2, bs, 4.7, "334E68", False)

    xfrm = grp._element.grpSpPr.xfrm
    xfrm.clear()
    gx, gy, gcx, gcy = str(cm(x0)), str(cm(y0)), str(cm(fig_w)), str(cm(fig_h))
    xfrm.append(etree.Element(qn("a:off"), x=gx, y=gy))
    xfrm.append(etree.Element(qn("a:ext"), cx=gcx, cy=gcy))
    xfrm.append(etree.Element(qn("a:chOff"), x=gx, y=gy))
    xfrm.append(etree.Element(qn("a:chExt"), cx=gcx, cy=gcy))

    for style in slide._element.iter(qn("a:effectRef")):
        style.set("idx", "0")
    for effect in slide._element.iter(qn("a:effectRef")):
        effect.set("idx", "0")
    prs.save(os.path.join(out_dir, "路径图.pptx"))


if __name__ == "__main__":
    build_pptx(
        sys.argv[1] if len(sys.argv) > 1 else "/workspace/input",
        sys.argv[2] if len(sys.argv) > 2 else "/workspace/output",
    )
