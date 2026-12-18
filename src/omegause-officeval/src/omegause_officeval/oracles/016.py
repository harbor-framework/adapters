#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic reference solver for OfficeVal Task 016.

Template ambiguities documented:
1. Cover fields (题目/学号/姓名/专业/指导老师): The reference document leaves all
   five fields as blank underlined lines, and no student/advisor metadata is
   given; keeping uniform blank underlined fields (~11 chars wide) matches it.
2. Conclusion heading: The draft writes "六、结论", whereas the reference
   template uses unnumbered H1 "结论" (alongside "参考文献" and "致谢"), each
   starting on a new page.
3. Extra forms ("论文评审表"/"答辩记录表") and English Abstract in the reference
   file are excluded as out-of-scope for the target thesis.
"""

import io, os, re, shutil, subprocess, sys, tempfile, unicodedata
from docx import Document
from docx.enum.section import WD_ORIENT, WD_SECTION
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.image.image import Image
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt

CN_NUM = ["", "一", "二", "三", "四", "五", "六", "七", "八", "九", "十"]


def find_file(d, target):
    t = unicodedata.normalize("NFC", target)
    for fn in os.listdir(d):
        if unicodedata.normalize("NFC", fn) == t:
            return os.path.join(d, fn)
    return os.path.join(d, target)


def fmt_run(run, east_asia, size_pt, bold=False, underline=False):
    run.font.name = "Times New Roman"
    run.font.size = Pt(size_pt)
    run.font.bold = bold
    if underline:
        run.underline = True
    rPr = run._element.get_or_add_rPr()
    rf = rPr.find(qn("w:rFonts"))
    if rf is None:
        rf = OxmlElement("w:rFonts")
        rPr.insert(0, rf)
    for attr, val in (
        ("w:ascii", "Times New Roman"),
        ("w:hAnsi", "Times New Roman"),
        ("w:eastAsia", east_asia),
        ("w:cs", "Times New Roman"),
    ):
        rf.set(qn(attr), val)
    return run


def set_indent(p, first_pt=0, hanging_pt=0, left_pt=0):
    pPr = p._element.get_or_add_pPr()
    ind = pPr.find(qn("w:ind"))
    if ind is None:
        ind = OxmlElement("w:ind")
        pPr.append(ind)
    ind.attrib.clear()
    if first_pt:
        ind.set(qn("w:firstLineChars"), "200")
        ind.set(qn("w:firstLine"), str(int(round(first_pt * 20))))
    elif hanging_pt:
        tw = str(int(round(hanging_pt * 20)))
        ind.set(qn("w:left"), tw)
        ind.set(qn("w:hanging"), tw)
    else:
        ind.set(qn("w:left"), str(int(round(left_pt * 20))))
        ind.set(qn("w:firstLine"), "0")


def add_field(p, instr, text, east_asia="宋体", size_pt=10.5):
    def fchar(kind):
        r = fmt_run(p.add_run(), east_asia, size_pt)
        el = OxmlElement("w:fldChar")
        el.set(qn("w:fldCharType"), kind)
        r._element.append(el)

    fchar("begin")
    ri = fmt_run(p.add_run(), east_asia, size_pt)
    it = OxmlElement("w:instrText")
    it.set(qn("xml:space"), "preserve")
    it.text = f" {instr} "
    ri._element.append(it)
    fchar("separate")
    rv = fmt_run(p.add_run(text), east_asia, size_pt) if text is not None else None
    fchar("end")
    return rv


def extract_cover_images(ref_doc, in_dir):
    idx = next(
        (
            i
            for i, p in enumerate(ref_doc.paragraphs)
            if re.sub(r"\s+", "", p.text) == "成教本科毕业论文"
        ),
        0,
    )
    imgs = []
    for pi, p in enumerate(ref_doc.paragraphs[:idx]):
        for tag, attr in (
            ("{http://schemas.openxmlformats.org/drawingml/2006/main}blip", "embed"),
            ("{urn:schemas-microsoft-com:vml}imagedata", "id"),
        ):
            for el in p._element.findall(f".//{tag}"):
                rid = el.get(
                    f"{{http://schemas.openxmlformats.org/officeDocument/2006/relationships}}{attr}"
                )
                if rid in ref_doc.part.related_parts:
                    b = ref_doc.part.related_parts[rid].blob
                    im = Image.from_blob(b)
                    imgs.append((b, im.px_width / max(im.px_height, 1), pi))
    if len(imgs) < 2:
        imgs = []
        for fn in sorted(os.listdir(in_dir)):
            if fn.lower().endswith((".jpg", ".jpeg", ".png")):
                b = open(os.path.join(in_dir, fn), "rb").read()
                im = Image.from_blob(b)
                imgs.append((b, im.px_width / max(im.px_height, 1), 0))
    return imgs[:2]


def next_section(doc):
    sec = doc.add_section(WD_SECTION.NEW_PAGE)
    bp = doc.paragraphs[-1].paragraph_format
    bp.space_before = bp.space_after = Pt(0)
    bp.line_spacing = Pt(1)
    return sec


def solve(in_dir="/workspace/input", out_arg="/workspace/output"):
    src_name = "小微企业财务数据管理规范化问题及改进路径研究.docx"
    src_doc = Document(find_file(in_dir, src_name))
    ref_doc = Document(find_file(in_dir, "澄禾社区生鲜服务满意度研究.docx"))
    doc = Document()

    for sname, ea, sz, align in (
        ("Normal", "宋体", 12, WD_ALIGN_PARAGRAPH.JUSTIFY),
        ("Heading 1", "黑体", 16, WD_ALIGN_PARAGRAPH.CENTER),
        ("Heading 2", "黑体", 14, WD_ALIGN_PARAGRAPH.LEFT),
    ):
        st = doc.styles[sname]
        st.font.name = "Times New Roman"
        st.font.size = Pt(sz)
        st.font.bold = sname != "Normal"
        rPr = st.element.get_or_add_rPr()
        for c in list(rPr.findall(qn("w:color"))):
            rPr.remove(c)
        rf = rPr.find(qn("w:rFonts"))
        if rf is None:
            rf = OxmlElement("w:rFonts")
        if rf.getparent() is None:
            rPr.insert(0, rf)
        rf.set(qn("w:eastAsia"), ea)
        pf = st.paragraph_format
        pf.alignment = align
        pf.line_spacing_rule = WD_LINE_SPACING.ONE_POINT_FIVE
        pf.space_before = Pt(
            12 if sname == "Heading 1" else (6 if sname == "Heading 2" else 0)
        )
        pf.space_after = Pt(6 if sname != "Normal" else 0)
    for sname, lpt in (("TOC 1", 0), ("TOC 2", 24)):
        st = (
            doc.styles[sname]
            if sname in doc.styles
            else doc.styles.add_style(sname, WD_STYLE_TYPE.PARAGRAPH)
        )
        st.paragraph_format.left_indent = Pt(lpt)

    # Section 0: Cover
    imgs = extract_cover_images(ref_doc, in_dir)
    small_first = imgs[0][1] <= imgs[1][1]
    dims = (
        [(Cm(2.8), Cm(2.8)), (Cm(11.5), Cm(2.9))]
        if small_first
        else [(Cm(11.5), Cm(2.9)), (Cm(2.8), Cm(2.8))]
    )
    if imgs[0][2] == imgs[1][2]:
        order = [0, 1] if small_first else [1, 0]
        p_im = doc.add_paragraph()
        p_im.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_im.paragraph_format.space_after = Pt(24)
        for k, idx in enumerate(order):
            if k:
                fmt_run(p_im.add_run(" "), "黑体", 12)
            p_im.add_run().add_picture(
                io.BytesIO(imgs[idx][0]), width=dims[idx][0], height=dims[idx][1]
            )
    else:
        for idx in (0, 1):
            p_im = doc.add_paragraph()
            p_im.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p_im.paragraph_format.space_after = Pt(18 if idx else 6)
            p_im.add_run().add_picture(
                io.BytesIO(imgs[idx][0]), width=dims[idx][0], height=dims[idx][1]
            )

    pt = doc.add_paragraph()
    pt.alignment = WD_ALIGN_PARAGRAPH.CENTER
    pt.paragraph_format.space_before, pt.paragraph_format.space_after = Pt(18), Pt(48)
    fmt_run(pt.add_run("成教本科毕业论文"), "黑体", 36, bold=True)

    for lbl in ("题　　目 ", "学　　号 ", "姓　　名 ", "专　　业 ", "指导老师 "):
        pf_row = doc.add_paragraph()
        pf_row.alignment = WD_ALIGN_PARAGRAPH.CENTER
        pf_row.paragraph_format.space_after = Pt(18)
        fmt_run(pf_row.add_run(lbl), "黑体", 16, bold=True)
        fmt_run(pf_row.add_run("\u00a0" * 22), "黑体", 16, bold=True, underline=True)

    pd = doc.add_paragraph()
    pd.alignment = WD_ALIGN_PARAGRAPH.CENTER
    pd.paragraph_format.space_before = Pt(72)
    fmt_run(pd.add_run("2026年3月"), "黑体", 14, bold=True)

    # Section 1: Originality Declaration
    next_section(doc)
    p_dt = doc.add_paragraph()
    p_dt.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_dt.paragraph_format.space_before, p_dt.paragraph_format.space_after = (
        Pt(12),
        Pt(24),
    )
    fmt_run(p_dt.add_run("原创性声明及使用授权声明"), "宋体", 22, bold=True)
    for pref in ("本人郑重声明", "本人了解学校", "本人同意学校保存"):
        txt = next(
            p.text.strip()
            for p in ref_doc.paragraphs
            if re.sub(r"\s+", "", p.text).startswith(pref)
        )
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        p.paragraph_format.line_spacing_rule = WD_LINE_SPACING.ONE_POINT_FIVE
        set_indent(p, first_pt=28)
        fmt_run(p.add_run(txt), "宋体", 14)
    ps = doc.add_paragraph()
    ps.alignment = WD_ALIGN_PARAGRAPH.LEFT
    ps.paragraph_format.space_before = Pt(36)
    fmt_run(ps.add_run("论文作者签名："), "宋体", 12)
    fmt_run(ps.add_run("\u00a0" * 14), "宋体", 12, underline=True)
    fmt_run(ps.add_run("        日  期："), "宋体", 12)
    fmt_run(ps.add_run("\u00a0" * 14), "宋体", 12, underline=True)

    # Section 2: Table of Contents (populated once body headings are parsed)
    next_section(doc)
    p_toc = doc.add_paragraph()
    p_toc.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_toc.paragraph_format.space_before, p_toc.paragraph_format.space_after = (
        Pt(12),
        Pt(18),
    )
    fmt_run(p_toc.add_run("目录"), "宋体", 22, bold=True)
    sdt = OxmlElement("w:sdt")
    properties = OxmlElement("w:sdtPr")
    part = OxmlElement("w:docPartObj")
    gallery = OxmlElement("w:docPartGallery")
    gallery.set(qn("w:val"), "Table of Contents")
    part.append(gallery)
    part.append(OxmlElement("w:docPartUnique"))
    properties.append(part)
    sdt.append(properties)
    sdt_content = OxmlElement("w:sdtContent")
    sdt.append(sdt_content)
    p_toc._element.addnext(sdt)

    # Section 3: Body
    sec_body = next_section(doc)
    raw = [p.text.strip() for p in src_doc.paragraphs if p.text.strip()]
    paper_title, abs_text, kw_text, items, in_ref, ref_n, i = (
        "",
        "",
        "",
        [],
        False,
        0,
        0,
    )
    while i < len(raw):
        t, norm = raw[i], re.sub(r"\s+", "", raw[i])
        if t.startswith(("标题：", "标题:")):
            paper_title = re.sub(r"^标题[：:]\s*", "", t)
        elif norm == "摘要" and i + 1 < len(raw):
            abs_text = raw[i + 1]
            i += 1
        elif norm.startswith(("摘要：", "摘要:")):
            abs_text = re.sub(r"^摘\s*要[：:]\s*", "", t)
        elif norm.startswith("关键词"):
            kw_text = re.sub(r"^关键词[：:]\s*", "", t)
        elif norm in ("结论", "参考文献", "致谢"):
            in_ref = norm == "参考文献"
            items.append(("h1", norm, True))
        elif re.match(r"^([一二三四五六七八九十]+)[、\s]+(.+)$", t):
            cnum, rest = re.match(r"^([一二三四五六七八九十]+)[、\s]+(.+)$", t).groups()
            is_conc = rest.strip() in ("结论", "结语", "结束语")
            items.append(
                ("h1", "结论" if is_conc else f"{cnum} {rest.strip()}", is_conc)
            )
        elif not in_ref and re.match(r"^(\d+)\.(\d+)\s*(.+)$", t):
            _, sub, rest = re.match(r"^(\d+)\.(\d+)\s*(.+)$", t).groups()
            items.append(("h2", f"（{CN_NUM[int(sub)]}）{rest.strip()}", False))
        elif in_ref:
            ref_n += 1
            items.append(
                (
                    "ref",
                    f"[{ref_n}] " + re.sub(r"^(?:\[\d+\]|\d+[\.、])\s*", "", t),
                    False,
                )
            )
        else:
            items.append(("body", t, False))
        i += 1

    pb_title = doc.add_paragraph()
    pb_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    pb_title.paragraph_format.space_before, pb_title.paragraph_format.space_after = (
        Pt(6),
        Pt(12),
    )
    fmt_run(pb_title.add_run(paper_title), "黑体", 18, bold=True)

    for lbl, content, sp_after in (
        ("摘  要：", abs_text, 0),
        ("关键词：", kw_text, 12),
    ):
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        p.paragraph_format.line_spacing_rule = WD_LINE_SPACING.ONE_POINT_FIVE
        p.paragraph_format.space_after = Pt(sp_after)
        set_indent(p, first_pt=24)
        fmt_run(p.add_run(lbl), "黑体", 14, bold=True)
        fmt_run(p.add_run(content), "宋体", 12)

    toc_entries, bm_id = [], 0
    for kind, txt, new_pg in items:
        if kind in ("h1", "h2"):
            bm_id += 1
            bm_name = f"_Toc{bm_id}"
            p = doc.add_paragraph(style="Heading 1" if kind == "h1" else "Heading 2")
            p.alignment = (
                WD_ALIGN_PARAGRAPH.CENTER if kind == "h1" else WD_ALIGN_PARAGRAPH.LEFT
            )
            p.paragraph_format.line_spacing_rule = WD_LINE_SPACING.ONE_POINT_FIVE
            p.paragraph_format.keep_with_next = True
            if new_pg:
                p.paragraph_format.page_break_before = True
            set_indent(p)
            bs, be = OxmlElement("w:bookmarkStart"), OxmlElement("w:bookmarkEnd")
            bs.set(qn("w:id"), str(bm_id))
            bs.set(qn("w:name"), bm_name)
            be.set(qn("w:id"), str(bm_id))
            p._element.append(bs)
            fmt_run(p.add_run(txt), "黑体", 16 if kind == "h1" else 14, bold=True)
            p._element.append(be)
            toc_entries.append((1 if kind == "h1" else 2, txt, bm_name, new_pg))
        elif kind == "ref":
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            p.paragraph_format.line_spacing_rule = WD_LINE_SPACING.ONE_POINT_FIVE
            set_indent(p, hanging_pt=21)
            fmt_run(p.add_run(txt), "宋体", 10.5)
        else:
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            p.paragraph_format.line_spacing_rule = WD_LINE_SPACING.ONE_POINT_FIVE
            set_indent(p, first_pt=24)
            fmt_run(p.add_run(txt), "宋体", 12)

    toc_refs = []
    for idx_e, (lvl, txt, bm_name, new_pg) in enumerate(toc_entries):
        tp = doc.add_paragraph(style=f"TOC {lvl}")
        tp.paragraph_format.line_spacing = 1.25
        tp.paragraph_format.space_before, tp.paragraph_format.space_after = Pt(0), Pt(2)
        set_indent(tp, left_pt=0 if lvl == 1 else 24)
        tabs = OxmlElement("w:tabs")
        tab = OxmlElement("w:tab")
        tab.set(qn("w:val"), "right")
        tab.set(qn("w:leader"), "dot")
        tab.set(qn("w:pos"), "8504")
        tabs.append(tab)
        tp._element.get_or_add_pPr().append(tabs)
        if idx_e == 0:
            for k, val in (
                ("fldChar", "begin"),
                ("instrText", ' TOC \\o "1-2" \\z \\u '),
                ("fldChar", "separate"),
            ):
                r = fmt_run(tp.add_run(), "宋体", 12)
                el = OxmlElement(f"w:{k}")
                if k == "fldChar":
                    el.set(qn("w:fldCharType"), val)
                else:
                    el.set(qn("xml:space"), "preserve")
                    el.text = val
                r._element.append(el)
        fmt_run(tp.add_run(txt), "宋体", 12)
        rt = fmt_run(tp.add_run(), "宋体", 12)
        rt.add_tab()
        rpg = add_field(tp, f"PAGEREF {bm_name}", "1", "宋体", 12)
        if idx_e == len(toc_entries) - 1:
            re_end = fmt_run(tp.add_run(), "宋体", 12)
            fe = OxmlElement("w:fldChar")
            fe.set(qn("w:fldCharType"), "end")
            re_end._element.append(fe)
        sdt_content.append(tp._element)
        toc_refs.append((txt, rpg, new_pg))

    for si, sec in enumerate(doc.sections):
        sec.orientation = WD_ORIENT.PORTRAIT
        sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)
        sec.top_margin = sec.bottom_margin = Cm(2.54)
        sec.left_margin = sec.right_margin = Cm(3.0)
        sec.header.is_linked_to_previous = False
        sec.footer.is_linked_to_previous = False
    pg_num = OxmlElement("w:pgNumType")
    pg_num.set(qn("w:start"), "1")
    sec_body._sectPr.append(pg_num)
    fp = sec_body.footer.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fmt_run(fp.add_run("第 "), "宋体", 10.5)
    add_field(fp, "PAGE", "1", "宋体", 10.5)
    fmt_run(fp.add_run(" 页"), "宋体", 10.5)

    out_path = (
        out_arg
        if out_arg.lower().endswith(".docx")
        else os.path.join(out_arg, src_name)
    )
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    doc.save(out_path)

    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    pdftotext = shutil.which("pdftotext")
    if soffice and pdftotext:
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(
                [
                    soffice,
                    f"-env:UserInstallation=file://{tmp}/lo",
                    "--headless",
                    "--convert-to",
                    "pdf",
                    "--outdir",
                    tmp,
                    out_path,
                ],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            pdfs = [f for f in os.listdir(tmp) if f.lower().endswith(".pdf")]
            if pdfs:
                res = subprocess.run(
                    [pdftotext, os.path.join(tmp, pdfs[0]), "-"],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                pages = [
                    re.sub(r"\s+", "", pg)
                    for pg in res.stdout.split("\f")
                    if pg.strip()
                ]
                b0 = next((idx for idx, pg in enumerate(pages) if "关键词" in pg), -1)
                if b0 >= 0:
                    cur = b0
                    for txt, rpg, new_pg in toc_refs:
                        needle = re.sub(r"\s+", "", txt)
                        start = min(cur + 1, len(pages) - 1) if new_pg else cur
                        hit = next(
                            (
                                j
                                for j in range(start, len(pages))
                                if (
                                    pages[j].startswith(needle)
                                    if new_pg
                                    else needle in pages[j]
                                )
                            ),
                            None,
                        )
                        if hit is None:
                            hit = next(
                                (
                                    j
                                    for j in range(start, len(pages))
                                    if needle in pages[j]
                                ),
                                cur,
                            )
                        cur = hit
                        rpg.text = str(cur - b0 + 1)
                    doc.save(out_path)


if __name__ == "__main__":
    solve(
        sys.argv[1] if len(sys.argv) > 1 else "/workspace/input",
        sys.argv[2] if len(sys.argv) > 2 else "/workspace/output",
    )
