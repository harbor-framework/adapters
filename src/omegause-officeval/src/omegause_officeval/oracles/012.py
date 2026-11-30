#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Template ambiguities documented from the supplied format specification:
# 1. TOC title: TOC section specifies 22pt (Erhao) SimHei centered, while body rules list TOC under Level-1 (15pt);
#    22pt SimHei non-heading is used so TOC matches its dedicated rule and does not list itself.
# 2. Paper title: sample TOC lists paper title, whereas body rules state paper title is not a heading (16pt SimHei bold,
#    2x line spacing, 2 lines before/after); formatted as non-heading centered title.
# 3. Keywords / Research direction / Key words: only Chinese keywords explicitly state 2-char indent and 14pt SimHei
#    label; applied consistently across all three metadata lines (14pt bold label + 14pt SimSun/TNR content).
# 4. Acknowledgments title: specifies Heading 1 style with 16pt SimHei, 1x spacing, 1 line before/after (overriding
#    general 15pt Heading 1); preserved as Heading 1 with pageBreakBefore after removing trailing blank lines.
# 5. References body & manuscript type: flush-left references follow main body 12pt SimSun/TNR 1.5x spacing; existing
#    survey-report cover, header, declaration, signature, and section numbering are preserved.

import os
import re
import shutil
import subprocess
import sys
import tempfile
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph


def _norm(text):
    return re.sub(r"\s+", "", text or "")


def _vis_text(p_el):
    out = []
    for node in p_el.iter():
        if node.tag == qn("w:t"):
            r = node.getparent()
            if r is not None and r.find(qn("w:instrText")) is None:
                out.append(node.text or "")
        elif (
            node.tag == qn("w:tab")
            and node.getparent() is not None
            and node.getparent().tag == qn("w:r")
        ):
            out.append("\t")
    return "".join(out)


def _sub(parent, tag):
    el = parent.find(qn(tag))
    if el is not None:
        return el
    fn = getattr(parent, "get_or_add_" + tag.split(":")[1], None)
    if fn is not None:
        return fn()
    el = OxmlElement(tag)
    anchor = parent.find(qn("w:rPr"))
    if anchor is None:
        anchor = parent.find(qn("w:sectPr"))
    if anchor is not None:
        anchor.addprevious(el)
    else:
        parent.append(el)
    return el


def _set_rpr(rpr, size, ea="宋体", latin="Times New Roman", bold=None):
    rf = _sub(rpr, "w:rFonts")
    for k in ("w:eastAsiaTheme", "w:asciiTheme", "w:hAnsiTheme", "w:cstheme"):
        rf.attrib.pop(qn(k), None)
    for k, v in (
        ("w:eastAsia", ea),
        ("w:ascii", latin),
        ("w:hAnsi", latin),
        ("w:cs", latin),
    ):
        rf.set(qn(k), v)
    _sub(rpr, "w:sz").set(qn("w:val"), str(size))
    _sub(rpr, "w:szCs").set(qn("w:val"), str(size))
    if bold is not None:
        val = "1" if bold else "0"
        _sub(rpr, "w:b").set(qn("w:val"), val)
        _sub(rpr, "w:bCs").set(qn("w:val"), val)


def _fmt_runs(p_el, size, ea="宋体", latin="Times New Roman", bold=None):
    _set_rpr(_sub(p_el.get_or_add_pPr(), "w:rPr"), size, ea, latin, bold)
    for r in p_el.iter(qn("w:r")):
        if r.find(qn("w:instrText")) is None:
            _set_rpr(r.get_or_add_rPr(), size, ea, latin, bold)


