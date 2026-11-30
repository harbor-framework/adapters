"""Format the nine released statistical tables using the document's example."""

import re
import sys
from copy import deepcopy
from pathlib import Path

from docx import Document
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_ROW_HEIGHT_RULE
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, Twips


def parse_table(table):
    lines = [
        [p.text.strip() for cell in row._tr.tc_lst for p in cell.p_lst if p.text.strip()]
        for row in table.rows
    ]
    group_titles = re.split(r"\s{2,}", " ".join(lines[0]))
    headers = " ".join(lines[1]).replace("F 值", "F值").split()
    has_dimension = headers[0] == "维度"
    expected_fields = len(headers)
    if len(group_titles) * 2 + 3 != expected_fields:
        raise ValueError(f"Unexpected statistical headers {headers}")

    data = [line.split() for line in lines[2]]
    if not has_dimension:
        # In table 5-12 the first data row spans two source paragraphs.
        data = [data[0] + data[1], data[2]]
    pair_size = 2 if has_dimension else 3
    if len(data) % 2 or any(len(row) != (expected_fields if i % 2 == 0 else pair_size)
                           for i, row in enumerate(data)):
        raise ValueError("The source statistics do not form complete pairs")
    return group_titles, headers, data, has_dimension


def set_cell(cell, text, keep_with_next):
    cell.text = text
    cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
    paragraph = cell.paragraphs[0]
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fmt = paragraph.paragraph_format
    fmt.first_line_indent = Pt(0)
    fmt.space_before = Pt(0)
    fmt.space_after = Pt(0)
    fmt.keep_with_next = keep_with_next
    run = paragraph.runs[0] if paragraph.runs else paragraph.add_run()
    run.font.name = "Times New Roman"
    run._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), "宋体")
    run.font.size = Pt(9)


def replace_table(document, original, example, text_width):
    groups, headers, data, has_dimension = parse_table(original)
    columns = len(headers)
    table = document.add_table(rows=len(data) + 2, cols=columns)
    properties = deepcopy(example._tbl.tblPr)
    table._tbl.replace(table._tbl.tblPr, properties)

    example_widths = [column.width.twips for column in example.columns]
    widths = example_widths[:3] + (example_widths[-2:] if columns == 5 else example_widths[3:])
    if columns == 7:
        # The six-character dimension labels and the significance heading
        # need more space than the values in the sample's first and last cells.
        widths[0], widths[-1] = Cm(2.50).twips, Cm(2.40).twips
    total = sum(widths)
    for index, width in enumerate(widths):
        dimension = Twips(round(text_width * width / total))
        table.columns[index].width = dimension
        for row in table.rows:
            row.cells[index].width = dimension

    for index, row in enumerate(table.rows):
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        for cell in row.cells:
            set_cell(cell, "", index < len(table.rows) - 1)

    example_group = example.rows[0].cells[3]._tc.tcPr
    border = example_group.find(qn("w:tcBorders"))
    for index, title in enumerate(groups):
        col = 3 + index * 2
        label = table.cell(0, col).merge(table.cell(0, col + 1))
        set_cell(label, title, True)
        label._tc.tcPr.insert_element_before(deepcopy(border), "w:vAlign")
    for col, label in enumerate(headers):
        set_cell(table.cell(1, col), label, True)

    for offset in range(0, len(data), 2):
        first = offset + 2
        second = first + 1
        table.rows[first].height = Cm(0.69)
        table.rows[first].height_rule = WD_ROW_HEIGHT_RULE.AT_LEAST
        merged_cols = ([0] if has_dimension else []) + list(range(3, columns))
        for col, value in enumerate(data[offset]):
            cell = table.cell(first, col)
            if col in merged_cols:
                cell = cell.merge(table.cell(second, col))
            set_cell(cell, value, True)
        for col, value in enumerate(data[offset + 1], start=int(has_dimension)):
            set_cell(table.cell(second, col), value, second < len(table.rows) - 1)

    original._tbl.getparent().replace(original._tbl, table._tbl)


def solve(in_dir=Path("/workspace/input"), out_dir=Path("/workspace/output")):
    source = in_dir / "项目式协作学习统计表.docx"
    document = Document(source)
    *tables, example = document.tables
    if len(tables) != 9:
        raise ValueError("Expected nine statistical tables and their formatting example")
    page = document.sections[0]
    text_width = (page.page_width - page.left_margin - page.right_margin) / 635
    for table in tables:
        replace_table(document, table, example, text_width)
    for caption in document.paragraphs:
        if caption.text.startswith("表5-"):
            caption.paragraph_format.keep_with_next = True

    out_dir.mkdir(parents=True, exist_ok=True)
    document.save(out_dir / source.name)


if __name__ == "__main__":
    solve(*(Path(arg) for arg in sys.argv[1:]))
