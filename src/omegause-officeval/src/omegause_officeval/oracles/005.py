"""Format the embedded course report, keep its original cover together and number the main text from page one."""

import copy
import os
import re
import sys

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt
from docx.text.run import Run

XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
HEADER_TEXT = "云岭数字技术学院本科课程设计报告"
CHAP_RE = re.compile(r"^第[一二三四五六七八九十百]+章")
L1_RE = re.compile(r"^\d+\.\d+(?!\.\d)")
L2_RE = re.compile(r"^\d+\.\d+\.\d+(?!\.\d)")
L3_RE = re.compile(r"^\d+\.\d+\.\d+\.\d+")
CAP_RE = re.compile(r"^(图|表)\s*\d+")


def norm(text):
    return re.sub(r"[\s\u3000\xa0]+", "", text or "")


def iter_text_runs(el):
    for ch in el:
        if ch.tag in (qn("w:drawing"), qn("w:pict")):
            continue
        if ch.tag == qn("w:r"):
            yield ch
        else:
            yield from iter_text_runs(ch)


def set_run_font(para, r_el, font_name, size_pt, bold=False):
    r = Run(r_el, para)
    r.font.name = font_name
    r.font.size = Pt(size_pt)
    r.font.bold = bold
    rf = r_el.get_or_add_rPr().get_or_add_rFonts()
    for attr in ("w:eastAsia", "w:ascii", "w:hAnsi", "w:cs"):
        rf.set(qn(attr), font_name)
    for th in ("w:eastAsiaTheme", "w:asciiTheme", "w:hAnsiTheme", "w:cstheme"):
        rf.attrib.pop(qn(th), None)


def format_para(para, font_name, size_pt, align=None, space_pt=0):
    for r_el in iter_text_runs(para._p):
        set_run_font(para, r_el, font_name, size_pt, bold=False)
    pf = para.paragraph_format
    if align is not None:
        pf.alignment = align
    has_draw = (
        para._p.find(".//" + qn("w:drawing")) is not None
        or para._p.find(".//" + qn("w:pict")) is not None
    )
    if not has_draw:
        pf.line_spacing_rule = WD_LINE_SPACING.EXACTLY
        pf.line_spacing = Pt(22)
        pf.space_before = Pt(space_pt)
        pf.space_after = Pt(space_pt)


def strip_preceding_breaks(paras, split_idx):
    for p in [paras[split_idx]]:
        for pb in list(p._p.findall(".//" + qn("w:pageBreakBefore"))):
            pb.getparent().remove(pb)
    j = split_idx - 1
    while (
        j >= 0
        and not paras[j].text.strip()
        and paras[j]._p.find(".//" + qn("w:drawing")) is None
    ):
        for pb in list(paras[j]._p.findall(".//" + qn("w:pageBreakBefore"))):
            pb.getparent().remove(pb)
        for br in list(paras[j]._p.findall(".//" + qn("w:br"))):
            if br.get(qn("w:type")) == "page":
                br.getparent().remove(br)
        j -= 1


def ensure_page_break(paras, idx):
    if paras[idx]._p.find(".//" + qn("w:pageBreakBefore")) is not None:
        return
    j = idx - 1
    while j >= 0 and not paras[j].text.strip():
        if any(
            b.get(qn("w:type")) == "page"
            for b in paras[j]._p.findall(".//" + qn("w:br"))
        ):
            return
        j -= 1
    paras[idx].paragraph_format.page_break_before = True


def clean_sectpr(sp):
    for tag in ("w:headerReference", "w:footerReference", "w:pgNumType", "w:titlePg"):
        for el in list(sp.findall(qn(tag))):
            sp.remove(el)
    return sp