def _fmt_ppr(
    p_el,
    jc=None,
    left=0,
    left_ch=0,
    first=0,
    first_ch=0,
    line=240,
    b_ln=0,
    a_ln=0,
    style_id=False,
    plain=False,
):
    ppr = p_el.get_or_add_pPr()
    if style_id is not False:
        if style_id:
            _sub(ppr, "w:pStyle").set(qn("w:val"), style_id)
        elif ppr.find(qn("w:pStyle")) is not None:
            ppr.remove(ppr.find(qn("w:pStyle")))
    if plain:
        for t in ("w:outlineLvl", "w:numPr"):
            if ppr.find(qn(t)) is not None:
                ppr.remove(ppr.find(qn(t)))
    if jc:
        _sub(ppr, "w:jc").set(qn("w:val"), jc)
    ind = _sub(ppr, "w:ind")
    ind.attrib.clear()
    ind.set(qn("w:left"), str(left))
    ind.set(qn("w:leftChars"), str(left_ch))
    ind.set(qn("w:firstLine"), str(first))
    ind.set(qn("w:firstLineChars"), str(first_ch))
    if first == 0 and first_ch == 0:
        ind.set(qn("w:hanging"), "0")
        ind.set(qn("w:hangingChars"), "0")
    sp = _sub(ppr, "w:spacing")
    sp.attrib.clear()
    sp.set(qn("w:line"), str(line))
    sp.set(qn("w:lineRule"), "auto")
    sp.set(qn("w:beforeLines"), str(b_ln))
    sp.set(qn("w:afterLines"), str(a_ln))
    sp.set(qn("w:before"), str(int(round(b_ln * 3.12))) if b_ln else "0")
    sp.set(qn("w:after"), str(int(round(a_ln * 3.12))) if a_ln else "0")


