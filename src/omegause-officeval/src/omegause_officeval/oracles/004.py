"""Apply the supplied formatting to the two editable internship documents."""

import re
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Pt

REPORT_TITLE_RE = re.compile(r"^题\s*目\s*[：:]")
L1_RE = re.compile(r"^[一二三四五六七八九十]\s*、")
L2_RE = re.compile(r"^[（(][一二三四五六七八九十][)）]")
SIGN_LABEL_RE = re.compile(r"^(指导教师签名|日期|成绩评定|二级学院)")
FORM_SIGN_RE = re.compile(
    r"(实习评分|最终实习成绩|实习单位负责人|指导教师签名|签章|年\s*\d*\s*月)"
)


def norm(text: str) -> str:
    return re.sub(r"[\s　]", "", text or "")


def p_jc(para):
    pPr = para._element.find(qn("w:pPr"))
    jc = pPr.find(qn("w:jc")) if pPr is not None else None
    return jc.get(qn("w:val")) if jc is not None else None


def clear_indent(para) -> None:
    pPr = para._element.find(qn("w:pPr"))
    ind = pPr.find(qn("w:ind")) if pPr is not None else None
    if ind is not None:
        pPr.remove(ind)


def set_first_line_2chars(para, font_pt: float) -> None:
    para.paragraph_format.first_line_indent = Pt(2 * font_pt)
    ind = para._element.pPr.find(qn("w:ind"))
    for attr in (
        "w:hanging",
        "w:hangingChars",
        "w:left",
        "w:leftChars",
        "w:right",
        "w:rightChars",
    ):
        ind.attrib.pop(qn(attr), None)
    ind.set(qn("w:firstLineChars"), "200")
    ind.set(qn("w:firstLine"), str(int(round(2 * font_pt * 20))))


def set_line_multiple(para, mult: float) -> None:
    para.paragraph_format.line_spacing = mult
    sp = para._element.pPr.find(qn("w:spacing"))
    sp.set(qn("w:line"), str(int(round(mult * 240))))
    sp.set(qn("w:lineRule"), "auto")


def style_run(
    run, east_asia: str, size_pt: float, ascii_font: str = "Times New Roman", bold=None
) -> None:
    run.font.name = ascii_font
    run.font.size = Pt(size_pt)
    if bold is not None:
        run.font.bold = bold
    rPr = run._element.rPr
    rFonts = rPr.rFonts
    rFonts.set(qn("w:eastAsia"), east_asia)
    rFonts.set(qn("w:ascii"), ascii_font)
    rFonts.set(qn("w:hAnsi"), ascii_font)
    for attr in (
        "w:hint",
        "w:asciiTheme",
        "w:hAnsiTheme",
        "w:eastAsiaTheme",
        "w:cstheme",
    ):
        rFonts.attrib.pop(qn(attr), None)
    szCs = rPr.find(qn("w:szCs"))
    if szCs is not None:
        szCs.set(qn("w:val"), str(int(round(size_pt * 2))))


