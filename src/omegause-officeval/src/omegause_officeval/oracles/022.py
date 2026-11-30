#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Template ambiguity note:
# The prompt text swaps template and target names ("按照『企业经营情况说明书』的格式对『企业经营异常核查呈报材料』修改").
# Inspecting the supplied files shows 『企业经营异常核查呈报材料.docx』 (青月生活广场/顾启朝) is the formatted reference
# template (A4 25/25/20/20mm, footer page-X-of-Y fields, cover with '━━━' dividers, '第X部分：'/'一、' headings, and
# caption/body/table typography), while 『企业经营情况说明书.docx』 (华中区域零售项目/林远芝) matches the cover content
# in 『华中区域零售项目经营异常核查封面.docx』 and is reformatted into Deliverable A with cover and TOC field.
# 『华中区域零售项目经营资金异常及现金流风险.docx』 has its main title updated to the new theme as Deliverable B.

import os
import re
import subprocess
import sys
import tempfile
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor

CN_L1 = {
    "一": "第一部分：",
    "二": "第二部分：",
    "三": "第三部分：",
    "四": "第四部分：",
    "五": "第五部分：",
    "六": "第六部分：",
}
CN_L2 = {"一": "一、", "二": "二、", "三": "三、"}
NEW_THEME_B = "华中区域零售项目财务资金异常、库存占用及现金流风险专项核查材料"
EDGES = ("top", "left", "bottom", "right", "insideH", "insideV")


def norm(text):
    return re.sub(r"\s+", "", (text or "").replace("　", " "))


def has_drawing(el):
    return any(
        el.find(".//" + qn(t)) is not None for t in ("w:drawing", "w:pict", "w:object")
    )


def fmt_run(run, ea="宋体", sz=12.0, bold=None, black=False):
    run.font.name = ea
    run._r.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), ea)
    run.font.size = Pt(sz)
    if bold is not None:
        run.font.bold = bold
    if black:
        run.font.color.rgb = RGBColor(0, 0, 0)


def fmt_para(para, align=None, line=None, before=None, after=None, first=None):
    if align is not None:
        para.alignment = align
    pf = para.paragraph_format
    if line is not None:
        pf.line_spacing = float(line)
    if before is not None:
        pf.space_before = Pt(before)
    if after is not None:
        pf.space_after = Pt(after)
    ppr = para._p.get_or_add_pPr()
    if ppr.spacing is not None:
        for a in ("beforeLines", "afterLines", "beforeAutospacing", "afterAutospacing"):
            ppr.spacing.attrib.pop(qn("w:" + a), None)
    if first is not None:
        pf.first_line_indent = Pt(first)
        ind = ppr.get_or_add_ind()
        for a in ("hanging", "hangingChars", "left", "leftChars", "firstLineChars"):
            ind.attrib.pop(qn("w:" + a), None)
        ind.set(qn("w:firstLineChars"), "200" if first == 24 else "0")


def add_fld(para, ftype=None, instr=None):
    el = OxmlElement("w:fldChar" if ftype else "w:instrText")
    if ftype:
        el.set(qn("w:fldCharType"), ftype)
    else:
        el.set(qn("xml:space"), "preserve")
        el.text = f" {instr} "
    para.add_run()._r.append(el)


def add_field(para, instr, val, ea="宋体", sz=12.0):
    add_fld(para, ftype="begin")
    add_fld(para, instr=instr)
    add_fld(para, ftype="separate")
    rv = para.add_run(str(val))
    fmt_run(rv, ea, sz)
    add_fld(para, ftype="end")
    return rv


def ensure_grid(tbl):
    def ok(tpr):
        b = tpr.find(qn("w:tblBorders")) if tpr is not None else None
        return b is not None and all(
            b.find(qn("w:" + e)) is not None
            and (b.find(qn("w:" + e)).get(qn("w:val")) or "none") not in ("none", "nil")
            for e in EDGES
        )

    st, valid = getattr(tbl, "style", None), ok(tbl._tbl.find(qn("w:tblPr")))
    while st is not None and not valid:
        valid = getattr(st, "element", None) is not None and ok(
            st.element.find(qn("w:tblPr"))
        )
        st = getattr(st, "base_style", None)
    if not valid:
        b = tbl._tbl.tblPr.find(qn("w:tblBorders"))
        if b is None:
            b = OxmlElement("w:tblBorders")
            tbl._tbl.tblPr.append(b)
        for e in EDGES:
            el = b.find(qn("w:" + e))
            if el is None:
                el = OxmlElement("w:" + e)
                b.append(el)
            for k, v in (
                ("val", "single"),
                ("sz", "4"),
                ("space", "0"),
                ("color", "000000"),
            ):
                el.set(qn("w:" + k), v)


