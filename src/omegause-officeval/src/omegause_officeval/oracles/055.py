"""Recreate the outage timeline with editable PowerPoint elements and revised incident text."""

import os
import sys
from lxml import etree
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.dml import MSO_LINE_DASH_STYLE
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Cm, Pt

PW, PH = 33.867, 19.05
C_DARK = RGBColor(0x00, 0x38, 0x48)
C_WHITE = RGBColor(0xFF, 0xFF, 0xFF)
C_CIRC = RGBColor(0xDF, 0xEE, 0xF4)
C_DESC_FILL = RGBColor(0xF9, 0xFA, 0xFB)
C_DESC_LINE = RGBColor(0x8A, 0xBA, 0xDD)
C_BODY = RGBColor(0x10, 0x25, 0x38)
C_WARN = RGBColor(0xF8, 0x60, 0x22)
C_CURVE = RGBColor(0xFE, 0x55, 0x12)
C_GREEN = RGBColor(0x1C, 0x9B, 0x54)
C_LBLUE = RGBColor(0x5B, 0xA8, 0xD6)
C_THEME = RGBColor(0x14, 0x44, 0xA2)

STAGES = ("start", "check", "problem peak", "solution point", "finish")
BODIES = (
    "At 8:40 a.m., the team noticed that the online store was no longer loading for customers.",
    "The support lead checked alerts, confirmed the outage, and opened an incident channel for developers and operations.",
    "Orders failed repeatedly because the database connection pool was exhausted during the launch traffic surge.",
    "The team rolled back the latest configuration and switched traffic to a healthy backup instance.",
    "The site was back up and stable within 10 minutes, order submissions resumed, and a post-incident review has been scheduled for 4:00 PM this afternoon.",
)
EMOTIONS = (
    ("concerned", 2.71, 16.49, 3.60),
    ("tense and focused", 10.50, 15.70, 4.80),
    ("hopeful", 23.37, 16.05, 3.20),
    ("relieved", 30.14, 15.45, 3.20),
)


def set_text(sp, text, size, color, bold=False, italic=False, align=PP_ALIGN.CENTER, wrap=False, pad=0.0):
    tf = sp.text_frame
    tf.word_wrap = wrap
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    tf.margin_left = tf.margin_right = Cm(pad)
    tf.margin_top = tf.margin_bottom = Cm(pad * 0.6)
    p = tf.paragraphs[0]
    p.alignment = align
    r = p.add_run()
    r.text = text
    r.font.name = "Arial"
    r.font.size = Pt(size)
    r.font.bold = bold
    r.font.italic = italic
    r.font.color.rgb = color


def add_box(slide, kind, x, y, w, h, fill=None, line=None, lw=1.5, adj=None):
    sp = slide.shapes.add_shape(kind, Cm(x), Cm(y), Cm(w), Cm(h))
    if adj is not None and len(sp.adjustments) > 0:
        sp.adjustments[0] = adj
    if fill is None:
        sp.fill.background()
    else:
        sp.fill.solid()
        sp.fill.fore_color.rgb = fill
    if line is None:
        sp.line.fill.background()
    else:
        sp.line.color.rgb = line
        sp.line.width = Pt(lw)
    return sp


def add_label(slide, x, y, w, h, text, size, color, bold=False, italic=False, align=PP_ALIGN.LEFT):
    sp = slide.shapes.add_textbox(Cm(x), Cm(y), Cm(w), Cm(h))
    sp.fill.background()
    sp.line.fill.background()
    set_text(sp, text, size, color, bold=bold, italic=italic, align=align)
    return sp


def add_conn(slide, x1, y1, x2, y2, color, lw=2.0, dash=False, arrow=False):
    cn = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Cm(x1), Cm(y1), Cm(x2), Cm(y2))
    cn.line.color.rgb = color
    cn.line.width = Pt(lw)
    if dash:
        cn.line.dash_style = MSO_LINE_DASH_STYLE.DASH
    if arrow:
        ln = cn._element.find(qn("p:spPr")).find(qn("a:ln"))
        etree.SubElement(ln, qn("a:tailEnd"), type="triangle")
    return cn


def add_exclaim(slide, cx, bar_cy, bar_h, dot_cy, w=0.11):
    add_box(slide, MSO_SHAPE.ROUNDED_RECTANGLE, cx - w / 2, bar_cy - bar_h / 2, w, bar_h, fill=C_WHITE, adj=0.4)
    add_box(slide, MSO_SHAPE.OVAL, cx - w / 2, dot_cy - w / 2, w, w, fill=C_WHITE)


