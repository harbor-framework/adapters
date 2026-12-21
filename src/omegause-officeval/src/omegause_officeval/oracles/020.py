#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic reference solver for formatting the Chinese lesson plan (.docx).

Template ambiguities documented:
1. The image specification (C80674AD42770A58D8600BF8994E0C14.jpg) leaves lesson-title font
   size/weight unspecified in structural text; the source title's effective size (>12pt,
   fallback 18pt/小二) and bold state are preserved while applying SimHei, 38pt exact spacing,
   center alignment, and zero indentation.
2. The 12 section block headings use unbolded SimHei 12pt (小四) flush-left; six headings
   concatenated with body text in the source file are split into standalone heading paragraphs.
3. Inside 教学过程, numbered 1./2. items and lead-in lines introducing ①②③ sub-items are
   formatted as Level-3 headings (SimSun 12pt bold, 2-char first-line indent); active Word
   auto-numbering (w:numPr) is materialized per subsection without duplicate numbers.
"""

import os
import re
import sys
from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

BLOCK_NAMES = [
    "教材分析",
    "学情分析",
    "设计理念",
    "教学目标",
    "教学重难点",
    "教学准备",
    "课时安排",
    "教学思路说明",
    "教学过程",
    "板书设计",
    "作业设计",
    "教学反思",
]
RE_L1 = re.compile(r"^[一二三四五六七八九十]+、")
RE_L2 = re.compile(r"^（[一二三四五六七八九十]+）")
RE_NUMBERED = re.compile(
    r"^(\d+\s*[.．、]|[一二三四五六七八九十]+[、.．]|[（(][一二三四五六七八九十\d]+[）)]|[①②③④⑤⑥⑦⑧⑨⑩])"
)
RESET_HEADS = ("教学重点", "教学难点", "教师准备", "学生准备", "改进方向")


def _has_graphic(el):
    return bool(el.xpath(".//*[local-name()='drawing' or local-name()='pict']"))


def _ppr_chain(doc, para):
    out = [para._element.pPr] if para._element.pPr is not None else []
    styles_el = doc.styles.element
    sid = (
        out[0].pStyle.get(qn("w:val")) if (out and out[0].pStyle is not None) else None
    )
    seen = set()
    while sid and sid not in seen:
        seen.add(sid)
        st = next(
            (
                s
                for s in styles_el.findall(qn("w:style"))
                if s.get(qn("w:styleId")) == sid
            ),
            None,
        )
        if st is None:
            break
        if st.find(qn("w:pPr")) is not None:
            out.append(st.find(qn("w:pPr")))
        based = st.find(qn("w:basedOn"))
        sid = based.get(qn("w:val")) if based is not None else None
    dd = styles_el.find(".//" + qn("w:pPrDefault") + "/" + qn("w:pPr"))
    return out + ([dd] if dd is not None else [])


def _resolve_title_props(doc, para):
    runs = [r for r in para.runs if r.text.strip()]
    if not runs:
        return 18.0, False
    chain = [runs[0]._element.rPr] if runs[0]._element.rPr is not None else []
    styles_el = doc.styles.element
    pPr = para._element.pPr
    sid = (
        pPr.pStyle.get(qn("w:val"))
        if (pPr is not None and pPr.pStyle is not None)
        else None
    )
    seen = set()
    while sid and sid not in seen:
        seen.add(sid)
        st = next(
            (
                s
                for s in styles_el.findall(qn("w:style"))
                if s.get(qn("w:styleId")) == sid
            ),
            None,
        )
        if st is None:
            break
        if st.find(qn("w:rPr")) is not None:
            chain.append(st.find(qn("w:rPr")))
        based = st.find(qn("w:basedOn"))
        sid = based.get(qn("w:val")) if based is not None else None
    dd = styles_el.find(".//" + qn("w:rPrDefault") + "/" + qn("w:rPr"))
    if dd is not None:
        chain.append(dd)
    size_pt = next(
        (
            float(r.find(qn("w:sz")).get(qn("w:val"))) / 2.0
            for r in chain
            if r.find(qn("w:sz")) is not None and r.find(qn("w:sz")).get(qn("w:val"))
        ),
        None,
    )
    bold = next(
        (
            r.find(qn("w:b")).get(qn("w:val")) not in ("0", "false", "off")
            for r in chain
            if r.find(qn("w:b")) is not None
        ),
        False,
    )
    return (size_pt if size_pt and size_pt > 12.0 else 18.0), bool(bold)


def _lstrip_para(p):
    if _has_graphic(p._element) or not p.text.strip():
        return
    for r in p.runs:
        if r.text and not r.text.strip():
            r.text = ""
        elif r.text:
            r.text = r.text.lstrip(" \t\u3000\xa0")
            break


def _materialize_numbering(doc):
    num_to_abs, abs_fmt = {}, {}
    try:
        np_el = doc.part.numbering_part.element
        for num in np_el.findall(qn("w:num")):
            ab = num.find(qn("w:abstractNumId"))
            if ab is not None:
                num_to_abs[num.get(qn("w:numId"))] = ab.get(qn("w:val"))
        for an in np_el.findall(qn("w:abstractNum")):
            aid = an.get(qn("w:abstractNumId"))
            for lvl in an.findall(qn("w:lvl")):
                nf = lvl.find(qn("w:numFmt"))
                abs_fmt[(aid, lvl.get(qn("w:ilvl") or "0"))] = (
                    nf.get(qn("w:val")) if nf is not None else "decimal"
                )
    except Exception:
        pass
    counter = 0
    for i, p in enumerate(doc.paragraphs):
        t = p.text.strip()
        if (
            i == 0
            or any(t.startswith(b) for b in BLOCK_NAMES)
            or RE_L1.match(t)
            or RE_L2.match(t)
            or t.startswith(RESET_HEADS)
        ):
            counter = 0
        num_pr = next(
            (
                pp.find(qn("w:numPr"))
                for pp in _ppr_chain(doc, p)
                if pp.find(qn("w:numPr")) is not None
            ),
            None,
        )
        nid_el = num_pr.find(qn("w:numId")) if num_pr is not None else None
        nid = nid_el.get(qn("w:val")) if nid_el is not None else None
        ilvl_el = num_pr.find(qn("w:ilvl")) if num_pr is not None else None
        fmt = abs_fmt.get(
            (
                num_to_abs.get(nid),
                ilvl_el.get(qn("w:val")) if ilvl_el is not None else "0",
            ),
            "decimal",
        )
        if p._element.pPr is not None and p._element.pPr.numPr is not None:
            p._element.pPr.remove(p._element.pPr.numPr)
        if nid and nid != "0" and fmt != "bullet" and t and not RE_NUMBERED.match(t):
            counter += 1
            _lstrip_para(p)
            for r in p.runs:
                if r.text.strip():
                    r.text = f"{counter}.{r.text}"
                    break
        elif m := re.match(r"^(\d+)\s*[.．]", t):
            counter = int(m.group(1))


def _format_para(p, font, size_pt, bold, align, indent_2ch, exact_pt=None):
    pPr = p._element.get_or_add_pPr()
    for child in (pPr.pStyle, pPr.numPr):
        if child is not None:
            pPr.remove(child)
    p.alignment = align
    sp = pPr.get_or_add_spacing()
    sp.attrib.clear()
    sp.set(qn("w:before"), "0")
    sp.set(qn("w:after"), "0")
    sp.set(qn("w:line"), str(int(round(exact_pt * 20))) if exact_pt else "360")
    sp.set(qn("w:lineRule"), "exact" if exact_pt else "auto")
    ind = pPr.get_or_add_ind()
    ind.attrib.clear()
    for k in ("left", "leftChars", "right", "rightChars"):
        ind.set(qn("w:" + k), "0")
    ind.set(qn("w:firstLineChars"), "200" if indent_2ch else "0")
    ind.set(qn("w:firstLine"), "480" if indent_2ch else "0")
    for r in p.runs:
        if _has_graphic(r._element) and not r.text:
            continue
        r.font.name = font
        r.font.size = Pt(size_pt)
        r.font.bold = bold
        r.font.color.rgb = RGBColor(0, 0, 0)
        rPr = r._element.get_or_add_rPr()
        rf = rPr.get_or_add_rFonts()
        rf.attrib.clear()
        for k in ("ascii", "hAnsi", "eastAsia", "cs"):
            rf.set(qn("w:" + k), font)
        for tag in ("w:szCs", "w:bCs"):
            for el in rPr.findall(qn(tag)):
                rPr.remove(el)
        if rPr.sz is not None:
            sz_cs = OxmlElement("w:szCs")
            sz_cs.set(qn("w:val"), str(int(round(size_pt * 2))))
            rPr.sz.addnext(sz_cs)
        if rPr.b is not None:
            b_cs = OxmlElement("w:bCs")
            if not bold:
                b_cs.set(qn("w:val"), "0")
            rPr.b.addnext(b_cs)


def main():
    in_dir = sys.argv[1] if len(sys.argv) > 1 else "/workspace/input"
    out_dir = sys.argv[2] if len(sys.argv) > 2 else "/workspace/output"
    os.makedirs(out_dir, exist_ok=True)
    target = "《浅赏叙事古文，读懂处世道理》.docx"
    in_path = os.path.join(in_dir, target)
    if not os.path.isfile(in_path):
        cands = sorted(
            f
            for f in os.listdir(in_dir)
            if f.lower().endswith(".docx") and not f.startswith("~$")
        )
        in_path = os.path.join(in_dir, cands[0])

    doc = Document(in_path)
    title_sz, title_bold = _resolve_title_props(doc, doc.paragraphs[0])
    for el in doc.styles.element.findall(".//" + qn("w:ind")):
        el.attrib.pop(qn("w:hanging"), None)
        el.attrib.pop(qn("w:hangingChars"), None)

    _materialize_numbering(doc)
    for style_np in doc.styles.element.findall(".//" + qn("w:numPr")):
        style_np.getparent().remove(style_np)

    for p in list(doc.paragraphs):
        if _has_graphic(p._element):
            continue
        t = p.text.strip()
        for b in BLOCK_NAMES:
            if t.startswith(b) and len(t) > len(b):
                rem = t[len(b) :].lstrip("：: \t\u3000\xa0")
                if rem:
                    p.insert_paragraph_before(b)
                    for r_el in list(p._element.findall(qn("w:r"))):
                        p._element.remove(r_el)
                    p.add_run(rem)
                break

    for sec in doc.sections:
        sec.orientation = WD_ORIENT.PORTRAIT
        sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)
        sec.top_margin, sec.bottom_margin = Cm(2.6), Cm(2.6)
        sec.left_margin, sec.right_margin = Cm(2.4), Cm(2.4)

    paras = doc.paragraphs
    proc_s = next(
        (i for i, p in enumerate(paras) if p.text.strip() == "教学过程"), len(paras)
    )
    proc_e = next(
        (
            i
            for i in range(proc_s + 1, len(paras))
            if paras[i].text.strip() in BLOCK_NAMES
        ),
        len(paras),
    )

    for i, p in enumerate(paras):
        _lstrip_para(p)
        t = p.text.strip()
        if i == 0:
            _format_para(
                p,
                "黑体",
                title_sz,
                title_bold,
                WD_ALIGN_PARAGRAPH.CENTER,
                False,
                exact_pt=38.0,
            )
        elif _has_graphic(p._element) and not t:
            _format_para(
                p, "宋体", 12.0, False, p.alignment or WD_ALIGN_PARAGRAPH.CENTER, False
            )
        elif any(t == b or t.startswith(b) for b in BLOCK_NAMES):
            _format_para(p, "黑体", 12.0, False, WD_ALIGN_PARAGRAPH.LEFT, False)
        elif RE_L1.match(t) or RE_L2.match(t):
            _format_para(p, "黑体", 12.0, False, WD_ALIGN_PARAGRAPH.LEFT, True)
        elif proc_s < i < proc_e and (
            re.match(r"^\d+\s*[.．]", t)
            or (i + 1 < proc_e and paras[i + 1].text.strip().startswith("①"))
        ):
            _format_para(p, "宋体", 12.0, True, WD_ALIGN_PARAGRAPH.JUSTIFY, True)
        else:
            _format_para(p, "宋体", 12.0, False, WD_ALIGN_PARAGRAPH.JUSTIFY, bool(t))

    doc.save(os.path.join(out_dir, os.path.basename(in_path)))


if __name__ == "__main__":
    main()