def build_doc_a(in_dir, out_dir):
    tpl = Document(os.path.join(in_dir, "企业经营异常核查呈报材料.docx"))
    sep_str = next(
        (
            p.text.strip()
            for p in tpl.paragraphs[:30]
            if len(norm(p.text)) >= 3 and set(norm(p.text)) <= set("━─—-=")
        ),
        "━" * 34,
    )
    cov_doc = Document(os.path.join(in_dir, "华中区域零售项目经营异常核查封面.docx"))
    doc_a = Document(os.path.join(in_dir, "企业经营情况说明书.docx"))

    for c in doc_a.styles.element.iter(qn("w:color")):
        if (c.get(qn("w:val")) or "").upper() == "2D5D91":
            c.set(qn("w:val"), "000000")
    for sname, sz in (("Heading 1", 15.0), ("Heading 2", 14.0)):
        if sname in doc_a.styles:
            st = doc_a.styles[sname]
            st.font.name, st.font.size, st.font.bold = "黑体", Pt(sz), True
            st.element.get_or_add_rPr().get_or_add_rFonts().set(
                qn("w:eastAsia"), "黑体"
            )
            st.font.color.rgb = RGBColor(0, 0, 0)

    orig_paras = list(doc_a.paragraphs)
    sign_ids = {
        id(p._p)
        for p in orig_paras[-8:]
        if norm(p.text).startswith("说明人：林远芝")
        or re.match(r"^2026年0?5月20日$", norm(p.text))
    }
    bm_id = (
        max(
            [
                int(b.get(qn("w:id"), 0))
                for b in doc_a.element.iter(qn("w:bookmarkStart"))
                if str(b.get(qn("w:id"), "")).isdigit()
            ]
            + [100]
        )
        + 1
    )
    l1_titles = []

    for idx, p in enumerate(orig_paras):
        t = norm(p.text)
        if not t:
            if has_drawing(p._p):
                fmt_para(p, align=WD_ALIGN_PARAGRAPH.CENTER, first=0)
            continue
        if id(p._p) in sign_ids:
            p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            ppr = p._p.find(qn("w:pPr"))
            if ppr is not None and ppr.ind is not None:
                for a in ("firstLine", "firstLineChars"):
                    ppr.ind.attrib.pop(qn("w:" + a), None)
            if ppr is not None and ppr.spacing is not None:
                ppr.spacing.attrib.pop(qn("w:after"), None)
            for r in p.runs:
                if not has_drawing(r._r):
                    fmt_run(r, "宋体", 12.0, black=True)
            continue
        m1 = re.match(r"^([一二三四五六])、(.+)$", t)
        m2 = None if m1 else re.match(r"^（([一二三])）(.+)$", t)
        if m1 or m2:
            lvl = 1 if m1 else 2
            nt = (
                (CN_L1[m1.group(1)] + m1.group(2))
                if m1
                else (CN_L2[m2.group(1)] + m2.group(2))
            )
            if f"Heading {lvl}" in doc_a.styles:
                p.style = doc_a.styles[f"Heading {lvl}"]
            ppr = p._p.get_or_add_pPr()
            for tag in ("w:numPr", "w:outlineLvl"):
                el = ppr.find(qn(tag))
                if el is not None:
                    ppr.remove(el)
            for ch in list(p._p):
                if ch is not ppr:
                    p._p.remove(ch)
            fmt_para(
                p, align=WD_ALIGN_PARAGRAPH.LEFT, line=1.5, before=6, after=4, first=0
            )
            ol = OxmlElement("w:outlineLvl")
            ol.set(qn("w:val"), str(lvl - 1))
            ppr.append(ol)
            if lvl == 1:
                l1_titles.append(nt)
                bs = OxmlElement("w:bookmarkStart")
                bs.set(qn("w:id"), str(bm_id))
                bs.set(qn("w:name"), f"_Toc{len(l1_titles)}")
                p._p.append(bs)
            fmt_run(
                p.add_run(nt), "黑体", 15.0 if lvl == 1 else 14.0, bold=True, black=True
            )
            if lvl == 1:
                be = OxmlElement("w:bookmarkEnd")
                be.set(qn("w:id"), str(bm_id))
                p._p.append(be)
                bm_id += 1
            continue
        if "Normal" in doc_a.styles and (p.style.name or "").lower().startswith(
            "heading"
        ):
            p.style = doc_a.styles["Normal"]
        ol = p._p.get_or_add_pPr().find(qn("w:outlineLvl"))
        if ol is not None:
            p._p.pPr.remove(ol)
        if idx == 0 and t == "企业经营异常情况说明书":
            if "Normal" in doc_a.styles:
                p.style = doc_a.styles["Normal"]
            fmt_para(
                p, align=WD_ALIGN_PARAGRAPH.CENTER, line=1.5, before=0, after=6, first=0
            )
            ea, sz, bld = "黑体", 16.0, True
        elif "项目资金流转示意图" in t:
            fmt_para(
                p,
                align=WD_ALIGN_PARAGRAPH.CENTER,
                line=1.25,
                before=2,
                after=6,
                first=0,
            )
            ea, sz, bld = "黑体", 10.5, False
        elif idx < 10 and any(
            t.startswith(k)
            for k in ("说明人：", "联系方式：", "联系地址：", "提交日期：")
        ):
            fmt_para(
                p, align=WD_ALIGN_PARAGRAPH.LEFT, line=1.25, before=0, after=2, first=0
            )
            ea, sz, bld = "宋体", 12.0, None
        else:
            fmt_para(
                p,
                align=WD_ALIGN_PARAGRAPH.JUSTIFY,
                line=1.25,
                before=0,
                after=4,
                first=24,
            )
            ea, sz, bld = "宋体", 12.0, None
        for r in p.runs:
            if not has_drawing(r._r):
                fmt_run(r, ea, sz, bold=bld, black=True)

    for tbl in doc_a.tables:
        ensure_grid(tbl)
        for ri, row in enumerate(tbl.rows):
            for cell in row.cells:
                for p in cell.paragraphs:
                    if len(p.runs) > 1 and any(r.text for r in p.runs):
                        for r in list(p.runs):
                            if r.text == "" and all(c.tag == qn("w:rPr") for c in r._r):
                                r._r.getparent().remove(r._r)
                    fmt_para(p, align=WD_ALIGN_PARAGRAPH.CENTER, first=0)
                    for r in p.runs:
                        if not has_drawing(r._r):
                            fmt_run(r, "宋体", 12.0, bold=True if ri == 0 else None)

    anchor = orig_paras[0]

    def add_sep():
        sp = anchor.insert_paragraph_before()
        fmt_para(
            sp, align=WD_ALIGN_PARAGRAPH.CENTER, line=1.25, before=4, after=4, first=0
        )
        fmt_run(sp.add_run(sep_str), "宋体", 10.0, black=True)

    def add_brk():
        bp = anchor.insert_paragraph_before()
        fmt_para(bp, line=1.0, before=0, after=0, first=0)
        br = OxmlElement("w:br")
        br.set(qn("w:type"), "page")
        bp.add_run()._r.append(br)

    for cp in cov_doc.paragraphs:
        s, ns = cp.text.strip(), norm(cp.text)
        if not ns or "华中区域零售项目经营异常核查封面" in ns:
            continue
        if set(ns) <= set("━─—-="):
            add_sep()
            continue
        if ns.startswith("【") or ns.startswith("呈报人"):
            add_sep()
        np = anchor.insert_paragraph_before()
        is_main = ns == "专项核查呈报材料"
        fmt_para(
            np,
            align=WD_ALIGN_PARAGRAPH.CENTER,
            line=1.35,
            before=20 if is_main else 0,
            after=10 if is_main else 3,
            first=0,
        )
        fmt_run(
            np.add_run(s),
            "黑体" if is_main else "宋体",
            22.0 if is_main else 15.0,
            bold=is_main,
            black=True,
        )
    add_brk()

    toc_h = anchor.insert_paragraph_before()
    fmt_para(
        toc_h, align=WD_ALIGN_PARAGRAPH.CENTER, line=1.5, before=6, after=12, first=0
    )
    fmt_run(toc_h.add_run("目录"), "黑体", 15.0, bold=True, black=True)

    toc_pg_runs = []
    for k, title in enumerate(l1_titles):
        ep = anchor.insert_paragraph_before()
        fmt_para(
            ep, align=WD_ALIGN_PARAGRAPH.LEFT, line=1.5, before=0, after=4, first=0
        )
        ep.paragraph_format.tab_stops.add_tab_stop(
            Mm(160), WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS
        )
        if k == 0:
            add_fld(ep, ftype="begin")
            add_fld(ep, instr='TOC \\o "1-1" \\h \\z \\u')
            add_fld(ep, ftype="separate")
        fmt_run(ep.add_run(title), "宋体", 12.0, black=True)
        fmt_run(ep.add_run("\t"), "宋体", 12.0)
        toc_pg_runs.append(
            add_field(ep, f"PAGEREF _Toc{k + 1} \\h", 3 + k, "宋体", 12.0)
        )
        if k == len(l1_titles) - 1:
            add_fld(ep, ftype="end")
    add_brk()

    r_total = None
    for si, sec in enumerate(doc_a.sections):
        sec.page_width, sec.page_height = Mm(210), Mm(297)
        sec.left_margin = sec.right_margin = Mm(25)
        sec.top_margin = sec.bottom_margin = Mm(20)
        sec.different_first_page_header_footer = False
        if si == 0:
            ftr = sec.footer
            ftr.is_linked_to_previous = False
            for p in list(ftr.paragraphs)[1:]:
                p._p.getparent().remove(p._p)
            fp = ftr.paragraphs[0] if ftr.paragraphs else ftr.add_paragraph()
            for ch in list(fp._p):
                fp._p.remove(ch)
            fmt_para(
                fp,
                align=WD_ALIGN_PARAGRAPH.CENTER,
                line=1.0,
                before=0,
                after=0,
                first=0,
            )
            fmt_run(fp.add_run("第 "), "宋体", 9.0)
            add_field(fp, "PAGE", 1, "宋体", 9.0)
            fmt_run(fp.add_run(" 页 共 "), "宋体", 9.0)
            r_total = add_field(fp, "NUMPAGES", 8, "宋体", 9.0)
            fmt_run(fp.add_run(" 页"), "宋体", 9.0)
        else:
            sec.footer.is_linked_to_previous = True

    out_a = os.path.join(out_dir, "企业经营情况说明书.docx")
    doc_a.save(out_a)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(
                [
                    "soffice",
                    f"-env:UserInstallation=file://{tmp}/lo",
                    "--headless",
                    "--convert-to",
                    "pdf",
                    "--outdir",
                    tmp,
                    out_a,
                ],
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=60,
            )
            raw = subprocess.run(
                ["pdftotext", os.path.join(tmp, "企业经营情况说明书.pdf"), "-"],
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=30,
            ).stdout
            pages = raw.decode("utf-8", errors="ignore").split("\f")
            if pages and not pages[-1].strip():
                pages.pop()
            if pages:
                if r_total is not None:
                    r_total.text = str(len(pages))
                cur = (
                    next((i for i, pg in enumerate(pages) if "目录" in norm(pg)), 1) + 1
                )
                for k, title in enumerate(l1_titles):
                    key = norm(title)
                    cur = next(
                        (i for i in range(cur, len(pages)) if key in norm(pages[i])),
                        cur,
                    )
                    toc_pg_runs[k].text = str(cur + 1)
                doc_a.save(out_a)
    except Exception:
        pass


def build_doc_b(in_dir, out_dir):
    doc_b = Document(
        os.path.join(in_dir, "华中区域零售项目经营资金异常及现金流风险.docx")
    )
    title_p = next((p for p in doc_b.paragraphs if norm(p.text)), None)
    if title_p is not None:
        vis = [r for r in title_p.runs if r.text and r.text.strip()]
        keep = (
            vis[0] if vis else (title_p.runs[0] if title_p.runs else title_p.add_run())
        )
        keep.text = NEW_THEME_B
        for r in list(title_p.runs):
            if r._r is not keep._r:
                r._r.getparent().remove(r._r)
    for p in list(doc_b.paragraphs):
        if p is not title_p and norm(p.text) == "专项核查报告":
            p._p.getparent().remove(p._p)
    doc_b.save(os.path.join(out_dir, f"{NEW_THEME_B}.docx"))


def main():
    in_dir = sys.argv[1] if len(sys.argv) > 1 else "/workspace/input"
    out_dir = sys.argv[2] if len(sys.argv) > 2 else "/workspace/output"
    os.makedirs(out_dir, exist_ok=True)
    build_doc_a(in_dir, out_dir)
    build_doc_b(in_dir, out_dir)


if __name__ == "__main__":
    main()