def setup_report_hf(sec):
    sec.header.is_linked_to_previous = False
    hp = sec.header.paragraphs[0]
    hp.text = ""
    hp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    hr = hp.add_run(HEADER_TEXT)
    set_run_font(hp, hr._r, "宋体", 10.5, bold=False)
    pPr = hp._p.get_or_add_pPr()
    for old in list(pPr.findall(qn("w:pBdr"))):
        pPr.remove(old)
    pBdr = OxmlElement("w:pBdr")
    btm = OxmlElement("w:bottom")
    for k, v in (
        ("w:val", "single"),
        ("w:sz", "11"),
        ("w:space", "1"),
        ("w:color", "auto"),
    ):
        btm.set(qn(k), v)
    pBdr.append(btm)
    jc = pPr.find(qn("w:jc"))
    pPr.insert(list(pPr).index(jc), pBdr) if jc is not None else pPr.append(pBdr)

    sec.footer.is_linked_to_previous = False
    fp = sec.footer.paragraphs[0]
    fp.text = ""
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for kind, val in (
        ("fld", "begin"),
        ("instr", " PAGE "),
        ("fld", "separate"),
        ("txt", "1"),
        ("fld", "end"),
    ):
        fr = fp.add_run(val if kind == "txt" else "")
        set_run_font(fp, fr._r, "宋体", 10.5, bold=False)
        if kind == "fld":
            fc = OxmlElement("w:fldChar")
            fc.set(qn("w:fldCharType"), val)
            fr._r.append(fc)
        elif kind == "instr":
            it = OxmlElement("w:instrText")
            it.set(XML_SPACE, "preserve")
            it.text = val
            fr._r.append(it)

    pgNum = OxmlElement("w:pgNumType")
    pgNum.set(qn("w:fmt"), "decimal")
    pgNum.set(qn("w:start"), "1")
    pgMar = sec._sectPr.find(qn("w:pgMar"))
    sec._sectPr.insert(
        list(sec._sectPr).index(pgMar) + 1, pgNum
    ) if pgMar is not None else sec._sectPr.append(pgNum)


