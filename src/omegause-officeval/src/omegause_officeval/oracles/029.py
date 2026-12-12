"""Recreate the released training record as a single editable Word table."""

import sys
from itertools import accumulate
from pathlib import Path

from docx import Document
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_ROW_HEIGHT_RULE, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, Twips
from docx.table import _Cell


# Labels were transcribed from image_001.jpg. Columns are in hundredths of a cm.
FIRST_ROW = (240, 240, 145, 120, 145, 240, 240, 240)
TABLE_WIDTH = sum(FIRST_ROW)
FULL_WIDTH = (240, TABLE_WIDTH - 240)
ROW_SPECS = (
    (FIRST_ROW, ("员工姓名", "", "所属\n部门", "", "性别", "", "任职岗位", ""), 1.70),
    (FULL_WIDTH, ("培训日期", ""), 1.70),
    ((240, 260, 285, 285, 265, 265), ("培训目标", "", "培训项目", "", "学习时长", ""), 1.85),
    ((240, 260, 285, TABLE_WIDTH - 785), ("考核结果", "", "能力评定", ""), 1.70),
    (FULL_WIDTH, ("评定方式", ""), 1.60),
    (FULL_WIDTH, ("学习完\n成情况", ""), 2.60),
    (FULL_WIDTH, ("\n".join("直属主管意见"), ""), 4.60),
    (FULL_WIDTH, ("\n".join("人力资源意见"), ""), 6.10),
)


def dimensions(widths):
    return (0, *list(accumulate(widths))[:-1], TABLE_WIDTH)


def set_table_properties(table):
    table.autofit = False
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    spec = table._tbl.tblPr.find(qn("w:tblW"))
    spec.set(qn("w:type"), "dxa")
    spec.set(qn("w:w"), str(Cm(TABLE_WIDTH / 100).twips))
    borders = OxmlElement("w:tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        edge = OxmlElement(f"w:{side}")
        for name, value in (("val", "single"), ("sz", "4"), ("color", "000000")):
            edge.set(qn(f"w:{name}"), value)
        borders.append(edge)
    table._tbl.tblPr.insert_element_before(borders, "w:tblLayout")
    margins = OxmlElement("w:tblCellMar")
    for name in ("top", "left", "bottom", "right"):
        margin = OxmlElement(f"w:{name}")
        margin.set(qn("w:w"), str(Cm(0.08).twips))
        margin.set(qn("w:type"), "dxa")
        margins.append(margin)
    table._tbl.tblPr.insert_element_before(margins, "w:tblLook")


def fill_cell(cell, text, width, span):
    cell.width = Cm(width / 100)
    cell._tc.get_or_add_tcPr().grid_span = span
    cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
    paragraph = cell.paragraphs[0]
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.space_before = Pt(0)
    paragraph.paragraph_format.space_after = Pt(0)
    paragraph.paragraph_format.line_spacing = 1.0
    run = paragraph.add_run(text)
    run.font.name = "仿宋"
    run.font.size = Pt(15)
    run._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), "仿宋")


def solve(in_dir=Path("/workspace/input"), out_dir=Path("/workspace/output")):
    if not (in_dir / "image_001.jpg").is_file():
        raise FileNotFoundError(in_dir / "image_001.jpg")
    document = Document()
    page = document.sections[0]
    page.page_width, page.page_height = Cm(21), Cm(29.7)
    page.left_margin = page.right_margin = Cm(2.45)
    page.top_margin = page.bottom_margin = Cm(2)

    grid = sorted({edge for widths, _, _ in ROW_SPECS for edge in dimensions(widths)})
    grid_indices = {edge: index for index, edge in enumerate(grid)}
    table = document.add_table(rows=0, cols=len(grid) - 1)
    set_table_properties(table)
    for column, start, end in zip(table.columns, grid, grid[1:]):
        column.width = Twips(Cm(end / 100).twips - Cm(start / 100).twips)
    for widths, labels, height in ROW_SPECS:
        row = table.add_row()
        for cell in row._tr.tc_lst:
            row._tr.remove(cell)
        row.height = Cm(height)
        row.height_rule = WD_ROW_HEIGHT_RULE.AT_LEAST
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        edges = dimensions(widths)
        for width, label, start, end in zip(widths, labels, edges, edges[1:]):
            cell = _Cell(row._tr.add_tc(), table)
            # Row 3's stated widths sum to 16.0 cm. Its last, blank cell
            # uses the shared right-hand grid edge of the 16.1 cm form.
            fill_cell(cell, label, width, grid_indices[end] - grid_indices[start])

    out_dir.mkdir(parents=True, exist_ok=True)
    document.save(out_dir / "培训记录表.docx")


if __name__ == "__main__":
    solve(*(Path(arg) for arg in sys.argv[1:]))
