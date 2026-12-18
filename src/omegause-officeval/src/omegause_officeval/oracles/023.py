"""Paginate the supplied thesis and rebuild its live contents and caption indexes."""
from copy import deepcopy
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from docx import Document
from docx.enum.table import WD_ROW_HEIGHT_RULE
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, Twips
from docx.text.paragraph import Paragraph


def element(tag, **attrs):
    node = OxmlElement(f"w:{tag}")
    for key, value in attrs.items():
        node.set(qn(f"w:{key}"), str(value))
    return node


def replace(parent, tag, **attrs):
    old = parent.find(qn(f"w:{tag}"))
    node = element(tag, **attrs)
    if old is None:
        parent.append(node)
    else:
        parent.replace(old, node)
    return node


def field_marker(paragraph, kind, size=None):
    run = paragraph.add_run()
    if size is not None:
        run.font.size = Pt(size)
    run._r.append(element("fldChar", fldCharType=kind))


def begin_field(paragraph, code, size=None):
    field_marker(paragraph, "begin", size)
    instruction = element("instrText")
    instruction.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    instruction.text = f" {code} "
    run = paragraph.add_run()
    if size is not None:
        run.font.size = Pt(size)
    run._r.append(instruction)
    field_marker(paragraph, "separate", size)


def field(paragraph, code, value, size=None):
    begin_field(paragraph, code, size)
    result = paragraph.add_run(value)
    if size is not None:
        result.font.size = Pt(size)
    field_marker(paragraph, "end", size)
    return result


def bookmark(paragraph, name, number):
    index = 1 if paragraph._p.pPr is not None else 0
    paragraph._p.insert(index, element("bookmarkStart", id=number, name=name))
    paragraph._p.append(element("bookmarkEnd", id=number))


def set_folios(doc, paragraphs):
    # Put the break at the end of the unnumbered acknowledgments.
    boundary = paragraphs[40]
    boundary.clear()
    boundary._p.get_or_add_pPr().append(deepcopy(doc.sections[2]._sectPr))
    for index, section in enumerate(doc.sections):
        props = section._sectPr
        for tag in ("footerReference", "titlePg"):
            for node in props.findall(qn(f"w:{tag}")):
                props.remove(node)
        if index < 3:
            for node in props.findall(qn("w:pgNumType")):
                props.remove(node)
            continue
        replace(props, "pgNumType", fmt="upperRoman" if index == 3 else "decimal", start=1)
        section.footer.is_linked_to_previous = False
        footer = section.footer.paragraphs[0]
        footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
        footer.paragraph_format.space_after = Pt(0)
        footer.paragraph_format.space_before = Pt(0)
        field(footer, "PAGE", "I" if index == 3 else "1", 9)
    update = doc.settings.element.find(qn("w:updateFields"))
    if update is not None:
        update.set(qn("w:val"), "false")


def remove(paragraph):
    paragraph._p.getparent().remove(paragraph._p)


def layout(doc):
    paragraphs = doc.paragraphs
    set_folios(doc, paragraphs)
    # Reduce non-content spacing without touching the cover typography or body text.
    for index in (1, 3, 6, 13, 42, 47, 49, 54, 84, *range(86, 99)):
        remove(paragraphs[index])
    for index in (*range(56, 84), *range(100, 103), *range(195, len(paragraphs))):
        remove(paragraphs[index])

    for index in (48, 55, 85, 99):
        paragraphs[index].paragraph_format.page_break_before = True
    for index in (43, 44, 45, 46, 50, 51, 52, 53):
        paragraphs[index].paragraph_format.line_spacing = 1.25

    toc = [(paragraphs[i], 1) for i in (41, 48, 55, 85, 99)]
    tables, figures = [], []
    for p in paragraphs[104:195]:
        text = p.text
        if re.match(r"^第[一二三四五]章", text) or text == "參考文獻":
            toc.append((p, 1))
        elif re.match(r"^\d+\.\d+\s", text):
            toc.append((p, 2))
        elif match := re.fullmatch(r"([表圖]\s+\d+-)(\d+)(.+)", text):
            prefix, number, title = match.groups()
            p.clear()
            p.add_run(prefix)
            field(p, f"SEQ {prefix[0]} \\r {number}", number)
            p.add_run(title)
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            (tables if prefix.startswith("表") else figures).append((p, 1))

    heading_levels = {p._p: level - 1 for p, level in toc}
    for p in doc.paragraphs:
        props = p._p.get_or_add_pPr()
        if p._p in heading_levels or props.find(qn("w:outlineLvl")) is not None or not p.text.strip():
            replace(props, "outlineLvl", val=heading_levels.get(p._p, 9))
    for picture in (109, 148, 155):
        paragraphs[picture].paragraph_format.keep_with_next = True
    for index, ((caption, _), table) in enumerate(zip(tables, doc.tables, strict=True)):
        large = index == 3
        caption.paragraph_format.keep_with_next = True
        caption.paragraph_format.page_break_before = large
        if large:
            header_pr = table.rows[0]._tr.get_or_add_trPr()
            replace(header_pr, "tblHeader", val="true")
            # Give the model names room to stay on one line and keep all seven
            # columns within the existing page margins.
            widths = [Pt(width) for width in (31, 113, 65, 55, 45, 57, 65)]
            table.autofit = False
            for column, width in zip(table.columns, widths, strict=True):
                column.width = width
        for i, row in enumerate(table.rows):
            replace(row._tr.get_or_add_trPr(), "cantSplit")
            keep = (not large and i < len(table.rows) - 1) or (large and i == len(table.rows) - 1)
            if large:
                row.height = Pt(24)
                row.height_rule = WD_ROW_HEIGHT_RULE.AT_LEAST
            for j, cell in enumerate(row.cells):
                if large:
                    cell.width = widths[j]
                for p in cell.paragraphs:
                    p.paragraph_format.keep_with_next = keep
                    if large:
                        p.paragraph_format.line_spacing = 1.15
                        p.paragraph_format.space_before = Pt(2)
                        p.paragraph_format.space_after = Pt(2)

    return [
        (paragraphs[55], 'TOC \\o "1-2" \\h \\u', toc),
        (paragraphs[85], 'TOC \\c "表" \\h', tables),
        (paragraphs[99], 'TOC \\c "圖" \\h', figures),
    ]