def solve(in_path="/workspace/input", out_path="/workspace/output"):
    if os.path.isfile(in_path):
        in_docx = in_path
    else:
        pref = os.path.join(in_path, "综合设计指导书.docx")
        cands = sorted(
            f
            for f in os.listdir(in_path)
            if f.lower().endswith(".docx") and not f.startswith("~$")
        )
        in_docx = pref if os.path.isfile(pref) else os.path.join(in_path, cands[0])
    if out_path.lower().endswith(".docx"):
        os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
        out_docx = out_path
    else:
        os.makedirs(out_path, exist_ok=True)
        out_docx = os.path.join(out_path, os.path.basename(in_docx))

    doc = Document(in_docx)
    paras = doc.paragraphs

    rep_lo = next(
        i
        for i, p in enumerate(paras)
        if norm(p.text) == "《工程实践与算法应用综合设计》"
    )
    cov_start = next(
        (
            j
            for j in range(max(0, rep_lo - 4), rep_lo)
            if norm(paras[j].text) == "云岭数字技术学院"
        ),
        rep_lo,
    )
    expl_idx = next(
        i for i in range(rep_lo + 1, len(paras)) if norm(paras[i].text) == "说明"
    )
    expl_start = next(
        (
            j
            for j in range(max(rep_lo + 2, expl_idx - 3), expl_idx)
            if norm(paras[j].text) == "本科设计报告"
        ),
        expl_idx,
    )
    toc_idx = next(
        i for i in range(expl_idx + 1, len(paras)) if norm(paras[i].text) == "目录"
    )
    zw_idx = next(
        i
        for i in range(toc_idx + 1, len(paras))
        if CHAP_RE.match(norm(paras[i].text))
        and not re.search(r"\d+$", norm(paras[i].text))
    )

    body_sect = clean_sectpr(doc.sections[-1]._sectPr)
    # The crest immediately preceding the school name belongs on the report cover.
    paragraph_index = cov_start - 1
    while paragraph_index >= 0 and not paras[paragraph_index].text.strip():
        if paras[paragraph_index]._p.find(".//" + qn("w:drawing")) is not None:
            cov_start = paragraph_index
            break
        paragraph_index -= 1
    for split_at in (cov_start, expl_start, zw_idx):
        strip_preceding_breaks(paras, split_at)
        preceding = split_at - 1
        while preceding >= 0 and not paras[preceding].text.strip():
            if paras[preceding]._p.find(".//" + qn("w:sectPr")) is not None:
                break
            preceding -= 1
        else:
            paras[split_at - 1]._p.get_or_add_pPr().append(
                clean_sectpr(copy.deepcopy(body_sect))
            )

    secs = doc.sections
    for sec in secs[1:]:
        sec.start_type = WD_SECTION.NEW_PAGE
        sec.page_width, sec.page_height = Mm(210), Mm(297)
        sec.left_margin, sec.right_margin = Mm(30), Mm(25)
        sec.top_margin, sec.bottom_margin = Mm(30), Mm(25)
        sec.header_distance, sec.footer_distance = Mm(15), Mm(15)
    for sec in secs[:2]:
        sec.header.is_linked_to_previous = False
        sec.footer.is_linked_to_previous = False
        for hf in (sec.header, sec.footer):
            for p in hf.paragraphs:
                p.text = ""
                for st in list(p._p.get_or_add_pPr().findall(qn("w:pStyle"))):
                    st.getparent().remove(st)
    for sec in secs[2:]:
        setup_report_hf(sec)

    format_para(paras[toc_idx], "黑体", 18, WD_ALIGN_PARAGRAPH.CENTER, space_pt=6)
    ensure_page_break(paras, toc_idx)
    for i in range(toc_idx + 1, zw_idx):
        if paras[i].text.strip():
            format_para(paras[i], "宋体", 12, space_pt=0)

    for i in range(zw_idx, len(paras)):
        raw = paras[i].text.strip()
        if not raw:
            continue
        nt = norm(raw)
        if CHAP_RE.match(nt):
            format_para(paras[i], "黑体", 18, WD_ALIGN_PARAGRAPH.CENTER, space_pt=6)
        elif nt in ("结论", "参考文献", "参考资料", "附录"):
            format_para(paras[i], "黑体", 18, WD_ALIGN_PARAGRAPH.CENTER, space_pt=6)
            if nt == "附录":
                ensure_page_break(paras, i)
        elif L3_RE.match(nt) and len(nt) <= 30:
            format_para(paras[i], "黑体", 12, WD_ALIGN_PARAGRAPH.LEFT, space_pt=0)
        elif L2_RE.match(nt) and len(nt) <= 30:
            format_para(paras[i], "黑体", 14, WD_ALIGN_PARAGRAPH.LEFT, space_pt=2)
        elif L1_RE.match(nt) and len(nt) <= 30:
            format_para(paras[i], "黑体", 15, WD_ALIGN_PARAGRAPH.LEFT, space_pt=3)
        elif CAP_RE.match(raw):
            format_para(paras[i], "宋体", 12, WD_ALIGN_PARAGRAPH.CENTER, space_pt=0)
        else:
            format_para(paras[i], "宋体", 12, space_pt=0)

    body_els = list(doc.element.body)
    zw_pos = body_els.index(paras[zw_idx]._p)
    for tbl in doc.tables:
        if body_els.index(tbl._tbl) > zw_pos:
            for cell in tbl._cells:
                for p in cell.paragraphs:
                    for r_el in iter_text_runs(p._p):
                        r = Run(r_el, p)
                        sz = r.font.size.pt if r.font.size else 10.5
                        set_run_font(p, r_el, "宋体", sz, bold=bool(r.font.bold))

    doc.save(out_docx)


if __name__ == "__main__":
    solve(
        sys.argv[1] if len(sys.argv) > 1 else "/workspace/input",
        sys.argv[2] if len(sys.argv) > 2 else "/workspace/output",
    )
