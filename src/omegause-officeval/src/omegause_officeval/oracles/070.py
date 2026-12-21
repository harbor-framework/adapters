"""Align the six numbered sections inside the existing artwork."""

import sys
from pathlib import Path
from zipfile import ZipFile

from lxml import etree
from pptx import Presentation
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
from pptx.util import Pt


def solve(inputs, output):
    (source,) = inputs.glob("*.pptx")
    slide = Presentation(source).slides[0]
    shapes = list(slide.shapes)
    numbers = [f"{n:02}" for n in range(1, 7)]
    for number in numbers:
        (index,) = (
            i
            for i, s in enumerate(shapes)
            if s.has_text_frame and s.text.strip() == number
        )
        frame, badge, title, body = shapes[index - 1 : index + 3]
        x, y, width, height = frame.left, frame.top, frame.width, frame.height
        for shape, dx, dy, w, h, font in (
            (badge, 91440, 45720, 420624, 256032, 11),
            (title, 384048, 45720, width - 438912, 256032, 11),
            (body, 182880, 331200, width - 219456, height - 375552, 8.6),
        ):
            shape.left, shape.top, shape.width, shape.height = x + dx, y + dy, w, h
            text = shape.text_frame
            text.auto_size = MSO_AUTO_SIZE.NONE
            text.word_wrap = shape is not badge
            text.margin_left = 91440 if shape is title else 0
            text.margin_right = 45720 if shape is title else 0
            text.margin_top = text.margin_bottom = 0
            text.vertical_anchor = (
                MSO_ANCHOR.TOP if shape is body else MSO_ANCHOR.MIDDLE
            )
            for paragraph in text.paragraphs:
                paragraph.alignment = (
                    PP_ALIGN.CENTER if shape is badge else PP_ALIGN.LEFT
                )
                paragraph.line_spacing = 1.0
                paragraph.space_before = paragraph.space_after = Pt(0)
                for run in paragraph.runs:
                    run.font.size = Pt(font)
                    run.font.bold = shape is not body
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
