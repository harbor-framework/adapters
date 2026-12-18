"""Rebuild the three-level contents field and cache page numbers from the rendered thesis."""

import copy
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unicodedata import normalize

from docx import Document
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.text.paragraph import Paragraph
from pypdf import PdfReader

TARGET_NAME = "幼儿园自然探究活动课程设计.docx"
_WS_RE = re.compile(r"[\s　\xa0]+")
_LVL1_RE = re.compile(r"^[一二三四五六七八九十]+[\.．、]")
_LVL2_RE = re.compile(r"^[（(][一二三四五六七八九十]+[)）]")
_PPR_AFTER_OL = {
    qn("w:divId"),
    qn("w:cnfStyle"),
    qn("w:rPr"),
    qn("w:sectPr"),
    qn("w:pPrChange"),
}


def nows(s):
    return _WS_RE.sub("", s or "")


def make_rpr(east_asia, ascii_font, half_pt):
    return parse_xml(
        f"<w:rPr {nsdecls('w')}>"
        f'<w:rFonts w:ascii="{ascii_font}" w:hAnsi="{ascii_font}" w:eastAsia="{east_asia}"/>'
        f'<w:b w:val="0"/><w:bCs w:val="0"/>'
        f'<w:sz w:val="{half_pt}"/><w:szCs w:val="{half_pt}"/>'
        f"</w:rPr>"
    )


def make_toc_ppr(style_id, level, text_width):
    left, lchars = (240, 100) if level == 3 else (0, 0)
    st = f'<w:pStyle w:val="{style_id}"/>' if style_id else ""
    return parse_xml(
        f"<w:pPr {nsdecls('w')}>{st}"
        f'<w:tabs><w:tab w:val="right" w:leader="dot" w:pos="{text_width}"/></w:tabs>'
        f'<w:spacing w:before="0" w:beforeLines="0" w:after="0" w:afterLines="0" w:line="360" w:lineRule="auto"/>'
        f'<w:ind w:left="{left}" w:leftChars="{lchars}" w:right="0" w:firstLine="0" w:firstLineChars="0"/>'
        f'<w:jc w:val="left"/></w:pPr>'
    )


def ensure_toc_style(doc, level, text_width):
    styles_el = doc.styles.element
    target, used = None, set()
    for st in styles_el.findall(qn("w:style")):
        used.add(st.get(qn("w:styleId")) or "")
        if st.get(qn("w:type")) == "paragraph":
            nm = st.find(qn("w:name"))
            if nm is not None and nows(nm.get(qn("w:val"))).lower() == f"toc{level}":
                target = st
    if target is None:
        sid = f"TOC{level}"
        while sid in used:
            sid += "_"
        target = parse_xml(
            f'<w:style {nsdecls("w")} w:type="paragraph" w:styleId="{sid}">'
            f'<w:name w:val="toc {level}"/><w:uiPriority w:val="39"/><w:unhideWhenUsed/></w:style>'
        )
        styles_el.append(target)
    else:
        sid = target.get(qn("w:styleId"))
        target.find(qn("w:name")).set(qn("w:val"), f"toc {level}")
        for tag in ("w:pPr", "w:rPr"):
            old = target.find(qn(tag))
            if old is not None:
                target.remove(old)
    target.append(make_toc_ppr(None, level, text_width))
    target.append(make_rpr("黑体" if level == 1 else "宋体", "Times New Roman", 24))
    return sid


def set_outline_lvl(p_el, val):
    pPr = p_el.find(qn("w:pPr"))
    if pPr is None:
        pPr = OxmlElement("w:pPr")
        p_el.insert(0, pPr)
    old = pPr.find(qn("w:outlineLvl"))
    if old is not None:
        pPr.remove(old)
    if val is None:
        return
    ol = OxmlElement("w:outlineLvl")
    ol.set(qn("w:val"), str(val))
    for ch in pPr:
        if ch.tag in _PPR_AFTER_OL:
            ch.addprevious(ol)
            return
    pPr.append(ol)


def ensure_dot(p_el):
    ts = list(p_el.iter(qn("w:t")))
    full = "".join(t.text or "" for t in ts)
    if not re.match(r"^\s*\d+(?![\.．、\d])", full):
        return
    started, last_t, last_pos = False, None, 0
    for t in ts:
        s = t.text or ""
        for idx, ch in enumerate(s):
            if not started and ch.isspace():
                continue
            if ch.isdigit():
                started, last_t, last_pos = True, t, idx + 1
            else:
                if last_t is not None:
                    lt = last_t.text or ""
                    last_t.text = lt[:last_pos] + "." + lt[last_pos:]
                    last_t.set(qn("xml:space"), "preserve")
                return


