"""Decorate the presentation headers and embed both supplied films on a closing slide."""

from copy import deepcopy
from io import BytesIO
from pathlib import Path

import cv2
from lxml import etree
from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml import parse_xml
from pptx.oxml.ns import qn
from pptx.util import Cm, Pt

TITLES_EN = [
    ("内容框架", "Content Framework"),
    ("品牌定位", "Brand Positioning"),
    ("消费场景", "Consumption Scenarios"),
    ("产品矩阵", "Product Matrix"),
    ("数字化运营", "Digital Operations"),
    ("会员运营", "Membership Operations"),
    ("门店模型", "Store Model"),
    ("供应链协同", "Supply Chain Synergy"),
    ("品质控制", "Quality Control"),
    ("增长路径", "Growth Path"),
    ("营销策略", "Marketing Strategy"),
    ("效率提升", "Efficiency Improvement"),
    ("风险管理", "Risk Management"),
    ("总结展望", "Summary and Outlook"),
]


def style_run(
    run, text: str, size_pt: float, hex_color: str, font: str, bold: bool = False
):
    run.text = text
    run.font.size = Pt(size_pt)
    run.font.bold = bold
    run.font.color.rgb = RGBColor.from_string(hex_color)
    run.font.name = font
    rPr = run._r.get_or_add_rPr()
    for tag in ("a:latin", "a:ea"):
        el = rPr.find(qn(tag))
        if el is None:
            el = parse_xml(
                f'<{tag} xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"/>'
            )
            rPr.append(el)
        el.set("typeface", font)


def solid_shape(
    slide,
    geom,
    left: float,
    top: float,
    w: float,
    h: float,
    fill_hex: str,
    line_hex: str = "",
    line_pt: float = 1.0,
):
    sh = slide.shapes.add_shape(geom, Cm(left), Cm(top), Cm(w), Cm(h))
    sh.fill.solid()
    sh.fill.fore_color.rgb = RGBColor.from_string(fill_hex)
    if line_hex:
        sh.line.color.rgb = RGBColor.from_string(line_hex)
        sh.line.width = Pt(line_pt)
    else:
        sh.line.fill.background()
    return sh


def video_preview(path):
    capture = cv2.VideoCapture(str(path))
    try:
        ok, frame = capture.read()
        if not ok:
            raise ValueError(f"Could not decode the first frame of {path.name}")
    finally:
        capture.release()
    height, width = frame.shape[:2]
    poster = BytesIO()
    Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)).save(poster, format="PNG")
    poster.seek(0)
    return width / height, poster


