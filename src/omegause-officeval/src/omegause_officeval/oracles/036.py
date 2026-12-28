"""Populate the released Word template with the statement's 48 dated records."""
from pathlib import Path
import re
import subprocess
import sys

from docx import Document
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_ROW_HEIGHT_RULE, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, Twips


def statement_rows(source):
    text = subprocess.run(["pdftotext", "-layout", str(source), "-"],
                          check=True, capture_output=True, text=True, timeout=30).stdout
    rows = []
    for page in text.split("\f"):
        header = next((line for line in page.splitlines() if "DEPOSIT ($)" in line), None)
        if header is None:
            continue
        deposit, balance = (header.index(title) for title in ("DEPOSIT ($)", "BALANCE ($)"))
        for line in page.splitlines():
            match = re.match(r"^\s*(\d{2} Dec\.)\s+(\S.*)$", line)
            if match is None:
                continue
            money = list(re.finditer(r"\$?\d[\d,]*\.\d{2}", line))
            if not money or money[-1].start() < balance:
                continue
            description = line[match.start(2):money[0].start()].strip()
            amounts = ["", "", ""]
            for value in money:
                column = 2 if value.start() >= balance else int(value.start() >= deposit)
                if amounts[column]:
                    raise ValueError(f"Duplicate amount column in {line}")
                amounts[column] = "$" + value.group().lstrip("$")
            rows.append((match.group(1), description, *amounts))
    if len(rows) != 48 or rows[0][1] != "Balance forward" or rows[-1][1] != "Closing totals":
        raise ValueError("The source must have the full ordered statement")
    return rows


def make_element(name, **fields):
    el = OxmlElement(f"w:{name}")
    for key, value in fields.items():
        el.set(qn(f"w:{key}"), str(value))
    return el


def fill(template, records, output):
    document = Document(template)
    table = document.tables[2]
    table.autofit = False
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    widths = (1043, 4728, 1738, 1530, 1391)
    for column, width in zip(table.columns, widths):
        column.width = Twips(width)
    table_size = table._tbl.tblPr.find(qn("w:tblW"))
    table_size.set(qn("w:type"), "dxa")
    table_size.set(qn("w:w"), str(sum(widths)))
    borders = table._tbl.tblPr.find(qn("w:tblBorders"))
    if borders is not None:
        table._tbl.tblPr.remove(borders)
    borders = make_element("tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        borders.append(make_element(side, val="nil"))
    table._tbl.tblPr.append(borders)
    header = table.rows[0]
    header._tr.get_or_add_trPr().append(make_element("tblHeader"))
    height = Pt(30)
    header.height = height
    header.height_rule = WD_ROW_HEIGHT_RULE.EXACTLY
    for cell, width in zip(header.cells, widths):
        cell.width = Twips(width)
    for record in records:
        row = table.add_row()
        row._tr.get_or_add_trPr().append(make_element("cantSplit"))
        row.height = height
        row.height_rule = WD_ROW_HEIGHT_RULE.EXACTLY
        for i, (cell, width, value) in enumerate(zip(row.cells, widths, record)):
            cell.width = Twips(width)
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            props = cell._tc.get_or_add_tcPr()
            borders = make_element("tcBorders")
            borders.append(make_element("bottom", val="single", sz=6, color="D8D8D8"))
            props.append(borders)
            margins = make_element("tcMar")
            for side, twips in (("top", 45), ("left", 80), ("bottom", 45), ("right", 80)):
                margins.append(make_element(side, w=twips, type="dxa"))
            props.append(margins)
            p = cell.paragraphs[0]
            p.paragraph_format.space_before = p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = Pt(12)
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT if i < 2 else WD_ALIGN_PARAGRAPH.RIGHT
            if value:
                run = p.add_run(value)
                run.font.name, run.font.size, run.font.bold = "Arial", Pt(10.5), i == 4
    output.parent.mkdir(parents=True, exist_ok=True)
    document.save(output)


if __name__ == "__main__":
    source = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/workspace/input")
    dest = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("/workspace/output")
    records = statement_rows(next(source.glob("*.pdf")))
    fill(next(source.glob("*.docx")), records, dest / "Income and Expense Record.docx")
