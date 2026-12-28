"""Add twelve editable topic labels to the contents slide."""

import sys
from pathlib import Path
from zipfile import ZipFile

from lxml import etree
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Pt

LABELS = {
    "文化沟通": ("儒家伦理", "叙事逻辑", "文化折扣"),
    "工业体系": ("特效能力", "宣发困境", "产业链断点"),
    "全球竞争": ("好莱坞", "韩国电影", "发行网络"),
    "认知偏差": ("预设立场", "误解误读", "题材受限"),
}


def solve(inputs, output):
    (source,) = inputs.glob("*.pptx")
    slide = Presentation(source).slides[1]
    headings = {s.text.strip(): s for s in slide.shapes if s.has_text_frame}
    for heading, labels in LABELS.items():
        title = headings[heading]
        for column, label in enumerate(labels):
            tag = slide.shapes.add_shape(
                MSO_SHAPE.ROUNDED_RECTANGLE,
                1211718 + column * 1745334,
                title.top + title.height + 223266,
                1320000,
                266700,
            )
            tag.adjustments[0] = 0.5
            tag.fill.solid()
            tag.fill.fore_color.rgb = RGBColor.from_string("1A5C4A")
            tag.line.fill.background()
            frame = tag.text_frame
            frame.vertical_anchor = MSO_ANCHOR.MIDDLE
            frame.margin_top = frame.margin_bottom = 0
            paragraph = frame.paragraphs[0]
            paragraph.alignment = PP_ALIGN.CENTER
            run = paragraph.add_run()
            run.text = label
            run.font.size = Pt(10.5)
            run.font.name = "MiSans"
            run.font.color.rgb = RGBColor.from_string("FFFFFF")
            for script in ("ea", "cs"):
                face = OxmlElement(f"a:{script}")
                face.set("typeface", "MiSans")
                run._r.get_or_add_rPr().append(face)

    output.mkdir(parents=True, exist_ok=True)
    part = str(slide.part.partname).lstrip("/")
    with ZipFile(source) as original, ZipFile(output / source.name, "w") as result:
        for member in original.infolist():
            data = original.read(member)
            if member.filename == part:
                data = etree.tostring(
                    slide._element,
                    encoding="UTF-8",
                    xml_declaration=True,
                    standalone=True,
                )
            result.writestr(member, data)


if __name__ == "__main__":
    solve(
        *(
            map(Path, sys.argv[1:])
            if len(sys.argv) > 1
            else (Path("/workspace/input"), Path("/workspace/output"))
        )
    )
