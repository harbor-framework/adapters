"""Format the released introduction and embed its original image as a watermark."""

import sys
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsmap, qn
from docx.shared import Cm, Pt, RGBColor
from lxml import etree


OLD_NAME = "智能工程系"
DEPARTMENT = "智能软件工程系"
INTRO = "专业设置如下："
MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"


def format_run(run, family, size, color, emphasis=False):
    run.font.name = family
    run.font.size = Pt(size)
    run.font.color.rgb = RGBColor.from_string(color)
    properties = run._element.get_or_add_rPr()
    for slot in ("eastAsia", "cs"):
        properties.rFonts.set(qn(f"w:{slot}"), family)
    size_cs = OxmlElement("w:szCs")
    size_cs.set(qn("w:val"), str(size * 2))
    properties.append(size_cs)
    if emphasis:
        run.bold = True
        run.italic = True
        dot = OxmlElement("w:em")
        dot.set(qn("w:val"), "dot")
        properties.append(dot)


def format_title(paragraph, text):
    paragraph.clear()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.space_after = Pt(20)
    run = paragraph.add_run(text.strip().replace(OLD_NAME, DEPARTMENT))
    format_run(run, "隶书", 22, "0000FF")
    run.bold = True

    # Keep the Word 2010 effects in the editable run and allow older readers
    # to display its typography when they do not support the effects.
    properties = run._element.get_or_add_rPr()
    extended = OxmlElement("w:rPr", nsdecls={"w": nsmap["w"], "w14": nsmap["w14"], "mc": MC})
    extended.set(f"{{{MC}}}Ignorable", "w14")
    extended.extend(list(properties))
    run._element.replace(properties, extended)
    for tag, attributes, color, alpha in (
        ("glow", {"rad": "88900"}, "808000", "60000"),
        ("shadow", {"blurRad": "38100", "dist": "23000", "dir": "16200000",
                    "sx": "100000", "sy": "100000", "kx": "0", "ky": "0", "algn": "b"},
         "000000", "35000"),
    ):
        effect = etree.SubElement(extended, qn(f"w14:{tag}"))
        for key, value in attributes.items():
            effect.set(qn(f"w14:{key}"), value)
        paint = etree.SubElement(effect, qn("w14:srgbClr"))
        paint.set(qn("w14:val"), color)
        etree.SubElement(paint, qn("w14:alpha")).set(qn("w14:val"), alpha)


def format_body(paragraph, text, indent=True):
    paragraph.clear()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    fmt = paragraph.paragraph_format
    fmt.space_after = Pt(6)
    fmt.line_spacing = 1.1
    fmt.first_line_indent = Pt(24 if indent else 0)
    paragraph._p.get_or_add_pPr().get_or_add_ind().set(qn("w:firstLineChars"), "200" if indent else "0")
    for index, value in enumerate(text.split(OLD_NAME)):
        if index:
            format_run(paragraph.add_run(DEPARTMENT), "宋体", 14, "00B050", emphasis=True)
        if value:
            format_run(paragraph.add_run(value), "楷体", 12, "333333")


def insert_drop_cap(before):
    drop = before.insert_paragraph_before()
    drop.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    frame = OxmlElement("w:framePr")
    for key, value in (("dropCap", "margin"), ("lines", "2"), ("hSpace", str(Cm(0.3).twips)),
                       ("wrap", "around"), ("vAnchor", "text"), ("hAnchor", "page")):
        frame.set(qn(f"w:{key}"), value)
    drop._p.get_or_add_pPr().insert_element_before(frame, "w:jc")
    format_run(drop.add_run(INTRO[0]), "楷体", 38, "333333")
    continuation = before.insert_paragraph_before()
    format_body(continuation, INTRO[1:], indent=False)


def add_watermark(document, picture):
    if not document.sections:
        document._element.body.get_or_add_sectPr()
        section = document.sections[0]
        section.page_width, section.page_height = Cm(21), Cm(29.7)
    header = document.sections[0].header
    reference, image = header.part.get_or_add_image(str(picture))
    # The picture has no DPI metadata. Word's 100% screen scale is 96 dpi.
    width, height = (pixels * 72 / 96 for pixels in (image.px_width, image.px_height))
    pict = parse_xml(f'''
        <w:pict xmlns:w="{nsmap['w']}" xmlns:r="{nsmap['r']}"
                xmlns:v="urn:schemas-microsoft-com:vml" xmlns:o="urn:schemas-microsoft-com:office:office">
          <v:shape id="_x0000_s1025" type="#_x0000_t75" filled="f" stroked="f"
                   style="position:absolute;margin-left:0;margin-top:0;width:{width:.2f}pt;height:{height:.2f}pt;
                          z-index:-251657216;mso-position-horizontal:center;mso-position-horizontal-relative:margin;
                          mso-position-vertical:center;mso-position-vertical-relative:margin">
            <v:imagedata r:id="{reference}" o:title="" gain="19661f" blacklevel="22938f"/>
          </v:shape>
        </w:pict>
    ''')
    header.paragraphs[0].add_run()._r.append(pict)


def solve(in_dir=Path("/workspace/input"), out_dir=Path("/workspace/output")):
    document = Document(in_dir / "简介素材.docx")
    title, *body = document.paragraphs
    intro_index = next(i for i, para in enumerate(body) if para.text.endswith(INTRO))
    for index, paragraph in enumerate(body):
        text = paragraph.text
        if index == intro_index:
            text = text.removesuffix(INTRO)
        format_body(paragraph, text)
    format_title(title, title.text)
    insert_drop_cap(body[intro_index + 1])
    add_watermark(document, in_dir / "Image.png")

    out_dir.mkdir(parents=True, exist_ok=True)
    document.save(out_dir / "简介.docx")


if __name__ == "__main__":
    solve(*(Path(arg) for arg in sys.argv[1:]))