def split_style_sep(p_el, sep):
    head_el = copy.deepcopy(p_el)
    found = False
    for ch in list(head_el):
        if ch.tag == qn("w:pPr"):
            continue
        if found:
            head_el.remove(ch)
            continue
        for sub in list(ch):
            if found:
                ch.remove(sub)
            elif sub.tag == qn("w:t") and sep in (sub.text or ""):
                sub.text = sub.text.split(sep, 1)[0]
                sub.set(qn("xml:space"), "preserve")
                found = True
    found = False
    for ch in list(p_el):
        if ch.tag == qn("w:pPr") or found:
            continue
        for sub in list(ch):
            if found or sub.tag == qn("w:rPr"):
                continue
            if sub.tag == qn("w:t") and sep in (sub.text or ""):
                sub.text = sep + sub.text.split(sep, 1)[1]
                sub.set(qn("xml:space"), "preserve")
                found = True
            else:
                ch.remove(sub)
        if not found:
            p_el.remove(ch)
    pPr = head_el.find(qn("w:pPr"))
    if pPr is None:
        pPr = OxmlElement("w:pPr")
        head_el.insert(0, pPr)
    rPr = pPr.find(qn("w:rPr"))
    if rPr is None:
        rPr = OxmlElement("w:rPr")
        for ch in pPr:
            if ch.tag in {qn("w:sectPr"), qn("w:pPrChange")}:
                ch.addprevious(rPr)
                break
        else:
            pPr.append(rPr)
    if rPr.find(qn("w:specVanish")) is None:
        rPr.append(OxmlElement("w:specVanish"))
    p_el.addprevious(head_el)
    return head_el


def toc_pages(reader):
    pages = {}

    def collect(items):
        for destination in items:
            if isinstance(destination, list):
                collect(destination)
            else:
                title = nows(normalize("NFKC", destination.title))
                pages[title] = reader.get_destination_page_number(destination)

    collect(reader.outline)
    return pages


def refresh_toc(doc, entries):
    with TemporaryDirectory() as temp:
        work = Path(temp)
        draft = work / "thesis.docx"
        pdf = draft.with_suffix(".pdf")
        for _ in range(3):
            doc.save(draft)
            pdf.unlink(missing_ok=True)
            subprocess.run(
                [
                    "soffice",
                    "-env:UserInstallation=" + (work / "profile").as_uri(),
                    "--headless",
                    "--convert-to",
                    "pdf",
                    "--outdir",
                    temp,
                    str(draft),
                ],
                check=True,
            )
            pages = toc_pages(PdfReader(pdf))
            first_body_page = pages[nows(normalize("NFKC", entries[0][0]))]
            changed = False
            for heading, run in entries:
                page = pages[nows(normalize("NFKC", heading))] - first_body_page + 1
                text = f"{heading}\t{page}"
                if text != run.text:
                    run.text = text
                    changed = True
            if not changed:
                return
        raise ValueError("Contents page numbers changed after three layout passes")


