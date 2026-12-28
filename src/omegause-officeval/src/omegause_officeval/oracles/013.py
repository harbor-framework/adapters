#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Deterministic reference solver for the thesis formatting verification task.

Template ambiguities in `本科毕业论文内容与格式核验承诺书.xlsx`:
1. Item 1 gives 4 numbering examples ("第一章/（一）/1、/1.") for 3 heading levels;
   mapped deterministically as L1 -> "第一章", L2 -> "（一）", L3 -> "1、".
2. Item 5 states body page numbers use "罗马数字加汉字，格式例如‘第1页’" with TNR 小五号,
   while Item 19 specifies uppercase Roman numerals in 宋体 小五号 for abstract/TOC and
   Arabic numerals in TNR 小五号 restarting at 1 from Chapter 1; resolved by using
   uppercase Roman numerals (宋体 9pt) for front matter (摘要/Abstract/目录) and
   "第 X 页" with Arabic numerals (Times New Roman 9pt, restarting at 1) from Chapter 1.
3. Section 四 mentions "小四/楷体为主", contradicting Item 2 ("正文中文字体小四号宋体");
   Item 2's 宋体 小四号 body specification is authoritative and preserved.
"""

import copy
import os
import re
import shutil
import subprocess
import sys
import tempfile
from docx import Document
from docx.enum.section import WD_SECTION
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph

XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
CN_NUM = "一二三四五六七八九十"
CJK_RE = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")
CHAP_RE = re.compile(r"^第\s*[0-9" + CN_NUM + r"]+\s*章")
FIG_RE = re.compile(r"^图\s*(\d+)\s*[.．\-]\s*(\d+)")
TBL_RE = re.compile(r"^表\s*(\d+)\s*[.．\-]\s*(\d+)")


def norm(s):
    return re.sub(r"\s+", "", s or "")


def has_drawing(el):
    return (
        el.find(".//" + qn("w:drawing")) is not None
        or el.find(".//" + qn("w:pict")) is not None
    )


def ensure_first(el, tag):
    c = el.find(qn(tag))
    if c is None:
        c = OxmlElement(tag)
        el.insert(0, c)
    return c


def style_run(r_el, ea=None, asc=None, size_pt=None, bold=None):
    rPr = ensure_first(r_el, "w:rPr")
    if ea or asc:
        rf = rPr.find(qn("w:rFonts"))
        if rf is None:
            rf = OxmlElement("w:rFonts")
            rPr.insert(0, rf)
        for th in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
            rf.attrib.pop(qn(th), None)
        if ea:
            rf.set(qn("w:eastAsia"), ea)
        if asc:
            for a in ("w:ascii", "w:hAnsi", "w:cs"):
                rf.set(qn(a), asc)
    if bold is not None:
        for tag in ("w:b", "w:bCs"):
            el = rPr.find(qn(tag))
            if el is None:
                el = OxmlElement(tag)
                rPr.append(el)
            if bold:
                el.attrib.pop(qn("w:val"), None)
            else:
                el.set(qn("w:val"), "0")
    if size_pt is not None:
        val = str(int(round(size_pt * 2)))
        for tag in ("w:sz", "w:szCs"):
            el = rPr.find(qn(tag))
            if el is None:
                el = OxmlElement(tag)
                rPr.append(el)
            el.set(qn("w:val"), val)


def set_p_fmt(
    p_el,
    align=None,
    line=None,
    zero_space=False,
    ind_chars=None,
    zero_ind=False,
    outline_lvl=None,
):
    pPr = ensure_first(p_el, "w:pPr")
    if align:
        jc = pPr.find(qn("w:jc"))
        if jc is None:
            jc = OxmlElement("w:jc")
            pPr.append(jc)
        jc.set(qn("w:val"), align)
    if line is not None or zero_space:
        sp = pPr.find(qn("w:spacing"))
        if sp is None:
            sp = OxmlElement("w:spacing")
            pPr.append(sp)
        if line is not None:
            sp.set(qn("w:line"), str(int(round(line * 240))))
            sp.set(qn("w:lineRule"), "auto")
        if zero_space:
            for a in ("w:before", "w:after", "w:beforeLines", "w:afterLines"):
                sp.set(qn(a), "0")
            for a in ("w:beforeAutospacing", "w:afterAutospacing"):
                sp.attrib.pop(qn(a), None)
    if ind_chars is not None or zero_ind:
        ind = pPr.find(qn("w:ind"))
        if ind is None:
            ind = OxmlElement("w:ind")
            pPr.append(ind)
        ind.attrib.clear()
        if zero_ind:
            for a in ("w:left", "w:leftChars", "w:firstLine", "w:firstLineChars"):
                ind.set(qn(a), "0")
        else:
            kind, n = ind_chars
            other = "firstLine" if kind == "left" else "left"
            ind.set(qn(f"w:{kind}Chars"), str(int(n * 100)))
            ind.set(qn(f"w:{kind}"), str(int(n * 240)))
            ind.set(qn(f"w:{other}"), "0")
            ind.set(qn(f"w:{other}Chars"), "0")
    if outline_lvl is not None:
        ol = pPr.find(qn("w:outlineLvl"))
        if ol is None:
            ol = OxmlElement("w:outlineLvl")
            pPr.append(ol)
        ol.set(qn("w:val"), str(outline_lvl))


def set_runs_text(p_el, text, ea="宋体", asc="Times New Roman", size_pt=12, bold=False):
    keep = {qn("w:pPr"), qn("w:bookmarkStart"), qn("w:bookmarkEnd")}
    for c in list(p_el):
        if c.tag not in keep:
            p_el.remove(c)
    r = OxmlElement("w:r")
    t = OxmlElement("w:t")
    t.set(XML_SPACE, "preserve")
    t.text = text
    r.append(t)
    style_run(r, ea=ea, asc=asc, size_pt=size_pt, bold=bold)
    bm_end = p_el.find(qn("w:bookmarkEnd"))
    bm_end.addprevious(r) if bm_end is not None else p_el.append(r)


def get_ol(smap, p_el):
    pPr = p_el.find(qn("w:pPr"))
    if pPr is not None:
        ol = pPr.find(qn("w:outlineLvl"))
        if ol is not None and (ol.get(qn("w:val")) or "").isdigit():
            v = int(ol.get(qn("w:val")))
            return v if v <= 8 else None
        ps = pPr.find(qn("w:pStyle"))
        sid, seen = (ps.get(qn("w:val")) if ps is not None else None), set()
        while sid and sid in smap and sid not in seen:
            seen.add(sid)
            st = smap[sid]
            sp = st.find(qn("w:pPr"))
            ol = sp.find(qn("w:outlineLvl")) if sp is not None else None
            if ol is not None and (ol.get(qn("w:val")) or "").isdigit():
                v = int(ol.get(qn("w:val")))
                return v if v <= 8 else None
            b = st.find(qn("w:basedOn"))
            sid = b.get(qn("w:val")) if b is not None else None
    return None


def is_code_para(text):
    s = (text or "").strip()
    if not s or len(CJK_RE.findall(s)) / float(len(s)) > 0.3:
        return False
    return bool(
        re.search(r"[=;{}\[\]]|\.\w+\(|\(\)", s)
        or re.match(
            r"^(from|import|def|class|return|if|for|while|else|elif|try|except|with|SELECT|CREATE|INSERT|UPDATE|WITH)\b",
            s,
        )
    )


def to_roman(n):
    out = ""
    for v, s in ((10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        while n >= v:
            out += s
            n -= v
    return out


def solve(in_dir="/workspace/input", out_dir="/workspace/output"):
    os.makedirs(out_dir, exist_ok=True)
    fname = sorted(
        f
        for f in os.listdir(in_dir)
        if f.lower().endswith(".docx") and not f.startswith("~$")
    )[0]
    out_path = os.path.join(out_dir, fname)
    doc = Document(os.path.join(in_dir, fname))
    body = doc.element.body
    smap = {
        st.get(qn("w:styleId")): st for st in doc.styles.element.findall(qn("w:style"))
    }

    def nonblank_blk(el):
        return (
            el.tag == qn("w:tbl")
            or has_drawing(el)
            or bool(Paragraph(el, doc).text.strip() if el.tag == qn("w:p") else True)
        )

    def neighbor_blk(el, step):
        cur = el.getprevious() if step < 0 else el.getnext()
        while cur is not None and cur.tag in (qn("w:p"), qn("w:tbl"), qn("w:sdt")):
            if nonblank_blk(cur):
                return cur
            cur = cur.getprevious() if step < 0 else cur.getnext()
        return None

    # 1. Ensure figure captions sit below images and table captions sit above tables
    for el in list(body.iterchildren(qn("w:p"))):
        txt = Paragraph(el, doc).text.strip()
        if FIG_RE.match(txt):
            prv, nxt = neighbor_blk(el, -1), neighbor_blk(el, 1)
            if not (prv is not None and prv.tag == qn("w:p") and has_drawing(prv)) and (
                nxt is not None and nxt.tag == qn("w:p") and has_drawing(nxt)
            ):
                nxt.addnext(el)
        elif TBL_RE.match(txt):
            prv, nxt = neighbor_blk(el, -1), neighbor_blk(el, 1)
            if not (nxt is not None and nxt.tag == qn("w:tbl")) and (
                prv is not None and prv.tag == qn("w:tbl")
            ):
                prv.addprevious(el)

    def is_blank_p(el):
        return (
            el is not None
            and el.tag == qn("w:p")
            and not Paragraph(el, doc).text.strip()
            and not has_drawing(el)
        )

    # 2. Ensure required blank lines in Chinese and English abstracts
    p_els = list(body.iterchildren(qn("w:p")))
    p_abs = next(p for p in p_els if norm(Paragraph(p, doc).text) == "摘要")
    p_kw = next(p for p in p_els if Paragraph(p, doc).text.strip().startswith("关键词"))
    p_kwe = next(
        p
        for p in p_els
        if Paragraph(p, doc).text.strip().lower().startswith("key word")
    )
    if not is_blank_p(p_abs.getnext()):
        p_abs.addnext(OxmlElement("w:p"))
    if not is_blank_p(p_kw.getprevious()):
        p_kw.addprevious(OxmlElement("w:p"))
    if not is_blank_p(p_kwe.getprevious()):
        p_kwe.addprevious(OxmlElement("w:p"))

    # 3. Collect paragraphs, format headings, abstracts, keywords, captions, tables, and code
    paras = [
        (i, el, Paragraph(el, doc).text)
        for i, el in enumerate(body.iterchildren(qn("w:p")))
    ]
    idx_of = {id(el): i for i, el, _ in paras}
    p_eabs = next(el for _, el, t in paras if norm(t).lower() == "abstract")
    p_toc = next(el for _, el, t in paras if norm(t) == "目录")
    p_ref = next(el for _, el, t in paras if norm(t) == "参考文献")
    p_thx = next(el for _, el, t in paras if norm(t) == "致谢")
    i_abs, i_eabs, i_toc, i_ref = (
        idx_of[id(p_abs)],
        idx_of[id(p_eabs)],
        idx_of[id(p_toc)],
        idx_of[id(p_ref)],
    )

    chap_ps = [el for i, el, t in paras if i > i_toc and CHAP_RE.match(t.strip())]
    i_chap1 = idx_of[id(chap_ps[0])]
    l1_ps = [p_abs, p_eabs, p_toc] + chap_ps + [p_ref, p_thx]
    l2_ps = [
        el
        for i, el, t in paras
        if i >= i_chap1
        and t.strip()
        and (
            get_ol(smap, el) == 1
            or (re.match(r"^\d+\.\d+(?!\.\d)", t.strip()) and len(t.strip()) < 40)
        )
    ]
    l3_ps = [
        el
        for i, el, t in paras
        if i >= i_chap1
        and t.strip()
        and (
            get_ol(smap, el) == 2
            or (re.match(r"^\d+\.\d+\.\d+", t.strip()) and len(t.strip()) < 40)
        )
    ]
    title_ids = {id(el) for el in l1_ps + l2_ps + l3_ps}

    chap_texts = []
    for ci, cp in enumerate(chap_ps):
        nt = re.sub(
            r"^第\s*[0-9" + CN_NUM + r"]+\s*章",
            f"第{CN_NUM[ci]}章",
            Paragraph(cp, doc).text.strip(),
        )
        chap_texts.append(nt)
        set_runs_text(cp, nt, ea="宋体", asc="Times New Roman", size_pt=22, bold=True)
        set_p_fmt(cp, align="center", zero_ind=True, outline_lvl=0)
        lo = idx_of[id(cp)]
        hi = idx_of[id(chap_ps[ci + 1])] if ci + 1 < len(chap_ps) else i_ref
        subs = [el for el in l2_ps if lo < idx_of[id(el)] < hi]
        for si, sp in enumerate(subs):
            stxt = re.sub(
                r"^(?:（[0-9" + CN_NUM + r"]+）|\d+\.\d+)\s*",
                f"（{CN_NUM[si]}）",
                Paragraph(sp, doc).text.strip(),
            )
            set_runs_text(
                sp, stxt, ea="宋体", asc="Times New Roman", size_pt=16, bold=True
            )
            set_p_fmt(sp, align="left", zero_ind=True, outline_lvl=1)
            s_hi = idx_of[id(subs[si + 1])] if si + 1 < len(subs) else hi
            for ti, tp in enumerate(
                [el for el in l3_ps if idx_of[id(sp)] < idx_of[id(el)] < s_hi]
            ):
                ttxt = re.sub(
                    r"^(?:\d+\s*、|\d+\.\d+\.\d+)\s*",
                    f"{ti + 1}、",
                    Paragraph(tp, doc).text.strip(),
                )
                set_runs_text(
                    tp, ttxt, ea="宋体", asc="Times New Roman", size_pt=12, bold=True
                )
                set_p_fmt(tp, align="left", zero_ind=True, outline_lvl=2)

    for p in (p_abs, p_eabs, p_toc, p_ref, p_thx):
        set_p_fmt(p, align="center", zero_ind=True, outline_lvl=0)
        for r_el in p.findall(qn("w:r")):
            style_run(r_el, ea="宋体", asc="Times New Roman", size_pt=22, bold=True)

    for i, el, t in paras:
        if i_abs < i < idx_of[id(p_kw)] and t.strip():
            set_p_fmt(el, align="both", line=1.5, ind_chars=("firstLine", 2))
            for r_el in el.findall(qn("w:r")):
                style_run(r_el, ea="宋体", asc="Times New Roman", size_pt=12)

    def set_two_runs(p_el, head_txt, tail_txt, ea):
        keep = {qn("w:pPr"), qn("w:bookmarkStart"), qn("w:bookmarkEnd")}
        for c in list(p_el):
            if c.tag not in keep:
                p_el.remove(c)
        for s, bld in ((head_txt, True), (tail_txt, False)):
            r = OxmlElement("w:r")
            t = OxmlElement("w:t")
            t.set(XML_SPACE, "preserve")
            t.text = s
            r.append(t)
            style_run(r, ea=ea, asc="Times New Roman", size_pt=12, bold=bld)
            p_el.append(r)

    kw_items = [
        w.strip("。；，、.;, ")
        for w in re.split(
            r"[；;，,、]+", re.split(r"[：:]", Paragraph(p_kw, doc).text.strip(), 1)[-1]
        )
        if w.strip()
    ]
    set_two_runs(p_kw, "关键词", "：" + "，".join(kw_items), "宋体")
    kwe_items = [
        w.strip("。；，、.;, ")
        for w in re.split(
            r"[；;，,、]+",
            re.split(r"[：:]", Paragraph(p_kwe, doc).text.strip(), 1)[-1],
        )
        if w.strip()
    ]
    set_two_runs(p_kwe, "Key words", ": " + ", ".join(kwe_items), "宋体")

    fig_seq = {}
    for i, el, t in paras:
        s = t.strip()
        if FIG_RE.match(s):
            ch = sum(1 for cp in chap_ps if idx_of[id(cp)] <= i)
            fig_seq[ch] = fig_seq.get(ch, 0) + 1
            nt = FIG_RE.sub(f"图{ch}.{fig_seq[ch]}", s, count=1)
            set_runs_text(
                el, nt, ea="黑体", asc="Times New Roman", size_pt=10.5, bold=False
            )
            set_p_fmt(el, align="center", zero_space=True, zero_ind=True)
        elif TBL_RE.match(s):
            set_p_fmt(el, align="center", zero_space=True, zero_ind=True)
            for r_el in el.findall(qn("w:r")):
                style_run(
                    r_el, ea="黑体", asc="Times New Roman", size_pt=10.5, bold=False
                )
        elif i_chap1 <= i < i_ref and id(el) not in title_ids and is_code_para(s):
            set_p_fmt(el, line=1.25)
            for r_el in el.findall(qn("w:r")):
                style_run(
                    r_el, ea="宋体", asc="Times New Roman", size_pt=10.5, bold=False
                )

    for tbl in doc.tables:
        tbl_el = tbl._tbl
        tblPr = ensure_first(tbl_el, "w:tblPr")
        tb = tblPr.find(qn("w:tblBorders"))
        if tb is None:
            tb = OxmlElement("w:tblBorders")
            tblPr.append(tb)
        tb.clear()
        for edge, val, sz in (
            ("top", "single", "12"),
            ("left", "none", "0"),
            ("bottom", "single", "12"),
            ("right", "none", "0"),
            ("insideH", "none", "0"),
            ("insideV", "none", "0"),
        ):
            b = OxmlElement(f"w:{edge}")
            b.set(qn("w:val"), val)
            if val != "none":
                b.set(qn("w:sz"), sz)
                b.set(qn("w:space"), "0")
                b.set(qn("w:color"), "000000")
            tb.append(b)
        trs = tbl_el.findall(qn("w:tr"))
        for ri, tr in enumerate(trs):
            for tc in tr.findall(qn("w:tc")):
                tcPr = ensure_first(tc, "w:tcPr")
                old_b = tcPr.find(qn("w:tcBorders"))
                if old_b is not None:
                    tcPr.remove(old_b)
                if ri == 0 and len(trs) > 1:
                    tcb = OxmlElement("w:tcBorders")
                    bot = OxmlElement("w:bottom")
                    bot.set(qn("w:val"), "single")
                    bot.set(qn("w:sz"), "6")
                    bot.set(qn("w:space"), "0")
                    bot.set(qn("w:color"), "000000")
                    tcb.append(bot)
                    tcPr.append(tcb)
                    for r_el in tc.iter(qn("w:r")):
                        style_run(r_el, bold=True)

    # 4. Build sections, headers, footers, and page numbering
    p_en_start = next(
        (el for i, el, t in paras if idx_of[id(p_kw)] < i < i_eabs and t.strip()),
        p_eabs,
    )
    tail_sp = body.find(qn("w:sectPr"))
    base_sp = copy.deepcopy(tail_sp)
    for tag in (
        "w:headerReference",
        "w:footerReference",
        "w:pgNumType",
        "w:titlePg",
        "w:type",
    ):
        for sub in base_sp.findall(qn(tag)):
            base_sp.remove(sub)

    # Include the Chinese thesis title at the top of the abstract page.
    cn_title = p_abs.getprevious()
    while is_blank_p(cn_title):
        cn_title = cn_title.getprevious()
    predecessor = cn_title.getprevious()
    if is_blank_p(predecessor) and predecessor.find(".//" + qn("w:br")) is not None:
        body.remove(predecessor)
    sec_starts = [cn_title, p_en_start, p_toc] + chap_ps + [p_ref, p_thx]
    for tgt in sec_starts:
        t_ppr = tgt.find(qn("w:pPr"))
        if t_ppr is not None and t_ppr.find(qn("w:pageBreakBefore")) is not None:
            t_ppr.remove(t_ppr.find(qn("w:pageBreakBefore")))
        prv = tgt.getprevious()
        if is_blank_p(prv) and ensure_first(prv, "w:pPr").find(qn("w:sectPr")) is None:
            for br in list(prv.iter(qn("w:br"))):
                if br.get(qn("w:type")) == "page":
                    br.getparent().remove(br)
            brk_p = prv
        else:
            brk_p = OxmlElement("w:p")
            set_p_fmt(brk_p, line=0.1, zero_space=True)
            tgt.addprevious(brk_p)
        ensure_first(brk_p, "w:pPr").append(copy.deepcopy(base_sp))

    body.replace(tail_sp, copy.deepcopy(base_sp))
    sec_specs = (
        [
            ("摘要", "upperRoman", "1", True, "I"),
            ("Abstract", "upperRoman", None, True, "II"),
            ("目录", "upperRoman", None, True, "III"),
        ]
        + [
            (ct, "decimal", "1" if k == 0 else None, False, str(k + 1))
            for k, ct in enumerate(chap_texts)
        ]
        + [
            ("参考文献", "decimal", None, False, "1"),
            ("致谢", "decimal", None, False, "1"),
        ]
    )

    ftr_val_nodes = []
    for si, (h_txt, fmt, start, is_front, init_lbl) in enumerate(sec_specs, start=1):
        sec = doc.sections[si]
        sec.different_first_page_header_footer = False
        sec.start_type = WD_SECTION.NEW_PAGE
        pg = OxmlElement("w:pgNumType")
        pg.set(qn("w:fmt"), fmt)
        if start:
            pg.set(qn("w:start"), start)
        anchor = sec._sectPr.find(qn("w:cols"))
        if anchor is None:
            anchor = sec._sectPr.find(qn("w:docGrid"))
        anchor.addprevious(pg) if anchor is not None else sec._sectPr.append(pg)

        sec.header.is_linked_to_previous = False
        for c in list(sec.header._element):
            sec.header._element.remove(c)
        hp = OxmlElement("w:p")
        set_p_fmt(hp, align="center")
        set_runs_text(
            hp, h_txt, ea="黑体", asc="Times New Roman", size_pt=10.5, bold=False
        )
        sec.header._element.append(hp)

        sec.footer.is_linked_to_previous = False
        for c in list(sec.footer._element):
            sec.footer._element.remove(c)
        fp = OxmlElement("w:p")
        set_p_fmt(fp, align="center")
        ea, asc = ("宋体", "宋体") if is_front else ("宋体", "Times New Roman")

        def add_f_run(txt=None, fld=None):
            r = OxmlElement("w:r")
            node = None
            if txt is not None:
                node = OxmlElement("w:t")
                node.set(XML_SPACE, "preserve")
                node.text = txt
            elif fld == "instr":
                node = OxmlElement("w:instrText")
                node.set(XML_SPACE, "preserve")
                node.text = " PAGE "
            else:
                node = OxmlElement("w:fldChar")
                node.set(qn("w:fldCharType"), fld)
            r.append(node)
            style_run(r, ea=ea, asc=asc, size_pt=9, bold=False)
            fp.append(r)
            return node

        if not is_front:
            add_f_run(txt="第 ")
        add_f_run(fld="begin")
        add_f_run(fld="instr")
        add_f_run(fld="separate")
        ftr_val_nodes.append(add_f_run(txt=init_lbl))
        add_f_run(fld="end")
        if not is_front:
            add_f_run(txt=" 页")
        sec.footer._element.append(fp)

    # 5. Synchronize TOC entries and derive genuine page numbers via LibreOffice + pdftotext
    toc_sids = {}
    for sid, st in smap.items():
        nm = st.find(qn("w:name"))
        v = ((nm.get(qn("w:val")) if nm is not None else "") or "").strip().lower()
        if v in ("toc 1", "toc 2", "toc 3"):
            toc_sids[int(v[-1])] = sid

    all_ordered = sorted(
        [
            (idx_of[id(el)], 1, Paragraph(el, doc).text.strip())
            for el in l1_ps
            if el is not p_toc
        ]
        + [(idx_of[id(el)], 2, Paragraph(el, doc).text.strip()) for el in l2_ps]
        + [(idx_of[id(el)], 3, Paragraph(el, doc).text.strip()) for el in l3_ps],
        key=lambda x: x[0],
    )
    doc_entries = [(lv, txt) for _, lv, txt in all_ordered]

    sdt_el = next(
        el
        for el in body.iterchildren(qn("w:sdt"))
        if "TOC" in "".join(it.text or "" for it in el.iter(qn("w:instrText"))).upper()
    )
    toc_ps = [p for p in sdt_el.iter(qn("w:p")) if Paragraph(p, doc).text.strip()]
    while len(toc_ps) < len(doc_entries):
        clone = copy.deepcopy(toc_ps[-2])
        toc_ps[-1].addprevious(clone)
        toc_ps.insert(-1, clone)

    def apply_toc(page_labels):
        for p_el, (lv, title), pg_lbl in zip(toc_ps, doc_entries, page_labels):
            pPr = ensure_first(p_el, "w:pPr")
            if lv in toc_sids:
                ps = pPr.find(qn("w:pStyle"))
                if ps is None:
                    ps = OxmlElement("w:pStyle")
                    pPr.insert(0, ps)
                ps.set(qn("w:val"), toc_sids[lv])
            set_p_fmt(
                p_el,
                zero_ind=(lv == 1),
                ind_chars=("left", 2 if lv == 2 else 4) if lv > 1 else None,
            )
            seen_tab, t_nodes, p_nodes = False, [], []
            for sub in p_el.iter():
                if (sub.tag == qn("w:tab") and sub.getparent().tag == qn("w:r")) or (
                    sub.tag == qn("w:instrText")
                    and "PAGEREF" in (sub.text or "").upper()
                ):
                    seen_tab = True
                elif sub.tag == qn("w:t"):
                    (p_nodes if seen_tab else t_nodes).append(sub)
            if t_nodes:
                t_nodes[0].set(XML_SPACE, "preserve")
                t_nodes[0].text = title
                for n in t_nodes[1:]:
                    n.text = ""
            if p_nodes:
                p_nodes[0].text = pg_lbl
                for n in p_nodes[1:]:
                    n.text = ""
            sz, bld = (16, True) if lv == 1 else (12, False)
            for r_el in p_el.iter(qn("w:r")):
                style_run(r_el, ea="宋体", asc="Times New Roman", size_pt=sz, bold=bld)

    init_labels = ["I", "II"] + [str(k + 1) for k in range(len(doc_entries) - 2)]
    apply_toc(init_labels)
    doc.save(out_path)

    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    pdftotext = shutil.which("pdftotext")
    if soffice and pdftotext:
        with tempfile.TemporaryDirectory() as td:
            subprocess.run(
                [
                    soffice,
                    f"-env:UserInstallation=file://{td}/profile",
                    "--headless",
                    "--convert-to",
                    "pdf",
                    "--outdir",
                    td,
                    out_path,
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            pdf_path = os.path.join(td, os.path.splitext(fname)[0] + ".pdf")
            raw = subprocess.run(
                [pdftotext, pdf_path, "-"], check=True, capture_output=True, text=True
            ).stdout
            pages = [norm(pg) for pg in raw.split("\f")]
            if pages and not pages[-1]:
                pages.pop()

            def find_pg(needle, start, req=None):
                for k in range(start, len(pages)):
                    if needle in pages[k] and (req is None or req in pages[k]):
                        return k
                return find_pg(needle, start) if req else start

            p_a = find_pg("摘要", 1)
            p_ea = find_pg("Abstract", p_a + 1)
            p_tc = find_pg("目录", p_ea + 1)
            p_c1 = find_pg(norm(chap_texts[0]), p_tc + 1, req="第1页")
            real_labels = [to_roman(1), to_roman(max(2, p_ea - p_a + 1))]
            cur = p_c1
            sec_l1_norms = {norm(ct): idx + 3 for idx, ct in enumerate(chap_texts)}
            sec_l1_norms["参考文献"] = len(chap_texts) + 3
            sec_l1_norms["致谢"] = len(chap_texts) + 4
            ftr_val_nodes[0].text = "I"
            ftr_val_nodes[1].text = real_labels[1]
            ftr_val_nodes[2].text = to_roman(max(3, p_tc - p_a + 1))
            for _, t_str in doc_entries[2:]:
                nt = norm(t_str)
                cur = find_pg(nt, cur)
                lbl = str(cur - p_c1 + 1)
                real_labels.append(lbl)
                if nt in sec_l1_norms:
                    ftr_val_nodes[sec_l1_norms[nt]].text = lbl
            apply_toc(real_labels)
            doc.save(out_path)


if __name__ == "__main__":
    solve(
        sys.argv[1] if len(sys.argv) > 1 else "/workspace/input",
        sys.argv[2] if len(sys.argv) > 2 else "/workspace/output",
    )
