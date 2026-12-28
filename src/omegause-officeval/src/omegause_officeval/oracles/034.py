"""Format the released bilingual contract as an A4 PDF with paired clause tables."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from docx import Document
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt
from pypdf import PdfReader


def chinese(line):
    return bool(re.search(r"[\u3400-\u9fff]", line))


def join_lines(lines, zh=False):
    result = " ".join(lines)
    result = re.sub(r"(?<=_)\s+(?=_)", "", result)
    if zh:
        result = re.sub(r"(?<=[\u3400-\u9fff_])\s+(?=[\u3400-\u9fff_])", "", result)
    return result


def plain_pairs(lines):
    pieces = []
    for line in lines:
        if line.startswith("_"):
            pieces[-1][1].append(line)
        else:
            pieces.append((chinese(line), [line]))
    if len(pieces) % 2 or not all(not pieces[i][0] and pieces[i+1][0] for i in range(0,len(pieces),2)):
        raise ValueError(f"Unexpected bilingual paragraph ordering: {lines[0]}")
    return [(join_lines(zh, True), join_lines(en))
            for (_, en), (_, zh) in zip(pieces[::2], pieces[1::2])]


def source_sections(path):
    raw = "\n".join(page.extract_text() for page in PdfReader(path).pages)
    sections = [[line.strip() for line in part.splitlines() if line.strip()]
                for part in re.split(r"(?m)^\s*---\s*$", raw)]
    if len(sections) != 18:
        raise ValueError("Expected a preface, sixteen clauses and a signature section")
    preface, *clauses, signature = sections
    indexed = []
    for number, section in enumerate(clauses, 1):
        title_en, title_zh, *body = section
        if not title_en.startswith(f"Clause {number}:") or not chinese(title_zh):
            raise ValueError(f"Clause {number} heading mismatch")
        pieces = []
        for line in body:
            if re.match(r"^\d+\.\d+\s", line):
                pieces.append([line])
            else:
                pieces[-1].append(line)
        if len(pieces) % 2:
            raise ValueError(f"Unpaired subclause in clause {number}")
        rows = []
        for en, zh in zip(pieces[::2], pieces[1::2]):
            if chinese(en[0]) or not chinese(zh[0]) or en[0].split()[0] != zh[0].split()[0]:
                raise ValueError(f"Unpaired bilingual text at {en[0]}")
            rows.append((join_lines(zh, True), join_lines(en)))
        indexed.append(((title_zh, title_en), rows))
    return plain_pairs(preface), indexed, plain_pairs(signature)


def add_paragraph(paragraph, text, size=10.5, bold=False, keep_next=False):
    f = paragraph.paragraph_format
    f.space_after = f.space_before = Pt(0)
    f.line_spacing = 1.08
    f.keep_with_next = keep_next
    f.keep_together = True
    paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
    run = paragraph.add_run(text)
    run.font.name = "Liberation Sans"
    run.font.size = Pt(size)
    run.bold = bold
    run._element.rPr.rFonts.set(qn("w:eastAsia"), "Noto Sans CJK SC")
    return paragraph


def add_clause(document, title, rows):
    p=add_paragraph(document.add_paragraph(), title[0], size=12, bold=True, keep_next=True)
    p.paragraph_format.space_before = Pt(10)
    p=add_paragraph(document.add_paragraph(), title[1], size=12, bold=True, keep_next=True)
    p.paragraph_format.space_after = Pt(4)
    table=document.add_table(rows=1 + len(rows), cols=2)
    table.style="Table Grid"
    table.autofit=False
    for column in table.columns:
        column.width=Cm(9.82)
    margins=OxmlElement("w:tblCellMar")
    for side,m in (("top",75),("bottom",75),("left",95),("right",95)):
        v=OxmlElement(f"w:{side}")
        v.set(qn("w:w"),str(m))
        v.set(qn("w:type"),"dxa")
        margins.append(v)
    table._tbl.tblPr.append(margins)
    for i,(row, entry) in enumerate(zip(table.rows, [("中文","English"),*rows])):
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        for j,text in enumerate(entry):
            cell=row.cells[j]
            cell.width=Cm(9.82)
            cell.vertical_alignment=WD_CELL_VERTICAL_ALIGNMENT.TOP
            if j == 0 and text.startswith("6.1 "):
                text = re.sub(r"(?<=_)至(?=_)", "\n至", text, count=1)
            add_paragraph(cell.paragraphs[0],text,bold=i==0,keep_next=i<len(rows))


def render(source, output):
    preface, clauses, signatures = source_sections(source)
    document = Document()
    section=document.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    section.left_margin=section.right_margin=Cm(0.68)
    section.top_margin=Cm(1.8)
    section.bottom_margin=Cm(2.0)
    section.footer_distance=Cm(0.9)
    footer=section.footer.paragraphs[0]
    footer.alignment=WD_ALIGN_PARAGRAPH.CENTER
    number=OxmlElement("w:fldSimple")
    number.set(qn("w:instr"),"PAGE")
    footer._p.append(number)
    for i,pair in enumerate(preface):
        for lang,text in enumerate(pair):
            size = 15.5 if i == 0 else 9.5 if "Authorized Representative:" in text else 10.5
            p=add_paragraph(document.add_paragraph(),text,size=size,
                            bold=i==0,keep_next=lang==0 or i==0)
            if lang:
                p.paragraph_format.space_after=Pt(8 if i==0 else 4)
    for title, rows in clauses:
        add_clause(document,title,rows)
    for i,pair in enumerate(signatures):
        for lang,text in enumerate(pair):
            p=add_paragraph(document.add_paragraph(),text,size=11,
                            bold=i==0,keep_next=i < len(signatures)-1 or lang == 0)
            if i==0 and lang==0:
                p.paragraph_format.page_break_before = True
                p.paragraph_format.space_before=Pt(12)
            if lang:
                p.paragraph_format.space_after=Pt(5)
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        work=Path(tmp)
        docx=work/"Bilingual Service Contract.docx"
        document.save(docx)
        subprocess.run(["soffice",f"-env:UserInstallation={(work/'profile').as_uri()}",
                        "--headless","--convert-to","pdf","--outdir",str(output),str(docx)],
                       check=True, timeout=90)
    if not (output/"Bilingual Service Contract.pdf").is_file():
        raise RuntimeError("The PDF export did not create a deliverable")


if __name__=="__main__":
    base=Path(sys.argv[1]) if len(sys.argv)>1 else Path("/workspace/input")
    output=Path(sys.argv[2]) if len(sys.argv)>2 else Path("/workspace/output")
    render(next(base.glob("*.pdf")),output)