def solve(inputs: Path, output: Path):
    in_path = inputs / TARGET_NAME
    output.mkdir(parents=True, exist_ok=True)
    out_path = output / TARGET_NAME
    doc = Document(in_path)
    sec0 = doc.sections[0]
    text_width = (sec0.page_width.twips if sec0.page_width else 11906) - (
        (sec0.left_margin.twips if sec0.left_margin else 1800)
        + (sec0.right_margin.twips if sec0.right_margin else 1800)
    )

    p_els = [p._element for p in doc.paragraphs]
    toc_el = next(el for el in p_els if nows(Paragraph(el, doc).text) == "目录")
    toc_pos = p_els.index(toc_el)
    intro_el = next(
        el
        for el in p_els[toc_pos + 1 :]
        if "引言" in nows(Paragraph(el, doc).text)
        and len(nows(Paragraph(el, doc).text)) <= 12
    )

    while toc_el.getprevious() is not None and toc_el.getprevious().tag == qn("w:p"):
        prev = toc_el.getprevious()
        if (
            (Paragraph(prev, doc).text or "").strip()
            or prev.find(".//" + qn("w:sectPr")) is not None
            or prev.find(".//" + qn("w:drawing")) is not None
        ):
            break
        prev.getparent().remove(prev)

    toc_sectPr = None
    cur = toc_el.getnext()
    while cur is not None and cur is not intro_el:
        nxt = cur.getnext()
        sp = cur.find(qn("w:pPr") + "/" + qn("w:sectPr"))
        if sp is not None:
            toc_sectPr = copy.deepcopy(sp)
        cur.getparent().remove(cur)
        cur = nxt

    body_scan = []
    cur = intro_el
    while cur is not None:
        if cur.tag == qn("w:p"):
            body_scan.append(cur)
        cur = cur.getnext()

    for k in range(len(body_scan) - 1):
        if (
            nows(Paragraph(body_scan[k], doc).text)
            == "三.活动资源梳理与一日生活融合路径"
            and nows(Paragraph(body_scan[k + 1], doc).text) == "与生活环节融合切入点"
        ):
            for ch in list(body_scan[k + 1]):
                if ch.tag != qn("w:pPr"):
                    body_scan[k].append(ch)
            body_scan[k + 1].getparent().remove(body_scan[k + 1])
            body_scan.pop(k + 1)
            break

    headings, cur_sec = [], ""
    for p_el in body_scan:
        raw = Paragraph(p_el, doc).text
        nt = nows(raw)
        if not nt:
            continue
        if (_LVL1_RE.match(nt) and len(nt) <= 40) or nt in ("总结", "致谢"):
            set_outline_lvl(p_el, 0)
            headings.append((1, p_el))
            cur_sec = ""
        elif _LVL2_RE.match(nt) and len(nt) <= 30:
            set_outline_lvl(p_el, 1)
            headings.append((2, p_el))
            cur_sec = nt
        elif (
            ("研究背景" in cur_sec or "活动资源筛选" in cur_sec)
            and re.match(r"^\d+", nt)
            and "：" in raw
            and raw.index("：") <= 20
        ):
            ensure_dot(p_el)
            h_el = split_style_sep(p_el, "：")
            set_outline_lvl(h_el, 2)
            set_outline_lvl(p_el, None)
            headings.append((3, h_el))
        elif (
            "研究结论" in cur_sec
            and re.match(r"^[123](?!\d)", nt)
            and "。" in raw
            and raw.index("。") <= 35
        ):
            ensure_dot(p_el)
            h_el = split_style_sep(p_el, "。")
            set_outline_lvl(h_el, 2)
            set_outline_lvl(p_el, None)
            headings.append((3, h_el))
        elif re.match(r"^\d+", nt) and len(nt) <= 25:
            ensure_dot(p_el)
            set_outline_lvl(p_el, 2)
            headings.append((3, p_el))
        else:
            set_outline_lvl(p_el, None)

    for ch in list(toc_el):
        toc_el.remove(ch)
    toc_el.append(
        parse_xml(
            f"<w:pPr {nsdecls('w')}>"
            f'<w:spacing w:before="312" w:beforeLines="100" w:after="312" w:afterLines="100" w:line="480" w:lineRule="auto"/>'
            f'<w:ind w:left="0" w:leftChars="0" w:right="0" w:firstLine="0" w:firstLineChars="0"/>'
            f'<w:jc w:val="center"/></w:pPr>'
        )
    )
    tr = Paragraph(toc_el, doc).add_run("目  录")
    tr._element.insert(0, make_rpr("黑体", "黑体", 32))

    sids = {lvl: ensure_toc_style(doc, lvl, text_width) for lvl in (1, 2, 3)}
    entries = []
    for idx, (lvl, h_el) in enumerate(headings):
        tp = OxmlElement("w:p")
        tp.append(make_toc_ppr(sids[lvl], lvl, text_width))
        if idx == 0:
            tp.append(
                parse_xml(
                    f'<w:r {nsdecls("w")}><w:fldChar w:fldCharType="begin"/></w:r>'
                )
            )
            tp.append(
                parse_xml(
                    f'<w:r {nsdecls("w")}><w:instrText xml:space="preserve"> TOC \\o "1-3" \\z \\u </w:instrText></w:r>'
                )
            )
            tp.append(
                parse_xml(
                    f'<w:r {nsdecls("w")}><w:fldChar w:fldCharType="separate"/></w:r>'
                )
            )
        heading = Paragraph(h_el, doc).text.strip()
        r = Paragraph(tp, doc).add_run(f"{heading}\t1")
        entries.append((heading, r))
        r._element.insert(
            0, make_rpr("黑体" if lvl == 1 else "宋体", "Times New Roman", 24)
        )
        if idx == len(headings) - 1:
            tp.append(
                parse_xml(f'<w:r {nsdecls("w")}><w:fldChar w:fldCharType="end"/></w:r>')
            )
            if toc_sectPr is not None:
                tp.find(qn("w:pPr")).append(toc_sectPr)
        intro_el.addprevious(tp)

    refresh_toc(doc, entries)
    doc.save(out_path)


if __name__ == "__main__":
    solve(
        *(
            map(Path, sys.argv[1:])
            if len(sys.argv) > 1
            else (Path("/workspace/input"), Path("/workspace/output"))
        )
    )