def add_check_badge(slide, gx, gy, d):
    add_box(slide, MSO_SHAPE.OVAL, gx - d / 2, gy - d / 2, d, d, fill=C_GREEN)
    fb = slide.shapes.build_freeform(Cm(gx - 0.24), Cm(gy + 0.02))
    fb.add_line_segments([(Cm(gx - 0.06), Cm(gy + 0.18)), (Cm(gx + 0.24), Cm(gy - 0.16))], close=False)
    ck = fb.convert_to_shape()
    ck.fill.background()
    ck.line.color.rgb = C_WHITE
    ck.line.width = Pt(2.5)


def build_deck(out_path):
    prs = Presentation()
    prs.slide_width, prs.slide_height = Cm(PW), Cm(PH)
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    for sp in list(slide.shapes):
        sp._element.getparent().remove(sp._element)

    # Top-left legend
    add_box(slide, MSO_SHAPE.ROUNDED_RECTANGLE, 0.80, 0.55, 5.80, 2.10, fill=C_WHITE, line=C_DARK, lw=1.5, adj=0.12)
    add_conn(slide, 1.15, 1.15, 3.65, 1.15, C_DARK, lw=2.0, arrow=True)
    add_label(slide, 3.80, 0.80, 2.50, 0.70, "action", 14, C_DARK, bold=True)
    add_conn(slide, 1.15, 2.05, 3.65, 2.05, C_CURVE, lw=2.0, dash=True, arrow=True)
    add_label(slide, 3.80, 1.70, 2.50, 0.70, "emotion", 14, C_CURVE, bold=True)

    # 5 horizontal process columns
    cxs = [PW * p for p in (0.10, 0.30, 0.50, 0.70, 0.90)]
    for i, cx in enumerate(cxs):
        nc = add_box(slide, MSO_SHAPE.OVAL, cx - 0.45, 3.45, 0.90, 0.90, fill=C_DARK)
        set_text(nc, str(i + 1), 16, C_WHITE, bold=True)
        add_box(slide, MSO_SHAPE.OVAL, cx - 1.50, 4.65, 3.00, 3.00, fill=C_CIRC)
        pill = add_box(slide, MSO_SHAPE.ROUNDED_RECTANGLE, cx - 2.20, 7.75, 4.40, 1.00, fill=C_DARK, adj=0.5)
        set_text(pill, STAGES[i], 14, C_WHITE, bold=True)
        desc = add_box(slide, MSO_SHAPE.ROUNDED_RECTANGLE, cx - 2.60, 9.05, 5.20, 4.70, fill=C_DESC_FILL, line=C_DESC_LINE, lw=1.25, adj=0.06)
        set_text(desc, BODIES[i], 12.3, C_BODY, wrap=True, pad=0.22)
        if i < 4:
            add_conn(slide, cx + 2.137, 6.15, cxs[i + 1] - 2.137, 6.15, C_DARK, lw=2.0, arrow=True)

    # Step 1 icon: laptop + warning triangle inside screen
    add_box(slide, MSO_SHAPE.ROUNDED_RECTANGLE, cxs[0] - 1.05, 5.10, 2.10, 1.60, fill=C_WHITE, line=C_DARK, lw=2.5, adj=0.06)
    add_box(slide, MSO_SHAPE.ROUNDED_RECTANGLE, cxs[0] - 1.25, 6.72, 2.50, 0.22, fill=C_DARK, adj=0.4)
    add_box(slide, MSO_SHAPE.ISOSCELES_TRIANGLE, cxs[0] - 0.625, 5.325, 1.25, 1.15, fill=C_WARN)
    add_exclaim(slide, cxs[0], 5.91, 0.34, 6.24)

    # Step 2 icon: chart panel + transparent magnifier + orange alert badge
    add_box(slide, MSO_SHAPE.ROUNDED_RECTANGLE, cxs[1] - 0.35, 5.05, 1.45, 1.35, fill=C_WHITE, line=C_LBLUE, lw=1.5, adj=0.08)
    for dx, bh in ((-0.15, 0.45), (0.22, 0.72), (0.59, 0.98)):
        add_box(slide, MSO_SHAPE.RECTANGLE, cxs[1] + dx, 6.22 - bh, 0.24, bh, fill=C_LBLUE)
    add_box(slide, MSO_SHAPE.OVAL, cxs[1] - 1.05, 5.25, 1.50, 1.50, fill=None, line=C_DARK, lw=3.0)
    add_conn(slide, cxs[1] + 0.23, 6.53, cxs[1] + 0.75, 7.05, C_DARK, lw=5.0)
    bx, by = cxs[1] + 0.32, 6.58
    add_box(slide, MSO_SHAPE.OVAL, bx - 0.425, by - 0.425, 0.85, 0.85, fill=C_WARN)
    add_exclaim(slide, bx, by - 0.09, 0.28, by + 0.19, w=0.10)

    # Step 3 icon: 3-rack server + corner warning triangle
    rcx = cxs[2] - 0.15
    for ry in (5.15, 5.71, 6.27):
        add_box(slide, MSO_SHAPE.ROUNDED_RECTANGLE, rcx - 0.975, ry, 1.95, 0.46, fill=C_DARK, adj=0.2)
        add_box(slide, MSO_SHAPE.OVAL, rcx - 0.73, ry + 0.15, 0.16, 0.16, fill=C_WHITE)
        add_box(slide, MSO_SHAPE.ROUNDED_RECTANGLE, rcx + 0.025, ry + 0.185, 0.65, 0.09, fill=C_WHITE, adj=0.4)
    tx, ty = cxs[2] + 0.55, 6.60
    add_box(slide, MSO_SHAPE.ISOSCELES_TRIANGLE, tx - 0.60, ty - 0.56, 1.20, 1.12, fill=C_WARN)
    add_exclaim(slide, tx, ty + 0.01, 0.32, ty + 0.32)

    # Step 4 icon: cloud + bottom-right green check badge
    add_box(slide, MSO_SHAPE.CLOUD, cxs[3] - 1.225, 5.225, 2.15, 1.45, fill=C_WHITE, line=C_DARK, lw=2.25)
    add_check_badge(slide, cxs[3] + 0.55, 6.55, 1.05)

    # Step 5 icon: monitor with stand + centered green check badge
    add_box(slide, MSO_SHAPE.ROUNDED_RECTANGLE, cxs[4] - 1.05, 5.15, 2.10, 1.45, fill=C_WHITE, line=C_DARK, lw=2.5, adj=0.06)
    add_box(slide, MSO_SHAPE.RECTANGLE, cxs[4] - 0.10, 6.60, 0.20, 0.30, fill=C_DARK)
    add_box(slide, MSO_SHAPE.ROUNDED_RECTANGLE, cxs[4] - 0.525, 6.88, 1.05, 0.16, fill=C_DARK, adj=0.4)
    add_check_badge(slide, cxs[4], 5.875, 1.00)

    # Emotion dashed polyline, emotion labels, and bottom theme caption
    pts = [(PW * px, PH * py) for px, py in ((0.025, 0.830), (0.107, 0.844), (0.365, 0.770), (0.552, 0.860), (0.711, 0.805), (0.788, 0.815), (0.978, 0.755))]
    for j in range(len(pts) - 1):
        add_conn(slide, pts[j][0], pts[j][1], pts[j + 1][0], pts[j + 1][1], C_CURVE, lw=2.25, dash=True, arrow=(j == len(pts) - 2))
    for word, ex, ey, ew in EMOTIONS:
        add_label(slide, ex, ey, ew, 0.75, word, 14, C_CURVE, italic=True)
    add_label(slide, (PW - 18.0) / 2, 17.65, 18.0, 0.95, "theme: managing a website outage before a product launch", 15, C_THEME, italic=True, align=PP_ALIGN.CENTER)

    for effect in slide._element.iter(qn("a:effectRef")):
        effect.set("idx", "0")
    prs.save(out_path)


def main():
    in_dir = sys.argv[1] if len(sys.argv) > 1 else "/workspace/input"
    out_dir = sys.argv[2] if len(sys.argv) > 2 else "/workspace/output"
    os.makedirs(out_dir, exist_ok=True)
    stem = "website_outage_editable_flow"
    if os.path.isdir(in_dir):
        imgs = sorted(f for f in os.listdir(in_dir) if f.lower().endswith((".png", ".jpg", ".jpeg")))
        if imgs:
            stem = os.path.splitext(imgs[0])[0].strip() or stem
    build_deck(os.path.join(out_dir, f"{stem}.pptx"))


if __name__ == "__main__":
    main()
