"""Link the supplied workbook from the right side of slide eight."""

import shutil
import sys
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt


def solve(inputs: Path, output: Path):
    (source,) = inputs.glob("*.pptx")
    (workbook,) = inputs.glob("*.xlsx")
    deck = Presentation(source)
    slide = deck.slides[7]
    button = slide.shapes.add_shape(
        MSO_SHAPE.RECTANGLE, Inches(10.4), Inches(2.8), Inches(2.1), Inches(0.55)
    )
    accent = RGBColor.from_string("FF6B00")
    button.fill.solid()
    button.fill.fore_color.rgb = accent
    button.line.color.rgb = accent
    button.click_action.hyperlink.address = workbook.name
    button.text_frame.vertical_anchor = MSO_ANCHOR.MIDDLE
    paragraph = button.text_frame.paragraphs[0]
    paragraph.alignment = PP_ALIGN.CENTER
    run = paragraph.add_run()
    run.text = "查看 CRM Pipeline"
    run.font.bold = True
    run.font.size = Pt(10)
    run.font.color.rgb = RGBColor.from_string("FFFFFF")

    updated = BytesIO()
    deck.save(updated)
    output.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(workbook, output / workbook.name)
    slide_file = str(slide.part.partname).lstrip("/")
    rels_file = str(slide.part.partname.rels_uri).lstrip("/")
    with (
        ZipFile(source) as original,
        ZipFile(updated) as edited,
        ZipFile(output / source.name, "w") as result,
    ):
        for member in original.infolist():
            changed = member.filename in {slide_file, rels_file}
            result.writestr(
                member,
                edited.read(member.filename) if changed else original.read(member),
            )


if __name__ == "__main__":
    solve(
        *(
            map(Path, sys.argv[1:])
            if len(sys.argv) > 1
            else (Path("/workspace/input"), Path("/workspace/output"))
        )
    )
