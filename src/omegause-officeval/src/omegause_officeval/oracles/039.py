"""Fit the contract on two pages with section five starting on page two."""

import sys
from pathlib import Path

from docx import Document
from docx.enum.table import WD_ROW_HEIGHT_RULE
from docx.oxml.ns import qn
from docx.shared import Pt
from docx.text.paragraph import Paragraph


def solve(inputs, output):
    (source,) = inputs.glob("*.docx")
    doc = Document(source)
    second_page = False
    for element in doc.element.body.iter(qn("w:p")):
        paragraph = Paragraph(element, doc)
        fmt = paragraph.paragraph_format
        fmt.line_spacing = 1.0
        fmt.space_before = Pt(0)
        fmt.space_after = Pt(0)
        if paragraph.text.startswith("五、资料"):
            fmt.page_break_before = True
            second_page = True
        if second_page and element.getparent().tag == qn("w:body"):
            fmt.right_indent = Pt(78)
        for run in paragraph.runs:
            run.font.size = Pt(7)
    for table in doc.tables:
        for row in table.rows:
            if row.height:
                row.height = Pt(min(21, row.height.pt / 2))
                row.height_rule = WD_ROW_HEIGHT_RULE.AT_LEAST
    output.mkdir(parents=True, exist_ok=True)
    doc.save(output / source.name)


if __name__ == "__main__":
    solve(
        *(
            map(Path, sys.argv[1:])
            if len(sys.argv) > 1
            else (Path("/workspace/input"), Path("/workspace/output"))
        )
    )