def _update_toc_pages(doc, sdt_content, out_path):
    if not (shutil.which("soffice") and shutil.which("pdftotext")):
        return
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(
            [
                "soffice",
                f"-env:UserInstallation=file://{tmp}/profile",
                "--headless",
                "--convert-to",
                "pdf",
                "--outdir",
                tmp,
                out_path,
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        pdf = os.path.join(
            tmp, os.path.splitext(os.path.basename(out_path))[0] + ".pdf"
        )
        txt = subprocess.run(
            ["pdftotext", pdf, "-"], check=True, capture_output=True, text=True
        ).stdout
    pages, started = [], False
    for raw_pg in txt.split("\f"):
        lines = [ln.strip() for ln in raw_pg.splitlines() if ln.strip()]
        if not lines:
            continue
        if any(_norm(ln) == "摘要" for ln in lines):
            started = True
        if started and re.match(r"^([IVXLCDM]+|\d+)$", lines[-1]):
            pages.append(({_norm(ln) for ln in lines[:-1]}, lines[-1]))
    changed = False
    for p in sdt_content.findall(qn("w:p")):
        lbl = _norm(
            re.sub(r"[.．·\s]*[0-9IVXivx]+\s*$", "", _vis_text(p).split("\t")[0])
        )
        pg_no = next((num for ln_set, num in pages if lbl in ln_set), None)
        t_nodes = [
            t
            for r in p.iter(qn("w:r"))
            if r.find(qn("w:instrText")) is None
            for t in r.findall(qn("w:t"))
            if (t.text or "").strip()
        ]
        if (
            pg_no
            and t_nodes
            and re.match(r"^([IVXLCDM]+|\d+)$", t_nodes[-1].text.strip())
        ):
            t_nodes[-1].text = pg_no
            changed = True
    if changed:
        doc.save(out_path)


def solve(in_arg="/workspace/input", out_arg="/workspace/output"):
    in_path = (
        in_arg
        if os.path.isfile(in_arg)
        else sorted(
            os.path.join(in_arg, f)
            for f in os.listdir(in_arg)
            if f.lower().endswith(".docx") and not f.startswith("~") and "格式" not in f
        )[0]
    )
    out_path = (
        out_arg
        if out_arg.lower().endswith(".docx")
        else os.path.join(out_arg, os.path.basename(in_path))
    )
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)

    doc = Document(in_path)
    def_sid, style_by_name = None, {}
    for s in doc.styles.element.findall(qn("w:style")):
        if s.get(qn("w:type")) == "paragraph":
            sid = s.get(qn("w:styleId"))
            if s.get(qn("w:default")) == "1" and def_sid is None:
                def_sid = sid
            nm = s.find(qn("w:name"))
            if nm is not None and nm.get(qn("w:val")):
                style_by_name[nm.get(qn("w:val")).strip().lower()] = (sid, s)

    h1_sid = (style_by_name.get("heading 1") or style_by_name.get("标题 1") or (None,))[
        0
    ]
    h2_sid = (style_by_name.get("heading 2") or style_by_name.get("标题 2") or (None,))[
        0
    ]
    for lvl, names in enumerate(
        (("toc 1", "目录 1"), ("toc 2", "目录 2"), ("toc 3", "目录 3"))
    ):
        item = style_by_name.get(names[0]) or style_by_name.get(names[1])
        if item:
            _fmt_ppr(item[1], left=lvl * 280, left_ch=lvl * 100, line=360)
            _set_rpr(_sub(item[1], "w:rPr"), 28, "宋体", "Times New Roman", False)

    body = doc.element.body
    sdt = body.find(qn("w:sdt"))
    sdt_content = sdt.find(qn("w:sdtContent"))
    all_p = [c for c in body if c.tag == qn("w:p")]
    sdt_pos = list(body).index(sdt)
    before_sdt = [c for c in list(body)[:sdt_pos] if c.tag == qn("w:p")]
    after_sdt = [c for c in list(body)[sdt_pos + 1 :] if c.tag == qn("w:p")]

    toc_title = next(p for p in reversed(before_sdt) if _norm(_vis_text(p)) == "目录")
    _fmt_ppr(
        toc_title, jc="center", line=480, b_ln=50, a_ln=50, style_id=def_sid, plain=True
    )
    _fmt_runs(toc_title, 44, ea="黑体")

    find_after = lambda pred, start=0: next(
        i for i in range(start, len(after_sdt)) if pred(after_sdt[i])
    )
    abs_cn_i = find_after(lambda p: _norm(_vis_text(p)) == "摘要")
    kw_cn_i = find_after(
        lambda p: _vis_text(p).strip().startswith("关键词"), abs_cn_i + 1
    )
    res_i = find_after(
        lambda p: _vis_text(p).strip().startswith("研究方向"), kw_cn_i + 1
    )
    abs_en_i = find_after(lambda p: _vis_text(p).strip() == "Abstract", res_i + 1)
    kw_en_i = find_after(
        lambda p: _vis_text(p).strip().lower().startswith("key words"), abs_en_i + 1
    )
    paper_i = find_after(lambda p: bool(_norm(_vis_text(p))), kw_en_i + 1)
    ref_i = find_after(lambda p: _norm(_vis_text(p)) == "参考文献", paper_i + 1)
    thx_i = find_after(lambda p: _norm(_vis_text(p)) == "致谢", ref_i + 1)

    paper_norm = _norm(_vis_text(after_sdt[paper_i]))
    for p in list(sdt_content.findall(qn("w:p"))):
        raw = _vis_text(p)
        if not _norm(raw):
            continue
        lbl = _norm(re.sub(r"[.．·\s]*[0-9IVXivx]+\s*$", "", raw.split("\t")[0]))
        if lbl == paper_norm:
            sdt_content.remove(p)
            continue
        lvl2 = bool(re.match(r"^（[一二三四五六七八九十]+）", lbl))
        _fmt_ppr(p, left=280 if lvl2 else 0, left_ch=100 if lvl2 else 0, line=360)
        _fmt_runs(p, 28, ea="宋体", latin="Times New Roman", bold=False)

    for idx in (abs_cn_i, abs_en_i, ref_i):
        _fmt_ppr(
            after_sdt[idx], jc="center", line=480, b_ln=50, a_ln=50, style_id=h1_sid
        )
        _fmt_runs(after_sdt[idx], 30, ea="黑体")

    for i in list(range(abs_cn_i + 1, kw_cn_i)) + list(range(abs_en_i + 1, kw_en_i)):
        if _norm(_vis_text(after_sdt[i])):
            _fmt_ppr(
                after_sdt[i],
                jc="both",
                first=560,
                first_ch=200,
                line=240,
                style_id=def_sid,
                plain=True,
            )
            _fmt_runs(after_sdt[i], 28, ea="宋体", latin="Times New Roman", bold=False)

    for idx in (kw_cn_i, res_i, kw_en_i):
        p = after_sdt[idx]
        txt = _vis_text(p)
        sep = "：" if "：" in txt else ":"
        head, tail = txt.split(sep, 1)
        _fmt_ppr(
            p,
            jc="both",
            first=560,
            first_ch=200,
            line=240,
            style_id=def_sid,
            plain=True,
        )
        _set_rpr(
            _sub(p.get_or_add_pPr(), "w:rPr"), 28, "宋体", "Times New Roman", False
        )
        for r in list(p.findall(qn("w:r"))):
            p.remove(r)
        for part, ea, bld in ((head + sep, "黑体", True), (tail, "宋体", False)):
            r = OxmlElement("w:r")
            _set_rpr(r.get_or_add_rPr(), 28, ea, "Times New Roman", bld)
            t = OxmlElement("w:t")
            t.set(qn("xml:space"), "preserve")
            t.text = part
            r.append(t)
            p.append(r)

    _fmt_ppr(
        after_sdt[paper_i],
        jc="center",
        line=480,
        b_ln=200,
        a_ln=200,
        style_id=def_sid,
        plain=True,
    )
    _fmt_runs(after_sdt[paper_i], 32, ea="黑体", bold=True)

    for i in range(paper_i + 1, ref_i):
        s = _vis_text(after_sdt[i]).strip()
        if len(s) < 35 and re.match(r"^[一二三四五六七八九十]+、", s):
            h1_sid = h1_sid or after_sdt[i].pPr.pStyle.val
            _fmt_ppr(
                after_sdt[i], jc="center", line=480, b_ln=50, a_ln=50, style_id=h1_sid
            )
            _fmt_runs(after_sdt[i], 30, ea="黑体")
        elif len(s) < 35 and re.match(r"^（[一二三四五六七八九十]+）", s):
            h2_sid = h2_sid or (
                after_sdt[i].pPr.pStyle.val
                if after_sdt[i].pPr is not None and after_sdt[i].pPr.pStyle is not None
                else None
            )
            _fmt_ppr(
                after_sdt[i], jc="left", line=240, b_ln=50, a_ln=50, style_id=h2_sid
            )
            _fmt_runs(after_sdt[i], 28, ea="黑体", bold=True)

    for i in range(ref_i + 1, thx_i):
        p = after_sdt[i]
        s = _vis_text(p).strip()
        if re.match(r"^\[\d+\]", s):
            _fmt_ppr(p, jc="left", line=360, style_id=def_sid, plain=True)
            _fmt_runs(p, 24, ea="宋体", latin="Times New Roman", bold=False)
        elif (
            not _norm(s)
            and p.find(".//" + qn("w:sectPr")) is None
            and p.find(".//" + qn("w:bookmarkStart")) is None
        ):
            body.remove(p)

    Paragraph(after_sdt[thx_i], doc).paragraph_format.page_break_before = True
    for p in after_sdt[thx_i + 1 :]:
        if _norm(_vis_text(p)):
            _fmt_ppr(
                p,
                jc="both",
                first=480,
                first_ch=200,
                line=360,
                style_id=def_sid,
                plain=True,
            )
            _fmt_runs(p, 24, ea="宋体", latin="Times New Roman", bold=False)

    # Give the abstracts one explicit page boundary and restart the body numbering.
    for p in after_sdt[abs_cn_i + 1 : abs_en_i]:
        if (
            not _norm(_vis_text(p))
            and p.find(".//" + qn("w:sectPr")) is None
            and p.find(".//" + qn("w:drawing")) is None
        ):
            body.remove(p)
    Paragraph(after_sdt[abs_en_i], doc).paragraph_format.page_break_before = True
    final_section = doc.sections[-1]._sectPr
    pg = final_section.find(qn("w:pgNumType"))
    if pg is None:
        pg = OxmlElement("w:pgNumType")
        final_section.find(qn("w:cols")).addprevious(pg)
    pg.set(qn("w:fmt"), "decimal")
    pg.set(qn("w:start"), "1")
    doc.save(out_path)
    _update_toc_pages(doc, sdt_content, out_path)


if __name__ == "__main__":
    solve(*(sys.argv[1:3]))
