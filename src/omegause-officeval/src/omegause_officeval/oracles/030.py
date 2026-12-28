"""Apply the annotated thesis template and rebuild the linked contents and page fields."""

import os, re, shutil, subprocess, sys, tempfile
from lxml import etree
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
HEADS = ["一、设计思路", "二、设计内容", "三、设计过程", "四、作品及特点", "五、致谢", "六、参考资料"]
PPR_ORD = ["pStyle", "keepNext", "keepLines", "pageBreakBefore", "widowControl", "numPr", "pBdr", "shd", "tabs",
           "spacing", "ind", "contextualSpacing", "jc", "textAlignment", "outlineLvl", "rPr", "sectPr"]
RPR_ORD = ["rStyle", "rFonts", "b", "bCs", "i", "iCs", "caps", "strike", "color", "spacing", "w", "kern",
           "position", "sz", "szCs", "highlight", "u", "bdr", "shd", "vertAlign", "lang"]
SECT_ORD = ["headerReference", "footerReference", "footnotePr", "endnotePr", "type", "pgSz", "pgMar",
            "pgBorders", "lnNumType", "pgNumType", "cols", "vAlign", "titlePg", "docGrid"]
TBLPR_ORD = ["tblStyle", "tblpPr", "tblW", "jc", "tblCellSpacing", "tblInd", "tblBorders", "shd", "tblLayout", "tblCellMar", "tblLook"]


def ptext(el):
    return "".join(t.text or "" for t in el.iter(qn("w:t")))


def norm(s):
    return re.sub(r"[\s　]+", "", s or "")


def sort_xml(el, order):
    el[:] = sorted(list(el), key=lambda c: order.index(c.tag.split("}")[-1]) if c.tag.split("}")[-1] in order else 99)


def mk_w(tag, **attrs):
    el = OxmlElement("w:" + tag)
    for k, v in attrs.items():
        el.set(qn("w:" + k), str(v))
    return el


def own_runs(p):
    out = []
    for r in p.iter(qn("w:r")):
        anc = r.getparent()
        while anc is not None and anc.tag != qn("w:p"):
            anc = anc.getparent()
        if anc is p:
            out.append(r)
    return out


def set_rpr(r, east, asc, pt, bold=None, color=None, no_u=False):
    rPr = r.find(qn("w:rPr"))
    if rPr is None:
        rPr = OxmlElement("w:rPr")
        r.insert(0, rPr)
    rf = rPr.find(qn("w:rFonts"))
    if rf is None:
        rf = OxmlElement("w:rFonts")
        rPr.append(rf)
    for th in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"):
        rf.attrib.pop(qn("w:" + th), None)
    rf.set(qn("w:eastAsia"), east)
    rf.set(qn("w:ascii"), asc)
    rf.set(qn("w:hAnsi"), asc)
    half = str(int(round(pt * 2)))
    for tag in ("sz", "szCs"):
        for old in rPr.findall(qn("w:" + tag)):
            rPr.remove(old)
        rPr.append(mk_w(tag, val=half))
    if bold is not None:
        for tag in ("b", "bCs"):
            for old in rPr.findall(qn("w:" + tag)):
                rPr.remove(old)
            rPr.append(mk_w(tag) if bold else mk_w(tag, val="0"))
    if color is not None:
        for old in rPr.findall(qn("w:color")):
            rPr.remove(old)
        rPr.append(mk_w("color", val=color))
    if no_u:
        for old in rPr.findall(qn("w:u")):
            rPr.remove(old)
        rPr.append(mk_w("u", val="none"))
    sort_xml(rPr, RPR_ORD)


def fmt_p(p, east=None, asc="Times New Roman", pt=None, bold=None, color=None, jc=None, ind=None, sp=None, outline=None, tabs=None):
    pPr = p.find(qn("w:pPr"))
    if pPr is None:
        pPr = OxmlElement("w:pPr")
        p.insert(0, pPr)
    if jc is not None:
        for old in pPr.findall(qn("w:jc")):
            pPr.remove(old)
        pPr.append(mk_w("jc", val=jc))
    if ind is not None:
        for old in pPr.findall(qn("w:ind")):
            pPr.remove(old)
        pPr.append(mk_w("ind", **ind))
    if sp is not None:
        for old in pPr.findall(qn("w:spacing")):
            pPr.remove(old)
        pPr.append(mk_w("spacing", **sp))
    if outline is not None:
        for old in pPr.findall(qn("w:outlineLvl")):
            pPr.remove(old)
        pPr.append(mk_w("outlineLvl", val=outline))
    if tabs is not None:
        for old in pPr.findall(qn("w:tabs")):
            pPr.remove(old)
        ts = OxmlElement("w:tabs")
        for v, ldr, pos in tabs:
            ts.append(mk_w("tab", val=v, leader=ldr, pos=pos))
        pPr.append(ts)
    sort_xml(pPr, PPR_ORD)
    if east is not None and pt is not None:
        for r in own_runs(p):
            set_rpr(r, east, asc, pt, bold=bold, color=color)


