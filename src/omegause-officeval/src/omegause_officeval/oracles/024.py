"""Format the thesis tables, link citations and reduce whitespace around figures."""

import re
import sys
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, Twips


def element(tag, **attrs):
    node = OxmlElement("w:" + tag)
    for key, value in attrs.items():
        node.set(qn("w:" + key), str(value))
    return node


def format_table(table, number, width):
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    tbl_width = table._tbl.tblPr.find(qn("w:tblW"))
    tbl_width.set(qn("w:w"), str(width))
    tbl_width.set(qn("w:type"), "dxa")
    old = [col.width.twips for col in table.columns]
    widths = [round(width * size / sum(old)) for size in old]
    widths[-1] += width - sum(widths)
    for column, size in zip(table.columns, widths):
        column.width = Twips(size)
    for i, row in enumerate(table.rows):
        for j, cell in enumerate(row.cells):
            cell.width = Twips(widths[j])
            pr = cell._tc.get_or_add_tcPr()
            old_border = pr.find(qn("w:tcBorders"))
            if old_border is not None:
                pr.remove(old_border)
            borders = element("tcBorders")
            pr.append(borders)
            for edge in ("top", "bottom", "left", "right", "insideH", "insideV"):
                size = 0
                if edge == "top" and i == 0 or edge == "bottom" and i == len(table.rows) - 1:
                    size = 12
                elif edge == "bottom" and i == 0:
                    size = 6
                borders.append(
                    element(edge, val="single" if size else "nil", sz=size, color="000000")
                )
            for para in cell.paragraphs:
                for run in para.runs:
                    run.font.size = Pt(12 if number == 1 else 10.5)
                    if i == 0:
                        run.bold = True


def link_references(doc):
    paras = doc.paragraphs
    start = next(i for i, p in enumerate(paras) if "".join(p.text.split()) == "参考文献")
    next_id = (
        max((int(b.get(qn("w:id"))) for b in doc.element.iter(qn("w:bookmarkStart"))), default=0)
        + 1
    )
    anchors = {}
    for p in paras[start + 1 :]:
        m = re.match(r"^(\d+)\s+\S", p.text)
        if not m:
            break
        number = m[1]
        name = "ThesisRef" + number
        anchors[number] = name
        first = p.runs[0]._r
        first.addprevious(element("bookmarkStart", id=next_id, name=name))
        p._p.append(element("bookmarkEnd", id=next_id))
        next_id += 1
    for p in paras[:start]:
        for run in p.runs:
            m = re.fullmatch(r"\[(\d+)\]", run.text.strip())
            if not m or m[1] not in anchors:
                continue
            before = element("r")
            before.append(element("fldChar", fldCharType="begin"))
            instr = element("instrText")
            instr.set(qn("xml:space"), "preserve")
            instr.text = ' HYPERLINK \\l "' + anchors[m[1]] + '" '
            before.append(instr)
            before.append(element("fldChar", fldCharType="separate"))
            run._r.addprevious(before)
            after = element("r")
            after.append(element("fldChar", fldCharType="end"))
            run._r.addnext(after)
            run.font.superscript = True


def solve(inputs, output):
    (source,) = [p for p in inputs.glob("*.docx") if "模" not in p.stem]
    doc = Document(source)
    section = doc.sections[-1]
    width = round((section.page_width - section.left_margin - section.right_margin) / 635)
    for number, table in enumerate(doc.tables[1:], 1):
        format_table(table, number, width)
    link_references(doc)
    for shape in doc.inline_shapes:
        scale = min(1.0, Cm(12) / shape.width, Cm(4.8) / shape.height)
        shape.width = round(shape.width * scale)
        shape.height = round(shape.height * scale)
    for p in doc.paragraphs:
        if p._p.find(".//" + qn("w:drawing")) is not None:
            fmt = p.paragraph_format
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            fmt.space_before = Pt(2)
            fmt.space_after = Pt(2)
            fmt.keep_with_next = True
            fmt.line_spacing = 1.0
            fmt.page_break_before = False
        for run in p.runs:
            for t in run._r.findall(qn("w:t")):
                if not t.text:
                    continue
                text = re.sub(
                    r"(?<=[\u3400-\u9fff])([,;:!?])(?=[\u3400-\u9fff])",
                    lambda m: m[1].translate(str.maketrans(",;:!?", "，；：！？")),
                    t.text,
                )
                t.text = re.sub(
                    r"(?<=[A-Za-z0-9])([，；：？！])(?=[A-Za-z0-9])",
                    lambda m: m[1].translate(str.maketrans("，；：？！", ",;:?!")),
                    text,
                )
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