def format_report(doc: Document) -> None:
    paras = list(doc.paragraphs)
    title_idx = [
        i for i, p in enumerate(paras) if REPORT_TITLE_RE.match(p.text.strip())
    ]
    cover_title_i = title_idx[0] if title_idx else -1
    body_title_i = title_idx[-1] if len(title_idx) >= 2 else -1
    school_i = max(
        (
            i
            for i, p in enumerate(paras)
            if norm(p.text) == "江淮文理学院人文与教育学院"
        ),
        default=-1,
    )
    cover_end = max(cover_title_i, school_i)
    if body_title_i >= 0 and cover_end >= body_title_i:
        cover_end = body_title_i - 1

    for i, p in enumerate(paras[: cover_end + 1]):
        t = p.text.strip()
        if norm(t) == "实习报告":
            for r in p.runs:
                style_run(r, "宋体", 22, bold=True)
            clear_indent(p)
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        elif i == cover_title_i:
            for r in p.runs:
                style_run(r, "黑体", 16, ascii_font="黑体", bold=True)
        elif t.startswith(("实习单位", "实习日期")):
            sep = "：" if "：" in p.text else ":"
            prefix, found, suffix = p.text.partition(sep)
            for r in list(p.runs):
                p._element.remove(r._element)
            r1 = p.add_run(prefix + found)
            style_run(r1, "宋体", 14, bold=False)
            r1.font.underline = False
            r2 = p.add_run(suffix if suffix else "    ")
            style_run(r2, "宋体", 14, bold=False)
            r2.font.underline = True
            clear_indent(p)
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            set_line_multiple(p, 1.5)

    for i, p in enumerate(paras):
        if i <= cover_end or i == body_title_i:
            continue
        t = p.text.strip()
        if (
            not t
            or norm(t) == "个人情况与实习安排"
            or t.startswith("指导教师评语")
            or SIGN_LABEL_RE.match(t)
        ):
            continue
        if L1_RE.match(t) or L2_RE.match(t):
            pt = 15 if L1_RE.match(t) else 14
            for r in p.runs:
                style_run(r, "黑体", pt, ascii_font="黑体", bold=True)
            clear_indent(p)
            if p_jc(p) not in (None, "left", "start"):
                p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        else:
            for r in p.runs:
                style_run(r, "宋体", 14, bold=False)
            if p_jc(p) not in (None, "left", "start"):
                p.alignment = WD_ALIGN_PARAGRAPH.LEFT
            set_first_line_2chars(p, 14)
            set_line_multiple(p, 1.1)

    for cell in doc.tables[0].rows[0].cells[:2]:
        for paragraph in cell.paragraphs:
            for run in paragraph.runs:
                style_run(run, "宋体", 10.5)
    for row in doc.tables[-1].rows:
        for cell, alignment in zip(
            row.cells, (WD_ALIGN_PARAGRAPH.RIGHT, WD_ALIGN_PARAGRAPH.LEFT)
        ):
            for paragraph in cell.paragraphs:
                paragraph.alignment = alignment


def format_appraisal(doc: Document) -> None:
    tbl = next((t for t in doc.tables if len(t.rows) >= 6), doc.tables[0])
    for row in tbl.rows:
        cells, seen = [], set()
        for c in row.cells:
            if c._tc not in seen:
                seen.add(c._tc)
                cells.append(c)
        if not cells:
            continue
        label = norm("".join(p.text for p in cells[0].paragraphs))
        if label in ("实习单位评价", "教学单位评价意见", "自我评价", "备注"):
            for p in cells[0].paragraphs:
                if p.text.strip():
                    for r in p.runs:
                        style_run(r, "宋体", 14)
                    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            if len(cells) < 2:
                continue
            for p in cells[1].paragraphs:
                t = p.text.strip()
                if not t:
                    continue
                if label == "备注":
                    for r in p.runs:
                        style_run(r, "宋体", 14, bold=False)
                    if p_jc(p) not in (None, "left", "start"):
                        p.alignment = WD_ALIGN_PARAGRAPH.LEFT
                    set_line_multiple(p, 1.0)
                elif label == "自我评价" or not FORM_SIGN_RE.search(t):
                    for r in p.runs:
                        style_run(r, "宋体", 12, bold=False)
                    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    set_first_line_2chars(p, 12)
                    set_line_multiple(p, 1.0)
        else:
            for c in cells:
                for p in c.paragraphs:
                    if p.text.strip():
                        for r in p.runs:
                            style_run(r, "宋体", 14)
                        clear_indent(p)
                        p.alignment = WD_ALIGN_PARAGRAPH.CENTER


def main():
    source = Path("/workspace/input")
    output = Path("/workspace/output")
    for name, formatter in (
        ("毕业实习报告.docx", format_report),
        ("毕业实习鉴定表.docx", format_appraisal),
    ):
        document = Document(source / name)
        formatter(document)
        document.save(output / name)


if __name__ == "__main__":
    main()