def mk_run(text=None, east="宋体", asc="Times New Roman", pt=12.0, bold=None, color=None, fld=None, instr=None, tab=False, no_u=False):
    r = OxmlElement("w:r")
    set_rpr(r, east, asc, pt, bold=bold, color=color, no_u=no_u)
    if fld:
        r.append(mk_w("fldChar", fldCharType=fld))
    elif instr is not None:
        el = OxmlElement("w:instrText")
        el.set(XML_SPACE, "preserve")
        el.text = instr
        r.append(el)
    elif tab:
        r.append(OxmlElement("w:tab"))
    elif text is not None:
        el = OxmlElement("w:t")
        el.set(XML_SPACE, "preserve")
        el.text = text
        r.append(el)
    return r


def cfg_sect(sectPr, is_body, grid_el=None):
    for tag in ("pgSz", "pgMar", "type", "pgNumType", "titlePg", "pgBorders"):
        for old in sectPr.findall(qn("w:" + tag)):
            sectPr.remove(old)
    for ref in list(sectPr.findall(qn("w:headerReference"))):
        sectPr.remove(ref)
    for ref in list(sectPr.findall(qn("w:footerReference"))):
        if not is_body or (ref.get(qn("w:type")) or "default") != "default":
            sectPr.remove(ref)
    if is_body:
        sectPr.append(mk_w("type", val="nextPage"))
        sectPr.append(mk_w("pgNumType", start=1))
    sectPr.append(mk_w("pgSz", w=11906, h=16838))
    sectPr.append(mk_w("pgMar", top=2041, bottom=1928, left=1531, right=1417, header=851, footer=992, gutter=0))
    if grid_el is not None and sectPr.find(qn("w:docGrid")) is None:
        sectPr.append(etree.fromstring(etree.tostring(grid_el)))
    sort_xml(sectPr, SECT_ORD)