def add_index(doc, heading, code, items, number):
    anchor = heading._p
    rows = []
    for i, (destination, level) in enumerate(items):
        number += 1
        target = f"_ThesisIndex{number}"
        bookmark(destination, target, number)
        node = element("p")
        anchor.addnext(node)
        anchor = node
        p = Paragraph(node, heading._parent)
        p.style = doc.styles[f"toc {level}"]
        fmt = p.paragraph_format
        fmt.space_before = Pt(0)
        fmt.space_after = Pt(0)
        fmt.line_spacing = 1.45
        fmt.tab_stops.add_tab_stop(Twips(8600), WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)
        if level == 2:
            fmt.left_indent = Pt(22)
            p._p.pPr.ind.set(qn("w:leftChars"), "200")
        if i == 0:
            begin_field(p, code)
        begin_field(p, f"HYPERLINK \\l {target}")
        p.add_run(destination.text)
        p.add_run("\t")
        page = field(p, f"PAGEREF {target} \\h", "1")
        field_marker(p, "end")
        if i == len(items) - 1:
            field_marker(p, "end")
        rows.append((destination.text, page))
    return number, rows


def compact(value):
    return re.sub(r"\s+", "", value)


def rendered_pages(docx_file):
    with TemporaryDirectory(prefix="officeval023-") as temporary:
        directory = Path(temporary)
        subprocess.run(
            ["soffice", f"-env:UserInstallation={(directory / 'profile').as_uri()}",
             "--headless", "--convert-to", "pdf", "--outdir", str(directory), str(docx_file)],
            check=True, stdout=subprocess.DEVNULL, timeout=120,
        )
        output = subprocess.check_output(
            ["pdftotext", "-layout", str(directory / f"{docx_file.stem}.pdf"), "-"],
            text=True, timeout=30,
        )
    pages = []
    for page in output.split("\f"):
        lines = [compact(line) for line in page.splitlines() if line.strip()]
        if lines and re.fullmatch(r"\d+|[IVXLCDM]+", lines[-1]):
            pages.append((lines[-1], set(lines[:-1])))
    return pages


def main():
    docx_file, = Path("/workspace/input").glob("*.docx")
    destination = Path("/workspace/output") / docx_file.name
    destination.parent.mkdir(parents=True, exist_ok=True)
    doc = Document(docx_file)
    number = 1 + max((int(n.get(qn("w:id"))) for n in doc.element.iter(qn("w:bookmarkStart"))), default=0)
    entries = []
    for heading, code, items in layout(doc):
        number, rows = add_index(doc, heading, code, items, number)
        entries.extend(rows)
    doc.save(destination)
    pages = rendered_pages(destination)
    for label, item in entries:
        matches = [number for number, lines in pages if compact(label) in lines]
        if len(matches) != 1:
            raise ValueError(f"Could not locate the unique rendered heading {label!r}: {matches}")
        item.text = matches[0]
    doc.save(destination)


if __name__ == "__main__":
    main()