def build_header(slide, page_no: int, zh_title: str, en_title: str):
    cands = [
        sh
        for sh in slide.shapes
        if sh.has_text_frame and sh.text_frame.text.strip() == zh_title
    ]
    top_cands = [sh for sh in cands if sh.top <= Cm(2.6)]
    title_sh = (
        top_cands[0]
        if top_cands
        else (cands[0] if cands else slide.shapes.add_textbox(0, 0, Cm(6.8), Cm(1.2)))
    )

    decor = [
        solid_shape(
            slide, MSO_SHAPE.RECTANGLE, 2.90, 0.38, 8.90, 1.90, "EBF3FE", "6CA1EB", 1.0
        ),
        solid_shape(slide, MSO_SHAPE.RECTANGLE, 3.55, 1.60, 6.60, 0.04, "5590E2"),
        solid_shape(slide, MSO_SHAPE.PARALLELOGRAM, 1.15, 1.65, 0.42, 0.65, "5590E2"),
        solid_shape(slide, MSO_SHAPE.PARALLELOGRAM, 10.45, 0.35, 0.26, 0.42, "347BDC"),
        solid_shape(slide, MSO_SHAPE.PARALLELOGRAM, 10.82, 0.35, 0.26, 0.42, "5590E2"),
        solid_shape(slide, MSO_SHAPE.PARALLELOGRAM, 11.19, 0.35, 0.26, 0.42, "88B5F5"),
    ]
    for cx in (11.10, 11.38, 11.66):
        for cy in (1.45, 1.73, 2.01):
            decor.append(
                solid_shape(slide, MSO_SHAPE.OVAL, cx, cy, 0.12, 0.12, "5590E2")
            )

    num_sh = solid_shape(
        slide, MSO_SHAPE.PARALLELOGRAM, 1.40, 0.45, 1.90, 1.65, "347BDC"
    )
    num_sh.adjustments[0] = 0.20
    ntf = num_sh.text_frame
    ntf.word_wrap = False
    ntf.margin_left = ntf.margin_right = ntf.margin_top = ntf.margin_bottom = 0
    ntf.vertical_anchor = MSO_ANCHOR.MIDDLE
    np = ntf.paragraphs[0]
    np.alignment = PP_ALIGN.CENTER
    style_run(
        np.add_run(), f"{page_no:02d}", 26, "FFFFFF", "Noto Sans CJK SC", bold=True
    )

    title_sh.left, title_sh.top, title_sh.width, title_sh.height = (
        Cm(3.55),
        Cm(0.36),
        Cm(6.80),
        Cm(1.20),
    )
    ttf = title_sh.text_frame
    ttf.word_wrap = False
    ttf.margin_left = ttf.margin_right = ttf.margin_top = ttf.margin_bottom = 0
    ttf.vertical_anchor = MSO_ANCHOR.MIDDLE
    styled_any = False
    for p in ttf.paragraphs:
        for r in p.runs:
            if not r.text.strip():
                continue
            styled_any = True
            if r.font.size is None or r.font.size.pt < 30:
                r.font.size = Pt(30)
            r.font.bold = True
    if not styled_any:
        style_run(
            ttf.paragraphs[0].add_run(),
            zh_title,
            30,
            "143A4A",
            "Noto Sans CJK SC",
            bold=True,
        )

    en_sh = slide.shapes.add_textbox(Cm(3.58), Cm(1.70), Cm(7.20), Cm(0.52))
    etf = en_sh.text_frame
    etf.word_wrap = False
    etf.margin_left = etf.margin_right = etf.margin_top = etf.margin_bottom = 0
    etf.vertical_anchor = MSO_ANCHOR.MIDDLE
    style_run(
        etf.paragraphs[0].add_run(),
        en_title,
        11,
        "347BDC",
        "Noto Sans CJK SC",
        bold=False,
    )

    sp_tree = slide.shapes._spTree
    base_idx = list(sp_tree).index(sp_tree.find(qn("p:grpSpPr"))) + 1
    for offset, sh in enumerate(decor + [num_sh, title_sh, en_sh]):
        sp_tree.insert(base_idx + offset, sh._element)


def main():
    source = Path("/workspace/input")
    title = "晨岚咖啡品牌运营研究.pptx"
    prs = Presentation(source / title)

    for idx, (zh_title, en_title) in enumerate(TITLES_EN, start=2):
        build_header(prs.slides[idx - 1], idx, zh_title, en_title)

    layout = min(prs.slide_layouts, key=lambda l: len(l.placeholders))
    s16 = prs.slides.add_slide(layout)
    for sh in list(s16.shapes):
        s16.shapes._spTree.remove(sh._element)
    bg0 = prs.slides[0]._element.cSld.bg
    if (
        bg0 is not None
        and s16._element.cSld.bg is None
        and b"blip" not in etree.tostring(bg0)
    ):
        s16._element.cSld.insert(0, deepcopy(bg0))

    thx_sh = s16.shapes.add_textbox(Cm(10.93), Cm(1.40), Cm(12.00), Cm(1.80))
    thx_tf = thx_sh.text_frame
    thx_tf.word_wrap = False
    thx_tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    thx_p = thx_tf.paragraphs[0]
    thx_p.alignment = PP_ALIGN.CENTER
    style_run(thx_p.add_run(), "谢谢观看", 44, "2360B9", "宋体", bold=True)

    paths = [
        source / "coffee_grind_to_latte_720x960.mp4",
        source / "晨岚咖啡店环境介绍.mp4",
    ]
    previews = [video_preview(path) for path in paths]
    height = Cm(12.8)
    gap = Cm(2.2)
    widths = [int(height * ratio) for ratio, _ in previews]
    left = (prs.slide_width - sum(widths) - gap) // 2
    for path, (_, poster), width in zip(paths, previews, widths):
        s16.shapes.add_movie(
            str(path),
            left,
            Cm(4.2),
            width,
            height,
            poster_frame_image=poster,
            mime_type="video/mp4",
        )
        left += width + gap

    prs.save(Path("/workspace/output") / title)


if __name__ == "__main__":
    main()