def solve(in_dir="/workspace/input", out_dir="/workspace/output"):
    os.makedirs(out_dir, exist_ok=True)
    cands = [f for f in sorted(os.listdir(in_dir)) if f.endswith(".docx") and not f.startswith("~$") and "格式要求" not in f]
    src_path = os.path.join(in_dir, "V2成果说明书_A.docx" if "V2成果说明书_A.docx" in cands else cands[0])
    doc = Document(src_path)
    body = doc.element.body
    blocks = [c for c in body.iterchildren() if c.tag in (qn("w:p"), qn("w:tbl"), qn("w:sdt"))]
    IND0 = dict(left=0, leftChars=0, right=0, firstLine=0, firstLineChars=0)
    IND2 = dict(left=0, leftChars=0, right=0, firstLine=480, firstLineChars=200)

    by_norm = {norm(ptext(b)): b for b in blocks if b.tag == qn("w:p") and norm(ptext(b))}
    fmt_p(by_norm["江海应用技术学院"], "宋体", pt=22.0, bold=True, color="36475C", jc="center", ind=IND0, outline=9)
    fmt_p(by_norm["毕业设计成果说明书"], "黑体", pt=24.0, bold=True, color="36475C", jc="center", ind=IND0, outline=9)
    fmt_p(by_norm["（全日制专科生）"], "宋体", pt=15.0, jc="center", ind=IND0, outline=9)
    fmt_p(by_norm["毕业设计独创性声明"], "黑体", pt=16.0, bold=True, jc="center", ind=IND0, outline=9,
          sp=dict(before=160, after=360, line=560, lineRule="exact"))

    for b in blocks:
        if b.tag == qn("w:p"):
            t = ptext(b)
            if t.startswith("本人郑重声明") or t.startswith("除文内已注明"):
                fmt_p(b, "宋体", pt=12.0, ind=IND2, sp=dict(before=0, after=0, line=400, lineRule="exact"), outline=9)
            elif "学生签字" in t:
                fmt_p(b, "宋体", pt=12.0, sp=dict(before=480, after=0, line=400, lineRule="exact"), outline=9)
        elif b.tag == qn("w:tbl") and "毕业设计题目" in ptext(b):
            tblPr = b.find(qn("w:tblPr"))
            for tag in ("tblInd", "jc"):
                for old in tblPr.findall(qn("w:" + tag)):
                    tblPr.remove(old)
            tblPr.append(mk_w("jc", val="left"))
            tblPr.append(mk_w("tblInd", w=1400, type="dxa"))
            grid = b.find(qn("w:tblGrid"))
            gcols = grid.findall(qn("w:gridCol")) if grid is not None else []
            if len(gcols) == 2 and (int(gcols[0].get(qn("w:w")) or 0) < 2400 or 1400 + sum(int(x.get(qn("w:w")) or 0) for x in gcols) > 8958):
                gcols[0].set(qn("w:w"), "2400")
                gcols[1].set(qn("w:w"), "5100")
                for old in tblPr.findall(qn("w:tblW")):
                    tblPr.remove(old)
                tblPr.append(mk_w("tblW", w=7500, type="dxa"))
                for tr in b.findall(qn("w:tr")):
                    for tc, wv in zip(tr.findall(qn("w:tc"))[:2], ("2400", "5100")):
                        tcPr = tc.find(qn("w:tcPr"))
                        if tcPr is not None and tcPr.find(qn("w:tcW")) is not None:
                            tcPr.find(qn("w:tcW")).set(qn("w:w"), wv)
            sort_xml(tblPr, TBLPR_ORD)
            for tr in b.findall(qn("w:tr")):
                for ci, tc in enumerate(tr.findall(qn("w:tc"))[:2]):
                    for p in tc.findall(qn("w:p")):
                        if norm(ptext(p)):
                            fmt_p(p, "宋体", pt=14.0, bold=(ci == 0), jc=("right" if ci == 0 else "left"),
                                  ind=IND0, sp=dict(before=0, after=0, line=500, lineRule="exact"))
        elif b.tag == qn("w:tbl") and "主要功能" in ptext(b):
            for ri, tr in enumerate(b.findall(qn("w:tr"))):
                for tc in tr.findall(qn("w:tc")):
                    for p in tc.findall(qn("w:p")):
                        if norm(ptext(p)):
                            fmt_p(p, "宋体", pt=10.5, bold=(ri == 0))

    toc_title = by_norm["目录"]
    for ch in list(toc_title):
        if ch.tag != qn("w:pPr"):
            toc_title.remove(ch)
    toc_title.append(mk_run("目  录", east="黑体", pt=15.0, color="000000"))
    fmt_p(toc_title, "黑体", pt=15.0, color="000000", jc="center", ind=IND0, outline=9,
          sp=dict(before=240, after=240, line=360, lineRule="auto"))

    heads = [by_norm[norm(h)] for h in HEADS]
    bm_base = max((int(e.get(qn("w:id")) or 0) for e in body.iter(qn("w:bookmarkStart")) if (e.get(qn("w:id")) or "").isdigit()), default=0) + 1
    for i, h in enumerate(heads):
        if i < 5:
            fmt_p(h, "黑体", pt=14.0, color="36475C", jc="left", ind=IND0, sp=dict(before=360, after=240), outline=0)
        else:
            fmt_p(h, "黑体", pt=12.0, color="36475C", jc="center", ind=IND0, sp=dict(before=360, after=240), outline=0)
        h.insert(1, mk_w("bookmarkStart", id=bm_base + i, name=f"_Toc10000{i + 1}"))
        h.append(mk_w("bookmarkEnd", id=bm_base + i))

    for pPr in heads[0].findall(qn("w:pPr")):
        for pb in pPr.findall(qn("w:pageBreakBefore")):
            pPr.remove(pb)
    for br in list(heads[0].iter(qn("w:br"))):
        if br.get(qn("w:type")) == "page":
            br.getparent().remove(br)

    for b in blocks[blocks.index(heads[0]):]:
        if b.tag != qn("w:p") or b in heads or list(b.iter(qn("w:drawing"))) or list(b.iter(qn("w:pict"))):
            continue
        raw = ptext(b).strip()
        if not norm(raw):
            continue
        if re.match(r"^图\s*\d", raw):
            fmt_p(b, "黑体", pt=10.5, bold=False, jc="center", ind=IND0, outline=9)
        elif re.match(r"^\[\d+\]", raw):
            fmt_p(b, "宋体", pt=10.5, ind=IND0, sp=dict(before=0, after=0, line=400, lineRule="exact"), outline=9)
        else:
            fmt_p(b, "宋体", pt=12.0, ind=IND2, sp=dict(before=0, after=0, line=400, lineRule="exact"), outline=9)

    for b in blocks[blocks.index(toc_title) + 1:blocks.index(heads[0])]:
        body.remove(b)

    sdt = OxmlElement("w:sdt")
    sdtPr, dpObj, sdtContent = OxmlElement("w:sdtPr"), OxmlElement("w:docPartObj"), OxmlElement("w:sdtContent")
    dpObj.append(mk_w("docPartGallery", val="Table of Contents"))
    dpObj.append(OxmlElement("w:docPartUnique"))
    sdtPr.append(dpObj)
    sdt.extend([sdtPr, sdtContent])
    page_runs = []
    for i, htxt in enumerate(HEADS):
        pfx, ttl = htxt.split("、", 1)
        ep = OxmlElement("w:p")
        fmt_p(ep, jc="left", ind=IND0, sp=dict(before=0, after=100, line=380, lineRule="exact"), tabs=[("right", "dot", 8958)])
        if i == 0:
            ep.extend([mk_run(fld="begin"), mk_run(instr=' TOC \\o "1-1" \\h \\z \\u '), mk_run(fld="separate")])
        hl = mk_w("hyperlink", anchor=f"_Toc10000{i + 1}", history=1)
        pg_r = mk_run("1", east="宋体", pt=12.0, bold=True, color="000000", no_u=True)
        page_runs.append(pg_r.find(qn("w:t")))
        hl.extend([
            mk_run(f"{pfx}、  {ttl}", east="宋体", pt=12.0, bold=True, color="000000", no_u=True),
            mk_run(tab=True, east="宋体", pt=12.0, bold=False, color="000000", no_u=True),
            mk_run(fld="begin", bold=True, color="000000", no_u=True),
            mk_run(instr=f" PAGEREF _Toc10000{i + 1} \\h ", bold=True, color="000000", no_u=True),
            mk_run(fld="separate", bold=True, color="000000", no_u=True),
            pg_r,
            mk_run(fld="end", bold=True, color="000000", no_u=True),
        ])
        ep.append(hl)
        if i == len(HEADS) - 1:
            ep.append(mk_run(fld="end"))
        sdtContent.append(ep)

    orig_grid = doc.sections[0]._sectPr.find(qn("w:docGrid"))
    sec_p, sec_pPr, front_sect = OxmlElement("w:p"), OxmlElement("w:pPr"), OxmlElement("w:sectPr")
    cfg_sect(front_sect, is_body=False, grid_el=orig_grid)
    sec_pPr.append(front_sect)
    sec_p.append(sec_pPr)
    toc_title.addnext(sec_p)
    toc_title.addnext(sdt)

    body_sec = doc.sections[1]
    body_sec.different_first_page_header_footer = False
    body_sec.footer.is_linked_to_previous = False
    ftr_el = body_sec.footer._element
    for ch in list(ftr_el):
        ftr_el.remove(ch)
    fp = OxmlElement("w:p")
    fmt_p(fp, jc="center", ind=IND0)
    fp.extend([mk_run(fld="begin", pt=10.5), mk_run(instr=" PAGE ", pt=10.5), mk_run(fld="separate", pt=10.5),
               mk_run("1", pt=10.5), mk_run(fld="end", pt=10.5)])
    ftr_el.append(fp)
    cfg_sect(body_sec._sectPr, is_body=True, grid_el=orig_grid)

    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    pdftotext = shutil.which("pdftotext")
    if soffice and pdftotext:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_docx, tmp_pdf = os.path.join(tmp, "render.docx"), os.path.join(tmp, "render.pdf")
            doc.save(tmp_docx)
            subprocess.run([soffice, f"-env:UserInstallation=file://{tmp}/profile", "--headless", "--convert-to", "pdf", "--outdir", tmp, tmp_docx],
                           check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=90)
            out = subprocess.run([pdftotext, tmp_pdf, "-"], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout.decode("utf-8", "ignore")
            pages = [norm(pg) for pg in out.split("\f")]
            while pages and not pages[-1]:
                pages.pop()
            b0 = next((i for i, pg in enumerate(pages) if "本设计面向校园维修" in pg), 3)
            cur = b0
            for idx, htxt in enumerate(HEADS):
                key = norm(htxt)
                cur = next((j for j in range(cur, len(pages)) if key in pages[j]), cur)
                page_runs[idx].text = str(cur - b0 + 1)

    doc.save(os.path.join(out_dir, os.path.basename(src_path)))


if __name__ == "__main__":
    solve(sys.argv[1] if len(sys.argv) > 1 else "/workspace/input",
          sys.argv[2] if len(sys.argv) > 2 else "/workspace/output")
